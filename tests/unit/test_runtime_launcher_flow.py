"""Runtime launcher boundary tests."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.platform_adapters import windows_runtime
from tests.unit.runtime_launcher_helpers import (
    PARTICIPANT_NUMBER,
    StubEngine,
    _read_csv_rows,
)

from fpvs_studio.core.compiler import compile_run_spec, compile_session_plan
from fpvs_studio.core.enums import InterConditionMode, RunMode
from fpvs_studio.core.execution import (
    FixationResponseRecord,
    FixationTargetOnsetRecord,
    ParticipantMetadata,
    RunExecutionSummary,
    RuntimeMetadata,
)
from fpvs_studio.core.models import DisplayValidationReport
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.serialization import read_json_file
from fpvs_studio.core.session_plan import SessionBlock, SessionPlan
from fpvs_studio.engines.base import FixationTutorialAttemptResult
from fpvs_studio.engines.registry import register_engine, unregister_engine
from fpvs_studio.runtime.display_mode import NativeDisplayMode
from fpvs_studio.runtime.launcher import (
    LaunchSettings,
    launch_run,
    launch_session,
)
from fpvs_studio.runtime.preflight import PreflightError
from fpvs_studio.runtime.run_worker import (
    _fixation_rt_scoring_source,
    _pick_session_runtime_metadata,
)
from fpvs_studio.triggers.base import TriggerBackend


@pytest.fixture(autouse=True)
def _stable_native_display_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    windows_runtime(monkeypatch)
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


@pytest.mark.parametrize(
    ("selected_hz", "measured_hz", "compiled_hz", "failure"),
    [
        (100, 100.01, 100, None),
        (240, 239.99, 240, None),
        (100, 240, 100, "PsychoPy observed"),
        (100, 100, 240, "compiled session expects 240 Hz"),
    ],
)
def test_mixed_rate_session_probes_only_the_selected_monitor_before_all_conditions(
    monkeypatch, multi_condition_project, sample_project_root,
    selected_hz, measured_hz, compiled_hz, failure,
):
    from fpvs_studio.runtime import display_refresh, launcher

    selected = r"\\.\DISPLAY2"
    mode = NativeDisplayMode("Windows", selected, selected_hz, "QueryDisplayConfig", True)
    native_reads = []
    probes = []
    captures = {"measured_refresh_hz": measured_hz}

    def native(name):
        native_reads.append(name)
        return mode

    class DisplayEngine(StubEngine):
        @property
        def engine_id(self):
            return "psychopy"

        def measure_refresh_hz(self, *, runtime_options=None):
            probes.append(runtime_options["display_device_name"])
            return super().measure_refresh_hz(runtime_options=runtime_options)

    monkeypatch.setattr(display_refresh, "query_native_display_mode", native)
    monkeypatch.setattr(display_refresh, "query_primary_native_display_mode",
                        lambda: pytest.fail("Primary monitor queried for a secondary launch"))
    monkeypatch.setattr(launcher, "create_engine", lambda _: DisplayEngine(captures))
    multi_condition_project.settings.session.block_count = 1
    multi_condition_project.settings.protocol.base_hz = 5.0
    plan = compile_session_plan(
        multi_condition_project, project_root=sample_project_root,
        refresh_hz=compiled_hz, random_seed=810,
    )
    original = plan.model_dump_json()
    assert all(entry.run_spec.display.frames_per_stimulus == compiled_hz // 5
               for entry in plan.ordered_entries())

    def launch():
        launch_session(
            sample_project_root, plan, participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                display_device_name=selected, experiment_test_mode=True, serial_enabled=False,
                verify_refresh_rate=True,
            ),
        )

    if failure:
        with pytest.raises(PreflightError, match=failure):
            launch()
        assert "open_count" not in captures and "run_ids" not in captures
    else:
        launch()
        assert len(captures["run_ids"]) == 4
        assert captures["runtime_options"]["display_device_name"] == selected
        assert captures["runtime_options"]["verified_display_mode"] == mode
    assert plan.model_dump_json() == original
    assert native_reads == probes == [selected]
    assert captures["refresh_measurement_count"] == 1


def test_runtime_launcher_dispatches_runspec_to_registered_engine(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub", lambda: StubEngine(captures))
    try:
        run_spec = compile_run_spec(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            run_id="faces-run",
        )

        summary = launch_run(
            sample_project_root,
            run_spec,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub",
            ),
        )
    finally:
        unregister_engine("stub")

    assert captures["refresh_measurement_count"] == 1
    assert captures["open_count"] == 1
    assert captures["close_count"] == 1
    assert captures["transitions"] == [
        {
            "heading": "Condition 1 of 1",
            "body": None,
            "countdown_seconds": None,
            "continue_key": "space",
            "continue_prompt": "Press Space to begin.",
        }
    ]
    assert captures["run_ids"] == ["faces-run"]
    assert captures["runtime_options"] == {
        "engine_name": "stub",
        "fullscreen": True,
        "display_index": None,
        "serial_enabled": False,
        "experiment_test_mode": True,
        "serial_port": "COM3",
        "serial_baudrate": 115200,
        "serial_pulse_width_ms": 10,
        "serial_reset_code": None,
        "serial_reset_delay_ms": 5,
        "recording_backend": None,
        "recording_selection_source": "local_settings",
        "unicorn_udp_port": 1000,
        "brainproducts_serial_port": "COM3",
        "brainproducts_parallel_address": None,
        "brainproducts_pulse_width_ms": 10,
        "brainproducts_amplifier": None,
        "brainproducts_sampling_rate_hz": None,
        "recording_operator_confirmed": False,
        "recording_association": None,
        "recorder_version": None,
            "strict_timing": True,
            "strict_timing_warmup": True,
            "verify_refresh_rate": True,
        "verify_graphics_memory": True,
        "timing_miss_threshold_multiplier": 1.5,
        "timing_warmup_frames": 36,
        "completion_screen_seconds": 0.5,
        "windowed_size_px": (1280, 720),
        "export_mode": "full",
        "pilot_mode": False,
    }
    assert summary.output_dir == "runs/faces-run"
    assert summary.participant_number == PARTICIPANT_NUMBER
    assert summary.warnings == []
    assert summary.runtime_metadata is not None
    assert summary.run_mode is RunMode.SESSION
    assert summary.runtime_metadata.test_mode is True
    assert summary.runtime_metadata.fixation_rt_scoring_source == "not_applicable"
    assert summary.trigger_log[0].label == "condition_start"
    assert (sample_project_root / "runs" / "faces-run" / "runspec.json").is_file()
    assert (sample_project_root / "runs" / "faces-run" / "run_summary.json").is_file()
    assert (sample_project_root / "runs" / "faces-run" / "runtime_metadata.json").is_file()
    assert (sample_project_root / "runs" / "faces-run" / "fixation_events.csv").is_file()
    assert (sample_project_root / "runs" / "faces-run" / "trigger_log.csv").is_file()
    exported_run_summary = read_json_file(
        sample_project_root / "runs" / "faces-run" / "run_summary.json",
        RunExecutionSummary,
    )
    assert exported_run_summary.participant_number == PARTICIPANT_NUMBER

    exported_display_report = read_json_file(
        sample_project_root / "runs" / "faces-run" / "display_report.json",
        DisplayValidationReport,
    )
    exported_fixation_rows = _read_csv_rows(
        sample_project_root / "runs" / "faces-run" / "fixation_events.csv"
    )
    exported_response_rows = _read_csv_rows(
        sample_project_root / "runs" / "faces-run" / "responses.csv"
    )
    exported_trigger_rows = _read_csv_rows(
        sample_project_root / "runs" / "faces-run" / "trigger_log.csv"
    )

    assert exported_display_report.compatible is True
    assert exported_display_report.frames_per_cycle == run_spec.display.frames_per_stimulus
    assert len(exported_fixation_rows) == len(run_spec.fixation_events)
    assert exported_fixation_rows[0]["event_index"] == "0"
    assert exported_fixation_rows[0]["start_frame"] == str(run_spec.fixation_events[0].start_frame)
    assert exported_fixation_rows[0]["duration_frames"] == str(
        run_spec.fixation_events[0].duration_frames
    )
    assert exported_fixation_rows[0]["outcome"] == "hit"
    assert exported_fixation_rows[0]["rt_scoring_source"] == "not_applicable"
    assert exported_response_rows[0]["matched_event_index"] == "0"
    assert exported_response_rows[0]["correct"] == "True"
    assert exported_response_rows[0]["rt_scoring_source"] == "not_applicable"
    assert [row["label"] for row in exported_trigger_rows] == [
        trigger_event.label for trigger_event in run_spec.trigger_events
    ]
    assert all(row["status"] == "skipped_disabled" for row in exported_trigger_rows)


def test_launch_run_records_hardware_timestamp_fixation_scoring_source(
    sample_project,
    sample_project_root,
) -> None:
    class TimestampedStubEngine(StubEngine):
        def run_condition(
            self,
            run_spec: RunSpec,
            project_root: Path,
            *,
            runtime_options: Mapping[str, object] | None = None,
            trigger_backend: TriggerBackend | None = None,
        ) -> RunExecutionSummary:
            summary = super().run_condition(
                run_spec,
                project_root,
                runtime_options=runtime_options,
                trigger_backend=trigger_backend,
            )
            return summary.model_copy(
                update={
                    "fixation_target_onsets": [
                        FixationTargetOnsetRecord(
                            event_index=event.event_index,
                            frame_index=event.start_frame,
                            time_s=event.start_frame / run_spec.display.refresh_hz,
                        )
                        for event in run_spec.fixation_events
                    ]
                }
            )

    sample_project.settings.fixation_task.accuracy_task_enabled = True
    captures: dict[str, object] = {}
    register_engine("stub-hardware-timestamps", lambda: TimestampedStubEngine(captures))
    try:
        run_spec = compile_run_spec(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            run_id="faces-run",
        )

        summary = launch_run(
            sample_project_root,
            run_spec,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-hardware-timestamps",
            ),
        )
    finally:
        unregister_engine("stub-hardware-timestamps")

    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.fixation_rt_scoring_source == "hardware_timestamp"
    assert all(
        result.target_onset_time_s is not None for result in summary.fixation_responses
    )
    output_dir = sample_project_root / "runs" / "faces-run"
    assert {
        row["rt_scoring_source"] for row in _read_csv_rows(output_dir / "fixation_events.csv")
    } == {"hardware_timestamp"}
    assert {
        row["rt_scoring_source"] for row in _read_csv_rows(output_dir / "responses.csv")
    } == {"hardware_timestamp"}


def test_fixation_rt_provenance_does_not_overstate_pre_scored_frame_rt(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.settings.fixation_task.accuracy_task_enabled = True
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="pre-scored-frame-rt",
    )
    fixation_event = run_spec.fixation_events[0]
    pre_scored_result = FixationResponseRecord(
        event_index=fixation_event.event_index,
        start_frame=fixation_event.start_frame,
        duration_frames=fixation_event.duration_frames,
        responded=True,
        first_response_key=run_spec.fixation.response_key,
        response_frame=fixation_event.start_frame,
        response_time_s=1.0,
        target_onset_time_s=0.5,
        rt_frames=0,
        rt_s=None,
        outcome="hit",
    )

    assert _fixation_rt_scoring_source(run_spec, [pre_scored_result]) == "frame_fallback"


def test_launch_session_runs_all_entries_with_stub_engine_and_reuses_session_window(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-session", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        summary = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-session",
            ),
        )
    finally:
        unregister_engine("stub-session")

    assert captures["refresh_measurement_count"] == 1
    assert captures["open_count"] == 1
    assert captures["close_count"] == 1
    assert captures["run_ids"] == [entry.run_id for entry in session_plan.ordered_entries()]
    assert len(captures["transitions"]) == session_plan.total_runs
    assert all(item["countdown_seconds"] is None for item in captures["transitions"])
    assert all(item["continue_key"] == "space" for item in captures["transitions"])
    assert all(
        item["continue_prompt"] == "Press Space to begin." for item in captures["transitions"]
    )
    assert captures.get("block_breaks", []) == []
    assert captures["completion_screens"] == [
        {
            "completed_condition_count": session_plan.total_runs,
            "total_condition_count": session_plan.total_runs,
            "was_aborted": False,
        }
    ]
    assert summary.completed_condition_count == session_plan.total_runs
    assert summary.output_dir == f"runs/P{PARTICIPANT_NUMBER}_session01"
    assert summary.participant_number == PARTICIPANT_NUMBER
    assert all(
        run_result.participant_number == PARTICIPANT_NUMBER for run_result in summary.run_results
    )
    assert summary.realized_block_orders == [block.condition_order for block in session_plan.blocks]
    assert summary.output_dir is not None
    session_output_dir = multi_condition_project_root / Path(summary.output_dir)
    assert (session_output_dir / "session_plan.json").is_file()
    assert (session_output_dir / "session_summary.json").is_file()
    assert (session_output_dir / "runtime_metadata.json").is_file()
    first_run_dir = session_output_dir / session_plan.ordered_entries()[0].run_id
    assert (first_run_dir / "runspec.json").is_file()
    assert (first_run_dir / "run_summary.json").is_file()


def test_launch_session_keeps_condition_titles_internal_on_transition_screens(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.session.show_condition_title_on_screen = True
    captures: dict[str, object] = {}
    register_engine("stub-hidden-condition-titles", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-hidden-condition-titles",
            ),
        )
    finally:
        unregister_engine("stub-hidden-condition-titles")

    headings = [item["heading"] for item in captures["transitions"]]
    assert headings == [
        f"Condition {index + 1} of {session_plan.total_runs}"
        for index in range(session_plan.total_runs)
    ]
    assert all(": " not in heading for heading in headings)


def test_launch_session_runs_participant_tutorial_once_before_first_transition(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.enabled = True
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    multi_condition_project.settings.fixation_task.participant_tutorial_enabled = True
    captures: dict[str, object] = {
        "tutorial_attempt_results": [
            FixationTutorialAttemptResult(hit=True, reaction_time_s=0.31),
            FixationTutorialAttemptResult(hit=True, reaction_time_s=0.29),
            FixationTutorialAttemptResult(hit=True, reaction_time_s=0.27),
        ]
    }
    register_engine("stub-tutorial", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        summary = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-tutorial",
            ),
        )
    finally:
        unregister_engine("stub-tutorial")

    ordered_entries = session_plan.ordered_entries()
    assert summary.aborted is False
    assert captures["tutorial_attempts"] == [
        {
            "run_id": ordered_entries[0].run_id,
            "target_delay_seconds": 1.0,
        },
        {
            "run_id": ordered_entries[0].run_id,
            "target_delay_seconds": 1.0,
        },
        {
            "run_id": ordered_entries[0].run_id,
            "target_delay_seconds": 1.0,
        },
    ]
    assert captures["run_ids"] == [entry.run_id for entry in ordered_entries]
    transitions = captures["transitions"]
    assert transitions[0]["heading"] == "Participant tutorial"
    assert transitions[1]["heading"] == "Great job! Let's try this again."
    assert transitions[2]["heading"].startswith("Great! Let's practice one more time")
    assert transitions[3]["heading"] == "Tutorial complete."
    assert transitions[4]["heading"].startswith("Condition 1 of")


def test_launch_session_uses_accessible_fixation_colors_for_colorblind_participants(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.enabled = True
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    multi_condition_project.settings.fixation_task.participant_tutorial_enabled = True
    captures: dict[str, object] = {}
    register_engine("stub-accessible-fixation", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        summary = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            participant_metadata=ParticipantMetadata(colorblind=True),
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-accessible-fixation",
            ),
        )
    finally:
        unregister_engine("stub-accessible-fixation")

    accessible_colors = ("#FFFFFF", "#D55E00")
    assert summary.participant_metadata.colorblind is True
    assert captures["tutorial_fixation_colors"] == [
        accessible_colors,
        accessible_colors,
        accessible_colors,
    ]
    assert captures["condition_fixation_colors"] == [
        accessible_colors for _entry in session_plan.ordered_entries()
    ]
    tutorial_body = captures["transitions"][0]["body"]
    assert "when the cross changes colors" in tutorial_body
    assert "white" not in tutorial_body
    assert "vermillion" not in tutorial_body


def test_launch_session_keeps_authored_fixation_colors_when_colorblind_is_no(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.enabled = True
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    captures: dict[str, object] = {}
    register_engine("stub-standard-fixation", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        summary = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            participant_metadata=ParticipantMetadata(colorblind=False),
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-standard-fixation",
            ),
        )
    finally:
        unregister_engine("stub-standard-fixation")

    authored_colors = (
        session_plan.ordered_entries()[0].run_spec.fixation.default_color,
        session_plan.ordered_entries()[0].run_spec.fixation.target_color,
    )
    assert summary.participant_metadata.colorblind is False
    assert authored_colors == ("#0000FF", "#FF0000")
    assert captures["condition_fixation_colors"] == [
        authored_colors for _entry in session_plan.ordered_entries()
    ]


def test_launch_session_skips_participant_tutorial_when_disabled(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.enabled = True
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    multi_condition_project.settings.fixation_task.participant_tutorial_enabled = False
    captures: dict[str, object] = {}
    register_engine("stub-no-tutorial", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-no-tutorial",
            ),
        )
    finally:
        unregister_engine("stub-no-tutorial")

    assert captures.get("tutorial_attempts") is None
    assert captures["transitions"][0]["heading"].startswith("Condition 1 of")


def test_launch_session_tutorial_miss_keeps_total_hit_progress_before_condition_start(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.enabled = True
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    multi_condition_project.settings.fixation_task.participant_tutorial_enabled = True
    captures: dict[str, object] = {
        "tutorial_attempt_results": [
            FixationTutorialAttemptResult(hit=True, reaction_time_s=0.30),
            FixationTutorialAttemptResult(hit=False),
            FixationTutorialAttemptResult(hit=True, reaction_time_s=0.28),
            FixationTutorialAttemptResult(hit=True, reaction_time_s=0.26),
        ]
    }
    register_engine("stub-tutorial-miss", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-tutorial-miss",
            ),
        )
    finally:
        unregister_engine("stub-tutorial-miss")

    transitions = captures["transitions"]
    correction = [
        transition
        for transition in transitions
        if transition["heading"].startswith("Please press the response key")
    ]
    assert len(correction) == 1
    assert correction[0]["countdown_seconds"] == 5.0
    final_screen = next(
        transition for transition in transitions if transition["heading"] == "Tutorial complete."
    )
    assert "Your tutorial accuracy was 75% (3/4)." in final_screen["body"]
    assert transitions[-session_plan.total_runs]["heading"].startswith("Condition 1 of")


def test_launch_session_tutorial_shows_reminder_after_repeated_misses(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.enabled = True
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    multi_condition_project.settings.fixation_task.participant_tutorial_enabled = True
    captures: dict[str, object] = {
        "tutorial_attempt_results": [
            *[FixationTutorialAttemptResult(hit=False) for _index in range(5)],
            FixationTutorialAttemptResult(hit=True, reaction_time_s=0.28),
            FixationTutorialAttemptResult(hit=True, reaction_time_s=0.26),
            FixationTutorialAttemptResult(hit=True, reaction_time_s=0.24),
        ]
    }
    register_engine("stub-tutorial-reminder", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        summary = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-tutorial-reminder",
            ),
        )
    finally:
        unregister_engine("stub-tutorial-reminder")

    transitions = captures["transitions"]
    reminder = next(
        transition
        for transition in transitions
        if transition["heading"] == "Let's pause for a quick reminder."
    )
    assert reminder["continue_prompt"] == "Press Space to try the practice again."
    assert "Please keep your eyes on the cross in the center of the screen." in reminder["body"]
    assert "When the cross changes colors, press Space as quickly as you can." in reminder["body"]
    assert "Only press when the center cross changes colors." in reminder["body"]
    assert "please ask the researcher now" in reminder["body"]
    assert "picture" not in reminder["body"].lower()
    assert "Researcher check" not in [transition["heading"] for transition in transitions]
    assert summary.warnings == []
    assert captures["run_ids"] == [entry.run_id for entry in session_plan.ordered_entries()]


def test_launch_session_tutorial_researcher_check_allows_continuing_after_ten_misses(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.enabled = True
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    multi_condition_project.settings.fixation_task.participant_tutorial_enabled = True
    captures: dict[str, object] = {
        "tutorial_attempt_results": [
            FixationTutorialAttemptResult(hit=False) for _index in range(10)
        ]
    }
    register_engine("stub-tutorial-researcher-check", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        summary = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-tutorial-researcher-check",
            ),
        )
    finally:
        unregister_engine("stub-tutorial-researcher-check")

    transitions = captures["transitions"]
    researcher_check = next(
        transition for transition in transitions if transition["heading"] == "Researcher check"
    )
    assert "without completing the tutorial" in researcher_check["body"]
    assert "press Escape to abort this launch" in researcher_check["body"]
    assert researcher_check["continue_prompt"] == (
        "Researcher: press Space to continue, or Escape to abort."
    )
    assert all(
        transition["heading"] != "Tutorial complete." for transition in transitions
    )
    assert summary.aborted is False
    assert any("did not complete the fixation tutorial" in item for item in summary.warnings)
    assert captures["run_ids"] == [entry.run_id for entry in session_plan.ordered_entries()]


def test_launch_session_aborts_before_playback_when_tutorial_attempt_aborts(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.enabled = True
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    multi_condition_project.settings.fixation_task.participant_tutorial_enabled = True
    captures: dict[str, object] = {
        "tutorial_attempt_results": [FixationTutorialAttemptResult(hit=False, aborted=True)]
    }
    register_engine("stub-tutorial-abort", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=99,
        )

        summary = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-tutorial-abort",
            ),
        )
    finally:
        unregister_engine("stub-tutorial-abort")

    assert summary.aborted is True
    assert summary.abort_reason == "Session aborted during the participant tutorial."
    assert captures.get("run_ids") is None


def test_launch_session_reuses_participant_number_with_incremented_output_labels(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-participant-folders", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=401,
        )
        summary_1 = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-participant-folders",
            ),
        )
        summary_2 = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-participant-folders",
            ),
        )
        summary_3 = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-participant-folders",
            ),
        )
    finally:
        unregister_engine("stub-participant-folders")

    assert captures["refresh_measurement_count"] == 3
    assert summary_1.output_dir == f"runs/P{PARTICIPANT_NUMBER}_session01"
    assert summary_2.output_dir == f"runs/P{PARTICIPANT_NUMBER}_session02"
    assert summary_3.output_dir == f"runs/P{PARTICIPANT_NUMBER}_session03"
    assert summary_1.output_dir is not None
    assert summary_2.output_dir is not None
    assert summary_3.output_dir is not None
    assert (
        multi_condition_project_root / Path(summary_1.output_dir) / "session_summary.json"
    ).is_file()
    assert (
        multi_condition_project_root / Path(summary_2.output_dir) / "session_summary.json"
    ).is_file()
    assert (
        multi_condition_project_root / Path(summary_3.output_dir) / "session_summary.json"
    ).is_file()


def test_session_launch_ignores_legacy_fixed_break_transition_path(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    captures: dict[str, object] = {}
    multi_condition_project.settings.session.inter_condition_mode = InterConditionMode.FIXED_BREAK
    multi_condition_project.settings.session.inter_condition_break_seconds = 5.0
    register_engine("stub-fixed-break", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=13,
        )

        launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-fixed-break",
            ),
        )
    finally:
        unregister_engine("stub-fixed-break")

    assert all(item["countdown_seconds"] is None for item in captures["transitions"])
    assert all(item["continue_key"] == "space" for item in captures["transitions"])
    assert all(
        item["continue_prompt"] == "Press Space to begin." for item in captures["transitions"]
    )


def test_session_launch_forces_space_transition_key(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    captures: dict[str, object] = {}
    multi_condition_project.settings.session.inter_condition_mode = (
        InterConditionMode.MANUAL_CONTINUE
    )
    multi_condition_project.settings.session.continue_key = "return"
    register_engine("stub-manual", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=14,
        )

        launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-manual",
            ),
        )
    finally:
        unregister_engine("stub-manual")

    assert all(item["countdown_seconds"] is None for item in captures["transitions"])
    assert all(item["continue_key"] == "space" for item in captures["transitions"])
    assert all(
        item["continue_prompt"] == "Press Space to begin." for item in captures["transitions"]
    )


@pytest.mark.parametrize("test_mode,pilot_mode", [(True, False), (False, True)])
def test_single_run_launch_aborts_before_playback_when_start_screen_is_cancelled(
    sample_project,
    sample_project_root,
    test_mode,
    pilot_mode,
) -> None:
    captures: dict[str, object] = {"abort_on_transition": True}
    register_engine("stub-start-abort", lambda: StubEngine(captures))
    try:
        run_spec = compile_run_spec(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            run_id="faces-run",
        )

        summary = launch_run(
            sample_project_root,
            run_spec,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=test_mode, pilot_mode=pilot_mode, serial_enabled=False,
                engine_name="stub-start-abort",
            ),
        )
    finally:
        unregister_engine("stub-start-abort")

    assert summary.aborted is True
    assert summary.abort_reason == "Run aborted during the start screen."
    assert summary.runtime_metadata.test_mode is test_mode
    assert summary.runtime_metadata.pilot_mode is pilot_mode
    assert summary.completed_frames == 0
    assert "run_ids" not in captures
    assert (sample_project_root / "runs" / "faces-run" / "run_summary.json").is_file()


def test_historical_session_launch_preserves_manual_inter_block_breaks(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-block-break", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=17,
        )
        # Historical compiled block plans remain executable without recompilation.
        entries = session_plan.ordered_entries()
        midpoint = len(entries) // 2
        blocks = []
        for block_index, group in enumerate((entries[:midpoint], entries[midpoint:])):
            historical_entries = [entry.model_copy(update={
                "block_index": block_index, "index_within_block": index,
                "condition_presentation_index": None, "condition_presentation_count": None,
                "run_spec": entry.run_spec.model_copy(update={
                    "randomization": None, "schema_version": "1.1.0",
                }),
            }) for index, entry in enumerate(group)]
            blocks.append(SessionBlock(
                block_index=block_index, entries=historical_entries,
                condition_order=[entry.condition_id for entry in historical_entries],
            ))
        session_plan = SessionPlan.model_validate(session_plan.model_copy(update={
            "schema_version": "1.2.0", "ordering_policy": None, "blocks": blocks,
            "block_count": 2,
            "randomization_mode": None, "randomization_seeds": None,
            "randomization_algorithm_version": None,
        }).model_dump())

        launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-block-break",
            ),
        )
    finally:
        unregister_engine("stub-block-break")

    assert captures["block_breaks"] == [
        {
            "completed_block_index": 0,
            "total_block_count": 2,
            "next_block_index": 1,
        }
    ]


def test_session_launch_passes_condition_instructions_to_transition_screens(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-instructions", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=15,
        )

        launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-instructions",
            ),
        )
    finally:
        unregister_engine("stub-instructions")

    bodies = [item["body"] for item in captures["transitions"]]
    assert all("Instructions for condition" in body for body in bodies)


def test_session_launch_preserves_instruction_text_verbatim(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    captures: dict[str, object] = {}
    exact_text = "testing this, why is this happening"
    multi_condition_project.conditions[0].instructions = exact_text
    register_engine("stub-verbatim", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=16,
        )

        launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-verbatim",
            ),
        )
    finally:
        unregister_engine("stub-verbatim")

    indices = [index for index, entry in enumerate(session_plan.ordered_entries())
               if entry.condition_id == multi_condition_project.conditions[0].condition_id]
    assert indices
    assert all(captures["condition_instructions"][index] == exact_text for index in indices)
    assert all(captures["transitions"][index]["body"].startswith(f"{exact_text}\n\n")
               for index in indices)


def test_session_launch_preflight_rejects_missing_assets_before_engine_run(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-preflight", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=21,
        )
        missing_path = sample_project_root / Path(
            session_plan.ordered_entries()[0].run_spec.stimulus_sequence[0].image_path
        )
        missing_path.unlink()

        with pytest.raises(PreflightError, match="referenced assets are missing"):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    experiment_test_mode=True, serial_enabled=False,
                    engine_name="stub-preflight",
                ),
            )
    finally:
        unregister_engine("stub-preflight")

    assert "run_ids" not in captures


def test_session_launch_preflight_rejects_invalid_timing_before_engine_run(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-invalid", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=22,
        )
        # Keep the visit and run refresh rates aligned to exercise the compiled frame grid.
        session_plan.refresh_hz = 120.0
        for entry in session_plan.ordered_entries():
            entry.run_spec.display.refresh_hz = 120.0

        with pytest.raises(PreflightError, match="compiled frames_per_stimulus"):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    experiment_test_mode=True, serial_enabled=False,
                    engine_name="stub-invalid",
                ),
            )
    finally:
        unregister_engine("stub-invalid")

    assert "run_ids" not in captures


def test_session_launch_blocks_when_detected_resolution_differs_from_project_settings(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {"current_display_size_px": (3440, 1440)}
    register_engine("stub-resolution-mismatch", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=23,
        )
        session_plan.blocks[0].entries[0].run_spec.display.screen_width_px = 1920
        session_plan.blocks[0].entries[0].run_spec.display.screen_height_px = 1080
        session_plan.blocks[0].entries[0].run_spec.display.use_current_screen_resolution = False

        with pytest.raises(PreflightError, match="3440x1440 resolution"):
            launch_session(
                sample_project_root,
                session_plan,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                    engine_name="stub-resolution-mismatch",
                ),
            )
    finally:
        unregister_engine("stub-resolution-mismatch")

    assert captures["open_count"] == 1
    assert captures["close_count"] == 1
    assert "run_ids" not in captures


@pytest.mark.parametrize("port", ["COM3", "COM9"])
def test_launch_run_checks_serial_port_before_engine_session(
    monkeypatch,
    sample_project,
    sample_project_root,
    port,
) -> None:
    def unavailable_serial(**kwargs: object) -> None:
        assert kwargs["port"] == port
        raise FileNotFoundError("port unavailable")

    captures: dict[str, object] = {}
    monkeypatch.setattr(
        "fpvs_studio.triggers.serial_backend._load_serial_module",
        lambda: SimpleNamespace(
            Serial=unavailable_serial,
            EIGHTBITS=8,
            PARITY_NONE="N",
            STOPBITS_ONE=1,
        ),
    )
    register_engine("stub-serial-preflight", lambda: StubEngine(captures))
    try:
        run_spec = compile_run_spec(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            run_id="faces-run",
        )

        with pytest.raises(PreflightError) as error:
            launch_run(
                sample_project_root,
                run_spec,
                participant_number=PARTICIPANT_NUMBER,
                launch_settings=LaunchSettings(
                    engine_name="stub-serial-preflight",
                    serial_enabled=True,
                    serial_port=port,
                ),
            )
        assert f"BioSemi trigger port {port} was not found." in str(error.value)
        assert "USB Trigger Interface" in str(error.value)
        assert "Device Manager" in str(error.value)
        assert "port unavailable" in str(error.value).partition("Details:")[2]
        assert "test mode" not in str(error.value).lower()
        assert isinstance(error.value.__cause__.__cause__, FileNotFoundError)
    finally:
        unregister_engine("stub-serial-preflight")

    assert "open_count" not in captures
    assert "run_ids" not in captures


def test_launch_run_exports_aborted_summary_when_serial_write_fails(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    class _FailingWriteSerialBackend(TriggerBackend):
        emits_hardware_triggers = True

        def __init__(self, *_args: object, **_kwargs: object) -> None:
            return None

        def connect(self) -> None:
            return None

        def send_trigger(self, code: int, **_kwargs: object) -> None:
            raise RuntimeError("write failed")

        def reset(self) -> None:
            return None

        def close(self) -> None:
            return None

    captures: dict[str, object] = {}
    monkeypatch.setattr("fpvs_studio.runtime.triggers.SerialBackend", _FailingWriteSerialBackend)
    register_engine("stub-serial-write-failure", lambda: StubEngine(captures))
    try:
        run_spec = compile_run_spec(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            run_id="faces-run",
        )

        summary = launch_run(
            sample_project_root,
            run_spec,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                engine_name="stub-serial-write-failure",
                serial_enabled=True,
                serial_port="COM3",
            ),
        )
    finally:
        unregister_engine("stub-serial-write-failure")

    assert summary.aborted is True
    assert summary.abort_reason == "Trigger output failed during condition playback: write failed"
    assert summary.trigger_log[0].status == "error"
    assert summary.trigger_log[0].message == "write failed"
    assert (sample_project_root / "runs" / "faces-run" / "run_summary.json").is_file()
    exported_trigger_rows = _read_csv_rows(
        sample_project_root / "runs" / "faces-run" / "trigger_log.csv"
    )
    assert exported_trigger_rows[0]["status"] == "error"
    assert exported_trigger_rows[0]["message"] == "write failed"


def test_session_launch_allows_detected_resolution_when_project_uses_current_screen(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {"current_display_size_px": (3440, 1440)}
    register_engine("stub-current-resolution", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            random_seed=24,
        )
        for entry in session_plan.ordered_entries():
            entry.run_spec.display.screen_width_px = 1920
            entry.run_spec.display.screen_height_px = 1080
            entry.run_spec.display.use_current_screen_resolution = True

        summary = launch_session(
            sample_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-current-resolution",
            ),
        )
    finally:
        unregister_engine("stub-current-resolution")

    assert captures["run_ids"] == [entry.run_id for entry in session_plan.ordered_entries()]
    assert summary.aborted is False


def test_launch_run_uses_session_mode_without_mode_gate(
    sample_project,
    sample_project_root,
) -> None:
    captures: dict[str, object] = {}
    register_engine("stub-session-mode", lambda: StubEngine(captures))
    try:
        run_spec = compile_run_spec(
            sample_project,
            refresh_hz=60.0,
            project_root=sample_project_root,
            run_id="faces-run",
        )

        summary = launch_run(
            sample_project_root,
            run_spec,
            participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-session-mode",
            ),
        )
    finally:
        unregister_engine("stub-session-mode")

    assert captures["run_ids"] == ["faces-run"]
    assert summary.run_mode is RunMode.SESSION
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.test_mode is True


def test_session_runtime_metadata_aggregates_two_conditions_conservatively() -> None:
    first = RunExecutionSummary(
        project_id="project",
        run_id="run-a",
        condition_id="condition-a",
        condition_name="Condition A",
        engine_name="psychopy",
        run_mode=RunMode.SESSION,
        runtime_metadata=RuntimeMetadata(
            engine_name="psychopy",
            graphics_readiness_status="ready",
            graphics_readiness_reasons=["first", "shared"],
            graphics_memory_estimated_gpu_bytes=100,
            graphics_memory_conservative_gpu_bytes=150,
            graphics_memory_budget_bytes=1_000,
            graphics_memory_usage_bytes=400,
            graphics_memory_headroom_bytes=600,
            graphics_system_available_bytes=4_000,
            condition_cache_unique_variant_count=5,
            condition_cache_gpu_synchronized=True,
            condition_cache_cleanup_succeeded=True,
            condition_cache_cleanup_failure_count=0,
            keyboard_backend="ptb",
            fixation_rt_scoring_source="hardware_timestamp",
        ),
    )
    second = RunExecutionSummary(
        project_id="project",
        run_id="run-b",
        condition_id="condition-b",
        condition_name="Condition B",
        engine_name="psychopy",
        run_mode=RunMode.SESSION,
        runtime_metadata=RuntimeMetadata(
            engine_name="psychopy",
            graphics_readiness_status="blocked",
            graphics_readiness_reasons=["shared", "second"],
            graphics_memory_estimated_gpu_bytes=200,
            graphics_memory_conservative_gpu_bytes=300,
            graphics_memory_budget_bytes=900,
            graphics_memory_usage_bytes=500,
            graphics_memory_headroom_bytes=400,
            graphics_system_available_bytes=3_000,
            condition_cache_unique_variant_count=7,
            condition_cache_gpu_synchronized=False,
            condition_cache_cleanup_succeeded=False,
            condition_cache_cleanup_failure_count=2,
            keyboard_backend="iohub",
            fixation_rt_scoring_source="frame_fallback",
        ),
    )

    metadata = _pick_session_runtime_metadata([first, second])

    assert metadata is not None
    assert metadata.graphics_readiness_status == "mixed"
    assert metadata.graphics_readiness_reasons == ["first", "shared", "second"]
    assert metadata.graphics_memory_estimated_gpu_bytes == 200
    assert metadata.graphics_memory_conservative_gpu_bytes == 300
    assert metadata.graphics_memory_budget_bytes == 900
    assert metadata.graphics_memory_usage_bytes == 500
    assert metadata.graphics_memory_headroom_bytes == 400
    assert metadata.graphics_system_available_bytes == 3_000
    assert metadata.condition_cache_unique_variant_count == 7
    assert metadata.condition_cache_gpu_synchronized is False
    assert metadata.condition_cache_cleanup_succeeded is False
    assert metadata.condition_cache_cleanup_failure_count == 2
    assert metadata.keyboard_backend == "mixed"
    assert metadata.fixation_rt_scoring_source == "mixed"


@pytest.mark.parametrize("images", [False, True])
def test_custom_tutorial_rounds_repeat_and_frozen_plan(
    multi_condition_project, multi_condition_project_root, images,
):
    from fpvs_studio.core.models import TutorialCross, TutorialSettings
    from fpvs_studio.engines.base import TaskEngineInput

    project, root = multi_condition_project, multi_condition_project_root
    fixation = project.settings.fixation_task
    fixation.enabled = fixation.accuracy_task_enabled = fixation.participant_tutorial_enabled = True
    before = compile_session_plan(project, refresh_hz=60, project_root=root, random_seed=99)
    assert "tutorial" not in before.ordered_entries()[0].run_spec.fixation.model_dump()
    fixation.tutorial = TutorialSettings(
        rounds=2, allow_repeat=True, instructions="Watch closely.",
        use_condition_images=images,
        cross=TutorialCross(default_color="#112233", target_color="#ABCDEF",
                            cross_size_px=41, line_width_px=5),
    )
    plan = compile_session_plan(project, refresh_hz=60, project_root=root, random_seed=99)
    plan = type(plan).model_validate_json(plan.model_dump_json())
    for old, new in zip(before.ordered_entries(), plan.ordered_entries(), strict=True):
        assert old.run_spec.fixation_events == new.run_spec.fixation_events
        assert old.run_spec.trigger_events == new.run_spec.trigger_events
        assert old.run_spec.stimulus_sequence == new.run_spec.stimulus_sequence
        assert new.run_spec.fixation.cross_size_px == fixation.cross_size_px
    outputs = {}
    choices = iter(["r", "gamepad-continue"])

    class Engine(StubEngine):
        def render_task_step(self, step, project_root):
            assert step.step_id == "repeat"
            return TaskEngineInput(key=next(choices))

        def run_fixation_tutorial_attempt(self, spec, **kwargs):
            assert spec.fixation.cross_size_px == 41
            assert kwargs.pop("project_root", None) == (root if images else None)
            return super().run_fixation_tutorial_attempt(spec, **kwargs)

    register_engine("custom-tutorial", lambda: Engine(outputs))
    try:
        summary = launch_session(
            root, plan, participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(experiment_test_mode=True, serial_enabled=False,
                                           engine_name="custom-tutorial"),
        )
    finally:
        unregister_engine("custom-tutorial")
    assert not summary.aborted
    assert outputs["tutorial_fixation_colors"] == [("#112233", "#ABCDEF")] * 9
    assert outputs["transitions"][0]["body"].startswith("Watch closely.")
    assert outputs["run_ids"] == [entry.run_id for entry in plan.ordered_entries()]


def test_bar_practice_followed_by_distractor_and_target_exports(
    multi_condition_project, multi_condition_project_root,
):
    from fpvs_studio.core.execution import ResponseRecord
    from fpvs_studio.core.models import PeripheralFixation, TutorialCross, TutorialSettings

    project, root = multi_condition_project, multi_condition_project_root
    fixation = project.settings.fixation_task
    fixation.accuracy_task_enabled = fixation.participant_tutorial_enabled = True
    fixation.peripheral = PeripheralFixation(layout="horizontal_bars", rule="both")
    fixation.tutorial = TutorialSettings(cross=TutorialCross(
        default_color="#112233", target_color="#ABCDEF", cross_size_px=41, line_width_px=5,
    ))
    plan = compile_session_plan(project, refresh_hz=60, project_root=root, random_seed=99)
    plan = SessionPlan.model_validate_json(plan.model_dump_json())
    practice = []
    outputs = {}

    class Engine(StubEngine):
        def run_fixation_tutorial_attempt(self, spec, *, practice_cue, **kwargs):
            assert spec.fixation.default_color != "#112233"
            practice.append(practice_cue.region)
            # Make a false alarm on the first single and then withhold on the retry.
            return FixationTutorialAttemptResult(hit=len(practice) <= 2)

        def run_condition(self, run_spec, project_root, **kwargs):
            summary = super().run_condition(run_spec, project_root, **kwargs)
            summary.response_log = [
                ResponseRecord(response_index=i, key="space", frame_index=event.start_frame + 1)
                for i, event in enumerate(run_spec.fixation_events)
            ]
            return summary

    register_engine("bar-practice", lambda: Engine(outputs))
    try:
        summary = launch_session(
            root, plan, participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False, engine_name="bar-practice",
            ),
        )
    finally:
        unregister_engine("bar-practice")
    assert not summary.aborted
    assert practice == ["both", "top", "top", "bottom"]
    assert "both bars" in outputs["transitions"][0]["body"]
    assert all("cross" not in str(screen) for screen in outputs["transitions"])
    for run in summary.run_results:
        stats = run.fixation_task_summary
        assert (stats.total_targets, stats.hit_count, stats.false_alarm_count) == (1, 1, 1)
        assert RunExecutionSummary.model_validate_json(run.model_dump_json()) == run
    paths = list((root / "runs").rglob("fixation_events.csv"))
    assert paths
    for path in paths:
        events = _read_csv_rows(path)
        presses = _read_csv_rows(path.with_name("responses.csv"))
        assert len(events) == len(presses) > 0
        for event, press in zip(events, presses, strict=True):
            assert event["cue_role"] == press["cue_role"]
            assert event["event_index"] == press["matched_event_index"]
            assert event["changed_region"] == press["changed_region"]
            if event["cue_role"] == "distractor":
                assert press["changed_region"] in {"top", "bottom"}
                assert press["outcome"] == event["outcome"] == "false_alarm"
                assert press["correct"].lower() == "false"
            else:
                assert press["changed_region"] == "both" and press["outcome"] == "hit"
