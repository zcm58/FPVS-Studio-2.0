"""Exercise the desktop presenter and real engine loop without Qt, PsychoPy or hardware."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from tests.unit.test_psychopy_engine import (
    _build_fake_psychopy,
    _patch_fake_psychopy,
    _RecordingTriggerBackend,
    _tiny_run_spec,
)
from tests.unit.test_psychopy_scenes import _scene

from fpvs_studio.core.run_spec import FixationEvent, TriggerEvent
from fpvs_studio.engines import participant_engine, psychopy_scenes
from fpvs_studio.engines.base import ResolvedTaskStep, TaskEngineInput
from fpvs_studio.engines.participant_engine import ParticipantEngine
from fpvs_studio.engines.psychopy_engine import PsychoPyEngine
from fpvs_studio.runtime import windows_display

_OPTIONS = {"experiment_test_mode": True, "timing_warmup_frames": 0}
_QUESTION = ResolvedTaskStep(
    "ask", "recall", "questionnaire", response_kind="short_text", question_id="word",
)


class _Handle:
    """Pyglet window with simulated focus notifications and region checks."""

    def __init__(self, hwnd):
        self._hwnd = hwnd
        self.visible = True
        self.handlers = {}
        self.origin = (0, 0)

    def set_visible(self, visible):
        self.visible = visible

    def push_handlers(self, **handlers):
        assert not self.handlers
        self.handlers = handlers

    def remove_handlers(self, **handlers):
        assert self.handlers == handlers
        self.handlers.clear()

    def get_location(self):
        return self.origin

    def set_mouse_platform_visible(self, visible):
        assert not visible

    def switch_to(self):
        pass

    def activate(self):
        pass

    def dispatch_events(self):
        pass


class _Presenter:
    def __init__(self):
        self.events = []
        self.windows = []
        self.answer = TaskEngineInput(text_value="violet", reaction_time_s=1.2)
        self.viewport = (1920, 1080)

    def open(self, runtime_options, *, on_interrupt):
        self.interrupt = on_interrupt
        self.events.append("open")
        return self.viewport

    def _check_released(self):
        for window in self.windows:
            assert not window.winHandle.handlers
            assert window.closed or (not window.fullscr and not window.winHandle.visible)

    def show_text(self, **kwargs):
        self._check_released()
        self.events.append(kwargs)
        return False

    def show_task(self, step, project_root):
        self._check_released()
        self.events.append((step, project_root))
        return self.answer

    def cover(self):
        self.events.append("cover")

    def hide(self):
        self.events.append("hide")

    def abort(self):
        self.events.append("abort")

    def close(self):
        self._check_released()
        self.events.append("close")


@pytest.fixture
def rig(monkeypatch, sample_project, sample_project_root):
    presenter = _Presenter()
    engine = ParticipantEngine(presenter)
    run = _tiny_run_spec(sample_project, sample_project_root)
    captures = {}
    fake = _build_fake_psychopy(captures, flip_times=[])
    fake.event = SimpleNamespace()
    _patch_fake_psychopy(monkeypatch, engine, fake)
    old_window = fake.visual.Window

    def create(**kwargs):
        window = old_window(**kwargs)
        window.fullscr = kwargs["fullscr"]
        window.winHandle = _Handle(1 + len(presenter.windows))
        window.colorSpace = "rgb"
        presenter.windows.append(window)
        return window

    fake.visual.Window = create
    api = Mock()
    api.GetForegroundWindow.side_effect = lambda: presenter.windows[-1].winHandle._hwnd
    api.IsWindow.side_effect = lambda hwnd: not presenter.windows[hwnd - 1].closed
    api.IsWindowVisible.side_effect = lambda hwnd: presenter.windows[hwnd - 1].winHandle.visible
    monkeypatch.setattr(participant_engine, "ctypes", SimpleNamespace(
        windll=SimpleNamespace(user32=api), c_void_p=int,
    ))
    return SimpleNamespace(
        presenter=presenter, engine=engine, api=api, windows=presenter.windows, run=run,
        root=sample_project_root, captures=captures, backend=_RecordingTriggerBackend(),
    )


def _play(rig, options=_OPTIONS):
    return rig.engine.run_condition(
        rig.run, rig.root, runtime_options=options, trigger_backend=rig.backend,
    )


def test_all_participant_gates_and_pre_tasks_run_without_native_window(rig):
    engine = rig.engine
    engine.open_session(runtime_options={**_OPTIONS, "completion_screen_seconds": 1.25})
    assert engine.current_display_size_px() == (1920, 1080)
    assert not engine.show_transition_screen(
        heading="Read", body="Study words", continue_key="space", continue_prompt="Begin",
    )
    assert not engine.show_block_break_screen(
        completed_block_index=0, total_block_count=2, next_block_index=1,
    )
    assert not engine.show_condition_feedback_screen(
        heading="Result", body="Three correct", continue_key="return",
    )
    assert not engine.show_completion_screen(
        completed_condition_count=2, total_condition_count=2, was_aborted=False,
    )
    study = ResolvedTaskStep("words", "study", "study", duration_s=5)
    assert engine.render_task_step(study, rig.root) is rig.presenter.answer
    engine.close_session()
    _, transition, pause, feedback, completion, task, close = rig.presenter.events
    assert transition == dict(heading="Read", body="Study words", continue_prompt="Begin",
                              countdown_seconds=None, continue_key="space")
    assert pause["body"] == "Press Space to continue to Block 2."
    assert feedback["body"] == "Three correct" and feedback["continue_key"] == "return"
    assert completion["heading"] == "All done!" and completion["countdown_seconds"] == 1.25
    assert task == (study, rig.root) and close == "close"
    assert engine.current_display_size_px() is None
    assert not rig.windows


@pytest.mark.parametrize("fullscreen", [True, False])
def test_repeated_handoffs_release_window_before_answers_and_keep_single_probe(rig, fullscreen):
    options = {**_OPTIONS, "fullscreen": fullscreen, "windowed_size_px": (1920, 1080)}
    assert rig.engine.measure_refresh_hz(runtime_options=options) == 60
    assert rig.windows[0].closed
    rig.engine.open_session(runtime_options=options)
    for _ in range(2):
        assert not rig.engine.show_transition_screen(heading="Start", continue_key="space")
        summary = _play(rig, options)
        assert summary.completed_frames == rig.run.display.total_frames
        assert not summary.aborted
        assert len(summary.frame_intervals) == summary.completed_frames
        assert rig.engine.render_task_step(_QUESTION, rig.root) is rig.presenter.answer
        assert rig.windows[-1].closed == fullscreen
    rig.engine.close_session()
    assert len(rig.windows) == (3 if fullscreen else 2)
    assert all(win.closed and win.kwargs["checkTiming"] is False for win in rig.windows)
    assert [key for key, _ in rig.captures["events"]].count("getActualFrameRate") == 1
    assert [(r["frame_index"], r["code"]) for r in rig.backend.records] == [
        (event.frame_index, event.code) for event in rig.run.trigger_events
    ] * 2
    assert rig.presenter.events.count((_QUESTION, rig.root)) == 2


def _scene_run(run):
    return run.model_copy(update={
        "scene_stream": _scene(), "stimulus_sequence": [], "fixation_events": [],
        "display": run.display.model_copy(update={"total_frames": 6}),
        "fixation": run.fixation.model_copy(update={"show_cross": False}),
        "trigger_events": [TriggerEvent(frame_index=2, code=55, label="target")],
    })


def test_scene_preparation_precedes_fixation_without_another_handoff_or_blank(rig, monkeypatch):
    rig.run = _scene_run(rig.run)
    options = {**_OPTIONS, "timing_warmup_frames": 240}
    sync = []
    monkeypatch.setattr(psychopy_scenes, "synchronize_gpu", lambda: sync.append("sync"))
    rig.engine.prepare_condition(rig.run, rig.root, runtime_options=options)
    assert not rig.engine.show_transition_screen(heading="Fixate", continue_key="space")
    assert not rig.windows
    fixation = ResolvedTaskStep(
        "masking", "fixation", "instruction", body="+", duration_s=2, duration_frames=120,
        background_rgb=rig.run.scene_stream.background_rgb, show_footer=False,
    )
    result = rig.engine.render_task_step(fixation, rig.root)
    assert not result.aborted
    assert sync == ["sync"]
    window = rig.windows[-1]
    assert window._flip_index == 6 + 120
    before_playback = list(rig.presenter.events)
    monkeypatch.setattr(
        rig.engine, "_prepare_condition_playback",
        lambda *a: pytest.fail("prepared twice after fixation"),
    )
    summary = _play(rig, options)
    assert summary.completed_frames == 6 and not summary.aborted
    assert rig.presenter.events == before_playback
    assert window._flip_index == 6 + 120 + 6 + 1
    assert sync == ["sync", "sync"]
    assert [(r["frame_index"], r["code"]) for r in rig.backend.records] == [(2, 55)]
    rig.engine.render_task_step(_QUESTION, rig.root)
    assert window.closed
    rig.engine.close_session()


def test_wrong_backend_does_not_request_the_display(rig):
    with pytest.raises(ValueError, match="connected trigger backend"):
        rig.engine.run_condition(rig.run, rig.root, runtime_options=_OPTIONS)
    assert not rig.windows and not rig.presenter.events


@pytest.mark.parametrize("failure", ["focus", "viewport", "monitor", "cover"])
def test_handoff_failure_blocks_frame_zero_releases_both_surfaces_and_allows_restart(
    rig, monkeypatch, failure,
):
    with monkeypatch.context() as patch:
        if failure == "focus":
            patch.setattr(rig.api.GetForegroundWindow, "side_effect", lambda: 999)
        elif failure == "viewport":
            patch.setattr(rig.presenter, "viewport", (1920, 1200))
        elif failure == "monitor":
            patch.setattr(windows_display, "query_windows_monitors", lambda: (
                windows_display.WindowsMonitor(r"\\.\DISPLAY1", True, 1920, 1080, -1920, 0),
            ))
        else:
            patch.setattr(rig.presenter, "hide", Mock(side_effect=RuntimeError("lost cover")))
        with pytest.raises(RuntimeError, match="focus|display|lost cover"):
            _play(rig)
    rig.engine.close_session()
    assert not rig.backend.records
    assert rig.windows[-1].closed
    assert rig.presenter.events.count("close") == 1
    assert not _play(rig).aborted
    rig.engine.close_session()


def test_failure_to_destroy_fullscreen_window_never_enables_question(rig):
    _play(rig)
    rig.api.IsWindow.side_effect = lambda hwnd: True
    with pytest.raises(RuntimeError, match="did not release"):
        rig.engine.render_task_step(_QUESTION, rig.root)
    rig.engine.close_session()
    assert (_QUESTION, rig.root) not in rig.presenter.events


@pytest.mark.parametrize("event", ["on_close", "on_deactivate", "on_key_press", "shutdown"])
def test_interrupted_stream_aborts_cleanly_without_gui_callback(rig, monkeypatch, event):
    from tests.unit.test_psychopy_engine import _FakeWindow

    original_flip = _FakeWindow.flip

    def interrupt(window):
        stamp = original_flip(window)
        if window._flip_index == 7:
            if event == "shutdown":
                rig.presenter.interrupt()
            elif event == "on_key_press":
                assert window.winHandle.handlers[event](32, 0) is None
                assert window.winHandle.handlers[event](0xFF1B, 0)
            else:
                assert window.winHandle.handlers[event]()
        return stamp

    monkeypatch.setattr(_FakeWindow, "flip", interrupt)
    summary = _play(rig)
    assert summary.aborted and summary.completed_frames == 1
    assert summary.abort_reason
    rig.engine.close_session()
    assert "abort" not in rig.presenter.events
    assert rig.windows[-1].closed


def test_abort_on_page_wakes_presenter_and_disposed_session_is_idempotent(rig):
    rig.engine.open_session(runtime_options=_OPTIONS)
    rig.engine.abort()
    assert rig.engine.render_task_step(_QUESTION, rig.root).aborted
    rig.engine.close_session()
    rig.engine.close_session()
    assert rig.presenter.events == ["open", "abort", "close"]


def test_native_tutorial_attempt_and_return_to_manual_prompt(rig):
    rig.engine.open_session(runtime_options=_OPTIONS)
    assert not rig.engine.show_transition_screen(heading="Practice", continue_key="space")
    result = rig.engine.run_fixation_tutorial_attempt(rig.run, target_delay_seconds=0)
    assert not result.hit and not result.aborted
    assert rig.windows[0]._flip_index == 6 + 1 + rig.run.fixation.response_window_frames
    assert not rig.engine.show_transition_screen(heading="Try again", continue_key="space")
    assert rig.windows[0].closed
    assert rig.presenter.events[-1]["heading"] == "Try again"
    rig.engine.close_session()


def test_native_timing_and_trigger_callbacks_match_standalone_engine(rig, monkeypatch):
    run = rig.run
    run.fixation_events = [FixationEvent(event_index=0, start_frame=3, duration_frames=1)]
    plan = run.model_dump_json()
    standalone = PsychoPyEngine()
    baseline = {}
    backend = _RecordingTriggerBackend()
    _patch_fake_psychopy(monkeypatch, standalone, _build_fake_psychopy(baseline, flip_times=[]))
    expected = standalone.run_condition(
        run, rig.root, runtime_options=_OPTIONS, trigger_backend=backend,
    )
    standalone.close_session()
    actual = _play(rig)
    rig.engine.close_session()
    assert run.model_dump_json() == plan
    assert rig.windows[0].callback_names == baseline["window"].callback_names
    assert {name for name in rig.windows[0].callback_names} == {"_emit_trigger"}
    assert [(item.event_index, item.frame_index) for item in actual.fixation_target_onsets] == [
        (item.event_index, item.frame_index) for item in expected.fixation_target_onsets
    ] == [(0, 3)]
    for current, prior in zip(rig.backend.records, backend.records, strict=True):
        assert current == {**prior, "time_s": pytest.approx(prior["time_s"])}
    assert [item.draw_count for item in rig.captures["shape_stims"]] == [
        item.draw_count for item in baseline["shape_stims"]
    ]


def test_selected_secondary_monitor_can_have_negative_origin(rig, monkeypatch):
    monkeypatch.setattr(windows_display, "query_windows_monitors", lambda: (
        windows_display.WindowsMonitor(r"\\.\DISPLAY1", True, 1920, 1080),
        windows_display.WindowsMonitor(r"\\.\DISPLAY2", False, 1920, 1080, -1920, 0),
    ))
    monkeypatch.setattr(_Handle, "get_location", lambda self: (-1920, 0))
    monkeypatch.setattr(windows_display, "windows_window_device_name", lambda _: r"\\.\DISPLAY2")
    options = {**_OPTIONS, "display_device_name": r"\\.\display2"}
    assert not _play(rig, options).aborted
    assert rig.windows[0].screen == 1
    rig.engine.close_session()


def test_escape_on_first_handoff_flip_prevents_playback_and_trigger_output(rig, monkeypatch):
    from tests.unit.test_psychopy_engine import _FakeWindow

    def cancel(window):
        assert window.winHandle.handlers["on_key_press"](0xFF1B, 0)

    monkeypatch.setattr(_FakeWindow, "flip", cancel)
    with pytest.raises(RuntimeError, match="Escape"):
        _play(rig)
    assert not rig.backend.records
    assert rig.windows[0].closed
    assert rig.presenter.events[-1] == "close"


@pytest.mark.parametrize("change", ["none", "focus", "queued", "size"])
def test_consecutive_scenes_in_one_window_recheck_focus_before_frame_zero(rig, monkeypatch, change):
    rig.run = _scene_run(rig.run)
    monkeypatch.setattr(psychopy_scenes, "synchronize_gpu", lambda: None)
    rig.engine.prepare_condition(rig.run, rig.root, runtime_options=_OPTIONS)
    assert _play(rig).completed_frames == 6
    window, = rig.windows
    before = list(rig.presenter.events)
    if change == "focus":
        rig.api.GetForegroundWindow.side_effect = lambda: 999
    elif change == "queued":
        handle = window.winHandle
        monkeypatch.setattr(handle, "dispatch_events", lambda: handle.handlers["on_deactivate"]())
    elif change == "size":
        window.frameBufferSize = (800, 600)
    rig.run = rig.run.model_copy(update={"run_id": "next"})
    if change == "none":
        rig.engine.prepare_condition(rig.run, rig.root, runtime_options=_OPTIONS)
        assert _play(rig).completed_frames == 6
        assert rig.presenter.events == before
        assert len(rig.backend.records) == 2
        assert window._flip_index == 6 + 2 * (6 + 1)
    else:
        with pytest.raises(RuntimeError, match="focus|display"):
            rig.engine.prepare_condition(rig.run, rig.root, runtime_options=_OPTIONS)
            _play(rig)
        assert len(rig.backend.records) == 1
        assert window._flip_index == 6 + 6 + 1
    rig.engine.close_session()
    assert rig.windows == [window] and window.closed


def test_hidden_diagnostic_window_drains_old_deactivation_before_rearming(rig, monkeypatch):
    options = {**_OPTIONS, "fullscreen": False, "windowed_size_px": (1920, 1080)}
    assert not _play(rig, options).aborted
    rig.engine.render_task_step(_QUESTION, rig.root)
    window, = rig.windows
    handle = window.winHandle
    assert not handle.visible
    monkeypatch.setattr(handle, "dispatch_events", lambda: handle.handlers["on_deactivate"]())
    assert not _play(rig, options).aborted
    assert rig.windows == [window] and handle.visible
    rig.engine.close_session()
