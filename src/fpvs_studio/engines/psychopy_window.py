"""Window and fixation-stimulus helpers for the PsychoPy engine."""

from __future__ import annotations

import logging
import sys
from collections.abc import Mapping
from importlib import import_module
from typing import Any

from fpvs_studio.core.peripheral_fixation import fixation_rectangles
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.engines.psychopy_graphics_lifetime import release_failed_graphics_frames

LOGGER = logging.getLogger(__name__)


def _pyglet_screens() -> list[Any]:
    try:
        display_module = import_module("pyglet.display")
    except ImportError:
        display_module = import_module("pyglet.canvas")
    return list(display_module.get_display().get_screens())


def selected_macos_display_id(runtime_options: Mapping[str, object]) -> int:
    """Resolve the requested native Mac identity, including its primary default."""
    from fpvs_studio.runtime.macos_display import macos_display_id, query_macos_monitors

    name = runtime_options.get("display_device_name")
    index = runtime_options.get("display_index")
    if index is not None and (type(index) is not int or index != 0):
        raise RuntimeError(
            "Choose a Mac presentation monitor by native identity, not screen index."
        )
    if name is not None:
        if not isinstance(name, str):
            raise RuntimeError("The selected Mac display identity must be a string.")
        if index is not None:
            raise RuntimeError("Select a display by device name or index, not both.")
        return macos_display_id(name)
    return next(monitor.display_id for monitor in query_macos_monitors() if monitor.primary)


def _resolve_display_index(runtime_options: Mapping[str, object]) -> int:
    """Resolve native identity immediately before rendering, without index fallbacks."""
    name = runtime_options.get("display_device_name")
    index = runtime_options.get("display_index")
    if index is not None and (type(index) is not int or index < 0):
        raise RuntimeError("The presentation display index must be a non-negative integer.")
    if sys.platform not in {"win32", "darwin"}:
        if name is not None:
            raise RuntimeError("Named monitor selection is supported only on Windows and macOS.")
        return index if isinstance(index, int) else 0
    try:
        screens = _pyglet_screens()
        if sys.platform == "darwin":
            display_id = selected_macos_display_id(runtime_options)
            matching = [
                number for number, screen in enumerate(screens)
                if getattr(screen, "_cg_display_id", None) == display_id
            ]
            if len(matching) != 1:
                raise RuntimeError(
                    f"The selected Mac monitor {display_id} is disconnected or ambiguous. "
                    "Reconnect it or choose another monitor, then launch again."
                )
            return matching[0]
        if name is not None and (not isinstance(name, str) or not name.strip()):
            raise RuntimeError("The selected Windows display name must not be blank.")
        if name is not None and index is not None:
            raise RuntimeError("Select a display by device name or index, not both.")
        if name is None and isinstance(index, int):
            if index >= len(screens):
                raise RuntimeError("The selected display index is no longer available.")
            return index
        if name is None:
            from fpvs_studio.runtime.windows_display import query_windows_monitors

            name = next(
                monitor.device_name for monitor in query_windows_monitors() if monitor.primary
            )
        assert isinstance(name, str)
        matching = [
            number for number, screen in enumerate(screens)
            if str(screen.get_device_name()).casefold() == name.casefold()
        ]
        if len(matching) != 1:
            raise RuntimeError(
                f"The selected monitor {name!r} is disconnected or ambiguous. "
                "Reconnect it or choose another monitor, then launch again."
            )
        return matching[0]
    except Exception as exc:
        raise RuntimeError(f"Could not select the presentation monitor: {exc}") from exc


