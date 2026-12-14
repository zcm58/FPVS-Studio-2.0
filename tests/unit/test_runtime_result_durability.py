"""Fault-injection coverage for completed results and retry-safe report commits."""

from __future__ import annotations

import csv
import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock

import pytest
from openpyxl import load_workbook
from tests.unit.runtime_launcher_helpers import StubEngine, _read_csv_rows

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.execution import RunExecutionSummary, SessionExecutionSummary
from fpvs_studio.core.serialization import read_json_file
from fpvs_studio.core.task_models import TaskPhase, TaskResponseRecord
from fpvs_studio.runtime import (
    attentional_blink_report,
    fixation_report,
    participant_history,
    participant_results,
    participant_workbooks,
    reporting_csv,
    research_io,
    run_worker,
    session_export,
    triggers,
)
from fpvs_studio.runtime.condition_recovery import (
    ConditionRecoveryRecorder,
    query_condition_recovery,
)
from fpvs_studio.runtime.participant_sessions import resolve_next_participant_session_number
from fpvs_studio.runtime.run_worker import RuntimeWorker
from fpvs_studio.runtime.triggers import TriggerEmissionError
from fpvs_studio.triggers.null_backend import NullBackend


@pytest.fixture
def recording_transport(monkeypatch):
    """Keep recording-mode recovery tests independent of physical serial hardware."""
    class FakeSerial(NullBackend):
        @property
        def backend_name(self):
            return "serial"

        @property
        def emits_external_markers(self):
            return True

    monkeypatch.setattr(triggers, "SerialBackend", lambda *_args, **_kwargs: FakeSerial())


@pytest.fixture
def execution(multi_condition_project, multi_condition_project_root):
    plan = compile_session_plan(
        multi_condition_project, project_root=multi_condition_project_root,
        refresh_hz=60.0, random_seed=77,
    )
    return multi_condition_project_root, plan


def _execute(root, plan, worker):
    return worker.execute_session(
        root, plan, root / "unused", participant_number="0007", participant_session_number=1,
        runtime_options={
            "export_mode": "compact", "serial_enabled": False, "experiment_test_mode": True,
        },
    )


@pytest.mark.parametrize("export_mode", ["full", "compact"])
@pytest.mark.parametrize("layout", ["current", "legacy", "reordered"])
def test_session_preserves_bom_history_across_launch_and_retry(execution, export_mode, layout):
    root, plan = execution
    first = _execute(root, plan, RuntimeWorker(StubEngine({})))
    path = root / "logs" / session_export.SESSION_CONDITION_HISTORY_FILENAME
    old_rows = _read_csv_rows(path)
    header = list(session_export.SESSION_CONDITION_HISTORY_HEADER)
    if layout == "legacy":
        header = header[:header.index("manual_removed_electrodes")]
    elif layout == "reordered":
        header.remove("participant_number")
        header.insert(0, "participant_number")
    for row in old_rows:
        row["logged_at_utc"] = "2024-01-02T03:04:05+00:00"
        row["project_name"] = 'Existing, "β" study'
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=header, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(old_rows)
    path.write_bytes(buffer.getvalue().encode("utf-8-sig"))
    original = path.read_bytes()

    # Reading summaries and visit identity must not rewrite the canonical history.
    for reader in (reporting_csv.read_csv_rows, participant_results._csv):
        assert reader(path) == [{column: row[column] for column in header} for row in old_rows]
    summaries = participant_history._iter_session_condition_history_summaries(root)
    assert len(summaries) == 1
    assert summaries[0][1].participant_number == first.participant_number == "0007"
    assert path.read_bytes() == original

    second = RuntimeWorker(StubEngine({})).execute_session(
        root, plan, root / "runs" / "second", participant_number="0007",
        participant_session_number=2,
        runtime_options={
            "export_mode": export_mode, "serial_enabled": False, "experiment_test_mode": True,
        },
    )
    assert not second.aborted
    for _ in range(2):
        session_export.append_session_condition_history(root, plan, second, refresh_reports=False)
        rows = _read_csv_rows(path)
        assert len(rows) == len(old_rows) * 2
        for before, retained in zip(old_rows, rows[:len(old_rows)], strict=True):
            assert {column: retained[column] for column in header} == {
                column: before[column] for column in header
            }
        assert {row["participant_session_number"] for row in rows[len(old_rows):]} == {"2"}


