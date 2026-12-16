"""One project-wide image order report across visits, repeats and playback modes."""

from __future__ import annotations

import csv
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook
from tests.unit.runtime_launcher_helpers import _read_image_order

from fpvs_studio.runtime import image_order_exports as orders
from fpvs_studio.runtime import research_io

BASE = "base | people/faces/A.png"
OTHER = "base | people/faces/B.png"
ODDBALL = "oddball | people/fear/B.png"


def _order(visit, *images, mode="Test", repeat=1, run="first", condition="faces"):
    return orders.ImageOrder(
        visit, condition, "Faces", repeat, run, 1, "stub", mode, "COMPLETE",
        len(images), 0, images,
    )


def _read(root):
    path = root / "logs" / "image_order.xlsx"
    assert list(root.rglob("image_order.xlsx")) == [path]
    return _read_image_order(path)


def test_one_file_aligns_shuffled_runs_by_condition_and_repeat_and_is_idempotent(tmp_path):
    first = _order("P0_session01", BASE, ODDBALL)
    second = _order("P0_session01", OTHER, BASE, repeat=2, run="second")
    orders._update(tmp_path, [first, second])
    rerun = [
        replace(second, visit="P0_session02", run_id="first", position=1),
        replace(first, visit="P0_session02", run_id="second", position=2, condition="Renamed"),
    ]
    path = orders._update(tmp_path, rerun)
    assert path is not None
    before = path.read_bytes()
    orders._update(tmp_path, rerun)
    assert path.read_bytes() == before
    assert orders.project_image_order(tmp_path) == path
    rows = _read(tmp_path)
    assert list(rows[0]) == ["Condition", "Repeat", "Position", "Type", "Reference", "Run 2"]
    assert [list(row.values()) for row in rows] == [
        ["Faces", "1", "1", "Base", "A.png", "A.png"],
        ["Faces", "1", "2", "Oddball", "B.png", "B.png"],
        ["Faces", "2", "1", "Base", "B.png", "B.png"],
        ["Faces", "2", "2", "Base", "A.png", "A.png"],
    ]
    assert not list(tmp_path.rglob("image_order.csv"))
    assert "P0_session" not in str(rows) and "people/" not in str(rows)


def test_one_reference_including_test_mode_and_only_reached_images_are_named(tmp_path):
    first = _order("P0_session01", BASE, OTHER, ODDBALL)
    orders._update(tmp_path, [
        replace(first, playback="ABORTED", complete=1, partial=3),
        replace(first, visit="P0_session02"),
        replace(first, visit="P047_session01", mode="Experiment"),
        replace(first, visit="P047_session02", mode="Pilot"),
        replace(first, visit="P0_session03", playback="NO RESULT", complete=0),
    ])
    rows = _read(tmp_path)
    assert list(rows[0]) == [
        "Condition", "Position", "Type", "Reference", "Run 2", "Run 3",
        "Incomplete 1", "Incomplete 2",
    ]
    assert all(r["Reference"] == r["Run 2"] == r["Run 3"] for r in rows)
    assert [r["Incomplete 1"] for r in rows] == ["A.png", "B.png (partial)", ""]
    assert [r["Incomplete 2"] for r in rows] == ["No result", "", ""]


def test_changed_cells_flag_role_path_collisions_and_different_lengths(tmp_path):
    orders._update(tmp_path, [_order("v1", BASE, OTHER)])
    orders._update(tmp_path, [
        _order("v2", BASE, "oddball | people/faces/B.png"),
        _order("v3", BASE, "base | other/B.png"),
        _order("v4", BASE),
        _order("v5", BASE, OTHER, ODDBALL),
        _order("v6", BASE, BASE),
    ])
    first, second, extra = _read(tmp_path)
    assert first["Reference"] == first["Run 2"] == first["Run 6"] == "A.png"
    assert second["Reference"] == "B.png"
    assert second["Type"] == "Base" and second["Run 2"] == "! B.png (Oddball)"
    assert second["Run 3"] == "! B.png (different folder)"
    assert second["Run 4"] == "! Missing"
    assert second["Run 6"] == "! A.png"
    assert extra["Type"] == "Oddball" and extra["Run 5"] == "! B.png"
    assert extra["Reference"] == extra["Run 2"] == extra["Run 4"] == ""


