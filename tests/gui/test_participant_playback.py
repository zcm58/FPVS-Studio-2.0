"""Live handoff and shutdown with real Qt windows and a synthetic presentation worker."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event

import pytest
from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from fpvs_studio.engines.base import ResolvedTaskStep
from fpvs_studio.gui.participant_input import TaskView
from fpvs_studio.gui.participant_playback import QtPresenter
from fpvs_studio.gui.participant_screen import ScreenFitError
from fpvs_studio.gui.participant_transition import TransitionView


def test_presenter_refuses_to_block_gui_thread(qtbot):
    presenter = QtPresenter({})
    with pytest.raises(RuntimeError, match="presentation worker"):
        presenter.open({})
    presenter.close()


def test_transition_rejects_unreadable_instructions(qtbot):
    with pytest.raises(ScreenFitError, match="Shorten"):
        TransitionView(
            QSize(800, 500), heading="Instructions", body="Study these examples. " * 400,
            countdown_seconds=None, continue_key="space", continue_prompt=None,
        )


@contextmanager
def _running(qtbot, work, size=(960, 600), pages=None, on_interrupt=None):
    """Pump Qt from the test thread, never inside the presentation callback."""
    presenter = QtPresenter(pages or {})

    def visit():
        try:
            scale = ratio
            physical = tuple(round(d * scale) for d in size)
            assert presenter.open(
                {"fullscreen": False, "windowed_size_px": physical}, on_interrupt=on_interrupt,
            ) == physical
            return work(presenter)
        finally:
            presenter.close()

    ratio = QGuiApplication.primaryScreen().devicePixelRatio()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(visit)

        def ready(kind, previous=None):
            def waiting():
                if future.done():
                    future.result()
                    pytest.fail("Visit finished before presenting the expected page.")
                stage = presenter._stage
                return bool(stage and stage._ready and isinstance(stage._view, kind)
                            and stage._view is not previous)

            qtbot.waitUntil(waiting, timeout=7500)
            return presenter._stage._view

        try:
            yield future, ready, presenter
        finally:
            if not future.done():
                qtbot.waitUntil(
                    lambda: future.done() or presenter._stage is not None, timeout=1500,
                )
                if not future.done():
                    presenter.abort()
                qtbot.waitUntil(future.done, timeout=7500)


def _prompt(presenter):
    return presenter.show_text(
        heading="Condition 1 of 3",
        body="Look at the center of the screen.\n\n" + "Remember the pictures. " * 6,
        countdown_seconds=None, continue_key="space", continue_prompt="Press Space to begin.",
    )


@pytest.mark.parametrize("size", [(800, 500), (960, 600)])
def test_worker_handoff_waits_for_focus_and_recovers_after_stream(qtbot, tmp_path, size):
    step = ResolvedTaskStep(
        task_id="visit", step_id="answer", kind="questionnaire", question_id="review",
        prompt="Which picture do you remember?", response_kind="short_text",
        submission_mode="explicit", timeout_s=4,
    )

    def visit(presenter):
        assert not _prompt(presenter)
        presenter.cover()
        presenter.hide()
        presenter.cover()
        answer = presenter.show_task(step, tmp_path)
        finished = presenter.show_text(
            heading="All done!", body="Thanks for your time!", countdown_seconds=0.1,
            continue_key=None, continue_prompt=None,
        )
        return answer, finished

    with _running(qtbot, visit, size) as (future, ready, presenter):
        prompt = ready(TransitionView)
        assert prompt.isActive() and prompt.size() == QSize(*size)
        assert prompt.rootObject().property("fits")
        QTest.keyClick(prompt, Qt.Key.Key_Return)
        assert presenter._stage._ready
        QTest.keyClick(prompt, Qt.Key.Key_Space)
        task = ready(TaskView)
        assert task.isActive() and task.size() == QSize(*size)
        assert not task.form.entry()
        QTest.keyClick(task, Qt.Key.Key_A)
        QTest.keyClick(task, Qt.Key.Key_Return)
        qtbot.waitUntil(future.done, timeout=7500)
        answer, aborted = future.result()
        assert not aborted and not answer.aborted and not answer.timed_out
        assert answer.text_value == "a" and answer.reaction_time_s >= 0
        assert presenter._stage is None


@pytest.mark.parametrize("interrupt", ["escape", "close", "external", "focus", "timeout"])
def test_interrupted_text_retains_partial_response(qtbot, tmp_path, interrupt):
    step = ResolvedTaskStep(
        task_id="visit", step_id="answer", kind="questionnaire", question_id="review",
        prompt="Which picture do you remember?", response_kind="short_text",
        submission_mode="explicit", timeout_s=0.25 if interrupt == "timeout" else 4,
    )

    with _running(qtbot, lambda p: p.show_task(step, tmp_path)) as (future, ready, presenter):
        task = ready(TaskView)
        QTest.keyClick(task, Qt.Key.Key_R)
        if interrupt == "escape":
            QTest.keyClick(task, Qt.Key.Key_Escape)
        elif interrupt == "close":
            task.close()
        elif interrupt == "focus":
            task.hide()
        elif interrupt == "external":
            presenter.abort()
        qtbot.waitUntil(future.done, timeout=6000)
        answer = future.result()
        assert answer.text_value == "r"
        assert answer.timed_out == (interrupt == "timeout")
        assert answer.aborted == (interrupt != "timeout")


def test_interrupt_while_native_window_owns_display_prevents_reentry(qtbot):
    interrupted, playing = Event(), Event()

    def visit(presenter):
        presenter.cover()
        presenter.hide()
        playing.set()
        assert interrupted.wait(5)
        return _prompt(presenter)

    with _running(qtbot, visit, on_interrupt=interrupted.set) as (future, _, presenter):
        qtbot.waitUntil(playing.is_set)
        assert presenter._stage._view is None
        presenter.abort()
        qtbot.waitUntil(future.done)
        assert future.result() is True
        assert presenter._stage is None


def test_bad_page_fails_visibly_and_following_launch_works(qtbot):
    def bad(p):
        return p.show_text(
            heading="Instructions", body="Study these examples. " * 400,
            countdown_seconds=None, continue_key="space", continue_prompt=None,
        )

    with _running(qtbot, bad) as (future, _, _):
        qtbot.waitUntil(future.done)
        with pytest.raises(RuntimeError, match="Shorten"):
            future.result()
    with _running(qtbot, _prompt) as (future, ready, _):
        QTest.keyClick(ready(TransitionView), Qt.Key.Key_Escape)
        qtbot.waitUntil(future.done)
        assert future.result()


def _activate(view, key):
    item = next(c for c in view.rootObject().childItems() if c.objectName() == key)
    assert item.isVisible() and item.isEnabled()
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     point.toPoint())


@pytest.mark.parametrize("mode", ["compact", "full"])
@pytest.mark.parametrize("stop", ["before", "after", "complete"])
def test_linked_visit_journal_and_export_parity(qtbot, tmp_path, mode, stop):
    """Replay identical raw Qt input against the neutral renderer boundary."""
    import csv

    from scripts.participant_probe.visit_fixture import memory_project
    from tests.unit.runtime_launcher_helpers import StubEngine

    from fpvs_studio.core.compiler import compile_session_plan
    from fpvs_studio.gui.participant_appearance import collect_appearances
    from fpvs_studio.runtime.run_worker import RuntimeWorker
    from fpvs_studio.runtime.task_runner import read_task_response_journal

    root = tmp_path / "live"
    project = memory_project(root)
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=311)
    original = plan.model_dump_json()
    appearance = collect_appearances(project)
    # A later draft change cannot affect this request or the compiled data.
    project.task_modules[-1].steps[0].screen_designs.clear()
    assert plan.model_dump_json() == original
    inputs = []

    class Capture(StubEngine):
        def render_task_step(self, step, project_root):
            if self.presenter is None:
                expected, answer = replay.pop(0)
                assert step == expected
                return answer
            response = self.presenter.show_task(step, project_root)
            inputs.append((step, response))
            return response

    def execute(folder, presenter):
        folder.mkdir(exist_ok=True)
        engine = Capture({})
        engine.presenter = presenter
        return RuntimeWorker(engine).execute_session(
            folder, plan, folder / "runs/P0_session01", participant_number="0",
            participant_session_number=1, relative_output_dir="runs/P0_session01",
            runtime_options={
                "serial_enabled": False, "export_mode": mode, "experiment_test_mode": True,
            },
        )

    with _running(qtbot, lambda p: execute(root, p), pages=appearance) as (future, ready, _):
        study = ready(TaskView)
        QTest.keyClick(study, Qt.Key.Key_Escape if stop == "before" else Qt.Key.Key_Space)
        if stop != "before":
            recognition = ready(TaskView, study)
            _activate(recognition, "option-sun")
            if stop == "after":
                QTest.keyClick(recognition, Qt.Key.Key_Escape)
            else:
                for name in ("sun", "balloon", "flower", "leaf", "moon"):
                    _activate(recognition, "option-" + name)
                _activate(recognition, "submit")
                rating = ready(TaskView, recognition)
                assert rating.rootObject().property("color").name() == "#202440"
                _activate(rating, "rating-4")
                _activate(rating, "submit")
                text = ready(TaskView, rating)
                for key in ("L", "E", "A", "F", "Return"):
                    QTest.keyClick(text, getattr(Qt.Key, "Key_" + key))
        qtbot.waitUntil(future.done, timeout=6000)
        actual = future.result()

    replay = inputs.copy()
    reference = tmp_path / "replay"
    expected = execute(reference, None)
    assert not replay and expected.aborted == actual.aborted == (stop != "complete")
    records = actual.run_results[0].task_responses
    assert len(records) == {"before": 1, "after": 2, "complete": 4}[stop]
    assert expected.run_results[0].task_responses == records
    assert plan.model_dump_json() == original
    if stop == "complete":
        assert records[1].score == 4 and records[1].image_memory.exact_set_correct
        assert records[2].numeric_value == 4 and records[3].text_value == "leaf"
    elif stop == "after":
        assert records[1].selected_option_ids == ["sun"] and records[1].score is None
    relative = "runs/P0_session01" if mode == "full" else "logs"
    if mode == "full":
        journal = next((root / relative).rglob("task_responses.jsonl"))
        assert read_task_response_journal(journal) == records
        assert journal.read_bytes() == (reference / journal.relative_to(root)).read_bytes()

    def rows(folder):
        with (folder / relative / "task_responses.csv").open(encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    written, repeated = rows(root), rows(reference)
    assert len(written) == len(repeated) == len(records)
    for left, right in zip(written, repeated, strict=True):
        if mode == "compact":
            assert left.pop("logged_at_utc") and right.pop("logged_at_utc")
        assert left == right


def test_continue_controller_only_arms_on_navigation(qtbot, tmp_path, monkeypatch):
    from fpvs_studio.runtime import gamepad

    masks = iter([4, 0, 4, 4, 0, 4])
    device = gamepad.Gamepad(0, "Logitech", "sample", 10)
    monkeypatch.setattr(gamepad.Gamepad, "read", lambda _: next(masks))
    monkeypatch.setattr(gamepad.ContinuePress, "open", lambda: gamepad.ContinuePress(device, 3))

    def visit(presenter):
        assert not _prompt(presenter)
        step = ResolvedTaskStep(task_id="a", step_id="b", kind="instruction",
                                response_kind="continue")
        assert presenter.show_task(step, tmp_path).key == "gamepad-continue"
        return presenter.show_task(ResolvedTaskStep(
            task_id="a", step_id="question", kind="questionnaire", question_id="name",
            response_kind="short_text", prompt="Name?",
        ), tmp_path)

    with _running(qtbot, visit) as (future, ready, presenter):
        qtbot.waitUntil(lambda: bool(presenter._stage and presenter._stage._ready
                                    and isinstance(presenter._stage._view, TaskView)
                                    and not presenter._stage._view.allows_controller_continue))
        assert not presenter._stage._buttons.isActive()
        QTest.keyClick(ready(TaskView), Qt.Key.Key_Escape)
        qtbot.waitUntil(future.done)
        assert future.result().aborted


def test_gamepad_loss_hands_live_page_to_keyboard(qtbot, tmp_path, monkeypatch):
    from tests.gamepad_simulator import SimulatedPad

    from fpvs_studio.runtime import gamepad

    pad = SimulatedPad(monkeypatch, tmp_path)
    answers, navigation = pad.assign()
    visit = gamepad.GamepadVisit(answers, navigation)
    original = QtPresenter.open

    def checked_open(self, *args, **kwargs):
        with visit.activate():
            return original(self, *args, **kwargs)

    monkeypatch.setattr(QtPresenter, "open", checked_open)
    with _running(qtbot, _prompt) as (future, ready, presenter):
        prompt = ready(TransitionView)
        qtbot.waitUntil(lambda: pad.polls > 0)
        pad.connected = False
        qtbot.waitUntil(lambda: visit.lost_navigation)
        assert not future.done() and not presenter._stage._buttons.isActive()
        assert "keyboard" in prompt.rootObject().property("footer")
        assert prompt.rootObject().property("fits")
        QTest.keyClick(prompt, Qt.Key.Key_Space)
        qtbot.waitUntil(future.done)
        assert future.result() is False


def test_gamepad_task_key_handoff_rearms_for_next_screen(qtbot, tmp_path, monkeypatch):
    from fpvs_studio.runtime import gamepad

    device = gamepad.Gamepad(0, "Test pad", "test", 10)
    visit = gamepad.GamepadVisit(
        responses=gamepad.ResponseBindings(slot=0, device="test", fixation=2, tasks={"f": 1}),
        response_device=device,
    )
    original = QtPresenter.open
    masks = iter([1, 0, 2, 0, 1, 1, 0, 1])

    def checked_open(self, *args, **kwargs):
        with visit.activate():
            return original(self, *args, **kwargs)

    monkeypatch.setattr(QtPresenter, "open", checked_open)
    monkeypatch.setattr(gamepad.Gamepad, "read", lambda _: next(masks))

    def run(presenter):
        return [presenter.show_task(ResolvedTaskStep(
            task_id="task", step_id=f"answer-{i}", kind="raw_key",
            response_kind="raw_key", allowed_keys=("f",), body="Press F.",
        ), tmp_path).key for i in range(2)]

    with _running(qtbot, run) as (future, _, _presenter):
        qtbot.waitUntil(future.done, timeout=7500)
        assert future.result() == ["f", "f"]
        assert not list(masks)
