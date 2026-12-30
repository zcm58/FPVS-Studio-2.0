import csv
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Event
from unittest.mock import Mock
from uuid import uuid4

import pytest
from tests.unit.runtime_launcher_helpers import StubEngine

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.data_sharing import SharingProfile, SharingSettings, protocol_fingerprint
from fpvs_studio.core.models import ProjectRecordingSettings
from fpvs_studio.core.project_config import (
    ProjectConfigError,
    completed_toolbox_config,
    create_project_from_config,
    export_project_config,
    find_latest_completed_toolbox_config,
    read_project_config,
    retain_session_snapshot,
    write_project_config,
)
from fpvs_studio.core.serialization import load_project_file, save_project_file, write_json_file
from fpvs_studio.core.study_lifecycle import database_path, get_study, set_collection_complete
from fpvs_studio.data_sharing.storage import save_settings
from fpvs_studio.runtime import study_handoff
from fpvs_studio.runtime.reporting_lock import project_reporting_lock
from fpvs_studio.runtime.run_worker import RuntimeWorker
from fpvs_studio.runtime.study_handoff import (
    build_study_handoff,
    capture_study_run,
    export_study_handoff,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "studio_handoff"



def _retain_handoff_visit(root: Path, participant_number: int) -> None:
    records = root / "logs/.participant-results"
    records.mkdir(exist_ok=True)
    key = f"synthetic-visit-{participant_number}"
    project_id = load_project_file(root / "project.json").meta.project_id
    (records / f"{key}.json").write_text(
        json.dumps({
            "schema_version": 1,
            "project_id": project_id,
            "execution_id": key,
            "participant_number": str(participant_number),
            "session_id": key,
            "participant_session_number": 1,
            "protocol_version_id": None,
        }),
        encoding="utf-8",
    )


@pytest.fixture
def complete_handoff_root(tmp_path: Path) -> Path:
    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    root = create_project_from_config(tmp_path, config).project_root
    _retain_handoff_visit(root, 1)
    set_collection_complete(root, True)
    return root


def test_streamed_handoff_matches_json_and_preserves_destination_on_late_error(
    complete_handoff_root, tmp_path, monkeypatch,
):
    root = complete_handoff_root
    path = tmp_path / "study.fpvsconfig"
    snapshot = study_handoff._build_study_evidence(root)
    snapshot["visits"][0]["attempts"] = [[i, 55, "oddball_onset", i / 60] for i in range(2400)]
    snapshot["project_title"] = "Mémoire – 视觉"
    monkeypatch.setattr(study_handoff, "_build_study_evidence", lambda *_a, **_k: snapshot)
    export_study_handoff(root, path)
    original = path.read_bytes()
    canonical = json.dumps(
        snapshot["visits"], ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    assert snapshot["roster_revision"] == hashlib.sha256(canonical.encode()).hexdigest()
    expected = tmp_path / "reference.json"
    expected.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    assert original == expected.read_bytes()
    assert len(list(study_handoff._handoff_chunks(snapshot))) > 1

    snapshot["invalid"] = float("nan")
    with pytest.raises(ValueError, match="Out of range float"):
        export_study_handoff(root, path)
    assert path.read_bytes() == original
    assert not list(tmp_path.glob(".study.fpvsconfig.*.tmp"))


@pytest.mark.parametrize("replaced", [False, True])
@pytest.mark.parametrize("roster_changed_on_retry", [False, True])
def test_export_reservation_survives_interrupted_publication(
    complete_handoff_root, tmp_path, monkeypatch, replaced, roster_changed_on_retry,
):
    root = complete_handoff_root
    path = export_study_handoff(root, tmp_path / "cohort.fpvsconfig")
    original = path.read_bytes()
    _retain_handoff_visit(root, 2)
    replace_file = study_handoff.replace_file_atomically

    def interrupt(temporary, destination):
        offered = json.loads(temporary.read_bytes())
        with closing(sqlite3.connect(database_path(root))) as db:
            assert db.execute(
                "SELECT revision FROM roster_exports WHERE sequence=?",
                (offered["roster_sequence"],),
            ).fetchone() == (offered["roster_revision"],)
        if replaced:
            replace_file(temporary, destination)
        raise OSError("Interrupted publication")

    with monkeypatch.context() as patch:
        patch.setattr(study_handoff, "replace_file_atomically", interrupt)
        with pytest.raises(OSError, match="Interrupted publication"):
            export_study_handoff(root, path)

    exposed = path.read_bytes()
    assert (exposed != original) is replaced
    if replaced:
        assert json.loads(exposed)["roster_sequence"] == 2
    if roster_changed_on_retry:
        _retain_handoff_visit(root, 3)
    retried = json.loads(export_study_handoff(root, path).read_bytes())
    assert retried["roster_sequence"] == (3 if roster_changed_on_retry else 2)
    assert len(retried["visits"]) == (3 if roster_changed_on_retry else 2)
    if replaced:
        assert (retried["roster_revision"] != json.loads(exposed)["roster_revision"]) is (
            roster_changed_on_retry
        )
        if not roster_changed_on_retry:
            assert path.read_bytes() == exposed


@pytest.mark.parametrize("same_destination", [False, True])
def test_overlapping_study_exports_publish_rosters_in_snapshot_order(
    complete_handoff_root, tmp_path, monkeypatch, same_destination,
):
    root = complete_handoff_root
    first_file = tmp_path / "first.fpvsconfig"
    second_file = first_file if same_destination else tmp_path / "second.fpvsconfig"
    first_captured = Event()
    first_can_publish = Event()
    competing_write_checked = Event()
    publications = []
    collect = study_handoff._build_study_evidence
    replace_file = study_handoff.replace_file_atomically

    def pause_first_export(project_root, **kwargs):
        handoff = collect(project_root, **kwargs)
        if not first_captured.is_set():
            first_captured.set()
            assert first_can_publish.wait(timeout=10)
        return handoff

    def observe_publication(temporary, destination):
        replace_file(temporary, destination)
        handoff = json.loads(destination.read_bytes())
        publications.append((handoff["roster_sequence"], len(handoff["visits"])))

    def complete_next_visit_and_export():
        try:
            with pytest.raises(TimeoutError, match="reporting lock"):
                with project_reporting_lock(root, timeout_seconds=0):
                    pass
        finally:
            competing_write_checked.set()
        with project_reporting_lock(root):
            _retain_handoff_visit(root, 2)
        return export_study_handoff(root, second_file)

    monkeypatch.setattr(study_handoff, "_build_study_evidence", pause_first_export)
    monkeypatch.setattr(study_handoff, "replace_file_atomically", observe_publication)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(export_study_handoff, root, first_file)
        try:
            assert first_captured.wait(timeout=10)
            second = pool.submit(complete_next_visit_and_export)
            assert competing_write_checked.wait(timeout=10)
        finally:
            first_can_publish.set()
        assert first.result(timeout=10) == first_file
        assert second.result(timeout=10) == second_file

    assert publications == [(1, 1), (2, 2)]
    assert json.loads(second_file.read_bytes())["roster_sequence"] == 2
    if not same_destination:
        assert json.loads(first_file.read_bytes())["roster_sequence"] == 1


def test_reopening_collection_after_reservation_prevents_publication(
    complete_handoff_root, tmp_path, monkeypatch,
):
    root = complete_handoff_root
    path = tmp_path / "cohort.fpvsconfig"
    transaction = study_handoff.study_transaction
    reopened = False

    @contextmanager
    def reopen_after_reservation(*args, **kwargs):
        nonlocal reopened
        with transaction(*args, **kwargs) as db:
            yield db
        if not reopened:
            reopened = True
            set_collection_complete(root, False)

    with monkeypatch.context() as patch:
        patch.setattr(study_handoff, "study_transaction", reopen_after_reservation)
        with pytest.raises(ValueError, match="Collection reopened"):
            export_study_handoff(root, path)

    assert not path.exists()
    assert not list(tmp_path.glob(".cohort.fpvsconfig.*.tmp"))
    set_collection_complete(root, True)
    export_study_handoff(root, path)
    assert json.loads(path.read_bytes())["roster_sequence"] == 1


def test_multiblock_din_markers_match_saved_project_session_and_study(
    multi_condition_project, multi_condition_project_root, tmp_path, monkeypatch,
):
    project, root = multi_condition_project, multi_condition_project_root
    project.settings.recording = ProjectRecordingSettings(
        recording_backend="egi_din", egi_parallel_address=0xD010, egi_pulse_width_ms=4,
    )
    project.settings.triggers.oddball_trigger_code = 201
    project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    project.settings.fixation_task.enabled = False
    project.settings.session.condition_ordering = "randomized_blocks"
    codes = [1, 56, 128, 255]
    for condition, code in zip(project.conditions, codes, strict=True):
        condition.name = f"Visages {code} – déjà vu"
        condition.trigger_code = code
        condition.oddball_cycle_repeats_per_sequence = 3
    path = root / "project.json"
    save_project_file(project, path)
    project = load_project_file(path)
    expected_map = {c.name: c.trigger_code for c in project.conditions}
    setup = export_project_config(project, root)
    setup_path = tmp_path / "setup.fpvsconfig"
    write_project_config(setup_path, setup)
    assert read_project_config(setup_path).toolbox.event_map == expected_map
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=77)
    monkeypatch.setattr(
        "fpvs_studio.runtime.triggers.EgiDinParallelBackend",
        Mock(return_value=Mock(backend_name="egi_din", emits_external_markers=True)),
    )
    summary = RuntimeWorker(StubEngine({})).execute_session(
        root, plan, root / "runs/P007_session01", participant_number="007",
        participant_session_number=1, relative_output_dir="runs/P007_session01",
        runtime_options={
            **project.settings.recording.model_dump(), "export_mode": "compact",
            "toolbox_handoff_config": setup.model_dump(mode="json"),
            "studio_protocol_version_id": str(uuid4()),
        },
    )
    assert not summary.aborted
    completed = find_latest_completed_toolbox_config(root)
    path = tmp_path / "completed.fpvsconfig"
    write_project_config(path, completed)
    saved = read_project_config(path).completed_session
    assert len(saved.block_orders) == 2
    set_collection_complete(root, True)
    study_path = export_study_handoff(root, tmp_path / "study.fpvsconfig")
    study = json.loads(study_path.read_text(encoding="utf-8"))
    visit, = study["visits"]
    assert study["setups"][visit["setup_id"]]["toolbox"]["event_map"] == expected_map
    assert len(saved.ordered_runs) == len(visit["runs"]) == 8
    offset = 0
    for entry, actual, run in zip(
        saved.ordered_runs, saved.acquisition_evidence.runs, visit["runs"], strict=True,
    ):
        assert (run["run_id"], run["condition_id"]) == (entry.run_id, entry.condition_id)
        markers = [[e.frame_index, e.code, e.label] for e in entry.trigger_events]
        assert run["planned_markers"] == markers
        assert [e[1:4] for e in run["attempted_markers"]] == markers
        assert [e.trigger_index for e in actual.attempted_events] == list(
            range(offset, offset + len(markers)),
        )
        assert [e[1] for e in markers] == [expected_map[entry.condition_name], 201, 201, 201]
        offset += len(markers)

    # Still covers every scheduled marker, but the captured run ended one frame early.
    saved.acquisition_evidence.runs[-1].completed_frames -= 1
    with pytest.raises(ProjectConfigError, match="frame count"):
        completed_toolbox_config(setup, root, plan, saved.acquisition_evidence)


@pytest.mark.parametrize("backend", ["brainproducts_triggerbox", "brainproducts_parallel"])
@pytest.mark.parametrize("marker_mode,oddball_code", [("standard", 55), ("every_image", 100)])
def test_brainvision_fixation_receipt_preserves_toolbox_analysis_anchors(
    sample_project, sample_project_root, tmp_path, monkeypatch, marker_mode, oddball_code, backend,
):
    project, root = sample_project, sample_project_root
    project.settings.recording = ProjectRecordingSettings(
        recording_backend=backend, brainproducts_amplifier="actichamp",
        brainproducts_serial_port="COM3", brainproducts_parallel_address=0x378,
        brainproducts_sampling_rate_hz=500,
    )
    project.settings.fixation_task.enabled = False
    project.settings.presentation.pre_stream_fixation_seconds = 2
    project.settings.session.block_count = 2
    triggers = project.settings.triggers
    triggers.marker_mode = marker_mode
    triggers.fixation_lead_in_code = 101
    triggers.oddball_trigger_code = oddball_code
    triggers.allow_nonstandard_oddball_trigger_code = oddball_code != 55
    condition = project.conditions[0]
    condition.trigger_code = 3
    condition.oddball_cycle_repeats_per_sequence = 42
    if marker_mode == "every_image":
        condition.base_trigger_code = 20
    save_project_file(project, root / "project.json")

    setup = export_project_config(project, root)
    setup_path = tmp_path / "setup.fpvsconfig"
    write_project_config(setup_path, setup)
    imported = read_project_config(setup_path)
    assert setup.toolbox.image_markers.fixation_lead_in_code == 101
    imported_project = create_project_from_config(tmp_path / "imported", imported).project
    assert imported_project.settings.triggers.fixation_lead_in_code == 101

    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=77)
    changed = setup.model_copy(deep=True)
    changed.conditions[0].presentation.pre_stream_fixation_seconds = 1
    with pytest.raises(ProjectConfigError, match="fixation lead-in"):
        changed.check_run_protocol(entry.run_spec for entry in plan.ordered_entries())
    transport = Mock(backend_name=backend, emits_external_markers=True)
    adapter = "BrainProductsTriggerBoxBackend" if backend == "brainproducts_triggerbox" else (
        "ParallelPortBackend"
    )
    monkeypatch.setattr(f"fpvs_studio.runtime.triggers.{adapter}", Mock(return_value=transport))
    summary = RuntimeWorker(StubEngine({})).execute_session(
        root, plan, root / "runs/P007_session01", participant_number="007",
        participant_session_number=1, relative_output_dir="runs/P007_session01",
        runtime_options={
            **project.settings.recording.model_dump(), "export_mode": "compact",
            "toolbox_handoff_config": setup.model_dump(mode="json"),
            "studio_protocol_version_id": str(uuid4()),
        },
    )
    assert not summary.aborted

    completed = find_latest_completed_toolbox_config(root)
    completed_path = tmp_path / "completed.fpvsconfig"
    write_project_config(completed_path, completed)
    assert read_project_config(completed_path) == completed
    source = json.loads(completed_path.read_text(encoding="utf-8"))
    saved = source["completed_session"]
    source["presentation"]["pre_stream_fixation_seconds"] = 0
    with pytest.raises(ValueError, match="fixation lead-in"):
        type(setup).model_validate(source)
    source["conditions"][0]["presentation"]["pre_stream_fixation_seconds"] = 2
    assert type(setup).model_validate(source).completed_session == completed.completed_session
    archive = json.loads(completed_path.read_text(encoding="utf-8"))
    archive["completed_session"].pop("acquisition_evidence")
    for entry in archive["completed_session"]["ordered_runs"]:
        entry["image_marker_evidence"].pop("acquisition_run")
    type(setup).model_validate(archive)
    first = archive["completed_session"]["ordered_runs"][0]
    events = first["image_marker_evidence"]["trigger_events"]
    anchor = first["trigger_events"][1]
    oddball = next(event for event in events if event["label"] == "oddball_onset")
    for marker in (anchor, oddball):
        marker["frame_index"] += 1
    with pytest.raises(ValueError, match="stimulus frame"):
        type(setup).model_validate(archive)
    for marker in (anchor, oddball):
        marker["frame_index"] -= 1
    if marker_mode == "every_image":
        base = events[2]
        assert base["label"] == "base_onset"
        base["code"] = oddball_code
        with pytest.raises(ValueError, match="stimulus frame"):
            type(setup).model_validate(archive)
        base["code"] = 20
    type(setup).model_validate(archive)
    events.insert(1, events.pop(0))
    with pytest.raises(ValueError, match="Misplaced fixation lead-in"):
        type(setup).model_validate(archive)
    set_collection_complete(root, True)
    study_path = export_study_handoff(root, tmp_path / "study.fpvsconfig")
    visit, = json.loads(study_path.read_text(encoding="utf-8"))["visits"]
    assert not visit["issues"]
    assert len(visit["runs"]) == 2
    full_attempt_count = 0
    for spec, entry, run in zip(
        (item.run_spec for item in plan.ordered_entries()),
        saved["ordered_runs"], visit["runs"], strict=True,
    ):
        full = [[event.frame_index, event.code, event.label] for event in spec.trigger_events]
        assert full[0] == [-120, 101, "fixation_lead_in"]
        assert run["pre_stream_fixation_frames"] == 120
        assert full[1] == [0, 3, "condition_start"]
        anchors = [item for item in full if item[2] in ("condition_start", "oddball_onset")]
        assert [item[1] for item in anchors] == [3] + [oddball_code] * 42

        assert run["planned_markers"] == anchors
        assert [item[1:4] for item in run["attempted_markers"]] == anchors
        cohort_receipt = run["image_marker_evidence"]
        assert cohort_receipt["format_version"] == 2
        assert cohort_receipt["planned_markers"] == full
        assert cohort_receipt["attempted_markers"][0] == [
            full_attempt_count, -120, 101, "fixation_lead_in", None, "sent",
        ]
        full_attempt_count += len(full)

        assert entry["image_marker_evidence"]["format_version"] == 2
        assert [[item["frame_index"], item["code"], item["label"]]
                for item in entry["trigger_events"]] == anchors
    assert transport.send_prevalidated_trigger.call_count == full_attempt_count


