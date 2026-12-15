"""Local participant layouts stay independent of task content and project files."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest

from fpvs_studio.core import screen_templates
from fpvs_studio.core.participant_design import ElementLayout, ScreenDesign
from fpvs_studio.core.participant_screen import Box, Style
from fpvs_studio.core.paths import templates_dir
from fpvs_studio.core.screen_templates import (
    ScreenTemplate,
    copy_screen_template,
    list_screen_templates,
    save_screen_template,
    slot_keys,
)


def _sample(name="Indigo"):
    return ScreenTemplate.create(
        name, exact=False, roles=("question", "choice", "choice", "submit"),
        design=ScreenDesign(
            background="#252E46", style=Style(family="Open Sans"), columns=2,
            panels=("panel-1",), elements={
                "option-2": ElementLayout(style=Style(bold=True, family="Arial"), layer=4),
                "submit": ElementLayout(box=Box(x=640, y=480, width=220, height=70)),
                "panel-1": ElementLayout(box=Box(x=0, y=0, width=900, height=540)),
            },
        ),
    )


def _file(root: Path, template: ScreenTemplate) -> Path:
    return templates_dir(root) / "participant-screens" / template.template_id / "template.json"


def test_library_is_lazy_and_independent_of_caller_and_sibling_copies(tmp_path):
    assert not list_screen_templates(tmp_path).templates
    assert not list(tmp_path.iterdir())
    draft = _sample("  Indigo  ")
    saved = save_screen_template(tmp_path, draft)
    assert saved.name == "Indigo"
    path = _file(tmp_path, saved)
    assert ScreenTemplate.model_validate_json(path.read_bytes()) == saved
    draft.design.elements.clear()
    assert "option-2" in saved.design.elements
    clone = copy_screen_template(tmp_path, saved, "Bleu d’été")
    assert clone.template_id != saved.template_id
    assert clone.design == saved.design and clone.design.elements is not saved.design.elements
    catalog = list_screen_templates(tmp_path)
    assert not catalog.issues and catalog.templates == (clone, saved)
    clone.design.elements.clear()
    assert list_screen_templates(tmp_path) == catalog
    assert not (tmp_path / "project.json").exists()


def test_no_silent_duplicate_name_or_overwrite(tmp_path):
    original = save_screen_template(tmp_path, _sample())
    path = _file(tmp_path, original)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="already"):
        copy_screen_template(tmp_path, original, " INDiGO ")
    with pytest.raises(FileExistsError):
        save_screen_template(tmp_path, original.model_copy(update={"name": "New label"}))
    assert path.read_bytes() == before
    assert list_screen_templates(tmp_path).templates == (original,)


def test_failed_publication_retains_existing_templates(tmp_path, monkeypatch):
    existing = save_screen_template(tmp_path, _sample())

    def fail(*args):
        raise PermissionError("read-only")

    monkeypatch.setattr(screen_templates, "atomic_text_write", fail)
    with pytest.raises(PermissionError, match="read-only"):
        copy_screen_template(tmp_path, existing, "Copy")
    catalog = list_screen_templates(tmp_path)
    assert catalog.templates == (existing,) and not catalog.issues


@pytest.mark.parametrize("bad", ["", "    ", "one\ntwo", "a\0b", "x" * 101])
def test_names_are_bounded_and_single_line(bad):
    with pytest.raises(ValueError):
        _sample(bad)


@pytest.mark.parametrize("fields", [
    {"schema_version": "2.0.0"}, {"template_id": "../other"},
    {"template_id": "a" * 32}, {"extra": "javascript:alert(1)"},
    {"roles": ["question", "question", "submit"]}, {"roles": ["option-iris", "submit"]},
    {"roles": ["heading"]}, {"exact": 1},
    {"design": {"elements": {"question": {"source": "file:///unexpected.qml"}}}},
    {"design": {"elements": {"option-3": {"layer": 1}}}},
    {"design": {"elements": {"private-data": {"style": {"size": 18}}}}},
    {"design": {"style": {"family": "Unbundled Font"}}},
    {"design": {"elements": {"submit": {"style": {"family": "C:/font.ttf"}}}}},
    {"design": {"panels": ["prompt"], "elements": {
        "prompt": {"box": {"x": 0, "y": 0, "width": 10, "height": 20}},
    }}},
])
def test_strict_templates_reject_unsupported_content(fields):
    payload = _sample().model_dump(mode="json")
    payload.update(fields)
    with pytest.raises(ValueError):
        ScreenTemplate.model_validate_json(json.dumps(payload))


def test_invalid_entry_or_oversize_does_not_block_other_layouts(tmp_path):
    valid = save_screen_template(tmp_path, _sample())
    library = _file(tmp_path, valid).parent.parent
    entries = [
        b"{", b"\xff", valid.model_dump_json().encode(),
        b" " * (screen_templates._MAX_BYTES + 1),
    ]
    files = []
    for entry in entries:
        path = library / uuid4().hex / "template.json"
        path.parent.mkdir()
        path.write_bytes(entry)
        files.append(path)
    catalog = list_screen_templates(tmp_path)
    assert catalog.templates == (valid,)
    assert len(catalog.issues) == len(entries)
    clone = copy_screen_template(tmp_path, valid, "Zinc")
    assert list_screen_templates(tmp_path).templates == (valid, clone)
    assert [p.read_bytes() for p in files] == entries


def test_linked_library_cannot_publish_outside_the_studio_root(tmp_path):
    studio = tmp_path / "studio"
    external = tmp_path / "external"
    external.mkdir()
    directory = templates_dir(studio)
    directory.mkdir(parents=True)
    try:
        (directory / "participant-screens").symlink_to(external, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("This account cannot create directory links.")
    with pytest.raises(ValueError, match="escapes"):
        save_screen_template(studio, _sample())
    assert not list(external.iterdir())


def test_invalid_snapshot_cannot_escape_by_identity(tmp_path):
    tampered = _sample().model_copy(update={"template_id": "../elsewhere"})
    with pytest.raises(ValueError):
        save_screen_template(tmp_path, tampered)
    assert not list(tmp_path.iterdir())


def test_role_mapping_uses_authored_order_for_repeated_controls():
    assert slot_keys((
        "word", "circle", "picture", "picture-choice", "choice", "circle-choice", "submit",
    )) == (*(f"option-{i + 1}" for i in range(6)), "submit")
    assert slot_keys(("heading", "paragraph", "submit")) == ("heading", "answer", "submit")
    assert slot_keys(("rating", "rating", "submit")) == ("rating-1", "rating-2", "submit")
