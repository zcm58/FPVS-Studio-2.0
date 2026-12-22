"""Studio's live task controls on a real Qt Quick window with synthetic answers."""

from __future__ import annotations

from contextlib import contextmanager

import pytest
from PySide6.QtCore import QEvent, QPointF, QSize, Qt
from PySide6.QtGui import QInputMethodEvent, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from tests.unit.runtime_launcher_helpers import StubEngine

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.task_models import (
    TaskBinding,
    TaskBranchRule,
    TaskDisplayItem,
    TaskModule,
    TaskQuestion,
    TaskStep,
)
from fpvs_studio.engines.base import ResolvedTaskItem, ResolvedTaskStep
from fpvs_studio.gui.participant_input import TaskView, key_name
from fpvs_studio.gui.participant_pages import build_task_page
from fpvs_studio.runtime.task_runner import (
    TaskResponseCheckpoint,
    read_task_response_journal,
    run_task_modules,
)


@pytest.mark.parametrize("code,name", [
    (Qt.Key.Key_Return, "return"), (Qt.Key.Key_Escape, "escape"),
    (Qt.Key.Key_Backspace, "backspace"), (Qt.Key.Key_Left, "left"),
    (Qt.Key.Key_1, "1"), (Qt.Key.Key_A, "a"), (Qt.Key.Key_Space, "space"),
])
def test_normalize_keys(code, name):
    event = QKeyEvent(QEvent.Type.KeyPress, code, Qt.KeyboardModifier.NoModifier)
    assert key_name(event) == name


def _choices(count=4, *, rating=False):
    return tuple(
        ResolvedTaskItem(
            item_id=f"rating-{n}" if rating else str(n), text=str(n), selectable=n != 1,
        ) for n in range(1, count + 1)
    )


def _question(kind, **kwargs):
    return ResolvedTaskStep(
        task_id="participant", step_id="recall", kind="questionnaire", response_kind=kind,
        question_id="response", prompt="What do you remember from the previous condition?",
        **kwargs,
    )


@contextmanager
def _shown(qtbot, project_root, step, *, size=None, arm=True):
    size = size or QSize(960, 600)
    page = build_task_page(step, project_root, None, size)
    view = TaskView(step, page, size)
    answers = []
    view.answered.connect(answers.append)
    try:
        view.show()
        view.requestActivate()
        qtbot.waitUntil(lambda: view.isExposed() and view.isActive())
        assert view.size() == size
        if arm:
            view.start_input()
        cells = {i.objectName(): i for i in view.rootObject().childItems() if i.objectName()}
        for cell in cells.values():
            assert not cell.property("fitError")
            assert 0 <= cell.x() <= size.width() - cell.width()
            assert 0 <= cell.y() <= size.height() - cell.height()
        yield view, cells, answers
    finally:
        # QQuickView is a QWindow, outside qtbot's QWidget cleanup.
        view.close()
        view.deleteLater()


def _center(item):
    return item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()


def _click(view, item):
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _center(item))


def _enter(view, value):
    event = QInputMethodEvent()
    event.setCommitString(value)
    QApplication.sendEvent(view.activeFocusItem(), event)


@pytest.mark.parametrize("size", [QSize(800, 500), QSize(960, 600)])
def test_explicit_revisions_keep_selection_order_and_submit_position(qtbot, tmp_path, size):
    step = _question(
        "multiple_choice", items=_choices(), minimum_selections=2, maximum_selections=2,
        submission_mode="explicit", submit_label="Confirm choices",
    )
    with _shown(qtbot, tmp_path, step, size=size) as (view, cells, answers):
        submit = cells["submit"]
        for option in ("option-1", "option-2"):
            _click(view, cells[option])
        assert not submit.isEnabled()
        QTest.keyClick(view, Qt.Key.Key_Return)
        assert not answers
        _click(view, cells["option-4"])
        _click(view, cells["option-3"])
        assert not cells["option-2"].property("picked")  # Oldest rolls off.
        assert submit.isEnabled()
        _click(view, submit)
        QTest.keyClick(view, Qt.Key.Key_Return)
        view.expire()
        view.close()
        result, = answers
        assert result.displayed_item_ids == ("1", "2", "3", "4")
        assert result.selected_item_ids == ("4", "3")
        assert result.key == "mouse-submit"
        assert result.mouse_button == 0 and result.key_reaction_time_s is None
        p = _center(submit)
        scale = view.devicePixelRatio()
        assert result.mouse_position_px == pytest.approx((
            (p.x() - size.width() / 2) * scale, (size.height() / 2 - p.y()) * scale,
        ), abs=1.5)


