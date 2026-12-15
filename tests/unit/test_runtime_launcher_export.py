"""Runtime launcher boundary tests."""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path
from unittest.mock import Mock

import pytest
from openpyxl import load_workbook
from tests.unit.runtime_launcher_helpers import (
    PARTICIPANT_NUMBER,
    StubEngine,
    _read_csv_rows,
    _read_participant_summary_rows,
)

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.execution import (
    AcquisitionEvidence,
    FixationResponseRecord,
    FrameIntervalRecord,
    ParticipantMetadata,
    PlaybackCadence,
    ResponseRecord,
    RunExecutionSummary,
    RuntimeMetadata,
    SessionExecutionSummary,
    TriggerRecord,
)
from fpvs_studio.core.run_spec import StimulusEvent
from fpvs_studio.core.serialization import read_json_file, write_json_file
from fpvs_studio.engines.registry import register_engine, unregister_engine
from fpvs_studio.runtime.display_mode import NativeDisplayMode
from fpvs_studio.runtime.export_modes import EXPORT_MODE_COMPACT, EXPORT_MODE_FULL
from fpvs_studio.runtime.launcher import (
    LaunchSettings,
    launch_session,
)
from fpvs_studio.runtime.session_export import (
    GROUP_SUMMARY_XLSX_SHEET_NAME,
    SESSION_CONDITION_HISTORY_HEADER,
    _weighted_mean_rt_ms,
    ensure_participant_summary,
    refresh_participant_summary_if_stale,
    write_group_summary,
    write_participant_summary,
    write_run_artifacts,
    write_session_artifacts,
)
from fpvs_studio.triggers.base import TriggerBackend


@pytest.fixture(autouse=True)
def _stable_native_display_mode(monkeypatch: pytest.MonkeyPatch) -> None:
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
    "participant,test_mode,pilot_mode",
    [("0", True, False), ("009", False, True), ("009", False, False), ("00", False, False)],
    ids=["experiment-test", "pilot", "research", "admin-id-without-test-mode"],
)
def test_session_records_selected_launch_modes(
    sample_project, sample_project_root, monkeypatch, participant, test_mode, pilot_mode,
):
    plan = compile_session_plan(sample_project, refresh_hz=60, project_root=sample_project_root)
    serial = Mock(spec=TriggerBackend, backend_name="serial", emits_external_markers=True,
                  emits_hardware_triggers=True)
    monkeypatch.setattr("fpvs_studio.runtime.triggers.SerialBackend", Mock(return_value=serial))
    register_engine("stub-modes", lambda: StubEngine({}))
    try:
        summary = launch_session(
            sample_project_root, plan, participant_number=participant,
            launch_settings=LaunchSettings(
                engine_name="stub-modes", experiment_test_mode=test_mode, pilot_mode=pilot_mode,
                serial_enabled=not (test_mode or pilot_mode), export_mode=EXPORT_MODE_COMPACT,
            ),
        )
    finally:
        unregister_engine("stub-modes")
    assert summary.run_results
    for item in [summary, *summary.run_results]:
        assert item.runtime_metadata.test_mode is test_mode
        assert item.runtime_metadata.pilot_mode is pilot_mode
    workbook = load_workbook(sample_project_root / "logs/participant_summary.xlsx", read_only=True)
    try:
        rows = workbook["Fixation by Condition"].values
        headers = next(rows)
        records = [dict(zip(headers, values, strict=True)) for values in rows]
        assert records
        for record in records:
            assert record["Test Mode"] == ("Yes" if test_mode else "No")
            assert record["Pilot Mode"] == ("Yes" if pilot_mode else "No")
            assert record["Test Participant"] == ("Yes" if participant in {"0", "00"} else "No")
    finally:
        workbook.close()


@pytest.mark.parametrize("export_mode", [EXPORT_MODE_FULL, EXPORT_MODE_COMPACT])
def test_session_exports_playback_cadence_and_preserves_legacy_history(
    multi_condition_project, multi_condition_project_root, monkeypatch, export_mode,
) -> None:
    multi_condition_project.settings.session.block_count = 1
    project_root = multi_condition_project_root
    plan = compile_session_plan(
        multi_condition_project, project_root=project_root, refresh_hz=60.0, random_seed=77,
    )
    entries = plan.ordered_entries()
    expected_duration = entries[0].run_spec.display.total_frames / 60.0
    cadence_by_run_id = {
        entries[0].run_id: PlaybackCadence(
            status="measured",
            expected_duration_s=expected_duration,
            observed_duration_s=expected_duration + 0.008125,
            duration_error_ms=8.125,
            observed_refresh_hz=59.995812,
            observed_oddball_hz=1.199916,
            earliest_offset_ms=0.0,
            latest_offset_ms=8.125,
        ),
        entries[1].run_id: PlaybackCadence(
            status="incomplete_flip_timing",
            expected_duration_s=entries[1].run_spec.display.total_frames / 60.0,
        ),
    }
    run_condition = StubEngine.run_condition

    def run_condition_with_cadence(engine, *args, **kwargs):
        result = run_condition(engine, *args, **kwargs)
        return result.model_copy(update={"playback_cadence": cadence_by_run_id.get(result.run_id)})

    monkeypatch.setattr(StubEngine, "run_condition", run_condition_with_cadence)
    history_path = project_root / "logs" / "session_condition_history.csv"
    history_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_row = {
        "participant_number": "0040",
        "session_id": "legacy-session",
        "project_name": 'Existing, "β" study',
    }
    with history_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(legacy_row))
        writer.writeheader()
        writer.writerow(legacy_row)

    register_engine("stub-cadence-export", lambda: StubEngine({}))
    try:
        summary = launch_session(
            project_root, plan, participant_number=PARTICIPANT_NUMBER,
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-cadence-export", export_mode=export_mode,
            ),
        )
    finally:
        unregister_engine("stub-cadence-export")

    expected_values = {
        "playback_cadence_status": "measured",
        "playback_cadence_expected_duration_s": str(expected_duration),
        "playback_cadence_observed_duration_s": str(expected_duration + 0.008125),
        "playback_cadence_duration_error_ms": "8.125",
        "playback_cadence_observed_refresh_hz": "59.995812",
        "playback_cadence_observed_oddball_hz": "1.199916",
        "playback_cadence_earliest_offset_ms": "0.0",
        "playback_cadence_latest_offset_ms": "8.125",
    }
    legacy, *history_rows = _read_csv_rows(history_path)
    assert {column: legacy[column] for column in legacy_row} == legacy_row
    assert list(legacy)[-len(expected_values):] == list(expected_values)
    assert all(legacy[column] == "" for column in expected_values)
    assert [row["run_id"] for row in history_rows] == [entry.run_id for entry in entries]
    assert {column: history_rows[0][column] for column in expected_values} == expected_values
    assert history_rows[1]["playback_cadence_status"] == "incomplete_flip_timing"
    assert history_rows[1]["playback_cadence_expected_duration_s"] != ""
    assert all(history_rows[1][column] == "" for column in list(expected_values)[2:])
    assert all(history_rows[2][column] == "" for column in expected_values)

    if export_mode == EXPORT_MODE_FULL:
        assert summary.output_dir is not None
        output = project_root / summary.output_dir
        condition_rows = _read_csv_rows(output / "conditions.csv")
        assert list(condition_rows[0])[-len(expected_values):] == list(expected_values)
        assert [row["run_id"] for row in condition_rows] == [entry.run_id for entry in entries]
        for condition_row, history_row in zip(condition_rows, history_rows, strict=True):
            assert all(condition_row[column] == history_row[column] for column in expected_values)
        saved_run = read_json_file(
            output / entries[0].run_id / "run_summary.json", RunExecutionSummary,
        )
        assert saved_run.playback_cadence == cadence_by_run_id[entries[0].run_id]
    else:
        assert summary.output_dir is None
        assert not (project_root / "runs").exists()