@pytest.mark.parametrize("bom", [False, True])
@pytest.mark.parametrize("invalid", ["unknown", "duplicate", "extra_value", "semicolon"])
def test_incompatible_history_is_never_discarded(tmp_path, bom, invalid):
    path = tmp_path / session_export.SESSION_CONDITION_HISTORY_FILENAME
    header = ["participant_session_number", "run_id", "value"]
    existing_header = header.copy()
    values = ["1", "existing", "keep me"]
    delimiter = ","
    if invalid == "unknown":
        existing_header.append("unrecognized_data")
        values.append("must not be dropped")
    elif invalid == "duplicate":
        existing_header.append("value")
        values.append("must not be dropped")
    elif invalid == "extra_value":
        values.append("must not be dropped")
    else:
        delimiter = ";"
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, delimiter=delimiter)
    writer.writerow(existing_header)
    writer.writerow(values)
    path.write_bytes(buffer.getvalue().encode("utf-8-sig" if bom else "utf-8"))
    original = path.read_bytes()
    with pytest.raises(ValueError):
        reporting_csv.commit_numbered_rows(
            path, header, [[2, "new", "new value"]],
            identity=("participant_session_number", "run_id"),
        )
    assert path.read_bytes() == original
    assert not list(tmp_path.glob(".*.tmp"))


def test_bom_history_migration_keeps_original_on_replace_failure(tmp_path, monkeypatch):
    path = tmp_path / session_export.SESSION_CONDITION_HISTORY_FILENAME
    path.write_text("run_id\r\nexisting\r\n", encoding="utf-8-sig", newline="")
    original = path.read_bytes()
    monkeypatch.setattr(
        reporting_csv, "replace_file_atomically", Mock(side_effect=PermissionError("file open")),
    )
    with pytest.raises(PermissionError, match="file open"):
        reporting_csv.commit_numbered_rows(
            path, ["participant_session_number", "run_id"], [[2, "new"]],
            identity=("participant_session_number", "run_id"),
        )
    assert path.read_bytes() == original
    assert not list(tmp_path.glob(".*.tmp"))


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("damaged_row", ['001,"unfinished\r\n002,second\r\n', "001\r\n"])
def test_damaged_record_blocks_history_replacement_and_visit_reservation(
    tmp_path, legacy, damaged_row,
):
    path = tmp_path / "logs" / session_export.SESSION_CONDITION_HISTORY_FILENAME
    path.parent.mkdir()
    columns = ["participant_number", "session_id"]
    path.write_bytes((",".join(columns) + "\r\n" + damaged_row).encode("utf-8-sig"))
    original = path.read_bytes()
    if legacy:
        columns.append("participant_session_number")
    with pytest.raises(ValueError, match="malformed rows"):
        resolve_next_participant_session_number(tmp_path, "001")
    with pytest.raises(ValueError, match="malformed rows"):
        reporting_csv.commit_numbered_rows(path, columns, [], identity=("participant_number",))
    assert path.read_bytes() == original
    assert list(path.parent.iterdir()) == [path]


@pytest.mark.parametrize("report", ["group", "fixation", "attentional-blink"])
def test_failed_manual_workbook_write_preserves_previous_file(tmp_path, monkeypatch, report):
    destination = tmp_path / "exports" / "summary.xlsx"
    destination.parent.mkdir()
    destination.write_bytes(b"previously saved report")

    def interrupted_save(_workbook, path):
        Path(path).write_bytes(b"partial ZIP")
        raise OSError("interrupted write")

    monkeypatch.setattr(participant_workbooks.Workbook, "save", interrupted_save)
    if report == "group":
        history = tmp_path / "logs" / session_export.SESSION_CONDITION_HISTORY_FILENAME
        history.parent.mkdir()
        history.write_text("participant_number,session_id\n001,visit\n", encoding="utf-8")
        with pytest.raises(OSError, match="interrupted write"):
            session_export.write_group_summary(tmp_path, destination)
    elif report == "fixation":
        with pytest.raises(fixation_report.FixationExportError):
            fixation_report.write_fixation_task_accuracy_xlsx(
                fixation_report.FixationCrossDataSummary(1, 1, 1, 100, None, ()), destination,
            )
    else:
        with pytest.raises(attentional_blink_report.AttentionalBlinkExportError):
            attentional_blink_report.write_attentional_blink_accuracy_xlsx(
                attentional_blink_report.AttentionalBlinkDataSummary((), (), 0, 0, 0), destination,
            )
    assert destination.read_bytes() == b"previously saved report"
    assert list(destination.parent.iterdir()) == [destination]


