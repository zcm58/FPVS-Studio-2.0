"""Study-local passcode, checkpoint, and recovery behavior."""

from hashlib import sha256
from types import SimpleNamespace

import pytest

from fpvs_studio.core import setup_lock
from fpvs_studio.core.run_stimulus_identity import observed_run_stimuli, verify_run_stimuli
from fpvs_studio.core.serialization import load_project_file, save_project_file
from fpvs_studio.core.setup_lock import (
    SetupLockError,
    authorize_setup_edit,
    install_transferred_setup_lock,
    issue_setup_recovery,
    lock_setup,
    read_setup_lock,
    recover_setup_passcode,
    require_locked_setup_ready,
    require_setup_edit,
    rotate_setup_passcode,
)
from fpvs_studio.core.study_lifecycle import database_path
from fpvs_studio.core.study_versions import (
    commit_setup_change,
    current_version,
    discard_locked_setup,
    ensure_working_setup,
    historical_draft,
    list_versions,
    list_working_revisions,
    prepare_setup_change,
    restore_version,
)


@pytest.fixture
def saved_root(sample_project_root, sample_project):
    save_project_file(sample_project, sample_project_root / "project.json")
    return sample_project_root


def no_recorded_visits(_root):
    return {}


@pytest.mark.parametrize("passcode", ["39881", "3988181", "1243-6", "１２３４５６"])
def test_lock_rejects_non_six_ascii_digits_without_writing(saved_root, passcode):
    with pytest.raises(SetupLockError, match="exactly six"):
        lock_setup(saved_root, passcode)
    assert read_setup_lock(saved_root) is None
    assert not database_path(saved_root).exists()


def test_enrollment_archives_exact_setup_without_changing_project(saved_root):
    document = saved_root / "project.json"
    prior = document.read_bytes()
    recovery = lock_setup(saved_root, "034817")
    locked = require_locked_setup_ready(saved_root, verify_stimuli=True)
    assert locked.version_id == current_version(saved_root).version_id
    assert locked.has_passcode
    assert locked.source_version_id is None
    assert len(list_versions(saved_root)) == 1
    assert document.read_bytes() == prior
    assert recovery.encode("ascii") not in database_path(saved_root).read_bytes()
    with pytest.raises(SetupLockError, match="before making changes"):
        require_setup_edit(saved_root)
    authorization = authorize_setup_edit(saved_root, "034817")
    assert require_setup_edit(saved_root, authorization) == locked


def test_metadata_save_stays_available_and_completed_author_edit_repins(saved_root):
    document = saved_root / "project.json"
    lock_setup(saved_root, "649317")
    original = read_setup_lock(saved_root)
    candidate = load_project_file(document)
    candidate.manual_removed_electrodes = {"001": ["C4"]}
    draft = prepare_setup_change(saved_root, candidate)
    assert not draft.changes
    commit_setup_change(
        saved_root, candidate, draft, "", no_recorded_visits,
        save_version=False, completed_setup=False,
    )
    assert read_setup_lock(saved_root) == original

    candidate.settings.protocol.base_hz = 7
    draft = prepare_setup_change(saved_root, candidate)
    assert draft.changes
    with pytest.raises(SetupLockError, match="before making changes"):
        commit_setup_change(
            saved_root, candidate, draft, "", no_recorded_visits, save_version=False,
        )
    authorization = authorize_setup_edit(saved_root, "649317")
    commit_setup_change(
        saved_root, candidate, draft, "", no_recorded_visits,
        save_version=False, setup_authorization=authorization,
    )
    locked = require_locked_setup_ready(saved_root, verify_stimuli=True)
    assert locked.version_id != original.version_id
    assert len(list_versions(saved_root)) == 2
    assert load_project_file(document).manual_removed_electrodes == {"001": ["C4"]}
    with pytest.raises(SetupLockError, match="before making changes"):
        require_setup_edit(saved_root, authorization)


def test_discard_restores_changed_bytes_without_losing_unpublished_files(saved_root):
    lock_setup(saved_root, "795320")
    original = read_setup_lock(saved_root)
    file = next(path for path in (saved_root / "stimuli").rglob("*.png") if path.is_file())
    previous = file.read_bytes()
    file.write_bytes(b"unpublished changes")
    with pytest.raises(SetupLockError, match="Stimulus files differ"):
        require_locked_setup_ready(saved_root, verify_stimuli=True)

    authorization = authorize_setup_edit(saved_root, "795320")
    discard_locked_setup(saved_root, authorization)
    assert file.read_bytes() == previous
    assert require_locked_setup_ready(saved_root, verify_stimuli=True) == original
    assert len(list_versions(saved_root)) == 1
    backups = database_path(saved_root).parent.glob("unapplied-stimuli-*")
    relative = file.relative_to(saved_root / "stimuli")
    assert [(backup / relative).read_bytes() for backup in backups] == [b"unpublished changes"]


def test_recovery_and_rotation_replace_credentials_without_unpinning(saved_root):
    recovery = lock_setup(saved_root, "148725")
    authorization = authorize_setup_edit(saved_root, "148725")
    before = read_setup_lock(saved_root)
    rotated = rotate_setup_passcode(saved_root, authorization, "825217")
    assert rotated != recovery
    with pytest.raises(SetupLockError, match="before making changes"):
        require_setup_edit(saved_root, authorization)
    with pytest.raises(SetupLockError, match="recovery code is incorrect"):
        recover_setup_passcode(saved_root, recovery, "257198")
    replacement = recover_setup_passcode(saved_root, rotated, "762518")
    assert replacement != rotated
    assert require_locked_setup_ready(saved_root) == before
    with pytest.raises(SetupLockError, match="recovery code is incorrect"):
        recover_setup_passcode(saved_root, rotated, "257198")
    assert authorize_setup_edit(saved_root, "762518")