@pytest.mark.parametrize("scoring_source", ["absent", None, "hardware_timestamp"])
@pytest.mark.parametrize("empty", [False, True])
def test_run_and_session_csv_bytes_preserve_existing_contract(
    multi_condition_project, multi_condition_project_root, tmp_path, scoring_source, empty,
) -> None:
    """Keep pre-cleanup headers, quoting, nulls, order and run-id prefixes exact."""
    plan = compile_session_plan(
        multi_condition_project, project_root=multi_condition_project_root,
        refresh_hz=60.0, random_seed=77,
    )
    entries = plan.ordered_entries()
    expected_events = {}
    results = []
    for index, entry in enumerate(entries):
        word = index % 2 == 1
        payload = {"text": 'A, "β"\nB'} if word else {"image_path": "stimuli/face,1.png"}
        entry.run_spec.stimulus_sequence = [] if empty else [StimulusEvent(
            sequence_index=0, role="base", stimulus_modality="word" if word else "image",
            stimulus_id="stimulus-1", on_start_frame=0, on_frames=5, off_frames=5, **payload,
        )]
        expected_events[entry.run_id] = [] if empty else [
            (0, "base", "word", "stimulus-1", 'A, "β"\nB', None, 'A, "β"\nB', 0, 5, 5)
            if word else
            (0, "base", "image", "stimulus-1", "stimuli/face,1.png", "stimuli/face,1.png",
             None, 0, 5, 5)
        ]
        results.append(RunExecutionSummary(
            project_id=plan.project_id, session_id=plan.session_id, run_id=entry.run_id,
            condition_id=entry.condition_id, condition_name=entry.condition_name,
            engine_name="stub", run_mode="session",
            runtime_metadata=None if scoring_source == "absent" else RuntimeMetadata(
                engine_name="stub", fixation_rt_scoring_source=scoring_source,
            ),
            fixation_responses=[] if empty else [
                FixationResponseRecord(event_index=0, start_frame=10, duration_frames=3,
                                       responded=False, outcome="miss"),
                FixationResponseRecord(event_index=1, start_frame=20, duration_frames=3,
                                       responded=True, outcome="hit", first_response_key="space",
                                       response_frame=23, rt_frames=3, response_time_s=0.4,
                                       target_onset_time_s=0.35, rt_s=0.05),
            ],
            response_log=[] if empty else [
                ResponseRecord(response_index=0, key="space", frame_index=23, time_s=0.4,
                               matched_event_index=1, rt_frames=3, correct=True,
                               outcome="hit", rt_s=0.05),
                ResponseRecord(response_index=1, key="space", frame_index=30),
            ],
            frame_intervals=[] if empty else [FrameIntervalRecord(frame_index=0, interval_s=0.02)],
            trigger_log=[] if empty else [
                TriggerRecord(trigger_index=0, frame_index=-1, code=1, label="condition_start",
                              backend_name="null"),
                TriggerRecord(trigger_index=1, frame_index=0, time_s=0.0, code=255,
                              label="oddball", backend_name="serial", status="error",
                              message='Failed, "port"\nretry'),
            ],
        ))

    source = None if scoring_source == "absent" else scoring_source
    contracts = {
        "events.csv": (
            "sequence_index,role,stimulus_modality,stimulus_id,stimulus_value,image_path,text,"
            "on_start_frame,on_frames,off_frames", [],
        ),
        "fixation_events.csv": (
            "event_index,start_frame,duration_frames,responded,first_response_key,response_frame,"
            "response_time_s,rt_frames,outcome,target_onset_time_s,rt_s,rt_scoring_source",
            [(0, 10, 3, False, None, None, None, None, "miss", None, None, source),
             (1, 20, 3, True, "space", 23, 0.4, 3, "hit", 0.35, 0.05, source)],
        ),
        "responses.csv": (
            "response_index,key,frame_index,time_s,matched_event_index,rt_frames,correct,outcome,"
            "rt_s,rt_scoring_source",
            [(0, "space", 23, 0.4, 1, 3, True, "hit", 0.05, source),
             (1, "space", 30, None, None, None, None, None, None, source)],
        ),
        "frame_intervals.csv": ("frame_index,interval_s", [(0, 0.02)]),
        "trigger_log.csv": (
            "trigger_index,frame_index,time_s,code,label,backend_name,status,message",
            [(0, -1, None, 1, "condition_start", "null", "sent", None),
             (1, 0, 0.0, 255, "oddball", "serial", "error", 'Failed, "port"\nretry')],
        ),
    }
    # Serialized event order follows the plan; observed logs follow result order.
    results.reverse()
    plan.blocks.reverse()
    for block in plan.blocks:
        block.entries.reverse()
    session = SessionExecutionSummary(
        project_id=plan.project_id, session_id=plan.session_id, engine_name="stub",
        run_mode="session", run_results=results,
    )
    write_session_artifacts(tmp_path / "session", plan, session)
    result_by_id = {result.run_id: result for result in results}
    for entry in entries:
        write_run_artifacts(tmp_path / entry.run_id, entry.run_spec, result_by_id[entry.run_id])
    for name, (header, populated_rows) in contracts.items():
        rows = [] if empty else populated_rows
        ordered_runs = entries if name == "events.csv" else results
        session_rows = []
        for run in ordered_runs:
            run_rows = expected_events[run.run_id] if name == "events.csv" else rows
            expected = io.StringIO(newline="")
            writer = csv.writer(expected)
            writer.writerow(header.split(","))
            writer.writerows(run_rows)
            assert (tmp_path / run.run_id / name).read_bytes() == expected.getvalue().encode(
                "utf-8"
            )
            session_rows.extend((run.run_id, *row) for row in run_rows)
        expected = io.StringIO(newline="")
        writer = csv.writer(expected)
        writer.writerow(["run_id", *header.split(",")])
        writer.writerows(session_rows)
        assert (tmp_path / "session" / name).read_bytes() == expected.getvalue().encode("utf-8")