def _legacy_history(root: Path, **changes: str) -> Path:
    history = root / "logs" / session_export.SESSION_CONDITION_HISTORY_FILENAME
    history.parent.mkdir(exist_ok=True)
    with history.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=session_export.SESSION_CONDITION_HISTORY_HEADER)
        writer.writeheader()
        for day, electrode in enumerate(("C4", "O2"), 1):
            for index in (1, 2):
                row = dict(
                    participant_number="001", session_id="reused", participant_age=21 + day,
                    logged_at_utc=f"2026-01-0{day}T12:00:00+00:00",
                    manual_removed_electrodes=electrode, manual_removed_electrodes_recorded=True,
                    session_aborted=day == 2, run_aborted=day == 2 and index == 2,
                    condition_id=str(index), run_id=f"r{index}", total_targets=10,
                    hit_count=index, mean_rt_ms=400,
                )
                writer.writerow(row | (changes if day == 1 and index == 1 else {}))
    return history


def test_unnumbered_compact_visit_identity_is_shared_by_workbook_sheets(tmp_path):
    _legacy_history(tmp_path)
    workbook = load_workbook(session_export.write_participant_summary(tmp_path))
    try:
        def column(sheet, name):
            rows = workbook[sheet].values
            index = next(rows).index(name)
            return [row[index] for row in rows]

        assert column("Participant Summary", "Include In Analysis") == ["Y", "N"]
        assert column("Demographics", "Age") == [22, 23]
        assert column("Demographics", "Manually Removed Electrodes") == ["C4", "O2"]
        assert column("Fixation by Condition", "Include In Analysis") == ["Yes"] * 2 + ["No"] * 2
    finally:
        workbook.close()


@pytest.mark.parametrize("changes", [
    {"hit_count": "999"}, {"mean_rt_ms": ""}, {"session_aborted": "damaged"},
    {"run_aborted": "?"}, {"total_targets": "-2"}, {"mean_rt_ms": "nan"},
])
def test_malformed_history_cannot_replace_valid_workbooks(tmp_path, changes):
    _legacy_history(tmp_path)
    participant = session_export.write_participant_summary(tmp_path)
    group = session_export.write_group_summary(tmp_path, tmp_path / "group.xlsx")
    path = _legacy_history(tmp_path, **changes)
    before = [item.read_bytes() for item in (participant, group, path)]
    with pytest.raises(ValueError, match="history row"):
        session_export.write_participant_summary(tmp_path)
    with pytest.raises(ValueError, match="history row"):
        session_export.write_group_summary(tmp_path, group)
    with pytest.raises(fixation_report.FixationDataError, match="history row"):
        fixation_report.load_fixation_cross_data(tmp_path)
    assert before == [item.read_bytes() for item in (participant, group, path)]


def test_summary_workbooks_preserve_literal_metadata(tmp_path):
    history = tmp_path / "logs" / session_export.SESSION_CONDITION_HISTORY_FILENAME
    history.parent.mkdir()
    history.write_text(
        "participant_number,session_id,participant_sex,run_id,run_seed\n001,visit,=literal,run,11\n",
        encoding="utf-8",
    )
    participant = session_export.write_participant_summary(tmp_path)
    group = session_export.write_group_summary(tmp_path, tmp_path / "group.xlsx")
    for path, sheet, row in ((participant, "Participant Summary", 2), (group, "Group Summary", 3)):
        workbook = load_workbook(path)
        try:
            worksheet = workbook[sheet]
            column = next(cell.column for cell in worksheet[1] if cell.value == "Sex")
            assert worksheet.cell(row, column).value == "=literal"
            assert worksheet.cell(row, column).data_type == "s"
        finally:
            workbook.close()


