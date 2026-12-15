"""Local authoring history and participant-data protection, using synthetic files."""

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from fpvs_studio.core import study_versions
from fpvs_studio.core.participant_design import ParticipantStyle, ScreenDesign
from fpvs_studio.core.participant_portability import participant_font_payloads
from fpvs_studio.core.participant_screen import Style
from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.core.post_questions import (
    apply_post_questionnaire,
    make_post_questionnaire,
    make_yes_no_question,
)
from fpvs_studio.core.serialization import load_project_file, save_project_file
from fpvs_studio.core.study_lifecycle import (
    database_path,
    get_study,
    read_study,
    set_collection_complete,
)
from fpvs_studio.core.study_versions import (
    ProtocolReviewRequired,
    accepted_stimulus_digests,
    commit_change,
    commit_setup_change,
    create_from_version,
    current_version,
    ensure_working_setup,
    has_pending_setup_save,
    historical_draft,
    keep_saved_stimuli,
    list_versions,
    list_working_revisions,
    name_version,
    prepare_change,
    prepare_setup_change,
    read_study_and_saved_version_count,
    read_version_protocol,
    restore_version,
    saved_version_count,
)
from fpvs_studio.runtime.participant_results import research_visits_by_version


@pytest.mark.parametrize(
    "schema", ["missing", "versions", "study", "both", "corrupt", "directory"],
)
def test_project_discovery_study_metadata_matches_separate_reads(tmp_path, monkeypatch, schema):
    path = database_path(tmp_path)
    if schema != "missing":
        path.parent.mkdir()
    if schema in {"corrupt", "directory"}:
        if schema == "corrupt":
            path.write_bytes(b"invalid study database" * 64)
        else:
            path.mkdir()
        with pytest.raises(sqlite3.DatabaseError) as previous:
            read_study(tmp_path), saved_version_count(tmp_path)
        with pytest.raises(type(previous.value)) as current:
            read_study_and_saved_version_count(tmp_path)
        assert str(current.value) == str(previous.value)
        return
    if schema != "missing":
        with closing(sqlite3.connect(path)) as db, db:
            if schema in {"study", "both"}:
                db.execute("CREATE TABLE study(study_id,collection_complete,archived,created_from)")
                db.execute("INSERT INTO study VALUES ('original',1,0,NULL)")
            if schema in {"versions", "both"}:
                db.execute("CREATE TABLE versions(version_id)")
                db.execute("INSERT INTO versions VALUES ('v1'), ('v2')")
    expected = read_study(tmp_path), saved_version_count(tmp_path)
    opens = []
    connect = sqlite3.connect

    def counted_connect(db_path, *args, **kwargs):
        opens.append(db_path)
        return connect(db_path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", counted_connect)
    assert read_study_and_saved_version_count(tmp_path) == expected
    if schema == "missing":
        assert not opens and not path.parent.exists()
    elif path.stat().st_ino:
        assert opens == [path]


def test_project_discovery_reads_versions_committed_after_study_state(tmp_path, monkeypatch):
    path = database_path(tmp_path)
    path.parent.mkdir()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE study(study_id,collection_complete,archived,created_from)")
        db.execute("INSERT INTO study VALUES ('original',1,0,NULL)")
    read = study_versions._read_optional_study

    def read_then_commit(db):
        state = read(db)
        with closing(sqlite3.connect(path)) as writer, writer:
            writer.execute("CREATE TABLE versions(version_id)")
            writer.execute("INSERT INTO versions VALUES ('v1')")
        return state

    monkeypatch.setattr(study_versions, "_read_optional_study", read_then_commit)
    assert read_study_and_saved_version_count(tmp_path) == (read_study(tmp_path), 1)


def test_project_discovery_reopens_a_retargeted_study_database(tmp_path, monkeypatch):
    link = tmp_path / ".fpvs-study"
    old, new = tmp_path / "original-db", tmp_path / "replacement-db"
    for parent, count in ((old, 1), (new, 2)):
        parent.mkdir()
        path = parent / "study.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE study(study_id,collection_complete,archived,created_from)")
            db.execute("INSERT INTO study VALUES (?,0,0,NULL)", (parent.name,))
            db.execute("CREATE TABLE versions(version_id)")
            db.executemany("INSERT INTO versions VALUES (?)", [(str(i),) for i in range(count)])
    if os.name == "nt":
        from _winapi import CreateJunction

        def link_to(directory):
            CreateJunction(str(directory), str(link))

        unlink = link.rmdir
    else:
        def link_to(directory):
            link.symlink_to(directory, target_is_directory=True)

        unlink = link.unlink
    try:
        link_to(old)
    except OSError as exc:
        pytest.skip(f"Directory links are unavailable: {exc}")
    prior_state = read_study(tmp_path)
    read = study_versions._read_optional_study

    def read_then_redirect(db):
        state = read(db)
        unlink()
        link_to(new)
        return state

    monkeypatch.setattr(study_versions, "_read_optional_study", read_then_redirect)
    assert read_study_and_saved_version_count(tmp_path) == (prior_state, 2)


