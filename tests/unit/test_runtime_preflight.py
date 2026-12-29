"""Runtime preflight validation tests."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from fpvs_studio.core.compiler import compile_run_spec, compile_session_plan
from fpvs_studio.core.enums import DutyCycleMode, StimulusModality
from fpvs_studio.core.execution import RunExecutionSummary
from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.engines.base import FixationTutorialAttemptResult, PresentationEngine
from fpvs_studio.runtime import preflight
from fpvs_studio.runtime.display_mode import NativeDisplayMode
from fpvs_studio.runtime.preflight import (
    PreflightError,
    preflight_run_spec,
    preflight_session_plan,
)
from fpvs_studio.triggers.base import TriggerBackend


class _PreflightEngine(PresentationEngine):
    def __init__(self, measured_refresh_hz: float | Exception = 60.0) -> None:
        self.measured_refresh_hz = measured_refresh_hz
        self.refresh_measurement_count = 0

    @property
    def engine_id(self) -> str:
        return "preflight"

    def probe_displays(self) -> list[dict[str, object]]:
        return []

    def measure_refresh_hz(
        self,
        *,
        runtime_options: Mapping[str, object] | None = None,
    ) -> float:
        self.refresh_measurement_count += 1
        if isinstance(self.measured_refresh_hz, Exception):
            raise self.measured_refresh_hz
        return self.measured_refresh_hz

    def open_session(self, *, runtime_options: Mapping[str, object] | None = None) -> None:
        return None

    def show_transition_screen(
        self,
        *,
        heading: str,
        body: str | None = None,
        countdown_seconds: float | None = None,
        continue_key: str | None = None,
        continue_prompt: str | None = None,
    ) -> bool:
        return False

    def show_block_break_screen(
        self,
        *,
        completed_block_index: int,
        total_block_count: int,
        next_block_index: int,
    ) -> bool:
        return False

    def show_condition_feedback_screen(
        self,
        *,
        heading: str,
        body: str,
        continue_key: str,
    ) -> bool:
        return False

    def run_fixation_tutorial_attempt(
        self,
        run_spec: RunSpec,
        *,
        target_delay_seconds: float,
    ) -> FixationTutorialAttemptResult:
        raise AssertionError(
            "run_fixation_tutorial_attempt should not be called during preflight tests"
        )

    def run_condition(
        self,
        run_spec: RunSpec,
        project_root: Path,
        *,
        runtime_options: Mapping[str, object] | None = None,
        trigger_backend: TriggerBackend | None = None,
    ) -> RunExecutionSummary:
        raise AssertionError("run_condition should not be called during preflight tests")

    def show_completion_screen(
        self,
        *,
        completed_condition_count: int,
        total_condition_count: int,
        was_aborted: bool,
    ) -> bool:
        return False

    def close_session(self) -> None:
        return None

    def abort(self) -> None:
        return None


def _patch_native_windows_mode(
    monkeypatch: pytest.MonkeyPatch,
    numerator: int,
    denominator: int = 1,
    *,
    signal_refresh_hz: float | None = None,
) -> None:
    monkeypatch.setattr(
        "fpvs_studio.runtime.display_refresh.query_primary_native_display_mode",
        lambda: NativeDisplayMode(
            platform_name="Windows",
            display_name=r"\\.\DISPLAY1",
            refresh_hz=numerator / denominator,
            source_name="QueryDisplayConfig",
            exact_refresh=True,
            mode_reference=f"{numerator}/{denominator}",
            signal_refresh_hz=signal_refresh_hz,
        ),
    )


def test_preflight_rejects_non_contiguous_stimulus_timing(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    run_spec.stimulus_sequence[1].on_start_frame += 1

    with pytest.raises(PreflightError, match="on_start_frame values do not align"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_rejects_fixation_events_beyond_run_duration(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    run_spec.fixation_events[-1].start_frame = run_spec.display.total_frames

    with pytest.raises(PreflightError, match="fixation event extends beyond"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


@pytest.mark.parametrize("change", ["count", "lost", "hidden", "window", "duration", "index"])
def test_preflight_rechecks_the_compiled_cross_schedule(
    sample_project, sample_project_root, change,
):
    run = compile_run_spec(sample_project, refresh_hz=60, project_root=sample_project_root)
    if change == "count":
        run.fixation.realized_target_count -= 1
    elif change == "lost":
        run.fixation_events.pop()
    elif change == "hidden":
        run.fixation.show_cross = False
    elif change == "window":
        run.fixation.response_window_frames = 0
    elif change == "duration":
        run.fixation.target_duration_frames = 0
    else:
        run.fixation_events[0].start_frame = -1
    with pytest.raises(PreflightError, match="(?i)fixation"):
        preflight_run_spec(sample_project_root, run, engine=_PreflightEngine())


def test_cross_count_comes_from_events_only_for_pre_count_files(
    sample_project, sample_project_root,
):
    run = compile_run_spec(sample_project, refresh_hz=60, project_root=sample_project_root)
    plan = run.model_dump()
    plan["fixation"].pop("realized_target_count")
    with pytest.raises(ValueError, match="target count"):
        RunSpec.model_validate(plan)
    plan["schema_version"] = "1.0.0"
    restored = RunSpec.model_validate(plan)
    assert restored.fixation.realized_target_count == len(run.fixation_events)
    RunSpec.model_validate(restored.model_dump())
    plan["fixation"]["realized_target_count"] = 0
    with pytest.raises(ValueError, match="target count"):
        RunSpec.model_validate(plan)


@pytest.mark.parametrize("section,field", [
    ("fixation", "realized_target_count"), ("fixation", "response_window_frames"),
    ("fixation_events", "start_frame"), ("fixation_events", "duration_frames"),
    ("trigger_events", "frame_index"), ("stimulus_sequence", "on_start_frame"),
    ("stimulus_sequence", "on_frames"), ("stimulus_sequence", "off_frames"),
    ("display", "frames_per_stimulus"), ("display", "total_frames"),
    ("display", "refresh_hz"), ("display", "duty_cycle"),
    ("condition", "base_hz"), ("condition", "oddball_hz"),
    ("condition", "oddball_every_n"), ("condition", "total_oddball_cycles"),
    (None, "pre_stream_fixation_frames"),
])
def test_compiled_timing_rejects_boolean_flags(
    sample_project, sample_project_root, section, field,
):
    plan = compile_run_spec(
        sample_project, refresh_hz=60, project_root=sample_project_root,
    ).model_dump()
    target = plan[section] if section else plan
    if isinstance(target, list):
        target = target[0]
    target[field] = True
    with pytest.raises(ValueError, match=field):
        RunSpec.model_validate(plan)


def test_preflight_rejects_a_single_continuous_cross_scored_twice(
    sample_project, sample_project_root,
) -> None:
    run = compile_run_spec(sample_project, refresh_hz=60, project_root=sample_project_root)
    first, second = run.fixation_events[:2]
    second.start_frame = first.start_frame + first.duration_frames
    with pytest.raises(PreflightError, match="normal fixation"):
        preflight_run_spec(sample_project_root, run, engine=_PreflightEngine())


def test_preflight_rejects_trigger_events_outside_run_duration(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    run_spec.trigger_events[0].frame_index = run_spec.display.total_frames

    with pytest.raises(PreflightError, match="trigger event falls outside"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


@pytest.mark.parametrize("every_image", [False, True])
@pytest.mark.parametrize("fault", [
    "count", "rate", "cadence", "role", "missing", "shifted", "code", "late_start",
    "flag", "fraction", "range",
])
def test_preflight_checks_ordinary_fpvs_marker_coverage(
    sample_project, sample_project_root, every_image, fault,
):
    sample_project.settings.fixation_task.enabled = False
    condition = sample_project.conditions[0]
    condition.oddball_cycle_repeats_per_sequence = 4
    if every_image:
        sample_project.settings.triggers.marker_mode = "every_image"
        condition.base_trigger_code = 20
    spec = compile_run_spec(sample_project, refresh_hz=60, project_root=sample_project_root)
    oddball = next(event for event in spec.trigger_events if event.label == "oddball_onset")
    if fault == "count":
        spec.condition.total_oddball_cycles -= 1
    elif fault == "rate":
        spec.condition.oddball_hz = 1.25
    elif fault == "cadence":
        spec.condition.oddball_every_n = 4
    elif fault == "role":
        spec.stimulus_sequence[4].role = "base"
        spec.stimulus_sequence[5].role = "oddball"
    elif fault == "missing":
        spec.trigger_events.pop()
    elif fault == "shifted":
        oddball.frame_index += 1
    elif fault == "code":
        oddball.code = 201
    elif fault == "late_start":
        spec.trigger_events[0].frame_index = 1
    elif fault == "flag":
        spec.trigger_events[0].frame_index = False
    elif fault == "fraction":
        spec.trigger_events[0].code = float(spec.trigger_events[0].code)
    elif fault == "range":
        for marker in spec.trigger_events:
            if marker.label == "oddball_onset":
                marker.code = 256
    engine = _PreflightEngine()
    with pytest.raises(PreflightError):
        preflight_run_spec(sample_project_root, spec, engine=engine)
    assert engine.refresh_measurement_count == 0


def test_default_preflight_checks_presentation_once_without_decoding_image_assets(
    sample_project,
    sample_project_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    corrupt_path = sample_project_root / "stimuli" / "original-images" / "base-set" / "bad.png"
    corrupt_path.write_bytes(b"not an image")
    stimulus_id = run_spec.stimulus_sequence[0].stimulus_id
    for index, event in enumerate(run_spec.stimulus_sequence):
        if event.stimulus_id == stimulus_id:
            run_spec.stimulus_sequence[index] = event.model_copy(
                update={"image_path": "stimuli/original-images/base-set/bad.png"}
            )

    presentation = Mock(wraps=preflight.event_presentation)
    monkeypatch.setattr(preflight, "event_presentation", presentation)

    preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())

    assert presentation.call_count == len(run_spec.stimulus_sequence)


def test_full_preflight_rejects_corrupt_image_assets_before_engine_launch(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    corrupt_path = sample_project_root / "stimuli" / "original-images" / "base-set" / "bad.png"
    corrupt_path.write_bytes(b"not an image")
    stimulus_id = run_spec.stimulus_sequence[0].stimulus_id
    for index, event in enumerate(run_spec.stimulus_sequence):
        if event.stimulus_id == stimulus_id:
            run_spec.stimulus_sequence[index] = event.model_copy(
                update={"image_path": "stimuli/original-images/base-set/bad.png"}
            )

    with pytest.raises(PreflightError, match="could not be decoded"):
        preflight_run_spec(
            sample_project_root,
            run_spec,
            engine=_PreflightEngine(),
            decode_image_assets=True,
        )


def test_full_preflight_rejects_role_source_resolution_mismatch(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    oddball_event = next(
        event for event in run_spec.stimulus_sequence if event.role == "oddball"
    )
    assert oddball_event.image_path is not None
    Image.new("RGB", (128, 256)).save(sample_project_root / oddball_event.image_path)

    with pytest.raises(
        PreflightError,
        match=(
            "decoded image dimensions do not match compiled role source resolutions: "
            ".*oddball: decoded 128x256, compiled 256x256"
        ),
    ):
        preflight_run_spec(
            sample_project_root,
            run_spec,
            engine=_PreflightEngine(),
            decode_image_assets=True,
        )


@pytest.mark.parametrize("refresh_hz", [59.94, 60.0, 60.02, 100.0, 120.0, 144.0, 240.0])
def test_preflight_accepts_refresh_rates_compatible_with_6hz(
    sample_project,
    sample_project_root,
    refresh_hz: float,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=refresh_hz,
        project_root=sample_project_root,
        run_id=f"faces-{int(refresh_hz)}hz",
    )

    preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_rejects_refresh_rate_inconsistent_with_compiled_frames(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    run_spec.display.refresh_hz = 120.0

    with pytest.raises(PreflightError, match="compiled frames_per_stimulus"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


@pytest.mark.parametrize("mode", [DutyCycleMode.CONTINUOUS, DutyCycleMode.BLANK_50])
@pytest.mark.parametrize("fault", ["no_images", "wrong_split", "reported_duty"])
def test_preflight_checks_exposure_against_mode(
    sample_project, sample_project_root, mode, fault,
):
    sample_project.conditions[0].duty_cycle_mode = mode
    spec = compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)
    engine = _PreflightEngine()
    preflight_run_spec(sample_project_root, spec, engine=engine, verify_connected_refresh=False)
    if fault == "reported_duty":
        spec.display.duty_cycle = 0.9
    else:
        on = 0 if fault == "no_images" else 9
        for item in [spec.display, *spec.stimulus_sequence]:
            item.on_frames, item.off_frames = on, 10 - on
        if on:
            spec.display.duty_cycle = on / 10
    with pytest.raises(PreflightError, match="duty cycle"):
        preflight_run_spec(sample_project_root, spec, engine=engine, verify_connected_refresh=False)


def test_preflight_rejects_blank_50_when_frames_per_stimulus_is_odd(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.settings.protocol.base_hz = 4.0
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    run_spec.display.duty_cycle_mode = DutyCycleMode.BLANK_50
    run_spec.display.on_frames = 8
    run_spec.display.off_frames = 7
    for event in run_spec.stimulus_sequence:
        event.on_frames = 8
        event.off_frames = 7

    with pytest.raises(PreflightError, match="blank_50"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_accepts_valid_sinusoidal_image_run(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.settings.display.background_color = "#808080"
    sample_project.conditions[0].duty_cycle_mode = DutyCycleMode.SINUSOIDAL
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="sinusoidal-run",
    )

    preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_accepts_sinusoidal_run_with_black_background(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.settings.display.background_color = "#808080"
    sample_project.conditions[0].duty_cycle_mode = DutyCycleMode.SINUSOIDAL
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="sinusoidal-run",
    )
    run_spec.display.background_color = "#000000"

    preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_rejects_sinusoidal_run_with_word_modality(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    run_spec.display.duty_cycle_mode = DutyCycleMode.SINUSOIDAL
    run_spec.display.background_color = "#808080"
    run_spec.condition.stimulus_modality = StimulusModality.WORD

    with pytest.raises(PreflightError, match="supports image stimuli only"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_rejects_sinusoidal_run_with_blank_frames(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.settings.display.background_color = "#808080"
    sample_project.conditions[0].duty_cycle_mode = DutyCycleMode.SINUSOIDAL
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="sinusoidal-run",
    )
    run_spec.display.on_frames = 5
    run_spec.display.off_frames = 5
    run_spec.display.duty_cycle = 0.5

    with pytest.raises(PreflightError, match="full stimulus cycle"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_rejects_degenerate_sinusoidal_frame_cycle(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.settings.display.background_color = "#808080"
    sample_project.conditions[0].duty_cycle_mode = DutyCycleMode.SINUSOIDAL
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="sinusoidal-run",
    )
    run_spec.condition.base_hz = 20.0
    run_spec.display.frames_per_stimulus = 3
    run_spec.display.on_frames = 3

    with pytest.raises(PreflightError, match="at least 4 frames"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_accepts_measured_refresh_within_tolerance(
    sample_project,
    sample_project_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_native_windows_mode(monkeypatch, 144)
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=144.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    engine = _PreflightEngine(143.8)

    preflight_run_spec(
        sample_project_root,
        run_spec,
        engine=engine,
        runtime_options={"verify_refresh_rate": True},
    )

    assert engine.refresh_measurement_count == 1


def test_preflight_rejects_measured_refresh_mismatch(
    sample_project,
    sample_project_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_native_windows_mode(monkeypatch, 60)
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=240.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )

    with pytest.raises(PreflightError, match="Windows reports display mode.*expects 240 Hz"):
        preflight_run_spec(
            sample_project_root,
            run_spec,
            engine=_PreflightEngine(60.0),
            runtime_options={"verify_refresh_rate": True},
        )


def test_preflight_skips_connected_refresh_measurement_when_explicitly_disabled(
    sample_project,
    sample_project_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_native_windows_mode(monkeypatch, 60)
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=240.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    engine = _PreflightEngine(60.0)

    preflight_run_spec(
        sample_project_root,
        run_spec,
        engine=engine,
        runtime_options={"verify_refresh_rate": False},
    )

    assert engine.refresh_measurement_count == 0


def test_preflight_reports_linux_native_mode_mismatch(
    sample_project,
    sample_project_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "fpvs_studio.runtime.display_refresh.query_primary_native_display_mode",
        lambda: NativeDisplayMode(
            platform_name="Linux",
            display_name="DP-2",
            refresh_hz=239.914,
            source_name="KScreen",
            exact_refresh=False,
        ),
    )
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=120.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )

    with pytest.raises(
        PreflightError,
        match=r"Linux reports display mode 239\.914 Hz \(KScreen, DP-2\).*expects 120 Hz",
    ):
        preflight_run_spec(
            sample_project_root,
            run_spec,
            engine=_PreflightEngine(239.91),
            runtime_options={"verify_refresh_rate": True},
        )


def test_preflight_rejects_unavailable_refresh_measurement(
    sample_project,
    sample_project_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_native_windows_mode(monkeypatch, 60)
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )

    with pytest.raises(PreflightError, match="PsychoPy could not confirm.*unstable"):
        preflight_run_spec(
            sample_project_root,
            run_spec,
            engine=_PreflightEngine(RuntimeError("unstable")),
            runtime_options={"verify_refresh_rate": True},
        )


def test_session_preflight_measures_connected_refresh_once(
    sample_project,
    sample_project_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_native_windows_mode(monkeypatch, 60)
    session_plan = compile_session_plan(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        random_seed=2026,
    )
    engine = _PreflightEngine(59.98)

    preflight_session_plan(
        sample_project_root,
        session_plan,
        engine=engine,
        runtime_options={"verify_refresh_rate": True},
    )

    assert engine.refresh_measurement_count == 1


def test_session_preflight_resolves_root_once_and_checks_targets_for_each_invocation(
    multi_condition_project,
    multi_condition_project_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_root = multi_condition_project_root
    plan = compile_session_plan(
        multi_condition_project, refresh_hz=60.0, project_root=project_root, random_seed=2026,
    )
    root_path = filesystem_path(project_root)
    resolved_root = root_path.resolve()
    expected_targets = [
        resolved_root / image_path
        for entry in plan.ordered_entries()
        for image_path in sorted({
            event.image_path for event in entry.run_spec.stimulus_sequence
            if event.image_path is not None
        })
    ]
    assert len(expected_targets) > len(set(expected_targets)) > 1
    resolved_paths: list[Path] = []
    original_resolve = Path.resolve

    def count_resolutions(path: Path, strict: bool = False) -> Path:
        resolved_paths.append(path)
        return original_resolve(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", count_resolutions)
    preflight_session_plan(project_root, plan, engine=_PreflightEngine())
    assert resolved_paths == [root_path, *expected_targets]

    resolved_paths.clear()
    missing_target = expected_targets[0]
    missing_target.unlink()
    with pytest.raises(PreflightError, match="referenced assets are missing"):
        preflight_session_plan(project_root, plan, engine=_PreflightEngine())
    assert resolved_paths.count(root_path) == 1
    assert missing_target in resolved_paths


def test_preflight_distinguishes_windows_5994_mode_from_compiled_60_hz(
    sample_project,
    sample_project_root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_native_windows_mode(monkeypatch, 60_000, 1_001)
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )

    with pytest.raises(
        PreflightError,
        match=r"59\.940060 Hz \(60000/1001\).*expects 60 Hz",
    ):
        preflight_run_spec(
            sample_project_root,
            run_spec,
            engine=_PreflightEngine(59.998),
            runtime_options={"verify_refresh_rate": True},
        )


@pytest.mark.parametrize("compiled_rate", [60.0, 60.02])
def test_preflight_accepts_nominal_and_fractional_rate_for_windows_dual_label_mode(
    sample_project, sample_project_root, monkeypatch, caplog, compiled_rate,
) -> None:
    _patch_native_windows_mode(monkeypatch, 60, signal_refresh_hz=60.020425)
    run_spec = compile_run_spec(
        sample_project, refresh_hz=compiled_rate, project_root=sample_project_root,
        run_id="faces-run",
    )
    engine = _PreflightEngine(60.0185)

    with caplog.at_level("INFO", logger="fpvs_studio.runtime.preflight"):
        preflight_run_spec(
            sample_project_root, run_spec, engine=engine,
            runtime_options={"verify_refresh_rate": True},
        )

    assert run_spec.display.refresh_hz == compiled_rate
    assert run_spec.display.frames_per_stimulus == 10
    assert engine.refresh_measurement_count == 1
    assert ("Using the compiled 60 Hz schedule" in caplog.text) == (compiled_rate == 60.0)


@pytest.mark.parametrize(
    ("nominal_numerator", "nominal_denominator", "compiled_rate"),
    [(60, 1, 60.02), (3001, 50, 60.0)],
)
def test_preflight_distinguishes_windows_60_and_6002_modes_without_dual_label(
    sample_project, sample_project_root, monkeypatch,
    nominal_numerator, nominal_denominator, compiled_rate,
) -> None:
    _patch_native_windows_mode(monkeypatch, nominal_numerator, nominal_denominator)
    run_spec = compile_run_spec(
        sample_project, refresh_hz=compiled_rate, project_root=sample_project_root,
        run_id="faces-run",
    )

    approved_rate = nominal_numerator / nominal_denominator
    with pytest.raises(
        PreflightError,
        match=(rf"approved FPVS rate {approved_rate:g} Hz.*"
               rf"compiled session expects {compiled_rate:g} Hz"),
    ):
        preflight_run_spec(
            sample_project_root, run_spec,
            engine=_PreflightEngine(nominal_numerator / nominal_denominator),
            runtime_options={"verify_refresh_rate": True},
        )


def test_preflight_accepts_word_stimuli_without_files(sample_project, sample_project_root) -> None:
    sample_project.stimulus_sets[0] = sample_project.stimulus_sets[0].model_copy(
        update={
            "modality": StimulusModality.WORD,
            "source_dir": None,
            "resolution": None,
            "image_count": 0,
            "words": ["cat", "dog"],
        }
    )
    sample_project.stimulus_sets[1] = sample_project.stimulus_sets[1].model_copy(
        update={
            "modality": StimulusModality.WORD,
            "source_dir": None,
            "resolution": None,
            "image_count": 0,
            "words": ["tool"],
        }
    )
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="word-run",
    )

    preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_rejects_word_event_without_resolved_presentation_height(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.stimulus_sets[0] = sample_project.stimulus_sets[0].model_copy(
        update={
            "modality": StimulusModality.WORD,
            "source_dir": None,
            "resolution": None,
            "image_count": 0,
            "words": ["cat", "dog"],
        }
    )
    sample_project.stimulus_sets[1] = sample_project.stimulus_sets[1].model_copy(
        update={
            "modality": StimulusModality.WORD,
            "source_dir": None,
            "resolution": None,
            "image_count": 0,
            "words": ["tool"],
        }
    )
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="word-run",
    )
    run_spec.stimulus_sequence[0] = run_spec.stimulus_sequence[0].model_copy(
        update={"text_height_value": None}
    )

    with pytest.raises(PreflightError, match="missing resolved text presentation"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_rejects_stimulus_id_payload_collision(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    run_spec.stimulus_sequence[1] = run_spec.stimulus_sequence[1].model_copy(
        update={
            "stimulus_id": run_spec.stimulus_sequence[0].stimulus_id,
            "image_path": run_spec.stimulus_sequence[0].image_path,
        }
    )
    run_spec.stimulus_sequence[2] = run_spec.stimulus_sequence[2].model_copy(
        update={
            "stimulus_id": run_spec.stimulus_sequence[0].stimulus_id,
            "image_path": run_spec.stimulus_sequence[2].image_path,
        }
    )

    with pytest.raises(PreflightError, match="maps to multiple payloads"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_rejects_malformed_word_payload(sample_project, sample_project_root) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    run_spec.stimulus_sequence[0] = run_spec.stimulus_sequence[0].model_copy(
        update={
            "stimulus_modality": StimulusModality.WORD,
            "text": None,
            "image_path": None,
        }
    )

    with pytest.raises(PreflightError, match="word stimulus event has an inconsistent payload"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


def test_preflight_rejects_unknown_stimulus_modality(sample_project, sample_project_root) -> None:
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="faces-run",
    )
    run_spec.stimulus_sequence[0] = run_spec.stimulus_sequence[0].model_copy(
        update={"stimulus_modality": "audio"}
    )

    with pytest.raises(PreflightError, match="unknown modality"):
        preflight_run_spec(sample_project_root, run_spec, engine=_PreflightEngine())


@pytest.mark.parametrize("starts,oddball", [((56, 56), 55), ((56, 57), 57), ((201, 57), 201)])
def test_trigger_map_must_survive_toolbox_import(
    multi_condition_project, multi_condition_project_root, starts, oddball,
):
    from fpvs_studio.core.compiler import CompileError
    from fpvs_studio.core.project_config import ProjectConfigError, export_project_config
    from fpvs_studio.core.validation import validate_project

    project, root = multi_condition_project, multi_condition_project_root
    project.settings.triggers.allow_nonstandard_oddball_trigger_code = oddball != 55
    project.settings.triggers.oddball_trigger_code = oddball
    for condition, code in zip(project.conditions, (*starts, 3, 4), strict=True):
        condition.trigger_code = code
    assert not validate_project(project, refresh_hz=60).is_valid
    with pytest.raises(CompileError, match="(?i)trigger code"):
        compile_session_plan(project, project_root=root, refresh_hz=60)
    with pytest.raises(ProjectConfigError, match="(?i)trigger code"):
        export_project_config(project, root)
    for condition, code in zip(project.conditions, (54, 56, 3, 4), strict=True):
        condition.trigger_code = code
    assert validate_project(project, refresh_hz=60).is_valid
    assert export_project_config(project, root).toolbox.oddball_trigger_code == oddball


def test_frozen_session_rejects_conflicting_starts_but_allows_repeated_runs(
    multi_condition_project, multi_condition_project_root,
):
    project, root = multi_condition_project, multi_condition_project_root
    for index, condition in enumerate(project.conditions, 1):
        condition.trigger_code = index
    plan = compile_session_plan(project, project_root=root, random_seed=311, refresh_hz=60)
    options = {"experiment_test_mode": True, "verify_refresh_rate": False}
    preflight_session_plan(root, plan, engine=_PreflightEngine(), runtime_options=options)
    for entry in plan.ordered_entries():
        spec = entry.run_spec
        if spec.condition.trigger_code == 2:
            spec.condition.trigger_code = 1
            next(e for e in spec.trigger_events if e.label == "condition_start").code = 1
    with pytest.raises(PreflightError, match="(?i)trigger code"):
        preflight_session_plan(root, plan, engine=_PreflightEngine(), runtime_options=options)


@pytest.mark.parametrize("label", [
    "condition_start", "oddball_onset", "base_onset", "fixation_lead_in",
])
def test_repeat_cannot_switch_the_marker_code_between_blocks(
    multi_condition_project, multi_condition_project_root, label,
):
    project = multi_condition_project
    project.settings.triggers.marker_mode = "every_image"
    project.settings.triggers.fixation_lead_in_code = 101
    project.settings.presentation.pre_stream_fixation_seconds = 2
    project.settings.fixation_task.enabled = False
    for index, condition in enumerate(project.conditions):
        condition.base_trigger_code = 21 + index
        condition.oddball_cycle_repeats_per_sequence = 4
    root = multi_condition_project_root
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=201)
    options = {"experiment_test_mode": True, "verify_refresh_rate": False}
    preflight_session_plan(root, plan, engine=_PreflightEngine(), runtime_options=options)
    spec = plan.ordered_entries()[-1].run_spec
    for event in spec.trigger_events:
        if event.label == label:
            event.code = 202
    if label == "condition_start":
        spec.condition.trigger_code = 202
    with pytest.raises(PreflightError, match="Trigger code"):
        preflight_session_plan(root, plan, engine=_PreflightEngine(), runtime_options=options)


def test_frozen_run_rejects_custom_oddball_sharing_start(sample_project, sample_project_root):
    from fpvs_studio.runtime.recording import validate_recording_trigger_schedule

    sample_project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    sample_project.settings.triggers.oddball_trigger_code = 201
    spec = compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)
    validate_recording_trigger_schedule(spec, {"experiment_test_mode": True})
    spec.condition.trigger_code = 201
    next(e for e in spec.trigger_events if e.label == "condition_start").code = 201
    with pytest.raises(ValueError, match="201"):
        validate_recording_trigger_schedule(spec, {"experiment_test_mode": True})


def test_legacy_trigger_group_can_be_repaired_one_start_at_a_time(multi_condition_project):
    from fpvs_studio.core.trigger_codes import require_available_codes

    project = multi_condition_project
    for condition in project.conditions[:3]:
        condition.trigger_code = 56
    partial = project.model_copy(deep=True)
    partial.conditions[0].trigger_code = 57
    partial.conditions[1].name = "Renamed"
    require_available_codes(partial, project)
    with pytest.raises(ValueError, match="56"):
        require_available_codes(partial)
    partial.conditions[3].trigger_code = 56
    with pytest.raises(ValueError, match="56"):
        require_available_codes(partial, project)
    partial.conditions[3].trigger_code = 4
    partial.conditions[1].trigger_code = 60
    require_available_codes(partial)
