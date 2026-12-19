"""Short, neutral Windows flip probe. Never called during participant playback."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from importlib import import_module
from threading import Event
from time import monotonic
from typing import TYPE_CHECKING, Any

from fpvs_studio.engines.psychopy_graphics_lifetime import (
    GraphicsLifetime,
    release_failed_graphics_frames,
)
from fpvs_studio.engines.psychopy_loader import load_psychopy_modules
from fpvs_studio.engines.psychopy_window import (
    build_refresh_probe_window_kwargs,
    close_presentation_window,
    confirm_windows_window_display,
    create_presentation_window,
    drawable_size_px,
)

if TYPE_CHECKING:
    from fpvs_studio.runtime.display_mode import NativeDisplayMode

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class FlipSample:
    """Host clock times include the baseline flip, excluding warm-up."""

    timestamps_s: tuple[float, ...]
    warmup_flips: int
    wait_blanking: bool
    vsync_requested: bool | None
    swap_interval: int | None


def _swap_interval() -> int | None:
    """Read this current WGL context after swapping. Pyglet's vsync is a request."""
    try:
        if import_module("pyglet.gl.wgl_info").have_extension("WGL_EXT_swap_control"):
            return int(import_module("pyglet.gl.wglext_arb").wglGetSwapIntervalEXT())
    except Exception:
        LOGGER.info("Driver swap interval unavailable for the display probe.", exc_info=True)
    return None


def sample_window_flips(
    window: Any, event: Any, hz: float, cancel: Event,
) -> FlipSample | None:
    """Sample an already current window. Include one baseline for N intervals."""
    handle = window.winHandle
    event.clearEvents(eventType="keyboard")
    # Target half a second of warm-up and four seconds of measurements.
    # Cap work even when a driver reports a nonsensical rate or stops pacing.
    warmup = min(300, max(10, round(hz / 2)))
    count = min(2400, max(30, round(hz * 4)))
    deadline = monotonic() + 12
    stamps: list[float] = []
    for index in range(warmup + count + 1):
        if cancel.is_set() or event.getKeys(keyList=["escape"]):
            return None
        if monotonic() > deadline:
            raise RuntimeError(
                "The display took too long to present frames. "
                "Close other graphics applications and retry."
            )
        stamp = window.flip()
        if index >= warmup:
            if stamp is None:
                raise RuntimeError(
                    "PsychoPy returned no synchronized flip times. "
                    "Check vertical sync in the graphics driver and retry."
                )
            stamps.append(float(stamp))
    interval = _swap_interval()
    return FlipSample(
        tuple(stamps), warmup, bool(window.waitBlanking),
        getattr(handle, "vsync", None), interval,
    )


def capture_display_flips(
    mode: NativeDisplayMode, size: tuple[int, int], cancel: Event,
) -> FlipSample | None:
    """Run on the existing presentation thread. A cancelled sample is discarded."""
    if sys.platform != "win32" or mode.platform_name != "Windows":
        raise ValueError("Select a Windows display with a valid refresh rate.")
    if cancel.is_set():
        return None
    modules = load_psychopy_modules()
    options = {"display_device_name": mode.display_name, "verified_display_mode": mode}
    kwargs = build_refresh_probe_window_kwargs(options)
    kwargs.update(color="gray", autoLog=False)
    if cancel.is_set():
        return None
    window = create_presentation_window(modules.visual, kwargs)
    lifetime = None
    try:
        lifetime = GraphicsLifetime(window)
        confirm_windows_window_display(window, options)
        handle = window.winHandle
        if not getattr(handle, "fullscreen", False) or drawable_size_px(window) != size:
            raise RuntimeError(
                "The fullscreen window does not match the selected display. "
                "Check Windows resolution and scaling, then try again."
            )
        result = sample_window_flips(window, modules.event, mode.hz, cancel)
        if result is None:
            return None
        confirm_windows_window_display(window, options)
        if not handle.fullscreen or drawable_size_px(window) != size:
            raise RuntimeError("The display changed during measurement. Select it again.")
        return result
    except BaseException as error:
        release_failed_graphics_frames(error)
        raise
    finally:
        try:
            if lifetime is not None:
                lifetime.activate()
        finally:
            if lifetime is not None:
                lifetime.retire()
            close_presentation_window(window)