def test_selected_condition_does_not_shift_the_others_or_expose_formula_names(tmp_path):
    first = _order("one", "base | folder\\=face,1.png", "oddball | folder/@fear.png")
    other = replace(first, condition="Other", condition_id="other", run_id="second")
    orders._update(tmp_path, [first, other])
    orders._update(tmp_path, [replace(other, visit="two", run_id="first")])
    rows = _read(tmp_path)
    assert [r["Reference"] for r in rows] == ["=face,1.png", "@fear.png"] * 2
    assert [r["Run 2"] for r in rows] == ["", "", "=face,1.png", "@fear.png"]
    assert [r["Condition"] for r in rows] == ["Faces", "Faces", "Other", "Other"]


def test_open_uses_only_the_stamp_but_revalidates_before_replacement(tmp_path, monkeypatch):
    path = orders._update(tmp_path, [_order("first", BASE)])
    with monkeypatch.context() as patch:
        patch.setattr(orders, "_fingerprint", lambda *_: pytest.fail("unnecessary file scan"))
        assert orders.project_image_order(tmp_path) == path
    history = path.with_name(".image-order.jsonl")
    good = history.read_bytes()
    original = path.read_bytes()
    altered = good.replace(b"A.png", b"B.png")
    assert good != altered
    history.write_bytes(altered)
    with pytest.raises(ValueError, match="Damaged"):
        orders._update(tmp_path, [_order("second", BASE)])
    assert path.read_bytes() == original and history.read_bytes() == altered
    history.write_bytes(good)
    orders._update(tmp_path, [_order("second", BASE)])
    assert _read(tmp_path)[0]["Run 2"] == "A.png"


def test_earlier_wide_report_becomes_the_reference_and_is_recoverable(tmp_path):
    path = tmp_path / "logs" / "image_order.xlsx"
    path.parent.mkdir()
    previous = _order("P0_session01", BASE, ODDBALL)
    legacy = path.with_suffix(".csv")
    with legacy.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=orders._header(2))
        writer.writeheader()
        writer.writerow({
            "visit": previous.visit, "repeat": 1, "position_in_visit": 1,
            "mode": "Test", "condition_id": previous.condition_id, "condition": "Faces",
            "run_id": previous.run_id, "image_count": 2, "completed_images": 2,
            "image_1": BASE, "image_2": ODDBALL, "order_id": previous.digest,
            "playback": "COMPLETE",
        })
    assert orders.project_image_order(tmp_path) == path
    first, second = _read(tmp_path)
    assert list(first) == ["Condition", "Position", "Type", "Reference"]
    assert second["Reference"] == "B.png" and second["Type"] == "Oddball"
    orders._update(tmp_path, [replace(previous, visit="P0_session02")])
    snapshot = _read(tmp_path)
    path.unlink()
    assert orders.project_image_order(tmp_path) == path
    assert _read(tmp_path) == snapshot
    assert legacy.is_file()
    assert [r["Run 2"] for r in _read(tmp_path)] == ["A.png", "B.png"]


def test_private_history_survives_exit_between_replacements(tmp_path, monkeypatch):
    first, second = _order("v1", BASE), _order("v2", OTHER)
    path = orders._update(tmp_path, [first])
    before = path.read_bytes()

    def exit_before_publish(source, target):
        assert Path(target).name == "image_order.xlsx"
        raise SystemExit(9)

    with monkeypatch.context() as patch:
        patch.setattr(research_io, "replace_file_atomically", exit_before_publish)
        with pytest.raises(SystemExit):
            orders._update(tmp_path, [second])
    assert path.read_bytes() == before
    assert orders.project_image_order(tmp_path) == path
    (row,) = _read(tmp_path)
    assert row["Reference"] == "A.png" and row["Run 2"] == "! B.png"
    orders._update(tmp_path, [second])
    assert _read(tmp_path) == [row]


