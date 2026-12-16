"""System XInput digital buttons. No device changes, vibration or event injection."""

from __future__ import annotations

import ctypes
import sys
from functools import lru_cache
from typing import Any

# Dense, stable Studio button numbers. Mask off the two reserved bits.
BUTTONS = (
    "A", "B", "X", "Y", "D-pad up", "D-pad down", "D-pad left", "D-pad right",
    "Start", "Back", "Left stick", "Right stick", "LB", "RB",
)
_DISCONNECTED = 1167  # ERROR_DEVICE_NOT_CONNECTED


class _Pad(ctypes.Structure):
    _fields_ = [
        ("buttons", ctypes.c_uint16),
        ("triggers", ctypes.c_uint8 * 2),
        ("axes", ctypes.c_int16 * 4),
    ]


class _State(ctypes.Structure):
    _fields_ = [("packet", ctypes.c_uint32), ("pad", _Pad)]


class _Capabilities(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint8), ("subtype", ctypes.c_uint8),
        ("flags", ctypes.c_uint16), ("pad", _Pad), ("vibration", ctypes.c_uint16 * 2),
    ]


@lru_cache(maxsize=1)
def _api() -> Any:
    if sys.platform == "win32":
        for dll in ("xinput1_4.dll", "xinput9_1_0.dll"):
            try:
                api = ctypes.WinDLL(dll, winmode=0x00000800)  # System32 only
                api.XInputGetState.argtypes = [ctypes.c_uint32, ctypes.POINTER(_State)]
                api.XInputGetState.restype = ctypes.c_uint32
                api.XInputGetCapabilities.argtypes = [
                    ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(_Capabilities),
                ]
                api.XInputGetCapabilities.restype = ctypes.c_uint32
                return api
            except (AttributeError, OSError):
                continue
    return None


def identities() -> list[tuple[int, str]]:
    """A user slot and capability signature, never a hardware serial number."""
    api = _api()
    if api is None:
        return []
    found = []
    for slot in range(4):
        caps = _Capabilities()
        status = api.XInputGetCapabilities(slot, 0, ctypes.byref(caps))
        if status == _DISCONNECTED:
            continue
        if status:
            raise OSError(f"Windows could not check XInput device {slot + 1} (error {status}).")
        found.append((slot, f"xinput:{slot}:{caps.type}:{caps.subtype}:{caps.pad.buttons}"))
    return found


def read(slot: int) -> int:
    api = _api()
    if api is None or not 0 <= slot < 4:
        raise OSError("XInput is unavailable.")
    state = _State()
    status = api.XInputGetState(slot, ctypes.byref(state))
    if status == _DISCONNECTED:
        raise ConnectionError("Gamepad disconnected.")
    if status:
        raise OSError(f"Windows could not read the XInput gamepad (error {status}).")
    mask = int(state.pad.buttons)
    return (mask >> 12) | ((mask & 0x03FF) << 4)