@pytest.mark.parametrize("participant_columns", [False, True])
def test_weighted_rt_keeps_missing_and_nonpositive_hit_exclusions(participant_columns):
    values = [("1", "100"), ("3", "300"), ("0", "999"), ("-2", "999"),
              ("", "999"), ("bad", "999"), ("2", ""), ("2", "bad"), (None, None)]
    options = {
        "hit_count_column": "Hits",
        "mean_rt_column": "Mean Reaction Time Across All Conditions (ms)",
    } if participant_columns else {}
    hit_key = options.get("hit_count_column", "hit_count")
    rt_key = options.get("mean_rt_column", "mean_rt_ms")
    rows = [{hit_key: hits, rt_key: rt} for hits, rt in values]
    assert _weighted_mean_rt_ms(rows, **options) == 250.0
    assert _weighted_mean_rt_ms(rows[2:], **options) is None


def test_image_order_records_the_frame_prefix_and_preserves_repeats(
    multi_condition_project, multi_condition_project_root, tmp_path, monkeypatch,
):
    from fpvs_studio.runtime import session_export

    multi_condition_project.settings.session.block_count = 2
    plan = compile_session_plan(
        multi_condition_project, project_root=multi_condition_project_root,
        refresh_hz=60.0, random_seed=77,
    )
    first, *others = plan.ordered_entries()
    run = first.run_spec
    run.condition.name = "=Name, quoted"
    events = run.stimulus_sequence
    assert len(events) > 2 and events[1].on_frames > 1
    result = RunExecutionSummary(
        project_id=plan.project_id, run_id=first.run_id, condition_id=first.condition_id,
        condition_name=first.condition_name, engine_name="stub", run_mode="test",
        aborted=True, completed_frames=events[1].on_start_frame + 1,
    )
    from fpvs_studio.runtime.image_order_exports import record_session_orders

    write_run_artifacts(tmp_path / "single", run, result)
    assert not (tmp_path / "single" / "image_order.csv").exists()
    result.session_id = plan.session_id
    summary = SessionExecutionSummary(
        project_id=plan.project_id, session_id=plan.session_id, engine_name="stub",
        run_mode="session", run_results=[result], aborted=True,
    )
    write_session_artifacts(tmp_path / "session", plan, summary)
    record_session_orders(tmp_path, plan, summary, "interrupted")
    path = tmp_path / "logs" / "image_order.csv"
    assert list(tmp_path.rglob("image_order.csv")) == [path]
    rows = _read_csv_rows(path)
    assert [row["run_id"] for row in rows] == [entry.run_id for entry in plan.ordered_entries()]
    assert rows[0]["condition"] == "'=Name, quoted"
    assert rows[0]["playback"] == "ABORTED"
    assert rows[0]["completed_images"] == rows[0]["partial_frames"] == "1"
    assert all(row["comparison"] == "INCOMPLETE" for row in rows)
    assert all(row["playback"] == "NO RESULT" and row["completed_images"] == ""
               for row in rows[1:])
    assert len({entry.run_id for entry in others if entry.condition_id == first.condition_id}) > 0
    assert {row["repeat"] for row in rows if row["condition_id"] == first.condition_id} == {
        "1", "2",
    }
    original = path.read_bytes()
    record_session_orders(tmp_path, plan, summary, "interrupted")
    assert path.read_bytes() == original

    def deny_audit(source, destination):
        raise PermissionError("Audit is locked")

    monkeypatch.setattr(session_export, "replace_file_atomically", deny_audit)
    record_session_orders(tmp_path, plan, summary, "another")
    assert "Close it" in summary.warnings[-1]
    assert path.read_bytes() == original
    assert not list(path.parent.glob(".image_order.csv.*.tmp"))


def test_test_mode_compares_repeated_visits_in_one_file(
    multi_condition_project, multi_condition_project_root,
):
    root = multi_condition_project_root
    plan = compile_session_plan(
        multi_condition_project, project_root=root, refresh_hz=60.0, random_seed=77,
    )
    first = plan.ordered_entries()[0]
    changed = plan.model_copy(deep=True)
    events = changed.ordered_entries()[0].run_spec.stimulus_sequence
    different = next(
        event for event in events[1:]
        if event.image_path != events[0].image_path and event.role == events[0].role
    )
    events[0].image_path, different.image_path = different.image_path, events[0].image_path
    events[0].stimulus_id, different.stimulus_id = different.stimulus_id, events[0].stimulus_id
    register_engine("stub-comparison", lambda: StubEngine({}))
    try:
        for visit, schedule in enumerate((plan, plan, changed), 1):
            result = launch_session(
                root, schedule, participant_number="0",
                launch_settings=LaunchSettings(
                    experiment_test_mode=True, serial_enabled=False, engine_name="stub-comparison",
                    export_mode=EXPORT_MODE_COMPACT,
                ),
            )
            assert not result.aborted
            assert result.participant_session_number == visit
            assert not (root / "runs").exists()
    finally:
        unregister_engine("stub-comparison")

    path = root / "logs" / "image_order.csv"
    assert list(root.rglob("image_order.csv")) == [path]
    records = _read_csv_rows(path)
    assert len(records) == 3 * plan.total_runs
    assert {row["mode"] for row in records} == {"Test"}
    same_run = [row for row in records if row["run_id"] == first.run_id]
    assert [row["visit"] for row in same_run] == [f"P0_session0{i}" for i in (1, 2, 3)]
    assert [row["comparison"] for row in same_run] == ["REFERENCE", "MATCH", "DIFFERENT"]
    assert [row["reference_visit"] for row in same_run] == ["", "P0_session01", "P0_session01"]
    assert same_run[2]["first_difference"] == "1"
    assert same_run[2]["reference_image"] == same_run[0]["image_1"]
    assert same_run[2]["run_image"] == same_run[2]["image_1"]
    assert same_run[1]["order_id"] == same_run[0]["order_id"] != same_run[2]["order_id"]
    assert sum(row["comparison"] == "DIFFERENT" for row in records) == 1