def confirm_windows_window_display(window: Any, options: Mapping[str, object]) -> None:
    """Check the realized HWND, not the screen index requested from Pyglet."""
    from fpvs_studio.runtime.display_mode import query_native_display_mode
    from fpvs_studio.runtime.windows_display import windows_window_device_name

    expected = options.get("display_device_name")
    if not isinstance(expected, str):
        return
    hwnd = getattr(getattr(window, "winHandle", None), "_hwnd", None)
    if not hwnd:
        raise RuntimeError("PsychoPy did not expose the Windows presentation window.")
    actual = windows_window_device_name(hwnd)
    if actual.casefold() != expected.casefold():
        raise RuntimeError(
            f"PsychoPy opened on {actual} instead of {expected}. "
            "Check the Windows display layout and select the experiment display again."
        )
    verified = options.get("verified_display_mode")
    # Reading Windows metadata at the handoff does not draw or time any frames.
    if verified is not None and query_native_display_mode(expected) != verified:
        raise RuntimeError(
            f"The mode on {expected} changed after refresh verification. "
            "Check Windows display settings and restart the experiment."
        )


def create_presentation_window(visual: Any, kwargs: Mapping[str, object]) -> Any:
    """Keep partial native resources out of a constructor error sent to another thread."""
    try:
        return visual.Window(**kwargs)
    except BaseException as error:
        release_failed_graphics_frames(error)
        raise


def close_presentation_window(window: Any) -> None:
    """Restore the pointer while the native handle still exists, then close it."""

    cursor_error: Exception | None = None
    try:
        # PsychoPy restores visibility after backend.close(), which can fail
        # first (for example while restoring gamma). Do not leave its hidden
        # fullscreen pointer state behind when that teardown is interrupted.
        window.mouseVisible = True
    except Exception as error:
        cursor_error = error
        LOGGER.exception("Presentation pointer restoration failed before window close.")
    # A cursor error must never prevent native window cleanup. If both fail,
    # retain the close error; the cursor error is recorded above.
    window.close()
    if cursor_error is not None:
        raise cursor_error


def drawable_size_px(window: Any) -> tuple[int, int]:
    """Accept PsychoPy's two-element NumPy viewport as well as sequence sizes."""
    try:
        width, height = window.size
        pixels = int(width), int(height)
    except (AttributeError, TypeError, ValueError, OverflowError) as error:
        raise RuntimeError("PsychoPy could not report the drawable display size.") from error
    if min(pixels) <= 0:
        raise RuntimeError("PsychoPy reported a non-positive drawable display size.")
    return pixels


def _detect_fullscreen_size_px(display_index: int) -> tuple[int, int] | None:
    """Return the selected Pyglet screen size without making it a launch gate."""

    try:
        screens = _pyglet_screens()
        screen = screens[display_index]
        width = int(screen.width)
        height = int(screen.height)
        if width <= 0 or height <= 0:
            raise ValueError("Pyglet returned non-positive screen dimensions.")
    except Exception as exc:
        LOGGER.warning(
            "Could not determine fullscreen size for display %d before PsychoPy "
            "window creation; PsychoPy will determine the actual fullscreen size: %s",
            display_index,
            exc,
        )
        return None
    return (width, height)


def build_window_kwargs(runtime_options: Mapping[str, object]) -> dict[str, object]:
    """Build PsychoPy window keyword arguments from runtime options."""

    fullscreen = bool(runtime_options.get("fullscreen", True))
    selected_display_index = _resolve_display_index(runtime_options)
    window_kwargs: dict[str, object] = {
        "fullscr": fullscreen,
        "screen": selected_display_index,
        "allowGUI": not fullscreen,
        "waitBlanking": True,
        # Runtime preflight owns refresh verification for the entire experiment.
        # PsychoPy otherwise repeats getActualFrameRate on every new Window.
        "checkTiming": False,
        "color": "black",
        "units": "pix",
    }
    if sys.platform == "win32":
        # Monitor identities were resolved against Pyglet's current screen list.
        window_kwargs["winType"] = "pyglet"
    if sys.platform == "darwin":
        window_kwargs.update({"useRetina": True, "winType": "pyglet"})
    if fullscreen:
        fullscreen_size = _detect_fullscreen_size_px(selected_display_index)
        if sys.platform == "darwin":
            if fullscreen_size is None:
                raise RuntimeError(
                    "PsychoPy could not determine the Mac presentation display size."
                )
            # Pyglet's Cocoa fullscreen captures the display at shielding level.
            # PsychoPy adds the chosen screen's native origin and Cocoa height
            # correction to this screen-relative position, including negative origins.
            # Keep logical screen dimensions here; the realized NSView owns backing pixels.
            window_kwargs.update({"fullscr": False, "allowGUI": False, "pos": [0, 0]})
        if fullscreen_size is not None:
            window_kwargs["size"] = list(fullscreen_size)
    else:
        windowed_size = runtime_options.get("windowed_size_px", (1280, 720))
        if (
            isinstance(windowed_size, (tuple, list))
            and len(windowed_size) == 2
            and all(
                isinstance(value, int) and not isinstance(value, bool) and value > 0
                for value in windowed_size
            )
        ):
            window_kwargs["size"] = list(windowed_size)
        else:
            window_kwargs["size"] = [1280, 720]
    return window_kwargs


