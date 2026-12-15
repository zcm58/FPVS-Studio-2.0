"""Participant appearance must survive transfer without trusting a foreign font."""

from __future__ import annotations

import hashlib
import json
import zipfile

import pytest

import fpvs_studio.core.participant_portability as portability
from fpvs_studio.assets import bundled_task_font_path
from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.library_publish import prepare_library_bundle
from fpvs_studio.core.participant_design import ElementLayout, ParticipantStyle, ScreenDesign
from fpvs_studio.core.participant_portability import (
    FONT_DIGESTS,
    FONT_DIRECTORY,
    FONT_PATH,
    LICENSE_PATH,
    participant_font_families,
    validate_participant_fonts,
)
from fpvs_studio.core.participant_screen import Style
from fpvs_studio.core.post_questions import make_post_questionnaire, make_yes_no_question
from fpvs_studio.core.project_bundle import (
    BUNDLE_MANIFEST_FILENAME,
    ProjectBundleError,
    export_project_bundle,
    import_project_bundle,
    validate_project_bundle,
)
from fpvs_studio.core.serialization import load_project_file, model_to_json, save_project_file
from fpvs_studio.core.task_models import TaskBinding, TaskFontFamily
from fpvs_studio.preprocessing.inspection import inspect_source_directory
from fpvs_studio.preprocessing.manifest import (
    create_empty_manifest,
    inspection_summary_to_manifest_set,
    write_stimulus_manifest,
)

PICTURE = "stimuli/task-assets/survey/leaf.png"


@pytest.fixture
def study(sample_project, sample_project_root):
    root = sample_project_root
    manifest = create_empty_manifest(sample_project.meta.project_id)
    for pool in sample_project.stimulus_sets:
        summary = inspect_source_directory(root / pool.source_dir, relative_prefix=pool.source_dir)
        manifest.sets.append(inspection_summary_to_manifest_set(
            set_id=pool.set_id, summary=summary,
        ))
    write_stimulus_manifest(root, manifest)
    picture = root / PICTURE
    picture.parent.mkdir(parents=True)
    picture.write_bytes((root / "stimuli/original-images/base-set/base-set-01.png").read_bytes())
    question = make_yes_no_question("Remember this picture?", question_id="seen")
    question.options[0].image_path = PICTURE
    task = make_post_questionnaire([question], task_id="survey")
    task.steps[0].screen_designs["seen"] = ScreenDesign(
        elements={"question": ElementLayout(style=Style(family="Open Sans", size=22))},
    )
    sample_project.task_modules = [task]
    sample_project.conditions[0].post_task_bindings = [TaskBinding(task_id=task.task_id)]
    save_project_file(sample_project, root / "project.json")
    return root


def _plan(root):
    return model_to_json(compile_session_plan(
        load_project_file(root / "project.json"), project_root=root, refresh_hz=60,
        random_seed=311, session_id="portable",
    ))