def test_immediate_choice_ignores_presentation_input_and_times_auxiliary_key(qtbot, tmp_path):
    step = _question("single_choice", items=_choices(), allowed_keys=("y", "n", "space"))
    with _shown(qtbot, tmp_path, step, arm=False) as (view, cells, answers):
        assert "submit" not in cells
        _click(view, cells["option-3"])
        QTest.keyClick(view, Qt.Key.Key_N)
        view.start_input()
        QTest.keyClick(view, Qt.Key.Key_Y)
        assert not answers
        p = _center(cells["option-2"])
        QTest.mousePress(view, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, p)
        result, = answers
        assert result.selected_item_ids == ("2",)
        assert result.key == "y"
        assert result.mouse_button == 2
        assert 0 <= result.key_reaction_time_s <= result.reaction_time_s
        assert 0 <= result.key_duration_s <= result.reaction_time_s
        QTest.mouseRelease(view, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, p)


def test_immediate_multiple_advances_only_when_complete(qtbot, tmp_path):
    step = _question(
        "multiple_choice", items=_choices(), minimum_selections=2, maximum_selections=2,
    )
    with _shown(qtbot, tmp_path, step) as (view, cells, answers):
        for key in ("option-2", "option-2", "option-4"):
            _click(view, cells[key])
            assert not answers
        _click(view, cells["option-3"])
        result, = answers
        assert result.selected_item_ids == ("4", "3")
        assert result.key is None and result.mouse_button == 0


@pytest.mark.parametrize("mode", ["immediate", "explicit"])
def test_keyboard_rating_and_forbidden_item(qtbot, tmp_path, mode):
    step = _question("rating", items=_choices(rating=True), submission_mode=mode)
    with _shown(qtbot, tmp_path, step) as (view, cells, answers):
        _click(view, cells["rating-1"])
        assert not answers
        assert cells["rating-2"].hasActiveFocus()
        QTest.keyClick(view, Qt.Key.Key_Tab)
        QTest.keyClick(view, Qt.Key.Key_Space)
        if mode == "explicit":
            assert not answers
            QTest.keyClick(view, Qt.Key.Key_Return)
        result, = answers
        assert result.selected_item_ids == ("rating-3",)
        assert result.key == ("return" if mode == "explicit" else "space")
        assert result.mouse_position_px is None
        assert 0 <= result.key_reaction_time_s <= result.reaction_time_s


@pytest.mark.parametrize("size", [QSize(800, 500), QSize(960, 600)])
def test_live_number_validation_correctable(qtbot, tmp_path, size):
    step = _question("numeric", numeric_minimum=1, numeric_maximum=99, numeric_step=2)
    with _shown(qtbot, tmp_path, step, size=size) as (view, cells, answers):
        for value in ("NaN", "inf", "-inf", "1e999", "0", "100", "42"):
            QTest.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
            _enter(view, value)
            QTest.keyClick(view, Qt.Key.Key_Return)
            assert not answers and not cells["submit"].isEnabled()
            assert not cells["feedback"].property("fitError")
            assert cells["feedback"].property("picked") is False
            assert any(c.isVisible() and c.property("text") for c in cells["feedback"].childItems())
        QTest.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        _enter(view, " 43 ")
        assert cells["submit"].isEnabled()
        QTest.keyClick(view, Qt.Key.Key_Return)
        result, = answers
        assert result.numeric_value == 43 and result.text_value == " 43 "


def test_blank_optional_numeric_keeps_null_answer(qtbot, tmp_path):
    step = _question("numeric", numeric_minimum=1, numeric_maximum=9, required=False)
    with _shown(qtbot, tmp_path, step) as (view, cells, answers):
        _click(view, cells["submit"])
        result, = answers
        assert result.numeric_value is result.text_value is None
        assert result.key == "mouse-submit"


def test_short_text_uses_codepoint_limit_before_submission(qtbot, tmp_path):
    with _shown(qtbot, tmp_path, _question("short_text", maximum_text_length=4)) as (
        view, cells, answers,
    ):
        _enter(view, "  ")
        QTest.keyClick(view, Qt.Key.Key_Return)
        assert not answers
        _enter(view, "😀李AB")
        assert view.activeFocusItem().property("text") == "  😀李"
        QTest.keyClick(view, Qt.Key.Key_Return)
        result, = answers
        assert result.key == "return" and result.text_value == "  😀李"


