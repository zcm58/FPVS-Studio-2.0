"""Runtime launcher boundary tests."""

from __future__ import annotations

import pytest
from tests.platform_adapters import windows_runtime
from tests.unit.runtime_launcher_helpers import (
    PARTICIPANT_NUMBER,
    StubEngine,
)

from fpvs_studio.core.compiler import compile_run_spec, compile_session_plan
from fpvs_studio.engines.registry import register_engine, unregister_engine
from fpvs_studio.runtime.display_mode import NativeDisplayMode
from fpvs_studio.runtime.export_modes import EXPORT_MODE_COMPACT, EXPORT_MODE_FULL
from fpvs_studio.runtime.launcher import (
    LaunchSettings,
    LaunchSettingsError,
    launch_run,
    launch_session,
)
from fpvs_studio.runtime.preflight import PreflightError


@pytest.fixture(autouse=True)
def _windows_acquisition_contract(monkeypatch):
    windows_runtime(monkeypatch)


def test_launch_settings_default_to_strict_timing_fail_fast() -> None:
    settings = LaunchSettings()
    runtime_options = settings.as_runtime_options()

    assert settings.strict_timing is True
    assert settings.strict_timing_warmup is True
    assert settings.verify_refresh_rate is True
    assert runtime_options["verify_refresh_rate"] is True
    assert settings.verify_graphics_memory is True
    assert runtime_options["verify_graphics_memory"] is True
    assert "test_mode" not in runtime_options
    assert settings.timing_miss_threshold_multiplier == 1.5
    assert settings.timing_warmup_frames == 36
    assert settings.completion_screen_seconds == 0.5
    assert settings.windowed_size_px == (1280, 720)
    assert settings.export_mode == EXPORT_MODE_FULL


@pytest.mark.parametrize("field, value", [
    ("timing_miss_threshold_multiplier", float("inf")),
    ("timing_miss_threshold_multiplier", float("nan")),
    ("timing_miss_threshold_multiplier", 1.0),
    ("timing_warmup_frames", True),
    ("timing_warmup_frames", -1),
    ("completion_screen_seconds", float("inf")),
    ("completion_screen_seconds", float("nan")),
    ("strict_timing", "false"),
])
def test_invalid_timing_fails_before_trigger_setup(field, value, monkeypatch):
    from fpvs_studio.runtime import launcher, run_worker

    settings = LaunchSettings(**{field: value})
    with pytest.raises(LaunchSettingsError, match=field):
        launcher._validate_launch_settings(settings)
    monkeypatch.setattr(run_worker, "build_trigger_backend", lambda _: pytest.fail("device setup"))
    with pytest.raises(PreflightError, match=field):
        run_worker._build_and_connect_trigger_backend(settings.as_runtime_options())


def test_launch_settings_can_explicitly_disable_connected_refresh_verification() -> None:
    settings = LaunchSettings(verify_refresh_rate=False)

    assert settings.as_runtime_options()["verify_refresh_rate"] is False


def test_sharing_protocol_is_an_explicit_transient_launch_option() -> None:
    assert "sharing_protocol_sha256" not in LaunchSettings().as_runtime_options()
    digest = "a" * 64
    settings = LaunchSettings(sharing_protocol_sha256=digest)
    assert settings.as_runtime_options()["sharing_protocol_sha256"] == digest


def test_launch_settings_can_explicitly_disable_graphics_memory_verification() -> None:
    settings = LaunchSettings(verify_graphics_memory=False)

    assert settings.as_runtime_options()["verify_graphics_memory"] is False


def test_launch_session_preflight_rejects_windowed_mode_when_strict_timing_enabled(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-strict-fullscreen", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=35,
        )

        with pytest.raises(PreflightError, match="strict timing requires fullscreen"):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-strict-fullscreen",
                    fullscreen=False,
                    strict_timing=True,
                ),
            )
    finally:
        unregister_engine("stub-strict-fullscreen")

    assert captures == {}


def test_launch_session_allows_windowed_mode_when_strict_timing_disabled(
    monkeypatch: pytest.MonkeyPatch,
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    monkeypatch.setattr(
        "fpvs_studio.runtime.display_refresh.query_primary_native_display_mode",
        lambda: NativeDisplayMode(
            platform_name="Windows",
            display_name=r"\\.\DISPLAY1",
            refresh_hz=60.0,
            source_name="QueryDisplayConfig",
            exact_refresh=True,
            mode_reference="60/1",
        ),
    )
    register_engine("stub-windowed-allowed", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=36,
        )

        summary = launch_session(
            sample_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                engine_name="stub-windowed-allowed",
                experiment_test_mode=True,
                serial_enabled=False,
                fullscreen=False,
                strict_timing=False,
            ),
        )
    finally:
        unregister_engine("stub-windowed-allowed")

    assert summary.aborted is False
    assert captures["refresh_measurement_count"] == 1
    assert captures["runtime_options"]["fullscreen"] is False
    assert captures["runtime_options"]["strict_timing"] is False


def test_launch_session_rejects_invalid_display_index_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-invalid-display", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=31,
        )

        with pytest.raises(
            LaunchSettingsError,
            match="display_index must be None or a non-negative integer",
        ):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-invalid-display",
                    display_index=-1,
                ),
            )
    finally:
        unregister_engine("stub-invalid-display")

    assert captures == {}