def test_damaged_report_preserves_test_visits_and_completed_acquisition(
    sample_project, sample_project_root,
):
    from fpvs_studio.runtime.image_order_exports import IMAGE_ORDER_RETRY, project_image_order

    root = sample_project_root
    plan = compile_session_plan(sample_project, project_root=root, refresh_hz=60, random_seed=77)
    settings = LaunchSettings(
        experiment_test_mode=True, serial_enabled=False, engine_name="stub-retry",
        export_mode=EXPORT_MODE_COMPACT,
    )
    path = root / "logs" / "image_order.csv"
    register_engine("stub-retry", lambda: StubEngine({}))
    try:
        launch_session(root, plan, participant_number="0", launch_settings=settings)
        good = path.read_bytes()
        path.write_bytes(b"edited header\n")
        summary = launch_session(root, plan, participant_number="0", launch_settings=settings)
        assert not summary.aborted and IMAGE_ORDER_RETRY in summary.warnings
        assert path.read_bytes() == b"edited header\n"
        assert (path.parent / "participant_summary.xlsx").is_file()
        receipts = list((path.parent / "acquisition").glob("*.acquisition-v1.json"))
        assert len(receipts) == 2
        assert all(read_json_file(p, AcquisitionEvidence).state == "completed" for p in receipts)
    finally:
        unregister_engine("stub-retry")

    path.write_bytes(good)
    assert project_image_order(root) == path
    rows = _read_csv_rows(path)
    assert len(rows) == 2 * plan.total_runs
    assert all(row["comparison"] == "MATCH" for row in rows[plan.total_runs:])
    assert list(root.rglob("image_order.csv")) == [path]


def test_session_export_captures_seed_and_runtime_logs(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    captures: dict[str, object] = {}
    register_engine("stub-export", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=77,
        )

        summary = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            participant_metadata=ParticipantMetadata(
                age=72,
                sex="Female",
                handedness="Right handed",
                colorblind=True,
            ),
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-export",
            ),
        )
    finally:
        unregister_engine("stub-export")

    assert summary.output_dir is not None
    session_output_dir = multi_condition_project_root / Path(summary.output_dir)
    exported_summary = read_json_file(
        session_output_dir / "session_summary.json",
        SessionExecutionSummary,
    )

    assert exported_summary.random_seed == 77
    assert exported_summary.participant_number == PARTICIPANT_NUMBER
    assert exported_summary.participant_metadata == ParticipantMetadata(
        age=72,
        sex="Female",
        handedness="Right handed",
        colorblind=True,
    )
    assert exported_summary.realized_block_orders == [
        block.condition_order for block in session_plan.blocks
    ]
    assert (session_output_dir / "frame_intervals.csv").is_file()
    assert (session_output_dir / "fixation_events.csv").is_file()
    assert (session_output_dir / "responses.csv").is_file()
    assert (session_output_dir / "trigger_log.csv").is_file()
    assert (multi_condition_project_root / "logs" / "session_condition_history.csv").is_file()
    assert not (multi_condition_project_root / "logs" / "participant_summary.csv").exists()
    assert (multi_condition_project_root / "logs" / "participant_summary.xlsx").is_file()
    assert [run_result.run_id for run_result in exported_summary.run_results] == [
        entry.run_id for entry in session_plan.ordered_entries()
    ]
    assert all(
        run_result.participant_number == PARTICIPANT_NUMBER
        for run_result in exported_summary.run_results
    )

    conditions_rows = _read_csv_rows(session_output_dir / "conditions.csv")
    event_rows = _read_csv_rows(session_output_dir / "events.csv")
    path = multi_condition_project_root / "logs" / "image_order.csv"
    assert list(multi_condition_project_root.rglob("image_order.csv")) == [path]
    audit = _read_csv_rows(path)
    assert audit and all(row["playback"] == "COMPLETE" for row in audit)
    assert [
        (row["run_id"], row[f"image_{i}"])
        for row in audit for i in range(1, int(row["image_count"]) + 1)
    ] == [
        (event["run_id"], f"{event['role']} | {event['image_path']}")
        for event in event_rows if event["image_path"]
    ]
    fixation_rows = _read_csv_rows(session_output_dir / "fixation_events.csv")
    response_rows = _read_csv_rows(session_output_dir / "responses.csv")
    trigger_rows = _read_csv_rows(session_output_dir / "trigger_log.csv")
    participant_metadata_rows = _read_csv_rows(session_output_dir / "participant_metadata.csv")
    condition_history_rows = _read_csv_rows(
        multi_condition_project_root / "logs" / "session_condition_history.csv"
    )
    participant_summary_rows = _read_participant_summary_rows(
        multi_condition_project_root / "logs" / "participant_summary.xlsx"
    )

    assert [row["run_id"] for row in conditions_rows] == [
        entry.run_id for entry in session_plan.ordered_entries()
    ]
    assert [row["run_id"] for row in condition_history_rows] == [
        entry.run_id for entry in session_plan.ordered_entries()
    ]
    assert [row["run_seed"] for row in condition_history_rows] == [
        str(entry.run_spec.random_seed) for entry in session_plan.ordered_entries()
    ]
    assert event_rows
    assert {
        "stimulus_modality",
        "stimulus_id",
        "stimulus_value",
        "image_path",
        "text",
    }.issubset(event_rows[0])
    assert event_rows[0]["stimulus_modality"] == "image"
    assert event_rows[0]["stimulus_value"] == event_rows[0]["image_path"]
    assert event_rows[0]["text"] == ""
    assert all(row["participant_number"] == PARTICIPANT_NUMBER for row in condition_history_rows)
    assert participant_metadata_rows == [
        {
            "participant_number": PARTICIPANT_NUMBER,
            "participant_age": "72",
            "participant_sex": "Female",
            "participant_handedness": "Right handed",
            "participant_colorblind": "Yes",
            "participant_session_number": "1",
            "manual_removed_electrodes": "",
            "manual_removed_electrodes_recorded": "False",
        }
    ]
    assert all(row["participant_age"] == "72" for row in condition_history_rows)
    assert all(row["participant_sex"] == "Female" for row in condition_history_rows)
    assert all(
        row["participant_handedness"] == "Right handed"
        for row in condition_history_rows
    )
    assert all(row["participant_colorblind"] == "Yes" for row in condition_history_rows)
    assert all(row["session_seed"] == "77" for row in condition_history_rows)
    assert all(row["output_dir"] == summary.output_dir for row in condition_history_rows)
    assert all(row["block_accuracy_percent"] for row in condition_history_rows)
    fixation_summaries = [
        run_result.fixation_task_summary for run_result in exported_summary.run_results
    ]
    assert all(fixation_summary is not None for fixation_summary in fixation_summaries)
    total_targets = sum(
        fixation_summary.total_targets
        for fixation_summary in fixation_summaries
        if fixation_summary is not None
    )
    hit_count = sum(
        fixation_summary.hit_count
        for fixation_summary in fixation_summaries
        if fixation_summary is not None
    )
    false_alarm_count = sum(
        fixation_summary.false_alarm_count
        for fixation_summary in fixation_summaries
        if fixation_summary is not None
    )
    weighted_rt_ms = (
        sum(
            fixation_summary.mean_rt_ms * fixation_summary.hit_count
            for fixation_summary in fixation_summaries
            if fixation_summary is not None and fixation_summary.mean_rt_ms is not None
        )
        / hit_count
    )
    participant_summary_row = participant_summary_rows[0]
    assert participant_summary_rows == [participant_summary_row]
    assert participant_summary_row["PID"] == PARTICIPANT_NUMBER
    assert participant_summary_row["Age"] == "72"
    assert participant_summary_row["Sex"] == "Female"
    assert participant_summary_row["Handedness"] == "Right handed"
    assert participant_summary_row["Colorblind"] == "Yes"
    assert participant_summary_row["Session ID"] == session_plan.session_id
    assert participant_summary_row["Condition Display Order Seed"] == "77"
    assert participant_summary_row["Image Display Order Seeds"] == "; ".join(
        f"{entry.run_id}={entry.run_spec.random_seed}"
        for entry in session_plan.ordered_entries()
    )
    assert participant_summary_row["Total Targets"] == str(total_targets)
    assert participant_summary_row["Hits"] == str(hit_count)
    assert participant_summary_row["False Alarms"] == str(false_alarm_count)
    assert participant_summary_row["Aborted Y/N"] == "N"
    assert participant_summary_row["Include In Analysis"] == "Y"
    assert participant_summary_row["Mean Accuracy Across All Conditions (%)"] == (
        f"{(hit_count / total_targets) * 100.0:.2f}"
    )
    assert participant_summary_row[
        "Mean Reaction Time Across All Conditions (ms)"
    ] == f"{weighted_rt_ms:.2f}"
    assert len(fixation_rows) == sum(
        len(run_result.fixation_responses) for run_result in exported_summary.run_results
    )
    assert len(response_rows) == sum(
        len(run_result.response_log) for run_result in exported_summary.run_results
    )
    assert list(fixation_rows[0])[-3:] == [
        "target_onset_time_s",
        "rt_s",
        "rt_scoring_source",
    ]
    assert list(response_rows[0])[-2:] == ["rt_s", "rt_scoring_source"]
    assert {row["rt_scoring_source"] for row in fixation_rows} == {"frame_fallback"}
    assert {row["rt_scoring_source"] for row in response_rows} == {"frame_fallback"}
    assert len(trigger_rows) == sum(
        len(run_result.trigger_log) for run_result in exported_summary.run_results
    )

    workbook = load_workbook(multi_condition_project_root / "logs" / "participant_summary.xlsx")
    worksheet = workbook["Participant Summary"]
    assert worksheet.freeze_panes == "A2"
    assert worksheet.auto_filter.ref == worksheet.dimensions
    workbook_header = [cell.value for cell in worksheet[1]]
    assert workbook_header == list(participant_summary_row)
    workbook_values = [cell.value for cell in worksheet[2]]
    assert workbook_values[0] == PARTICIPANT_NUMBER
    assert workbook_values[8] == total_targets
    assert workbook_values[9] == hit_count
    assert workbook_values[10] == false_alarm_count
    assert workbook_values[11] == "N"
    assert workbook_values[12] == "Y"
    assert workbook_values[13] == float(participant_summary_row[
        "Mean Accuracy Across All Conditions (%)"
    ])
    assert workbook_values[14] == float(participant_summary_row[
        "Mean Reaction Time Across All Conditions (ms)"
    ])
    for row in worksheet.iter_rows():
        for cell in row:
            assert cell.alignment.horizontal == "center"
            assert cell.alignment.vertical == "center"
    for column_index in range(1, worksheet.max_column + 1):
        letter = worksheet.cell(row=1, column=column_index).column_letter
        assert worksheet.column_dimensions[letter].bestFit
        assert 8 <= worksheet.column_dimensions[letter].width <= 255
    assert all(worksheet.row_dimensions[index].height >= 18
               for index in range(1, worksheet.max_row + 1))


