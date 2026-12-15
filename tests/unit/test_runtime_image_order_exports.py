"""One project-wide image order report across visits, repeats and playback modes."""

from __future__ import annotations

import csv
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from fpvs_studio.runtime import image_order_exports as orders
from fpvs_studio.runtime import session_export

BASE = "base | people/faces/A.png"
OTHER = "base | people/faces/B.png"
ODDBALL = "oddball | people/fear/B.png"


def _order(visit, *images, mode="Test", repeat=1, run="first", condition="faces"):
    return orders._Order(
        visit, condition, "Faces", repeat, run, 1, "stub", mode, "COMPLETE",
        len(images), 0, images,
    )


def _read(root):
    path = root / "logs" / "image_order.csv"
    assert list(root.rglob("image_order.csv")) == [path]
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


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
    assert [r["comparison"] for r in rows] == ["REFERENCE", "REFERENCE", "MATCH", "MATCH"]
    assert [r["order_group"] for r in rows] == ["1", "2", "2", "1"]
    assert rows[-1]["condition"] == "Renamed"
    assert rows[-1]["reference_visit"] == "P0_session01"
    assert rows[-1]["image_2"] == ODDBALL


def test_incomplete_results_never_establish_or_match_references_and_modes_are_distinct(tmp_path):
    first = _order("P0_session01", BASE, OTHER)
    orders._update(tmp_path, [
        replace(first, playback="ABORTED", complete=1, partial=3),
        replace(first, visit="P0_session02"),
        replace(first, visit="P047_session01", mode="Experiment"),
        replace(first, visit="P047_session02", mode="Pilot"),
        replace(first, visit="P048_session01", mode="Experiment"),
        replace(first, visit="P0_session03", playback="NO RESULT", complete=0),
    ])
    rows = _read(tmp_path)
    assert [r["comparison"] for r in rows] == [
        "INCOMPLETE", "REFERENCE", "REFERENCE", "REFERENCE", "MATCH", "INCOMPLETE",
    ]
    assert rows[4]["reference_visit"] == "P047_session01"
    assert rows[0]["partial_frames"] == "3"
    assert rows[-1]["completed_images"] == rows[-1]["order_group"] == ""


def test_order_checks_role_full_path_and_different_lengths_with_first_mismatch(tmp_path):
    orders._update(tmp_path, [_order("v1", BASE, OTHER)])
    orders._update(tmp_path, [
        _order("v2", BASE, "oddball | people/faces/B.png"),
        _order("v3", BASE, "base | other/B.png"),
        _order("v4", BASE),
        _order("v5", BASE, OTHER, ODDBALL),
        _order("v6", BASE, "base | other/B.png"),
    ])
    rows = _read(tmp_path)
    assert all(r["comparison"] == "DIFFERENT" for r in rows[1:])
    assert [r["first_difference"] for r in rows] == ["", "2", "2", "2", "3", "2"]
    assert rows[0]["image_3"] == ""
    assert rows[3]["run_image"] == rows[4]["reference_image"] == "(end)"
    assert rows[2]["order_group"] == rows[5]["order_group"]
    assert rows[2]["reference_image"] == OTHER


def test_locked_report_retries_multiple_visits_without_overwriting_or_duplicate_exports(
    tmp_path, monkeypatch,
):
    path = orders._update(tmp_path, [_order("v1", BASE)])
    original = path.read_bytes()
    warnings = []

    def denied(*args):
        raise PermissionError("Excel lock")

    with monkeypatch.context() as patch:
        patch.setattr(session_export, "replace_file_atomically", denied)
        orders._update(tmp_path, [_order("v2", BASE)], warnings)
        orders._update(tmp_path, [_order("v3", OTHER)], warnings)
        assert path.read_bytes() == original
        assert warnings == [orders.IMAGE_ORDER_PENDING] * 2
        with pytest.raises(PermissionError):
            orders.project_image_order(tmp_path)
    assert orders.project_image_order(tmp_path) == path
    assert [row["comparison"] for row in _read(tmp_path)] == [
        "REFERENCE", "MATCH", "DIFFERENT",
    ]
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
    assert not list(tmp_path.rglob("image_order.csv"))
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
    assert path == tmp_path / "logs" / "image_order.csv"
    assert orders.project_image_order(tmp_path) == path
    assert legacy.read_bytes() == original
    with path.open(newline="", encoding="utf-8") as handle:
        (row,) = csv.DictReader(handle)
    assert row["condition_id"] == "faces"
    assert row["visit"] == "P007_session01"
    assert row["image_2"] == "oddball | fear/B.png"


def test_existing_edited_file_is_never_silently_replaced(tmp_path):
    path = orders._update(tmp_path, [_order("v1", BASE)])
    changed = path.read_bytes().replace(b"A.png", b"B.png")
    path.write_bytes(changed)
    with pytest.raises(ValueError, match="inconsistent"):
        orders._update(tmp_path, [_order("v2", BASE)])
    assert path.read_bytes() == changed


@pytest.mark.parametrize("redirect", ["logs", "image_order.csv"])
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
