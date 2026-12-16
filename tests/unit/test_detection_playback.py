"""Controller, response and data integrity checks without attached devices."""

import csv
from types import SimpleNamespace

import pytest

from fpvs_studio.core.compiler import compile_run_spec
from fpvs_studio.core.special_conditions import ExplicitDetection
from fpvs_studio.engines.base import DetectionAnswer
from fpvs_studio.engines.psychopy_detection import DetectionPrompt
from fpvs_studio.runtime import explicit_detection, gamepad, preflight
from fpvs_studio.runtime.explicit_detection import DetectionRecorder


def test_winmm_button_state_and_device_binding(monkeypatch, tmp_path):
    def caps(slot, dest, size):
        dest._obj.name = "Logitech Gamepad"
        dest._obj.buttons = 10
        return 0

    def poll(slot, dest):
        info = dest._obj
        assert info[0] == 52 and info[1] == 128
        info[8] = 0b1000
        return 0

    api = SimpleNamespace(joyGetNumDevs=lambda: 1, joyGetDevCapsW=caps, joyGetPosEx=poll)
    monkeypatch.setattr(gamepad, "_api", lambda: api)
    monkeypatch.setattr(gamepad, "_path", lambda: tmp_path / "local" / "gamepad.json")
    device, = gamepad.connected_gamepads()
    assert device.read() == 8
    with pytest.raises(gamepad.ControllerError, match="Set up"):
        gamepad.open_gamepad()
    with pytest.raises(ValueError, match="different"):
        gamepad.GamepadMapping(slot=0, device=device.identity, yes=4, no=4)
    binding = gamepad.GamepadMapping(slot=0, device=device.identity, yes=4, no=2)
    gamepad.save_mapping(binding)
    assert gamepad.open_gamepad() == (device, binding)
    api.joyGetPosEx = lambda *_: 167
    with pytest.raises(gamepad.ControllerError, match="disconnected"):
        device.read()
    with pytest.raises(gamepad.ControllerError, match="unavailable"):
        gamepad.open_gamepad()


def test_gamepad_preflight_fails_closed(sample_project, tmp_path, monkeypatch):
    sample_project.conditions[0].special_condition = ExplicitDetection(gamepad=True)
    run = compile_run_spec(sample_project, refresh_hz=60)
    monkeypatch.setattr(gamepad, "_path", lambda: tmp_path / "absent.json")
    with pytest.raises(preflight.PreflightError, match="Set up the gamepad"):
        preflight.preflight_run_spec(tmp_path, run, engine=None)


def _prompt(monkeypatch, sample_project, root, *, masks=(), keyboard=False, mouse=False):
    recipe = ExplicitDetection(
        trials=2, target_trials=1, gamepad=bool(masks), mouse=mouse, keyboard=keyboard,
        question="=1+2", shuffle_trials=False,
    )
    sample_project.conditions[0].special_condition = recipe
    spec = compile_run_spec(sample_project, refresh_hz=60)
    states = iter(masks)

    def read():
        state = next(states)
        if state is None:
            raise gamepad.ControllerError("disconnected")
        return state

    binding = gamepad.GamepadMapping(slot=0, device="test", yes=1, no=3)
    monkeypatch.setattr(
        explicit_detection, "open_gamepad", lambda: (SimpleNamespace(read=read), binding),
    )
    recorder = DetectionRecorder(
        spec, root, participant="0", session="test", visit=1, options={"pilot_mode": True},
        drain=lambda: None,
    )

    def stim(**_):
        return SimpleNamespace(boundingBox=(10, 10), opacity=1.0, draw=lambda: None)

    window = SimpleNamespace(
        size=(960, 600), mouseVisible=False, callOnFlip=lambda f: f(), flip=lambda: None,
    )
    prompt = DetectionPrompt(
        recipe=recipe, hooks=recorder.hooks, visual=SimpleNamespace(Rect=stim, TextStim=stim),
        window=window, event=None, keyboard=SimpleNamespace(getKeys=lambda **_: ["n"]),
        aborted=lambda: False,
    )
    return recorder, prompt