@pytest.mark.parametrize("failure", ["feedback", "completion", "cleanup"])
def test_single_run_preserves_completed_results_before_later_failure(
    execution, monkeypatch, failure,
):
    root, plan = execution
    run = plan.ordered_entries()[0].run_spec
    output = root / "runs" / run.run_id
    engine = StubEngine({})
    worker = RuntimeWorker(engine)
    original = RuntimeError(failure)

    def fail_after_playback(*_args, **_kwargs):
        saved = read_json_file(output / "run_summary.json", RunExecutionSummary)
        assert saved.completed_frames == run.display.total_frames
        assert not saved.aborted
        raise original

    if failure == "feedback":
        monkeypatch.setattr(worker, "_show_condition_feedback", fail_after_playback)
    else:
        monkeypatch.setattr(
            engine, "show_completion_screen" if failure == "completion" else "close_session",
            fail_after_playback,
        )
    with pytest.raises(RuntimeError) as caught:
        worker.execute(
            root, run, output, participant_number="0007",
            runtime_options={"experiment_test_mode": True},
        )
    assert caught.value is original
    saved = read_json_file(output / "run_summary.json", RunExecutionSummary)
    assert saved.completed_frames == run.display.total_frames
    assert saved.runtime_metadata.test_mode is True


@pytest.mark.parametrize("mode", ["single", "full", "compact"])
def test_final_trigger_reset_failure_retains_returned_playback_results(
    execution, monkeypatch, recording_transport, mode,
):
    root, plan = execution
    first = plan.ordered_entries()[0]
    engine = StubEngine({})
    original = engine.run_condition
    played = []

    def capture_playback(*args, **kwargs):
        result = original(*args, **kwargs)
        played.append(result)
        return result

    monkeypatch.setattr(engine, "run_condition", capture_playback)
    monkeypatch.setattr(
        run_worker, "_finish_triggerbox_pulse",
        Mock(side_effect=TriggerEmissionError("Brain Products pulse reset failed: fake reset")),
    )
    worker = RuntimeWorker(engine)
    if mode == "single":
        result = worker.execute(
            root, first.run_spec, root / "runs" / "visit", participant_number="0007",
            runtime_options={"serial_port": "COM3"},
        )
        saved_path = root / "runs" / "visit" / "run_summary.json"
    else:
        session = worker.execute_session(
            root, plan, root / "runs" / "visit", participant_number="0007",
            participant_session_number=1,
            runtime_options={"export_mode": mode, "serial_port": "COM3"},
        )
        assert session.aborted
        (result,) = session.run_results
        if mode == "full":
            saved_path = root / "runs" / "visit" / first.run_id / "run_summary.json"
        else:
            saved_path = next(
                (root / "logs" / session_export.TASK_CHECKPOINT_DIRNAME).glob("*.run.json")
            )
        (recovery,) = query_condition_recovery(root).records
        assert recovery.playback_completed
        assert recovery.run_id == first.run_id
        assert recovery.can_rerun
    assert result.aborted
    assert "fake reset" in result.abort_reason
    (played_result,) = played
    saved = read_json_file(saved_path, RunExecutionSummary)
    for retained in (result, saved):
        assert retained.completed_frames == first.run_spec.display.total_frames
        assert retained.frame_intervals == played_result.frame_intervals
        assert [(response.key, response.frame_index) for response in retained.response_log] == [
            (response.key, response.frame_index) for response in played_result.response_log
        ]
        assert retained.runtime_metadata.actual_refresh_hz == 60.0


