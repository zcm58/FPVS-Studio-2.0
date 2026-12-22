"""Synthetic controller presses. No windows, driver calls or keyboard injection."""

import csv
from types import SimpleNamespace

import pytest
from tests.gamepad_simulator import SimulatedPad

from fpvs_studio.core.execution import (
    FixationTargetOnsetRecord,
    GamepadObservation,
    ResponseRecord,
    RunExecutionSummary,
    SessionExecutionSummary,
)
from fpvs_studio.core.models import PeripheralFixation
from fpvs_studio.core.run_spec import FixationEvent
from fpvs_studio.runtime import gamepad, gamepad_input
from fpvs_studio.runtime.fixation import score_fixation_responses
from fpvs_studio.runtime.gamepad_input import FIXATION_BUTTON, FixationSampler, ResponsePress
from fpvs_studio.runtime.session_export import _write_result_tables


@pytest.fixture
def pad(monkeypatch, tmp_path):
    monkeypatch.setattr(gamepad, "sys", SimpleNamespace(platform="win32"))
    return SimulatedPad(monkeypatch, tmp_path)


def test_preserve_legacy_roles_and_reject_collisions(pad):
    answers, navigation = pad.assign()
    device, = gamepad.xinput_gamepads()
    for button in [1, 2, 3]:
        with pytest.raises(gamepad.ControllerError):
            gamepad.set_response_button(task_key=None, device=device, button=button)
        assert not gamepad.load_responses()
    gamepad.set_response_button(task_key=None, device=device, button=4)
    gamepad.set_response_button(task_key="left", device=device, button=5)
    for key in ["esc", "escape", "a+b", ""]:
        with pytest.raises(ValueError):
            gamepad.set_response_button(task_key=key, device=device, button=6)
    with pytest.raises(ValueError):
        gamepad.set_response_button(task_key="f", device=device, button=4)
    with pytest.raises(gamepad.ControllerError):
        gamepad.save_mapping(answers.model_copy(update={"no": 4}))
    with pytest.raises(gamepad.ControllerError):
        gamepad.save_continue(navigation.model_copy(update={"button": 5}))
    with pytest.raises(gamepad.ControllerError):
        other, = gamepad.connected_gamepads()
        gamepad.set_response_button(task_key="left", device=other, button=6)
    assert gamepad.load_responses().tasks == {"left": 5}
    gamepad.set_response_button(task_key=None)
    assert gamepad.load_responses().fixation is None
    gamepad.set_response_button(task_key="left")
    assert gamepad.load_responses() is None
    assert gamepad.load_mapping() == answers and gamepad.load_continue() == navigation


@pytest.mark.parametrize("source", ["joystick", "xinput"])
def test_explicit_task_keys_only_rearm_and_fail_over(pad, source):
    xinput = source == "xinput"
    device, = gamepad.xinput_gamepads() if xinput else gamepad.connected_gamepads()
    gamepad.set_response_button(task_key="f", device=device, button=1)
    gamepad.set_response_button(task_key="g", device=device, button=2)
    assert not ResponsePress.for_task(("f",)) and not FixationSampler.start(1)
    visit = gamepad.GamepadVisit(responses=gamepad.load_responses(), response_device=device)
    with visit.activate():
        assert not FixationSampler.start(1)
        assert not ResponsePress.for_task(()) and not ResponsePress.for_task(("left",))
        for _ in range(2):
            reader = ResponsePress.for_task(("f",))
            keys = []
            for mask in [1, 0, 2, 0, 3, 1, 0, 1, 1]:
                pad.mask = mask << 12 if xinput else mask
                keys.append(reader.poll())
            assert keys == [None] * 7 + ["f", None]
        pad.connected = False
        assert reader.poll() is None and visit.lost_responses
        pad.connected = True
        assert not ResponsePress.for_task(("g",))


def test_actual_sampler_thread_ignores_held_press_and_closes(monkeypatch, pad):
    from threading import Event, current_thread

    device, = gamepad.xinput_gamepads()
    gamepad.set_response_button(task_key=None, device=device, button=1)
    visit = gamepad.GamepadVisit(responses=gamepad.load_responses(), response_device=device)
    started, ready, done = Event(), Event(), Event()
    values = iter([1, 0, 1, 1])
    presentation = current_thread()

    def read(_):
        assert current_thread() is not presentation
        started.set()
        ready.wait(3)
        value = next(values, None)
        if value is None:
            done.set()
        return value or 0

    monkeypatch.setattr(gamepad.Gamepad, "read", read)
    with visit.activate():
        sampler = FixationSampler.start(3)
        try:
            assert started.wait(2)
            sampler.present(0)
            ready.set()
            assert done.wait(2)
            assert sampler.practice_rt() is not None
        finally:
            sampler.close()
    assert not sampler._thread.is_alive()
    assert sampler.sampling().read_count >= 3 and sampler.sampling().longest_gap_s > 0
    (frame, sample), = sampler.observations()
    assert frame == 0 and sample.button == 1
    assert sample.observed_s >= sample.poll_gap_s > 0


