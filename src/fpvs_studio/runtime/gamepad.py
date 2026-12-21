"""Windows controller button input. Bindings belong to the workstation, never the project."""

from __future__ import annotations

import ctypes
import logging
import os
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fpvs_studio.core.serialization import atomic_text_write
from fpvs_studio.runtime import xinput


class ControllerError(RuntimeError):
    pass


class _JoystickReadError(ControllerError):
    """An unexpected driver failure, distinct from a missing joystick."""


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


def save_mapping(binding: GamepadMapping | None) -> None:
    if binding is None:
        _path().unlink(missing_ok=True)
        return
    navigation = load_continue()
    if navigation:
        navigation.check_answers(binding)
    responses = load_responses()
    if responses:
        responses.check_other(binding)
    atomic_text_write(_path(), binding.model_dump_json(indent=2))


def optional_mapping() -> GamepadMapping | None:
    try:
        return GamepadMapping.model_validate_json(_path().read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise ControllerError(
            "Reset Yes and No in Specialized Paradigms > Explicit Detection."
        ) from exc


def load_mapping() -> GamepadMapping:
    binding = optional_mapping()
    if binding is None:
        raise ControllerError(
            "Set up the gamepad for Yes and No in Specialized Paradigms > Explicit Detection."
        )
    return binding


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
        if is_xinput(self.identity):
            try:
                return xinput.read(self.slot)
            except ConnectionError as exc:
                raise ControllerError("Gamepad disconnected. Reconnect and refresh.") from exc
            except OSError as exc:
                raise ControllerError("Cannot read XInput. Reconnect and select Refresh.") from exc
        # JOYINFOEX is 13 DWORDs. Request only dwButtons (JOY_RETURNBUTTONS).
        info = (ctypes.c_uint32 * 13)()
        info[0], info[1] = ctypes.sizeof(info), 0x80
        status = _api().joyGetPosEx(self.slot, ctypes.byref(info))
        if status and status not in (6, 167):  # MMSYSERR_NODRIVER, JOYERR_UNPLUGGED
            raise _JoystickReadError("Windows could not read this controller. Refresh and retry.")
        if status:
            raise ControllerError("Gamepad disconnected. Reconnect and check its buttons.")
        return int(info[8])


def is_xinput(identity: str) -> bool:
    return identity.startswith("xinput:")


def button_name(identity: str, number: int) -> str:
    if is_xinput(identity) and 1 <= number <= len(xinput.BUTTONS):
        return xinput.BUTTONS[number - 1]
    return f"Button {number}"


def xinput_gamepads() -> list[Gamepad]:
    return [
        Gamepad(slot, "XInput", identity, len(xinput.BUTTONS))
        for slot, identity in xinput.identities()
    ]


def connected_gamepads(*, check_slot: int | None = None) -> list[Gamepad]:
    """During diagnostics, propagate unexpected failures on the selected slot."""
    api = _api()
    devices = []
    for slot in range(min(16, api.joyGetNumDevs())):
        caps = _Capabilities()
        status = api.joyGetDevCapsW(slot, ctypes.byref(caps), ctypes.sizeof(caps))
        if status:
            if slot == check_slot and status != 6:  # MMSYSERR_NODRIVER
                raise ControllerError("Windows could not identify this controller.")
            continue
        if caps.buttons < 2:
            continue
        identity = f"{caps.mid}:{caps.pid}:{caps.name}:{caps.buttons}:{caps.oem}"
        device = Gamepad(slot, caps.name, identity, min(caps.buttons, 32))
        try:
            device.read()
        except _JoystickReadError:
            if slot == check_slot:
                raise
            continue
        except ControllerError:
            continue
        devices.append(device)
    return devices


def matching_device(binding: GamepadMapping | ContinueMapping | ResponseBindings) -> Gamepad:
    devices = xinput_gamepads() if is_xinput(binding.device) else connected_gamepads()
    if isinstance(binding, ResponseBindings):
        highest = max(binding.buttons())
    elif isinstance(binding, ContinueMapping):
        highest = binding.button
    else:
        highest = max(binding.yes, binding.no)
    for device in devices:
        if (device.slot == binding.slot and device.identity == binding.device
                and device.buttons >= highest):
            return device
    location = (
        "Specialized Paradigms > Explicit Detection"
        if isinstance(binding, GamepadMapping) else "Settings > Gamepad & Input"
    )
    raise ControllerError(
        "The configured gamepad is unavailable. Reconnect it and select Refresh "
        f"or reassign its buttons in {location}."
    )


def open_gamepad() -> tuple[Gamepad, GamepadMapping]:
    binding = load_mapping()
    visit = current_visit()
    if visit is not None and binding != visit.answers:
        raise ControllerError("Gamepad assignments changed. Restart and verify Yes and No.")
    return matching_device(binding), binding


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
        if is_xinput(self.device) != is_xinput(answers.device):
            raise ControllerError(
                "Windows can list one pad twice. Use the same input source for all buttons "
                "or clear the old assignments first."
            )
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
    responses = load_responses()
    if responses:
        responses.check_other(binding)
    atomic_text_write(path, binding.model_dump_json(indent=2))


class ResponseBindings(BaseModel):
    """One controller for fixation and keyed task answers on this workstation."""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    slot: int = Field(ge=0, lt=16)
    device: str = Field(min_length=1)
    fixation: int | None = Field(default=None, ge=1, le=32)
    tasks: dict[str, int] = Field(default_factory=dict, max_length=32)

    def buttons(self) -> list[int]:
        return ([self.fixation] if self.fixation else []) + list(self.tasks.values())

    @model_validator(mode="after")
    def validate_buttons(self) -> ResponseBindings:
        if not self.buttons() or len(self.buttons()) != len(set(self.buttons())):
            raise ValueError("Use a separate button for each response.")
        for key, number in self.tasks.items():
            if not valid_task_key(key) or not 1 <= number <= 32:
                raise ValueError("Choose a task key and a valid button.")
        return self

    def check_other(self, other: ContinueMapping | GamepadMapping) -> None:
        if is_xinput(self.device) != is_xinput(other.device):
            raise ControllerError(
                "Windows can list one controller twice. Use the same input source for "
                "all assignments or clear the previous assignments first."
            )
        if (self.slot, self.device) != (other.slot, other.device):
            return
        if isinstance(other, ContinueMapping):
            if other.button in self.buttons():
                raise ControllerError("Choose a button separate from Continue.")
        elif other.yes in self.buttons() or other.no in self.buttons():
            raise ControllerError(
                "That button is used for Explicit Detection. Choose a different button "
                "or change Yes and No in Specialized Paradigms."
            )


def valid_task_key(key: str) -> bool:
    return key not in {"escape", "esc"} and bool(re.fullmatch("[a-z0-9_]{1,24}", key))


def load_responses() -> ResponseBindings | None:
    if sys.platform != "win32":
        return None
    try:
        return ResponseBindings.model_validate_json(
            _path().with_name("responses.json").read_bytes()
        )
    except FileNotFoundError:
        return None
    except (ValueError, OSError) as exc:
        raise ControllerError("Reset response buttons in Settings > Gamepad & Input.") from exc


def save_responses(binding: ResponseBindings | None) -> None:
    path = _path().with_name("responses.json")
    if binding is None:
        path.unlink(missing_ok=True)
        return
    for other in (load_continue(), optional_mapping()):
        if other:
            binding.check_other(other)
    atomic_text_write(path, binding.model_dump_json(indent=2))


def set_response_button(
    *, task_key: str | None, device: Gamepad | None = None, button: int | None = None,
) -> None:
    """Edit one assignment. A missing button clears only that action."""
    saved = load_responses()
    tasks = dict(saved.tasks) if saved else {}
    fixation = saved.fixation if saved else None
    if task_key is not None:
        tasks.pop(task_key, None)
    else:
        fixation = None
    if button is not None:
        if device is None or not 1 <= button <= device.buttons:
            raise ControllerError("Choose an available controller button.")
        if (saved and (tasks or fixation)
                and (saved.device, saved.slot) != (device.identity, device.slot)):
            raise ControllerError(
                "Select the controller used for your other responses or clear them first."
            )
        if task_key is not None:
            tasks[task_key] = button
        else:
            fixation = button
        slot, identity = device.slot, device.identity
    elif saved:
        slot, identity = saved.slot, saved.device
    else:
        return
    save_responses(ResponseBindings(
        slot=slot, device=identity, fixation=fixation, tasks=tasks,
    ) if tasks or fixation else None)


RESPONSE_WARNING = (
    "The response controller disconnected. Keyboard responses stayed available. "
    "Check the controller in Settings > Gamepad & Input."
)


CONTINUE_WARNING = (
    "The Continue controller was lost during this visit. Keyboard navigation stayed available. "
    "Reconnect and test the controller in Settings > Gamepad & Input."
)


@dataclass
class GamepadVisit:
    """One GUI launch. Never retain a successful check across workers or visits."""

    answers: GamepadMapping | None = None
    navigation: ContinueMapping | None = None
    lost_navigation: bool = False
    responses: ResponseBindings | None = None
    response_device: Gamepad | None = None
    lost_responses: bool = False

    @contextmanager
    def activate(self) -> Iterator[None]:
        token = _visit.set(self)
        try:
            yield
        finally:
            _visit.reset(token)


_visit: ContextVar[GamepadVisit | None] = ContextVar("gamepad_visit", default=None)


def current_visit() -> GamepadVisit | None:
    return _visit.get()


def navigation_binding() -> ContinueMapping | None:
    mapping = load_continue()
    if mapping and _path().exists():
        mapping.check_answers(load_mapping())
    return mapping


class ContinuePress:
    """One untimed page. Losing the optional controller leaves keyboard input live."""

    def __init__(self, device: Gamepad, button: int) -> None:
        self.device: Gamepad | None = device
        self.button = button
        self.visit: GamepadVisit | None = None
        self.edge = ButtonPress()

    @classmethod
    def open(cls, visit: GamepadVisit | None = None) -> ContinuePress | None:
        visit = visit or current_visit()
        if visit and visit.lost_navigation:
            return None
        try:
            mapping = visit.navigation if visit else navigation_binding()
            if mapping:
                reader = cls(matching_device(mapping), mapping.button)
                reader.visit = visit
                return reader
        except (OSError, ControllerError) as exc:
            if visit:
                visit.lost_navigation = True
            logging.getLogger(__name__).warning("%s Use the keyboard to continue.", exc)
        return None

    def poll(self) -> bool:
        if self.device is None:
            return False
        try:
            return self.edge.poll(self.device.read()) == self.button
        except (OSError, ControllerError) as exc:
            logging.getLogger(__name__).warning("%s Use the keyboard to continue.", exc)
            if self.visit:
                self.visit.lost_navigation = True
            self.device = None
            return False