@pytest.mark.parametrize("save_version", [False, True])
@pytest.mark.parametrize("change", ["electrodes", "rename"])
def test_setup_commit_rechecks_nonprotocol_edits(
    sample_project_root, sample_project, save_version, change,
):
    root = sample_project_root
    path = root / "project.json"
    save_project_file(sample_project, path)
    ensure_working_setup(root)
    original = current_version(root)
    candidate = load_project_file(path)
    candidate.settings.protocol.base_hz = 8
    draft = prepare_setup_change(root, candidate)
    independent = load_project_file(path)
    if change == "rename":
        independent.meta.name = "Another editor"
    else:
        independent.manual_removed_electrodes = {"001": ["C4"]}
    save_project_file(independent, path)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="changed after review"):
        commit_setup_change(
            root, candidate, draft, "", research_visits_by_version, save_version=save_version
        )
    assert path.read_bytes() == before
    assert current_version(root) == original


def test_stale_metadata_only_edit_cannot_replace_another_participant(
    sample_project_root, sample_project,
):
    root = sample_project_root
    path = root / "project.json"
    save_project_file(sample_project, path)
    baseline = load_project_file(path)
    candidate = load_project_file(path)
    candidate.manual_removed_electrodes = {"007": ["O2"]}
    draft = prepare_setup_change(root, candidate, expected_project=baseline)
    assert not draft.changes
    sample_project.manual_removed_electrodes = {"008": ["C4"]}
    save_project_file(sample_project, path)
    with pytest.raises(ValueError, match="Reopen"):
        prepare_setup_change(root, candidate, expected_project=baseline)
    with pytest.raises(ValueError, match="changed after review"):
        commit_setup_change(
            root, candidate, draft, "", research_visits_by_version,
            save_version=False, completed_setup=False,
        )
    assert load_project_file(path).manual_removed_electrodes == {"008": ["C4"]}