def test_failed_history_write_preserves_both_files_and_can_retry(tmp_path, monkeypatch):
    first, second = _order("v1", BASE), _order("v2", OTHER)
    path = orders._update(tmp_path, [first])
    history = path.with_name(".image-order.jsonl")
    old = (path.read_bytes(), history.read_bytes())
    original = orders.atomic_text_write

    def fail_history_only(target, text, **kwargs):
        if target.name == history.name:
            raise OSError("synthetic storage error")
        original(target, text, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(orders, "atomic_text_write", fail_history_only)
        warnings = []
        orders._save_after_playback(tmp_path, [second], warnings)
        assert warnings == [orders.IMAGE_ORDER_RETRY]
    assert (path.read_bytes(), history.read_bytes()) == old
    assert orders.project_image_order(tmp_path) == path
    assert _read(tmp_path)[0]["Run 2"] == "! B.png"


def test_locked_report_retries_multiple_visits_without_overwriting_or_duplicate_exports(
    tmp_path, monkeypatch,
):
    path = orders._update(tmp_path, [_order("v1", BASE)])
    original = path.read_bytes()
    warnings = []

    def denied(*args):
        raise PermissionError("Excel lock")

    with monkeypatch.context() as patch:
        patch.setattr(research_io, "replace_file_atomically", denied)
        orders._update(tmp_path, [_order("v2", BASE)], warnings)
        orders._update(tmp_path, [_order("v3", OTHER)], warnings)
        assert path.read_bytes() == original
        assert warnings == [orders.IMAGE_ORDER_PENDING] * 2
        with pytest.raises(PermissionError):
            orders.project_image_order(tmp_path)
    assert orders.project_image_order(tmp_path) == path
    (row,) = _read(tmp_path)
    assert [row[k] for k in ("Reference", "Run 2", "Run 3")] == ["A.png", "A.png", "! B.png"]
    assert not (path.parent / ".image-order.pending.json").exists()
    assert not list(path.parent.glob("*.tmp"))


def test_damaged_checkpoint_is_preserved_and_surfaces_unsaved_warning(tmp_path):
    path = orders._update(tmp_path, [_order("v1", BASE)])
    pending = path.with_name(".image-order.pending.json")
    pending.write_bytes(b"damaged")
    previous = path.read_bytes()
    warnings = []
    orders._save_after_playback(tmp_path, [_order("v2", OTHER)], warnings)
    assert warnings == [orders.IMAGE_ORDER_UNSAVED]
    assert pending.read_bytes() == b"damaged"
    assert path.read_bytes() == previous


def test_no_fabricated_orders_and_legacy_visit_files_preserved(tmp_path):
    assert orders.project_image_order(tmp_path) is None
    assert not list(tmp_path.rglob("image_order.xlsx"))
    legacy = tmp_path / "runs" / "P007_session01" / "image_order.csv"
    legacy.parent.mkdir(parents=True)
    original = (
        b"global_order_index,condition_name,condition_presentation_index,run_id,engine,"
        b"run_aborted,role,image_path,completed_on_frames,frame_status\n"
        b"0,Faces,1,run1,stub,False,base,faces/A.png,3,complete\n"
        b"0,Faces,1,run1,stub,False,oddball,fear/B.png,3,complete\n"
    )
    legacy.write_bytes(original)
    (legacy.parent / "conditions.csv").write_text("run_id,condition_id\nrun1,faces\n")
    path = orders.project_image_order(tmp_path)
    assert path == tmp_path / "logs" / "image_order.xlsx"
    assert orders.project_image_order(tmp_path) == path
    assert legacy.read_bytes() == original
    row, other = _read(tmp_path)
    assert row["Condition"] == "Faces" and row["Reference"] == "A.png"
    assert other["Reference"] == "B.png" and other["Type"] == "Oddball"


def test_existing_edited_file_is_never_silently_replaced(tmp_path):
    path = orders._update(tmp_path, [_order("v1", BASE)])
    changed = path.read_bytes() + b"changed"
    path.write_bytes(changed)
    with pytest.raises(ValueError, match="inconsistent"):
        orders._update(tmp_path, [_order("v2", BASE)])
    assert path.read_bytes() == changed


@pytest.mark.parametrize("redirect", ["logs", "image_order.xlsx", ".image-order.jsonl"])
def test_report_rejects_links_and_junctions_on_read_and_update(tmp_path, monkeypatch, redirect):
    path = orders._update(tmp_path, [_order("v1", BASE)])
    original = path.read_bytes()
    old_lstat = Path.lstat

    def linked(self):
        info = old_lstat(self)
        if self.name == redirect:
            return SimpleNamespace(
                st_mode=info.st_mode, st_file_attributes=0x400, st_reparse_tag=0xA0000003,
            )
        return info

    monkeypatch.setattr(Path, "lstat", linked)
    with pytest.raises(ValueError):
        orders.project_image_order(tmp_path)
    with pytest.raises(ValueError):
        orders._update(tmp_path, [_order("v2", OTHER)])
    assert path.read_bytes() == original


def test_workbook_fits_names_filters_and_highlights_only_comparison_columns(tmp_path):
    long_name = "face & β" + "W" * 68 + ".png"
    first = _order("v1", BASE, "base | faces/" + long_name)
    path = orders._update(tmp_path, [
        first, _order("v2", OTHER, BASE), replace(first, visit="v3"),
        replace(first, visit="v4", playback="PARTIAL", complete=1, partial=3),
    ])
    book = load_workbook(path)
    try:
        assert book.sheetnames == ["Image Order"]
        sheet = book.active
        assert sheet.auto_filter.ref == "A1:G3"
        assert sheet.freeze_panes == "E2" and all(c.font.bold for c in sheet[1])
        assert sheet["B2"].value == 1
        assert sheet["D3"].value == long_name and sheet["D3"].alignment.wrap_text
        assert sheet.column_dimensions["D"].width > sheet.column_dimensions["E"].width
        assert sheet.row_dimensions[3].height > sheet.sheet_format.defaultRowHeight
        assert sheet["E2"].value == "! B.png" and sheet["F2"].value == "A.png"
        rules = sheet.conditional_formatting
        assert [str(region.sqref) for region in rules] == ["E2:F3", "G2:G3"]
        rule, = rules["E2:F3"]
        assert rule.formula == ['AND(E2<>"",NOT(EXACT(E2,$D2)))']
        assert rule.dxf.font.bold and rule.dxf.fill.patternType == "solid"
        assert 'LEFT(G2,2)="! "' in rules["G2:G3"][0].formula[0]
    finally:
        book.close()


def test_workbook_with_repeat_keeps_reference_fixed_and_names_literal(tmp_path):
    first = _order("one", "base | folder/=2+2", repeat=2)
    path = orders._update(tmp_path, [first, replace(first, visit="two")])
    book = load_workbook(path)
    try:
        sheet = book.active
        assert sheet.freeze_panes == "F2"
        assert sheet["E2"].data_type == sheet["F2"].data_type == "s"
        assert sheet["E2"].value == sheet["F2"].value == "=2+2"
        rule, = sheet.conditional_formatting["F2"]
        assert rule.formula == ['AND(F2<>"",NOT(EXACT(F2,$E2)))']
    finally:
        book.close()


def test_compact_csv_history_converts_once_preserving_the_original(tmp_path):
    path = orders._update(tmp_path, [_order("one", BASE)])
    history = path.with_name(".image-order.jsonl")
    legacy = path.with_suffix(".csv")
    original = b"Condition,Position,Type,Reference\r\nFaces,1,Base,A.png\r\n"
    legacy.write_bytes(original)
    metadata, data = history.read_bytes().split(b"\n", 1)
    header = json.loads(metadata)
    header.update(version=1, report=orders._fingerprint(legacy), stamp=orders._stamp(legacy))
    history.write_bytes(json.dumps(header).encode() + b"\n" + data)
    path.unlink()
    assert orders.project_image_order(tmp_path) == path
    assert json.loads(history.read_text().splitlines()[0])["version"] == 2
    orders._update(tmp_path, [_order("two", OTHER)])
    assert legacy.read_bytes() == original
    row, = _read(tmp_path)
    assert row["Reference"] == "A.png" and row["Run 2"] == "! B.png"


def test_unrecognized_workbook_is_preserved_if_history_is_missing(tmp_path):
    path = tmp_path / "logs" / "image_order.xlsx"
    path.parent.mkdir()
    path.write_bytes(b"original workbook")
    with pytest.raises(ValueError, match="Missing image order history"):
        orders._update(tmp_path, [_order("one", BASE)])
    assert path.read_bytes() == b"original workbook"
