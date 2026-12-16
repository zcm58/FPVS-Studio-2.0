"""Qt Quick transition pages. The runtime supplies the copy and advance policy."""

from __future__ import annotations

from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QSize, QTimer, QUrl
from PySide6.QtQuick import QQuickView

from fpvs_studio.core.participant_design import ParticipantStyle
from fpvs_studio.engines.base import allows_transition_continue
from fpvs_studio.gui.participant_screen import (
    ScreenFitError,
    _contrast,
    _luminance,
    _register_fonts,
)

_TRANSITION = Path(__file__).with_name("participant") / "Transition.qml"


class TransitionView(QQuickView):
    """Measure the actual wrapped text before accepting a transition."""

    def __init__(
        self, size: QSize, *, heading: str, body: str | None, countdown_seconds: float | None,
        continue_key: str | None, continue_prompt: str | None,
        defaults: ParticipantStyle | None = None,
    ) -> None:
        theme = defaults or ParticipantStyle()
        family = theme.style.family or "Open Sans"
        _register_fonts([{"family": family}])
        super().__init__()
        self.continue_key = continue_key
        self.allows_controller_continue = allows_transition_continue(
            heading, continue_key, countdown_seconds,
        )
        self.duration = countdown_seconds
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._tick)
        background = theme.background or "#122333"
        dark = _luminance(background) < 0.18
        foreground = "#f1f7f8" if dark else "#101820"
        accent = theme.style.accent or "#80e1c6"
        prompt = ""
        if continue_key:
            prompt = continue_prompt or f"Press {continue_key.title()} to continue."
        self.setInitialProperties({
            "width": size.width(), "height": size.height(), "heading": heading,
            "body": body or "", "prompt": prompt, "footer": self._footer(countdown_seconds),
            "color": background, "family": family, "foreground": foreground,
            "accent": accent if _contrast(background, accent) >= 3 else foreground,
            "muted": "#c0d2dc" if dark and _contrast(background, "#c0d2dc") >= 3 else foreground,
        })
        self.setSource(QUrl.fromLocalFile(str(_TRANSITION)))
        root = self.rootObject()
        if root is None or self.status() != QQuickView.Status.Ready:
            raise ScreenFitError("\n".join(error.toString() for error in self.errors()))
        # Force layout before exposure. Column's implicit height is normally
        # calculated during the next polish pass.
        for scale in (1.0, 0.9, 0.8, 0.7):
            root.setProperty("scaleFactor", scale)
            root.childItems()[0].forceLayout()  # type: ignore[attr-defined]
            if root.property("fits"):
                return
        raise ScreenFitError(
            "Participant instructions do not fit. Shorten them or use a larger display."
        )

    def _footer(self, remaining: float | None) -> str:
        if remaining is not None and self.continue_key is None:
            return f"Continuing in {remaining:.1f} s" if self.duration and self.duration > 1 else ""
        return "Press Escape to abort."

    def start_input(self) -> None:
        if self.duration is not None and self.duration > 1 and self.continue_key is None:
            self._end = perf_counter() + self.duration
            self._clock.start(100)

    def _tick(self) -> None:
        self.rootObject().setProperty("footer", self._footer(max(0, self._end - perf_counter())))
