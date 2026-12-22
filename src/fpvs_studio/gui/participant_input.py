"""Capture a single live Qt Quick response without advancing or scoring the task."""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from math import isfinite
from time import perf_counter
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent

from fpvs_studio.core.task_models import numeric_step_aligned
from fpvs_studio.engines.base import ResolvedTaskStep, TaskEngineInput
from fpvs_studio.gui.participant_form import ParticipantForm
from fpvs_studio.gui.participant_screen import ScreenView

if TYPE_CHECKING:
    from fpvs_studio.gui.participant_pages import TaskPage

_CHOICES = {"single_choice", "multiple_choice", "rating"}
_ENTRIES = {"short_text", "long_text", "numeric"}
_BUTTONS = {Qt.MouseButton.LeftButton: 0, Qt.MouseButton.MiddleButton: 1,
            Qt.MouseButton.RightButton: 2}


def key_name(event: QKeyEvent) -> str | None:
    """Normalize key presses to Studio names independent of shifted text."""
    code = Qt.Key(event.key())
    if not code.name.startswith("Key_") or code == Qt.Key.Key_unknown:
        return None
    name = code.name.removeprefix("Key_").lower()
    if event.modifiers() & Qt.KeyboardModifier.KeypadModifier:
        if name.isdigit():
            return "num_" + name
        return {
            "period": "num_decimal", "minus": "num_subtract", "plus": "num_add",
            "asterisk": "num_multiply", "slash": "num_divide",
        }.get(name, name)
    if name in {"control", "shift", "alt"}:
        # Windows VK_RSHIFT, VK_RCONTROL and VK_RMENU distinguish the two sides.
        prefix = "r" if event.nativeVirtualKey() in (0xA1, 0xA3, 0xA5) else "l"
        return prefix + ("ctrl" if name == "control" else name)
    return name


def _numeric_error(step: ResolvedTaskStep, text: str) -> str:
    if not text.strip():
        return ""  # The shared required-field rule handles blanks.
    try:
        value = float(text)
        if not isfinite(value):
            return "Enter a number."
        if step.numeric_minimum is not None and value < step.numeric_minimum:
            return f"Minimum {step.numeric_minimum:g}."
        if step.numeric_maximum is not None and value > step.numeric_maximum:
            return f"Maximum {step.numeric_maximum:g}."
        if (
            step.numeric_step is not None and step.numeric_minimum is not None
            and not numeric_step_aligned(
                value, minimum=step.numeric_minimum, step=step.numeric_step,
            )
        ):
            return f"Use steps of {step.numeric_step:g}."
    except (ValueError, OverflowError):
        return "Enter a number."
    return ""