def test_gamepad_hold_chord_unmapped_and_unplug(sample_project, tmp_path, monkeypatch):
    recorder, prompt = _prompt(
        monkeypatch, sample_project, tmp_path, masks=(1, 1, 0, 5, 1, 0, 2, 0, 1, 1, 0, None),
    )
    answer = prompt.ask(1)
    assert answer.answer is True and answer.control == "1" and answer.source == "gamepad"
    recorder.record(1, answer)
    with pytest.raises(gamepad.ControllerError, match="disconnected"):
        prompt.ask(2)
    with recorder.path.open(encoding="utf-8-sig", newline="") as stream:
        first, second = csv.DictReader(stream)
    assert first["source"] == "gamepad" and first["question"] == "'=1+2"
    assert first["mode"] == "pilot" and second["source"] == "disconnect"
    assert second["outcome"] == "omission" and second["answer"] == ""
    with pytest.raises(ValueError, match="decisions"):
        recorder.summary(aborted=False)
    assert recorder.summary(aborted=True).omissions == 1


def test_click_outside_wrong_button_and_cleanup(sample_project, tmp_path, monkeypatch):
    from fpvs_studio.engines import psychopy_detection

    recorder, prompt = _prompt(monkeypatch, sample_project, tmp_path, mouse=True)
    win = prompt.window
    swaps = []
    win.flip = lambda: swaps.append(True)
    win.winType = "pyglet"
    win.getContentScaleFactor = lambda: 1
    closed = []
    events = iter([(400, 590, 1), (368, 204, 4), (592, 204, 1)])

    def dispatch():
        event = next(events, None)
        if event:
            win.winHandle.on_mouse_press(*event, 0)

    win.winHandle = SimpleNamespace(
        push_handlers=lambda **items: vars(win.winHandle).update(items),
        remove_handlers=lambda **_: closed.append(True), dispatch_events=dispatch,
    )
    monkeypatch.setattr(
        psychopy_detection, "create_task_cursor", lambda _: SimpleNamespace(close=lambda: None),
    )
    result = prompt.ask(1)
    assert result.source == "mouse" and result.answer is False and result.control == "left"
    assert not win.mouseVisible and closed and len(swaps) == 3
    with pytest.raises(ValueError, match="input"):
        recorder.record(1, DetectionAnswer(True, "keyboard", "y", 1.0))
    with pytest.raises(ValueError, match="trial number"):
        recorder.record(2, result)


def test_held_keyboard_at_onset_requires_release(sample_project, tmp_path, monkeypatch):
    _, prompt = _prompt(monkeypatch, sample_project, tmp_path, keyboard=True)
    states = iter([[True, False], [True, False], [False, False]])
    keys = iter([[], ["y"], [], ["n"]])
    prompt.keyboard.getState = lambda _: next(states)
    prompt.keyboard.getKeys = lambda **_: next(keys)
    answer = prompt.ask(1)
    assert answer.answer is False and answer.source == "keyboard"


@pytest.mark.parametrize("duration", [0, 110])
def test_detection_hover_is_fresh_and_never_blocks_input(
    sample_project, tmp_path, monkeypatch, duration,
):
    from fpvs_studio.engines import psychopy_detection

    _, prompt = _prompt(monkeypatch, sample_project, tmp_path, mouse=True)
    prompt._fade_s = duration / 1000
    prompt.window.getContentScaleFactor = lambda: 2
    clock = [1.0]
    monkeypatch.setattr(psychopy_detection, "perf_counter", lambda: clock[0])
    prompt._motion(184, 102, 0, 0)
    assert prompt._hover is None
    prompt._motion(184, 102, 1, 0)
    prompt._draw_hover()
    assert prompt._hover is True
    assert prompt._outlines[True].opacity == (0.25 if duration else 1.0)
    assert prompt._click(-112, -96) is True
    clock[0] += 0.06
    prompt._motion(182, 102, -2, 0)
    prompt._draw_hover()
    if duration:
        assert 0.25 < prompt._outlines[True].opacity < 1
    clock[0] += 0.10
    prompt._draw_hover()
    assert prompt._outlines[True].opacity == 1
    prompt._motion(296, 102, 114, 0)
    assert prompt._hover is False
    prompt._leave(0, 0)
    assert prompt._hover is None
