"""Windows participant pages around the existing PsychoPy playback engine.

Runtime still drives one session. The presentation thread owns every WGL operation.
Only the injected presenter can request a page from the GUI thread. No presenter
calls run during the timed stimulus loop or between a scene fixation and frame zero.
"""

from __future__ import annotations

import ctypes
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal, Protocol

from fpvs_studio.core.models import FixationCue
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.engines.base import (
    FixationTutorialAttemptResult,
    ResolvedTaskStep,
    TaskEngineInput,
)
from fpvs_studio.engines.psychopy_engine import PsychoPyEngine
from fpvs_studio.engines.psychopy_graphics_lifetime import release_failed_graphics_frames


class Presenter(Protocol):
    """Synchronous page requests, with a nonblocking abort from another thread."""

    def open(
        self, runtime_options: Mapping[str, object], *, on_interrupt: Callable[[], None],
    ) -> tuple[int, int]:
        """Resolve the participant viewport in physical pixels."""
        ...

    def show_text(
        self, *, heading: str, body: str | None, countdown_seconds: float | None,
        continue_key: str | None, continue_prompt: str | None,
    ) -> bool: ...

    def show_task(self, step: ResolvedTaskStep, project_root: Path) -> TaskEngineInput: ...

    def cover(self) -> None:
        """Paint a neutral layer before transferring ownership of the display."""
        ...

    def hide(self) -> None: ...

    def abort(self) -> None: ...

    def close(self) -> None: ...


def _verify_surface(
    window: Any, viewport: tuple[int, int], options: Mapping[str, object],
) -> None:
    """Reject lost foreground, monitor changes and DPI/viewport divergence."""
    from fpvs_studio.runtime.windows_display import query_windows_monitors

    handle = window.winHandle
    foreground = ctypes.windll.user32.GetForegroundWindow
    foreground.restype = ctypes.c_void_p
    if foreground() != handle._hwnd:
        raise RuntimeError("The stimulus window could not acquire focus. Restart the session.")
    fullscreen = bool(options.get("fullscreen", True))
    if (
        bool(window.fullscr) != fullscreen or tuple(window.frameBufferSize) != viewport
        or tuple(window.size) != viewport
    ):
        raise RuntimeError(
            f"The stimulus window does not match the participant display ({viewport[0]} × "
            f"{viewport[1]}). Check display resolution and scaling, then relaunch."
        )
    monitors = query_windows_monitors()
    name = options.get("display_device_name")
    index = options.get("display_index")
    if isinstance(name, str):
        matches = [m for m in monitors if m.device_name.casefold() == name.casefold()]
    elif type(index) is int:
        matches = list(monitors[index:index + 1])
    else:
        matches = [m for m in monitors if m.primary]
    if len(matches) != 1:
        raise RuntimeError("The participant monitor changed. Check the selected display.")
    monitor = matches[0]
    x, y = handle.get_location()
    if fullscreen:
        correct = (
            (x, y) == (monitor.x, monitor.y)
            and viewport == (monitor.pixel_width, monitor.pixel_height)
        )
    else:
        correct = (
            monitor.x <= x + viewport[0] // 2 < monitor.x + monitor.pixel_width
            and monitor.y <= y + viewport[1] // 2 < monitor.y + monitor.pixel_height
        )
    if not correct:
        raise RuntimeError("The stimulus window is outside the selected participant display.")


def _verify_released(hwnd: int, *, closed: bool) -> None:
    # PsychoPy can suppress a native close error. Never accept responses behind
    # a still-mapped fullscreen surface, even if the new page already has focus.
    api = ctypes.windll.user32
    check = api.IsWindow if closed else api.IsWindowVisible
    if check(ctypes.c_void_p(hwnd)):
        raise RuntimeError("The stimulus window did not release the participant display.")


