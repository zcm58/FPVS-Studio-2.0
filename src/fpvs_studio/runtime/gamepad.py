"""Windows controller button input. Bindings belong to the workstation, never the project."""

from __future__ import annotations

import ctypes
import logging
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
    navigation = load_continue()
    if navigation:
        navigation.check_answers(binding)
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


class ContinueMapping(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    slot: int = Field(ge=0, lt=16)
    device: str = Field(min_length=1)
    button: int = Field(ge=1, le=32)

    def check_answers(self, answers: GamepadMapping) -> None:
        if (self.slot == answers.slot and self.device == answers.device
                and self.button in (answers.yes, answers.no)):
            raise ControllerError("Choose a Continue button separate from Yes and No.")


def load_continue() -> ContinueMapping | None:
    if sys.platform != "win32":
        return None
    try:
        return ContinueMapping.model_validate_json(
            _path().with_name("continue.json").read_bytes()
        )
    except FileNotFoundError:
        return None
    except ValueError as exc:
        raise ControllerError("Reset the Continue button in Settings.") from exc


def save_continue(binding: ContinueMapping | None) -> None:
    path = _path().with_name("continue.json")
    if binding is None:
        path.unlink(missing_ok=True)
        return
    if _path().exists():
        binding.check_answers(load_mapping())
    atomic_text_write(path, binding.model_dump_json(indent=2))


class ContinuePress:
    """One untimed page. Losing the optional controller leaves keyboard input live."""

    def __init__(self, device: Gamepad, button: int) -> None:
        self.device: Gamepad | None = device
        self.button = button
        self.edge = ButtonPress()

    @classmethod
    def open(cls) -> ContinuePress | None:
        try:
            mapping = load_continue()
            if mapping:
                if _path().exists():
                    mapping.check_answers(load_mapping())
                for device in connected_gamepads():
                    if (device.slot == mapping.slot and device.identity == mapping.device
                            and mapping.button <= device.buttons):
                        return cls(device, mapping.button)
                raise ControllerError("Continue controller unavailable.")
        except (OSError, ControllerError) as exc:
            logging.getLogger(__name__).warning("%s Use the keyboard to continue.", exc)
        return None

    def poll(self) -> bool:
        if self.device is None:
            return False
        try:
            return self.edge.poll(self.device.read()) == self.button
        except (OSError, ControllerError) as exc:
            logging.getLogger(__name__).warning("%s Use the keyboard to continue.", exc)
            self.device = None
            return False