def test_pilot_with_same_visit_identity_cannot_hide_an_actual_recording(tmp_path):
    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    scaffold = create_project_from_config(tmp_path, config)
    root = scaffold.project_root
    capture = config.completed_session.acquisition_evidence
    folder = root / "logs/acquisition"
    folder.mkdir()
    write_json_file(folder / f"{capture.execution_id}.acquisition-v1.json", capture)
    retain_session_snapshot(root, config)
    pilot = capture.model_copy(deep=True)
    pilot.execution_id = "rehearsal"
    pilot.recording.effective_backend = "null"
    write_json_file(folder / "rehearsal.acquisition-v1.json", pilot)
    assert [v["execution_id"] for v in build_study_handoff(root)["visits"]] == [
        capture.execution_id,
    ]
    # Conflicting mode flags on the same execution require review before export.
    results = root / "logs/.participant-results"
    results.mkdir()
    historical = {
        "schema_version": 1, "project_id": capture.project_id, "session_id": "old-session",
        "participant_number": "038", "participant_session_number": 1,
    }
    (results / "old-result.json").write_text(json.dumps({
        **historical, "execution_id": "unverified-historical-run",
    }), encoding="utf-8")
    (results / "pilot-history.json").write_text(json.dumps({
        **historical, "pilot_mode": True,
    }), encoding="utf-8")
    assert [v["execution_id"] for v in build_study_handoff(root)["visits"]] == [
        capture.execution_id,
    ]
    (results / "mode.json").write_text(json.dumps({
        "schema_version": 1, "project_id": capture.project_id, "execution_id": capture.execution_id,
        "session_id": capture.session_id, "participant_number": capture.participant_number,
        "participant_session_number": capture.participant_session_number, "pilot_mode": True,
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="Test/Pilot flags conflict"):
        build_study_handoff(root)


def test_cohort_retains_actual_versions_hardware_and_missing_evidence(tmp_path):
    setup = read_project_config(FIXTURES / "v2-setup.fpvsconfig")
    scaffold = create_project_from_config(tmp_path, setup)
    root = scaffold.project_root
    folder = root / "logs" / "acquisition"
    folder.mkdir()
    version_1, version_2 = str(uuid4()), str(uuid4())
    identity = get_study(root).study_id
    history = [("009", 1, "older"), ("009", 2, "older")]
    for name, pid, number, version in [
        ("biosemi", "007", 1, version_1),
        ("unicorn", "007", 2, version_1),
        ("unicorn-60-02", "008", 1, version_2),
    ]:
        config = read_project_config(FIXTURES / f"v2-completed-{name}.fpvsconfig")
        completed = config.completed_session
        evidence = completed.acquisition_evidence
        if name == "unicorn-60-02":
            config.recording.electrode_montage = "unicorn8"
            evidence.recording.electrode_montage = "unicorn8"
        completed.participant_number = evidence.participant_number = pid
        completed.participant_session_number = evidence.participant_session_number = number
        key = evidence.execution_id
        scaffold.project.conditions[0].oddball_cycle_repeats_per_sequence = (
            config.conditions[0].oddball_cycle_repeats_per_sequence
        )
        plan = compile_session_plan(
            scaffold.project,
            project_root=root,
            refresh_hz=completed.refresh_hz,
            session_id=completed.session_id,
            random_seed=42,
        )
        specs = [item.run_spec for item in plan.ordered_entries()]
        for spec, run in zip(specs, evidence.runs, strict=True):
            spec.run_id = run.run_id
        capture_study_run(
            root,
            evidence,
            specs,
            config,
            {
                "studio_study_id": identity,
                "studio_protocol_version_id": version,
                "studio_protocol_change_reason": "Updated length" if version == version_2 else "",
            },
            ("P9", "P10"),
        )
        write_json_file(folder / f"{key}.acquisition-v1.json", evidence)
        retain_session_snapshot(root, config)
        history.append((pid, number, evidence.session_id))

    records = root / "logs" / ".participant-results"
    records.mkdir()
    for pid, mode in [("009", False), ("010", True)]:
        (records / f"{pid}.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "participant_number": pid,
                    "project_id": setup.project.project_id,
                    "participant_session_number": 1,
                    "execution_id": f"saved-{pid}",
                    "session_id": "older",
                    "session_aborted": True,
                    "test_mode": mode,
                    "participant_metadata": {"age": 27},
                    "responses": ["private answer"],
                }
            ),
            encoding="utf-8",
        )
    with (root / "logs/session_condition_history.csv").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(["participant_number", "participant_session_number", "session_id"])
        writer.writerows(history)
    destination = tmp_path / "cohort.fpvsconfig"
    with pytest.raises(ValueError, match="Mark collection complete"):
        export_study_handoff(root, destination)
    set_collection_complete(root, True)
    export_study_handoff(root, destination)
    first = destination.read_bytes()
    payload = json.loads(first)
    assert payload["study_id"] == identity
    visits = payload["visits"]
    assert len(visits) == 5
    assert [
        v["participant_session_number"] for v in visits if v["participant_number"] == "007"
    ] == [1, 2]
    assert (
        len(
            {
                v["recording"]["selected_backend"]
                for v in visits
                if v["protocol_version_id"] == version_1
            }
        )
        == 2
    )
    (updated,) = [v for v in visits if v["protocol_version_id"] == version_2]
    assert updated["recording"]["electrode_montage"] == "unicorn8"
    assert all(
        "electrode_montage" not in v["recording"] for v in visits
        if v["protocol_version_id"] == version_1
    )
    assert updated["compiled_refresh_hz"] == 60.02
    assert updated["protocol_change_reason"] == "Updated length"
    assert not updated["issues"]
    old_visits = [visit for visit in visits if visit["participant_number"] == "009"]
    assert [
        (visit["participant_session_number"], visit["execution_id"]) for visit in old_visits
    ] == [(2, None), (1, "saved-009")]
    assert all(visit["issues"] and visit["setup_id"] is None for visit in old_visits)
    assert b"private answer" not in first and b"task_assets" not in first
    export_study_handoff(root, destination)
    assert destination.read_bytes() == first
    (records / "009.json").unlink()
    assert build_study_handoff(root)["roster_revision"] != payload["roster_revision"]
    launch_path = folder / f"{updated['execution_id']}.study-run-v1.json"
    launch = json.loads(launch_path.read_text(encoding="utf-8"))
    original = launch_path.read_bytes()
    for bad_launch, message in (
        (b'{"format_version":2,' + original[1:], "Duplicate JSON field"),
        (json.dumps({**launch, "format_version": True}).encode(), "settings conflict"),
    ):
        launch_path.write_bytes(bad_launch)
        with pytest.raises(ValueError, match=message):
            export_study_handoff(root, destination)
        assert destination.read_bytes() == first
    start_code = launch["compiled_runs"][0]["planned_markers"][0][1]
    for field, value in ((0, False), (1, 199), (1, float(start_code))):
        changed = json.loads(original)
        marker = changed["compiled_runs"][0]["planned_markers"][0]
        marker[field] = value
        launch_path.write_text(json.dumps(changed), encoding="utf-8")
        with pytest.raises(ValueError, match="marker schedules disagree"):
            export_study_handoff(root, destination)
        assert destination.read_bytes() == first
    changed = json.loads(original)
    changed["compiled_runs"][0]["display"]["total_frames"] += 1
    launch_path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="frame count"):
        export_study_handoff(root, destination)
    assert destination.read_bytes() == first
    for change in ("rate", "seed type", "boolean", "occurrence", "text"):
        changed = json.loads(original)
        run = changed["compiled_runs"][0]
        if change == "rate":
            run["display"]["refresh_hz"] = 75
        elif change == "seed type":
            run["random_seed"] = float(run["random_seed"])
        elif change == "boolean":
            run["randomization"]["algorithm_version"] = True
        else:
            run["presentation_number"] = 3 if change == "occurrence" else "1"
        launch_path.write_text(json.dumps(changed), encoding="utf-8")
        with pytest.raises(ValueError, match="timing or randomization conflicts"):
            export_study_handoff(root, destination)
        assert destination.read_bytes() == first
    changed = json.loads(original)
    changed["manual_removed_electrodes"] = ["Cz"]
    launch_path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(ValueError, match="settings conflict"):
        export_study_handoff(root, destination)
    assert destination.read_bytes() == first
    launch_path.write_bytes(original)
    del launch["recording"]
    launch_path.write_text(json.dumps(launch), encoding="utf-8")
    with pytest.raises(ValueError, match="As-run settings conflict"):
        build_study_handoff(root)


