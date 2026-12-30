"""Read-only interruption discovery and exact occurrence reruns without presentation."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from tests.unit.runtime_launcher_helpers import StubEngine

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.execution import AcquisitionEvidence, RunExecutionSummary
from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.core.serialization import read_json_file, write_json_file
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.core.task_models import TaskModuleSpec, TaskStepSpec
from fpvs_studio.engines.base import TaskEngineInput
from fpvs_studio.runtime import condition_recovery, triggers
from fpvs_studio.runtime.acquisition_evidence import AcquisitionEvidenceRecorder
from fpvs_studio.runtime.condition_recovery import (
    ConditionRecoveryRecorder,
    acknowledge_condition_recovery,
    build_recovery_session_plan,
    build_replacement_session_plan,
    ensure_project_update_recovery_ready,
    query_condition_recovery,
)
from fpvs_studio.runtime.run_worker import RuntimeWorker
from fpvs_studio.runtime.triggers import TriggerEmissionError
from fpvs_studio.triggers.null_backend import NullBackend


@pytest.fixture(autouse=True)
def recording_transport(monkeypatch):
    """Exercise real recording recovery with an in-memory serial transport."""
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
        multi_condition_project,
        project_root=multi_condition_project_root,
        refresh_hz=60.0,
        random_seed=77,
    )
    return multi_condition_project_root, plan


def _record(root, plan):
    return ConditionRecoveryRecorder(
        root,
        plan,
        participant_number="0012",
        participant_session_number=3,
    )


def _files(root, *, exclude_locks=False):
    root = filesystem_path(root)
    return {
        path.relative_to(root): path.read_bytes() for path in root.rglob("*")
        if path.is_file() and not (exclude_locks and path.suffix == ".lock")
    }


def test_query_empty_project_creates_nothing(tmp_path):
    assert not query_condition_recovery(tmp_path).records
    assert list(tmp_path.iterdir()) == []


def test_project_update_recovery_guard_is_empty_read_only_and_cancellable(tmp_path):
    ensure_project_update_recovery_ready(tmp_path)
    assert list(tmp_path.iterdir()) == []
    cancel = Event()
    cancel.set()
    with pytest.raises(InterruptedError, match="canceled"):
        ensure_project_update_recovery_ready(tmp_path, cancel_event=cancel)
    assert list(tmp_path.iterdir()) == []


def test_project_update_recovery_guard_blocks_live_then_unreviewed_and_allows_review(execution):
    root, plan = execution
    recorder = _record(root, plan)
    recorder.start_run(plan.ordered_entries()[0].run_id)
    try:
        with pytest.raises(ValueError, match="Close other Studio instances"):
            ensure_project_update_recovery_ready(root)
    finally:
        recorder.close()
    before = _files(root)
    with pytest.raises(ValueError, match="resolve interrupted runs"):
        ensure_project_update_recovery_ready(root)
    assert _files(root) == before
    acknowledge_condition_recovery(root, query_condition_recovery(root).records)
    reviewed = _files(root)
    ensure_project_update_recovery_ready(root)
    assert _files(root) == reviewed


@pytest.mark.parametrize("state", ["completed", "cancelled"])
def test_project_update_recovery_guard_allows_terminal_history(execution, state, monkeypatch):
    root, plan = execution
    recorder = _record(root, plan)
    _acquisition(root, plan, execution_id=recorder.execution_id, mode=None)
    recorder.finish(state)
    recorder.close()
    before = _files(root)
    read = Mock(wraps=condition_recovery._bounded_read)
    monkeypatch.setattr(condition_recovery, "_bounded_read", read)
    report = query_condition_recovery(root)
    assert report.records == () and report.warnings == ()
    assert sum(call.args[1] is AcquisitionEvidence for call in read.call_args_list) == 1

    read.reset_mock()
    ensure_project_update_recovery_ready(root)
    assert sum(call.args[1] is AcquisitionEvidence for call in read.call_args_list) == 2
    assert _files(root) == before


def test_project_update_recovery_guard_rejects_unknown_lifetime_and_corruption(execution):
    root, plan = execution
    recorder = _record(root, plan)
    recorder.close()
    lock = root / "logs/.condition-recovery" / (recorder.execution_id + ".lock")
    lock.unlink()
    before = _files(root)
    with pytest.raises(ValueError, match="Interruption evidence needs review"):
        ensure_project_update_recovery_ready(root)
    assert _files(root) == before
    checkpoint = lock.with_suffix(".json")
    checkpoint.write_text("bad json", encoding="utf-8")
    before = _files(root)
    with pytest.raises(ValueError, match="Interruption evidence needs review"):
        ensure_project_update_recovery_ready(root)
    assert _files(root) == before


def test_live_execution_is_hidden_and_dead_owner_is_discovered_read_only(execution):
    root, plan = execution
    recorder = _record(root, plan)
    recorder.start_run(plan.ordered_entries()[1].run_id)
    recorder.stage("playback")
    assert not query_condition_recovery(root).records
    recorder.close()  # Abrupt exit leaves the running checkpoint; the OS releases its lock.
    before = _files(root)
    report = query_condition_recovery(root)
    assert not report.warnings
    (record,) = report.records
    assert record.stage == "playback"
    assert record.status == "interrupted"
    assert record.run_ordinal == 2
    assert record.participant_number == "0012"
    assert not record.playback_completed
    assert record.can_rerun
    assert _files(root) == before


@pytest.mark.parametrize("state", ["completed", "cancelled"])
def test_terminal_execution_is_not_reported_as_crashed(execution, state):
    root, plan = execution
    recorder = _record(root, plan)
    recorder.start_run(plan.ordered_entries()[0].run_id)
    recorder.finish(state)
    recorder.close()
    assert not query_condition_recovery(root).records
    assert not list((root / "logs" / ".condition-recovery").glob("*.plan.json"))


@pytest.mark.parametrize("mode", ["experiment_test_mode", "pilot_mode"])
@pytest.mark.parametrize("outcome", ["completed", "escape", "error", "process_loss"])
@pytest.mark.parametrize("export_mode", ["compact", "full"])
def test_test_pilot_sessions_never_persist_incomplete_conditions(
    execution, monkeypatch, mode, outcome, export_mode,
):
    root, plan = execution
    worker = RuntimeWorker(StubEngine({"abort_on_transition": outcome == "escape"}))

    class SimulatedProcessLoss(BaseException):
        pass

    error = SimulatedProcessLoss if outcome == "process_loss" else RuntimeError
    if outcome in {"error", "process_loss"}:
        monkeypatch.setattr(worker, "_show_condition_feedback", Mock(side_effect=error))

    def execute():
        return worker.execute_session(
            root, plan, root / "runs" / "visit", participant_number="0012",
            runtime_options={"export_mode": export_mode, mode: True},
        )

    if outcome in {"error", "process_loss"}:
        with pytest.raises(error):
            execute()
    else:
        assert execute().aborted is (outcome == "escape")
    receipt, = (root / "logs" / "acquisition").glob("*.acquisition-v1.json")
    assert "session_markers" not in json.loads(receipt.read_text())
    assert not (root / "logs" / ".condition-recovery").exists()
    report = query_condition_recovery(root)
    assert not report.records
    assert not report.warnings
    ensure_project_update_recovery_ready(root)


def test_explicit_replacement_selects_one_occurrence_and_uses_new_plan(execution):
    _root, plan = execution
    first = plan.ordered_entries()[0]
    before = plan.model_dump_json()
    replacement = build_replacement_session_plan(plan, first.condition_id)
    assert replacement.total_runs == 1
    assert replacement.session_id != plan.session_id
    (selected,) = replacement.ordered_entries()
    assert selected.run_spec == first.run_spec
    assert selected.pre_tasks == first.pre_tasks
    assert selected.post_tasks == first.post_tasks
    assert replacement.random_seed == plan.random_seed
    assert plan.model_dump_json() == before
    with pytest.raises(ValueError, match="no longer present"):
        build_replacement_session_plan(plan, "deleted-condition")


def test_full_playback_artifacts_exist_before_later_task_failure(execution, monkeypatch):
    root, plan = execution
    worker = RuntimeWorker(StubEngine({}))
    first = plan.ordered_entries()[0]

    class SimulatedProcessLoss(BaseException):
        pass

    def fail_after_playback(*_args, **_kwargs):
        path = root / "runs" / "visit" / first.run_id / "run_summary.json"
        saved = read_json_file(path, RunExecutionSummary)
        assert saved.completed_frames > 0
        assert not saved.aborted
        raise SimulatedProcessLoss

    monkeypatch.setattr(worker, "_show_condition_feedback", fail_after_playback)
    with pytest.raises(SimulatedProcessLoss):
        worker.execute_session(
            root,
            plan,
            root / "runs" / "visit",
            participant_number="0012",
            runtime_options={"export_mode": "full", "serial_port": "COM3"},
        )
    assert not (root / "runs" / "visit" / "session_summary.json").exists()
    (record,) = query_condition_recovery(root).records
    assert record.playback_completed
    assert record.stage == "feedback"


def test_rerun_preserves_exact_occurrence_and_never_changes_original(execution):
    root, plan = execution
    selected = plan.ordered_entries()[-1]
    recorder = _record(root, plan)
    for entry in plan.ordered_entries()[:-1]:
        recorder.start_run(entry.run_id)
        recorder.playback_finished(entry.run_id, aborted=False)
    recorder.start_run(selected.run_id)
    recorder.stage("transition")
    recorder.close()
    (record,) = query_condition_recovery(root).records
    before = _files(root)
    recovered = build_recovery_session_plan(root, record)
    assert recovered.session_id != plan.session_id
    assert recovered.total_runs == recovered.block_count == 1
    (entry,) = recovered.ordered_entries()
    assert entry.run_id == selected.run_id
    assert entry.run_spec == selected.run_spec
    assert entry.pre_tasks == selected.pre_tasks
    assert entry.post_tasks == selected.post_tasks
    assert recovered.random_seed == plan.random_seed
    assert entry.global_order_index == entry.block_index == entry.index_within_block == 0
    assert record.run_ordinal == plan.total_runs
    assert len(record.completed_run_ids) == plan.total_runs - 1
    assert record.not_started_run_ids == ()
    assert _files(root) == before


def test_updated_stimulus_version_offers_replacement_only(execution, multi_condition_project):
    from fpvs_studio.core.serialization import save_project_file
    from fpvs_studio.core.study_lifecycle import get_study
    from fpvs_studio.core.study_versions import (
        commit_setup_change,
        current_version,
        ensure_working_setup,
        list_versions,
        prepare_setup_change,
    )

    root, plan = execution
    save_project_file(multi_condition_project, root / "project.json")
    ensure_working_setup(root)
    assert not list_versions(root)
    revision = current_version(root).version_id
    recorder = _record(root, plan)
    recorder.start_run(plan.ordered_entries()[0].run_id)
    recorder.close()
    legacy, = query_condition_recovery(root).records
    assert legacy.can_rerun and legacy.protocol_version_id is None

    path = root / "logs/acquisition" / f"{recorder.execution_id}.study-run-v1.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({
        "format_version": 1, "study_id": get_study(root).study_id,
        "protocol_version_id": revision, "project_id": plan.project_id,
        "execution_id": recorder.execution_id, "participant_number": "0012",
        "participant_session_number": 3, "session_id": plan.session_id,
    }), encoding="utf-8")
    known, = query_condition_recovery(root).records
    assert known.can_rerun and known.protocol_version_id == revision
    asset = next((root / "stimuli").rglob("*.png"))
    asset.write_bytes(asset.read_bytes() + b"changed")
    draft = prepare_setup_change(root, multi_condition_project, stimuli_changed=True)
    from fpvs_studio.runtime.participant_results import research_visits_by_version

    commit_setup_change(
        root, multi_condition_project, draft, "Replaced a stimulus", research_visits_by_version,
        save_version=True,
    )
    newer, = query_condition_recovery(root).records
    assert not newer.can_rerun and newer.protocol_version_id == revision
    with pytest.raises(ValueError, match="unavailable"):
        build_recovery_session_plan(root, known)


@pytest.mark.parametrize("export_mode", ["compact", "full"])
def test_feedback_failure_preserves_completed_playback_and_reports_distinct_stage(
    execution,
    monkeypatch,
    export_mode,
):
    root, plan = execution
    worker = RuntimeWorker(StubEngine({}))
    monkeypatch.setattr(
        worker, "_show_condition_feedback", Mock(side_effect=RuntimeError("feedback"))
    )
    with pytest.raises(RuntimeError, match="feedback"):
        worker.execute_session(
            root,
            plan,
            root / "runs" / "visit",
            participant_number="0012",
            participant_session_number=3,
            relative_output_dir="runs/visit",
            runtime_options={"export_mode": export_mode, "serial_port": "COM3"},
        )
    (record,) = query_condition_recovery(root).records
    first = plan.ordered_entries()[0]
    assert record.run_id == first.run_id
    assert record.playback_completed
    assert record.stage == "feedback"
    assert record.completed_run_ids == (first.run_id,)
    assert len(record.not_started_run_ids) == plan.total_runs - 1
    if export_mode == "full":
        summary = read_json_file(
            root / "runs" / "visit" / first.run_id / "run_summary.json",
            RunExecutionSummary,
        )
        assert summary.completed_frames > 0
        assert not summary.aborted
    else:
        assert not (root / "runs").exists()


def test_playback_failure_identifies_current_run_without_repeating_completed_runs(
    execution, monkeypatch
):
    root, plan = execution
    engine = StubEngine({})
    original = engine.run_condition
    calls = 0

    def run(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("playback")
        return original(*args, **kwargs)

    monkeypatch.setattr(engine, "run_condition", run)
    with pytest.raises(RuntimeError, match="playback"):
        RuntimeWorker(engine).execute_session(
            root,
            plan,
            root / "unused",
            participant_number="0012",
            runtime_options={"export_mode": "compact", "serial_port": "COM3"},
        )
    (record,) = query_condition_recovery(root).records
    assert record.run_ordinal == 2
    assert record.stage == "playback"
    assert not record.playback_completed
    assert record.completed_run_ids == (plan.ordered_entries()[0].run_id,)
    rerun = build_recovery_session_plan(root, record)
    assert [entry.run_id for entry in rerun.ordered_entries()] == [record.run_id]


def test_normal_escape_does_not_create_interruption_notice(execution):
    root, plan = execution
    summary = RuntimeWorker(StubEngine({"abort_on_transition": True})).execute_session(
        root,
        plan,
        root / "unused",
        participant_number="0012",
        runtime_options={"export_mode": "compact", "serial_port": "COM3"},
    )
    assert summary.aborted
    assert not query_condition_recovery(root).records


@pytest.mark.parametrize("export_mode", ["full", "compact"])
def test_trigger_failure_keeps_exact_interrupted_occurrence_available(
    execution, monkeypatch, export_mode,
):
    root, plan = execution
    engine = StubEngine({})
    original = engine.run_condition
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise TriggerEmissionError("fake transport write failed")
        return original(*args, **kwargs)

    monkeypatch.setattr(engine, "run_condition", fail_second)
    result = RuntimeWorker(engine).execute_session(
        root, plan, root / "runs" / "visit", participant_number="0012",
        runtime_options={"export_mode": export_mode, "serial_port": "COM3"},
    )
    assert result.aborted
    assert "fake transport write failed" in result.abort_reason
    (record,) = query_condition_recovery(root).records
    assert record.status == "interrupted"
    assert record.stage == "playback"
    assert record.run_ordinal == 2
    assert not record.playback_completed
    assert record.completed_run_ids == (plan.ordered_entries()[0].run_id,)
    assert record.can_rerun
    assert build_recovery_session_plan(root, record).ordered_entries()[0] == (
        plan.ordered_entries()[1].model_copy(
            update={"global_order_index": 0, "block_index": 0, "index_within_block": 0},
        )
    )


@pytest.mark.parametrize("export_mode", ["compact", "full"])
@pytest.mark.parametrize("interrupted", [False, True])
def test_native_timed_pre_task_to_playback_has_no_recovery_writes(
    multi_condition_project, multi_condition_project_root, monkeypatch, export_mode, interrupted,
):
    from tests.unit.test_masking_runtime import _plan

    root = multi_condition_project_root
    original = _plan(multi_condition_project, root)
    plan = build_replacement_session_plan(original, original.ordered_entries()[0].condition_id)
    entry = plan.ordered_entries()[0]
    entry.post_tasks = []
    entry.pre_tasks = [
        TaskModuleSpec(
            task_id="lead-in",
            name="Lead-in",
            phase="pre_condition",
            occurrence="every_entry",
            random_seed=1,
            steps=[
                TaskStepSpec(
                    step_id="fixation",
                    kind="timed_feedback",
                    text="+",
                    duration_seconds=1.0,
                    random_seed=1,
                )
            ],
        )
    ]
    entry.show_condition_start_gate = False
    entry.condition_presentation_index = entry.condition_presentation_count = None
    plan = SessionPlan.model_validate(
        plan.model_copy(update={
            "schema_version": "1.4.0", "authored_task_flow": True, "ordering_policy": None,
            "randomization_mode": None, "randomization_seeds": None,
            "randomization_algorithm_version": None,
        }).model_dump()
    )
    timing_active = False
    task_shown = False
    original_write = condition_recovery.write_json_file

    class SimulatedProcessLoss(BaseException):
        pass

    def checked_write(*args, **kwargs):
        assert not timing_active, "Recovery I/O entered the timed pre-task/playback interval."
        return original_write(*args, **kwargs)

    class TimedEngine(StubEngine):
        def render_task_step(self, step, _project_root):
            nonlocal timing_active, task_shown
            assert step.duration_frames == 60
            checkpoint = next((root / "logs" / ".condition-recovery").glob("*.lock"))
            assert json.loads(checkpoint.with_suffix(".json").read_text())["stage"] == "armed"
            task_shown = timing_active = True
            return TaskEngineInput(reaction_time_s=1.0)

        def run_condition(self, *args, **kwargs):
            nonlocal timing_active
            assert timing_active
            if interrupted:
                raise SimulatedProcessLoss
            result = super().run_condition(*args, **kwargs)
            timing_active = False
            return result

    monkeypatch.setattr(condition_recovery, "write_json_file", checked_write)
    worker = RuntimeWorker(TimedEngine({}))

    def execute():
        return worker.execute_session(
            root,
            plan,
            root / "runs" / "visit",
            participant_number="0012",
            runtime_options={"export_mode": export_mode, "serial_port": "COM3"},
        )

    if interrupted:
        with pytest.raises(SimulatedProcessLoss):
            execute()
        (record,) = query_condition_recovery(root).records
        assert record.stage == "armed"
        assert not record.playback_completed
        assert record.can_rerun
    else:
        assert not execute().aborted
        assert not query_condition_recovery(root).records
    assert task_shown


def test_historical_acquisition_identifies_sixth_occurrence_and_requires_confirmation(execution):
    root, original = execution
    # Repeated conditions retain occurrence identity; a condition-name match is insufficient.
    entries = original.ordered_entries()
    runs = [
        entries[index % len(entries)].run_spec.model_copy(
            deep=True,
            update={"run_id": f"run_{index + 1:03d}"},
        )
        for index in range(8)
    ]
    recorder = AcquisitionEvidenceRecorder(
        root,
        runs,
        project_id=original.project_id,
        session_id=original.session_id,
        participant_number="0012",
        participant_session_number=1,
        runtime_options={"serial_port": "COM3"},
    )
    evidence = recorder.evidence
    assert evidence is not None and recorder.path is not None
    evidence.state = "running"
    for run in evidence.runs[:5]:
        run.state = "completed"
    evidence.runs[5].state = "started"
    write_json_file(recorder.path, evidence)
    before = _files(root)
    report = query_condition_recovery(root)
    (record,) = report.records
    assert record.status == "unverified"
    assert record.run_id == "run_006"
    assert record.run_ordinal == 6
    assert len(record.completed_run_ids) == 5
    assert record.not_started_run_ids == ("run_007", "run_008")
    assert not record.playback_completed
    assert not record.can_rerun
    assert "Original schedule or protocol unavailable" in report.warnings[0]
    assert _files(root) == before


def test_legacy_plan_requires_operator_confirmation(execution):
    root, plan = execution
    recorder = AcquisitionEvidenceRecorder(
        root,
        [entry.run_spec for entry in plan.ordered_entries()],
        project_id=plan.project_id,
        session_id=plan.session_id,
        participant_number="0012",
        runtime_options={},
    )
    recorder.start_run(plan.ordered_entries()[0].run_id, 0)
    write_json_file(root / "runs" / "old" / "session_plan.json", plan)
    (record,) = query_condition_recovery(root).records
    assert record.can_rerun
    with pytest.raises(ValueError, match="Confirm"):
        build_recovery_session_plan(root, record)
    assert build_recovery_session_plan(root, record, allow_unverified=True).total_runs == 1


def test_legacy_discovery_reuses_reads_for_unmatched_receipts(execution, monkeypatch):
    root, plan = execution
    receipts = [_acquisition(root, plan, mode=None, participant=f"01{index}") for index in range(3)]
    for index in range(4):
        write_json_file(
            root / "runs" / f"nonmatch-{index}" / "session_plan.json",
            plan.model_copy(update={"session_id": f"other-session-{index}"}),
        )
    malformed = root / "runs/malformed/session_plan.json"
    malformed.parent.mkdir()
    malformed.write_text("{unfinished", encoding="utf-8")
    before = _files(root)
    read = Mock(wraps=condition_recovery._bounded_read)
    monkeypatch.setattr(condition_recovery, "_bounded_read", read)

    report = query_condition_recovery(root)

    assert len(report.records) == len(receipts)
    assert all(not item.can_rerun for item in report.records)
    assert report.warnings == tuple(
        f"Original schedule or protocol unavailable for {execution_id}."
        for execution_id in sorted(receipt.evidence.execution_id for receipt in receipts)
    )
    plan_read_folders = [
        call.args[0].parent.name for call in read.call_args_list if call.args[1] is SessionPlan
    ]
    assert sorted(plan_read_folders) == ["malformed"] * len(receipts) + [
        f"nonmatch-{index}" for index in range(4)
    ]
    assert _files(root) == before


def test_legacy_discovery_keeps_first_match_and_dedicated_plan_precedence(execution, monkeypatch):
    root, plan = execution
    legacy = _acquisition(root, plan, mode=None)
    project_names = {"first-written": "First legacy plan", "second-written": "Second legacy plan"}
    for folder, name in project_names.items():
        write_json_file(root / "runs" / folder / "session_plan.json",
                        plan.model_copy(update={"project_name": name}))
    expected_first = next((root / "runs").glob("*/session_plan.json")).parent.name
    dedicated = _checkpoint(root, plan.model_copy(update={"project_name": "Dedicated plan"}))
    invalid = _checkpoint(root, plan)
    invalid_path = root / "logs/.condition-recovery" / f"{invalid.execution_id}.plan.json"
    invalid_path.write_text("{unfinished", encoding="utf-8")
    read = Mock(wraps=condition_recovery._bounded_read)
    monkeypatch.setattr(condition_recovery, "_bounded_read", read)

    report = query_condition_recovery(root)

    records = {record.execution_id: record for record in report.records}
    assert report.warnings == (
        f"Original schedule or protocol unavailable for {invalid.execution_id}.",
    )
    assert not records[invalid.execution_id].can_rerun
    legacy_plan_reads = [
        call.args[0].parent.name for call in read.call_args_list
        if call.args[1] is SessionPlan and call.args[0].name == "session_plan.json"
    ]
    assert legacy_plan_reads == [expected_first]
    legacy_rerun = build_recovery_session_plan(
        root, records[legacy.evidence.execution_id], allow_unverified=True,
    )
    assert legacy_rerun.project_name == project_names[expected_first]
    assert legacy_rerun.ordered_entries()[0].run_spec == plan.ordered_entries()[0].run_spec
    assert build_recovery_session_plan(root, records[dedicated.execution_id]).project_name == (
        "Dedicated plan"
    )


@pytest.mark.parametrize("change", ["same-size replacement", "outside redirect"])
def test_legacy_discovery_rechecks_candidate_changes_during_and_between_queries(
    execution, tmp_path, monkeypatch, change,
):
    root, plan = execution
    receipts = sorted(
        [_acquisition(root, plan, mode=None, participant=f"01{index}") for index in range(2)],
        key=lambda receipt: receipt.evidence.execution_id,
    )
    first, second = receipts
    relative = root / "runs/legacy/session_plan.json"

    def point_legacy_folder(target):
        link = relative.parent
        link.parent.mkdir(exist_ok=True)
        if os.name == "nt":
            from _winapi import CreateJunction

            if link.exists():
                link.rmdir()
            try:
                CreateJunction(str(target), str(link))
            except OSError as error:
                pytest.skip(f"Windows directory junctions are unavailable: {error}")
        else:
            link.unlink(missing_ok=True)
            link.symlink_to(target, target_is_directory=True)

    if change == "outside redirect":
        inside = root / "legacy-source"
        outside = tmp_path / "outside"
        for target in (inside, outside):
            write_json_file(target / "session_plan.json", plan)
        point_legacy_folder(inside)
        outside_before = (outside / "session_plan.json").read_bytes()
    else:
        write_json_file(relative, plan)
        suffix = "0" if plan.session_id[-1] != "0" else "1"
        replacement = plan.model_copy(update={"session_id": plan.session_id[:-1] + suffix})

    original_read = condition_recovery._bounded_read

    def change_before_second_receipt(path, model, **kwargs):
        if model is AcquisitionEvidence and path.name == second.path.name:
            if change == "outside redirect":
                point_legacy_folder(outside)
            else:
                previous_size = relative.stat().st_size
                write_json_file(relative, replacement)
                assert relative.stat().st_size == previous_size
        return original_read(path, model, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(condition_recovery, "_bounded_read", change_before_second_receipt)
        report = query_condition_recovery(root)

    records = {record.execution_id: record for record in report.records}
    selected = records[first.evidence.execution_id]
    assert selected.can_rerun
    if change == "outside redirect":
        assert list(records) == [first.evidence.execution_id]
        assert report.warnings == (f"Could not inspect acquisition record {second.path.name}.",)
        assert (outside / "session_plan.json").read_bytes() == outside_before
    else:
        assert not records[second.evidence.execution_id].can_rerun
        assert report.warnings == (
            f"Original schedule or protocol unavailable for {second.evidence.execution_id}.",
        )
    assert not any(record.can_rerun for record in query_condition_recovery(root).records)
    with pytest.raises(ValueError, match="unavailable"):
        build_recovery_session_plan(root, selected, allow_unverified=True)


def test_legacy_rerun_reloads_the_plan_after_its_own_discovery(execution, monkeypatch):
    root, plan = execution
    receipt = _acquisition(root, plan, mode=None)
    candidate = root / "runs/legacy/session_plan.json"
    write_json_file(candidate, plan)
    (record,) = query_condition_recovery(root).records
    assert record.can_rerun
    original_read = condition_recovery._bounded_read
    receipt_reads = 0

    def invalidate_after_discovery(path, model, **kwargs):
        nonlocal receipt_reads
        if model is AcquisitionEvidence and path.name == receipt.path.name:
            receipt_reads += 1
            if receipt_reads == 2:
                candidate.write_text("{unfinished", encoding="utf-8")
        return original_read(path, model, **kwargs)

    monkeypatch.setattr(condition_recovery, "_bounded_read", invalidate_after_discovery)
    with pytest.raises(ValueError, match="The original compiled session plan is unavailable"):
        build_recovery_session_plan(root, record, allow_unverified=True)
    assert receipt_reads == 2


def test_malformed_record_is_visible_as_warning_and_never_modified(tmp_path):
    folder = tmp_path / "logs" / ".condition-recovery"
    folder.mkdir(parents=True)
    path = folder / "bad.json"
    path.write_text("{unfinished", encoding="utf-8")
    report = query_condition_recovery(tmp_path)
    assert not report.records
    assert report.warnings == ("Could not inspect recovery record bad.json.",)
    assert path.read_text() == "{unfinished"


@pytest.mark.parametrize(
    "invalid_field",
    [
        "unknown_current",
        "duplicate_runs",
        "unknown_started",
        "unknown_completed",
        "duplicate_started",
        "duplicate_completed",
        "completed_not_started",
        "current_not_started",
        "missing_current",
        "execution_id",
    ],
)
def test_incoherent_checkpoint_never_selects_a_different_run(execution, invalid_field):
    root, plan = execution
    recorder = _record(root, plan)
    first, second = plan.ordered_entries()[:2]
    recorder.start_run(first.run_id)
    recorder.playback_finished(first.run_id, aborted=False)
    recorder.start_run(second.run_id)
    recorder.close()
    path = root / "logs" / ".condition-recovery" / f"{recorder.execution_id}.json"
    payload = json.loads(path.read_text())
    if invalid_field == "unknown_current":
        payload["current_run_id"] = "nonexistent-run"
    elif invalid_field == "duplicate_runs":
        payload["runs"].append(payload["runs"][0])
    elif invalid_field == "unknown_started":
        payload["started_run_ids"].append("nonexistent-run")
    elif invalid_field == "unknown_completed":
        payload["completed_run_ids"].append("nonexistent-run")
    elif invalid_field == "duplicate_started":
        payload["started_run_ids"].append(first.run_id)
    elif invalid_field == "duplicate_completed":
        payload["completed_run_ids"].append(first.run_id)
    elif invalid_field == "completed_not_started":
        payload["started_run_ids"].remove(first.run_id)
    elif invalid_field == "current_not_started":
        payload["started_run_ids"].remove(second.run_id)
    elif invalid_field == "missing_current":
        payload["current_run_id"] = None
    else:
        payload["execution_id"] = "different-execution"
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = _files(root)
    report = query_condition_recovery(root)
    assert not report.records
    assert report.warnings == (f"Could not inspect recovery record {path.name}.",)
    assert _files(root) == before


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize(
    "mismatch", ["project_id", "session_id", "run_id", "condition_id", "run_project_id", "order"]
)
def test_original_plan_must_match_entire_recorded_identity(execution, legacy, mismatch):
    root, plan = execution
    first = plan.ordered_entries()[0]
    if legacy:
        recorder = AcquisitionEvidenceRecorder(
            root,
            [entry.run_spec for entry in plan.ordered_entries()],
            project_id=plan.project_id,
            session_id=plan.session_id,
            participant_number="0012",
            runtime_options={},
        )
        recorder.start_run(first.run_id, 0)
        path = root / "runs" / "old" / "session_plan.json"
    else:
        recorder = _record(root, plan)
        recorder.start_run(first.run_id)
        recorder.close()
        path = root / "logs" / ".condition-recovery" / f"{recorder.execution_id}.plan.json"
    payload = plan.model_dump(mode="json")
    entry = payload["blocks"][0]["entries"][0]
    if mismatch in {"project_id", "session_id"}:
        payload[mismatch] = "another-identity"
    elif mismatch == "run_id":
        entry["run_id"] = entry["run_spec"]["run_id"] = "another-run"
    elif mismatch == "condition_id":
        entry["condition_id"] = entry["run_spec"]["condition"]["condition_id"] = "another-condition"
    elif mismatch == "run_project_id":
        entry["run_spec"]["project_id"] = "another-project"
    else:
        entries = payload["blocks"][0]["entries"]
        entries[0]["index_within_block"], entries[1]["index_within_block"] = 1, 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = _files(root)
    report = query_condition_recovery(root)
    (record,) = report.records
    assert record.run_id == first.run_id
    assert not record.can_rerun
    assert report.warnings
    with pytest.raises(ValueError, match="unavailable"):
        build_recovery_session_plan(root, record, allow_unverified=True)
    assert _files(root) == before


def test_missing_lock_does_not_claim_owner_has_exited(execution):
    root, plan = execution
    recorder = _record(root, plan)
    recorder.close()
    path = root / "logs" / ".condition-recovery" / f"{recorder.execution_id}.lock"
    path.unlink()
    report = query_condition_recovery(root)
    assert not report.records
    assert report.warnings


def test_terminal_marker_suppresses_legacy_running_receipt(execution):
    root, plan = execution
    recorder = _record(root, plan)
    acquisition = AcquisitionEvidenceRecorder(
        root,
        [entry.run_spec for entry in plan.ordered_entries()],
        project_id=plan.project_id,
        session_id=plan.session_id,
        participant_number="0012",
        runtime_options={},
        execution_id=recorder.execution_id,
    )
    acquisition.start_run(plan.ordered_entries()[0].run_id, 0)
    recorder.finish("cancelled")
    recorder.close()
    assert not query_condition_recovery(root).records
    receipt = root / "logs/acquisition" / f"{recorder.execution_id}.acquisition-v1.json"
    receipt.write_text("malformed receipt", encoding="utf-8")
    before = _files(root)
    report = query_condition_recovery(root)
    assert report.records == ()
    assert report.warnings == (f"Could not inspect acquisition record {receipt.name}.",)
    with pytest.raises(ValueError, match="Interruption evidence needs review"):
        ensure_project_update_recovery_ready(root)
    assert _files(root) == before


def test_query_rejects_redirected_record(execution, tmp_path):
    root, plan = execution
    recorder = _record(root, plan)
    recorder.close()
    path = root / "logs" / ".condition-recovery" / f"{recorder.execution_id}.json"
    outside = tmp_path / "outside.json"
    outside.write_bytes(path.read_bytes())
    path.unlink()
    try:
        path.symlink_to(outside)
    except OSError as error:
        pytest.skip(f"File symlinks unavailable: {error}")
    report = query_condition_recovery(root)
    assert not report.records
    assert report.warnings
    assert json.loads(outside.read_text())["state"] == "running"


def _interrupted_record(root, plan):
    recorder = _record(root, plan)
    recorder.start_run(plan.ordered_entries()[0].run_id)
    recorder.close()
    return next(
        record for record in query_condition_recovery(root).records
        if record.execution_id == recorder.execution_id
    )


def _acknowledgement_file(root):
    return next(
        (filesystem_path(root) / "logs" / ".condition-recovery" / "acknowledgements").glob("*.json")
    )


def test_acknowledgement_persists_without_rewriting_incomplete_evidence(execution, tmp_path):
    root, plan = execution
    record = _interrupted_record(root, plan)
    before = _files(root)
    acknowledge_condition_recovery(root, (record,))
    after = _files(root)
    assert all(after[path] == payload for path, payload in before.items())
    (new_path,) = after.keys() - before.keys()
    assert new_path.parent == Path("logs/.condition-recovery/acknowledgements")
    saved = json.loads(after[new_path])
    assert saved["schema_version"] == "1"
    assert saved["project_id"] == plan.project_id
    assert saved["execution_id"] == record.execution_id
    assert saved["run_id"] == record.run_id
    assert saved["participant_number"] == record.participant_number
    assert not query_condition_recovery(root, include_acknowledged=False).records
    (reviewed,) = query_condition_recovery(root).records
    assert reviewed.acknowledged_at is not None
    assert reviewed.status == record.status
    assert not reviewed.playback_completed
    assert build_recovery_session_plan(root, reviewed).total_runs == 1
    assert build_recovery_session_plan(root, record).ordered_entries()[0].run_id == record.run_id
    assert _files(root) == after  # Both query modes and manual review stay read-only.
    copied = tmp_path / "copied-project"
    shutil.copytree(filesystem_path(root), filesystem_path(copied))
    assert not query_condition_recovery(copied, include_acknowledged=False).records
    assert query_condition_recovery(copied).records[0].acknowledged_at == reviewed.acknowledged_at


def test_acknowledgement_is_idempotent_and_does_not_need_original_plan(execution, monkeypatch):
    root, plan = execution
    record = _interrupted_record(root, plan)
    acknowledge_condition_recovery(root, (record,))
    before = _files(root)
    acknowledge_condition_recovery(root, (record, record))
    assert _files(root) == before
    (root / "logs" / ".condition-recovery" / f"{record.execution_id}.plan.json").unlink()
    with monkeypatch.context() as patch:
        patch.setattr(
            condition_recovery, "_original_plan_available",
            Mock(side_effect=AssertionError("No plan read")),
        )
        report = query_condition_recovery(root, include_acknowledged=False)
    assert report.records == report.warnings == ()
    (reviewed,) = query_condition_recovery(root).records
    assert reviewed.acknowledged_at is not None
    assert not reviewed.can_rerun


def test_plan_removed_after_display_does_not_block_acknowledgement(execution):
    root, plan = execution
    record = _interrupted_record(root, plan)
    assert record.can_rerun
    (root / "logs" / ".condition-recovery" / f"{record.execution_id}.plan.json").unlink()
    acknowledge_condition_recovery(root, (record,))
    report = query_condition_recovery(root, include_acknowledged=False)
    assert report.records == report.warnings == ()


@pytest.mark.parametrize("session_known", [False, True])
def test_acknowledgement_legacy_receipt_hides_its_missing_plan_notice(execution, session_known):
    root, plan = execution
    recorder = AcquisitionEvidenceRecorder(
        root, [entry.run_spec for entry in plan.ordered_entries()],
        project_id=plan.project_id, session_id=plan.session_id if session_known else None,
        participant_number="0012", runtime_options={},
    )
    recorder.start_run(plan.ordered_entries()[0].run_id, 0)
    (record,) = query_condition_recovery(root).records
    assert record.status == "unverified"
    assert query_condition_recovery(root).warnings
    before = _files(root)
    with pytest.raises(ValueError, match="resolve interrupted runs"):
        ensure_project_update_recovery_ready(root)
    assert _files(root) == before
    acknowledge_condition_recovery(root, (record,))
    report = query_condition_recovery(root, include_acknowledged=False)
    assert report.records == report.warnings == ()
    assert query_condition_recovery(root).records[0].acknowledged_at is not None
    assert all(_files(root)[path] == value for path, value in before.items())
    reviewed = _files(root)
    ensure_project_update_recovery_ready(root)
    assert _files(root) == reviewed


def test_new_execution_for_same_participant_remains_pending(execution):
    root, plan = execution
    first = _interrupted_record(root, plan)
    acknowledge_condition_recovery(root, (first,))
    second = _interrupted_record(root, plan)
    assert second.execution_id != first.execution_id
    (pending,) = query_condition_recovery(root, include_acknowledged=False).records
    assert pending.execution_id == second.execution_id
    assert pending.acknowledged_at is None


def test_new_occurrence_and_snapshot_require_new_acknowledgement(execution):
    root, plan = execution
    recorder = _record(root, plan)
    first, second = plan.ordered_entries()[:2]
    recorder.start_run(first.run_id)
    recorder.close()
    (record,) = query_condition_recovery(root).records
    acknowledge_condition_recovery(root, (record,))
    path = root / record.evidence_path
    payload = json.loads(path.read_text())
    payload["current_run_id"] = second.run_id
    payload["started_run_ids"].append(second.run_id)
    path.write_text(json.dumps(payload))
    (pending,) = query_condition_recovery(root, include_acknowledged=False).records
    assert pending.run_id == second.run_id
    acknowledge_condition_recovery(root, (pending,))
    assert len(list(_acknowledgement_file(root).parent.glob("*.json"))) == 2
    payload["stage"] = "playback"
    payload["updated_at"] = "2099-01-01T00:00:00+00:00"
    path.write_text(json.dumps(payload))
    (new_snapshot,) = query_condition_recovery(root, include_acknowledged=False).records
    assert new_snapshot.stage == "playback"
    acknowledge_condition_recovery(root, (new_snapshot,))
    assert not query_condition_recovery(root, include_acknowledged=False).records


def test_acknowledgement_rejects_live_stale_and_foreign_records(execution, tmp_path):
    root, plan = execution
    recorder = _record(root, plan)
    recorder.start_run(plan.ordered_entries()[0].run_id)
    live = replace(
        _interrupted_record(tmp_path / "other-project", plan),
        execution_id=recorder.execution_id,
    )
    with pytest.raises(ValueError, match="changed"):
        acknowledge_condition_recovery(root, (live,))
    recorder.close()
    (record,) = query_condition_recovery(root).records
    for stale in (replace(record, stage="playback"), replace(record, evidence_path="../outside")):
        with pytest.raises(ValueError, match="changed"):
            acknowledge_condition_recovery(root, (stale,))
    with pytest.raises(ValueError, match="changed"):
        acknowledge_condition_recovery(tmp_path / "other-project", (record,))
    assert not (root / "logs" / ".condition-recovery" / "acknowledgements").exists()


def test_acknowledgement_validates_whole_batch_before_writing(execution):
    root, plan = execution
    first = _interrupted_record(root, plan)
    second = _interrupted_record(root, plan)
    before = _files(root)
    with pytest.raises(ValueError, match="changed"):
        acknowledge_condition_recovery(root, (first, replace(second, participant_number="9999")))
    assert _files(root) == before


def test_acknowledgement_write_failure_is_reported_and_retry_preserves_first_stamp(
    execution, monkeypatch,
):
    root, plan = execution
    records = (_interrupted_record(root, plan), _interrupted_record(root, plan))
    original = condition_recovery.write_json_file
    count = 0

    def fail_second(path, model):
        nonlocal count
        count += 1
        if count == 2:
            raise PermissionError("Synthetic acknowledgement denial")
        return original(path, model)

    with monkeypatch.context() as patch:
        patch.setattr(condition_recovery, "write_json_file", fail_second)
        with pytest.raises(PermissionError, match="denial"):
            acknowledge_condition_recovery(root, records)
    first = next(
        record for record in query_condition_recovery(root).records
        if record.execution_id == records[0].execution_id
    )
    assert first.acknowledged_at is not None
    assert len(query_condition_recovery(root, include_acknowledged=False).records) == 1
    acknowledge_condition_recovery(root, records)
    assert not query_condition_recovery(root, include_acknowledged=False).records
    assert next(
        record for record in query_condition_recovery(root).records
        if record.execution_id == first.execution_id
    ).acknowledged_at == first.acknowledged_at


@pytest.mark.parametrize(
    "tamper", ["malformed", "oversized", "project_id", "run_id", "evidence_path"],
)
def test_invalid_acknowledgement_never_hides_evidence(execution, tamper):
    root, plan = execution
    record = _interrupted_record(root, plan)
    acknowledge_condition_recovery(root, (record,))
    path = _acknowledgement_file(root)
    if tamper == "malformed":
        path.write_text("{unfinished")
    elif tamper == "oversized":
        path.write_text(" " * (64 * 1024 + 1))
    else:
        payload = json.loads(path.read_text())
        payload[tamper] = "unrelated"
        path.write_text(json.dumps(payload))
    before = _files(root)
    report = query_condition_recovery(root, include_acknowledged=False)
    assert report.records[0].execution_id == record.execution_id
    assert report.records[0].acknowledged_at is None
    assert any("acknowledgement" in warning for warning in report.warnings)
    assert _files(root) == before
    with pytest.raises(ValueError):
        acknowledge_condition_recovery(root, (record,))
    assert _files(root) == before


def test_linked_acknowledgement_is_rejected_without_changing_its_target(execution):
    root, plan = execution
    record = _interrupted_record(root, plan)
    acknowledge_condition_recovery(root, (record,))
    path = _acknowledgement_file(root)
    target = root / "saved-acknowledgement.json"
    path.rename(target)
    path.hardlink_to(target)
    before = target.read_bytes()
    report = query_condition_recovery(root, include_acknowledged=False)
    assert report.records[0].acknowledged_at is None
    assert any("acknowledgement" in warning for warning in report.warnings)
    with pytest.raises(ValueError, match="regular file"):
        acknowledge_condition_recovery(root, (record,))
    assert target.read_bytes() == before


def test_acknowledgement_does_not_hide_unrelated_corruption(execution):
    root, plan = execution
    record = _interrupted_record(root, plan)
    acknowledge_condition_recovery(root, (record,))
    bad = root / "logs" / ".condition-recovery" / "corrupted.json"
    bad.write_text("{unfinished")
    report = query_condition_recovery(root, include_acknowledged=False)
    assert not report.records
    assert report.warnings == ("Could not inspect recovery record corrupted.json.",)


@pytest.mark.parametrize("tag, blocked", [(0x9000001A, False), (0xA0000003, True), (0, True)])
def test_acknowledgement_accepts_cloud_placeholders_but_not_redirects(
    execution, monkeypatch, tag, blocked,
):
    root, plan = execution
    record = _interrupted_record(root, plan)
    folder = root / "logs" / ".condition-recovery" / "acknowledgements"
    folder.mkdir()
    original = Path.lstat

    def reparse_info(path):
        info = original(path)
        if path.name != "acknowledgements":
            return info
        return SimpleNamespace(
            st_mode=info.st_mode, st_nlink=info.st_nlink,
            st_file_attributes=getattr(info, "st_file_attributes", 0) | 0x400,
            st_reparse_tag=tag,
        )

    monkeypatch.setattr(Path, "lstat", reparse_info)
    if blocked:
        with pytest.raises(ValueError, match="links"):
            acknowledge_condition_recovery(root, (record,))
        report = query_condition_recovery(root, include_acknowledged=False)
        assert report.records[0].acknowledged_at is None
        assert any("acknowledgement" in warning for warning in report.warnings)
    else:
        acknowledge_condition_recovery(root, (record,))
        assert not query_condition_recovery(root, include_acknowledged=False).records


def _checkpoint(root, plan, *, participant="0012", live=False):
    recorder = ConditionRecoveryRecorder(
        root, plan, participant_number=participant, participant_session_number=3,
    )
    recorder.start_run(plan.ordered_entries()[0].run_id)
    recorder.stage("playback")
    if not live:
        recorder.close()
    return recorder


def _acquisition(root, plan, *, execution_id=None, mode="experiment_test_mode", participant="0012"):
    recorder = AcquisitionEvidenceRecorder(
        root, [entry.run_spec for entry in plan.ordered_entries()], project_id=plan.project_id,
        runtime_options={mode: True} if mode else {}, participant_number=participant,
        participant_session_number=3, session_id=plan.session_id, execution_id=execution_id,
    )
    recorder.start_run(plan.ordered_entries()[0].run_id, 0)
    return recorder


@pytest.mark.parametrize("mode", ["experiment_test_mode", "pilot_mode"])
@pytest.mark.parametrize("acknowledged", [False, True])
def test_matching_old_test_checkpoint_is_hidden_without_changing_files(
    execution, mode, acknowledged,
):
    root, plan = execution
    checkpoint = _checkpoint(root, plan)
    _acquisition(root, plan, execution_id=checkpoint.execution_id, mode=mode)
    # An unnecessary large plan need not be retained or loaded just to hide a test.
    path = root / "logs/.condition-recovery" / f"{checkpoint.execution_id}.plan.json"
    path.unlink()
    before = _files(root)
    report = query_condition_recovery(root, include_acknowledged=acknowledged)
    assert report.records == ()
    assert report.warnings == ()
    ensure_project_update_recovery_ready(root)
    assert _files(root) == before


@pytest.mark.parametrize("mode", ["experiment_test_mode", "pilot_mode"])
def test_legacy_null_receipt_alone_does_not_alert_or_block_update(execution, mode):
    root, plan = execution
    _acquisition(root, plan, mode=mode)
    before = _files(root)
    report = query_condition_recovery(root)
    assert report.records == ()
    assert report.warnings == ()
    ensure_project_update_recovery_ready(root)
    assert _files(root) == before


@pytest.mark.parametrize("damage", [
    "missing", "malformed", "foreign_project", "foreign_participant", "foreign_visit",
    "foreign_session", "foreign_run",
])
def test_unknown_test_provenance_cannot_hide_a_checkpoint(execution, damage):
    root, plan = execution
    checkpoint = _checkpoint(root, plan)
    acquisition = _acquisition(root, plan, execution_id=checkpoint.execution_id)
    path = acquisition.path
    assert path is not None
    if damage == "missing":
        path.unlink()
    elif damage == "malformed":
        path.write_text("not JSON", encoding="utf-8")
    else:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if damage == "foreign_project":
            payload["project_id"] = "different-project"
        elif damage == "foreign_participant":
            payload["participant_number"] = "0099"
        elif damage == "foreign_visit":
            payload["participant_session_number"] = 2
        elif damage == "foreign_session":
            payload["session_id"] = "different-session"
        else:
            payload["runs"][0]["run_id"] = "different-run"
        path.write_text(json.dumps(payload), encoding="utf-8")
    before = _files(root)
    report = query_condition_recovery(root)
    assert len(report.records) == 1
    assert report.records[0].execution_id == checkpoint.execution_id
    if damage == "malformed":
        assert any("Could not inspect acquisition record" in warning for warning in report.warnings)
    with pytest.raises(ValueError, match="resolve interrupted runs|evidence needs review"):
        ensure_project_update_recovery_ready(root)
    assert _files(root) == before


def test_participant_zero_does_not_prove_that_a_checkpoint_was_a_test(execution):
    root, plan = execution
    recorder = _checkpoint(root, plan, participant="0")
    before = _files(root)
    (record,) = query_condition_recovery(root).records
    assert record.execution_id == recorder.execution_id
    assert record.participant_number == "0"
    assert _files(root) == before


def test_normal_recording_receipt_keeps_recovery_available(execution):
    root, plan = execution
    checkpoint = _checkpoint(root, plan)
    _acquisition(root, plan, execution_id=checkpoint.execution_id, mode=None)
    before = _files(root)
    (record,) = query_condition_recovery(root).records
    assert record.execution_id == checkpoint.execution_id
    assert record.can_rerun
    with pytest.raises(ValueError, match="resolve interrupted runs"):
        ensure_project_update_recovery_ready(root)
    assert _files(root) == before


def test_live_legacy_test_still_prevents_replacing_assets(execution):
    root, plan = execution
    checkpoint = _checkpoint(root, plan, live=True)
    try:
        _acquisition(root, plan, execution_id=checkpoint.execution_id)
        # Windows protects the locked byte from reads by other file handles.
        before = _files(root, exclude_locks=True)
        assert query_condition_recovery(root).records == ()
        with pytest.raises(ValueError, match="Close other Studio instances"):
            ensure_project_update_recovery_ready(root)
        assert _files(root, exclude_locks=True) == before
    finally:
        checkpoint.close()
    ensure_project_update_recovery_ready(root)


def test_corrupt_old_test_checkpoint_keeps_diagnostic_warning(execution):
    root, plan = execution
    checkpoint = _checkpoint(root, plan)
    _acquisition(root, plan, execution_id=checkpoint.execution_id)
    path = root / "logs/.condition-recovery" / f"{checkpoint.execution_id}.json"
    path.write_text("not JSON", encoding="utf-8")
    before = _files(root)
    report = query_condition_recovery(root)
    assert not report.records
    assert any("Could not inspect recovery record" in warning for warning in report.warnings)
    with pytest.raises(ValueError, match="evidence needs review"):
        ensure_project_update_recovery_ready(root)
    assert _files(root) == before


@pytest.mark.parametrize("mode", ["full", "compact"])
def test_stop_resume_twice_with_recordings_and_handoff(
    multi_condition_project, multi_condition_project_root, mode, tmp_path, monkeypatch,
):
    from fpvs_studio.core.project_config import (
        export_project_config,
        find_latest_completed_toolbox_config,
    )
    from fpvs_studio.core.serialization import save_project_file
    from fpvs_studio.core.study_lifecycle import set_collection_complete
    from fpvs_studio.core.study_versions import current_version, ensure_working_setup
    from fpvs_studio.runtime.condition_recovery import build_continuation_session_plan
    from fpvs_studio.runtime.launcher import LaunchSettings, launch_session
    from fpvs_studio.runtime.study_handoff import build_study_handoff, export_study_handoff

    root, project = multi_condition_project_root, multi_condition_project
    project.settings.allow_repeated_participant_sessions = True
    project.settings.session.block_count = 3
    project.settings.session.condition_ordering = "randomized_blocks"
    for index, condition in enumerate(project.conditions, start=1):
        condition.trigger_code = index
    project.settings.fixation_task.accuracy_task_enabled = True
    project.settings.fixation_task.participant_tutorial_enabled = True
    save_project_file(project, root / "project.json")
    ensure_working_setup(root)
    version = current_version(root).version_id
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=77)
    entries = plan.ordered_entries()
    entries[2].pre_tasks.append(TaskModuleSpec(
        task_id="ready", name="Ready", phase="pre_condition", occurrence="every_entry",
        random_seed=17, steps=[TaskStepSpec(
            step_id="start", kind="instruction", text="Ready?", random_seed=18,
            continue_key="space",
        )],
    ))
    settings = LaunchSettings(
        engine_name="stub", verify_refresh_rate=False, verify_graphics_memory=False,
        serial_port="COM3", export_mode=mode, studio_protocol_version_id=version,
        retain_stopped_session=True,
        toolbox_handoff_config=export_project_config(project, root).model_dump(mode="json"),
    )
    captures = {}
    tasks = []
    sent = []

    class SerialCapture(NullBackend):
        backend_name = "serial"
        emits_external_markers = True

        def send_trigger(self, code, **kwargs):
            sent.append(code)

    monkeypatch.setattr(triggers, "SerialBackend", lambda *_args, **_kwargs: SerialCapture())

    class StopEngine(StubEngine):
        def render_task_step(self, step, project_root):
            tasks.append(step.step_id)
            return TaskEngineInput(key="gamepad-continue", reaction_time_s=0.1)

        def run_condition(self, spec, *args, **kwargs):
            result = super().run_condition(spec, *args, **kwargs)
            if len(captures["run_ids"]) in (3, 5):
                return result.model_copy(update={
                    "aborted": True, "abort_reason": "Escape",
                    "completed_frames": spec.display.total_frames // 2,
                })
            return result

    def execute(schedule, visit):
        return launch_session(
            root, schedule, participant_number="0012", participant_session_number=visit,
            engine_factory=lambda: StopEngine(captures), launch_settings=settings,
        )

    original = execute(plan, 1)
    assert sent[-1] == 58 and sent.count(58) == 1 and 59 not in sent
    sent.clear()
    assert original.aborted and original.completed_condition_count == 2
    first, = query_condition_recovery(root).records
    assert first.stopped and first.can_continue and first.resume_index == 2
    assert first.run_id == entries[2].run_id
    preserved = {path: path.read_bytes() for path in (root / "logs").rglob("*.json")
                 if first.execution_id in path.name}
    resumed = build_continuation_session_plan(root, first)
    assert resumed.continuation.parent_visit == 1 and resumed.total_runs == 10
    for old, new in zip(entries[2:], resumed.ordered_entries(), strict=True):
        assert old.run_spec.model_dump_json() == new.run_spec.model_dump_json()
        assert old.pre_tasks == new.pre_tasks and old.post_tasks == new.post_tasks
    check = dict(participant="0012", visit=2, recording=True, version=version,
                 accessible_colors=False)
    for change in (dict(participant="12"), dict(visit=1), dict(recording=False),
                   dict(version=None), dict(accessible_colors=True)):
        with pytest.raises(ValueError):
            condition_recovery.verify_continuation(root, resumed, **{**check, **change})
    tampered = resumed.model_copy(deep=True)
    tampered.ordered_entries()[0].pre_tasks.clear()
    with pytest.raises(ValueError, match="entire unchanged"):
        condition_recovery.verify_continuation(root, tampered, **check)
    assert execute(resumed, 2).aborted
    assert sent[0] == 59 and sent[-1] == 58 and sent.count(59) == sent.count(58) == 1
    sent.clear()
    pending, = query_condition_recovery(root, include_acknowledged=False).records
    assert pending.resume_index == 1 and pending.continuation.parent_visit == 1
    assert build_recovery_session_plan(root, pending).continuation is None
    with pytest.raises(ValueError, match="changed|unavailable"):
        build_continuation_session_plan(root, first)
    final = build_continuation_session_plan(root, pending)
    assert final.continuation.root_execution_id == first.execution_id
    assert final.continuation.original_offset == 3
    assert not execute(final, 3).aborted
    assert sent[0] == 59 and sent.count(59) == 1 and 58 not in sent
    assert len(captures["tutorial_attempts"]) == 3
    assert tasks == ["start", "start"]
    assert captures["run_ids"] == [e.run_id for e in entries[:3] + entries[2:4] + entries[3:]]
    assert all(path.read_bytes() == data for path, data in preserved.items())
    assert not query_condition_recovery(root, include_acknowledged=False).records
    history = query_condition_recovery(root).records
    assert len(history) == 2 and all(not item.can_continue for item in history)
    assert "completed" in history[0].successor
    completed = find_latest_completed_toolbox_config(root).completed_session
    assert completed.session_id == final.session_id
    assert [run.run_id for run in completed.ordered_runs] == [e.run_id for e in entries[3:]]
    set_collection_complete(root, True)
    handoff = json.loads(export_study_handoff(root, tmp_path / "test.fpvsconfig").read_text())
    visits = sorted(handoff["visits"], key=lambda row: row["participant_session_number"])
    assert [row["state"] for row in visits] == ["aborted", "aborted", "completed"]
    assert [[m["code"] for m in v["session_markers"]] for v in visits] == [[58], [59, 58], [59]]
    assert all(m["status"] == "sent" for v in visits for m in v["session_markers"])
    assert all(event[2] not in (58, 59)
               for v in visits for run in v["runs"] for event in run["attempted_markers"])
    assert visits[0]["execution_id"] in visits[1]["session_id"]
    assert visits[1]["execution_id"] in visits[2]["session_id"]
    assert not visits[2]["issues"]
    assert visits[0]["issues"] and visits[1]["issues"]
    original_runs, first_retry, final_retry = [visit["runs"] for visit in visits]
    assert [run["presentation_number"] for run in original_runs] == [1] * 4 + [2] * 4 + [3] * 4
    assert [run["presentation_number"] for run in first_retry] == [1] * 2 + [2] * 4 + [3] * 4
    assert [run["presentation_number"] for run in final_retry] == [1] + [2] * 4 + [3] * 4
    assert [run.get("attempt_number") for run in original_runs] == [1, 1, 1] + [None] * 9
    assert [run.get("attempt_number") for run in first_retry] == [2, 1] + [None] * 8
    assert [run["attempt_number"] for run in final_retry] == [2] + [1] * 8
    assert [run["completion_status"] for run in original_runs] == [
        "completed", "completed", "interrupted", *(["not_started"] * 9),
    ]
    assert [run["completion_status"] for run in first_retry] == [
        "completed", "interrupted", *(["not_started"] * 8),
    ]
    assert all(run["completion_status"] == "completed" for run in final_retry)

    from fpvs_studio.runtime.study_handoff import _annotate_run_occurrences

    original_visit, parent, child = visits
    retry = child["runs"][0]
    sibling = dict(child, visit_id="e" * 32, execution_id="e" * 32, participant_session_number=4)
    for history in ((parent, child, sibling), (sibling, child)):
        with pytest.raises(ValueError, match="multiple continuations"):
            _annotate_run_occurrences({v["visit_id"]: v for v in history}, {})
    for changes in (
        {"participant_number": "0099"},
        {"participant_session_number": parent["participant_session_number"]},
        {"protocol_version_id": "a" * 32},
        {"runs": child["runs"][1:]},
        *({"runs": [{**retry, field: value}, *child["runs"][1:]]} for field, value in (
            ("run_id", "other"),
            ("presentation_number", retry["presentation_number"] + 1),
            ("random_seed", retry["random_seed"] + 1),
            ("randomization", {**retry["randomization"], "fixation_count_seed": False}),
            ("planned_markers", retry["planned_markers"][:-1]),
            ("image_marker_evidence", {
                "planned_markers": [[-90, 101, "fixation_lead_in"], *retry["planned_markers"]],
            }),
            ("display", {**retry["display"], "total_frames": 1}),
        )),
        *({"session_id": child["session_id"].replace(parent["visit_id"], other["visit_id"])}
          for other in (original_visit, child)),
    ):
        roster = {v["visit_id"]: v for v in visits}
        roster[child["visit_id"]] = dict(child, **changes)
        with pytest.raises(ValueError, match="conflicts with parent"):
            _annotate_run_occurrences(roster, {})

    # A missing prelaunch snapshot must not mask older declarations. Counts
    # and code maps survive in the acquisition receipt even without a plan.
    compact = dict(parent, protocol_version_id=None, runs=[dict(run) for run in first_retry])
    for field in ("random_seed", "randomization", "planned_markers", "display"):
        compact["runs"][-1].pop(field, None)
    compact["runs"][-1]["code_map"] = [
        {**m, "label": "oddball" if m["label"] == "oddball_onset" else m["label"]}
        for m in reversed(compact["runs"][-1]["code_map"])
    ]
    roster = {v["visit_id"]: v for v in (original_visit, compact, child)}
    _annotate_run_occurrences(roster, {})
    assert "planned_markers" not in compact["runs"][-1]
    # Only the parent kept a receipt and only the child kept a full schedule.
    receipt = compact["runs"][-1]
    schedule = dict(final_retry[-1])
    del schedule["planned_event_count"], schedule["code_map"]
    older = dict(child, runs=[*final_retry[:-1], schedule])
    for fault in (None, "count", "code", "boolean"):
        previous = dict(receipt)
        if fault == "count":
            previous["planned_event_count"] += 1
        elif fault == "code":
            first, *rest = receipt["code_map"]
            previous["code_map"] = [{**first, "code": first["code"] + 1}, *rest]
        elif fault == "boolean":
            first, *rest = schedule["planned_markers"]
            schedule["planned_markers"] = [[False, *first[1:]], *rest]
        prior = dict(compact, runs=[*first_retry[:-1], previous])
        pair = {v["visit_id"]: v for v in (prior, older)}
        if fault is None:
            _annotate_run_occurrences(pair, {})
            assert "code_map" not in schedule and "planned_event_count" not in schedule
        else:
            with pytest.raises(ValueError, match="conflicts with parent"):
                _annotate_run_occurrences(pair, {})
    for field, value in (
        ("random_seed", final_retry[-1]["random_seed"] + 1),
        ("planned_markers", final_retry[-1]["planned_markers"][:-1]),
        ("planned_event_count", final_retry[-1]["planned_event_count"] + 1),
        ("code_map", final_retry[-1]["code_map"][:-1]),
    ):
        changed = {**final_retry[-1], field: value}
        altered = dict(child, runs=[*final_retry[:-1], changed])
        with pytest.raises(ValueError, match="conflicts with parent"):
            _annotate_run_occurrences({**roster, child["visit_id"]: altered}, {})
    with pytest.raises(ValueError, match="conflicts with parent"):
        altered = dict(child, protocol_version_id="a" * 32, participant_session_number=None)
        _annotate_run_occurrences({**roster, child["visit_id"]: altered}, {})

    # A missing ancestor in a copied study leaves the retry number unknown.
    checkpoint = root / "logs" / ".condition-recovery" / f"{visits[0]['execution_id']}.json"
    snapshot = checkpoint.read_bytes()
    checkpoint.unlink()
    try:
        reopened = build_study_handoff(root)
        retry = next(
            visit for visit in reopened["visits"] if visit["session_id"] == final.session_id
        )
        assert all(run["completion_status"] == "completed" for run in retry["runs"])
        assert all("attempt_number" not in run for run in retry["runs"])
    finally:
        checkpoint.write_bytes(snapshot)
    records = [json.loads(path.read_text()) for path in
               (root / "logs/.participant-results").glob("*.json")]
    assert len(records) == 3
    assert sum("continuation" in record for record in records) == 2

    # The participant result can retain the restart link after the acquisition
    # and prelaunch snapshot were lost. Compare the surviving plans across it.
    folder = root / "logs/acquisition"
    for suffix in ("acquisition-v1", "study-run-v1"):
        (folder / f"{parent['execution_id']}.{suffix}.json").unlink()
    sparse = build_study_handoff(root)
    by_id = {v["execution_id"]: v for v in sparse["visits"]}
    assert not by_id[parent["execution_id"]]["runs"]
    assert all("attempt_number" not in r for r in by_id[child["execution_id"]]["runs"])
    before = folder / f"{original_visit['execution_id']}.study-run-v1.json"
    snapshot = json.loads(before.read_text(encoding="utf-8"))
    snapshot["compiled_runs"][-1]["random_seed"] += 1
    before.write_text(json.dumps(snapshot), encoding="utf-8")
    with pytest.raises(ValueError, match="conflicts with parent"):
        build_study_handoff(root)


def test_study_handoff_marks_interrupted_post_task_as_an_unfinished_attempt(
    execution, multi_condition_project,
):
    from fpvs_studio.core.serialization import save_project_file
    from fpvs_studio.runtime.study_handoff import build_study_handoff

    root, plan = execution
    save_project_file(multi_condition_project, root / "project.json")
    first, second, *_ = plan.ordered_entries()
    first.post_tasks.append(TaskModuleSpec(
        task_id="followup", name="Follow-up", phase="post_condition", occurrence="every_entry",
        random_seed=17, steps=[TaskStepSpec(
            step_id="response", kind="instruction", text="Continue to the next condition.",
            random_seed=18, continue_key="space",
        )],
    ))
    recorder = ConditionRecoveryRecorder(
        root, plan, participant_number="007", participant_session_number=1,
    )
    receipt = AcquisitionEvidenceRecorder(
        root, [entry.run_spec for entry in plan.ordered_entries()], project_id=plan.project_id,
        runtime_options={"serial_port": "COM3"}, participant_number="007",
        participant_session_number=1, session_id=plan.session_id,
        execution_id=recorder.execution_id, session_plan=plan,
    )
    try:
        recorder.start_run(first.run_id)
        receipt.start_run(first.run_id, 0)
        receipt.record_run(StubEngine({}).run_condition(first.run_spec, root))
        recorder.playback_finished(first.run_id, aborted=False)
        recorder.finish("interrupted")
        receipt.finish(interrupted=True)
    finally:
        recorder.close()

    visit, = build_study_handoff(root)["visits"]
    stopped, unstarted, *_ = visit["runs"]
    assert first.run_id == stopped["run_id"] and second.run_id == unstarted["run_id"]
    assert stopped["state"] == "completed"
    assert stopped["attempt_number"] == 1 and stopped["completion_status"] == "interrupted"
    assert "attempt_number" not in unstarted and unstarted["completion_status"] == "not_started"


def test_recovery_snapshot_matches_native_json_and_skips_absent_pre_tasks(execution, tmp_path):
    root, plan = execution
    expected = tmp_path / "reference.json"
    write_json_file(expected, plan)
    recorder = _record(root, plan)
    try:
        recorder.start_run(plan.ordered_entries()[0].run_id, has_pre_tasks=False)
        assert recorder.checkpoint.stage == "transition"
    finally:
        recorder.close()
    original, = query_condition_recovery(root).records
    snapshot = (root / original.evidence_path).with_suffix(".plan.json")
    assert snapshot.read_bytes() == expected.read_bytes()
    assert original.can_rerun and original.resume_index == 0


def test_recovery_boundary_requires_full_tasks_and_unmodified_snapshot(execution):
    root, plan = execution
    recorder = _record(root, plan)
    first = plan.ordered_entries()[0]
    recorder.start_run(first.run_id)
    recorder.playback_finished(first.run_id, aborted=False)
    assert condition_recovery._resume_index(recorder.checkpoint) == 0
    recorder.stage("feedback")
    assert condition_recovery._resume_index(recorder.checkpoint) == 1
    recorder.close()
    original, = query_condition_recovery(root).records
    assert not original.can_continue  # No attributed study version.
    snapshot = (root / original.evidence_path).with_suffix(".plan.json")
    changed = read_json_file(snapshot, SessionPlan)
    changed.ordered_entries()[1].run_spec.fixation.cross_size_px += 1
    write_json_file(snapshot, changed)
    modified, = query_condition_recovery(root).records
    assert not modified.can_rerun and not modified.can_continue


@pytest.mark.parametrize("kind", ["detection", "mixed", "masking"])
def test_linked_frozen_special_conditions(
    kind, multi_condition_project, multi_condition_project_root,
):
    from tests.unit.test_compiler_mixed_session import _compile, mixed_project
    from tests.unit.test_runtime_mixed_session import _MixedEngine

    from fpvs_studio.core.serialization import save_project_file
    from fpvs_studio.core.special_conditions import ExplicitDetection
    from fpvs_studio.core.study_versions import current_version, ensure_working_setup
    from fpvs_studio.runtime.condition_recovery import build_continuation_session_plan

    root, project = multi_condition_project_root, multi_condition_project
    if kind == "detection":
        project.conditions[0].special_condition = ExplicitDetection(
            trials=4, target_trials=2, trial_seed=55,
        )
        plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=73)
        stop = next(i for i, entry in enumerate(plan.ordered_entries())
                    if i and entry.run_spec.detection is not None)
    else:
        project.conditions = project.conditions[:1]
        project.settings.session.block_count = 1
        project = mixed_project(project, root)
        plan = _compile(project, root)
        stop = 1 if kind == "mixed" else 3
    project.settings.allow_repeated_participant_sessions = True
    save_project_file(project, root / "project.json")
    ensure_working_setup(root)
    version = current_version(root).version_id
    recorder = ConditionRecoveryRecorder(
        root, plan, participant_number="007", participant_session_number=1,
    )
    options = {"studio_protocol_version_id": version, "export_mode": "compact",
               "serial_port": "COM3", "retain_stopped_session": True}
    evidence = AcquisitionEvidenceRecorder(
        root, [entry.run_spec for entry in plan.ordered_entries()], project_id=plan.project_id,
        runtime_options=options, participant_number="007", participant_session_number=1,
        session_id=plan.session_id, execution_id=recorder.execution_id,
    )
    for entry in plan.ordered_entries()[:stop]:
        recorder.start_run(entry.run_id)
        evidence.start_run(entry.run_id, 0)
        evidence.record_run(StubEngine({}).run_condition(entry.run_spec, root))
        recorder.playback_finished(entry.run_id, aborted=False)
        recorder.stage("between_conditions")
    interrupted = plan.ordered_entries()[stop]
    recorder.start_run(interrupted.run_id, playback_armed=kind == "masking")
    evidence.start_run(interrupted.run_id, 0)
    recorder.close()
    record, = query_condition_recovery(root).records
    assert record.can_continue
    remaining = build_continuation_session_plan(root, record)
    assert remaining.total_runs == plan.total_runs - stop
    for new, old in zip(remaining.ordered_entries(), plan.ordered_entries()[stop:], strict=True):
        assert (new.run_spec, new.pre_tasks, new.post_tasks) == (
            old.run_spec, old.pre_tasks, old.post_tasks,
        )
    if kind == "detection":
        assert remaining.ordered_entries()[0].run_spec.detection == interrupted.run_spec.detection
    else:
        engine = _MixedEngine(remaining)
        summary = RuntimeWorker(engine).execute_session(
            root, remaining, root / "runs/P007_session02", runtime_options=options,
            participant_number="007", participant_session_number=2,
        )
        assert not summary.aborted and engine.events[-1] == "masking-thanks"
        assert engine.events[engine.events.index("stream") - 1] == "masking-start-fixation"


@pytest.mark.parametrize("code", [55, 58, 59])
def test_studio_reserved_markers_cannot_be_assigned_or_replayed(
    code, sample_project, sample_project_root,
):
    from fpvs_studio.core.compiler import CompileError, compile_run_spec
    from fpvs_studio.core.project_config import ProjectConfigError, export_project_config
    from fpvs_studio.core.validation import validate_project
    from fpvs_studio.runtime.recording import validate_recording_trigger_schedule

    project, root = sample_project, sample_project_root
    frozen = compile_run_spec(project, project_root=root, refresh_hz=60)
    start = next(event for event in frozen.trigger_events if event.label == "condition_start")
    start.code = code
    with pytest.raises(ValueError, match="reserves"):
        validate_recording_trigger_schedule(frozen, {})
    start.code = frozen.condition.trigger_code
    frozen.condition.trigger_code = code
    with pytest.raises(ValueError, match="reserves"):
        validate_recording_trigger_schedule(frozen, {})
    # Overriding the oddball in an older study does not free a Studio code.
    project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    project.settings.triggers.oddball_trigger_code = 201
    project.conditions[0].trigger_code = code
    assert "reserves" in str(validate_project(project))
    with pytest.raises(CompileError, match="reserves"):
        compile_session_plan(project, project_root=root, refresh_hz=60)
    with pytest.raises(ProjectConfigError, match="reserves"):
        export_project_config(project, root)


@pytest.mark.parametrize("code", [58, 59])
def test_session_markers_cannot_override_oddballs(code, sample_project, sample_project_root):
    from fpvs_studio.core.compiler import CompileError, compile_run_spec
    from fpvs_studio.runtime.recording import validate_recording_trigger_schedule

    frozen = compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)
    frozen.trigger_events[-1].code = code
    with pytest.raises(ValueError, match="reserves"):
        validate_recording_trigger_schedule(frozen, {})
    sample_project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    sample_project.settings.triggers.oddball_trigger_code = code
    with pytest.raises(CompileError, match="reserves"):
        compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)


@pytest.mark.parametrize("code", [56, 57])
def test_project_specific_marker_numbers_are_available_for_ordinary_starts(
    code, sample_project, sample_project_root,
):
    from fpvs_studio.core.compiler import compile_run_spec
    from fpvs_studio.core.trigger_codes import RESERVED_TRIGGER_CODES, SESSION_MARKERS
    from fpvs_studio.runtime.recording import validate_recording_trigger_schedule

    assert set(RESERVED_TRIGGER_CODES) == {0, 55, 58, 59}
    assert set(SESSION_MARKERS) == {58, 59}
    sample_project.conditions[0].trigger_code = code
    spec = compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)
    assert {(event.label, event.code) for event in spec.trigger_events} == {
        ("condition_start", code), ("oddball_onset", 55),
    }
    validate_recording_trigger_schedule(spec, {"experiment_test_mode": True})


def test_only_oddball_markers_can_use_55_in_a_frozen_schedule(execution):
    from fpvs_studio.core.compiler import compile_run_spec
    from fpvs_studio.core.enums import ExperimentCategory
    from fpvs_studio.core.project_service import build_starter_project
    from fpvs_studio.runtime.recording import validate_recording_trigger_schedule

    blink = build_starter_project("AB", experiment_category=ExperimentCategory.ATTENTIONAL_BLINK)
    burst = compile_run_spec(blink, condition_id=blink.conditions[0].condition_id, refresh_hz=60)
    assert any(e.label == "t1_onset" and e.code == 55 for e in burst.trigger_events)
    validate_recording_trigger_schedule(burst, {"experiment_test_mode": True})

    _, plan = execution
    spec = plan.ordered_entries()[0].run_spec
    marker = next(event for event in spec.trigger_events if event.label == "oddball_onset")
    assert marker.code == 55
    validate_recording_trigger_schedule(spec, {"experiment_test_mode": True})
    marker.label = "t1_onset"
    with pytest.raises(ValueError, match="oddball"):
        validate_recording_trigger_schedule(spec, {"experiment_test_mode": True})
    for label in ("mask_onset", "catch_slot_onset", "distractor_onset", "t2_onset"):
        marker.label = label
        with pytest.raises(ValueError, match="reserves"):
            validate_recording_trigger_schedule(spec, {})


def test_stop_marker_failure_keeps_partial_recording(execution, monkeypatch):
    root, plan = execution

    class Failure(NullBackend):
        backend_name = "serial"
        emits_external_markers = True

        def send_trigger(self, code, **kwargs):
            if code == 58:
                raise OSError("stop output failed")

    class Stop(StubEngine):
        def run_condition(self, *args, **kwargs):
            summary = super().run_condition(*args, **kwargs)
            return summary.model_copy(update={
                "aborted": True, "abort_reason": "Escape", "completed_frames": 19,
            })

    monkeypatch.setattr(triggers, "SerialBackend", lambda *_args, **_kwargs: Failure())
    summary = RuntimeWorker(Stop({})).execute_session(
        root, plan, root / "runs/failed", participant_number="007", participant_session_number=1,
        runtime_options={"serial_port": "COM3", "export_mode": "compact"},
    )
    assert summary.aborted and "stop output failed" in summary.abort_reason
    receipt = next((root / "logs/acquisition").glob("*.acquisition-v1.json"))
    data = json.loads(receipt.read_text())
    assert data["runs"][0]["completed_frames"] == 19
    marker, = data["session_markers"]
    assert marker["code"] == 58 and marker["status"] == "error"
    assert query_condition_recovery(root).records[0].resume_index == 0


@pytest.mark.parametrize("code", [55, 58, 59])
def test_reserved_codes_include_optional_stimuli(
    code, sample_project, sample_project_root,
):
    from tests.unit.test_compiler_mixed_session import mixed_project

    from fpvs_studio.core.masking import (
        MaskingCatchTrialSettings,
        MaskingEventTriggers,
        condition_masking,
    )
    from fpvs_studio.core.models import AttentionalBlinkStreamSettings
    from fpvs_studio.core.trigger_codes import require_available_codes

    mixed = mixed_project(sample_project, sample_project_root)
    masking = condition_masking(mixed, mixed.conditions[0])
    for field in ("mask_onset_code", "catch_slot_onset_code"):
        masking.event_triggers = MaskingEventTriggers(**{field: code})
        with pytest.raises(ValueError, match="reserves"):
            require_available_codes(mixed)
    masking.event_triggers = None
    masking.catch_trial = MaskingCatchTrialSettings(trigger_code=code)
    with pytest.raises(ValueError, match="reserves"):
        require_available_codes(mixed)
    for field in ("t2_trigger_code", "distractor_trigger_code"):
        sample_project.conditions[0].attentional_blink = AttentionalBlinkStreamSettings(
            **{field: code},
        )
        with pytest.raises(ValueError, match="reserves"):
            require_available_codes(sample_project)


@pytest.mark.parametrize("backend", [
    "serial", "unicorn_udp", "brainproducts_triggerbox", "brainproducts_parallel",
    "egi_din", "ant_mylab_ttl",
])
def test_boundary_markers_drain_separately_from_frame_attempts(backend):
    transport = Mock(backend_name=backend, emits_external_markers=True)
    logged = triggers.LoggedTriggerBackend(transport, backend_name=backend)
    logged.send_session_marker(59)
    logged.send_trigger(55, frame_index=10, time_s=0.1)
    logged.send_session_marker(58)
    assert [(name, args[0]) for name, args, _ in transport.method_calls
            if name.startswith("send_")] == [
        ("send_trigger", 59), ("send_prevalidated_trigger", 55), ("send_trigger", 58),
    ]
    assert transport.finish_pending_output.call_count == 4
    assert transport.reset.call_count == (0 if backend in {"serial", "unicorn_udp"} else 4)
    assert [record.code for record in logged.records] == [55]
    transport.send_trigger.side_effect = OSError("write failed")
    with pytest.raises(TriggerEmissionError, match="59 failed"):
        logged.send_session_marker(59)
    assert logged.records[0].status == "sent"


@pytest.mark.parametrize("linked", [False, True])
def test_restart_failure_blocks_activity_and_standalone_rerun_never_sends_restart(
    multi_condition_project, multi_condition_project_root, monkeypatch, linked,
):
    from fpvs_studio.core.serialization import save_project_file
    from fpvs_studio.core.study_versions import current_version, ensure_working_setup
    from fpvs_studio.runtime.condition_recovery import build_continuation_session_plan

    project, root = multi_condition_project, multi_condition_project_root
    project.settings.allow_repeated_participant_sessions = True
    save_project_file(project, root / "project.json")
    ensure_working_setup(root)
    version = current_version(root).version_id
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=77)
    sent = []

    class FailRestart(NullBackend):
        backend_name = "serial"
        emits_external_markers = True

        def send_trigger(self, code, **kwargs):
            sent.append(code)
            if code == 59:
                raise OSError("restart failed")

    monkeypatch.setattr(triggers, "SerialBackend", lambda *_args, **_kwargs: FailRestart())

    class Stop(StubEngine):
        def run_condition(self, *args, **kwargs):
            result = super().run_condition(*args, **kwargs)
            return result.model_copy(update={"aborted": True, "abort_reason": "Escape"})

    def execute(engine, schedule, visit):
        return RuntimeWorker(engine).execute_session(
            root, schedule, root / f"runs/visit-{visit}", participant_number="007",
            participant_session_number=visit, runtime_options={
                "serial_port": "COM3", "export_mode": "compact",
                "studio_protocol_version_id": version, "retain_stopped_session": True,
            },
        )

    assert execute(Stop({}), plan, 1).aborted
    source, = query_condition_recovery(root).records
    sent.clear()
    captures = {}
    if linked:
        resumed = build_continuation_session_plan(root, source)
        with pytest.raises(TriggerEmissionError, match="restart failed"):
            execute(StubEngine(captures), resumed, 2)
        assert sent == [59]
        assert not captures.get("run_ids") and not captures.get("tutorial_attempts")
        receipts = [json.loads(path.read_text()) for path in
                    (root / "logs/acquisition").glob("*.acquisition-v1.json")]
        failed, = [item for item in receipts if item["session_id"] == resumed.session_id]
        marker, = failed["session_markers"]
        assert marker["code"] == 59 and marker["status"] == "error"
        assert failed["state"] != "completed"
    else:
        standalone = build_recovery_session_plan(root, source)
        assert not execute(StubEngine(captures), standalone, 2).aborted
        assert 59 not in sent and 58 not in sent
        assert len(captures["run_ids"]) == 1


def test_gamepad_checks_only_cover_replayed_occurrences(
    multi_condition_project, multi_condition_project_root,
):
    from fpvs_studio.core.special_conditions import ExplicitDetection

    project = multi_condition_project
    root = multi_condition_project_root
    project.conditions[1].special_condition = ExplicitDetection(
        trials=2, target_trials=1, gamepad=True,
    )
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=77)
    record = _interrupted_record(root, plan)
    required = tuple(
        i for i, entry in enumerate(plan.ordered_entries())
        if entry.condition_id == project.conditions[1].condition_id
    )
    assert record.gamepad_indices == required and len(required) == 2
    for i in range(plan.total_runs):
        state = replace(record, run_ordinal=i + 1, resume_index=i)
        assert state.needs_gamepad(resume=False) == (i in required)
        assert state.needs_gamepad(resume=True) == (i <= required[-1])
    assert not replace(record, resume_index=plan.total_runs).needs_gamepad(resume=True)
