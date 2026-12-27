"""Exact-pixel, opaque optical commands for the existing PsychoPy back buffer."""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable, Mapping
from ctypes import c_float, c_int
from math import isfinite
from threading import Event
from time import perf_counter
from typing import Any, Literal

from fpvs_studio.core.optical_marker import OpticalSettings, PatchGeometry, compile_marker
from fpvs_studio.core.peripheral_fixation import fixation_rectangles
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.engines.psychopy_stimuli import _load_psychopy_gl
from fpvs_studio.engines.psychopy_window import drawable_size_px

Draw = Callable[[], None]


def patch_geometry(window: Any, settings: OpticalSettings) -> PatchGeometry:
    """Use backing pixels even on a logical/DPI-scaled desktop."""
    dw, dh = drawable_size_px(window)
    try:
        width, height = (int(value) for value in window.frameBufferSize)
    except (AttributeError, ValueError, TypeError, OverflowError) as exc:
        raise ValueError("Cannot verify the optical marker framebuffer size.") from exc
    w, h, inset = settings.width_px, settings.height_px, settings.offset_px
    x, y = (width - w) // 2, (height - h) // 2
    if settings.edge in ("left", "right"):
        x = inset if settings.edge == "left" else width - w - inset
    else:
        y = inset if settings.edge == "top" else height - h - inset
    if x < 0 or y < 0 or x + w > width or y + h > height:
        raise ValueError(
            f"The optical marker clips the {width} × {height} framebuffer. "
            "Choose a smaller patch or offset."
        )
    if getattr(window, "_toDraw", None):
        raise ValueError("Remove automatic overlays before running timing validation.")
    return PatchGeometry(x, y, w, h, width, height, dw, dh)


def _check_occlusion(
    geometry: PatchGeometry, run_spec: RunSpec, images: Iterable[Any],
) -> None:
    """Compare the patch with actual prepared footprints on the same pixel grid."""
    g = geometry
    dw, dh = g.drawable_width_px, g.drawable_height_px
    sx, sy = g.framebuffer_width_px / dw, g.framebuffer_height_px / dh

    def check(x: float, y: float, w: float, h: float, subject: str) -> None:
        if not all(map(isfinite, (x, y, w, h))) or min(w, h) <= 0:
            raise ValueError(f"Cannot verify {subject} geometry for timing validation.")
        if (
            x * sx < g.x_px + g.width_px and (x + w) * sx > g.x_px
            and y * sy < g.y_px + g.height_px and (y + h) * sy > g.y_px
        ):
            raise ValueError(f"The optical marker covers {subject}. Change its size or position.")

    for image in {id(stim): stim for stim in images}.values():
        w, h = map(float, image.size)
        dx, dy = map(float, image.pos if image.pos is not None else (0, 0))
        check((dw - w) / 2 + dx, (dh - h) / 2 - dy, w, h, "an image")
    style = run_spec.fixation
    if style.show_cross:
        if style.peripheral is None:
            side = style.cross_size_px + style.line_width_px
            check((dw - side) / 2, (dh - side) / 2, side, side, "the fixation cross")
        else:
            for _, x, y, w, h in fixation_rectangles(style.peripheral, dw, dh):
                check(x, y, w, h, "a fixation cue")