def test_long_text_return_inserts_a_newline_and_submit_click_records_it(qtbot, tmp_path):
    with _shown(qtbot, tmp_path, _question("long_text")) as (view, cells, answers):
        _enter(view, "Primera línea.")
        QTest.keyClick(view, Qt.Key.Key_Return)
        _enter(view, "Second line.")
        assert not answers
        _click(view, cells["submit"])
        result, = answers
        assert result.key == "mouse-submit"
        assert result.text_value == "Primera línea.\nSecond line."


@pytest.mark.parametrize("mode", ["escape", "close", "timeout"])
def test_unfinished_text_retained_once(qtbot, tmp_path, mode):
    with _shown(qtbot, tmp_path, _question("short_text", timeout_s=3)) as (view, _, answers):
        _enter(view, "unfinished")
        if mode == "escape":
            QTest.keyClick(view, Qt.Key.Key_Escape)
        elif mode == "close":
            view.close()
        else:
            view.expire()
        view.expire()
        view.close()
        result, = answers
        assert result.aborted == (mode != "timeout")
        assert result.timed_out == (mode == "timeout")
        assert result.key == ("escape" if mode == "escape" else None)
        assert result.text_value == "unfinished"


@pytest.mark.parametrize("kind", ["continue", "raw_key"])
def test_only_the_authored_key_can_advance(qtbot, tmp_path, kind):
    step = ResolvedTaskStep(
        "task", "ready", "raw_key" if kind == "raw_key" else "instruction",
        response_kind=kind, allowed_keys=("left", "right"), body="Choose a side.",
    )
    with _shown(qtbot, tmp_path, step, arm=False) as (view, cells, answers):
        assert "submit" not in cells and cells["footer"].isVisible()
        QTest.keyClick(view, Qt.Key.Key_Left)
        view.start_input()
        QTest.keyClick(view, Qt.Key.Key_Space)
        event = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier, "", True,
        )
        QApplication.sendEvent(view, event)
        assert not answers
        QTest.keyClick(view, Qt.Key.Key_Right)
        result, = answers
        assert result.key == "right"
        assert 0 <= result.key_reaction_time_s <= result.reaction_time_s


def test_passive_duration_cannot_be_skipped(qtbot, tmp_path):
    step = ResolvedTaskStep("task", "pause", "timed_feedback", duration_s=1, body="Wait.")
    with _shown(qtbot, tmp_path, step) as (view, cells, answers):
        assert "submit" not in cells
        QTest.keyClick(view, Qt.Key.Key_Space)
        assert not answers
        view.expire()
        assert not view.rootObject().isVisible()
        assert view.isVisible() and view.color().alpha() == 255
        result, = answers
        assert result.key is None and not result.timed_out and not result.aborted


