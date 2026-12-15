"""Transient form state shared by interactive participant pages and previews."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Property, QObject, Signal, Slot

from fpvs_studio.core.participant_screen import Screen

LIMIT_ERROR = "Deselect a choice first."


class ParticipantForm(QObject):
    """Accept raw answers once. Routing, clocks and scoring belong to runtime."""

    changed = Signal()
    selectionChanged = Signal()
    submitted = Signal(object)
    cancelled = Signal()

    def __init__(
        self, screen: Screen, parent: QObject | None, *, replace_oldest: bool = False,
        max_length: int | None = None, check_entry: Callable[[str], str] | None = None,
    ) -> None:
        super().__init__(parent)
        self.accepting = True
        self._replace_oldest = replace_oldest
        self._max_length = max_length
        self._check_entry = check_entry
        self._screen = screen
        self._controls = {e.id: e for e in screen.elements if e.enabled}
        self._choices: list[str] = []
        self._rating: str | None = None
        self._text = {k: "" for k, e in self._controls.items() if e.kind == "input"}
        self._required = {k for k in self._text if self._controls[k].required}
        self._needs_rating = any(
            e.required and e.kind == "rating" for e in self._controls.values()
        )
        self._complete = False
        self._error = ""

    def selection(self) -> tuple[str, ...]:
        """Return current IDs in selection order, including unfinished responses."""
        if self._rating is not None:
            return (self._rating,)
        return tuple(self._choices)

    def entry(self) -> str | None:
        """Live tasks have at most one editable answer per page."""
        return next(iter(self._text.values()), None)

    def _ready(self) -> bool:
        return (
            (not self._check_entry or not self._error)
            and len(self._choices) >= self._screen.min_choices
            and (not self._needs_rating or self._rating is not None)
            and all(self._text[k].strip() for k in self._required)
        )

    def _state(self) -> dict[str, object]:
        return {
            "open": not self._complete,
            "ready": self._ready(),
            "choices": list(self._choices),
            "rating": self._rating,
            "error": self._error,
        }

    state = Property(dict, _state, notify=changed)

    @Slot(str, str, result=str)
    def edit(self, key: str, text: str) -> str:
        if self._complete or not self.accepting or key not in self._text:
            return self._text.get(key, "")
        previous = self._ready(), self._error
        text = text[:self._max_length]
        self._text[key] = text
        if self._check_entry:
            self._error = self._check_entry(text)
        if previous != (self._ready(), self._error):
            self.changed.emit()
        return text

    @Slot(str)
    def activate(self, key: str) -> None:
        control = self._controls.get(key)
        if self._complete or not self.accepting or control is None:
            return
        if control.kind == "submit":
            if not self._ready():
                return
            self._complete = True
            self.changed.emit()
            self.submitted.emit({
                "choices": tuple(k for k in self._controls if k in self._choices),
                "rating": self._rating,
                "text": self._text.copy(),
            })
            return
        self._error = ""
        if control.kind == "rating":
            self._rating = None if key == self._rating and not control.required else key
        elif control.kind == "choice":
            if key in self._choices:
                self._choices.remove(key)
            elif len(self._choices) < self._screen.max_choices:
                self._choices.append(key)
            elif self._replace_oldest or self._screen.max_choices == 1:
                self._choices.pop(0)
                self._choices.append(key)
            else:
                self._error = LIMIT_ERROR
        else:
            return
        self.changed.emit()
        if not self._error:
            self.selectionChanged.emit()

    @Slot()
    def cancel(self) -> None:
        if not self._complete:
            self._complete = True
            self.changed.emit()
            self.cancelled.emit()