def test_restore_verifies_the_displaced_tree_before_discard(
    sample_project_root, sample_project, monkeypatch,
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    prepare_change(root, sample_project)
    original = current_version(root)
    sample_project.conditions[0].name = "New setup"
    commit_change(root, sample_project, prepare_change(root, sample_project), "",
                  research_visits_by_version)
    current = current_version(root)
    draft = historical_draft(root, original.version_id)
    materialize = study_versions._materialize
    late = root / "stimuli" / "late.png"

    def copy_during_restore(*args, **kwargs):
        materialize(*args, **kwargs)
        late.write_bytes(b"unsaved stimulus")

    monkeypatch.setattr(study_versions, "_materialize", copy_during_restore)
    with pytest.raises(ValueError, match="stimuli changed"):
        restore_version(root, draft, "", research_visits_by_version)
    assert late.read_bytes() == b"unsaved stimulus"
    assert current_version(root) == current
    assert load_project_file(root / "project.json") == sample_project


def test_legacy_project_gains_participant_defaults_only_after_explicit_save(
    sample_project_root, sample_project,
):
    root = sample_project_root
    path = root / "project.json"
    payload = sample_project.model_dump(mode="json")
    payload["schema_version"] = "1.0.0"
    payload["settings"].pop("presentation")
    payload.pop("task_modules")
    original = json.dumps(payload).encode("utf-8")
    path.write_bytes(original)

    project = load_project_file(path)
    ensure_working_setup(root)
    assert project.participant_style is None
    assert not prepare_setup_change(root, project).changes
    project.participant_style = ParticipantStyle(background="#152637")
    draft = prepare_setup_change(root, project)
    assert draft.changes == ("Participant screen defaults added",)
    assert path.read_bytes() == original
    commit_setup_change(root, project, draft, "", research_visits_by_version, save_version=True)
    reopened = load_project_file(path)
    assert reopened == project and reopened.schema_version.value == "1.4.0"
    assert not prepare_setup_change(root, reopened).changes


@pytest.fixture
def survey_project(sample_project):
    module = make_post_questionnaire([
        make_yes_no_question("Did you see an image?", question_id="seen"),
        make_yes_no_question("Did you recognize it?", question_id="known"),
    ], task_id="survey")
    return apply_post_questionnaire(sample_project, module, ["faces"])


def test_layout_only_edits_require_review_and_keep_scientific_changes_visible(
    sample_project_root, survey_project,
):
    root, project = sample_project_root, survey_project
    save_project_file(project, root / "project.json")
    ensure_working_setup(root)
    initial = current_version(root)

    def visits(_root):
        return {initial.version_id: {"P001"}}

    step = project.task_modules[0].steps[0]
    step.screen_designs["seen"] = ScreenDesign(background="#152637")
    draft = prepare_setup_change(root, project)
    assert draft.changes == ("Participant layout for survey / questions / seen added",)
    with pytest.raises(ProtocolReviewRequired):
        commit_setup_change(root, project, draft, " ", visits, save_version=False)
    project.participant_style = ParticipantStyle(style=Style(bold=True))
    with pytest.raises(ValueError, match="changed after review"):
        commit_setup_change(root, project, draft, "Larger text", visits, save_version=False)
    assert current_version(root) == initial
    assert not load_project_file(root / "project.json").task_modules[0].steps[0].screen_designs

    reviewed = prepare_setup_change(root, project)
    assert "Participant screen defaults added" in reviewed.changes
    commit_setup_change(
        root, project, reviewed, "Pilot feedback", visits,
        save_version=False, completed_setup=False,
    )
    working = current_version(root)
    assert working.version_id != initial.version_id
    assert working.reason == "Pilot feedback" and working.changes == reviewed.changes
    assert not prepare_setup_change(root, project).changes

    project.participant_style = ParticipantStyle(style=Style(size=26))
    defaults_only = prepare_setup_change(root, project)
    assert defaults_only.changes == ("Participant screen defaults changed",)
    with pytest.raises(ProtocolReviewRequired):
        commit_setup_change(root, project, defaults_only, "", visits, save_version=True)
    step.screen_designs["seen"] = ScreenDesign(background="#637261")
    step.screen_designs["known"] = ScreenDesign(style=Style(bold=False))
    step.questions[0].prompt = "Did you notice a face?"
    mixed = prepare_setup_change(root, project)
    assert "Participant layout for survey / questions / seen changed" in mixed.changes
    assert "Participant layout for survey / questions / known added" in mixed.changes
    assert any("Did you notice a face?" in line for line in mixed.changes)
    assert not any("screen_designs" in line or "#637261" in line for line in mixed.changes)


def test_restore_and_fork_recover_participant_designs_without_upgrading_legacy_projects(
    sample_project_root, survey_project, tmp_path,
):
    root, project = sample_project_root, survey_project
    path = root / "project.json"
    save_project_file(project, path)
    legacy_bytes = path.read_bytes()
    assert b"participant_style" not in legacy_bytes and b"screen_designs" not in legacy_bytes
    project = load_project_file(path)
    save_project_file(project, path)
    assert path.read_bytes() == legacy_bytes
    assert not prepare_change(root, project).changes
    initial = current_version(root)
    original = read_version_protocol(root, initial.version_id)
    assert "participant_style" not in original

    def visits(_root):
        return {initial.version_id: {"P001"}}

    project.participant_style = ParticipantStyle(
        background="#283746", style=Style(family="Open Sans", padding=0),
    )
    step = project.task_modules[0].steps[0]
    step.screen_designs["known"] = ScreenDesign(style=Style(color="#abcdef", bold=False))
    # Imported studies can carry approved font and license files with their stimuli.
    fonts = participant_font_payloads(project, root)
    assert fonts
    for relative, content in fonts.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_bytes(content)
    draft = prepare_change(root, project)
    commit_change(root, project, draft, "Improve contrast", visits)
    styled = current_version(root)
    snapshot = read_version_protocol(root, styled.version_id)
    assert snapshot == draft.protocol
    assert snapshot["schema_version"] == original["schema_version"]
    assert snapshot["participant_style"]["style"]["padding"] == 0
    assert read_version_protocol(root, initial.version_id) == original

    rollback = historical_draft(root, initial.version_id)
    assert "Participant screen defaults removed" in rollback.changes
    assert "Participant layout for survey / questions / known removed" in rollback.changes
    with pytest.raises(ProtocolReviewRequired):
        restore_version(root, rollback, "", visits)
    unstyled = restore_version(root, rollback, "Return to original", visits)
    assert unstyled.participant_style is None
    assert not unstyled.task_modules[0].steps[0].screen_designs
    assert path.read_bytes() == legacy_bytes
    assert not any((root / relative).exists() for relative in fonts)

    saved = historical_draft(root, styled.version_id)
    clone = create_from_version(
        root, tmp_path, "Separate survey", saved, source_version_id=styled.version_id,
    )
    forked = load_project_file(clone / "project.json")
    assert get_study(clone).study_id != get_study(root).study_id
    assert load_project_file(path) == unstyled
    restored = restore_version(root, saved, "Restore contrast", visits)
    assert restored.participant_style == forked.participant_style == project.participant_style
    assert restored.task_modules == forked.task_modules == project.task_modules
    for relative, content in fonts.items():
        assert (root / relative).read_bytes() == (clone / relative).read_bytes() == content
    assert not prepare_setup_change(root, restored).changes
    assert read_version_protocol(root, styled.version_id) == snapshot


def test_save_restore_and_fork_exact_image_and_protocol(
    sample_project_root, sample_project, tmp_path
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    assert read_study(root) is None
    assert not prepare_change(root, sample_project).changes
    initial = current_version(root)
    name_version(root, initial.version_id, "Original")
    image = next((root / "stimuli").rglob("*.png"))
    first_image = image.read_bytes()
    image.write_bytes(b"replacement image")
    sample_project.settings.protocol.base_hz = 8
    draft = prepare_change(root, sample_project)
    assert any("Hz" in line and "8" in line for line in draft.changes)
    assert any(image.name in line for line in draft.changes)
    commit_change(
        root, sample_project, draft, "Changed after pilot feedback", research_visits_by_version
    )
    revised = current_version(root)
    assert revised.reason == "Changed after pilot feedback"
    assert not prepare_change(root, sample_project).changes
    assert len(list_versions(root)) == 2
    with pytest.raises(ValueError, match="changed during review"):
        commit_change(root, sample_project, draft, "stale review", research_visits_by_version)
    branch = historical_draft(root, revised.version_id)
    (root / "logs").mkdir(exist_ok=True)
    (root / "logs/private.txt").write_text("local only")
    set_collection_complete(root, True)
    clone = create_from_version(
        root, tmp_path, "Separate study", branch, source_version_id=revised.version_id
    )
    assert get_study(root).study_id in get_study(clone).created_from
    assert revised.version_id in get_study(clone).created_from
    assert get_study(clone).study_id != get_study(root).study_id
    assert not get_study(clone).collection_complete and not list((clone / "logs").iterdir())
    assert (clone / image.relative_to(root)).read_bytes() == b"replacement image"
    restored = restore_version(
        root,
        historical_draft(root, initial.version_id),
        "Return to original",
        research_visits_by_version,
    )
    assert restored.settings.protocol.base_hz != 8
    assert image.read_bytes() == first_image
    assert (root / "logs/private.txt").read_text() == "local only"
    assert get_study(root).collection_complete
    assert list_versions(root)[0].label == "Original"
    assert len(list_versions(root)) == 3


@pytest.mark.parametrize("action", ["setup", "review", "restore"])
def test_busy_version_commit_keeps_working_setup_and_stimuli(
    sample_project_root, sample_project, monkeypatch, action,
):
    root = sample_project_root
    project_file = root / "project.json"
    save_project_file(sample_project, project_file)
    prepare_change(root, sample_project)
    initial = current_version(root)
    image = next((root / "stimuli").rglob("*.png"))
    image.write_bytes(b"working edition")
    sample_project.conditions[0].name = "Working edition"
    if action == "restore":
        commit_change(root, sample_project, prepare_change(root, sample_project), "",
                      research_visits_by_version)
        draft = historical_draft(root, initial.version_id)
    elif action == "setup":
        draft = prepare_setup_change(root, sample_project)
    else:
        draft = prepare_change(root, sample_project)

    prior_project = project_file.read_bytes()
    versions = list_versions(root)
    objects = set((database_path(root).parent / "objects").iterdir())
    connect = sqlite3.connect

    def short_timeout(*args, **kwargs):
        return connect(*args, **{**kwargs, "timeout": 0.02})

    with closing(connect(database_path(root))) as reader:
        # A reader can coexist with the writer until SQLite needs an exclusive commit.
        reader.execute("BEGIN")
        reader.execute("SELECT version_id FROM versions").fetchall()
        monkeypatch.setattr(sqlite3, "connect", short_timeout)
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            if action == "restore":
                restore_version(root, draft, "", research_visits_by_version)
            elif action == "setup":
                commit_setup_change(root, sample_project, draft, "", research_visits_by_version,
                                    save_version=True)
            else:
                commit_change(root, sample_project, draft, "", research_visits_by_version)

    assert project_file.read_bytes() == prior_project
    assert image.read_bytes() == b"working edition"
    assert list_versions(root) == versions
    assert set((database_path(root).parent / "objects").iterdir()) == objects
    assert not list(database_path(root).parent.glob("project-before-save-*"))
    assert not list(database_path(root).parent.glob("unapplied-stimuli-*"))


@pytest.mark.parametrize("action", ["restore", "fork", "cancel"])
def test_blocked_stimulus_rollback_retains_unarchived_edits(
    sample_project_root, sample_project, tmp_path, monkeypatch, action,
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    prepare_change(root, sample_project)
    version = current_version(root)
    image = next((root / "stimuli").rglob("*.png"))
    image.write_bytes(b"unarchived edit")
    draft = (
        historical_draft(root, version.version_id) if action == "restore"
        else prepare_setup_change(root, sample_project, stimuli_changed=True)
    )
    private = database_path(root).parent
    assert not (private / "objects" / hashlib.sha256(image.read_bytes()).hexdigest()).exists()
    rename = Path.rename

    def busy_active_directory(path, target):
        if filesystem_path(target) == filesystem_path(root / "stimuli"):
            raise PermissionError("Stimulus installation is blocked")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", busy_active_directory)
    with pytest.raises(OSError) as error:
        if action == "restore":
            restore_version(root, draft, "", research_visits_by_version)
        elif action == "fork":
            create_from_version(root, tmp_path, "Copy", draft, restore_source_assets=True)
        else:
            keep_saved_stimuli(root, draft)
    (recovered,) = private.glob("unapplied-stimuli-*")
    assert str(recovered) in str(error.value)
    assert (recovered / image.relative_to(root / "stimuli")).read_bytes() == b"unarchived edit"
    assert current_version(root) == version
    assert not (tmp_path / "copy").exists()


@pytest.mark.parametrize("rollback_blocked", [False, True])
def test_version_save_on_volume_without_hard_links(
    sample_project_root, sample_project, monkeypatch, rollback_blocked,
):
    root = sample_project_root
    project_file = root / "project.json"
    save_project_file(sample_project, project_file)
    prepare_change(root, sample_project)
    prior_project = project_file.read_bytes()
    sample_project.conditions[0].name = "Review"
    draft = prepare_setup_change(root, sample_project)

    def unsupported_link(*_args):
        raise OSError("Volume does not support hard links")

    monkeypatch.setattr(os, "link", unsupported_link)
    if not rollback_blocked:
        commit_setup_change(root, sample_project, draft, "", research_visits_by_version,
                            save_version=True)
        assert load_project_file(project_file) == sample_project
        assert not list(database_path(root).parent.glob("project-before-save-*"))
        return

    def busy_restore(*_args):
        raise PermissionError("Project file is in use")

    connect = sqlite3.connect
    with closing(connect(database_path(root))) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT version_id FROM versions").fetchall()
        monkeypatch.setattr(sqlite3, "connect", lambda filename, **_: connect(filename, timeout=0))
        monkeypatch.setattr(study_versions, "_restore_project_file", busy_restore)
        with pytest.raises(OSError) as error:
            commit_setup_change(root, sample_project, draft, "", research_visits_by_version,
                                save_version=True)
    (recovery,) = database_path(root).parent.glob("project-before-save-*")
    assert recovery.read_bytes() == prior_project
    assert str(recovery) in str(error.value)
    assert len(list_versions(root)) == 1


def test_stimulus_swap_checks_lexical_entry_before_any_move(
    sample_project_root, sample_project, monkeypatch,
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    prepare_change(root, sample_project)
    live = filesystem_path(root / "stimuli")
    original_lstat = Path.lstat
    rename = Path.rename
    moves = []

    def linked_stimuli(path):
        if path == live:
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=0x400)
        return original_lstat(path)

    def record_move(source, target):
        moves.append((source, target))
        return rename(source, target)

    monkeypatch.setattr(Path, "lstat", linked_stimuli)
    monkeypatch.setattr(Path, "rename", record_move)
    with pytest.raises(ValueError, match="Linked stimulus paths"):
        with study_versions._install_stimuli(root, root / "replacement"):
            pytest.fail("Unexpected installation")
    assert not moves


def test_rollback_keeps_metadata_saved_by_another_editor(sample_project_root, sample_project):
    root = sample_project_root
    path = root / "project.json"
    save_project_file(sample_project, path)
    prior = path.read_bytes()
    prepare_change(root, sample_project)
    sample_project.conditions[0].name = "Edited condition"

    class BusyCommit:
        def commit(self):
            from fpvs_studio.core.project_service import rename_project
            rename_project(root, "Independent rename")
            raise sqlite3.OperationalError("database is locked")

    with pytest.raises(OSError, match="previous copy"):
        study_versions._save_project_and_revision(root, sample_project, BusyCommit())
    assert load_project_file(path).meta.name == "Independent rename"
    (backup,) = database_path(root).parent.glob("project-before-save-*")
    assert backup.read_bytes() == prior


def test_first_setup_save_captures_final_candidate_once(
    sample_project_root, sample_project, monkeypatch
):
    from fpvs_studio.core import study_versions
    from fpvs_studio.core.task_assets import copy_task_asset

    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    image = next((root / "stimuli").rglob("*.png"))
    scans = []
    original_scan = study_versions._assets

    def count_scans(*args, **kwargs):
        scans.append(args[0])
        return original_scan(*args, **kwargs)

    monkeypatch.setattr(study_versions, "_assets", count_scans)
    target = copy_task_asset(root, "memory", image)
    assert saved_version_count(root) == 0
    sample_project.conditions[0].name = "Edited during setup"
    draft = prepare_setup_change(root, sample_project)
    assert not scans
    commit_setup_change(
        root, sample_project, draft, "", research_visits_by_version, save_version=False
    )
    assert scans == [root]
    (only,) = list_versions(root)
    assert (
        read_version_protocol(root, only.version_id)["conditions"][0]["name"]
        == "Edited during setup"
    )
    assert accepted_stimulus_digests(root)[target] == hashlib.sha256(image.read_bytes()).hexdigest()


def test_skip_save_and_unchanged_save_do_not_read_stimuli(
    sample_project_root, sample_project, monkeypatch
):
    from fpvs_studio.core import study_versions

    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    commit_setup_change(
        root,
        sample_project,
        prepare_setup_change(root, sample_project),
        "",
        research_visits_by_version,
        save_version=False,
    )
    first = current_version(root)
    with monkeypatch.context() as guard:
        guard.setattr(study_versions, "_assets", lambda *_: pytest.fail("unexpected stimulus scan"))
        sample_project.settings.protocol.base_hz = 8
        draft = prepare_setup_change(root, sample_project)
        commit_setup_change(
            root,
            sample_project,
            draft,
            "Changed after collection",
            research_visits_by_version,
            save_version=False,
        )
        working = current_version(root)
        assert working.version_id != first.version_id
        assert working in list_working_revisions(root)
        assert working.reason == "Changed after collection"
        unchanged = prepare_setup_change(root, sample_project)
        assert not unchanged.changes
        commit_setup_change(
            root, sample_project, unchanged, "", research_visits_by_version, save_version=True
        )
        assert current_version(root) == working
        assert list_versions(root) == [first]
        with pytest.raises(ValueError, match="changed during review"):
            commit_setup_change(
                root, sample_project, draft, "", research_visits_by_version, save_version=False
            )

    rollback = historical_draft(root, first.version_id)
    assert rollback.changes
    restored = restore_version(root, rollback, "", research_visits_by_version)
    assert restored.settings.protocol.base_hz != 8
    assert len(list_versions(root)) == 2


@pytest.mark.parametrize("save_version", [True, False])
def test_inline_review_then_final_save_preserves_decision(
    sample_project_root, sample_project, save_version
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    commit_setup_change(
        root,
        sample_project,
        prepare_setup_change(root, sample_project),
        "",
        research_visits_by_version,
        save_version=True,
    )
    sample_project.settings.protocol.base_hz = 10
    draft = prepare_setup_change(root, sample_project)

    def visits(_root):
        return {"first": {"P001"}}

    with pytest.raises(ProtocolReviewRequired):
        commit_setup_change(
            root, sample_project, draft, "", visits, save_version=False, completed_setup=False
        )
    reason = "Reviewed after an early visit"
    commit_setup_change(
        root, sample_project, draft, reason, visits, save_version=False, completed_setup=False
    )
    assert has_pending_setup_save(root)
    assert saved_version_count(root) == 1
    final = prepare_setup_change(root, sample_project)
    assert not final.changes
    commit_setup_change(root, sample_project, final, "", visits, save_version=save_version)
    assert not has_pending_setup_save(root)
    assert saved_version_count(root) == 1 + save_version
    assert current_version(root).reason == reason


def test_working_setup_before_first_save_creates_no_snapshot(sample_project_root, sample_project):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    assert saved_version_count(root) == 0 and list_versions(root) == []
    assert not (root / ".fpvs-study").exists()
    ensure_working_setup(root)
    initial = current_version(root)
    assert initial is not None and saved_version_count(root) == 0
    assert not (root / ".fpvs-study/objects").exists()
    sample_project.conditions[0].name = "Inline edit"
    draft = prepare_setup_change(root, sample_project)
    commit_setup_change(
        root,
        sample_project,
        draft,
        "Reviewed",
        research_visits_by_version,
        save_version=False,
        completed_setup=False,
    )
    assert not (root / ".fpvs-study/objects").exists()
    assert has_pending_setup_save(root) and saved_version_count(root) == 0
    commit_setup_change(
        root,
        sample_project,
        prepare_setup_change(root, sample_project),
        "",
        research_visits_by_version,
        save_version=False,
    )
    assert saved_version_count(root) == 1
    assert not has_pending_setup_save(root)


def test_first_review_detects_external_changes_since_legacy_inspection(
    sample_project_root,
    sample_project,
):
    from fpvs_studio.preprocessing.inspection import inspect_source_directory
    from fpvs_studio.preprocessing.manifest import (
        create_empty_manifest,
        inspection_summary_to_manifest_set,
        upsert_manifest_set,
        write_stimulus_manifest,
    )

    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    pool = sample_project.stimulus_sets[0]
    inspected = inspect_source_directory(root / pool.source_dir, relative_prefix=pool.source_dir)
    manifest = upsert_manifest_set(
        create_empty_manifest(sample_project.meta.project_id),
        inspection_summary_to_manifest_set(set_id=pool.set_id, summary=inspected),
    )
    write_stimulus_manifest(root, manifest)
    original, missing = inspected.files[:2]
    (root / original.relative_path).write_bytes(b"externally replaced")
    (root / missing.relative_path).unlink()
    draft = prepare_change(root, sample_project)
    assert set(draft.changes) == {
        f"Stimulus replaced: {original.relative_path.removeprefix('stimuli/')}",
        f"Stimulus removed: {missing.relative_path.removeprefix('stimuli/')}",
    }


def test_review_is_read_only_and_restore_does_not_archive_skipped_media(
    sample_project_root, sample_project, tmp_path
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    first = prepare_setup_change(root, sample_project)
    assert not (root / ".fpvs-study").exists()
    commit_setup_change(
        root, sample_project, first, "", research_visits_by_version, save_version=True
    )
    checkpoint = current_version(root)
    image = next((root / "stimuli").rglob("*.png"))
    before = image.read_bytes()
    changed_bytes = b"unique uncheckpointed working bytes"
    image.write_bytes(changed_bytes)
    sample_project.conditions[0].name = "Working edits"
    draft = prepare_setup_change(root, sample_project, stimuli_changed=True)
    commit_setup_change(
        root, sample_project, draft, "", research_visits_by_version, save_version=False
    )
    skipped_digest = hashlib.sha256(changed_bytes).hexdigest()
    skipped_object = root / ".fpvs-study/objects" / skipped_digest
    assert not skipped_object.exists()
    history = historical_draft(root, checkpoint.version_id)
    branch = create_from_version(
        root, tmp_path, "Copied checkpoint", history, source_version_id=checkpoint.version_id
    )
    assert (branch / image.relative_to(root)).read_bytes() == before
    assert image.read_bytes() == changed_bytes
    restore_version(root, history, "", research_visits_by_version)
    assert image.read_bytes() == before and not skipped_object.exists()


def test_inline_edits_back_to_completed_working_setup_need_no_checkpoint(
    sample_project_root, sample_project
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")

    def accept(rate, *, final):
        sample_project.settings.protocol.base_hz = rate
        commit_setup_change(
            root,
            sample_project,
            prepare_setup_change(root, sample_project),
            "",
            research_visits_by_version,
            save_version=False,
            completed_setup=final,
        )

    accept(6, final=True)
    accept(7, final=True)
    accept(8, final=False)
    assert has_pending_setup_save(root)
    accept(7, final=False)
    assert not has_pending_setup_save(root)
    accept(6, final=False)
    assert has_pending_setup_save(root)


def test_setup_capture_rejects_second_external_edit_after_launch_review(
    sample_project_root, sample_project
):
    from fpvs_studio.core.run_stimulus_identity import verify_run_stimuli

    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    commit_setup_change(
        root,
        sample_project,
        prepare_setup_change(root, sample_project),
        "",
        research_visits_by_version,
        save_version=True,
    )
    version = current_version(root).version_id
    path = next((root / "stimuli").rglob("*.png"))
    relative = path.relative_to(root).as_posix()
    verify_run_stimuli(root, version, {relative: hashlib.sha256(path.read_bytes()).hexdigest()})
    path.write_bytes(b"change seen at launch")
    with pytest.raises(ValueError):
        verify_run_stimuli(root, version, {relative: hashlib.sha256(path.read_bytes()).hexdigest()})
    draft = prepare_setup_change(root, sample_project)
    assert any(relative in change for change in draft.changes)
    path.write_bytes(b"changed again during review")
    with pytest.raises(ValueError, match="changed after review"):
        commit_setup_change(
            root, sample_project, draft, "", research_visits_by_version, save_version=True
        )
    assert saved_version_count(root) == 1 and current_version(root).version_id == version


def test_fork_changed_draft_keeps_original_bytes(sample_project_root, sample_project, tmp_path):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    prepare_change(root, sample_project)
    original = current_version(root)
    image = next((root / "stimuli").rglob("*.png"))
    before = image.read_bytes()
    image.write_bytes(b"candidate")
    draft = prepare_change(root, sample_project)
    fork = create_from_version(root, tmp_path, "New cohort", draft, restore_source_assets=True)
    assert image.read_bytes() == before
    assert (fork / image.relative_to(root)).read_bytes() == b"candidate"
    assert current_version(root) == original


def test_published_study_survives_reader_of_original_history(
    sample_project_root, sample_project, tmp_path, monkeypatch,
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    prepare_change(root, sample_project)
    draft = historical_draft(root, current_version(root).version_id)
    target = tmp_path / "new-cohort"
    rename = Path.rename
    with closing(sqlite3.connect(database_path(root))) as reader:
        def observe_publication(source, destination):
            result = rename(source, destination)
            if destination == target:
                (target / "logs/review.txt").write_bytes(b"independent work")
                reader.execute("BEGIN")
                reader.execute("SELECT version_id FROM versions").fetchall()
            return result

        monkeypatch.setattr(Path, "rename", observe_publication)
        assert create_from_version(root, tmp_path, "New cohort", draft) == target
    assert (target / "logs/review.txt").read_bytes() == b"independent work"


def test_collecting_checkpoint_discovers_external_changes_for_next_save(
    sample_project_root, sample_project
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    commit_setup_change(root, sample_project, prepare_setup_change(root, sample_project), "",
                        research_visits_by_version, save_version=True)
    sample_project.conditions[0].name = "New condition name"
    image = next((root / "stimuli").rglob("*.png"))
    image.write_bytes(b"new after collection")
    key = hashlib.sha256(image.read_bytes()).hexdigest()
    draft = prepare_setup_change(root, sample_project)
    assert not any(image.name in change for change in draft.changes)

    def visits(_root):
        return {"first": {"P001"}}

    with pytest.raises(ProtocolReviewRequired, match="Save again"):
        commit_setup_change(root, sample_project, draft, "Reviewed name", visits, save_version=True)
    assert saved_version_count(root) == 1
    assert not (root / ".fpvs-study/objects" / key).exists()
    review = prepare_setup_change(root, sample_project)
    assert dict(review.observed_changes) == {image.relative_to(root).as_posix(): key}
    commit_setup_change(
        root, sample_project, review, "Reviewed name and image", visits, save_version=False
    )
    assert saved_version_count(root) == 1 and not (root / ".fpvs-study/objects" / key).exists()
    assert accepted_stimulus_digests(root)[image.relative_to(root).as_posix()] == key


def test_unreviewed_asset_change_keeps_settings_and_history(sample_project_root, sample_project):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    prepare_change(root, sample_project)
    before = load_project_file(root / "project.json")
    sample_project.conditions[0].name = "Revised"
    draft = prepare_change(root, sample_project)
    next((root / "stimuli").rglob("*.png")).write_bytes(b"changed during review")
    with pytest.raises(ValueError, match="changed after review"):
        commit_change(root, sample_project, draft, "Already reviewed", research_visits_by_version)
    assert load_project_file(root / "project.json") == before
    assert len(list_versions(root)) == 1


def test_cancel_after_external_replacement_preserves_both_files(
    sample_project_root, sample_project
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    prepare_change(root, sample_project)
    image = next((root / "stimuli").rglob("*.png"))
    original = image.read_bytes()
    image.write_bytes(b"outside edit")
    draft = prepare_change(root, sample_project)
    recovered = keep_saved_stimuli(root, draft)
    assert (recovered / image.relative_to(root / "stimuli")).read_bytes() == b"outside edit"
    assert image.read_bytes() == original
    assert len(list_versions(root)) == 1


def test_study_state_survives_long_project_path(tmp_path, sample_project):
    root = tmp_path / ("first" * 20) / ("second" * 20)
    save_project_file(sample_project, root / "project.json")
    state = get_study(root)
    assert read_study(root) == state


def test_manifest_refresh_is_not_a_protocol_edit(sample_project_root, sample_project):
    from fpvs_studio.preprocessing.manifest import create_empty_manifest, write_stimulus_manifest

    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    write_stimulus_manifest(root, create_empty_manifest(sample_project.meta.project_id))
    prepare_change(root, sample_project)
    write_stimulus_manifest(root, create_empty_manifest(sample_project.meta.project_id))
    assert not prepare_change(root, sample_project).changes


def test_same_size_image_replacement_with_original_timestamp_is_detected(
    sample_project_root, sample_project
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    image = next((root / "stimuli").rglob("*.png"))
    image.write_bytes(b"AAAA")
    stamp = image.stat()
    prepare_change(root, sample_project)
    image.write_bytes(b"BBBB")
    os.utime(image, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert any(image.name in line for line in prepare_change(root, sample_project).changes)


def _on_stimulus_read(monkeypatch, image, change, *, repeat=False):
    original_open = Path.open
    changed = False

    def open_file(path, mode="r", *args, **kwargs):
        stream = original_open(path, mode, *args, **kwargs)
        if mode == "rb" and path in (image, filesystem_path(image)):
            read = stream.read

            def read_then_change(*args):
                nonlocal changed
                block = read(*args)
                if block and (repeat or not changed):
                    changed = True
                    change()
                return block

            stream.read = read_then_change
        return stream

    monkeypatch.setattr(Path, "open", open_file)


@pytest.mark.parametrize(
    ("relative", "retime_access_only"),
    [
        ("original-images/base/item.jpg", True),
        ("derived/base/gray/item.png", False),
    ],
)
def test_first_baseline_accepts_timestamp_change_when_stimulus_bytes_match(
    sample_project_root, sample_project, monkeypatch, relative, retime_access_only
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    image = root / "stimuli" / relative
    image.parent.mkdir(parents=True, exist_ok=True)
    contents = b"same stimulus before and after the timestamp update"
    image.write_bytes(contents)
    stamp = image.stat()
    modified = stamp.st_mtime_ns if retime_access_only else stamp.st_mtime_ns - 60_000_000_000
    retimed = False

    def update_timestamps():
        nonlocal retimed
        os.utime(image, ns=(stamp.st_atime_ns + 60_000_000_000, modified))
        retimed = True

    _on_stimulus_read(monkeypatch, image, update_timestamps)

    draft = prepare_change(root, sample_project)

    assert retimed and image.stat().st_mtime_ns == modified
    assert not draft.changes
    assert len(list_versions(root)) == 1
    digest = hashlib.sha256(contents).hexdigest()
    assert draft.assets[relative] == digest
    assert (root / ".fpvs-study" / "objects" / digest).read_bytes() == contents


def test_constant_metadata_activity_does_not_leave_a_reusable_digest(
    sample_project_root, sample_project, monkeypatch
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    image = next((root / "stimuli").rglob("*.png"))
    stamp = image.stat()
    reads = 0

    def retime():
        nonlocal reads
        reads += 1
        os.utime(image, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + reads * 60_000_000_000))

    _on_stimulus_read(monkeypatch, image, retime, repeat=True)
    assert not prepare_change(root, sample_project).changes
    before = reads
    assert not prepare_change(root, sample_project).changes
    assert reads > before > 0
    assert len(list_versions(root)) == 1


@pytest.mark.parametrize("stamp_available", [True, False])
def test_first_baseline_rejects_mixed_stimulus_then_retries_cleanly(
    sample_project_root, sample_project, monkeypatch, stamp_available
):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    image = next((root / "stimuli").rglob("*.png"))
    block = 1024 * 1024
    image.write_bytes(b"A" * (2 * block))
    stamp = image.stat()
    replacement = b"B" * (2 * block)

    def replace_contents():
        image.write_bytes(replacement)
        os.utime(image, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))

    if not stamp_available:
        monkeypatch.setattr("fpvs_studio.core.study_versions._asset_stamp", lambda *_: None)
    _on_stimulus_read(monkeypatch, image, replace_contents)
    with pytest.raises(ValueError, match="Stimulus changed during review"):
        prepare_change(root, sample_project)
    assert current_version(root) is None
    objects = root / ".fpvs-study" / "objects"
    assert not (objects / hashlib.sha256(b"A" * block + b"B" * block).hexdigest()).exists()
    assert not list(objects.glob("*.tmp"))

    draft = prepare_change(root, sample_project)
    digest = draft.assets[image.relative_to(root / "stimuli").as_posix()]
    assert (objects / digest).read_bytes() == replacement


def test_data_arriving_after_review_requires_a_reason(sample_project_root, sample_project):
    root = sample_project_root
    save_project_file(sample_project, root / "project.json")
    sample_project.settings.protocol.base_hz = 8
    draft = prepare_change(root, sample_project)
    directory = root / "logs/.participant-results"
    directory.mkdir(parents=True)
    (directory / "partial.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "participant_number": "P001",
                "runs": [{"completed_frames": 3}],
            }
        )
    )
    with pytest.raises(ProtocolReviewRequired):
        commit_change(root, sample_project, draft, "", research_visits_by_version)
    assert len(list_versions(root)) == 1


def test_real_partial_records_activate_protection(sample_project_root):
    root = sample_project_root
    directory = root / "logs/.participant-results"
    directory.mkdir(parents=True)
    for index, (frames, test, pilot) in enumerate(
        [(0, False, False), (10, True, False), (3, False, True), (1, "false", False)]
    ):
        record = {
            "schema_version": 1,
            "participant_number": str(index),
            "session_id": f"s{index}",
            "participant_session_number": 1,
            "protocol_version_id": "first",
            "test_mode": test,
            "pilot_mode": pilot,
            "finalized": False,
            "runs": [{"run_id": "r", "aborted": True, "completed_frames": frames}],
        }
        (directory / f"{index}.json").write_text(json.dumps(record))
    assert research_visits_by_version(root) == {"first": {"3 · 1"}}


def test_legacy_admin_ids_do_not_activate_version_protection(tmp_path):
    directory = tmp_path / "logs/.participant-results"
    directory.mkdir(parents=True)
    (directory / "admin.json").write_text(json.dumps({
        "schema_version": 1, "participant_number": "0", "session_id": "admin",
        "test_mode": False, "protocol_version_id": "first",
        "runs": [{"run_id": "run", "completed_frames": 1}],
    }))
    (directory.parent / "session_condition_history.csv").write_text(
        "participant_number,session_id,completed_frames\n00,second,12\n000,research,1\n"
    )
    assert research_visits_by_version(tmp_path) == {"": {"000 · research"}}