def test_live_word_recall_retry_branch_and_repeated_ratings(
    qtbot, sample_project, sample_project_root,
):
    """Replay compiled instructions and answers through real controls and the task journal."""
    words = ("iris", "fern", "pine", "rose")
    study = TaskModule(task_id="study", name="Study", steps=[
        TaskStep(
            step_id="study", kind="study", text="Remember these four words.", continue_key="space",
            items=[TaskDisplayItem(item_id=w, text=w, modality="text") for w in words],
        ),
    ])
    recall = TaskModule(task_id="recall", name="Recall", steps=[
        TaskStep(
            step_id="recognize", kind="choice_grid", text="Select the four words you saw.",
            submission_mode="explicit", min_selections=4, max_selections=4,
            require_response=True, randomize_options=True,
            items=[TaskDisplayItem(
                item_id=w, text=w, modality="text", selectable=True, correct=w in words,
                score=float(w in words),
            ) for w in (*words, "oak", "elm")],
        ),
        TaskStep(
            step_id="write", kind="questionnaire", max_attempts=2, retry_on_invalid=True,
            timeout_seconds=5, questions=[TaskQuestion(
                question_id="first", prompt="What was the first word?", kind="short_text",
                correct_text="iris",
            )],
            branch_rules=[TaskBranchRule(
                rule_id="skip", question_id="first", operator="equals",
                expected_values=["iris"], next_step_id="rate",
            )],
        ),
        TaskStep(step_id="skipped", kind="instruction", text="Try again.", continue_key="space"),
        TaskStep(
            step_id="rate", kind="questionnaire", submission_mode="explicit",
            repeat_count=2, allow_duplicate_selections_across_repeats=False,
            questions=[TaskQuestion(
                question_id="confidence", kind="rating", prompt="How confident are you?",
                min_value=1, max_value=5, min_label="Not confident", max_label="Certain",
            )],
            branch_rules=[TaskBranchRule(
                rule_id="low", question_id="confidence", operator="less_than",
                expected_numeric=3, next_step_id="done",
            )],
        ),
        TaskStep(step_id="high", kind="instruction", text="High score.", continue_key="space"),
        TaskStep(step_id="done", kind="instruction", text="Done.", continue_key="space"),
    ])
    sample_project.task_modules = [study, recall]
    condition = sample_project.conditions[0]
    condition.pre_task_bindings = [TaskBinding(task_id="study")]
    condition.post_task_bindings = [TaskBinding(task_id="recall")]
    root = sample_project_root
    plan = compile_session_plan(sample_project, refresh_hz=60, project_root=root, random_seed=311)
    entry = plan.ordered_entries()[0]
    journal = root / "task_responses.jsonl"
    checkpoint = TaskResponseCheckpoint(journal)
    visits = []

    class Replay(StubEngine):
        def render_task_step(self, step, project_root):
            # Each preceding answer must already be durable before the next page appears.
            assert len(read_task_response_journal(journal)) == len(visits)
            visits.append(step.step_id)
            with _shown(qtbot, project_root, step) as (view, cells, answers):
                if step.step_id == "study":
                    assert tuple(item.text for item in step.items) == words
                    QTest.keyClick(view, Qt.Key.Key_Space)
                elif step.step_id == "recognize":
                    for w in ("pine", "oak", "rose", "iris", "oak", "fern"):
                        _click(view, cells["option-" + w])
                    assert not answers
                    _click(view, cells["submit"])
                elif step.step_id == "write":
                    assert view.form.entry() == ""
                    if visits.count("write") == 1:
                        _enter(view, "ir")
                        view.expire()
                    else:
                        _enter(view, "iris")
                        QTest.keyClick(view, Qt.Key.Key_Return)
                else:
                    assert step.step_id in ("done", "rate")
                    if step.step_id == "done":
                        QTest.keyClick(view, Qt.Key.Key_Space)
                        return answers[0]
                    first = visits.count("rate") == 1
                    assert cells["rating-4"].isEnabled() == first
                    _click(view, cells["rating-4" if first else "rating-2"])
                    QTest.keyClick(view, Qt.Key.Key_Return)
                result, = answers
                return result

    engine = Replay({"current_display_size_px": (960, 600)})
    records = []
    for tasks in (entry.pre_tasks, entry.post_tasks):
        outcome = run_task_modules(
            engine, tasks, run_spec=entry.run_spec, project_root=root,
            block_index=0, global_order_index=0, response_start_index=len(records),
            checkpoint=checkpoint,
        )
        assert not outcome.aborted
        records.extend(outcome.responses)
    assert visits == ["study", "recognize", "write", "write", "rate", "rate", "done"]
    assert records == read_task_response_journal(journal)
    assert [r.response_index for r in records] == list(range(7))
    assert records[0].key == "space"
    assert records[1].realized_option_order == entry.post_tasks[0].steps[0].realized_item_order
    assert records[1].selected_option_ids == ["pine", "rose", "iris", "fern"]
    assert records[1].correct and records[1].score == 4
    assert not records[2].valid and records[2].timed_out and records[2].text_value == "ir"
    assert records[3].attempt_index == 1 and records[3].text_value == "iris"
    assert records[3].correct and records[3].score == 1
    assert [(r.step_repetition_index, r.selected_option_ids, r.numeric_value)
            for r in records[4:6]] == [(0, ["rating-4"], 4.0), (1, ["rating-2"], 2.0)]


