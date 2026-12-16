"""Self-paced detection questions in the same native window as the timed images."""

from __future__ import annotations

import sys
from collections.abc import Callable
from contextlib import ExitStack
from time import perf_counter, sleep
from typing import Any

from fpvs_studio.core.special_conditions import ExplicitDetection
from fpvs_studio.engines.base import DetectionAnswer, DetectionHooks
from fpvs_studio.engines.psychopy_task_cursor import create_task_cursor
from fpvs_studio.engines.psychopy_tasks import _TaskMousePresses


class DetectionPrompt:
    """Reuse the question and hit boxes. Never display which trial type was shown."""

    def __init__(
        self, *, recipe: ExplicitDetection, hooks: DetectionHooks, window: Any,
        keyboard: Any, visual: Any, event: Any, aborted: Callable[[], bool],
        pointer_fade_ms: int = 0,
    ) -> None:
        self._fade_s = pointer_fade_ms / 1000
        self._hover: bool | None = None
        self._entered = 0.0
        self._outlines: dict[bool, Any] = {}
        self.recipe = recipe
        self.hooks = hooks
        self.window = window
        self.keyboard = keyboard
        self.event = event
        self.aborted = aborted
        if recipe.gamepad and (not hooks.next_button or not hooks.yes_button
                               or not hooks.no_button or hooks.yes_button == hooks.no_button):
            raise ValueError("Missing or invalid gamepad button assignments.")
        width, height = map(float, window.size)
        unit = min(width / 1.6, height)
        self.half_width = unit * 0.166
        self.half_height = unit * 0.066
        self.x = unit * 0.186
        self.y = -unit * 0.16

        def rect(x: float, y: float, w: float, h: float, color: str) -> Any:
            return visual.Rect(
                win=window, units="pix", pos=(x, y), width=w, height=h,
                fillColor=color, lineColor=None, autoLog=False,
            )

        def label(text: str, x: float, y: float, size: float, color: str) -> Any:
            return visual.TextStim(
                win=window, units="pix", text=text, pos=(x, y), color=color, height=unit * size,
                wrapWidth=unit * 1.28, font="Arial", autoLog=False,
            )

        self.progress = label("", 0, unit * 0.36, 0.029, "#9bdcd9")
        question = label(recipe.question, 0, unit * 0.135, 0.052, "#ffffff")
        for _ in range(12):
            w, h = question.boundingBox
            if w <= width * 0.91 and h <= unit * 0.33:
                break
            question.height *= 0.88
        else:
            raise ValueError("Shorten the detection question to fit the participant display.")
        self.stimuli = [
            rect(0, 0, width, height, "#142634"), self.progress, question,
        ]
        for title, x, key, number in (
            ("Yes", -self.x, "Y", hooks.yes_button), ("No", self.x, "N", hooks.no_button),
        ):
            if recipe.mouse:
                self._outlines[key == "Y"] = visual.Rect(
                    win=window, units="pix", pos=(x, self.y), autoLog=False,
                    width=2 * self.half_width + unit * 0.016,
                    height=2 * self.half_height + unit * 0.016,
                    lineWidth=max(2, unit * 0.003), lineColor="#78d5dd", fillColor=None,
                )
            hints = [key] if recipe.keyboard else []
            if recipe.gamepad:
                hints.append(
                    hooks.button_labels[0 if key == "Y" else 1]
                    if hooks.button_labels else f"Button {number}"
                )
            self.stimuli.extend((
                rect(x, self.y, 2 * self.half_width, 2 * self.half_height, "#d8f3ef"),
                label(title, x, self.y + (unit * 0.019 if hints else 0), 0.042, "#102736"),
            ))
            if hints:
                self.stimuli.append(label(
                    "   /   ".join(hints), x, self.y - unit * 0.028, 0.025, "#25475a",
                ))
        if recipe.mouse:
            self.stimuli.append(label("Click Yes or No", 0, -unit * 0.295, 0.026, "#cedbe4"))

    def _click(self, x: float, y: float) -> bool | None:
        if abs(y - self.y) <= self.half_height:
            if abs(x + self.x) <= self.half_width:
                return True
            if abs(x - self.x) <= self.half_width:
                return False
        return None

    def _motion(self, x: int, y: int, dx: int, dy: int) -> None:
        if not (dx or dy):
            return
        scale = float(self.window.getContentScaleFactor())
        width, height = self.window.size
        target = self._click(x * scale - width / 2, y * scale - height / 2)
        if target != self._hover:
            self._hover = target
            self._entered = perf_counter()

    def _leave(self, x: int, y: int) -> None:
        self._hover = None

    def _draw_hover(self) -> None:
        if self._hover is None:
            return
        outline = self._outlines[self._hover]
        elapsed = perf_counter() - self._entered
        t = min(1.0, elapsed / self._fade_s) if self._fade_s else 1.0
        opacity = 1.0 - 0.75 * (1 - t) ** 3
        if outline.opacity != opacity:
            outline.opacity = opacity
        outline.draw()

    def _keys(self) -> set[str]:
        keys = self.keyboard.getKeys(keyList=["escape", "y", "n"], waitRelease=False, clear=True)
        return {getattr(key, "name", str(key)) for key in keys}

    def ask(self, trial: int) -> DetectionAnswer:
        self.hooks.before_prompt()
        with ExitStack() as stack:
            presses = mouse = None
            held = False
            window = self.window
            pyglet = getattr(window, "winType", None) == "pyglet"
            if self.recipe.mouse:
                if pyglet and sys.platform == "win32":
                    stack.callback(create_task_cursor(window).close)
                visible = getattr(window, "mouseVisible", False)
                stack.callback(setattr, window, "mouseVisible", visible)
                window.mouseVisible = True
                if pyglet:
                    presses = _TaskMousePresses(window)
                    stack.callback(presses.close)
                else:
                    mouse = self.event.Mouse(win=window)
                    held = bool(mouse.getPressed()[0])
            self.progress.text = f"Trial {trial} of {self.recipe.trials}"
            for stimulus in self.stimuli:
                stimulus.draw()
            onset = 0.0
            cancelled = False
            armed = False
            state = getattr(self.keyboard, "getState", None)

            def arm() -> None:
                nonlocal onset, cancelled, armed
                onset = perf_counter()
                if presses:
                    presses.arm()
                cancelled = "escape" in self._keys()
                armed = not (self.recipe.keyboard and state and any(state(["y", "n"])))

            window.callOnFlip(arm)
            window.flip()
            # An unmoved pointer must never preselect the previous trial's answer.
            self._hover = None
            if presses:
                handlers = {"on_mouse_motion": self._motion, "on_mouse_leave": self._leave}
                window.winHandle.push_handlers(**handlers)
                stack.callback(window.winHandle.remove_handlers, **handlers)
            while not (cancelled or self.aborted()):
                if pyglet and not presses:
                    window.winHandle.dispatch_events()
                keys = self._keys()
                if "escape" in keys:
                    break
                # Timestamp a keyboard decision before the device read. A required
                # gamepad failure still takes precedence over any simultaneous input.
                keyboard_answer = None
                if self.recipe.keyboard:
                    if armed and len(keys) == 1 and keys <= {"y", "n"}:
                        key = keys.pop()
                        keyboard_answer = DetectionAnswer(
                            key == "y", "keyboard", key, perf_counter() - onset,
                        )
                    elif not armed or len(keys) > 1:
                        armed = not (state and any(state(["y", "n"])))
                button = None
                if self.recipe.gamepad and self.hooks.next_button:
                    try:
                        button = self.hooks.next_button()
                    except (OSError, RuntimeError):
                        self.hooks.record(trial, DetectionAnswer(None, "disconnect"))
                        raise
                if keyboard_answer is not None:
                    return keyboard_answer
                if button is not None and button in (
                    self.hooks.yes_button, self.hooks.no_button,
                ):
                    return DetectionAnswer(
                        button == self.hooks.yes_button, "gamepad", str(button),
                        perf_counter() - onset,
                    )
                choice = None
                if presses:
                    click = presses.next_click()
                    if click["button"] == 0:
                        choice = self._click(*click["position"])
                elif mouse:
                    down = bool(mouse.getPressed()[0])
                    if down and not held:
                        choice = self._click(*mouse.getPos())
                    held = down
                if choice is not None:
                    return DetectionAnswer(choice, "mouse", "left", perf_counter() - onset)
                if presses:
                    # The Windows response cursor is drawn into the framebuffer.
                    # Present it at the pointer's new location on every refresh.
                    for stimulus in self.stimuli:
                        stimulus.draw()
                    self._draw_hover()
                    window.flip()
                else:
                    sleep(0.002)
            return DetectionAnswer(None, "abort")
