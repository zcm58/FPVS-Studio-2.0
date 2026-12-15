"""The image order browser sees only existing, local, top-level visit exports."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from fpvs_studio.runtime import image_order_exports as orders


def _write(root: Path, name: str, modified: int = 100) -> Path:
    path = root / "runs" / name / "image_order.csv"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"sequence_index,role\r\n0,base\r\n")
    os.utime(path, (modified, modified))
    return path


def test_discovery_is_read_only_and_does_not_require_a_runs_directory(tmp_path, monkeypatch):
    assert orders.list_image_orders(tmp_path) == orders.ImageOrderListing()
    assert not (tmp_path / "runs").exists()
    old = _write(tmp_path, "P110_session01")
    new = _write(tmp_path, "P110_session02", 200)
    standalone = _write(tmp_path, "standalone")
    _write(tmp_path / "other", "P110_session03", 300)
    _write(tmp_path, "P110_session01/run-1", 400)
    (old.parent.parent / "notes.txt").touch()
    (old.parent / "events.csv").touch()
    (old.parent.parent / "compact").mkdir()

    def no_read(*args, **kwargs):
        pytest.fail("Discovery should not read the CSV contents.")

    monkeypatch.setattr(Path, "open", no_read)
    result = orders.list_image_orders(tmp_path)
    assert not result.incomplete
    assert [file.path for file in result.exports] == [new, old, standalone]
    assert orders.checked_image_order_path(tmp_path, result.exports[1]) == old


def test_discovery_skips_unreadable_entries_and_rechecks_selected_export(tmp_path, monkeypatch):
    a = _write(tmp_path, "P100_session01")
    b = _write(tmp_path, "P101_session01")
    check = orders._local_info

    def deny(path):
        if path == a.parent:
            raise PermissionError()
        return check(path)

    monkeypatch.setattr(orders, "_local_info", deny)
    result = orders.list_image_orders(tmp_path)
    assert result.incomplete
    (selected,) = result.exports
    assert selected.path == b
    with pytest.raises(ValueError):
        orders.checked_image_order_path(tmp_path / "another", selected)
    with pytest.raises(ValueError):
        orders.checked_image_order_path(tmp_path, replace(selected, path=b.with_suffix(".txt")))
    b.write_bytes(b"changed")
    with pytest.raises(ValueError):
        orders.checked_image_order_path(tmp_path, selected)
    b.unlink()
    with pytest.raises(FileNotFoundError):
        orders.checked_image_order_path(tmp_path, selected)


@pytest.mark.parametrize("component", ["runs", "folder", "file"])
def test_directory_redirects_and_linked_csvs_are_never_opened(tmp_path, monkeypatch, component):
    path = _write(tmp_path, "P109_session01")
    (selected,) = orders.list_image_orders(tmp_path).exports
    redirect = {"runs": path.parent.parent, "folder": path.parent, "file": path}[component]
    old_lstat = Path.lstat

    def linked(self):
        info = old_lstat(self)
        if self.name == redirect.name:
            return SimpleNamespace(
                st_mode=info.st_mode, st_file_attributes=0x400, st_reparse_tag=0xA0000003,
            )
        return info

    monkeypatch.setattr(Path, "lstat", linked)
    if component == "runs":
        with pytest.raises(ValueError):
            orders.list_image_orders(tmp_path)
    else:
        assert orders.list_image_orders(tmp_path) == orders.ImageOrderListing(incomplete=True)
    with pytest.raises(ValueError):
        orders.checked_image_order_path(tmp_path, selected)