class TaskView(ScreenView):
    """Arm on presentation and return one result, including unfinished input on abort."""

    answered = Signal(object)

    def __init__(self, step: ResolvedTaskStep, page: TaskPage, size: QSize) -> None:
        kind = step.response_kind
        show_submit = kind in _ENTRIES or (
            kind in _CHOICES and step.submission_mode == "explicit"
        )
        form = ParticipantForm(
            page.screen, None, replace_oldest=True, max_length=step.maximum_text_length,
            check_entry=partial(_numeric_error, step) if kind == "numeric" else None,
        )
        form.accepting = False
        super().__init__(
            page.screen, mode="participant", size=size, images=page.images, form=form,
            submit_mode="button" if show_submit else "hint" if page.has_hint else "hidden",
            activate_on_press=True,
        )
        self.setColor(QColor(page.screen.background))
        self._step = step
        self._item_ids = page.item_ids
        self._submit = next(e.id for e in page.screen.elements if e.kind == "submit")
        self._start: float | None = None
        self._finished = False
        self._pointer: tuple[float, float] | None = None
        self._button: int | None = None
        self._key: str | None = None
        self._response_key: str | None = None
        self._key_rt: float | None = None
        self._key_duration: float | None = None
        self.cancelled.connect(self._abort)
        if show_submit:
            self.submitted.connect(self._submit_answer)
        elif kind in _CHOICES:
            self.form.selectionChanged.connect(self._auto_advance)
        self.installEventFilter(self)

    def start_input(self) -> None:
        if self._start is None and not self._finished:
            self._start = perf_counter()
            self.form.accepting = True

    @property
    def allows_controller_continue(self) -> bool:
        return self._step.allows_controller_continue

    @property
    def controller_response_keys(self) -> tuple[str, ...]:
        return self._step.controller_response_keys

    def controller_response(self, key: str) -> None:
        if not self.form.accepting or key not in self.controller_response_keys:
            return
        if self._step.response_kind == "raw_key":
            self._finish(TaskEngineInput(key=key, key_reaction_time_s=self._elapsed()))
        else:
            # Keyed choices retain the auxiliary key. Only a real selection can submit.
            self._response_key, self._key_rt, self._key_duration = key, self._elapsed(), None

    def controller_continue(self) -> None:
        if self.form.accepting and self.allows_controller_continue:
            self._finish(TaskEngineInput(key="gamepad-continue"))

    def _elapsed(self) -> float:
        return perf_counter() - self._start if self._start is not None else 0.0

    def _finish(self, answer: TaskEngineInput) -> None:
        if self._finished:
            return
        self._finished = True
        self.form.accepting = False
        self.answered.emit(replace(
            answer, reaction_time_s=self._elapsed(),
            displayed_item_ids=tuple(item.item_id for item in self._step.items),
        ))

    def _selected(self) -> tuple[str, ...]:
        return tuple(self._item_ids[key] for key in self.form.selection())

    def _abort(self) -> None:
        self._finish(TaskEngineInput(
            aborted=True, key="escape" if self._key == "escape" else None,
            selected_item_ids=self._selected(), text_value=self.form.entry() or None,
        ))

    def expire(self) -> None:
        """Resolve the earliest deadline. A passive duration wins a tie with a timeout."""
        if not self.form.accepting:
            return
        duration, timeout = self._step.duration_s, self._step.timeout_s
        if duration is not None or timeout is not None:
            # Stop exposure even if checkpointing or decoding the next page is slow.
            # Keep the window opaque until the next surface has painted.
            root = self.rootObject()
            if root is not None:
                root.setVisible(False)
        if duration is not None and (timeout is None or duration <= timeout):
            self._finish(TaskEngineInput())
        elif timeout is not None:
            self._finish(TaskEngineInput(
                timed_out=True, key=self._response_key, selected_item_ids=self._selected(),
                text_value=self.form.entry() or None,
            ))

    def _auto_advance(self) -> None:
        target = (
            self._step.maximum_selections or max(1, self._step.minimum_selections)
            if self._step.response_kind == "multiple_choice" else 1
        )
        if len(self.form.selection()) >= target:
            self._submit_answer()

    def _submit_answer(self) -> None:
        text = self.form.entry()
        number = None
        if self._step.response_kind == "numeric":
            if text and text.strip():
                number = float(text)  # The live entry check has already validated it.
            else:
                text = None
        by_mouse = self._pointer is not None and (
            self._step.response_kind in _ENTRIES or self._step.submission_mode == "explicit"
        )
        key = "mouse-submit" if by_mouse else self._response_key or self._key
        self._finish(TaskEngineInput(
            key=key, key_reaction_time_s=None if by_mouse else self._key_rt,
            key_duration_s=None if by_mouse else self._key_duration,
            mouse_position_px=self._pointer, mouse_button=self._button,
            selected_item_ids=self._selected(), text_value=text, numeric_value=number,
        ))

    def _press(self, event: QKeyEvent) -> bool:
        if event.isAutoRepeat():
            return True
        self._key = key = key_name(event)
        self._pointer = self._button = None
        if key == "escape":
            self.form.cancel()
            return True
        step = self._step
        kind = step.response_kind
        if kind not in _CHOICES | _ENTRIES:
            if kind == "none" and step.duration_s is not None:
                return True
            keys = step.allowed_keys or (step.continue_key,)
            if key in keys:
                self._finish(TaskEngineInput(key=key, key_reaction_time_s=self._elapsed()))
            return True
        if kind in _CHOICES and key in step.allowed_keys:
            self._response_key, self._key_rt, self._key_duration = key, self._elapsed(), None
            return True
        if key in ("return", "enter", step.submit_key):
            target = self.activeFocusItem()
            if target is not None and target.property("inputMethodComposing"):
                return False
            if kind == "long_text" and target is not None and target.objectName() != self._submit:
                return False  # Return inserts a line break in the editor.
            if self._response_key is None:
                self._key_rt = self._elapsed()
            if kind in _CHOICES and step.submission_mode == "immediate":
                return False  # QML activates the focused choice.
            self.form.activate(self._submit)
            return True
        if key == "space" and self._response_key is None:
            self._key_rt = self._elapsed()
        return False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        # Arm the native window, not a global keyboard hook. Let Qt handle typing,
        # focus traversal, and hit testing against the actual rendered controls.
        kind = event.type()
        if watched is not self:
            return super().eventFilter(watched, event)
        if isinstance(event, QKeyEvent):
            if not self.form.accepting:
                return True
            if kind == QEvent.Type.KeyPress:
                return self._press(event)
            if kind == QEvent.Type.KeyRelease and not event.isAutoRepeat():
                name = key_name(event)
                if name == self._response_key and self._key_rt is not None:
                    self._key_duration = self._elapsed() - self._key_rt
                if name == self._key:
                    self._key = None
        elif isinstance(event, QMouseEvent):
            if not self.form.accepting:
                return True
            if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                point, scale = event.position(), self.devicePixelRatio()
                self._pointer = (
                    (point.x() - self.width() / 2) * scale,
                    (self.height() / 2 - point.y()) * scale,
                )
                self._button = _BUTTONS.get(event.button())
                self._key = None
                if self._response_key is None:
                    self._key_rt = None
            elif kind == QEvent.Type.MouseButtonRelease:
                self._pointer = self._button = None
        return False