@pytest.mark.parametrize("mode", ["single", "full", "compact"])
@pytest.mark.parametrize("secondary_failure", ["cleanup", "export"])
def test_original_trigger_error_survives_secondary_failure(
    execution, monkeypatch, mode, secondary_failure,
):
    root, plan = execution
    original = TriggerEmissionError("fake reset failed")
    monkeypatch.setattr(
        run_worker, "_finish_triggerbox_pulse", Mock(side_effect=original),
    )
    engine = StubEngine({})
    secondary = OSError(f"secondary {secondary_failure} failed")
    if secondary_failure == "cleanup":
        monkeypatch.setattr(engine, "close_session", Mock(side_effect=secondary))
    else:
        monkeypatch.setattr(
            run_worker,
            "write_run_artifacts" if mode == "single" else "write_participant_summary",
            Mock(side_effect=secondary),
        )
    worker = RuntimeWorker(engine)
    with pytest.raises(TriggerEmissionError) as caught:
        if mode == "single":
            worker.execute(
                root, plan.ordered_entries()[0].run_spec, root / "runs" / "visit",
                participant_number="0007", runtime_options={"experiment_test_mode": True},
            )
        else:
            worker.execute_session(
                root, plan, root / "runs" / "visit", participant_number="0007",
                runtime_options={"export_mode": mode, "experiment_test_mode": True},
            )
    assert caught.value is original


@pytest.mark.parametrize("export_mode", ["full", "compact"])
def test_final_recovery_write_preserves_original_trigger_error(
    execution, monkeypatch, recording_transport, export_mode,
):
    root, plan = execution
    original = TriggerEmissionError("fake reset failed")
    secondary = OSError("recovery storage unavailable")
    monkeypatch.setattr(
        run_worker, "_finish_triggerbox_pulse", Mock(side_effect=original),
    )
    monkeypatch.setattr(ConditionRecoveryRecorder, "finish", Mock(side_effect=secondary))
    with pytest.raises(TriggerEmissionError) as caught:
        RuntimeWorker(StubEngine({})).execute_session(
            root, plan, root / "runs" / "visit", participant_number="0007",
            runtime_options={"export_mode": export_mode, "serial_port": "COM3"},
        )
    assert caught.value is original
    assert caught.value.__cause__ is secondary
    (recovery,) = query_condition_recovery(root).records
    assert recovery.playback_completed
    assert recovery.run_id == plan.ordered_entries()[0].run_id


@pytest.mark.parametrize("failure", ["feedback", "next_condition", "cleanup", "feedback_cleanup"])
def test_compact_completed_results_survive_later_failure(execution, monkeypatch, failure):
    root, plan = execution
    engine = StubEngine({})
    worker = RuntimeWorker(engine)
    original = RuntimeError(failure)
    if failure.startswith("feedback"):
        monkeypatch.setattr(worker, "_show_condition_feedback", Mock(side_effect=original))
    if failure == "next_condition":
        run = engine.run_condition
        calls = 0

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise original
            return run(*args, **kwargs)

        monkeypatch.setattr(engine, "run_condition", fail_second)
    if "cleanup" in failure:
        monkeypatch.setattr(
            engine, "close_session",
            Mock(side_effect=original if failure == "cleanup" else ValueError("cleanup")),
        )
    with pytest.raises(RuntimeError) as caught:
        _execute(root, plan, worker)
    assert caught.value is original
    paths = list((root / "logs" / session_export.TASK_CHECKPOINT_DIRNAME).glob("*.session.json"))
    assert len(paths) == 1
    checkpoint = read_json_file(paths[0], SessionExecutionSummary)
    assert checkpoint.aborted
    assert checkpoint.completed_condition_count >= 1
    assert checkpoint.run_results[0].completed_frames > 0
    assert "Session interrupted" in checkpoint.abort_reason
    assert not (root / "runs").exists()
    rows = _read_csv_rows(root / "logs" / session_export.SESSION_CONDITION_HISTORY_FILENAME)
    assert rows[0]["session_aborted"] == "True"