def test_compact_session_export_updates_summary_logs_without_runs_folder(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    multi_condition_project.settings.fixation_task.accuracy_task_enabled = True
    captures: dict[str, object] = {}
    register_engine("stub-compact-export", lambda: StubEngine(captures))
    try:
        session_plan = compile_session_plan(
            multi_condition_project,
            refresh_hz=60.0,
            project_root=multi_condition_project_root,
            random_seed=78,
        )

        summary = launch_session(
            multi_condition_project_root,
            session_plan,
            participant_number=PARTICIPANT_NUMBER,
            participant_metadata=ParticipantMetadata(
                age=73,
                sex="Male",
                handedness="Ambidextrous",
                colorblind=False,
            ),
            launch_settings=LaunchSettings(
                experiment_test_mode=True, serial_enabled=False,
                engine_name="stub-compact-export",
                export_mode=EXPORT_MODE_COMPACT,
            ),
        )
    finally:
        unregister_engine("stub-compact-export")

    assert summary.aborted is False
    assert summary.output_dir is None
    assert all(run_result.output_dir is None for run_result in summary.run_results)
    assert not (multi_condition_project_root / "runs").exists()
    assert list(multi_condition_project_root.rglob("image_order.csv")) == [
        multi_condition_project_root / "logs" / "image_order.csv",
    ]
    assert (multi_condition_project_root / "logs" / "session_condition_history.csv").is_file()
    assert not (multi_condition_project_root / "logs" / "participant_summary.csv").exists()
    assert (multi_condition_project_root / "logs" / "participant_summary.xlsx").is_file()

    condition_history_rows = _read_csv_rows(
        multi_condition_project_root / "logs" / "session_condition_history.csv"
    )
    participant_summary_rows = _read_participant_summary_rows(
        multi_condition_project_root / "logs" / "participant_summary.xlsx"
    )

    assert [row["run_id"] for row in condition_history_rows] == [
        entry.run_id for entry in session_plan.ordered_entries()
    ]
    assert all(row["output_dir"] == "" for row in condition_history_rows)
    assert all(row["participant_number"] == PARTICIPANT_NUMBER for row in condition_history_rows)
    assert all(row["participant_age"] == "73" for row in condition_history_rows)
    assert all(row["participant_sex"] == "Male" for row in condition_history_rows)
    assert all(row["participant_handedness"] == "Ambidextrous" for row in condition_history_rows)
    assert all(row["participant_colorblind"] == "No" for row in condition_history_rows)
    assert all(row["session_seed"] == "78" for row in condition_history_rows)
    provenance_columns = {
        "keyboard_backend",
        "fixation_rt_scoring_source",
        "graphics_readiness_status",
        "graphics_renderer_classification",
        "graphics_renderer_name",
        "graphics_memory_estimated_gpu_bytes",
        "graphics_memory_conservative_gpu_bytes",
        "graphics_memory_budget_bytes",
        "graphics_memory_usage_bytes",
        "graphics_memory_headroom_bytes",
        "graphics_system_available_bytes",
        "condition_cache_unique_variant_count",
        "condition_cache_gpu_synchronized",
        "condition_cache_cleanup_succeeded",
        "condition_cache_cleanup_failure_count",
    }
    assert provenance_columns.issubset(condition_history_rows[0])
    assert all(
        row["fixation_rt_scoring_source"] == "frame_fallback"
        for row in condition_history_rows
    )
    assert all(
        row["condition_cache_unique_variant_count"] == "0"
        for row in condition_history_rows
    )
    assert all(
        row["condition_cache_gpu_synchronized"] == "False"
        for row in condition_history_rows
    )
    assert all(
        row["condition_cache_cleanup_failure_count"] == "0"
        for row in condition_history_rows
    )

    participant_summary_row = participant_summary_rows[0]
    assert participant_summary_rows == [participant_summary_row]
    assert participant_summary_row["PID"] == PARTICIPANT_NUMBER
    assert participant_summary_row["Age"] == "73"
    assert participant_summary_row["Sex"] == "Male"
    assert participant_summary_row["Handedness"] == "Ambidextrous"
    assert participant_summary_row["Colorblind"] == "No"
    assert participant_summary_row["Session ID"] == session_plan.session_id
    assert participant_summary_row["Condition Display Order Seed"] == "78"
    assert participant_summary_row["Aborted Y/N"] == "N"
    assert participant_summary_row["Include In Analysis"] == "Y"


def test_participant_summary_backfills_run_seeds_from_session_plan_for_legacy_history(
    multi_condition_project,
    multi_condition_project_root,
) -> None:
    session_plan = compile_session_plan(
        multi_condition_project,
        refresh_hz=60.0,
        project_root=multi_condition_project_root,
        random_seed=77,
    )
    output_dir = "runs/0040"
    write_json_file(multi_condition_project_root / output_dir / "session_plan.json", session_plan)
    history_path = multi_condition_project_root / "logs" / "session_condition_history.csv"
    history_path.parent.mkdir(parents=True, exist_ok=True)
    first_provenance_column = SESSION_CONDITION_HISTORY_HEADER.index("keyboard_backend")
    first_metric_column = SESSION_CONDITION_HISTORY_HEADER.index("total_targets")
    legacy_header = [
        *SESSION_CONDITION_HISTORY_HEADER[:first_provenance_column],
        *SESSION_CONDITION_HISTORY_HEADER[first_metric_column:],
    ]
    with history_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=legacy_header)
        writer.writeheader()
        for entry in session_plan.ordered_entries():
            writer.writerow(
                {
                    "participant_number": "0040",
                    "participant_age": "15",
                    "participant_sex": "Female",
                    "participant_handedness": "Right handed",
                    "session_id": session_plan.session_id,
                    "session_seed": "77",
                    "session_aborted": "False",
                    "output_dir": output_dir,
                    "global_order_index": str(entry.global_order_index + 1),
                    "run_id": entry.run_id,
                    "run_seed": "",
                    "total_targets": "10",
                    "hit_count": "9",
                    "false_alarm_count": "1",
                    "mean_rt_ms": "200.00",
                    "run_aborted": "False",
                }
            )

    original_history = history_path.read_bytes()
    summary_path = write_participant_summary(multi_condition_project_root)
    participant_summary_rows = _read_participant_summary_rows(summary_path)
    with history_path.open("r", encoding="utf-8", newline="") as handle:
        preserved_header = next(csv.reader(handle))
    preserved_history_rows = _read_csv_rows(history_path)

    assert preserved_header == legacy_header
    assert history_path.read_bytes() == original_history
    assert "fixation_rt_scoring_source" not in preserved_history_rows[0]
    assert "graphics_readiness_status" not in preserved_history_rows[0]
    assert "condition_cache_unique_variant_count" not in preserved_history_rows[0]
    assert participant_summary_rows[0]["PID"] == "0040"
    assert participant_summary_rows[0]["Condition Display Order Seed"] == "77"
    assert participant_summary_rows[0]["Image Display Order Seeds"] == "; ".join(
        f"{entry.run_id}={entry.run_spec.random_seed}"
        for entry in session_plan.ordered_entries()
    )
    assert participant_summary_rows[0]["Total Targets"] == str(session_plan.total_runs * 10)
    assert participant_summary_rows[0]["Hits"] == str(session_plan.total_runs * 9)
    assert participant_summary_rows[0]["False Alarms"] == str(session_plan.total_runs)
    assert participant_summary_rows[0]["Aborted Y/N"] == "N"
    assert participant_summary_rows[0]["Include In Analysis"] == "Y"
    assert participant_summary_rows[0]["Mean Accuracy Across All Conditions (%)"] == "90.00"
    assert participant_summary_rows[0]["Mean Reaction Time Across All Conditions (ms)"] == "200.00"
    workbook = load_workbook(summary_path.with_suffix(".xlsx"))
    worksheet = workbook["Participant Summary"]
    assert worksheet["A2"].value == "0040"
    assert worksheet["L2"].value == "N"
    assert worksheet["M2"].value == "Y"