@pytest.mark.parametrize("source", ["summary", "history"])
def test_study_marks_strict_timing_failures_without_changing_completion(tmp_path, source):
    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    root = create_project_from_config(tmp_path, config).project_root
    folder = root / "logs" / "acquisition"
    folder.mkdir()
    evidence = config.completed_session.acquisition_evidence
    write_project_config(folder / f"{evidence.execution_id}-completed.fpvsconfig", config)
    identity = {
        "participant_number": evidence.participant_number,
        "participant_session_number": evidence.participant_session_number,
        "session_id": evidence.session_id,
    }
    run = evidence.runs[-1]
    if source == "history":
        path = root / "logs/session_condition_history.csv"
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow([*identity, "run_id", "timing_qc_strict_violation"])
            writer.writerow([*identity.values(), evidence.runs[0].run_id, "False"])
            writer.writerow([*identity.values(), run.run_id, "True"])
    else:
        target = root / "runs" / "session"
        target.mkdir(parents=True)
        fields = {
            **identity, "project_id": evidence.project_id,
            "engine_name": "stub", "run_mode": "session",
        }
        (target / "session_summary.json").write_text(json.dumps({
            **fields, "run_results": [{
                **fields, "run_id": run.run_id, "condition_id": run.condition_id,
                "condition_name": run.condition_name,
                "runtime_metadata": {"engine_name": "stub", "timing_qc_strict_violation": True},
            }],
        }), encoding="utf-8")
    visit, = build_study_handoff(root)["visits"]
    assert visit["state"] == "completed"
    assert "timing_qc_strict_violation" in visit["issues"]
    assert visit["runs"][-1]["completion_status"] == "completed"