def test_report_failure_retains_checkpoint_and_retry_does_not_duplicate(execution, monkeypatch):
    root, plan = execution
    original_writer = participant_workbooks._write_participant_summary_xlsx
    monkeypatch.setattr(
        participant_workbooks, "_write_participant_summary_xlsx",
        Mock(side_effect=PermissionError("workbook open")),
    )
    with pytest.raises(PermissionError, match="workbook open"):
        _execute(root, plan, RuntimeWorker(StubEngine({})))
    checkpoint_path = next(
        (root / "logs" / session_export.TASK_CHECKPOINT_DIRNAME).glob("*.session.json")
    )
    summary = read_json_file(checkpoint_path, SessionExecutionSummary)
    assert not summary.aborted
    assert summary.completed_condition_count == plan.total_runs
    monkeypatch.setattr(participant_workbooks, "_write_participant_summary_xlsx", original_writer)
    session_export.append_session_condition_history(root, plan, summary)
    session_export.append_session_condition_history(root, plan, summary)
    rows = _read_csv_rows(root / "logs" / session_export.SESSION_CONDITION_HISTORY_FILENAME)
    assert len(rows) == plan.total_runs


def test_concurrent_history_retries_keep_separate_visits(execution):
    root, plan = execution
    summary = _execute(root, plan, RuntimeWorker(StubEngine({})))
    second = summary.model_copy(update={"participant_session_number": 2})
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(
            lambda result: session_export.append_session_condition_history(
                root, plan, result, refresh_reports=False,
            ),
            [summary, second, summary, second],
        ))
    rows = _read_csv_rows(root / "logs" / session_export.SESSION_CONDITION_HISTORY_FILENAME)
    assert len(rows) == plan.total_runs * 2
    assert {row["participant_session_number"] for row in rows} == {"1", "2"}
    assert not list((root / "logs" / session_export.TASK_CHECKPOINT_DIRNAME).glob("*.session.json"))


def test_task_response_commit_is_retry_safe_and_preserves_visits(execution):
    root, plan = execution
    summary = _execute(root, plan, RuntimeWorker(StubEngine({})))
    run = summary.run_results[0]
    response = TaskResponseRecord(
        response_index=0, task_id="test", step_id="answer", phase=TaskPhase.POST_CONDITION,
        condition_id=run.condition_id, run_id=run.run_id, block_index=0, global_order_index=0,
        repetition_index=0, text_value="raw answer",
    )
    run.task_responses.append(response)
    for visit in [1, 1, 2, 2]:
        session_export.append_compact_task_responses(
            root, plan, summary.model_copy(update={"participant_session_number": visit}),
        )
    rows = _read_csv_rows(root / "logs" / session_export.TASK_RESPONSES_FILENAME)
    assert len(rows) == 2
    assert {row["participant_session_number"] for row in rows} == {"1", "2"}


def test_complete_history_does_not_load_legacy_plan(tmp_path, monkeypatch):
    lookup = Mock(side_effect=AssertionError("unnecessary historical plan read"))
    monkeypatch.setattr(participant_workbooks, "_session_plan_run_seed_lookup", lookup)
    assert participant_workbooks._image_display_order_seed_text(
        tmp_path, [{"run_id": "r1", "run_seed": "77", "output_dir": "runs/old"}],
    ) == "r1=77"
    lookup.assert_not_called()


def test_incomplete_history_loads_one_legacy_plan(tmp_path, monkeypatch):
    lookup = Mock(return_value={"r1": "11", "r2": "22", "r3": "33"})
    monkeypatch.setattr(participant_workbooks, "_session_plan_run_seed_lookup", lookup)
    assert participant_workbooks._image_display_order_seed_text(tmp_path, [
        {"run_id": "r1", "run_seed": "77", "output_dir": "runs/old"},
        {"run_id": "r2", "run_seed": ""}, {"run_id": "r3"},
    ]) == "r1=77; r2=22; r3=33"
    lookup.assert_called_once_with(tmp_path, "runs/old")


def test_atomic_workbook_failure_preserves_previous_file(tmp_path, monkeypatch):
    path = tmp_path / "summary.xlsx"
    participant_workbooks._write_participant_summary_xlsx(path, [])
    original = path.read_bytes()
    monkeypatch.setattr(
        research_io, "replace_file_atomically", Mock(side_effect=PermissionError("locked")),
    )
    with pytest.raises(PermissionError, match="locked"):
        participant_workbooks._write_participant_summary_xlsx(path, [])
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