def test_participant_summary_excludes_admin_test_participant_ids(tmp_path: Path) -> None:
    history_path = tmp_path / "logs" / "session_condition_history.csv"
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SESSION_CONDITION_HISTORY_HEADER)
        writer.writeheader()
        for row in (
            {
                "participant_number": "00",
                "session_id": "session-admin-00",
                "session_seed": "11",
                "session_aborted": "False",
                "output_dir": "runs/P00",
                "global_order_index": "1",
                "run_id": "run-admin-00",
                "run_seed": "101",
                "total_targets": "10",
                "hit_count": "9",
                "false_alarm_count": "0",
                "mean_rt_ms": "300.00",
                "run_aborted": "False",
            },
            {
                "participant_number": "0",
                "session_id": "session-admin-0",
                "session_seed": "22",
                "session_aborted": "False",
                "output_dir": "runs/P0",
                "global_order_index": "1",
                "run_id": "run-admin-0",
                "run_seed": "202",
                "total_targets": "10",
                "hit_count": "8",
                "false_alarm_count": "1",
                "mean_rt_ms": "400.00",
                "run_aborted": "False",
            },
            {
                "participant_number": "1",
                "participant_age": "23",
                "participant_sex": "Male",
                "participant_handedness": "Right handed",
                "session_id": "session-participant-1",
                "session_seed": "33",
                "session_aborted": "False",
                "output_dir": "runs/P1",
                "global_order_index": "1",
                "run_id": "run-participant-1",
                "run_seed": "303",
                "total_targets": "10",
                "hit_count": "10",
                "false_alarm_count": "0",
                "mean_rt_ms": "350.00",
                "run_aborted": "False",
            },
        ):
            writer.writerow(row)

    summary_path = write_participant_summary(tmp_path)
    participant_summary_rows = _read_participant_summary_rows(summary_path)

    assert [row["PID"] for row in participant_summary_rows] == ["1"]
    assert participant_summary_rows[0]["Session ID"] == "session-participant-1"
    assert participant_summary_rows[0]["Image Display Order Seeds"] == (
        "run-participant-1=303"
    )

    workbook = load_workbook(summary_path.with_suffix(".xlsx"))
    worksheet = workbook["Participant Summary"]
    assert worksheet.max_row == 2
    assert worksheet.freeze_panes == "A2"
    assert worksheet.auto_filter.ref == "A1:P2"
    assert worksheet["A2"].value == "1"


