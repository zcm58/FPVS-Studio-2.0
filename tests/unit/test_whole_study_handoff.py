import csv
import json
import sqlite3
from contextlib import closing
from pathlib import Path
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
from fpvs_studio.core.study_lifecycle import get_study, set_collection_complete
from fpvs_studio.data_sharing.storage import save_settings
from fpvs_studio.runtime.run_worker import RuntimeWorker
from fpvs_studio.runtime.study_handoff import (
    build_study_handoff,
    capture_study_run,
    export_study_handoff,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "studio_handoff"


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
    changed = json.loads(original)
    changed["compiled_runs"][0]["planned_markers"][0][1] = 199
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
    changed = json.loads(original)
    changed["compiled_runs"][0]["display"]["refresh_hz"] = 75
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
    evidence.participant_number = "unrelated"
    write_json_file(folder / f"{key}.acquisition-v1.json", evidence)
    with pytest.raises(ValueError, match="conflicts"):
        build_study_handoff(root)


def test_manual_visit_version_is_a_reversible_annotation_with_audit_history(tmp_path):
    from fpvs_studio.core.study_lifecycle import database_path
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