def test_post_task_failure_preserves_completed_stream(execution, monkeypatch):
    from fpvs_studio.runtime import run_worker

    root, plan = execution
    original_runner = run_worker.run_task_modules
    calls = 0

    def fail_post_task(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            run = kwargs["run_spec"]
            kwargs["checkpoint"].append(TaskResponseRecord(
                response_index=0, task_id="test", step_id="partial",
                phase=TaskPhase.POST_CONDITION, condition_id=run.condition.condition_id,
                run_id=run.run_id, block_index=0, global_order_index=0, repetition_index=0,
                text_value="partial private answer",
            ))
            raise ValueError("post task rendering failed")
        return original_runner(*args, **kwargs)

    monkeypatch.setattr(run_worker, "run_task_modules", fail_post_task)
    with pytest.raises(ValueError, match="post task rendering failed"):
        _execute(root, plan, RuntimeWorker(StubEngine({})))
    checkpoint_path = next(
        (root / "logs" / session_export.TASK_CHECKPOINT_DIRNAME).glob("*.session.json")
    )
    summary = read_json_file(checkpoint_path, SessionExecutionSummary)
    assert summary.completed_condition_count == 1
    assert summary.run_results[0].completed_frames > 0
    assert summary.run_results[0].task_flow_aborted
    assert not summary.run_results[0].task_flow_completed
    assert "partial private answer" not in checkpoint_path.read_text(encoding="utf-8")
    journal_path = session_export.compact_task_checkpoint_path(
        root, participant_number="0007", participant_session_number=1, session_id=plan.session_id,
    )
    assert "partial private answer" in journal_path.read_text(encoding="utf-8")


def test_original_presentation_error_survives_finalization_failure(execution, monkeypatch):
    root, plan = execution
    worker = RuntimeWorker(StubEngine({}))
    original = RuntimeError("feedback failed")
    monkeypatch.setattr(worker, "_show_condition_feedback", Mock(side_effect=original))
    monkeypatch.setattr(
        participant_workbooks, "_write_participant_summary_xlsx",
        Mock(side_effect=PermissionError("workbook locked")),
    )
    with pytest.raises(RuntimeError) as caught:
        _execute(root, plan, worker)
    assert caught.value is original
    assert isinstance(caught.value.__cause__, PermissionError)


def test_run_checkpoint_excludes_raw_task_answers(execution):
    root, plan = execution
    summary = _execute(root, plan, RuntimeWorker(StubEngine({})))
    run = summary.run_results[0]
    run.task_responses.append(TaskResponseRecord(
        response_index=0, task_id="test", step_id="answer", phase=TaskPhase.POST_CONDITION,
        condition_id=run.condition_id, run_id=run.run_id, block_index=0, global_order_index=0,
        repetition_index=0, text_value="private raw answer",
    ))
    path = session_export.write_compact_run_checkpoint(root, run)
    assert "private raw answer" not in path.read_text(encoding="utf-8")
    assert "task_responses" not in path.read_text(encoding="utf-8")


def test_csv_generator_failure_preserves_previous_export(tmp_path):
    path = tmp_path / "events.csv"
    path.write_bytes(b"previous complete export")

    def interrupted_rows():
        yield [1]
        raise OSError("source failed mid-export")

    with pytest.raises(OSError, match="source failed mid-export"):
        reporting_csv.write_csv(path, ["event"], interrupted_rows())
    assert path.read_bytes() == b"previous complete export"
    assert list(tmp_path.iterdir()) == [path]


def test_numbered_retry_preserves_legacy_rows_and_existing_order(tmp_path):
    path = tmp_path / "history.csv"
    header = ["participant_session_number", "run_id", "value"]
    reporting_csv.write_csv(path, header, [["", "legacy", "original"], ["1", "r1", "old"]])
    for rows in ([[2, "r1", "second"]], [[1, "r1", "corrected"]]):
        reporting_csv.commit_numbered_rows(
            path, header, rows, identity=("participant_session_number", "run_id"),
        )
    assert _read_csv_rows(path) == [
        {"participant_session_number": "", "run_id": "legacy", "value": "original"},
        {"participant_session_number": "1", "run_id": "r1", "value": "corrected"},
        {"participant_session_number": "2", "run_id": "r1", "value": "second"},
    ]