def test_refresh_participant_summary_if_stale_rebuilds_missing_xlsx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fpvs_studio.runtime import participant_results

    history_path = tmp_path / "logs" / "session_condition_history.csv"
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SESSION_CONDITION_HISTORY_HEADER)
        writer.writeheader()
        writer.writerow(
            {
                "participant_number": "1",
                "session_id": "session-1",
                "session_seed": "11",
                "session_aborted": "False",
                "output_dir": "runs/1",
                "global_order_index": "1",
                "run_id": "run-1",
                "run_seed": "101",
                "total_targets": "10",
                "hit_count": "9",
                "false_alarm_count": "1",
                "mean_rt_ms": "300.00",
                "run_aborted": "False",
            }
        )
    summary_path = write_participant_summary(tmp_path)
    xlsx_path = summary_path.with_suffix(".xlsx")
    xlsx_path.unlink()

    refreshed_path = refresh_participant_summary_if_stale(tmp_path)

    assert refreshed_path == summary_path
    assert xlsx_path.is_file()
    workbook = load_workbook(xlsx_path)
    assert workbook["Participant Summary"]["A2"].value == "1"

    inventory = Mock(wraps=participant_results.participant_results_source_paths)
    monkeypatch.setattr(participant_results, "participant_results_source_paths", inventory)
    assert refresh_participant_summary_if_stale(tmp_path) is None
    inventory.assert_called_once_with(tmp_path)


def test_open_participant_summary_reuses_current_workbook_and_updates_stale_workbook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fpvs_studio.runtime import session_export

    history = tmp_path / "logs" / "session_condition_history.csv"
    history.parent.mkdir()
    with history.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=SESSION_CONDITION_HISTORY_HEADER)
        writer.writeheader()
        writer.writerow({"participant_number": "1", "session_id": "first", "run_id": "first-run"})

    path = ensure_participant_summary(tmp_path)
    assert path == history.with_name("participant_summary.xlsx")
    generated = path.read_bytes()
    generated_mtime = path.stat().st_mtime_ns
    writer_spy = Mock(wraps=session_export._write_participant_summary_xlsx)
    monkeypatch.setattr(session_export, "_write_participant_summary_xlsx", writer_spy)

    assert ensure_participant_summary(tmp_path) == path
    writer_spy.assert_not_called()
    assert path.read_bytes() == generated
    assert path.stat().st_mtime_ns == generated_mtime

    with history.open("a", encoding="utf-8", newline="") as stream:
        csv.DictWriter(stream, fieldnames=SESSION_CONDITION_HISTORY_HEADER).writerow(
            {"participant_number": "2", "session_id": "second", "run_id": "second-run"},
        )
    old_mtime = history.stat().st_mtime_ns - 1_000_000_000
    os.utime(path, ns=(old_mtime, old_mtime))
    assert ensure_participant_summary(tmp_path) == path
    writer_spy.assert_called_once()
    assert [row["PID"] for row in _read_participant_summary_rows(path)] == ["1", "2"]


def test_open_participant_summary_propagates_denied_workbook_read(tmp_path, monkeypatch):
    from fpvs_studio.runtime import session_export

    path = write_participant_summary(tmp_path)
    generated = path.read_bytes()
    reader = Mock(side_effect=PermissionError("workbook is locked"))
    monkeypatch.setattr(session_export, "load_workbook", reader)
    with pytest.raises(PermissionError, match="workbook is locked"):
        ensure_participant_summary(tmp_path)
    reader.assert_called_once_with(path, read_only=True)
    assert path.read_bytes() == generated


def test_open_participant_summary_rejects_a_workbook_outside_the_project(tmp_path):
    external = write_participant_summary(tmp_path / "other-project")
    original = external.read_bytes()
    root = tmp_path / "project"
    workbook = root / "logs" / external.name
    workbook.parent.mkdir(parents=True)
    try:
        workbook.symlink_to(external)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:
            raise
        pytest.skip("Windows requires permission to create file symlinks")

    with pytest.raises(ValueError, match="Project-relative path escapes the project root"):
        ensure_participant_summary(root)
    assert external.read_bytes() == original


def test_refresh_participant_summary_if_stale_regenerates_newer_history(
    tmp_path: Path,
) -> None:
    history_path = tmp_path / "logs" / "session_condition_history.csv"
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SESSION_CONDITION_HISTORY_HEADER)
        writer.writeheader()
        writer.writerow(
            {
                "participant_number": "1",
                "session_id": "session-1",
                "session_seed": "11",
                "session_aborted": "False",
                "output_dir": "runs/1",
                "global_order_index": "1",
                "run_id": "run-1",
                "run_seed": "101",
                "total_targets": "10",
                "hit_count": "9",
                "false_alarm_count": "1",
                "mean_rt_ms": "300.00",
                "run_aborted": "False",
            }
        )
    summary_path = write_participant_summary(tmp_path)
    xlsx_path = summary_path.with_suffix(".xlsx")
    with history_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SESSION_CONDITION_HISTORY_HEADER)
        writer.writerow(
            {
                "participant_number": "2",
                "session_id": "session-2",
                "session_seed": "22",
                "session_aborted": "False",
                "output_dir": "runs/2",
                "global_order_index": "1",
                "run_id": "run-2",
                "run_seed": "202",
                "total_targets": "12",
                "hit_count": "12",
                "false_alarm_count": "0",
                "mean_rt_ms": "250.00",
                "run_aborted": "False",
            }
        )
    old_summary_mtime_ns = max(history_path.stat().st_mtime_ns - 1_000_000, 0)
    os.utime(summary_path, ns=(old_summary_mtime_ns, old_summary_mtime_ns))
    os.utime(xlsx_path, ns=(old_summary_mtime_ns, old_summary_mtime_ns))

    refreshed_path = refresh_participant_summary_if_stale(tmp_path)

    assert refreshed_path == summary_path
    participant_summary_rows = _read_participant_summary_rows(summary_path)
    assert [row["PID"] for row in participant_summary_rows] == ["1", "2"]
    workbook = load_workbook(xlsx_path)
    worksheet = workbook["Participant Summary"]
    assert worksheet.max_row == 3
    assert worksheet["A3"].value == "2"
    assert worksheet["N3"].value == 100
    assert worksheet["O3"].value == 250
    assert refresh_participant_summary_if_stale(tmp_path) is None