def test_compact_study_reads_acquisition_once_per_export(tmp_path, monkeypatch):
    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    root = create_project_from_config(tmp_path, config).project_root
    evidence = config.completed_session.acquisition_evidence
    path = root / "logs" / "acquisition" / f"{evidence.execution_id}.acquisition-v1.json"
    write_json_file(path, evidence)
    retain_session_snapshot(root, config)
    reads = []
    read = Path.read_text

    def count_reads(file, *args, **kwargs):
        if file.name == path.name:
            reads.append(file)
        return read(file, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", count_reads)
    assert len(build_study_handoff(root)["visits"]) == 1
    assert len(reads) == 1
    path.write_bytes(b'{"state":"aborted",' + path.read_bytes()[1:])
    with pytest.raises(ProjectConfigError, match="Duplicate JSON field"):
        build_study_handoff(root)
    assert len(reads) == 2


def test_older_session_is_readable_and_mismatched_local_evidence_blocks_export(tmp_path):
    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    root = create_project_from_config(tmp_path, config).project_root
    folder = root / "logs" / "acquisition"
    folder.mkdir()
    evidence = config.completed_session.acquisition_evidence
    key = evidence.execution_id
    write_project_config(folder / f"{key}-completed.fpvsconfig", config)
    (visit,) = build_study_handoff(root)["visits"]
    assert visit["protocol_version_id"] is None and visit["setup_id"]
    assert visit["issues"] == ["missing_as_run_protocol"]
    assert visit["manual_removed_electrodes"] == ["P9", "P10"]
    assert visit["runs"][0]["presentation_number"] == 1
    assert all(
        run["completion_status"] == "completed" and "attempt_number" not in run
        for run in visit["runs"]
    )
    evidence.participant_number = "unrelated"
    write_json_file(folder / f"{key}.acquisition-v1.json", evidence)
    with pytest.raises(ValueError, match="conflicts"):
        build_study_handoff(root)
    with pytest.raises(ProjectConfigError, match="conflicts"):
        find_latest_completed_toolbox_config(root)


@pytest.mark.parametrize("field", ["receipt", "acquisition"])
def test_ambiguous_retained_records_block_both_exports(tmp_path, field):
    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    root = create_project_from_config(tmp_path, config).project_root
    evidence = config.completed_session.acquisition_evidence
    folder = root / "logs" / "acquisition"
    folder.mkdir()
    acquisition = folder / f"{evidence.execution_id}.acquisition-v1.json"
    write_json_file(acquisition, evidence)
    if field == "receipt":
        receipt = retain_session_snapshot(root, config)
        data = json.loads(receipt.read_bytes())
        data["format_version"] = 1.0
        receipt.write_text(json.dumps(data), encoding="utf-8")
        message = "Invalid stored study completion"
    else:
        # A historical full config can coexist with a separate acquisition log.
        write_project_config(folder / f"{evidence.execution_id}-completed.fpvsconfig", config)
        acquisition.write_bytes(b'{"state":"aborted",' + acquisition.read_bytes()[1:])
        message = "Duplicate JSON field"
    for export in (build_study_handoff, find_latest_completed_toolbox_config):
        with pytest.raises(ValueError, match=message):
            export(root)


def test_manual_visit_version_is_a_reversible_annotation_with_audit_history(tmp_path):
    from fpvs_studio.core.study_versions import (
        commit_setup_change,
        list_versions,
        name_version,
        prepare_setup_change,
    )
    from fpvs_studio.core.study_visit_versions import read_visit_version_decisions
    from fpvs_studio.runtime.study_handoff import decide_visit_version, reviewable_visit_versions

    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    scaffold = create_project_from_config(tmp_path, config)
    root, project = scaffold.project_root, scaffold.project
    draft = prepare_setup_change(root, project)
    commit_setup_change(root, project, draft, "", lambda _root: {}, save_version=True)
    version, = list_versions(root)
    name_version(root, version.version_id, "Before the pilot")
    folder = root / "logs" / "acquisition"
    folder.mkdir()
    evidence = config.completed_session.acquisition_evidence
    key = evidence.execution_id
    receipt = folder / f"{key}-completed.fpvsconfig"
    write_project_config(receipt, config)
    original_bytes = receipt.read_bytes()
    set_collection_complete(root, True)
    destination = tmp_path / "study.fpvsconfig"

    def export():
        return json.loads(export_study_handoff(root, destination).read_text(encoding="utf-8"))

    original = export()
    assert original["visits"][0]["protocol_version_id"] is None
    candidate, = reviewable_visit_versions(root)
    assert candidate.visit_id == key and candidate.decision is None
    with pytest.raises(ValueError, match="Enter a reason"):
        decide_visit_version(root, key, version.version_id, " ", expected_decision_id=None)
    with pytest.raises(ValueError, match="saved version"):
        decide_visit_version(root, key, str(uuid4()), "Lab log", expected_decision_id=None)
    assigned = decide_visit_version(
        root, key, version.version_id, "Lab log confirms this version.", expected_decision_id=None,
    )
    updated = export()
    assert updated["roster_sequence"] == original["roster_sequence"] + 1
    assert updated["roster_revision"] != original["roster_revision"]
    assert updated["setups"] == original["setups"]
    exported = updated["visits"][0]
    assert exported.pop("manual_version_assignment") == {
        "version_id": version.version_id, "version_label": "Version 1 — Before the pilot",
        "reason": "Lab log confirms this version.", "assigned_at": assigned.changed_at,
    }
    assert exported == original["visits"][0]
    assert reviewable_visit_versions(root)[0].decision == assigned
    with pytest.raises(ValueError, match="assignment changed"):
        decide_visit_version(root, key, None, "An earlier edit", expected_decision_id=None)
    cleared = decide_visit_version(
        root, key, None, "Paper log corrected.", expected_decision_id=assigned.decision_id,
    )
    assert read_visit_version_decisions(root)[key] == cleared
    assert cleared.version_id is None and cleared.reason == "Paper log corrected."
    after_clear = export()
    assert after_clear["visits"] == original["visits"]
    assert after_clear["roster_sequence"] == original["roster_sequence"] + 2

    with closing(sqlite3.connect(database_path(root))) as db:
        assert db.execute(
            "SELECT reason FROM visit_version_decisions WHERE visit_id=? ORDER BY decision_id",
            (key,),
        ).fetchall() == [("Lab log confirms this version.",), ("Paper log corrected.",)]

    reassigned = decide_visit_version(
        root, key, version.version_id, "Found updated lab log.",
        expected_decision_id=cleared.decision_id,
    )
    records = root / "logs" / ".participant-results"
    records.mkdir()
    (records / "record.json").write_text(json.dumps({
        "schema_version": 1, "project_id": evidence.project_id,
        "participant_number": evidence.participant_number, "session_id": evidence.session_id,
        "participant_session_number": evidence.participant_session_number,
        "execution_id": key, "protocol_version_id": version.version_id,
    }), encoding="utf-8")
    assert not reviewable_visit_versions(root)
    recovered = export()["visits"][0]
    assert recovered["protocol_version_id"] == version.version_id
    assert "manual_version_assignment" not in recovered
    with pytest.raises(ValueError, match="no longer eligible"):
        decide_visit_version(
            root, key, None, "Original recording identity restored.",
            expected_decision_id=reassigned.decision_id,
        )
    assert receipt.read_bytes() == original_bytes


def test_batch_version_assignments_and_archive_preserve_recorded_evidence(tmp_path):
    from fpvs_studio.core.study_versions import (
        commit_setup_change,
        list_versions,
        prepare_setup_change,
        read_version_protocol,
        set_version_archived,
    )
    from fpvs_studio.core.study_visit_versions import read_visit_version_decisions
    from fpvs_studio.runtime.study_handoff import decide_visit_versions, reviewable_visit_versions

    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    scaffold = create_project_from_config(tmp_path, config)
    root, project = scaffold.project_root, scaffold.project
    draft = prepare_setup_change(root, project)
    commit_setup_change(root, project, draft, "", lambda _: {}, save_version=True)
    project.settings.protocol.base_hz += 1
    draft = prepare_setup_change(root, project)
    commit_setup_change(root, project, draft, "", lambda _: {}, save_version=True)
    first, latest = list_versions(root)
    versions_before = [first, latest]
    protocol = read_version_protocol(root, first.version_id)
    records = root / "logs" / ".participant-results"
    records.mkdir()
    by_execution = {"visit-a": None, "visit-b": None, "recorded": latest.version_id}
    for index, (key, version_id) in enumerate(by_execution.items(), 10):
        (records / f"{key}.json").write_text(json.dumps({
            "schema_version": 1, "project_id": project.meta.project_id,
            "execution_id": key, "participant_number": str(index), "session_id": key,
            "participant_session_number": 1, "protocol_version_id": version_id,
        }), encoding="utf-8")
    candidates = {candidate.visit_id for candidate in reviewable_visit_versions(root)}
    assert candidates == {"visit-a", "visit-b"}
    original = build_study_handoff(root)
    source_bytes = {p: p.read_bytes() for p in records.iterdir()}
    with pytest.raises(ValueError, match="Save a newer version"):
        set_version_archived(root, latest.version_id, archived=True)
    set_version_archived(root, first.version_id, archived=True)
    archived, still_current = list_versions(root)
    assert archived.version_id == first.version_id and archived.archived
    assert still_current == latest
    assert read_version_protocol(root, first.version_id) == protocol
    assert build_study_handoff(root) == original
    selection = dict.fromkeys(sorted(candidates))
    with pytest.raises(ValueError, match="Unarchive this version"):
        decide_visit_versions(root, selection, first.version_id, "Pilot log")
    with pytest.raises(ValueError, match="no longer eligible"):
        decide_visit_versions(root, {**selection, "recorded": None}, latest.version_id, "Pilot log")
    assert not read_visit_version_decisions(root)
    set_version_archived(root, first.version_id, archived=False)
    assert list_versions(root) == versions_before

    assignments = decide_visit_versions(root, selection, first.version_id, "Pilot log")
    assert set(assignments) == candidates
    assert {d.version_label for d in assignments.values()} == {"Version 1"}
    assert {d.reason for d in assignments.values()} == {"Pilot log"}
    assert len({d.changed_at for d in assignments.values()}) == 1
    assigned = build_study_handoff(root)
    for visit in assigned["visits"]:
        if visit["visit_id"] in candidates:
            assert visit["protocol_version_id"] is None
            assert visit["manual_version_assignment"] == assignments[visit["visit_id"]].annotation()
        else:
            assert "manual_version_assignment" not in visit

    set_version_archived(root, first.version_id, archived=True)
    assert build_study_handoff(root) == assigned
    with pytest.raises(ValueError, match="assignment changed"):
        decide_visit_versions(
            root, {"visit-a": assignments["visit-a"].decision_id, "visit-b": None},
            latest.version_id, "Stale review",
        )
    assert read_visit_version_decisions(root) == assignments
    cleared = decide_visit_versions(
        root, {key: value.decision_id for key, value in assignments.items()}, None, "Updated log",
    )
    assert all(not decision.version_id for decision in cleared.values())
    assert build_study_handoff(root) == original
    assert {p: p.read_bytes() for p in records.iterdir()} == source_bytes


def test_website_destination_requires_verified_as_run_and_current_scope(tmp_path):
    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    scaffold = create_project_from_config(tmp_path, config)
    root = scaffold.project_root
    fingerprint = protocol_fingerprint(scaffold.project, root)
    site = {
        "project_id": str(uuid4()),
        "experiment_id": "fixture-experiment",
        "experiment_version": "1.0",
        "protocol_sha256": fingerprint,
    }
    profile = SharingProfile(**site, title="Linked experiment", device_id="private-device")
    save_settings(root, SharingSettings(enabled=True, profile=profile))
    config.toolbox.study_id = profile.project_id
    config.toolbox.experiment_id = profile.experiment_id
    config.toolbox.experiment_version = profile.experiment_version
    config.toolbox.protocol_sha256 = fingerprint
    evidence = config.completed_session.acquisition_evidence
    folder = root / "logs/acquisition"
    folder.mkdir(exist_ok=True)
    write_json_file(folder / f"{evidence.execution_id}.acquisition-v1.json", evidence)
    retain_session_snapshot(root, config)
    assert build_study_handoff(root)["website_study"] == site
    assert "private-device" not in json.dumps(build_study_handoff(root))
    scaffold.project.settings.protocol.base_hz = 5
    save_project_file(scaffold.project, root / "project.json")
    assert "website_study" not in build_study_handoff(root)

@pytest.mark.parametrize("oddball_code", [55, 201])
def test_per_image_markers_keep_full_receipts_and_toolbox_analysis_anchors(
    sample_project, sample_project_root, tmp_path, oddball_code,
):
    from datetime import datetime, timezone

    from fpvs_studio.core.execution import (
        AcquisitionCodeMapEntry,
        AcquisitionEvidence,
        AcquisitionRunEvidence,
        RecordingSnapshot,
        TriggerRecord,
    )

    project, root = sample_project, sample_project_root
    backend = "brainproducts_triggerbox"
    project.settings.recording = ProjectRecordingSettings(
        recording_backend=backend, brainproducts_serial_port="COM3",
    )
    project.settings.session.block_count = 2
    project.settings.fixation_task.enabled = False
    project.settings.triggers.marker_mode = "every_image"
    project.settings.triggers.oddball_trigger_code = oddball_code
    project.settings.triggers.allow_nonstandard_oddball_trigger_code = oddball_code != 55
    condition, = project.conditions
    condition.base_trigger_code = 31
    oddball_cycles = 6
    image_count = oddball_cycles * 5
    anchor_count = 1 + oddball_cycles
    condition.oddball_cycle_repeats_per_sequence = oddball_cycles
    save_project_file(project, root / "project.json")

    setup = export_project_config(project, root)
    setup_path = tmp_path / "setup.fpvsconfig"
    write_project_config(setup_path, setup)
    imported = create_project_from_config(tmp_path / "imported", read_project_config(setup_path))
    assert imported.project.settings.triggers.marker_mode == "every_image"
    assert imported.project.conditions[0].base_trigger_code == 31
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=42)
    now = datetime.now(timezone.utc)
    offset = 0
    runs = []
    specs = [entry.run_spec for entry in plan.ordered_entries()]
    for spec in specs:
        events = spec.trigger_events
        assert len(events) == image_count
        assert [event.code for event in events[:5]] == [
            condition.trigger_code, 31, 31, 31, oddball_code,
        ]
        runs.append(AcquisitionRunEvidence(
            run_id=spec.run_id, condition_id=spec.condition.condition_id,
            condition_name=spec.condition.name, planned_event_count=len(events),
            completed_frames=spec.display.total_frames, state="completed",
            code_map=[
                AcquisitionCodeMapEntry(code=code, label=label)
                for code, label in dict.fromkeys((e.code, e.label) for e in events)
            ],
            attempted_events=[
                TriggerRecord(trigger_index=offset + index, frame_index=event.frame_index,
                              code=event.code, label=event.label, time_s=event.frame_index / 60,
                              backend_name=backend)
                for index, event in enumerate(events)
            ],
        ))
        offset += len(events)
    evidence = AcquisitionEvidence(
        studio_version="test", execution_id="synthetic-image-markers", project_id=plan.project_id,
        participant_number="007", participant_session_number=1, session_id=plan.session_id,
        recording=RecordingSnapshot(
            selected_backend=backend, effective_backend=backend,
            selection_source="project_settings", receiver_validation="pending",
            acquisition_profile=setup.toolbox.acquisition_profile,
        ),
        acquisition_profile=setup.toolbox.acquisition_profile,
        state="completed", created_at_utc=now, updated_at_utc=now, runs=runs,
    )
    capture_study_run(
        root, evidence, specs, setup, {"studio_protocol_version_id": str(uuid4())}, None,
    )
    write_json_file(
        root / "logs" / "acquisition" / f"{evidence.execution_id}.acquisition-v1.json", evidence,
    )
    completed = completed_toolbox_config(setup, root, plan, evidence)
    retain_session_snapshot(root, completed)
    completed_path = tmp_path / "completed.fpvsconfig"
    write_project_config(completed_path, completed)
    restored = read_project_config(completed_path).completed_session
    assert restored is not None
    assert restored.acquisition_evidence == evidence
    assert restored.ordered_runs == completed.completed_session.ordered_runs

    completed_wire = json.loads(completed_path.read_text(encoding="utf-8"))["completed_session"]
    set_collection_complete(root, True)
    study_path = export_study_handoff(root, tmp_path / "study.fpvsconfig")
    study = json.loads(study_path.read_text(encoding="utf-8"))
    visit, = study["visits"]
    assert not visit["issues"]
    assert study["setups"][visit["setup_id"]]["toolbox"]["image_markers"]["mode"] == "every_image"
    for index, (wire, legacy, cohort) in enumerate(zip(
        completed_wire["ordered_runs"], completed_wire["acquisition_evidence"]["runs"],
        visit["runs"], strict=True,
    )):
        assert [event["code"] for event in wire["trigger_events"]] == [condition.trigger_code] + [
            oddball_code,
        ] * oddball_cycles
        assert legacy["planned_event_count"] == cohort["planned_event_count"] == anchor_count
        assert [row["trigger_index"] for row in legacy["attempted_events"]] == list(
            range(index * image_count, index * image_count + anchor_count),
        )
        complete_run = wire["image_marker_evidence"]["acquisition_run"]
        assert complete_run["planned_event_count"] == image_count
        assert [event["trigger_index"] for event in complete_run["attempted_events"]] == list(
            range(index * image_count, (index + 1) * image_count),
        )
        assert cohort["image_marker_evidence"]["attempted_markers"][4][0] == index * image_count + 4
        assert cohort["attempted_markers"][1][0] == index * image_count + 1

    archive = json.loads(completed_path.read_text(encoding="utf-8"))
    archive["completed_session"].pop("acquisition_evidence")
    for entry in archive["completed_session"]["ordered_runs"]:
        entry["image_marker_evidence"].pop("acquisition_run")
    type(setup).model_validate(archive)
    first = archive["completed_session"]["ordered_runs"][0]
    first["trigger_events"][0]["frame_index"] = 1
    first["image_marker_evidence"]["trigger_events"][0]["frame_index"] = 1
    with pytest.raises(ValueError, match="condition start"):
        type(setup).model_validate(archive)

    tampered = json.loads(completed_path.read_text(encoding="utf-8"))
    tampered["completed_session"]["ordered_runs"][0]["trigger_events"][1]["code"] = 32
    invalid = tmp_path / "invalid.fpvsconfig"
    invalid.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ProjectConfigError, match="image marker schedule conflicts"):
        read_project_config(invalid)

    # Python considers False and 0 equal. A projected frame must remain an integer.
    for section, key in (("ordered_runs", "trigger_events"),
                         ("acquisition_evidence", "attempted_events")):
        tampered = json.loads(completed_path.read_text(encoding="utf-8"))
        runs = tampered["completed_session"][section]
        if section == "acquisition_evidence":
            runs = runs["runs"]
        runs[0][key][0]["frame_index"] = False
        invalid.write_text(json.dumps(tampered), encoding="utf-8")
        with pytest.raises(ProjectConfigError, match="image marker .* conflicts"):
            read_project_config(invalid)

    # Matching full copies cannot move a base onset off its compiled frame.
    shifted = completed.model_copy(deep=True)
    shifted.completed_session.ordered_runs[0].trigger_events[1].frame_index += 1
    shifted.completed_session.acquisition_evidence.runs[0].attempted_events[1].frame_index += 1
    with pytest.raises(ProjectConfigError, match="stimulus frame"):
        write_project_config(invalid, shifted)

    # Deleting a base marker from both records leaves the sparse anchors intact.
    receipt = completed.completed_session.acquisition_evidence.runs[0]
    assert completed.completed_session.ordered_runs[0].trigger_events.pop(1).label == "base_onset"
    receipt.attempted_events.pop(1)
    receipt.planned_event_count -= 1
    for attempt in receipt.attempted_events[1:]:
        attempt.trigger_index -= 1
    # Keep session-wide numbering intact to isolate the schedule count check.
    for later in completed.completed_session.acquisition_evidence.runs[1:]:
        for attempt in later.attempted_events:
            attempt.trigger_index -= 1
    with pytest.raises(ProjectConfigError, match="Base marker count"):
        write_project_config(invalid, completed)


def test_missing_image_marker_plan_keeps_unknown_analysis_count_explicit():
    from fpvs_studio.core.marker_handoff import project_cohort_run_markers

    run = {
        "code_map": [{"code": 11, "label": "condition_start"}, {"code": 31, "label": "base_onset"}],
        "planned_event_count": 30,
        "attempted_markers": [[0, 0, 11, "condition_start", 0, "sent"],
                              [1, 10, 31, "base_onset", 0.167, "error"]],
        "sent_events": 1,
        "error_events": 1,
    }
    project_cohort_run_markers(run)
    assert "planned_event_count" not in run
    assert run["image_marker_evidence"]["planned_event_count"] == 30
    assert run["image_marker_evidence"]["error_events"] == 1
    assert run["attempted_markers"] == [[0, 0, 11, "condition_start", 0, "sent"]]
