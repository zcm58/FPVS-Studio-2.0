"""Project `.fpvsconfig` import/export tests."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from tests.unit.studio_handoff_fixtures import legacy_config_payload

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.enums import (
    DutyCycleMode,
    ImageGeometryMode,
    PresentationUnit,
    RunMode,
    StimulusModality,
    StimulusTransform,
    StimulusVariant,
    TextHeightMode,
)
from fpvs_studio.core.execution import (
    AcquisitionEvidence,
    AcquisitionRunEvidence,
    RecordingSnapshot,
    SessionExecutionSummary,
)
from fpvs_studio.core.models import (
    ImageGeometrySettings,
    ImageResolution,
    ProjectRecordingSettings,
    StimulusPresentationOverride,
    TextHeightScheduleSettings,
)
from fpvs_studio.core.project_config import (
    ProjectConfigError,
    completed_toolbox_config,
    create_project_from_config,
    export_project_config,
    find_latest_completed_session_dir,
    find_latest_completed_toolbox_config,
    project_config_filename,
    read_project_config,
    write_project_config,
)
from fpvs_studio.core.recording_hardware import (
    acquisition_profile_for_recording,
    recording_hardware_definitions,
)
from fpvs_studio.core.serialization import load_project_file, save_project_file, write_json_file
from fpvs_studio.core.task_assets import copy_task_asset
from fpvs_studio.core.task_models import TaskBinding, TaskModule
from fpvs_studio.preprocessing.models import (
    DerivedImageRecord,
    SourceImageRecord,
    StimulusAssetRecord,
    StimulusManifest,
    StimulusSetManifest,
)


@pytest.mark.parametrize("section, field", [
    ("protocol", "base_hz"), ("protocol", "oddball_every_n"), ("display", "preferred_refresh_hz"),
    ("conditions", "base_hz"), ("conditions", "stream_duration_seconds"),
    ("conditions", "sequence_count"), ("conditions", "oddball_cycle_repeats_per_sequence"),
    ("condition_defaults", "sequence_count"),
    ("condition_defaults", "oddball_cycle_repeats_per_sequence"),
    ("condition_defaults", "stream_duration_seconds"),
])
@pytest.mark.parametrize("bad", [True, "1", float("inf")])
def test_authoring_and_handoff_reject_invalid_timing_numbers(sample_project, section, field, bad):
    config = export_project_config(sample_project, project_root=None)
    config.condition_defaults = sample_project.settings.condition_defaults
    for model in (sample_project, config):
        payload = model.model_dump(mode="json")
        if section == "conditions":
            payload[section][0][field] = bad
        else:
            payload.get("settings", payload)[section][field] = bad
        with pytest.raises(ValueError, match=field):
            type(model).model_validate(payload)


def test_setup_config_exports_project_conditions_and_toolbox_event_map(sample_project) -> None:
    sample_project.conditions[0].trigger_code = 7
    sample_project.settings.triggers.oddball_trigger_code = 88
    sample_project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    sample_project.settings.session.show_condition_title_on_screen = False
    sample_project.settings.display.stimulus_width_degrees = 10.0
    sample_project.settings.protocol.oddball_every_n = 6

    config = export_project_config(sample_project, project_root=None)

    assert config.project.name == "Sample Project"
    assert config.conditions[0].name == "Faces"
    assert config.conditions[0].trigger_code == 7
    assert config.toolbox.event_map == {"Faces": 7}
    assert config.toolbox.oddball_trigger_code == 88
    assert config.triggers.oddball_trigger_code == 88
    assert config.triggers.allow_nonstandard_oddball_trigger_code is True
    assert config.session.show_condition_title_on_screen is False
    assert config.display.stimulus_width_degrees == 10.0
    assert config.protocol.base_hz == 6.0
    assert config.protocol.oddball_every_n == 6
    assert config.display.stimulus_width_cm > 0
    assert config.display.stimulus_width_px > 0
    assert config.completed_session is None


@pytest.mark.parametrize("backend,profile_id,montage", [
    ("serial", "biosemi_active_two_64", "biosemi64"),
    ("unicorn_udp", "unicorn_hybrid_black", "unicorn8"),
])
def test_setup_handoff_declares_selected_hardware_without_changing_schema(
    sample_project, tmp_path, backend, profile_id, montage,
):
    sample_project.settings.recording = ProjectRecordingSettings(recording_backend=backend)
    config = export_project_config(sample_project, project_root=None)
    assert config.format_version == 2
    assert config.toolbox.handoff_schema_version is None
    profile = config.toolbox.acquisition_profile
    assert profile.id == profile_id and profile.montage_id == montage
    assert profile.version == profile.montage_version == profile.event_decoder_version == "1.0"
    if backend == "unicorn_udp":
        assert list(profile.source_to_canonical.values()) == [
            "Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8",
        ]
        assert profile.label_mapping_evidence.status == "declared"
    path = tmp_path / "selected.fpvsconfig"
    write_project_config(path, config)
    written_profile = json.loads(path.read_text(encoding="utf-8"))["toolbox"]["acquisition_profile"]
    assert ("source_to_canonical" in written_profile) == (backend == "unicorn_udp")
    assert read_project_config(path).toolbox == config.toolbox
    legacy = config.model_dump(mode="json")
    legacy["toolbox"] = {key: legacy["toolbox"][key] for key in (
        "project_title", "event_map", "oddball_trigger_code",
    )}
    path.write_text(json.dumps(legacy), encoding="utf-8")
    assert read_project_config(path).toolbox.acquisition_profile is None


def test_hardware_registry_does_not_allow_mapping_mutation_or_unknown_choices():
    selected = acquisition_profile_for_recording("unicorn_udp")
    selected.source_to_canonical["EEG 1"] = "Incorrect"
    assert acquisition_profile_for_recording("unicorn_udp").source_to_canonical["EEG 1"] == "Fz"
    with pytest.raises(ValueError, match="Unsupported recording hardware"):
        acquisition_profile_for_recording("unknown")


@pytest.mark.parametrize("backend,label", [
    ("biosemi_active_three", "BioSemi ActiveThree"),
    ("brainproducts_triggerbox", "Brain Products / BrainVision (TriggerBox/Plus)"),
    ("brainproducts_parallel", "Brain Products / BrainVision (Parallel port)"),
])
def test_new_hardware_declares_selection_without_inventing_toolbox_profile(backend, label):
    definition = next(
        item for item in recording_hardware_definitions() if item.recording_backend == backend
    )
    assert definition.label == label
    assert definition.acquisition_profile is None
    assert acquisition_profile_for_recording(backend) is None


@pytest.mark.parametrize("backend,montage", [
    ("egi_din", None),
    ("ant_mylab_ttl", None),
    ("biosemi_active_three", None),
    ("brainproducts_triggerbox", None),
    ("brainproducts_parallel", None),
    ("biosemi_active_three", "biosemi128"),
    ("brainproducts_triggerbox", "brainproducts_acticap_gacs_64"),
    ("brainproducts_parallel", "brainproducts_acticap_gacs_128"),
])
def test_unprofiled_completed_handoff_requires_exact_selected_hardware(
    sample_project, sample_project_root, tmp_path, backend, montage,
):
    sample_project.settings.recording = ProjectRecordingSettings(
        recording_backend=backend, electrode_montage=montage,
        egi_parallel_address=0xD010 if backend == "egi_din" else None,
        egi_pulse_width_ms=7 if backend == "egi_din" else None,
        ant_parallel_address=0xD010 if backend == "ant_mylab_ttl" else None,
        ant_pulse_width_ms=7 if backend == "ant_mylab_ttl" else None,
        ant_sampling_rate_hz=512 if backend == "ant_mylab_ttl" else None,
    )
    config = export_project_config(sample_project, sample_project_root)
    plan = compile_session_plan(
        sample_project, project_root=sample_project_root, refresh_hz=60.0, random_seed=12,
    )
    wired = backend in ("egi_din", "ant_mylab_ttl")
    snapshot = RecordingSnapshot(
        selected_backend=backend, electrode_montage=montage,
        effective_backend="serial" if backend == "biosemi_active_three" else backend,
        selection_source="project_settings",
        receiver_validation="pending" if wired else "not_applicable",
        parallel_port_address=0xD010 if wired else None,
        trigger_pulse_width_ms=7 if wired else None,
        ant_sampling_rate_hz=512 if backend == "ant_mylab_ttl" else None,
    )
    evidence = AcquisitionEvidence(
        studio_version="test", execution_id="synthetic-execution",
        project_id=plan.project_id, participant_number="007", session_id=plan.session_id,
        recording=snapshot, state="completed", created_at_utc=datetime.now(timezone.utc),
        updated_at_utc=datetime.now(timezone.utc),
        runs=[
            AcquisitionRunEvidence(
                run_id=entry.run_id, condition_id=entry.condition_id,
                condition_name=entry.condition_name, planned_event_count=0, state="completed",
            )
            for entry in plan.ordered_entries()
        ],
    )
    completed = completed_toolbox_config(config, sample_project_root, plan, evidence)
    path = tmp_path / "completed.fpvsconfig"
    write_project_config(path, completed)
    loaded = read_project_config(path)
    assert loaded.toolbox.acquisition_profile is None
    assert loaded.completed_session.acquisition_evidence.recording.selected_backend == backend
    assert loaded.completed_session.acquisition_evidence.recording.electrode_montage == montage
    if wired:
        assert loaded.completed_session.acquisition_evidence.recording == snapshot
    assert loaded.recording.electrode_montage == montage
    imported = create_project_from_config(tmp_path / "imported", loaded)
    reopened = load_project_file(imported.project_root / "project.json")
    assert reopened.settings.recording == sample_project.settings.recording

    if montage is not None:
        payload = json.loads(path.read_text(encoding="utf-8"))
        as_run = payload["completed_session"]["acquisition_evidence"]["recording"]
        as_run["electrode_montage"] = "recorded"
        path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ProjectConfigError, match="montage or recorder differs"):
            read_project_config(path)

    evidence.recording.selected_backend = (
        "brainproducts_triggerbox" if backend == "biosemi_active_three" else "biosemi_active_three"
    )
    with pytest.raises(ProjectConfigError, match="hardware does not match"):
        completed_toolbox_config(config, sample_project_root, plan, evidence)


def test_launch_rejects_montage_mismatch_before_writing_evidence(sample_project, tmp_path):
    from fpvs_studio.runtime.acquisition_evidence import AcquisitionEvidenceRecorder

    sample_project.settings.recording = ProjectRecordingSettings(
        recording_backend="biosemi_active_three", electrode_montage="biosemi128",
    )
    setup = export_project_config(sample_project, None)
    with pytest.raises(ProjectConfigError, match="hardware selection does not match"):
        AcquisitionEvidenceRecorder(
            tmp_path, [], project_id=sample_project.meta.project_id, participant_number="007",
            runtime_options={
                "recording_backend": "biosemi_active_three", "electrode_montage": "recorded",
                "toolbox_handoff_config": setup.model_dump(mode="json"),
            },
        )
    assert not (tmp_path / "logs" / "acquisition").exists()


def test_handoff_rejects_stale_protocol_before_capture_and_when_finalizing(
    sample_project, sample_project_root, captured_completed_config, tmp_path,
):
    from fpvs_studio.runtime.acquisition_evidence import AcquisitionEvidenceRecorder

    config = captured_completed_config
    plan = compile_session_plan(
        sample_project, project_root=sample_project_root, refresh_hz=60, random_seed=12,
    )
    evidence = config.completed_session.acquisition_evidence
    setup = config.model_copy(update={"kind": "setup", "completed_session": None})
    setup.protocol.base_hz = 7.5
    with pytest.raises(ProjectConfigError, match="recorded session"):
        AcquisitionEvidenceRecorder(
            tmp_path, [entry.run_spec for entry in plan.ordered_entries()],
            project_id=plan.project_id, participant_number="007",
            runtime_options={
                "recording_backend": "unicorn_udp", "unicorn_udp_port": 4567,
                "toolbox_handoff_config": setup.model_dump(mode="json"),
            },
        )
    assert not (tmp_path / "logs" / "acquisition").exists()
    with pytest.raises(ProjectConfigError, match="recorded session"):
        completed_toolbox_config(setup, sample_project_root, plan, evidence)


@pytest.fixture
def captured_completed_config(sample_project, sample_project_root):
    save_project_file(sample_project, sample_project_root / "project.json")
    recording_project = sample_project.model_copy(deep=True)
    recording_project.settings.recording = ProjectRecordingSettings(
        recording_backend="unicorn_udp", unicorn_udp_port=4567,
        egi_parallel_address=0xD010, egi_pulse_width_ms=7,
        ant_parallel_address=0xD020, ant_pulse_width_ms=9, ant_sampling_rate_hz=512,
    )
    config = export_project_config(recording_project, sample_project_root)
    plan = compile_session_plan(
        sample_project, project_root=sample_project_root, refresh_hz=60.0, random_seed=12,
    )
    profile = acquisition_profile_for_recording("unicorn_udp")
    snapshot = RecordingSnapshot(
        selected_backend="unicorn_udp", effective_backend="unicorn_udp",
        acquisition_profile=profile, selection_source="local_settings", udp_port=4567,
        receiver_validation="pending",
    )
    now = datetime.now(timezone.utc)
    evidence = AcquisitionEvidence(
        studio_version="test", execution_id="captured-execution",
        project_id=plan.project_id, participant_number="007", session_id=plan.session_id,
        recording=snapshot, acquisition_profile=profile, state="completed",
        created_at_utc=now, updated_at_utc=now,
        runs=[
            AcquisitionRunEvidence(
                run_id=entry.run_id, condition_id=entry.condition_id,
                condition_name=entry.condition_name, planned_event_count=0, state="completed",
            )
            for entry in plan.ordered_entries()
        ],
    )
    return completed_toolbox_config(config, sample_project_root, plan, evidence)


@pytest.mark.parametrize("failure", [
    "run condition", "wrong output", "pilot", "other recorder", "wrong logged backend",
    "empty execution", "nonfinite rate",
])
def test_completed_file_checks_recording_and_run_identity_without_a_cap(
    captured_completed_config, tmp_path, failure,
):
    payload = captured_completed_config.model_dump(mode="json", exclude_none=True)
    completed = payload["completed_session"]
    evidence = completed["acquisition_evidence"]
    if failure == "run condition":
        evidence["runs"][0]["condition_name"] = "Different condition"
    elif failure == "wrong output":
        evidence["recording"]["effective_backend"] = "serial"
    elif failure == "pilot":
        evidence["recording"]["effective_backend"] = "null"
    elif failure == "empty execution":
        evidence["execution_id"] = completed["execution_id"] = " "
    elif failure == "nonfinite rate":
        completed["refresh_hz"] = "Infinity"
    elif failure == "wrong logged backend":
        evidence["runs"][0]["attempted_events"] = [{
            "trigger_index": 0, "frame_index": 0, "code": 1,
            "label": "condition_start", "backend_name": "serial", "status": "sent",
        }]
    else:
        payload["recording"]["recording_backend"] = "brainproducts_triggerbox"
        payload["recording"].pop("acquisition_profile", None)
    path = tmp_path / "copied.fpvsconfig"
    before = json.dumps(payload).encode()
    path.write_bytes(before)
    with pytest.raises(ProjectConfigError):
        read_project_config(path)
    assert path.read_bytes() == before


def test_windows_text_encoding_preserves_handoff_and_reports_invalid_bytes(
    captured_completed_config, tmp_path,
):
    path = tmp_path / "shared.fpvsconfig"
    original = captured_completed_config.model_dump_json(exclude_none=True).encode("utf-8-sig")
    path.write_bytes(original)
    assert read_project_config(path).project == captured_completed_config.project
    assert path.read_bytes() == original
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ProjectConfigError, match="not valid JSON"):
        read_project_config(path)


def test_latest_completed_toolbox_config_keeps_captured_hardware_and_source_files(
    captured_completed_config, sample_project, sample_project_root,
):
    path = sample_project_root / "logs/acquisition/captured-execution-completed.fpvsconfig"
    write_project_config(path, captured_completed_config)
    before = path.read_bytes()
    assert not {"egi_parallel_address", "egi_pulse_width_ms", "ant_parallel_address",
                "ant_pulse_width_ms", "ant_sampling_rate_hz"}.intersection(
        json.loads(before)["recording"],
    )
    project_before = (sample_project_root / "project.json").read_bytes()

    config = find_latest_completed_toolbox_config(sample_project_root)

    assert config == captured_completed_config
    assert config.recording.recording_backend == "unicorn_udp"
    assert config.recording.unicorn_udp_port == 4567
    assert config.completed_session.acquisition_evidence.recording.selection_source == (
        "local_settings"
    )
    assert sample_project.settings.recording is None
    assert path.read_bytes() == before
    assert (sample_project_root / "project.json").read_bytes() == project_before
    assert export_project_config(sample_project, sample_project_root).recording is None
    assert not (sample_project_root / "runs").exists()


def test_latest_completed_toolbox_config_refuses_unorderable_receipt(
    captured_completed_config, sample_project_root,
):
    root = sample_project_root / "logs/acquisition"
    path = root / "a-newest-completed.fpvsconfig"
    write_project_config(path, captured_completed_config)
    older = root / "z-older-completed.fpvsconfig"
    older.write_text("invalid older config", encoding="utf-8")
    (root / "not-a-completed-snapshot.fpvsconfig").write_text("ignore", encoding="utf-8")
    os.utime(older, ns=(1_000_000, 1_000_000))
    os.utime(path, ns=(2_000_000, 2_000_000))

    with pytest.raises(ProjectConfigError, match="not valid JSON"):
        find_latest_completed_toolbox_config(sample_project_root)


def test_latest_completed_toolbox_config_uses_recorded_completion_and_refuses_ties(
    captured_completed_config, sample_project_root,
):
    root = sample_project_root / "logs/acquisition"
    older = root / "a-completed.fpvsconfig"
    write_project_config(older, captured_completed_config)
    newer = captured_completed_config.model_copy(deep=True)
    newer.project.name = "Selected captured snapshot"
    newer.completed_session.execution_id = "another-execution"
    evidence = newer.completed_session.acquisition_evidence
    evidence.execution_id = newer.completed_session.execution_id
    path = root / "z-completed.fpvsconfig"
    write_project_config(path, newer)
    with pytest.raises(ProjectConfigError, match="same completion time"):
        find_latest_completed_toolbox_config(sample_project_root)

    evidence.updated_at_utc += timedelta(seconds=1)
    write_project_config(path, newer)
    os.utime(older, ns=(2_000_000, 2_000_000))
    os.utime(path, ns=(1_000_000, 1_000_000))
    assert find_latest_completed_toolbox_config(sample_project_root) == newer


@pytest.mark.parametrize("failure,expected", [
    ("corrupt", "not valid JSON"),
    ("project", "different project"),
    ("setup", "missing captured session evidence"),
    ("session", "session association"),
    ("state", "not successfully completed"),
    ("hardware", "recording identity"),
])
def test_latest_completed_toolbox_config_rejects_invalid_newest_without_fallback(
    captured_completed_config, sample_project_root, failure, expected,
):
    root = sample_project_root / "logs/acquisition"
    older = root / "older-completed.fpvsconfig"
    write_project_config(older, captured_completed_config)
    payload = captured_completed_config.model_dump(mode="json")
    if failure == "project":
        payload["project"]["project_id"] = "different-project"
    elif failure == "setup":
        payload["completed_session"] = None
        payload["kind"] = "setup"
    elif failure == "session":
        payload["completed_session"]["session_id"] = "different-session"
    elif failure == "state":
        payload["completed_session"]["acquisition_evidence"]["state"] = "aborted"
    elif failure == "hardware":
        payload["toolbox"]["acquisition_profile"] = None
    path = root / "newest-completed.fpvsconfig"
    path.write_text(
        "invalid JSON" if failure == "corrupt" else json.dumps(payload), encoding="utf-8",
    )
    os.utime(older, ns=(1_000_000, 1_000_000))
    os.utime(path, ns=(2_000_000, 2_000_000))

    with pytest.raises(ProjectConfigError, match=expected):
        find_latest_completed_toolbox_config(sample_project_root)


def test_latest_completed_toolbox_config_reports_unreadable_newest(
    captured_completed_config, sample_project_root, monkeypatch,
):
    from pathlib import Path

    path = sample_project_root / "logs/acquisition/captured-completed.fpvsconfig"
    write_project_config(path, captured_completed_config)
    read_text = Path.read_text

    def locked_snapshot(candidate, *args, **kwargs):
        if candidate.name == path.name:
            raise PermissionError("captured snapshot locked")
        return read_text(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", locked_snapshot)
    with pytest.raises(ProjectConfigError, match="Unable to read project config"):
        find_latest_completed_toolbox_config(sample_project_root)


def test_legacy_session_selection_does_not_guess_from_directory_times(
    sample_project, sample_project_root,
):
    plan = compile_session_plan(
        sample_project, project_root=sample_project_root, refresh_hz=60.0, random_seed=12,
    )
    old = sample_project_root / "runs" / "old"
    latest = old.with_name("latest")
    write_json_file(old / "session_plan.json", plan)
    assert find_latest_completed_session_dir(sample_project_root) == old
    write_json_file(latest / "session_plan.json", plan)
    with pytest.raises(ProjectConfigError, match="completion time"):
        find_latest_completed_session_dir(sample_project_root)
    for directory, day in ((old, 1), (latest, 2)):
        summary = SessionExecutionSummary(
            project_id=plan.project_id, session_id=plan.session_id, engine_name="synthetic",
            run_mode=RunMode.SESSION, finished_at=datetime(2026, 1, day, tzinfo=timezone.utc),
            completed_condition_count=plan.total_runs, total_condition_count=plan.total_runs,
        )
        write_json_file(directory / "session_summary.json", summary)
    os.utime(latest, ns=(1_000_000, 1_000_000))
    os.utime(old, ns=(2_000_000, 2_000_000))
    assert find_latest_completed_session_dir(sample_project_root) == latest
    summary.aborted = True
    write_json_file(latest / "session_summary.json", summary)
    assert find_latest_completed_session_dir(sample_project_root) == old


def test_latest_completed_toolbox_config_without_acquisition_artifacts_allows_legacy_export(
    tmp_path,
):
    assert find_latest_completed_toolbox_config(tmp_path) is None


def test_latest_completed_toolbox_config_with_evidence_requires_completed_artifact(tmp_path):
    path = tmp_path / "logs/acquisition/aborted.acquisition-v1.json"
    path.parent.mkdir(parents=True)
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ProjectConfigError, match="No completed recording handoff"):
        find_latest_completed_toolbox_config(tmp_path)


def test_config_export_rejects_nonstandard_oddball_without_explicit_override(
    sample_project,
) -> None:
    sample_project.settings.triggers.oddball_trigger_code = 88

    with pytest.raises(ProjectConfigError, match="locked to 55"):
        export_project_config(sample_project, project_root=None)


def test_project_config_filename_uses_compact_project_title() -> None:
    assert project_config_filename("Semantic Categories") == "semanticcategories.fpvsconfig"
    assert (
        project_config_filename("Semantic Categories", completed=True)
        == "semanticcategories-completed.fpvsconfig"
    )


def test_completed_config_exports_session_order_run_seeds_and_manifest_provenance(
    sample_project,
    sample_project_root,
) -> None:
    sample_project.settings.session.block_count = 2
    sample_project.conditions.append(sample_project.conditions[0].model_copy(update={
        "condition_id": "faces-control", "name": "Faces control", "order_index": 1,
        "trigger_code": 2,
    }))
    sample_project.settings.triggers.oddball_trigger_code = 55
    manifest = StimulusManifest(
        project_id=sample_project.meta.project_id,
        sets=[
            StimulusSetManifest(
                set_id="base-set",
                source_dir="stimuli/original-images/base-set",
                available_variants=[StimulusVariant.ORIGINAL, StimulusVariant.PHASE_SCRAMBLED],
                assets=[
                    StimulusAssetRecord(
                        source=SourceImageRecord(
                            relative_path="stimuli/original-images/base-set/base-01.png",
                            sha256="a" * 64,
                            source_format="png",
                            resolution=ImageResolution(width_px=256, height_px=256),
                        ),
                        derivatives=[
                            DerivedImageRecord(
                                variant=StimulusVariant.PHASE_SCRAMBLED,
                                relative_path=(
                                    "stimuli/generated-variants/base-set/"
                                    "scrambled-variants/base-01.png"
                                ),
                                resolution=ImageResolution(width_px=256, height_px=256),
                                seed=12345,
                                deterministic_policy="fft-amplitude-preserved-noise-phase-v1",
                            )
                        ],
                    )
                ],
            )
        ],
    )
    session_plan = compile_session_plan(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        random_seed=77,
    )
    completed_dir = sample_project_root / "runs" / session_plan.session_id
    write_json_file(completed_dir / "session_plan.json", session_plan)

    sample_project.settings.recording = ProjectRecordingSettings(
        recording_backend="biosemi_active_three", electrode_montage="biosemi128",
    )
    config = export_project_config(
        sample_project,
        sample_project_root,
        manifest=manifest,
        completed_session_dir=completed_dir,
    )

    assert config.recording.electrode_montage is None
    assert sample_project.settings.recording.electrode_montage == "biosemi128"
    assert config.completed_session is not None
    assert config.completed_session.session_seed == 77
    assert config.completed_session.block_orders == [
        block.condition_order for block in session_plan.blocks
    ]
    assert config.completed_session.source_run_dir == f"runs/{session_plan.session_id}"
    assert [run.random_seed for run in config.completed_session.ordered_runs] == [
        entry.run_spec.random_seed for entry in session_plan.ordered_entries()
    ]
    assert config.completed_session.ordered_runs[0].trigger_events[0].label == "condition_start"
    assert config.stimulus_provenance is not None
    derivative = config.stimulus_provenance.sets[0].assets[0].derivatives[0]
    assert derivative.seed == 12345
    assert derivative.deterministic_policy == "fft-amplitude-preserved-noise-phase-v1"


@pytest.mark.parametrize("change", [
    "project", "name", "base", "condition base", "cadence", "cycles", "duration", "duty",
])
def test_plan_only_handoff_rejects_changed_protocol(sample_project, sample_project_root, change):
    project, root = sample_project, sample_project_root
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=77)
    directory = root / "runs" / plan.session_id
    write_json_file(directory / "session_plan.json", plan)
    condition = project.conditions[0]
    if change == "project":
        project.meta.project_id = "other"
    elif change == "name":
        condition.name = "Other"
    elif change == "base":
        project.settings.protocol.base_hz = 7.5
    elif change == "condition base":
        condition.base_hz = 7.5
    elif change == "cadence":
        project.settings.protocol.oddball_every_n = 7
    elif change == "cycles":
        condition.oddball_cycle_repeats_per_sequence += 1
    elif change == "duration":
        condition.stream_duration_seconds = 65
    elif change == "duty":
        condition.duty_cycle_mode = DutyCycleMode.BLANK_50
    with pytest.raises(ProjectConfigError, match="recorded session"):
        export_project_config(project, root, completed_session_dir=directory)


def test_plan_only_handoff_uses_effective_protocol_and_compiled_display(
    sample_project, sample_project_root,
):
    project, root = sample_project, sample_project_root
    condition = project.conditions[0]
    condition.base_hz = 7.5
    condition.stream_duration_seconds = 20
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=77)
    directory = root / "runs" / plan.session_id
    write_json_file(directory / "session_plan.json", plan)
    project.settings.display.preferred_refresh_hz = 120
    project.settings.protocol.base_hz = 5
    condition.sequence_count += 1  # Inactive while the duration is explicit.
    config = export_project_config(project, root, completed_session_dir=directory)
    assert config.conditions[0].base_hz == 7.5
    assert config.completed_session.refresh_hz == 60


def test_completed_config_rejects_different_run_and_session_refresh(
    sample_project, sample_project_root,
) -> None:
    session_plan = compile_session_plan(
        sample_project, refresh_hz=60.02, project_root=sample_project_root, random_seed=77,
    )
    session_plan.ordered_entries()[0].run_spec.display.refresh_hz = 60.0
    completed_dir = sample_project_root / "runs" / session_plan.session_id
    write_json_file(completed_dir / "session_plan.json", session_plan)

    with pytest.raises(ProjectConfigError, match="runs must share the session refresh rate"):
        export_project_config(
            sample_project, sample_project_root, completed_session_dir=completed_dir,
        )


def test_config_import_creates_new_project_shell_without_copying_stimuli(
    tmp_path,
    sample_project,
) -> None:
    sample_project.conditions[0].trigger_code = 9
    sample_project.settings.display.viewing_distance_cm = 90.0
    sample_project.settings.protocol.base_hz = 7.5
    sample_project.settings.protocol.oddball_every_n = 6
    sample_project.settings.session.session_seed = 123
    config = export_project_config(sample_project, tmp_path / "source-project")

    scaffold = create_project_from_config(tmp_path, config)
    loaded = load_project_file(scaffold.project_root / "project.json")

    assert config.format_version == 2
    assert loaded.meta.name == sample_project.meta.name
    assert loaded.settings.display.viewing_distance_cm == 90.0
    assert loaded.settings.protocol.base_hz == 7.5
    assert loaded.settings.protocol.oddball_every_n == 6
    assert loaded.settings.session.session_seed == 123
    assert loaded.settings.session.show_condition_title_on_screen is False
    assert loaded.settings.triggers.oddball_trigger_code == 55
    assert loaded.settings.fixation_task.enabled is True
    assert loaded.settings.fixation_task.accuracy_task_enabled is True
    assert loaded.settings.fixation_task.participant_tutorial_enabled is True
    assert loaded.settings.fixation_task.target_count_min == 8
    assert loaded.settings.fixation_task.target_count_max == 13
    assert loaded.settings.fixation_task.target_duration_ms == 300
    assert loaded.conditions[0].name == "Faces"
    assert loaded.conditions[0].trigger_code == 9
    assert loaded.stimulus_sets[0].image_count == 0
    assert loaded.stimulus_sets[0].resolution is None
    assert (scaffold.project_root / "stimuli" / "manifest.json").is_file()


def test_config_round_trips_word_stimulus_sets(tmp_path, sample_project) -> None:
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
    config = export_project_config(sample_project, tmp_path / "source-project")

    scaffold = create_project_from_config(tmp_path, config)
    loaded = load_project_file(scaffold.project_root / "project.json")

    assert loaded.stimulus_sets[0].modality == StimulusModality.WORD
    assert loaded.stimulus_sets[0].source_dir is None
    assert loaded.stimulus_sets[0].words == ["cat", "dog"]
    assert not (scaffold.project_root / "stimuli" / "original-images" / "base-set").exists()


@pytest.fixture
def task_image_config(sample_project, sample_project_root):
    source = sample_project_root / "stimuli/original-images/base-set/base-set-01.png"
    paths = [
        copy_task_asset(sample_project_root, "memory", source, filename=name)
        for name in ("Apple.png", "apple.png")
    ]
    sample_project.task_modules = [TaskModule.model_validate({
        "task_id": "memory", "name": "Memory",
        "steps": [{"step_id": "study", "kind": "study", "continue_key": "space", "items": [
            {"item_id": f"image-{index}", "modality": "image", "image_path": path}
            for index, path in enumerate(paths)
        ]}],
    })]
    sample_project.conditions[0].pre_task_bindings = [TaskBinding(task_id="memory")]
    config = export_project_config(sample_project, sample_project_root)
    assert [asset.relative_path for asset in config.task_assets] == paths
    return config


def test_config_round_trips_identical_task_image_case_aliases(tmp_path, task_image_config):
    imported = create_project_from_config(tmp_path / "imports", task_image_config)
    project = load_project_file(imported.project_root / "project.json")
    assert project.task_modules == task_image_config.task_modules
    for asset in task_image_config.task_assets:
        assert (imported.project_root / asset.relative_path).read_bytes() == asset.decoded_payload()


@pytest.mark.skipif(os.name != "nt", reason="Windows case-insensitive paths")
def test_config_rejects_different_task_images_at_case_aliases(tmp_path, task_image_config):
    import base64
    import hashlib

    second = task_image_config.task_assets[1]
    second.data_base64 = base64.b64encode(b"different").decode("ascii")
    second.sha256 = hashlib.sha256(b"different").hexdigest()
    destination = tmp_path / "imports"
    with pytest.raises(ProjectConfigError, match="Conflicting task asset"):
        create_project_from_config(destination, task_image_config)
    assert not list(destination.iterdir())


@pytest.mark.skipif(os.name != "nt", reason="Windows path normalization")
@pytest.mark.parametrize("name", ["folder./photo.png", "folder /photo.png", "nul.png", "aux/a.png"])
def test_config_rejects_ambiguous_windows_task_paths(tmp_path, task_image_config, name):
    config = type(task_image_config).model_validate_json(
        task_image_config.model_dump_json().replace("apple.png", name)
    )
    destination = tmp_path / "imports"
    with pytest.raises(ProjectConfigError, match="Invalid Windows task asset path"):
        create_project_from_config(destination, config)
    assert not list(destination.iterdir())


def test_config_import_never_overwrites_existing_project_folder(
    tmp_path,
    sample_project,
) -> None:
    config = export_project_config(sample_project, tmp_path / "source-project")
    (tmp_path / sample_project.meta.project_id).mkdir()

    first = create_project_from_config(tmp_path, config)
    second = create_project_from_config(tmp_path, config)

    assert first.project_root.name == f"{sample_project.meta.project_id}-from-config"
    assert second.project_root.name == f"{sample_project.meta.project_id}-from-config-2"


@pytest.mark.skipif(os.name != "nt", reason="Windows reserves device names")
@pytest.mark.parametrize(("slug", "extended"), [("nul", False), ("com1", True)])
def test_config_import_avoids_windows_device_names(tmp_path, sample_project, slug, extended):
    from fpvs_studio.core.paths import filesystem_path

    config = export_project_config(sample_project, tmp_path)
    config.project.project_id = slug
    parent = filesystem_path(tmp_path) if extended else tmp_path
    for suffix in ("-from-config", "-from-config-2"):
        result = create_project_from_config(parent, config)
        assert result.project_root == parent / (slug + suffix)
        imported = load_project_file(result.project_root / "project.json")
        assert imported.meta.project_id == slug + suffix


def test_config_copy_suffix_fits_long_project_id(tmp_path, sample_project):
    from fpvs_studio.core.paths import filesystem_path

    # Both truncation points fall on a hyphen and must still produce a valid slug.
    slug = ("a" * 240 + "-b-" + "c" * 12)
    config = export_project_config(sample_project, tmp_path)
    config.project.project_id = slug
    filesystem_path(tmp_path / slug).mkdir()
    first = create_project_from_config(tmp_path, config)
    second = create_project_from_config(tmp_path, config)
    for result, suffix in [(first, "-from-config"), (second, "-from-config-2")]:
        ident = result.project.meta.project_id
        assert ident.endswith(suffix) and len(ident) <= 255
        assert result.project_root == tmp_path / ident
        project_path = filesystem_path(result.project_root / "project.json")
        assert load_project_file(project_path).meta.project_id == ident


def test_config_import_keeps_a_project_created_after_name_selection(
    tmp_path, sample_project, monkeypatch,
):
    from fpvs_studio.core import project_config

    config = export_project_config(sample_project, tmp_path)
    target = tmp_path / config.project.project_id
    pick = project_config._unique_import_project_dir

    def concurrent_import(*args):
        selection = pick(*args)
        target.mkdir()
        (target / "project.json").write_bytes(b"another project")
        return selection

    monkeypatch.setattr(project_config, "_unique_import_project_dir", concurrent_import)
    with pytest.raises(ProjectConfigError, match="already exists"):
        create_project_from_config(tmp_path, config)
    assert list(tmp_path.iterdir()) == [target]
    assert list(target.iterdir()) == [target / "project.json"]
    assert (target / "project.json").read_bytes() == b"another project"


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_config_publication_refuses_a_concurrent_empty_folder(tmp_path, monkeypatch, platform):
    import ctypes
    import errno
    from types import SimpleNamespace

    from fpvs_studio.core import project_config

    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "project.json").write_bytes(b"ready")
    target = tmp_path / "new project"

    def concurrent_create(*args):
        paths = os.fsencode(stage), os.fsencode(target)
        expected = (*paths, 4) if platform == "darwin" else (-100, paths[0], -100, paths[1], 1)
        assert args == expected
        target.mkdir()
        return -1

    def library(name, *, use_errno):
        assert name is None and use_errno
        symbol = "renamex_np" if platform == "darwin" else "renameat2"
        return SimpleNamespace(**{symbol: concurrent_create})

    monkeypatch.setattr(project_config, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(ctypes, "CDLL", library)
    monkeypatch.setattr(ctypes, "get_errno", lambda: errno.EEXIST)
    with pytest.raises(FileExistsError):
        project_config._publish_config_project(stage, target)
    assert target.is_dir() and not list(target.iterdir())
    assert (stage / "project.json").read_bytes() == b"ready"


def test_read_project_config_rejects_unsupported_schema_version(tmp_path, sample_project) -> None:
    path = tmp_path / "project.fpvsconfig"
    config = export_project_config(sample_project, tmp_path)
    write_project_config(path, config)
    payload = legacy_config_payload(config, "9.9.9")
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ProjectConfigError, match="Unsupported project config schema version"):
        read_project_config(path)


def test_completed_config_export_requires_session_plan(tmp_path, sample_project) -> None:
    with pytest.raises(ProjectConfigError, match="missing session_plan.json"):
        export_project_config(
            sample_project,
            tmp_path,
            completed_session_dir=tmp_path / "runs" / "missing-session",
        )


def test_project_config_round_trips_as_config_json(tmp_path, sample_project) -> None:
    path = tmp_path / "sample.fpvsconfig"
    config = export_project_config(sample_project, tmp_path)

    write_project_config(path, config)
    loaded = read_project_config(path)

    assert loaded == config


@pytest.mark.parametrize("allow_repeated_sessions", [False, True])
def test_project_config_preserves_participant_session_policy(
    tmp_path,
    sample_project,
    allow_repeated_sessions: bool,
) -> None:
    sample_project.settings.allow_repeated_participant_sessions = allow_repeated_sessions
    path = tmp_path / "sample.fpvsconfig"
    config = export_project_config(sample_project, tmp_path / "source")

    write_project_config(path, config)
    loaded_config = read_project_config(path)
    scaffold = create_project_from_config(tmp_path / "imported", loaded_config)
    loaded_project = load_project_file(scaffold.project_root / "project.json")

    assert loaded_config.project.allow_repeated_participant_sessions is allow_repeated_sessions
    assert loaded_project.settings.allow_repeated_participant_sessions is allow_repeated_sessions


@pytest.mark.parametrize("schema_version", ["1.0.0", "1.1.0", "1.2.0", "1.3.0"])
def test_project_config_without_participant_session_policy_defaults_to_single_session(
    tmp_path,
    sample_project,
    schema_version: str,
) -> None:
    path = tmp_path / "legacy.fpvsconfig"
    payload = legacy_config_payload(
        export_project_config(sample_project, tmp_path / "source"), schema_version,
    )
    del payload["project"]["allow_repeated_participant_sessions"]
    original_payload = json.dumps(payload)
    path.write_text(original_payload, encoding="utf-8")

    config = read_project_config(path)
    scaffold = create_project_from_config(tmp_path / "imported", config)
    loaded_project = load_project_file(scaffold.project_root / "project.json")

    assert config.project.allow_repeated_participant_sessions is False
    assert loaded_project.settings.allow_repeated_participant_sessions is False
    assert path.read_text(encoding="utf-8") == original_payload


def test_project_config_round_trips_presentation_defaults_and_condition_overrides(
    tmp_path,
    sample_project,
) -> None:
    sample_project.settings.presentation.pre_stream_fixation_seconds = 2.5
    sample_project.settings.presentation.defaults.image_geometry = ImageGeometrySettings(
        mode=ImageGeometryMode.CONTAIN,
        width_degrees=6.25,
        height_degrees=5.0,
    )
    sample_project.settings.presentation.defaults.text_height = TextHeightScheduleSettings(
        mode=TextHeightMode.BALANCED_RANDOMIZED,
        unit=PresentationUnit.WINDOW_HEIGHT_FRACTION,
        values=[0.03, 0.05, 0.07],
    )
    sample_project.conditions[0].presentation.oddball = StimulusPresentationOverride(
        transform=StimulusTransform.MIRROR_HORIZONTAL,
    )

    config = export_project_config(sample_project, tmp_path / "source")
    scaffold = create_project_from_config(tmp_path, config)
    loaded = load_project_file(scaffold.project_root / "project.json")

    assert loaded.settings.presentation == sample_project.settings.presentation
    assert (
        loaded.conditions[0].presentation.oddball
        == sample_project.conditions[0].presentation.oddball
    )


def test_read_project_config_migrates_v1_presentation_defaults(tmp_path, sample_project) -> None:
    path = tmp_path / "legacy.fpvsconfig"
    payload = legacy_config_payload(export_project_config(sample_project, tmp_path), '1.0.0')
    payload.pop("presentation")
    payload["display"]["stimulus_width_degrees"] = 6.25
    for condition in payload["conditions"]:
        condition.pop("presentation")
    path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = read_project_config(path)

    assert loaded.format_version == 2
    assert loaded.presentation.pre_stream_fixation_seconds == 0.0
    assert loaded.presentation.defaults.image_geometry.width_degrees == 6.25


def test_project_config_without_protocol_loads_current_defaults(tmp_path, sample_project) -> None:
    path = tmp_path / "legacy.fpvsconfig"
    config = export_project_config(sample_project, tmp_path)
    payload = legacy_config_payload(config, "1.2.0")
    del payload["protocol"]
    path.write_text(json.dumps(payload), encoding="utf-8")

    loaded = read_project_config(path)

    assert loaded.protocol.base_hz == 6.0
    assert loaded.protocol.oddball_every_n == 5


def test_inactive_wired_preferences_stay_in_studio_project_only(tmp_path, sample_project):
    selected = ProjectRecordingSettings(recording_backend="serial")
    remembered = selected.model_copy(update={
        "egi_parallel_address": 0xD010, "egi_pulse_width_ms": 7,
        "ant_parallel_address": 0xD020, "ant_pulse_width_ms": 8, "ant_sampling_rate_hz": 512,
    })
    sample_project.settings.recording = remembered
    config = export_project_config(sample_project, project_root=None)
    path = tmp_path / "setup.fpvsconfig"
    write_project_config(path, config)
    assert json.loads(path.read_text(encoding="utf-8"))["recording"] == selected.model_dump(
        mode="json", exclude_none=True,
    )
    native = tmp_path / "project.json"
    save_project_file(sample_project, native)
    assert load_project_file(native).settings.recording == remembered
    assert remembered.egi_parallel_address == 0xD010
    assert remembered.egi_pulse_width_ms == 7
    assert remembered.ant_sampling_rate_hz == 512


@pytest.mark.parametrize("configuration", [
    {"recording_backend": "egi_din", "egi_parallel_address": 0xD010, "egi_pulse_width_ms": 7},
    {"recording_backend": "ant_mylab_ttl", "ant_parallel_address": 0xD020,
     "ant_pulse_width_ms": 8, "ant_sampling_rate_hz": 512},
    {"recording_backend": "unicorn_udp", "unicorn_udp_port": 2345},
    {"recording_backend": "biosemi_active_three"},
    {
        "recording_backend": "brainproducts_triggerbox", "brainproducts_serial_port": "COM18",
        "brainproducts_pulse_width_ms": 20,
        "brainproducts_amplifier": "actichamp", "brainproducts_sampling_rate_hz": 100,
    },
    {
        "recording_backend": "brainproducts_parallel", "brainproducts_parallel_address": 0xD010,
        "brainproducts_pulse_width_ms": 20, "brainproducts_sampling_rate_hz": 100,
    },
])
def test_recording_device_and_port_survive_config_interchange(
    tmp_path, sample_project, sample_project_root, configuration,
):
    from fpvs_studio.core.models import ProjectRecordingSettings

    setting = ProjectRecordingSettings(**configuration)
    sample_project.settings.recording = setting
    config = export_project_config(sample_project, sample_project_root)
    path = tmp_path / "device.fpvsconfig"
    write_project_config(path, config)
    loaded = read_project_config(path)
    result = create_project_from_config(tmp_path / "imported", loaded)
    assert result.project.settings.recording == setting


@pytest.mark.parametrize("backend,field,changed", [
    ("egi_din", "parallel_port_address", 0xD010),
    ("egi_din", "trigger_pulse_width_ms", 9),
    ("ant_mylab_ttl", "parallel_port_address", 0xD010),
    ("ant_mylab_ttl", "trigger_pulse_width_ms", 9),
    ("ant_mylab_ttl", "ant_sampling_rate_hz", 2048),
    ("brainproducts_triggerbox", "trigger_pulse_width_ms", 9),
    ("brainproducts_triggerbox", "brainproducts_amplifier", "brainamp"),
    ("brainproducts_triggerbox", "brainproducts_sampling_rate_hz", 1000),
    ("brainproducts_parallel", "parallel_port_address", 0xD010),
    ("brainproducts_parallel", "trigger_pulse_width_ms", 9),
    ("brainproducts_parallel", "brainproducts_sampling_rate_hz", 1000),
])
def test_completed_wired_handoff_compares_available_transport_fields(
    tmp_path, captured_completed_config, backend, field, changed,
):
    from fpvs_studio.runtime.recording import recording_snapshot

    prefix = backend.split("_")[0]
    options = {"recording_backend": backend, f"{prefix}_parallel_address": 0x378,
               f"{prefix}_pulse_width_ms": 7}
    if backend == "ant_mylab_ttl":
        options["ant_sampling_rate_hz"] = 512
    elif prefix == "brainproducts":
        options.update(brainproducts_amplifier="actichamp", brainproducts_sampling_rate_hz=500)
    payload = captured_completed_config.model_dump(mode="json", exclude_none=True)
    payload["recording"] = options
    payload["toolbox"].pop("acquisition_profile")
    evidence = payload["completed_session"]["acquisition_evidence"]
    evidence.pop("acquisition_profile")
    capture = recording_snapshot(options).model_dump(mode="json", exclude_none=True)
    evidence["recording"] = capture
    path = tmp_path / "visit.fpvsconfig"
    capture[field] = changed
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ProjectConfigError, match="wired trigger settings"):
        read_project_config(path)

    del capture[field]
    path.write_text(json.dumps(payload), encoding="utf-8")
    loaded = read_project_config(path)
    assert getattr(loaded.completed_session.acquisition_evidence.recording, field) is None


@pytest.mark.parametrize("source", ["ambiguous", "edited"])
def test_plan_only_handoff_preserves_recorded_starts(
    multi_condition_project, multi_condition_project_root, source,
):
    project, root = multi_condition_project, multi_condition_project_root
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=77)
    directory = root / "runs" / plan.session_id
    path = directory / "session_plan.json"
    if source == "ambiguous":
        project.conditions[1].trigger_code = 1
        for entry in plan.ordered_entries():
            if entry.condition_id == project.conditions[1].condition_id:
                spec = entry.run_spec
                spec.condition.trigger_code = 1
                next(t for t in spec.trigger_events if t.label == "condition_start").code = 1
    else:
        project.conditions[1].trigger_code = 37
    write_json_file(path, plan)
    saved = path.read_bytes()
    with pytest.raises(ProjectConfigError, match="(?i)trigger code"):
        export_project_config(project, root, completed_session_dir=directory)
    assert path.read_bytes() == saved
    project.conditions[1].trigger_code = 2
    if source == "edited":
        config = export_project_config(project, root, completed_session_dir=directory)
        assert config.toolbox.event_map[project.conditions[1].name] == 2
    else:
        # Renumbering the editable copy cannot repair markers already recorded.
        with pytest.raises(ProjectConfigError, match="(?i)trigger code"):
            export_project_config(project, root, completed_session_dir=directory)
    assert path.read_bytes() == saved