def validate_macos_framebuffer(window: Any, run_spec: RunSpec) -> None:
    """Reject a Retina backing-size mismatch before uploading condition resources."""

    if sys.platform != "darwin":
        return
    try:
        size = tuple(int(value) for value in window.frameBufferSize)
    except (AttributeError, TypeError, ValueError) as exc:
        raise RuntimeError("PsychoPy could not confirm the Mac display's backing pixels.") from exc
    expected = (run_spec.display.screen_width_px, run_spec.display.screen_height_px)
    if size != expected:
        raise RuntimeError(
            f"Mac presentation uses {size} backing pixels; the local test was calibrated "
            f"for {expected}. Check the selected display and restart the local test."
        )


def build_refresh_probe_window_kwargs(
    runtime_options: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Build a fullscreen PsychoPy window for an explicit refresh measurement."""

    probe_options = dict(runtime_options or {})
    probe_options["fullscreen"] = True
    return build_window_kwargs(probe_options)


def create_fixation_stim(
    *,
    visual: Any,
    window: Any,
    run_spec: RunSpec,
    color: str | None = None,
) -> Any:
    """Create the fixation cross stimulus for one run."""

    return visual.ShapeStim(
        window,
        vertices=(
            (0, -(run_spec.fixation.cross_size_px // 2)),
            (0, run_spec.fixation.cross_size_px // 2),
            (0, 0),
            (-(run_spec.fixation.cross_size_px // 2), 0),
            (run_spec.fixation.cross_size_px // 2, 0),
        ),
        closeShape=False,
        lineWidth=run_spec.fixation.line_width_px,
        lineColor=color or run_spec.fixation.default_color,
        fillColor=None,
        autoLog=False,
    )


class PeripheralStimulus:
    """One prebuilt configuration, drawn in full before a single window flip."""

    def __init__(self, parts: tuple[Any, ...]) -> None:
        self._draws = tuple(part.draw for part in parts)

    def draw(self) -> None:
        for draw in self._draws:
            draw()


def create_peripheral_stimuli(
    *, visual: Any, window: Any, run_spec: RunSpec,
) -> dict[str, PeripheralStimulus]:
    """Bind normal/changed rectangles once per edge, shared across all patterns."""
    style = run_spec.fixation
    task = style.peripheral
    assert task is not None
    width, height = drawable_size_px(window)
    parts = []
    for side, x, y, w, h in fixation_rectangles(task, width, height):
        variants = tuple(
            visual.Rect(
                window, units="pix", width=w, height=h,
                pos=(x + (w - width) / 2, (height - h) / 2 - y),
                fillColor=color, lineColor=None, lineWidth=0, autoLog=False,
            )
            for color in (style.default_color, style.target_color)
        )
        parts.append((side, variants))
    return {
        region: PeripheralStimulus(tuple(
            variants[1 if region in ("both", side) else 0] for side, variants in parts
        ))
        for region in ("normal", *task.sides, "both" if task.sides else "border")
    }