def _bind_levels(geometry: PatchGeometry, settings: OpticalSettings) -> tuple[Draw, Draw]:
    """Scissored clear bypasses blending, contrast, sampling and texture allocation.

    Studio uses one full viewport and a fixed clear color throughout the condition.
    Capture once outside playback. Restore both before flip, including on an error.
    """
    gl = _load_psychopy_gl()
    g = geometry
    viewport = (c_int * 4)()
    color = (c_float * 4)()
    gl.glGetIntegerv(gl.GL_VIEWPORT, viewport)
    if tuple(viewport) != (0, 0, g.framebuffer_width_px, g.framebuffer_height_px):
        raise ValueError("Optical validation requires an unobstructed full-frame viewport.")
    gl.glGetIntegerv(gl.GL_SCISSOR_BOX, viewport)
    gl.glGetFloatv(gl.GL_COLOR_CLEAR_VALUE, color)
    previous_box, previous_color = tuple(viewport), tuple(color)
    scissor, clear_color, clear = gl.glScissor, gl.glClearColor, gl.glClear
    test, bit = gl.GL_SCISSOR_TEST, gl.GL_COLOR_BUFFER_BIT
    enabled = gl.glIsEnabled(test)
    box = (g.x_px, g.framebuffer_height_px - g.y_px - g.height_px, g.width_px, g.height_px)

    def bind(level: float) -> Draw:
        def draw() -> None:
            if not enabled:
                gl.glEnable(test)
            try:
                scissor(*box)
                clear_color(level, level, level, 1.0)
                clear(bit)
            finally:
                clear_color(*previous_color)
                scissor(*previous_box)
                if not enabled:
                    gl.glDisable(test)

        return draw

    return bind(settings.black / 255), bind(settings.white / 255)


def prepare_baseline(window: Any, marker: object) -> Draw | None:
    """Cover the existing Windows handoff swaps before image preparation."""
    settings = OpticalSettings.model_validate(marker)
    if settings.pattern == "off":
        return None
    return _bind_levels(patch_geometry(window, settings), settings)[0]


def prepare_patch(
    window: Any, run_spec: RunSpec, images: Iterable[Any], options: Mapping[str, object],
    *, pre_stream_frames: int,
) -> tuple[Draw | None, tuple[Draw, ...]]:
    settings = OpticalSettings.model_validate(options["optical_marker"])
    if settings.pattern == "off":
        return None, ()
    if not pre_stream_frames:
        raise ValueError("Timing validation needs a warmup or lead-in for the black baseline.")
    plan = compile_marker(run_spec, settings)
    geometry = patch_geometry(window, settings)
    _check_occlusion(geometry, run_spec, images)
    levels = _bind_levels(geometry, settings)
    actual = options.get("optical_geometry")
    if isinstance(actual, dict):
        actual[run_spec.run_id] = geometry
    return levels[plan.baseline], tuple(levels[state] for state in plan.states)


def preview_marker(
    settings: OpticalSettings, mode: Literal["black", "white", "slow"], *,
    display_device_name: str, cancel: Event,
) -> None:
    """Untimed ten-second detector setup on the presentation thread. No backend."""
    from fpvs_studio.engines.psychopy_engine import PsychoPyEngine
    from fpvs_studio.runtime.display_mode import native_windows_mode
    from fpvs_studio.runtime.windows_display import query_windows_monitor_choices

    if sys.platform != "win32" or mode not in ("black", "white", "slow"):
        raise ValueError("Choose a Windows display and a black, white or slow preview.")
    if cancel.is_set():
        return
    selected = [
        item for item in query_windows_monitor_choices()
        if item.device_name.casefold() == display_device_name.casefold()
    ]
    if len(selected) != 1:
        raise ValueError("Choose one connected preview display.")
    monitor = selected[0]
    if monitor.mode is None:
        raise ValueError("Cannot verify the preview monitor. Choose an unmirrored display.")
    engine = PsychoPyEngine()
    try:
        engine.open_session(runtime_options={
            "display_device_name": display_device_name,
            "verified_display_mode": native_windows_mode(monitor.mode),
            "fullscreen": True, "experiment_test_mode": True,
        })
        window, keyboard = engine._require_window(), engine._require_keyboard()
        geometry = patch_geometry(window, settings)
        if (geometry.framebuffer_width_px, geometry.framebuffer_height_px) != (
            monitor.pixel_width, monitor.pixel_height,
        ):
            raise ValueError("Display and preview pixel sizes differ. Check Windows scaling.")
        levels = _bind_levels(geometry, settings)
        start = perf_counter()
        while not cancel.is_set():
            elapsed = perf_counter() - start
            if elapsed >= 10 or keyboard.getKeys(keyList=["escape"], waitRelease=False, clear=True):
                break
            level = int(elapsed) % 2 if mode == "slow" else int(mode == "white")
            levels[level]()
            window.flip()
    finally:
        engine.close_session()