def _rewrite(bundle, change):
    """Re-sign all ordinary digest records so only independent checks can reject it."""
    with zipfile.ZipFile(bundle) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(files.pop(BUNDLE_MANIFEST_FILENAME))
    change(files, manifest)
    manifest["files"] = [
        {"path": name, "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        for name, data in files.items()
    ]
    with zipfile.ZipFile(bundle, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr(BUNDLE_MANIFEST_FILENAME, json.dumps(manifest))


@pytest.mark.parametrize("library", [False, True])
def test_styled_question_and_media_travel_without_a_template_library(tmp_path, study, library):
    bundle = tmp_path / "portable.fpvsbundle"
    baseline = _plan(study)
    source = load_project_file(study / "project.json")
    assert participant_font_families(source) == {"Arial", "Open Sans"}
    original = (study / "project.json").read_bytes()
    if library:
        report = prepare_library_bundle(study, bundle)
        assert FONT_DIGESTS.keys() <= set(report.included_paths)
    else:
        export_project_bundle(study, bundle)
    assert (study / "project.json").read_bytes() == original
    assert not (study / FONT_DIRECTORY).exists()
    assert validate_project_bundle(bundle).participant_fonts == "open-sans-v1"
    study.rename(tmp_path / "moved")
    result = import_project_bundle(bundle, tmp_path / "receiver", library_safe=library)
    root = result.project_root
    assert result.project.task_modules == source.task_modules
    assert (root / PICTURE).read_bytes() == (tmp_path / "moved" / PICTURE).read_bytes()
    font = bundled_task_font_path("Open Sans")
    assert font and (root / FONT_PATH).read_bytes() == font.read_bytes()
    assert "SIL OPEN FONT LICENSE Version 1.1" in (root / LICENSE_PATH).read_text("utf-8")
    validate_participant_fonts(result.project, root)
    if not library:
        assert _plan(root) == baseline
    again = tmp_path / "again.fpvsbundle"
    export_project_bundle(root, again, project_name="Copy", library_safe=library)
    assert validate_project_bundle(again).participant_fonts == "open-sans-v1"


@pytest.mark.parametrize("level", ["project", "step", "screen", "element"])
def test_approved_font_at_each_level_and_local_only_export_error(tmp_path, study, level):
    project = load_project_file(study / "project.json")
    step = project.task_modules[0].steps[0]
    step.screen_designs.clear()
    style = Style(family="Open Sans")
    if level == "project":
        project.participant_style = ParticipantStyle(style=style)
    elif level == "step":
        step.font_family = TaskFontFamily.OPEN_SANS
    elif level == "screen":
        step.screen_designs["seen"] = ScreenDesign(style=style)
    else:
        step.screen_designs["seen"] = ScreenDesign(
            elements={"question": ElementLayout(style=style)},
        )
    save_project_file(project, study / "project.json")
    bundle = tmp_path / "portable.fpvsbundle"
    assert export_project_bundle(study, bundle).participant_fonts == "open-sans-v1"
    before = bundle.read_bytes()
    local = Style(family="Lab Sans")
    if level == "project":
        project.participant_style = ParticipantStyle(style=local)
    elif level == "screen":
        step.screen_designs["seen"] = ScreenDesign(style=local)
    else:
        step.screen_designs["seen"] = ScreenDesign(
            elements={"question": ElementLayout(style=local)},
        )
    save_project_file(project, study / "project.json")
    restored = load_project_file(study / "project.json")
    assert "Lab Sans" in participant_font_families(restored)
    with pytest.raises(ProjectBundleError, match="Lab Sans.*Arial or Open Sans"):
        export_project_bundle(study, bundle)
    assert bundle.read_bytes() == before


def test_legacy_study_without_archived_fonts_and_arial_only_reexport(tmp_path, study):
    bundle = tmp_path / "study.fpvsbundle"
    export_project_bundle(study, bundle)
    installed = import_project_bundle(bundle, tmp_path / "first")

    def old_format(files, manifest):
        del manifest["participant_fonts"]
        for relative in FONT_DIGESTS:
            del files[relative]

    _rewrite(bundle, old_format)
    legacy = import_project_bundle(bundle, tmp_path / "second", library_safe=True)
    assert legacy.project == installed.project
    validate_participant_fonts(legacy.project, legacy.project_root)
    installed.project.task_modules[0].steps[0].screen_designs.clear()
    save_project_file(installed.project, installed.project_root / "project.json")
    assert export_project_bundle(installed.project_root, bundle).participant_fonts is None
    with zipfile.ZipFile(bundle) as archive:
        assert not FONT_DIGESTS.keys() & set(archive.namelist())
        assert "participant_fonts" not in json.loads(archive.read(BUNDLE_MANIFEST_FILENAME))
    assert (installed.project_root / FONT_PATH).is_file()


@pytest.mark.parametrize("library", [False, True])
@pytest.mark.parametrize(("change", "message"), [
    (lambda files, meta: files.pop(PICTURE), "missing"),
    (lambda files, meta: files.update({PICTURE: b"invalid"}), "stimulus validation"),
    (lambda files, meta: files.pop(FONT_PATH), "Open Sans"),
    (lambda files, meta: files.pop(LICENSE_PATH), "Open Sans"),
    (lambda files, meta: files.update({FONT_PATH: b"fake"}), "Open Sans"),
    (lambda files, meta: files.update({LICENSE_PATH: b"fake"}), "Open Sans"),
    (lambda files, meta: meta.pop("participant_fonts"), "Open Sans"),
    (lambda files, meta: meta.update(participant_fonts="open-sans-v2"), "manifest"),
    (lambda files, meta: files.update({"stimuli/other.TTF": b"fake"}), "unsupported font"),
    (lambda files, meta: files.update({FONT_DIRECTORY + "/x.txt": b"fake"}), "unsupported font"),
])
def test_import_rejects_missing_or_unapproved_media_before_install(
    tmp_path, study, library, change, message,
):
    bundle = tmp_path / "unsafe.fpvsbundle"
    export_project_bundle(study, bundle)
    _rewrite(bundle, change)
    receiver = tmp_path / "receiver"
    with pytest.raises(ProjectBundleError, match=message):
        import_project_bundle(bundle, receiver, library_safe=library)
    assert not (receiver / study.name).exists()


@pytest.mark.parametrize("relative", [FONT_PATH, LICENSE_PATH])
def test_detects_modified_project_copies_before_launch_and_reexport(tmp_path, study, relative):
    bundle = tmp_path / "study.fpvsbundle"
    export_project_bundle(study, bundle)
    installed = import_project_bundle(bundle, tmp_path / "receiver")
    (installed.project_root / relative).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="Open Sans"):
        validate_participant_fonts(installed.project, installed.project_root)
    with pytest.raises(ProjectBundleError, match="Open Sans"):
        export_project_bundle(installed.project_root, bundle)


def test_never_uses_modified_application_fonts_or_an_installed_alternative(
    tmp_path, study, monkeypatch,
):
    fake = tmp_path / "OpenSans-Regular.ttf"
    fake.write_bytes(b"not the approved font")
    monkeypatch.setattr(portability, "bundled_task_font_path", lambda family: fake)
    with pytest.raises(ValueError, match="Unrecognized Open Sans"):
        validate_participant_fonts(load_project_file(study / "project.json"), study)
    with pytest.raises(ProjectBundleError, match="Unrecognized Open Sans"):
        export_project_bundle(study, tmp_path / "unsafe.fpvsbundle")


def test_library_rejects_unreferenced_fonts_even_when_approved(tmp_path, study):
    bundle = tmp_path / "unsafe.fpvsbundle"
    export_project_bundle(study, bundle)

    def remove_references(files, manifest):
        project = load_project_file(study / "project.json")
        project.task_modules[0].steps[0].screen_designs.clear()
        files["project.json"] = model_to_json(project).encode("utf-8")

    _rewrite(bundle, remove_references)
    with pytest.raises(ProjectBundleError, match="unused Open Sans"):
        validate_project_bundle(bundle)
