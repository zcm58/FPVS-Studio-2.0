"""Shared writer fixtures and strict, app-version-independent interchange."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from tests.unit.studio_handoff_fixtures import build_handoff_fixtures, legacy_config_payload

from fpvs_studio import __version__
from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.project_config import (
    ProjectConfigError,
    ProjectConfigFile,
    create_project_from_config,
    export_project_config,
    read_project_config,
    write_project_config,
)
from fpvs_studio.core.serialization import load_project_file

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "studio_handoff"


@pytest.mark.parametrize("second_name", ["Faces", " Faces "])
def test_setup_export_rejects_conditions_that_share_an_event_map_name(
    multi_condition_project, second_name,
):
    project = multi_condition_project
    project.conditions[0].name = "Faces"
    project.conditions[1].name = second_name
    project.conditions[1].trigger_code = 128
    before = project.model_dump()
    with pytest.raises(ProjectConfigError, match="Two conditions use the name 'Faces'"):
        export_project_config(project, None)
    assert project.model_dump() == before


@pytest.mark.parametrize("field", ["global_order_index", "block_index", "index_within_block"])
def test_completed_order_fields_must_match_the_recorded_block(field):
    payload = json.loads((FIXTURES / "v2-completed-biosemi.fpvsconfig").read_text(encoding="utf-8"))
    payload["completed_session"]["ordered_runs"][0][field] = 1
    with pytest.raises(ValidationError, match="Completed block order"):
        ProjectConfigFile.model_validate(payload)


@pytest.mark.parametrize("field", [
    "global_order_index", "block_index", "index_within_block", "participant_session_number",
    "random_seed", "session_seed", "empty_block",
])
def test_completed_identity_cannot_be_repaired_by_coercion(field):
    payload = json.loads((FIXTURES / "v2-completed-biosemi.fpvsconfig").read_bytes())
    completed = payload["completed_session"]
    run = completed["ordered_runs"][0]
    if field == "participant_session_number":
        completed[field] = 1
        completed["acquisition_evidence"][field] = True
    elif field == "empty_block":
        completed["block_orders"].append([])
    elif field == "session_seed":
        completed[field] = str(completed[field])
    elif field == "random_seed":
        run[field] = str(run[field])
    else:
        run[field] = False
    with pytest.raises(ValidationError):
        ProjectConfigFile.model_validate(payload)


@pytest.mark.parametrize("field", [
    "stimulus_order_seed", "fixation_count_seed", "fixation_onset_seed",
    "condition_presentation_index",
])
def test_completed_schedule_seeds_must_still_identify_the_recorded_presentation(field):
    payload = json.loads((FIXTURES / "v2-completed-biosemi.fpvsconfig").read_bytes())
    run = payload["completed_session"]["ordered_runs"][0]
    run["randomization"][field] += 1
    if field == "stimulus_order_seed":
        run["random_seed"] += 1
    with pytest.raises(ValidationError, match="schedule seeds"):
        ProjectConfigFile.model_validate(payload)


@pytest.mark.parametrize("second", [1, 2, 3, 4])
def test_completed_continuation_has_consecutive_occurrences(second):
    from fpvs_studio.core.project_config_models import ProjectConfigCompletedSession

    payload = json.loads((FIXTURES / "v2-completed-biosemi.fpvsconfig").read_bytes())
    completed = payload["completed_session"]
    completed.update(session_id="continuation-example", acquisition_evidence=None,
                     ordering_policy="randomized_blocks")
    run = completed["ordered_runs"][0]
    # Studio v1 seeds for the original second and third presentations of "words".
    run["random_seed"] = 527888552
    run["randomization"].update(
        condition_presentation_index=2, stimulus_order_seed=run["random_seed"],
        fixation_count_seed=2048369176, fixation_onset_seed=626815072,
    )
    completed["block_orders"].append([run["condition_id"]])
    completed["ordered_runs"].append({
        **run, "run_id": "next", "block_index": 1, "global_order_index": 1,
        "random_seed": 2020306021,
        "randomization": {**run["randomization"], "condition_presentation_index": second,
                          "stimulus_order_seed": 2020306021, "fixation_count_seed": 750786344,
                          "fixation_onset_seed": 717488804},
    })
    if second == 3:
        ProjectConfigCompletedSession.model_validate(completed)
    else:
        with pytest.raises(ValidationError, match="presentation"):
            ProjectConfigCompletedSession.model_validate(completed)


@pytest.mark.parametrize("shift", [-1, 0, 1])
def test_session_trigger_numbers_continue_across_complete_logs(shift):
    config = read_project_config(FIXTURES / "v2-completed-biosemi.fpvsconfig")
    evidence = config.completed_session.acquisition_evidence
    first, = evidence.runs
    for event in first.attempted_events:
        event.trigger_index += 11
    second = first.model_copy(deep=True, update={"run_id": "next"})
    for event in second.attempted_events:
        event.trigger_index += len(first.attempted_events) + shift
    evidence.runs.append(second)
    if shift:
        with pytest.raises(ValueError, match="next"):
            evidence.check_trigger_transport()
    else:
        evidence.check_trigger_transport()
    # An older summary without attempts cannot establish the next sender index.
    evidence.runs.insert(1, first.model_copy(update={"run_id": "historical", "attempted_events": [],
                                                     "code_map": [], "planned_event_count": 0}))
    evidence.check_trigger_transport()


@pytest.mark.parametrize("fault", [
    "zero", "out of range", "changed frame", "wrong code",
    "changed label", "failed send", "missing attempt", "missing index",
    "bad restart", "duplicate id", "empty boundaries", "no UTC", "wrong UTC",
    "repeated map entry", "wrong map", "incomplete map", "empty map",
    "missing log", "backwards time", "duplicate frame", "false start", "false oddball",
    "false lead", "late start", "false role", "shortened plan",
    "shifted oddball", "changed cadence", "extra frame", "wrong refresh", "partial cycle",
])
def test_completed_receipt_cannot_replace_a_valid_handoff(tmp_path, fault):
    path = tmp_path / "shared.fpvsconfig"
    original = (FIXTURES / "v2-completed-biosemi.fpvsconfig").read_bytes()
    path.write_bytes(original)
    config = read_project_config(path)
    completed = config.completed_session
    evidence = completed.acquisition_evidence
    run = evidence.runs[0]
    attempts = run.attempted_events
    if fault == "zero":
        run.completed_frames = 0
    elif fault == "out of range":
        run.completed_frames = attempts[-1].frame_index
    elif fault == "changed frame":
        attempts[-1].frame_index += 1
    elif fault == "shifted oddball":
        attempts[1].frame_index += 1
        completed.ordered_runs[0].trigger_events[1].frame_index += 1
    elif fault == "changed cadence":
        config.protocol.oddball_every_n += 1
    elif fault == "extra frame":
        run.completed_frames = 7301  # 146 cycles of 50 frames plus one.
    elif fault == "wrong refresh":
        completed.refresh_hz *= 2
    elif fault == "partial cycle":
        config.conditions[0].stream_duration_seconds = 7299 / completed.refresh_hz
    elif fault == "wrong code":
        attempts[0].code = 19
    elif fault == "changed label":
        attempts[-1].label = "wrong"
    elif fault == "failed send":
        attempts[1].status = "error"
    elif fault == "missing attempt":
        attempts.pop()
    elif fault == "shortened plan":
        attempts.pop()
        completed.ordered_runs[0].trigger_events.pop()
        run.planned_event_count -= 1
    elif fault == "missing index":
        attempts[-1].trigger_index += 1
    elif fault == "empty boundaries":
        evidence.session_markers = []
    elif fault in {"bad restart", "no UTC", "wrong UTC"}:
        from datetime import timedelta, timezone

        from fpvs_studio.core.execution import SessionMarker

        identity = "continuation-" if fault == "bad restart" else (
            f"continuation-{'1' * 32}-{'2' * 32}"
        )
        completed.session_id = evidence.session_id = identity
        timestamp = evidence.created_at_utc
        if fault == "no UTC":
            timestamp = timestamp.replace(tzinfo=None)
        elif fault == "wrong UTC":
            timestamp = timestamp.replace(tzinfo=timezone(timedelta(hours=3)))
        evidence.session_markers = [SessionMarker(
            code=59, label="linked_restart", backend_name=evidence.recording.effective_backend,
            attempted_at_utc=timestamp, status="sent",
        )]
    elif fault == "repeated map entry":
        run.code_map.append(run.code_map[0])
    elif fault == "wrong map":
        run.code_map[0].code = 119
    elif fault == "incomplete map":
        run.code_map.pop()
    elif fault == "empty map":
        run.code_map.clear()
    elif fault == "missing log":
        attempts.clear()
        run.planned_event_count = 0
    elif fault == "backwards time":
        attempts[-2].time_s = None
        attempts[-1].time_s = 0.1
    elif fault == "duplicate frame":
        planned = completed.ordered_runs[0].trigger_events
        attempts[2].frame_index = planned[2].frame_index = planned[1].frame_index
    elif fault == "false lead":
        attempts[0].frame_index = completed.ordered_runs[0].trigger_events[0].frame_index = -1
    elif fault == "late start":
        attempts[0].frame_index = completed.ordered_runs[0].trigger_events[0].frame_index = 1
    elif fault == "false role":
        attempts[0].label = run.code_map[0].label = "wrong"
        completed.ordered_runs[0].trigger_events[0].label = "wrong"
    elif fault in {"false start", "false oddball"}:
        # Agreement between schedule, map and sender cannot override the authored setup.
        planned = completed.ordered_runs[0].trigger_events
        slot = 0 if fault == "false start" else 1
        run.code_map[slot].code = 119
        for intended, observed in zip(planned, attempts, strict=True):
            if intended.label == planned[slot].label:
                intended.code = observed.code = 119
    else:
        config.conditions.insert(0, config.conditions[0].model_copy(update={
            "name": "Different", "trigger_code": 19, "order_index": 1,
        }))
        config.toolbox.event_map["Different"] = 19
    with pytest.raises(ProjectConfigError):
        write_project_config(path, config)
    assert path.read_bytes() == original


@pytest.mark.parametrize("value", [True, "7200", 7200.0])
def test_reader_does_not_coerce_recorded_frame_counts(tmp_path, value):
    data = json.loads((FIXTURES / "v2-completed-biosemi.fpvsconfig").read_bytes())
    data["completed_session"]["acquisition_evidence"]["runs"][0]["completed_frames"] = value
    path = tmp_path / "bad-frames.fpvsconfig"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ProjectConfigError, match="completed_frames"):
        read_project_config(path)


@pytest.mark.parametrize("field,value", [
    ("trigger_index", False), ("frame_index", "0"), ("time_s", False),
    ("planned_event_count", "145"), ("planned_frame", 0.0),
])
def test_reader_refuses_ambiguous_marker_types(field, value):
    data = json.loads((FIXTURES / "v2-completed-biosemi.fpvsconfig").read_bytes())
    session = data["completed_session"]
    run = session["acquisition_evidence"]["runs"][0]
    if field == "planned_frame":
        session["ordered_runs"][0]["trigger_events"][0]["frame_index"] = value
    elif field == "planned_event_count":
        run[field] = str(run[field])
    else:
        run["attempted_events"][0][field] = value
    with pytest.raises(ValidationError):
        ProjectConfigFile.model_validate(data)


def test_completed_marker_log_allows_unmeasured_and_equal_callback_times():
    data = json.loads((FIXTURES / "v2-completed-biosemi.fpvsconfig").read_bytes())
    run = data["completed_session"]["acquisition_evidence"]["runs"][0]
    attempts = run["attempted_events"]
    attempts[1]["time_s"] = None
    attempts[2]["time_s"] = attempts[0]["time_s"]
    for event in attempts:
        event["trigger_index"] += 37
    ProjectConfigFile.model_validate(data)


def test_reader_refuses_repeated_json_marker_field_before_either_value_can_win(tmp_path):
    portable = (FIXTURES / "v2-setup.fpvsconfig").read_text(encoding="utf-8")
    conflicting = portable.replace(
        '"trigger_code": 1,', '"trigger_code": 128, "trigger_code": 1,', 1,
    )
    assert conflicting != portable
    path = tmp_path / "conflicting.fpvsconfig"
    path.write_text(conflicting, encoding="utf-8")
    with pytest.raises(ProjectConfigError, match="Duplicate JSON field.*trigger_code"):
        read_project_config(path)
    assert path.read_text(encoding="utf-8") == conflicting


def test_real_producer_matches_portable_consumer_fixtures(tmp_path):
    fixtures = build_handoff_fixtures(tmp_path)
    assert set(fixtures) == {path.name for path in FIXTURES.glob("*.fpvsconfig")}
    for name, config in fixtures.items():
        assert config.producer.version == __version__
        path = tmp_path / name
        write_project_config(path, config)
        actual = json.loads(path.read_text(encoding="utf-8"))
        expected = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        # App releases are provenance, not a new interchange generation.
        expected["producer"]["version"] = __version__
        if "completed_session" in expected:
            expected["completed_session"]["acquisition_evidence"]["studio_version"] = __version__
        assert actual == expected
        assert actual["format_version"] == 2
        assert "schema_version" not in actual
        assert read_project_config(path) == config


def test_completed_6002hz_handoff_preserves_requested_protocol_and_frame_schedule(tmp_path):
    config = read_project_config(FIXTURES / "v2-completed-unicorn-60-02.fpvsconfig")
    assert config.display.preferred_refresh_hz == 60.02
    assert (config.protocol.base_hz, config.protocol.oddball_every_n) == (6.0, 5)
    completed = config.completed_session
    assert completed is not None
    assert completed.refresh_hz == 60.02
    completed_run, = completed.ordered_runs
    start, *oddballs = completed_run.trigger_events
    assert (start.frame_index, start.code, start.label) == (0, 1, "condition_start")
    assert [event.frame_index for event in oddballs] == list(range(40, 7200, 50))
    assert {(event.code, event.label) for event in oddballs} == {(55, "oddball_onset")}

    evidence = completed.acquisition_evidence
    assert evidence is not None
    acquisition_run, = evidence.runs
    assert acquisition_run.completed_frames == 7200
    assert acquisition_run.planned_event_count == len(acquisition_run.attempted_events) == 145
    assert [event.time_s for event in acquisition_run.attempted_events[1:]] == pytest.approx(
        [frame / 60.02 for frame in range(40, 7200, 50)], rel=0, abs=1e-12,
    )

    scaffold = create_project_from_config(tmp_path, config)
    restored = load_project_file(scaffold.project_root / "project.json")
    restored_refresh = restored.settings.display.preferred_refresh_hz
    assert restored_refresh == 60.02
    assert restored.settings.protocol.base_hz == 6.0
    assert restored.settings.protocol.oddball_hz == 1.2
    plan = compile_session_plan(
        restored, project_root=scaffold.project_root, refresh_hz=restored_refresh,
    )
    entry, = plan.ordered_entries()
    assert plan.refresh_hz == 60.02
    assert entry.run_spec.display.total_frames == 7200
    assert entry.run_spec.display.frames_per_stimulus == 10
    assert entry.run_spec.condition.oddball_hz == 1.2
    assert [(trigger.frame_index, trigger.code) for trigger in entry.run_spec.trigger_events] == [
        (trigger.frame_index, trigger.code) for trigger in completed_run.trigger_events
    ]


@pytest.mark.parametrize("version", [f"1.{minor}.0" for minor in range(16)])
def test_all_historical_envelopes_normalize_without_rewriting_sources(
    sample_project, tmp_path, version,
):
    config = export_project_config(sample_project, None)
    payload = legacy_config_payload(config, version)
    path = tmp_path / "historical.fpvsconfig"
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = path.read_bytes()
    imported = read_project_config(path)
    assert (imported.format, imported.format_version, imported.kind) == (
        "fpvs-handoff", 2, "setup",
    )
    assert imported.conditions == config.conditions
    assert imported.protocol == config.protocol
    assert imported.producer == config.producer
    assert path.read_bytes() == before
    assert payload["schema_version"] == version
    assert "format_version" not in payload
    new_path = tmp_path / "current.fpvsconfig"
    write_project_config(new_path, imported)
    written = json.loads(new_path.read_text(encoding="utf-8"))
    assert written["format_version"] == 2
    assert "schema_version" not in written


@pytest.mark.parametrize("producer", [None, {}, {"application": "FPVS Studio"}])
def test_missing_legacy_provenance_remains_unknown(sample_project, producer):
    payload = legacy_config_payload(export_project_config(sample_project, None), "1.2.0")
    if producer is None:
        del payload["producer"]
    else:
        payload["producer"] = producer
    config = ProjectConfigFile.model_validate(payload)
    assert config.producer.version == "unknown"
    assert config.producer.exported_at is None


def test_legacy_nested_handoff_revision_is_not_written_again(sample_project, tmp_path):
    payload = legacy_config_payload(export_project_config(sample_project, None), "1.2.0")
    payload["toolbox"]["handoff_schema_version"] = "1.0"
    config = ProjectConfigFile.model_validate(payload)
    path = tmp_path / "current.fpvsconfig"
    write_project_config(path, config)
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["format_version"] == 2
    assert "handoff_schema_version" not in written["toolbox"]


@pytest.mark.parametrize("missing", ["format", "format_version", "kind", "protocol", "producer"])
def test_current_handoffs_require_explicit_contract_fields(sample_project, missing):
    payload = export_project_config(sample_project, None).model_dump(mode="json")
    del payload[missing]
    with pytest.raises(ValidationError, match=missing):
        ProjectConfigFile.model_validate(payload)


@pytest.mark.parametrize("revision", [1, 3, True, 2.0, "2", None])
def test_current_handoffs_reject_unsupported_or_coerced_revision(sample_project, revision):
    payload = export_project_config(sample_project, None).model_dump(mode="json")
    payload["format_version"] = revision
    with pytest.raises(ValidationError, match="format revision"):
        ProjectConfigFile.model_validate(payload)


@pytest.mark.parametrize("scope", ["root", "protocol", "condition"])
def test_unknown_scientific_fields_fail_closed(sample_project, scope):
    payload = export_project_config(sample_project, None).model_dump(mode="json")
    target = {"root": payload, "protocol": payload["protocol"],
              "condition": payload["conditions"][0]}[scope]
    target["unknown_timing_policy"] = "future"
    with pytest.raises(ValidationError, match="unknown_timing_policy"):
        ProjectConfigFile.model_validate(payload)


def test_descriptive_metadata_and_future_app_version_roundtrip(sample_project, tmp_path):
    config = export_project_config(sample_project, None)
    config.producer.version = "999.0.0"
    config.metadata = {"lab": {"label": "Example", "notes": ["descriptive", None]}}
    path = tmp_path / "future-app.fpvsconfig"
    write_project_config(path, config)
    assert read_project_config(path) == config


def test_current_and_legacy_envelopes_cannot_be_mixed(sample_project):
    payload = export_project_config(sample_project, None).model_dump(mode="json")
    payload["schema_version"] = "1.2.0"
    with pytest.raises(ValidationError, match="cannot mix"):
        ProjectConfigFile.model_validate(payload)


def test_kind_must_describe_completion_content(sample_project):
    payload = export_project_config(sample_project, None).model_dump(mode="json")
    payload["kind"] = "completed_session"
    with pytest.raises(ValidationError, match="kind must"):
        ProjectConfigFile.model_validate(payload)


def test_unvalidated_model_copy_cannot_write_or_import_future_revision(sample_project, tmp_path):
    config = export_project_config(sample_project, None).model_copy(update={"format_version": 3})
    path = tmp_path / "export" / "future.fpvsconfig"
    project_root = tmp_path / "projects"
    with pytest.raises(ProjectConfigError, match="format revision"):
        write_project_config(path, config)
    with pytest.raises(ProjectConfigError, match="format revision"):
        create_project_from_config(project_root, config)
    assert not path.parent.exists()
    assert not project_root.exists()