def test_launch_session_rejects_invalid_serial_baudrate_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-invalid-baud", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=31,
        )

        with pytest.raises(
            LaunchSettingsError,
            match="serial_baudrate must be a positive integer",
        ):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-invalid-baud",
                    serial_baudrate=0,
                ),
            )
    finally:
        unregister_engine("stub-invalid-baud")

    assert captures == {}


def test_launch_session_rejects_non_boolean_fullscreen_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-invalid-fullscreen", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=32,
        )

        with pytest.raises(
            LaunchSettingsError,
            match="fullscreen must be a boolean",
        ):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-invalid-fullscreen",
                    fullscreen="yes",  # type: ignore[arg-type]
                ),
            )
    finally:
        unregister_engine("stub-invalid-fullscreen")

    assert captures == {}


def test_launch_session_rejects_non_boolean_strict_timing_warmup_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-invalid-strict-warmup", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=38,
        )

        with pytest.raises(
            LaunchSettingsError,
            match="strict_timing_warmup must be a boolean",
        ):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-invalid-strict-warmup",
                    strict_timing_warmup="yes",  # type: ignore[arg-type]
                ),
            )
    finally:
        unregister_engine("stub-invalid-strict-warmup")

    assert captures == {}


def test_launch_session_rejects_non_boolean_refresh_verification_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-invalid-refresh-verification", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=39,
        )

        with pytest.raises(
            LaunchSettingsError,
            match="verify_refresh_rate must be a boolean",
        ):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-invalid-refresh-verification",
                    verify_refresh_rate="no",  # type: ignore[arg-type]
                ),
            )
    finally:
        unregister_engine("stub-invalid-refresh-verification")

    assert captures == {}


def test_launch_session_rejects_non_boolean_graphics_verification_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-invalid-graphics-verification", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=40,
        )

        with pytest.raises(
            LaunchSettingsError,
            match="verify_graphics_memory must be a boolean",
        ):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-invalid-graphics-verification",
                    verify_graphics_memory="yes",  # type: ignore[arg-type]
                ),
            )
    finally:
        unregister_engine("stub-invalid-graphics-verification")

    assert captures == {}


def test_launch_session_rejects_invalid_export_mode_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-invalid-export-mode", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=40,
        )

        with pytest.raises(LaunchSettingsError, match="export_mode must be one of"):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-invalid-export-mode",
                    export_mode="tiny",
                ),
            )
    finally:
        unregister_engine("stub-invalid-export-mode")

    assert captures == {}


def test_launch_run_rejects_compact_export_mode_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-run-compact-export-mode", lambda: StubEngine(captures))
    try:
        run_spec = compile_run_spec(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            run_id="faces-run",
        )

        with pytest.raises(
            LaunchSettingsError,
            match="launch_run only supports full export mode",
        ):
            launch_run(
                sample_project_root,
                run_spec,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-run-compact-export-mode",
                    export_mode=EXPORT_MODE_COMPACT,
                ),
            )
    finally:
        unregister_engine("stub-run-compact-export-mode")

    assert captures == {}


def test_launch_session_rejects_blank_participant_number_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-empty-participant", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=33,
        )

        with pytest.raises(LaunchSettingsError, match="participant_number is required"):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number="   ",
                launch_settings=LaunchSettings(
                    engine_name="stub-empty-participant",
                ),
            )
    finally:
        unregister_engine("stub-empty-participant")

    assert captures == {}


def test_launch_session_rejects_non_digit_participant_number_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-bad-participant", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=34,
        )

        with pytest.raises(
            LaunchSettingsError, match="participant_number must contain digits only"
        ):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number="AB12",
                launch_settings=LaunchSettings(
                    engine_name="stub-bad-participant",
                ),
            )
    finally:
        unregister_engine("stub-bad-participant")

    assert captures == {}


def test_launch_session_rejects_invalid_participant_metadata_before_engine_creation(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-bad-participant-metadata", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=39,
        )

        with pytest.raises(LaunchSettingsError, match="less than or equal to 120"):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                participant_metadata={
                    "age": 121,
                    "sex": "Female",
                    "handedness": "Right handed",
                },
                launch_settings=LaunchSettings(
                    engine_name="stub-bad-participant-metadata",
                ),
            )

        with pytest.raises(LaunchSettingsError, match="Participant sex must be one of"):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                participant_metadata={
                    "age": 72,
                    "sex": "Prefer not to say",
                    "handedness": "Right handed",
                },
                launch_settings=LaunchSettings(
                    engine_name="stub-bad-participant-metadata",
                ),
            )

        with pytest.raises(LaunchSettingsError, match="Participant handedness must be one of"):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                participant_metadata={
                    "age": 72,
                    "sex": "Female",
                    "handedness": "Prefer not to say",
                },
                launch_settings=LaunchSettings(
                    engine_name="stub-bad-participant-metadata",
                ),
            )
    finally:
        unregister_engine("stub-bad-participant-metadata")

    assert captures == {}


def test_completed_collection_blocks_research_before_any_recording(tmp_path):
    from fpvs_studio.core.project_service import create_project
    from fpvs_studio.core.study_lifecycle import set_collection_complete
    from fpvs_studio.runtime.launcher import check_research_collection_open

    root = create_project(tmp_path, "Closed study").project_root
    set_collection_complete(root, True)
    for launch in (launch_run, launch_session):
        with pytest.raises(LaunchSettingsError, match="Reopen Collection"):
            launch(root, None, participant_number=PARTICIPANT_NUMBER)
    check_research_collection_open(root, local_testing=True)
    set_collection_complete(root, False)
    check_research_collection_open(root, local_testing=False)