def test_group_summary_export_uses_included_sessions_and_weighted_metrics(tmp_path) -> None:
    history_path = tmp_path / "logs" / "session_condition_history.csv"
    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SESSION_CONDITION_HISTORY_HEADER)
        writer.writeheader()
        for row in (
            {
                "participant_number": "0001",
                "participant_age": "30",
                "participant_sex": "Female",
                "participant_handedness": "Right handed",
                "session_id": "session-included",
                "session_seed": "11",
                "session_aborted": "False",
                "output_dir": "runs/0001",
                "global_order_index": "1",
                "run_id": "run-a",
                "run_seed": "101",
                "total_targets": "10",
                "hit_count": "8",
                "false_alarm_count": "1",
                "mean_rt_ms": "300.00",
                "run_aborted": "False",
            },
            {
                "participant_number": "0001",
                "participant_age": "30",
                "participant_sex": "Female",
                "participant_handedness": "Right handed",
                "session_id": "session-included",
                "session_seed": "11",
                "session_aborted": "False",
                "output_dir": "runs/0001",
                "global_order_index": "2",
                "run_id": "run-b",
                "run_seed": "102",
                "total_targets": "20",
                "hit_count": "18",
                "false_alarm_count": "2",
                "mean_rt_ms": "500.00",
                "run_aborted": "False",
            },
            {
                "participant_number": "0002",
                "participant_age": "40",
                "participant_sex": "Male",
                "participant_handedness": "Left handed",
                "session_id": "session-aborted",
                "session_seed": "22",
                "session_aborted": "True",
                "output_dir": "runs/0002",
                "global_order_index": "1",
                "run_id": "run-c",
                "run_seed": "201",
                "total_targets": "10",
                "hit_count": "10",
                "false_alarm_count": "0",
                "mean_rt_ms": "200.00",
                "run_aborted": "True",
            },
        ):
            writer.writerow(row)

    output_path = write_group_summary(tmp_path, tmp_path / "exports" / "final-summary")

    assert output_path == tmp_path / "exports" / "final-summary.xlsx"
    workbook = load_workbook(output_path)
    worksheet = workbook[GROUP_SUMMARY_XLSX_SHEET_NAME]
    header = [cell.value for cell in worksheet[1]]
    column = {name: index + 1 for index, name in enumerate(header)}
    assert worksheet.freeze_panes == "A2"
    assert worksheet.auto_filter.ref == worksheet.dimensions

    group_row = {
        name: worksheet.cell(row=2, column=index).value
        for name, index in column.items()
    }
    assert group_row["Row Type"] == "Group Summary"
    assert group_row["PID"] == "GROUP_INCLUDED"
    assert group_row["Included Sessions"] == 1
    assert group_row["Excluded Sessions"] == 1
    assert group_row["Total Targets"] == 30
    assert group_row["Hits"] == 26
    assert group_row["False Alarms"] == 3
    assert group_row["Aborted Y/N"] == "N"
    assert group_row["Include In Analysis"] == "Y"
    assert group_row["Mean Accuracy Across All Conditions (%)"] == 86.67
    assert group_row["Mean Reaction Time Across All Conditions (ms)"] == 438.46
    assert str(group_row["Generated At UTC"]).endswith("+00:00")

    participant_types = [
        worksheet.cell(row=row_index, column=column["Row Type"]).value
        for row_index in range(3, worksheet.max_row + 1)
    ]
    participant_pids = [
        worksheet.cell(row=row_index, column=column["PID"]).value
        for row_index in range(3, worksheet.max_row + 1)
    ]
    included_flags = [
        worksheet.cell(row=row_index, column=column["Include In Analysis"]).value
        for row_index in range(3, worksheet.max_row + 1)
    ]
    assert participant_types == ["Participant Session", "Participant Session"]
    assert participant_pids == ["0001", "0002"]
    assert included_flags == ["Y", "N"]
    for row in worksheet.iter_rows():
        for cell in row:
            assert cell.alignment.horizontal == "center"
            assert cell.alignment.vertical == "center"


def test_results_workbook_preserves_retired_csv_and_requires_data_on_request(tmp_path):
    log_root = tmp_path / "logs"
    log_root.mkdir()
    legacy_csv = log_root / "participant_summary.csv"
    legacy_csv.write_bytes(b"user-owned historical export")
    workbook_path = write_participant_summary(tmp_path)
    assert workbook_path == log_root / "participant_summary.xlsx"
    assert legacy_csv.read_bytes() == b"user-owned historical export"
    workbook_bytes = workbook_path.read_bytes()
    with pytest.raises(ValueError, match="Run a participant session first"):
        ensure_participant_summary(tmp_path)
    assert workbook_path.read_bytes() == workbook_bytes
    with pytest.raises(ValueError, match="Run a participant session first"):
        write_participant_summary(tmp_path, require_data=True)


def test_group_summary_reads_history_without_requiring_task_workbook(tmp_path, monkeypatch):
    log_root = tmp_path / "logs"
    log_root.mkdir()
    with (log_root / "session_condition_history.csv").open(
        "w", encoding="utf-8", newline="",
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=SESSION_CONDITION_HISTORY_HEADER)
        writer.writeheader()
        writer.writerow({
            "participant_number": "001", "participant_session_number": 1,
            "session_id": "visit", "run_id": "condition", "run_seed": "11",
            "total_targets": 10, "hit_count": 8, "mean_rt_ms": 250,
        })
    (log_root / "task_responses.csv").write_text("malformed,task\nanswer\n", encoding="utf-8")

    def locked(*_args, **_kwargs):
        raise PermissionError("Participant workbook is open in Excel")

    monkeypatch.setattr(
        "fpvs_studio.runtime.session_export._write_participant_summary_xlsx", locked,
    )
    path = write_group_summary(tmp_path, tmp_path / "group.xlsx")
    workbook = load_workbook(path)
    try:
        worksheet = workbook[GROUP_SUMMARY_XLSX_SHEET_NAME]
        columns = {cell.value: cell.column for cell in worksheet[1]}
        assert worksheet.cell(2, columns["Total Targets"]).value == 10
        assert worksheet.cell(2, columns["Mean Accuracy Across All Conditions (%)"]).value == 80
    finally:
        workbook.close()
    assert not (log_root / "participant_summary.csv").exists()
    assert not (log_root / "participant_summary.xlsx").exists()