def test_attempt_delay_does_not_block_preflight(saved_root, monkeypatch):
    moment = [100.0]
    monkeypatch.setattr(setup_lock, "time", SimpleNamespace(time=lambda: moment[0]))
    lock_setup(saved_root, "598216")
    for _ in range(3):
        with pytest.raises(SetupLockError, match="passcode is incorrect"):
            authorize_setup_edit(saved_root, "191446")
    with pytest.raises(SetupLockError, match="Too many attempts"):
        authorize_setup_edit(saved_root, "598216")
    assert require_locked_setup_ready(saved_root)
    moment[0] += 3
    assert authorize_setup_edit(saved_root, "598216")


def test_transferred_lock_runs_before_local_code_is_set(saved_root):
    code, verifier = issue_setup_recovery()
    install_transferred_setup_lock(saved_root, verifier, source_version_id="source-version")
    locked = require_locked_setup_ready(saved_root, verify_stimuli=True)
    assert not locked.has_passcode
    assert locked.source_version_id == "source-version"
    with pytest.raises(SetupLockError, match="Use the recovery code"):
        authorize_setup_edit(saved_root, "598216")
    recover_setup_passcode(saved_root, code, "423976")
    local = require_locked_setup_ready(saved_root, verify_stimuli=True)
    assert local.has_passcode
    assert local.version_id == locked.version_id
    assert local.source_version_id == locked.source_version_id
    assert authorize_setup_edit(saved_root, "423976")


def test_temporary_author_save_blocks_launch_until_discard(saved_root):
    document = saved_root / "project.json"
    lock_setup(saved_root, "370419")
    original = read_setup_lock(saved_root)
    candidate = load_project_file(document)
    previous_rate = candidate.settings.protocol.base_hz
    candidate.settings.protocol.base_hz = 5
    authorization = authorize_setup_edit(saved_root, "370419")
    commit_setup_change(
        saved_root, candidate, prepare_setup_change(saved_root, candidate), "",
        no_recorded_visits, save_version=False, completed_setup=False,
        setup_authorization=authorization,
    )
    assert read_setup_lock(saved_root) == original
    with pytest.raises(SetupLockError, match="Setup differs"):
        require_locked_setup_ready(saved_root)
    restored = discard_locked_setup(saved_root, authorization)
    assert restored.settings.protocol.base_hz == previous_rate
    assert require_locked_setup_ready(saved_root, verify_stimuli=True)
    assert list_versions(saved_root)[0].version_id == original.version_id


def test_restore_requires_passcode_and_repins_exact_restored_version(saved_root):
    document = saved_root / "project.json"
    lock_setup(saved_root, "539287")
    original = read_setup_lock(saved_root)
    candidate = load_project_file(document)
    previous_rate = candidate.settings.protocol.base_hz
    candidate.settings.protocol.base_hz = 5
    authorization = authorize_setup_edit(saved_root, "539287")
    commit_setup_change(
        saved_root, candidate, prepare_setup_change(saved_root, candidate), "",
        no_recorded_visits, save_version=True, setup_authorization=authorization,
    )
    draft = historical_draft(saved_root, original.version_id)
    with pytest.raises(SetupLockError, match="before making changes"):
        restore_version(saved_root, draft, "", no_recorded_visits)
    authorization = authorize_setup_edit(saved_root, "539287")
    restored = restore_version(
        saved_root, draft, "", no_recorded_visits, setup_authorization=authorization,
    )
    assert restored.settings.protocol.base_hz == previous_rate
    assert require_locked_setup_ready(saved_root, verify_stimuli=True)
    assert len(list_versions(saved_root)) == 3


@pytest.mark.parametrize("earlier_checkpoint", [False, True])
def test_lock_promotes_working_revision_without_changing_frozen_identity(
    saved_root, earlier_checkpoint,
):
    document = saved_root / "project.json"
    ensure_working_setup(saved_root)
    if earlier_checkpoint:
        project = load_project_file(document)
        commit_setup_change(
            saved_root, project, prepare_setup_change(saved_root, project), "",
            no_recorded_visits, save_version=True,
        )
        project.settings.protocol.base_hz = 5
        commit_setup_change(
            saved_root, project, prepare_setup_change(saved_root, project), "",
            no_recorded_visits, save_version=False,
        )
    archived = list_versions(saved_root)
    original = current_version(saved_root)
    assert original in list_working_revisions(saved_root)
    file = next(path for path in (saved_root / "stimuli").rglob("*.png") if path.is_file())
    observations = {file.relative_to(saved_root).as_posix(): sha256(file.read_bytes()).hexdigest()}
    verify_run_stimuli(saved_root, original.version_id, observations)

    lock_setup(saved_root, "937405", expected_version_id=original.version_id)

    assert current_version(saved_root) == original
    assert list_versions(saved_root) == [*archived, original]
    assert original not in list_working_revisions(saved_root)
    assert observed_run_stimuli(saved_root, original.version_id) == observations
    assert require_locked_setup_ready(
        saved_root, version_id=original.version_id, verify_stimuli=True,
    )
    verify_run_stimuli(saved_root, original.version_id, observations)