@pytest.mark.parametrize("size", [QSize(800, 500), QSize(960, 600)])
def test_recognition_does_not_reveal_eligible_words_or_accept_foils(qtbot, tmp_path, size):
    words = ("Telescope", "Backpack", "Candle", "Chair", "Bottle", "Teapot", "Keyboard", "Door")
    # The old caption is a non-selectable display item above the grid.
    caption = ResolvedTaskItem("cue", text="Select the four remembered objects.",
                               position_px=(0, 264))
    step = ResolvedTaskStep(
        "objects", "grid", "choice_grid", font_family="Open Sans", layout_mode="exact",
        response_kind="single_choice", show_footer=False, items=(caption, *(
            ResolvedTaskItem(
                f"word-{i}", text=word, selectable=i % 2 == 1, text_height_px=44,
                position_px=((-10 + i % 4 * 6) * 44, -220 * (i // 4)),
            )
            for i, word in enumerate(words)
        )),
    )
    with _shown(qtbot, tmp_path, step, size=size) as (view, cells, answers):
        assert cells["option-cue"].property("kind") == "instructions"
        assert {cells[f"option-word-{i}"].opacity() for i in range(8)} == {1.0}
        foil = cells["option-word-0"]
        assert foil.hasActiveFocus()
        QTest.keyClick(view, Qt.Key.Key_Space)
        _click(view, foil)
        assert not answers and not view.form.selection()
        QTest.keyClick(view, Qt.Key.Key_Tab)
        assert cells["option-word-1"].hasActiveFocus()
        _click(view, cells["option-word-3"])
        result, = answers
        assert result.selected_item_ids == ("word-3",)
        assert result.displayed_item_ids == tuple(item.item_id for item in step.items)


def test_repeated_memory_round_ignores_previous_targets_and_resets(
    qtbot, sample_project, sample_project_root,
):
    words = ("bridge", "ball", "door", "flute", "kite", "pen", "towel", "violin")
    module = TaskModule(task_id="recall", name="Recall", repeat_count=4, steps=[
        TaskStep(
            step_id="grid", kind="choice_grid", layout_mode="exact", require_response=True,
            allow_duplicate_selections_across_repeats=False, show_footer=False,
            text="Choose all four remembered objects.", prompt_y=6, prompt_height=1,
            items=[
                TaskDisplayItem(
                    item_id=word, text=word, modality="text", selectable=i < 4,
                    correct=True if i < 4 else None, x=-9 + 6 * (i % 4), y=-5 * (i // 4),
                    height=1, width=5,
                )
                for i, word in enumerate(words)
            ],
        ),
        TaskStep(step_id="feedback", kind="timed_feedback", text="Correct", duration_seconds=1),
    ])
    sample_project.task_modules = [module]
    sample_project.conditions[0].pre_task_bindings = [TaskBinding(task_id="recall")]
    plan = compile_session_plan(
        sample_project, project_root=sample_project_root, refresh_hz=60, random_seed=41,
    )
    entry = next(e for e in plan.ordered_entries() if e.pre_tasks)
    chosen = []

    class Replay(StubEngine):
        def render_task_step(self, step, project_root):
            with _shown(qtbot, project_root, step) as (view, cells, answers):
                if step.kind == "timed_feedback":
                    assert step.duration_s == 1
                    view.expire()
                else:
                    available = [item.item_id for item in step.items if item.selectable]
                    assert available == [key for key in words[:4] if key not in chosen]
                    for key in (*chosen, words[-1]):
                        cell = cells["option-" + key]
                        assert cell.opacity() == 1 and cell.isEnabled()
                        _click(view, cell)
                        assert not answers and not view.form.selection()
                    chosen.append(available[-1])
                    _click(view, cells["option-" + chosen[-1]])
                answer, = answers
                return answer

    for occurrence in range(2):
        chosen.clear()
        outcome = run_task_modules(
            Replay({"current_display_size_px": (960, 600)}), entry.pre_tasks,
            project_root=sample_project_root, run_spec=entry.run_spec, block_index=0,
            global_order_index=occurrence,
        )
        assert not outcome.aborted and len(outcome.responses) == 8
        assert [r.step_id for r in outcome.responses] == ["grid", "feedback"] * 4
        assert [r.selected_option_ids for r in outcome.responses[::2]] == [
            [key] for key in reversed(words[:4])
        ]
        assert all(r.valid and r.correct for r in outcome.responses[::2])


def test_controller_key_only_on_armed_matching_task(qtbot, tmp_path):
    step = ResolvedTaskStep(
        "task", "ready", "raw_key", response_kind="raw_key", allowed_keys=("left", "f"),
        body="Choose a side.",
    )
    with _shown(qtbot, tmp_path, step, arm=False) as (view, _, answers):
        view.controller_response("f")
        view.start_input()
        view.controller_continue()
        view.controller_response("right")
        assert not answers
        view.controller_response("left")
        assert [answer.key for answer in answers] == ["left"]

    step = _question("single_choice", items=_choices(), allowed_keys=("f",))
    with _shown(qtbot, tmp_path, step) as (view, cells, answers):
        view.controller_response("f")
        assert not answers
        _click(view, cells["option-2"])
        result, = answers
        assert result.key == "f" and result.selected_item_ids == ("2",)
    with _shown(qtbot, tmp_path, _question("short_text")) as (view, _, answers):
        view.controller_response("f")
        assert not answers and not view.controller_response_keys
