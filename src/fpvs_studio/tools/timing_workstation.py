"""Best-effort, local workstation metadata for a photodiode bench check."""

from __future__ import annotations

import ctypes
import json
import platform
import re
import sys
from collections.abc import Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.core.serialization import atomic_text_write
from fpvs_studio.runtime.windows_display import _DisplayDeviceW, _load_user32
from fpvs_studio.support.storage import support_directory

_FIELDS = ("gpu", "monitor", "driver", "os", "station", "refresh")
_UNAVAILABLE = (OSError, RuntimeError, ValueError, AttributeError, ImportError)


def _directory() -> Path:
    # Shared Studio projects can be used on several PCs. Keep the baseline local.
    return filesystem_path(support_directory().parent / "timing-validation")


def _station() -> str:
    path = _directory() / "station.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="ascii") as output:
            output.write("station-" + uuid4().hex[:16])
    except FileExistsError:
        pass
    with path.open("r", encoding="ascii") as source:
        station = source.read(25)
    return station if re.fullmatch(r"station-[0-9a-f]{16}", station) else ""


def _driver_version(device_key: str) -> str:
    if sys.platform != "win32":
        return ""
    import winreg

    prefix = "\\Registry\\Machine\\"
    if not device_key.casefold().startswith(prefix.casefold() + "system\\"):
        return ""
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, device_key[len(prefix) :]) as key:
        version, _ = winreg.QueryValueEx(key, "DriverVersion")
    return str(version) if re.fullmatch(r"\d+(?:\.\d+){1,6}", str(version)) else ""


def _devices(user32: Any, parent: str | None) -> Iterator[_DisplayDeviceW]:
    for index in range(128):
        device = _DisplayDeviceW()
        device.cb = ctypes.sizeof(device)
        if not user32.EnumDisplayDevicesW(parent, index, ctypes.byref(device), 0):
            break
        if device.StateFlags & 1:  # Attached display adapter, or active monitor
            yield device


def _display(device_name: str | None) -> dict[str, str]:
    user32 = _load_user32()
    for adapter in _devices(user32, None):
        if device_name:
            if adapter.DeviceName.casefold() != device_name.casefold():
                continue
        elif not adapter.StateFlags & 4:  # DISPLAY_DEVICE_PRIMARY_DEVICE
            continue
        details = {"gpu": adapter.DeviceString.strip()}
        with suppress(*_UNAVAILABLE):
            details["driver"] = _driver_version(adapter.DeviceKey)
        monitors = list(_devices(user32, adapter.DeviceName))
        if len(monitors) == 1:
            monitor = monitors[0]
            # Retain a model code even when Windows only reports "Generic PnP Monitor".
            # Do not store a serial number, hardware instance ID or registry path.
            model = re.match(r"MONITOR\\([0-9A-Z]{7})\\", monitor.DeviceID, re.IGNORECASE)
            name = monitor.DeviceString.strip()
            details["monitor"] = f"{name} ({model[1]})".strip() if model else name
        return details
    return {}


def workstation(device_name: str | None) -> dict[str, str]:
    """Identify a selected Windows display, omitting unavailable fields."""
    details: dict[str, str] = {}
    with suppress(*_UNAVAILABLE):
        details["station"] = _station()
    with suppress(*_UNAVAILABLE):
        version = platform.version() if sys.platform == "win32" else platform.release()
        details["os"] = f"{platform.system()} {version}".strip()
    if sys.platform == "win32":
        with suppress(*_UNAVAILABLE):
            details.update(_display(device_name))
    return {key: value for key, value in details.items() if value}


def _known(details: Any) -> dict[str, str]:
    if not isinstance(details, dict):
        return {}
    return {
        key: value.strip()
        for key in _FIELDS
        if isinstance(value := details.get(key), str)
        and value.strip().casefold() not in ("", "unknown", "unavailable", "n/a")
        and len(value) < 256
    }


def changes(current: dict[str, str], *, remember: bool = False) -> list[str]:
    """Compare known fields to the last saved setup. Only save on explicit request."""
    previous: dict[str, str] = {}
    with suppress(*_UNAVAILABLE):
        with (_directory() / "baseline.json").open("rb") as source:
            previous = _known(json.loads(source.read(8192)))
    known = _known(current)
    changed = [key for key, value in known.items() if key in previous and previous[key] != value]
    if remember and known:
        with suppress(*_UNAVAILABLE):
            atomic_text_write(_directory() / "baseline.json", json.dumps(previous | known))
    return changed
