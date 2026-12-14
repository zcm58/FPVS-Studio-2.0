"""Transient form state shared by interactive participant pages and previews."""

from __future__ import annotations

from PySide6.QtCore import Property, QObject, Signal, Slot

from fpvs_studio.core.participant_screen import Screen

LIMIT_ERROR = "Deselect a choice first."


class ParticipantForm(QObject):
    """Accept raw answers once. Routing, clocks and scoring belong to runtime."""

    changed = Signal()
    submitted = Signal(object)
    cancelled = Signal()

    def __init__(self, screen: Screen, parent: QObject) -> None:
        super().__init__(parent)
        self._screen = screen
        self._controls = {e.id: e for e in screen.elements if e.enabled}
        self._choices: set[str] = set()
        self._rating: str | None = None
        self._text = {k: "" for k, e in self._controls.items() if e.kind == "input"}
        self._required = {k for k in self._text if self._controls[k].required}
        self._needs_rating = any(
            e.required and e.kind == "rating" for e in self._controls.values()
        )
        self._complete = False
        self._error = ""

    def _ready(self) -> bool:
        return (
            len(self._choices) >= self._screen.min_choices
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

    @Slot(str, str)
    def edit(self, key: str, text: str) -> None:
        if self._complete or key not in self._text:
            return
        was_ready = self._ready()
        self._text[key] = text
        if was_ready != self._ready():
            self.changed.emit()

    @Slot(str)
    def activate(self, key: str) -> None:
        control = self._controls.get(key)
        if self._complete or control is None:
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
            elif self._screen.max_choices == 1:
                self._choices = {key}
            elif len(self._choices) < self._screen.max_choices:
                self._choices.add(key)
            else:
                self._error = LIMIT_ERROR
        self.changed.emit()

    @Slot()
    def cancel(self) -> None:
        if not self._complete:
            self._complete = True
            self.changed.emit()
            self.cancelled.emit()
