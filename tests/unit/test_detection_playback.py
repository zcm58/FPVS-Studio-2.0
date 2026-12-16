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


def test_xinput_buttons_are_dense_digital_only(monkeypatch, tmp_path):
    from ctypes import sizeof

    from tests.gamepad_simulator import SimulatedPad

    from fpvs_studio.runtime import xinput

    pad = SimulatedPad(monkeypatch, tmp_path)
    assert [sizeof(t) for t in (xinput._Pad, xinput._State, xinput._Capabilities)] == [12, 16, 20]
    pad.slot = 3
    device, = gamepad.xinput_gamepads()
    assert device.slot == 3 and device.buttons == 14
    pad.mask = 0x0C00
    assert device.read() == 0
    for index, bit in enumerate([12, 13, 14, 15, *range(10)]):
        pad.mask = 1 << bit
        assert device.read() == 1 << index
        assert gamepad.button_name(device.identity, index + 1) == xinput.BUTTONS[index]
    pad.mask = 0xFFFF
    assert device.read() == 0x3FFF
    pad.error = 123
    with pytest.raises(OSError, match="123"):
        gamepad.xinput_gamepads()
    with pytest.raises(gamepad.ControllerError, match="XInput"):
        device.read()
    pad.connected = False
    assert gamepad.xinput_gamepads() == []
    with pytest.raises(gamepad.ControllerError, match="disconnected"):
        device.read()
    monkeypatch.setattr(xinput, "_api", lambda: None)
    assert gamepad.xinput_gamepads() == []
    with pytest.raises(OSError, match="unavailable"):
        xinput.read(0)


def test_gamepad_aliases_mapping_changes_and_keyboard_fallback(monkeypatch, tmp_path):
    from tests.gamepad_simulator import SimulatedPad

    pad = SimulatedPad(monkeypatch, tmp_path)
    monkeypatch.setattr(gamepad, "sys", SimpleNamespace(platform="win32"))
    answers, navigation = pad.assign()
    assert gamepad.open_gamepad()[1] == answers
    assert pad.joystick_reads == 0
    legacy, = gamepad.connected_gamepads()
    with pytest.raises(gamepad.ControllerError, match="same input source"):
        gamepad.save_continue(navigation.model_copy(update={"device": legacy.identity}))
    with pytest.raises(gamepad.ControllerError, match="same input source"):
        gamepad.save_mapping(answers.model_copy(update={"device": legacy.identity}))
    with pytest.raises(gamepad.ControllerError, match="separate"):
        gamepad.save_continue(navigation.model_copy(update={"button": 2}))
    assert gamepad.load_continue() == navigation and gamepad.load_mapping() == answers
    pad.subtype = 2
    with pytest.raises(gamepad.ControllerError, match="unavailable"):
        gamepad.open_gamepad()
    pad.subtype = 1
    pad.slot = 1
    with pytest.raises(gamepad.ControllerError, match="unavailable"):
        gamepad.open_gamepad()
    pad.slot = 0
    visit = gamepad.GamepadVisit(answers, navigation)
    with visit.activate():
        assert gamepad.open_gamepad()[1] == answers
        reader = gamepad.ContinuePress.open()
        assert not reader.poll()
        pad.mask = 0x4000
        assert reader.poll() and not reader.poll()
        pad.connected = False
        assert not reader.poll() and visit.lost_navigation
        pad.connected = True
        assert gamepad.ContinuePress.open() is None
        gamepad.save_mapping(answers.model_copy(update={"yes": 2, "no": 1}))
        with pytest.raises(gamepad.ControllerError, match="changed"):
            gamepad.open_gamepad()
    assert gamepad.current_visit() is None
    with gamepad.GamepadVisit().activate(), pytest.raises(gamepad.ControllerError, match="verify"):
        gamepad.open_gamepad()
    assert gamepad.ContinuePress.open() is not None
    assert pad.joystick_reads == 1


def test_xinput_detection_labels_answers_and_loss(monkeypatch, tmp_path, sample_project):
    from tests.gamepad_simulator import SimulatedPad

    pad = SimulatedPad(monkeypatch, tmp_path)
    answers, navigation = pad.assign()
    recipe = ExplicitDetection(
        trials=2, target_trials=1, gamepad=True, keyboard=False, mouse=False,
        shuffle_trials=False,
    )
    sample_project.conditions[0].special_condition = recipe
    spec = compile_run_spec(sample_project, refresh_hz=60)
    with gamepad.GamepadVisit(answers, navigation).activate():
        recorder = DetectionRecorder(
            spec, tmp_path, participant="0", session="test", visit=1,
            options={"experiment_test_mode": True}, drain=lambda: None,
        )
        assert pad.polls == 0
        displayed = []

        def stimulus(**kwargs):
            displayed.append(kwargs.get("text"))
            return SimpleNamespace(boundingBox=(10, 10), draw=lambda: None)

        masks = iter([0x1000, 0, 0x4000, 0, 0x3000, 0x1000, 0, 0x2000, 0, None])

        def keys(**kwargs):
            if kwargs.get("waitRelease") is False or not kwargs:
                pad.mask = next(masks)
                pad.connected = pad.mask is not None
            return []

        prompt = DetectionPrompt(
            recipe=recipe, hooks=recorder.hooks,
            visual=SimpleNamespace(Rect=stimulus, TextStim=stimulus),
            window=SimpleNamespace(size=(960, 600), mouseVisible=False,
                                   callOnFlip=lambda f: f(), flip=lambda: None),
            event=None, keyboard=SimpleNamespace(getKeys=keys), aborted=lambda: False,
        )
        assert "A" in displayed and "B" in displayed
        answer = prompt.ask(1)
        assert answer.answer is False and answer.control == "2"
        recorder.record(1, answer)
        with pytest.raises(gamepad.ControllerError, match="Detection stopped"):
            prompt.ask(2)
        with recorder.path.open(encoding="utf-8-sig", newline="") as stream:
            first, last = csv.DictReader(stream)
        assert (first["source"], first["control"]) == ("gamepad", "2")
        assert (last["source"], last["outcome"]) == ("disconnect", "omission")
        assert pad.joystick_reads == 0


def test_keyboard_timestamp_excludes_gamepad_poll_and_loss_blocks_response(
    sample_project, tmp_path, monkeypatch,
):
    recorder, prompt = _prompt(
        monkeypatch, sample_project, tmp_path, masks=(0, None), keyboard=True,
    )
    now = [0.0]

    def poll():
        answer = recorder.hooks.next_button()
        now[0] += 1.0
        return answer

    from dataclasses import replace

    prompt.hooks = replace(recorder.hooks, next_button=poll)
    monkeypatch.setattr("fpvs_studio.engines.psychopy_detection.perf_counter", lambda: now[0])
    response = prompt.ask(1)
    assert response.source == "keyboard" and response.reaction_time_s == 0
    recorder.record(1, response)
    with pytest.raises(gamepad.ControllerError, match="disconnected"):
        prompt.ask(2)
    assert recorder.summary(aborted=True).omissions == 1
