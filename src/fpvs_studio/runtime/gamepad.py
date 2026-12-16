"""Windows controller button input. Bindings belong to the workstation, never the project."""

from __future__ import annotations

import ctypes
import os
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fpvs_studio.core.serialization import atomic_text_write


class ControllerError(RuntimeError):
    pass


class GamepadMapping(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    slot: int = Field(ge=0, lt=16)
    device: str = Field(min_length=1)
    yes: int = Field(ge=1, le=32)
    no: int = Field(ge=1, le=32)

    @model_validator(mode="after")
    def distinct(self) -> GamepadMapping:
        if self.yes == self.no:
            raise ValueError("Choose a different button for No.")
        return self


def _path() -> Path:
    directory = os.environ.get("LOCALAPPDATA")
    if sys.platform != "win32" or not directory or not Path(directory).is_absolute():
        raise ControllerError("Gamepad input requires a Windows workstation.")
    return Path(directory) / "FPVS Studio" / "gamepad.json"


def save_mapping(binding: GamepadMapping) -> None:
    atomic_text_write(_path(), binding.model_dump_json(indent=2))


def load_mapping() -> GamepadMapping:
    try:
        return GamepadMapping.model_validate_json(_path().read_bytes())
    except (OSError, ValueError) as exc:
        raise ControllerError(
            "Set up the gamepad in Explicit detection on this computer before starting."
        ) from exc


class _Capabilities(ctypes.Structure):
    # JOYCAPSW, including all axis ranges even though only buttons are read.
    _fields_ = [
        ("mid", ctypes.c_uint16), ("pid", ctypes.c_uint16), ("name", ctypes.c_wchar * 32),
        ("xyz", ctypes.c_uint32 * 6), ("buttons", ctypes.c_uint32),
        ("periods_and_axes", ctypes.c_uint32 * 12), ("registry", ctypes.c_wchar * 32),
        ("oem", ctypes.c_wchar * 260),
    ]


@lru_cache(maxsize=1)
def _api() -> Any:
    if sys.platform != "win32":
        raise ControllerError("Gamepad input requires a Windows workstation.")
    api = ctypes.WinDLL("winmm", winmode=0x00000800)
    api.joyGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint]
    api.joyGetPosEx.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    return api


@dataclass(frozen=True)
class Gamepad:
    slot: int
    name: str
    identity: str
    buttons: int

    def read(self) -> int:
        # JOYINFOEX is 13 DWORDs. Request only dwButtons (JOY_RETURNBUTTONS).
        info = (ctypes.c_uint32 * 13)()
        info[0], info[1] = ctypes.sizeof(info), 0x80
        if _api().joyGetPosEx(self.slot, ctypes.byref(info)):
            raise ControllerError("Gamepad disconnected. Reconnect and check its buttons.")
        return int(info[8])


def connected_gamepads() -> list[Gamepad]:
    api = _api()
    devices = []
    for slot in range(min(16, api.joyGetNumDevs())):
        caps = _Capabilities()
        if api.joyGetDevCapsW(slot, ctypes.byref(caps), ctypes.sizeof(caps)):
            continue
        if caps.buttons < 2:
            continue
        identity = f"{caps.mid}:{caps.pid}:{caps.name}:{caps.buttons}:{caps.oem}"
        device = Gamepad(slot, caps.name, identity, min(caps.buttons, 32))
        try:
            device.read()
        except ControllerError:
            continue
        devices.append(device)
    return devices


def open_gamepad() -> tuple[Gamepad, GamepadMapping]:
    binding = load_mapping()
    for device in connected_gamepads():
        if (device.slot == binding.slot and device.identity == binding.device
                and device.buttons >= max(binding.yes, binding.no)):
            return device, binding
    raise ControllerError(
        "The configured gamepad is unavailable. Reconnect it or repeat Gamepad setup."
    )


class ButtonPress:
    """Arm only after a neutral poll. Chords and holds require a new release."""

    def __init__(self) -> None:
        self.armed = False

    def poll(self, mask: int) -> int | None:
        if not mask:
            self.armed = True
            return None
        ready, self.armed = self.armed, False
        if ready and mask.bit_count() == 1:
            return mask.bit_length()
        return None
