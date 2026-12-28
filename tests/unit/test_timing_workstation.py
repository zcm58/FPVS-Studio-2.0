"""Hardware-independent checks for optional workstation information."""

from __future__ import annotations

import ctypes
import json
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from fpvs_studio.tools import timing_workstation as workstation


@pytest.fixture(autouse=True)
def local_storage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(workstation, "_directory", lambda: tmp_path)
    monkeypatch.setattr(workstation, "sys", SimpleNamespace(platform="other"))


def test_station_id_is_stable_and_never_echoes_arbitrary_content(tmp_path: Path) -> None:
    first = workstation.workstation(None)
    assert first["station"].startswith("station-")
    assert first["station"] == workstation.workstation(None)["station"]
    assert first["os"]
    (tmp_path / "station.txt").write_text("private username")
    assert "station" not in workstation.workstation(None)


def test_remember_changes_explicitly_ignoring_missing_fields_and_private_data(
    tmp_path: Path,
) -> None:
    before = {"gpu": "A", "monitor": "B", "refresh": "60", "participant": "private"}
    after = {"gpu": "unknown", "monitor": "C", "refresh": "120", "driver": "1.2"}
    assert workstation.changes(before) == []
    assert not list(tmp_path.iterdir())
    assert workstation.changes(before, remember=True) == []
    assert workstation.changes(after) == ["monitor", "refresh"]
    assert workstation.changes(before) == []
    assert workstation.changes(after, remember=True) == ["monitor", "refresh"]
    assert workstation.changes(after) == []
    assert workstation.changes({"gpu": "A"}) == []
    assert workstation.changes({"gpu": "B"}) == ["gpu"]
    assert json.loads((tmp_path / "baseline.json").read_text()) == dict(after, gpu="A")


def test_unknown_hardware_and_inaccessible_storage_do_not_block_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "baseline.json").write_text("bad json")
    assert workstation.changes({"gpu": "GPU"}) == []

    def unavailable() -> None:
        raise PermissionError

    monkeypatch.setattr(workstation, "_directory", unavailable)
    monkeypatch.setattr(workstation, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(workstation, "_load_user32", unavailable)
    assert workstation.changes({"gpu": "GPU"}, remember=True) == []
    assert set(workstation.workstation(None)) == {"os"}


def test_windows_display_uses_selected_adapter_and_monitor_without_identifiers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    primary, selected = r"\\.\DISPLAY1", r"\\.\DISPLAY2"
    key = r"\Registry\Machine\SYSTEM\CurrentControlSet\Control\Video\{private}\0000"
    devices = {
        None: [(primary, "Primary GPU", 5), (selected, "Secondary GPU", 1)],
        selected: [("monitor", "Generic PnP Monitor", 1)],
    }

    def enum(parent: str | None, index: int, pointer: object, flags: int) -> bool:
        members = devices.get(parent, [])
        if index >= len(members):
            return False
        record = ctypes.cast(pointer, ctypes.POINTER(workstation._DisplayDeviceW)).contents
        record.DeviceName, record.DeviceString, record.StateFlags = members[index]
        record.DeviceKey = key
        record.DeviceID = r"MONITOR\DEL4030\private-serial"
        return True

    def open_key(hive: str, requested: str) -> nullcontext[str]:
        assert hive == "HKLM" and requested == key.removeprefix("\\Registry\\Machine\\")
        return nullcontext(requested)

    registry = SimpleNamespace(
        HKEY_LOCAL_MACHINE="HKLM",
        OpenKey=open_key,
        QueryValueEx=lambda handle, value: (
            ("31.4.1.22", 1) if value == "DriverVersion" else ("", 1)
        ),
    )
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(
        workstation, "_load_user32", lambda: SimpleNamespace(EnumDisplayDevicesW=enum)
    )
    monkeypatch.setattr(workstation, "sys", SimpleNamespace(platform="win32"))
    report = workstation.workstation(selected.lower())
    assert report["gpu"] == "Secondary GPU"
    assert report["monitor"] == "Generic PnP Monitor (DEL4030)"
    assert report["driver"] == "31.4.1.22"
    assert "private" not in str(report)
    assert workstation.workstation(None)["gpu"] == "Primary GPU"
    assert "gpu" not in workstation.workstation(r"\\.\DISPLAY7")
    devices[selected].append(("clone", "Another", 1))
    assert "monitor" not in workstation.workstation(selected)