class ParticipantEngine(PsychoPyEngine):
    """One logical visit with mutually exclusive input and stimulus surfaces."""

    def __init__(self, presenter: Presenter) -> None:
        super().__init__()
        self._presenter = presenter
        self._viewport: tuple[int, int] | None = None
        self._surface: Literal["inactive", "opening", "active"] = "inactive"
        self._pending_scene: tuple[RunSpec, Path] | None = None

    def open_session(self, *, runtime_options: Mapping[str, object] | None = None) -> None:
        if self._viewport is not None:
            return
        self._aborted = False
        self._interruption = None
        self._runtime_options = dict(runtime_options or {})
        try:
            self._viewport = self._presenter.open(
                self._runtime_options, on_interrupt=self._display_interrupted,
            )
            self._pointer_fade_ms = getattr(self._presenter, "pointer_fade_ms", 0)
        except BaseException:
            self._presenter.close()
            raise

    def current_display_size_px(self) -> tuple[int, int] | None:
        return self._viewport

    def prepare_condition(
        self, run_spec: RunSpec, project_root: Path,
        *, runtime_options: Mapping[str, object] | None = None,
    ) -> None:
        # Reserve a scene now. Upload once WGL owns the display, before the
        # first timed step. Instructions may precede that step on the GUI.
        if self._pending_scene is not None:
            raise RuntimeError("A prepared scene must be played or its session closed first.")
        if run_spec.scene_stream is not None:
            self.open_session(runtime_options=runtime_options)
            self._pending_scene = run_spec, project_root

    def _display_interrupted(self) -> None:
        # The GUI can shut down while the worker is playing a stream. Only
        # latch flags here. Native cleanup stays on the presentation thread.
        self._interruption = "Participant display interrupted."
        super().abort()

    def _close_requested(self) -> bool:
        self._interruption = "The stimulus window was closed during playback."
        super().abort()
        return True

    def _lost_focus(self) -> bool:
        # Activating a reused window can drain a previous deactivation event.
        if self._surface == "active":
            self._interruption = "The stimulus window lost focus during playback."
            super().abort()
        return True

    def _escape(self, symbol: int, modifiers: int) -> bool | None:
        # Pyglet's ESCAPE symbol. Retain Escape across warmup keyboard clears,
        # without consuming any response key or invoking GUI code from a flip.
        if symbol == 0xFF1B:
            self._interruption = "Escape pressed during stimulus presentation."
            super().abort()
            return True
        return None

    def _show_native(self, background: str | tuple[float, float, float]) -> None:
        self._presenter.cover()
        if self._window is None:
            super().open_session(runtime_options=self._runtime_options)
        else:
            self._require_window().winHandle.set_visible(True)
        window = self._require_window()
        handle = window.winHandle
        handle.switch_to()
        handle.push_handlers(
            on_key_press=self._escape, on_close=self._close_requested,
            on_deactivate=self._lost_focus,
        )
        self._surface = "opening"
        window.color = background
        window.clearBuffer()
        dark = None
        marker = self._runtime_options.get("optical_marker")
        if marker is not None:
            from fpvs_studio.engines.optical_marker import prepare_baseline

            dark = prepare_baseline(window, marker)
            if dark is not None:
                dark()
        window.flip()
        self._presenter.hide()
        handle.activate()
        handle.dispatch_events()
        window.mouseVisible = False
        self._surface = "active"
        if self._runtime_options.get("fullscreen", True):
            handle.set_mouse_platform_visible(False)
            # Settle the compositor before preparation and the normal engine
            # warmup. Never add these flips inside a prepared scene sequence.
            for _ in range(5):
                if dark is not None:
                    dark()
                window.flip()
                if self._interruption:
                    break

    def _enter_playback(
        self, background: str | tuple[float, float, float], *, start_run: bool = False,
    ) -> None:
        if self._viewport is None:
            raise RuntimeError("Open the participant session before presentation.")
        if self._interruption:
            raise RuntimeError(self._interruption)
        try:
            if self._surface == "active":
                # Check a retained window after inter-run exports, before preparing
                # new resources. Do no work between timed steps and frame zero.
                if self._prepared_scene is not None or (
                    self._pending_scene is None and not start_run
                ):
                    return
                self._require_window().winHandle.dispatch_events()
            else:
                self._show_native(background)
            if self._interruption:
                raise RuntimeError(self._interruption)
            _verify_surface(self._require_window(), self._viewport, self._runtime_options)
        except BaseException as error:
            release_failed_graphics_frames(error)
            self.close_session()
            raise

    def _activate_scene(self) -> None:
        if self._pending_scene is not None and self._prepared_scene is None:
            run_spec, root = self._pending_scene
            super().prepare_condition(run_spec, root, runtime_options=self._runtime_options)

    def _detach(self) -> None:
        if self._surface != "inactive":
            self._surface = "inactive"
            self._require_window().winHandle.remove_handlers(
                on_key_press=self._escape, on_close=self._close_requested,
                on_deactivate=self._lost_focus,
            )

    def _close_native(self) -> None:
        hwnd = self._require_window().winHandle._hwnd if self._window is not None else None
        try:
            self._detach()
        finally:
            super().close_session()
        if hwnd is not None:
            _verify_released(hwnd, closed=True)

    def _leave_playback(self) -> None:
        if self._surface == "inactive":
            return
        window = self._require_window()
        handle = window.winHandle
        handle.dispatch_events()
        self._detach()
        window.mouseVisible = True
        if self._runtime_options.get("fullscreen", True):
            # A hidden exclusive WGL window can obscure Qt on the physical
            # monitor. Only the inert cover may coexist with that window.
            self._presenter.cover()
            self._close_native()
        else:
            handle.set_visible(False)
            _verify_released(handle._hwnd, closed=False)

    def _show_text_screen(
        self, *, heading: str, body: str | None, countdown_seconds: float | None,
        continue_key: str | None, continue_prompt: str | None,
    ) -> bool:
        self._leave_playback()
        return self._aborted or self._presenter.show_text(
            heading=heading, body=body, countdown_seconds=countdown_seconds,
            continue_key=continue_key, continue_prompt=continue_prompt,
        )

    def run_fixation_tutorial_attempt(
        self, run_spec: RunSpec, *, target_delay_seconds: float,
        practice_cue: FixationCue | None = None,
        project_root: Path | None = None,
    ) -> FixationTutorialAttemptResult:
        self._enter_playback(run_spec.display.background_color)
        return super().run_fixation_tutorial_attempt(
            run_spec, target_delay_seconds=target_delay_seconds, practice_cue=practice_cue,
            project_root=project_root,
        )

    def render_task_step(self, step: ResolvedTaskStep, project_root: Path) -> TaskEngineInput:
        if step.duration_frames is not None and step.response_kind == "none":
            self._enter_playback(step.background_rgb or "black")
            self._activate_scene()
            return super().render_task_step(step, project_root)
        self._leave_playback()
        if self._aborted:
            return TaskEngineInput(aborted=True)
        return self._presenter.show_task(step, project_root)

    def _begin_playback(
        self, run_spec: RunSpec, *, runtime_options: Mapping[str, object] | None,
    ) -> None:
        self.open_session(runtime_options=runtime_options)
        scene = run_spec.scene_stream
        self._enter_playback(
            scene.background_rgb if scene else run_spec.display.background_color, start_run=True,
        )
        self._activate_scene()
        self._pending_scene = None
        if self._interruption:
            raise RuntimeError(self._interruption)

    def abort(self) -> None:
        self._interruption = "Participant presentation cancelled."
        super().abort()
        if self._viewport is not None and self._surface == "inactive":
            self._presenter.abort()

    def close_session(self) -> None:
        self._pending_scene = None
        try:
            self._close_native()
        finally:
            if self._viewport is not None:
                self._viewport = None
                self._presenter.close()