def test_observation_spanning_flip_follows_display_and_excludes_terminal(pad, monkeypatch):
    device, = gamepad.xinput_gamepads()
    reader = ResponsePress(gamepad.GamepadVisit(), device, {1: FIXATION_BUTTON})
    sampler = FixationSampler(reader, 5)
    readings = iter([9.0, 9.020, 9.040])
    monkeypatch.setattr(gamepad_input, "perf_counter", lambda: next(readings))
    sampler.present(0)
    sampler.present(1)
    sampler.finish()
    sampler._presses = [(8.999, None), (9.021, 0.006), (9.040, 0.012)]
    (frame, sample), = sampler.observations()
    assert frame == 1 and sample.observed_s == pytest.approx(0.021)
    assert sample.poll_gap_s == 0.006 and sample.observed_rt_s is None


def test_pad_rt_is_supplemental_and_matches_actual_scored_event(tmp_path):
    task = PeripheralFixation(layout="vertical_bars", rule="both")
    events = [
        FixationEvent(event_index=i, start_frame=10*i, duration_frames=2, cue=task.cue_for(side))
        for i, side in enumerate(("left", "both"))
    ]
    raw = [
        ResponseRecord(
            response_index=i, key=FIXATION_BUTTON, frame_index=frame,
            gamepad=GamepadObservation(source="joystick", button=3, observed_s=t, poll_gap_s=.007),
        )
        for i, (frame, t) in enumerate([(1, .021), (11, .234), (12, .249)])
    ]
    onsets = {0: 0.0, 1: .201}
    results, scored = score_fixation_responses(
        events, raw, response_key="space", response_window_frames=5,
        fixation_target_onsets=[
            FixationTargetOnsetRecord(event_index=i, frame_index=i*10, time_s=t)
            for i, t in onsets.items()
        ], refresh_hz=60, gamepad_onsets_s=onsets,
    )
    assert [r.outcome for r in scored] == ["false_alarm", "hit", "false_alarm"]
    assert [r.rt_frames for r in scored] == [1, 1, None]
    assert all(r.rt_s is None and r.time_s is None for r in scored)
    assert [r.gamepad.observed_rt_s for r in scored] == [
        pytest.approx(.021), pytest.approx(.033), None,
    ]
    run = RunExecutionSummary(
        project_id="demo", run_id="run", condition_id="a", condition_name="Oddball",
        engine_name="fake", run_mode="test", completed_frames=30,
        fixation_responses=results, response_log=scored, gamepad_onsets_s=onsets,
    )
    assert RunExecutionSummary.model_validate_json(run.model_dump_json()) == run
    _write_result_tables(tmp_path, run)
    with (tmp_path / "gamepad_responses.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert float(rows[1]["observed_rt_ms"]) == pytest.approx(33)
    assert float(rows[1]["poll_gap_ms"]) == pytest.approx(7)
    assert rows[2]["observed_rt_ms"] == "" and rows[2]["matched_event_index"] == ""
    keyboard = ResponseRecord(response_index=0, frame_index=1, key="space", time_s=.025)
    assert "gamepad" not in keyboard.model_dump()
    plain = run.model_copy(update={"gamepad_onsets_s": {}, "response_log": [keyboard]})
    assert "gamepad_onsets_s" not in plain.model_dump()
    assert "gamepad_sampling" not in plain.model_dump()
    output = tmp_path / "keyboard"
    output.mkdir()
    _write_result_tables(output, plain)
    assert not (output / "gamepad_responses.csv").exists()
    assert not (output / "gamepad_sampling.csv").exists()
    session = SessionExecutionSummary(
        project_id="demo", session_id="visit", engine_name="fake", run_mode="test",
        run_results=[plain.model_copy(update={"run_id": "keyboard"}), run],
    )
    _write_result_tables(output, session)
    with (output / "gamepad_responses.csv").open(encoding="utf-8-sig") as f:
        session_rows = list(csv.DictReader(f))
    assert [row.pop("run_id") for row in session_rows] == ["run"] * 3
    assert session_rows == rows


@pytest.mark.parametrize("samples, expected", [
    ([], (0, 200)),  # no successful read
    ([.002, .117, .19], (.002, 115)),  # no press at the end of a long gap
    ([.121, .19], (0, 121)),  # late first read
    ([.002, .03], (.03, 170)),  # final gap
])
def test_coverage_without_a_press_includes_both_boundaries(
    monkeypatch, tmp_path, samples, expected,
):
    device = gamepad.Gamepad(0, "Test", "joystick", 8)
    reader = ResponsePress(gamepad.GamepadVisit(), device, {3: FIXATION_BUTTON})
    sampler = FixationSampler(reader, 1)
    ticks = iter([7., *(7. + t for t in samples), 7.2])
    monkeypatch.setattr(gamepad_input, "perf_counter", lambda: next(ticks))
    monkeypatch.setattr(reader, "poll", lambda: None)
    monkeypatch.setattr(gamepad_input, "sleep", lambda _: None)
    monkeypatch.setattr(sampler._stop, "is_set", lambda: sampler._read_count >= len(samples))
    sampler.present(0)
    sampler._sample()
    sampler.finish()
    run = RunExecutionSummary(
        project_id="demo", run_id="run", condition_id="a", condition_name="Oddball",
        engine_name="fake", run_mode="test", completed_frames=1,
        gamepad_sampling=sampler.sampling(),
    )
    _write_result_tables(tmp_path, run)
    assert not (tmp_path / "gamepad_responses.csv").exists()
    with (tmp_path / "gamepad_sampling.csv").open(encoding="utf-8-sig") as f:
        row, = csv.DictReader(f)
    assert int(row["read_count"]) == len(samples)
    assert (float(row["gap_start_s"]), float(row["longest_gap_ms"])) == expected
