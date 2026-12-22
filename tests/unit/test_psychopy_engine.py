"""Unit tests for PsychoPy engine launch wiring and timing enforcement."""

from __future__ import annotations

import csv
import gc
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from math import ceil
from pathlib import Path
from threading import get_ident
from traceback import extract_tb
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from PIL import Image
from tests.platform_adapters import set_module_platform

from fpvs_studio.core.compiler import compile_run_spec
from fpvs_studio.core.contrast_modulation import sinusoidal_contrast_envelope
from fpvs_studio.core.display_geometry import visual_angle_width_px
from fpvs_studio.core.enums import (
    DutyCycleMode,
    ImageGeometryMode,
    PresentationUnit,
    StimulusModality,
    StimulusTransform,
)
from fpvs_studio.core.execution import FrameIntervalRecord
from fpvs_studio.core.models import (
    GaussianAperture,
    GaussianGradient,
    GaussianGray,
    GaussianNoise,
    ImageGeometrySettings,
    ImageResolution,
    SoftEdgeAperture,
)
from fpvs_studio.core.run_spec import FixationEvent, RunSpec, TriggerEvent
from fpvs_studio.core.serialization import load_project_file, save_project_file
from fpvs_studio.engines import psychopy_engine as psychopy_engine_module
from fpvs_studio.engines import psychopy_loader
from fpvs_studio.engines import psychopy_macos_display as psychopy_macos_display_module
from fpvs_studio.engines import psychopy_stimuli as psychopy_stimuli_module
from fpvs_studio.engines import psychopy_window as psychopy_window_module
from fpvs_studio.engines.base import ResolvedTaskStep, TaskEngineInput
from fpvs_studio.engines.graphics_readiness import (
    BudgetObservationStatus,
    GraphicsReadinessStatus,
)
from fpvs_studio.engines.psychopy_engine import PsychoPyEngine
from fpvs_studio.engines.psychopy_graphics_lifetime import (
    GraphicsLifetime,
    release_failed_graphics_frames,
)
from fpvs_studio.engines.psychopy_stimuli import (
    ConditionResourceCleanupError,
    release_stimuli,
)
from fpvs_studio.engines.psychopy_text_screens import show_text_screen
from fpvs_studio.engines.psychopy_timing import measure_playback_cadence
from fpvs_studio.runtime.run_worker import RuntimeWorker
from fpvs_studio.runtime.triggers import LoggedTriggerBackend, build_trigger_backend
from fpvs_studio.triggers import parallel_backend
from fpvs_studio.triggers.base import TriggerBackend
from fpvs_studio.triggers.serial_backend import SerialBackend
from fpvs_studio.triggers.unicorn_udp_backend import UnicornUDPBackend


@pytest.mark.parametrize("missing", ["psychopy", "scipy", "psychopy.visual"])
def test_psychopy_loader_distinguishes_absent_package_from_broken_import(monkeypatch, missing):
    cause = ModuleNotFoundError(f"No module named '{missing}'", name=missing)

    def import_module(name):
        if name == "psychopy" and missing != "psychopy":
            return SimpleNamespace()
        raise cause

    monkeypatch.setattr(psychopy_loader, "import_module", import_module)
    with pytest.raises(RuntimeError) as raised:
        psychopy_loader.load_psychopy_modules()
    assert raised.value.__cause__ is cause
    if missing == "psychopy":
        assert "PsychoPy is not installed" in str(raised.value)
    else:
        assert "not installed" not in str(raised.value)
        assert "component or dependency" in str(raised.value)
        assert str(cause) in str(raised.value)


def test_psychopy_loader_preserves_native_library_failure(monkeypatch):
    cause = ImportError(
        "dlopen(_spropack.cpython-310-darwin.so): section '__DATA/__thread_bss' "
        "has a zero-fill section type, but offset field is not zero"
    )

    def import_module(name):
        if name == "psychopy":
            return SimpleNamespace()
        raise cause

    monkeypatch.setattr(psychopy_loader, "import_module", import_module)
    with pytest.raises(RuntimeError) as raised:
        psychopy_loader.load_psychopy_modules()
    assert raised.value.__cause__ is cause
    assert "not installed" not in str(raised.value)
    assert "component or dependency" in str(raised.value)
    assert str(cause) in str(raised.value)


class _FakeWindow:
    def __init__(
        self,
        *,
        flip_times: list[float] | None = None,
        events: list[tuple[str, object]] | None = None,
        raise_on_flip_index: int | None = None,
        flip_return_none_indices: set[int] | None = None,
        actual_frame_rate: float | None = 60.0,
        **kwargs,
    ) -> None:
        self.kwargs = kwargs
        self.recordFrameIntervals = False
        self.frameIntervals: list[float] = []
        self.size = kwargs.get("size", [1920, 1080])
        self.frameBufferSize = self.size
        self.useRetina = kwargs.get("useRetina", False)
        self.screen = kwargs.get("screen", 0)
        self._isFullScr = kwargs.get("fullscr", False)
        self.useFBO = False
        self.winHandle = SimpleNamespace(get_framebuffer_size=lambda: self.frameBufferSize)
        self.monitor = None
        self.events = events if events is not None else []
        self.raise_on_flip_index = raise_on_flip_index
        self.flip_return_none_indices = flip_return_none_indices or set()
        self._flip_times = list(flip_times or [])
        self._flip_index = 0
        self._last_flip_time = 0.0
        self._call_on_flip: list[tuple[object, tuple[object, ...]]] = []
        self.callback_names: list[str] = []
        self.actual_frame_rate = actual_frame_rate
        self.closed = False
        self.backend = SimpleNamespace(refreshEventHandlerMacOS=SimpleNamespace(frameLock=False))

    @property
    def last_flip_time(self) -> float:
        return self._last_flip_time

    def flip(self) -> float | None:
        self.events.append(("flip", self._flip_index))
        if self._flip_index == self.raise_on_flip_index:
            raise RuntimeError("flip failed")
        completed_flip_index = self._flip_index
        previous_flip_time = self._last_flip_time
        if self._flip_index < len(self._flip_times):
            self._last_flip_time = self._flip_times[self._flip_index]
        else:
            self._last_flip_time += 1.0 / 60.0
        if self.recordFrameIntervals and self._flip_index > 0:
            self.frameIntervals.append(self._last_flip_time - previous_flip_time)
        self._flip_index += 1
        pending_callbacks = list(self._call_on_flip)
        self._call_on_flip.clear()
        for callback, args in pending_callbacks:
            callback(*args)
        if completed_flip_index in self.flip_return_none_indices:
            return None
        return self._last_flip_time

    def callOnFlip(self, callback: object, *args: object) -> None:
        self.events.append(("callOnFlip", args))
        self.callback_names.append(getattr(callback, "__name__", type(callback).__name__))
        self._call_on_flip.append((callback, args))

    def clearBuffer(self) -> None:
        self.events.append(("clearBuffer", self._flip_index))

    def close(self) -> None:
        self.closed = True
        self._call_on_flip.clear()

    def getActualFrameRate(self, **kwargs) -> float | None:  # noqa: N802
        self.events.append(("getActualFrameRate", kwargs))
        return self.actual_frame_rate


class _CursorCloseWindow(_FakeWindow):
    """Simulate a native close that can fail before restoring its hidden pointer."""

    def __init__(self, *, cursor_error=None, close_error=None, **kwargs) -> None:
        super().__init__(**kwargs)
        self._mouse_visible = False
        self.cursor_error = cursor_error
        self.close_error = close_error
        self.close_events: list[tuple[str, bool]] = []

    @property
    def mouseVisible(self) -> bool:  # noqa: N802
        return self._mouse_visible

    @mouseVisible.setter
    def mouseVisible(self, visible: bool) -> None:  # noqa: N802
        self.close_events.append(("cursor", visible))
        if self.cursor_error is not None:
            raise self.cursor_error
        self._mouse_visible = visible

    def close(self) -> None:
        self.close_events.append(("close", self._mouse_visible))
        if self.close_error is not None:
            raise self.close_error
        super().close()


class _FakeClock:
    def __init__(self, window: _FakeWindow) -> None:
        self._window = window
        self._offset = window.last_flip_time

    def reset(self) -> None:
        self._offset = self._window.last_flip_time
        return None

    def getTime(self) -> float:
        return self._window.last_flip_time - self._offset

    def getLastResetTime(self) -> float:  # noqa: N802
        return self._offset


class _FakeKeyboard:
    def __init__(
        self,
        window: _FakeWindow,
        key_batches: list[list[object]] | None = None,
        backend: str = "ptb",
    ) -> None:
        self.clock = _FakeClock(window)
        self._key_batches = list(key_batches or [])
        self._backend = backend
        self.device = SimpleNamespace(
            dispatchMessages=lambda: None,
            parseMessage=lambda name: SimpleNamespace(name=name, value=name, duration=None),
            receiveMessage=lambda response: None,
        )

    def clearEvents(self) -> None:
        return None

    def getBackend(self) -> str:  # noqa: N802
        return self._backend

    def getKeys(
        self,
        *,
        keyList: list[str] | None = None,
        waitRelease: bool = False,
        clear: bool = True,
    ) -> list[object]:
        if not self._key_batches:
            return []
        keys = self._key_batches.pop(0)
        if keyList is None:
            return keys
        return [key for key in keys if getattr(key, "name", str(key)) in keyList]


class _TextMetrics:
    @property
    def boundingBox(self):
        height = float(self.height or 28)
        width = float(self.wrapWidth or 1200)
        line_widths = [len(line) * height * 0.55 for line in self.text.split("\n")]
        lines = sum(max(1, ceil(line_width / width)) for line_width in line_widths)
        return min(width, max(line_widths)), lines * height * 1.3

    def setText(self, text=None, log=None):  # noqa: N802 - PsychoPy API
        if text is not None:
            self.text = text


class _FakeStim:
    def __init__(self, *args, **kwargs) -> None:
        self.lineColor = kwargs.get("lineColor")
        self.draw_count = 0

    def draw(self) -> None:
        self.draw_count += 1
        return None


class _RecordingTriggerBackend(TriggerBackend):
    def __init__(self) -> None:
        self.records: list[dict[str, object]] = []

    def connect(self) -> None:
        return None

    def send_trigger(
        self,
        code: int,
        *,
        frame_index: int | None = None,
        label: str | None = None,
        time_s: float | None = None,
    ) -> None:
        self.records.append(
            {
                "code": code,
                "frame_index": frame_index,
                "label": label,
                "time_s": time_s,
            }
        )

    def reset(self) -> None:
        return None

    def close(self) -> None:
        return None


def _build_fake_psychopy(
    captures: dict[str, object],
    *,
    flip_times: list[float],
    key_batches: list[list[object]] | None = None,
    raise_on_flip_index: int | None = None,
    flip_return_none_indices: set[int] | None = None,
    record_psychopy_warnings: bool = False,
    actual_frame_rate: float | None = 60.0,
    keyboard_backend: str = "ptb",
) -> object:
    events: list[tuple[str, object]] = []
    image_stims: list[Any] = []
    text_stims: list[Any] = []
    shape_stims: list[Any] = []
    captures["events"] = events
    captures["image_stims"] = image_stims
    captures["text_stims"] = text_stims
    captures["shape_stims"] = shape_stims

    class _FakeShapeStim(_FakeStim):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            shape_stims.append(self)

    class _FakeImageStim(_FakeStim):
        def __init__(self, *args, image: str, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self.image = image
            self.pos = kwargs.get("pos")
            self.interpolate = kwargs.get("interpolate")
            self._contrast = kwargs.get("contrast", 1.0)
            self.contrast_assignment_count = 0
            self.draw_contrasts: list[float] = []
            self.draw_opacities: list[float] = []
            self.size = kwargs.get("size")
            self.flipHoriz = kwargs.get("flipHoriz")
            self.flipVert = kwargs.get("flipVert")
            self.ori = kwargs.get("ori")
            self.clear_textures_count = 0
            image_stims.append(self)
            events.append(("image", image))

        @property
        def contrast(self) -> float:
            return float(self._contrast)

        @contrast.setter
        def contrast(self, value: float) -> None:
            self.contrast_assignment_count += 1
            self._contrast = value

        def draw(self) -> None:
            super().draw()
            contrast = float(self.contrast)
            self.draw_contrasts.append(contrast)
            self.draw_opacities.append(getattr(self, "opacity", 1.0))
            events.append(("image_draw", (self, contrast)))

        def clearTextures(self) -> None:
            self.clear_textures_count += 1
            events.append(("clear", self.image))

    class _FakeTextStim(_FakeStim, _TextMetrics):
        def __init__(self, *args, text: str, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            self.text = text
            self.font = kwargs.get("font")
            self.pos = kwargs.get("pos")
            self.height = kwargs.get("height")
            self.wrapWidth = kwargs.get("wrapWidth", 1200)
            self.color = kwargs.get("color")
            self.flipHoriz = kwargs.get("flipHoriz")
            self.flipVert = kwargs.get("flipVert")
            self.ori = kwargs.get("ori")
            text_stims.append(self)
            events.append(("text", text))

    def _fake_window(**kwargs):
        captures["window_kwargs"] = kwargs
        window = _FakeWindow(
            flip_times=flip_times,
            events=events,
            raise_on_flip_index=raise_on_flip_index,
            flip_return_none_indices=flip_return_none_indices,
            actual_frame_rate=actual_frame_rate,
            **kwargs,
        )
        captures["window"] = window
        return window

    def _fake_keyboard(**kwargs):
        captures["keyboard_kwargs"] = kwargs
        keyboard = _FakeKeyboard(
            captures.get("window", _FakeWindow()),
            key_batches=key_batches,
            backend=kwargs.get("backend", keyboard_backend),
        )
        captures["keyboard"] = keyboard
        return keyboard

    fake_visual = SimpleNamespace(
        Window=_fake_window,
        ShapeStim=_FakeShapeStim,
        ImageStim=_FakeImageStim,
        TextStim=_FakeTextStim,
    )
    fake_core = SimpleNamespace(Clock=lambda: _FakeClock(captures["window"]))
    fake_logging = SimpleNamespace(
        defaultClock=SimpleNamespace(getLastResetTime=lambda: 0.0),
        warning=(
            (lambda message: events.append(("psychopy_warning", message)))
            if record_psychopy_warnings
            else logging.warning
        ),
    )
    return SimpleNamespace(
        visual=fake_visual,
        core=fake_core,
        gl=SimpleNamespace(glFinish=lambda: events.append(("gpu_sync", None))),
        hardware=SimpleNamespace(keyboard=SimpleNamespace(
            Keyboard=_fake_keyboard, event=SimpleNamespace(getKeys=lambda **_: []),
        )),
        logging=fake_logging,
        __version__="fake-psychopy",
    )


def _build_flip_times(
    *,
    total_flips: int,
    interval_s: float,
    long_interval_flip_indices: set[int] | None = None,
    long_interval_s: float = 0.05,
) -> list[float]:
    flip_times: list[float] = []
    current = 0.0
    long_interval_set = long_interval_flip_indices or set()
    for flip_index in range(total_flips):
        step = long_interval_s if flip_index in long_interval_set else interval_s
        current += step
        flip_times.append(current)
    return flip_times


def _patch_fake_psychopy(
    monkeypatch, engine: PsychoPyEngine, fake_psychopy: object, *, platform_name: str = "win32",
) -> None:
    set_module_platform(monkeypatch, psychopy_window_module, platform_name)
    set_module_platform(monkeypatch, psychopy_engine_module, platform_name)
    set_module_platform(monkeypatch, psychopy_macos_display_module, platform_name)
    from fpvs_studio.runtime import macos_display, windows_display

    monkeypatch.setattr(
        windows_display, "query_windows_monitors",
        lambda: (windows_display.WindowsMonitor(r"\\.\DISPLAY1", True, 1920, 1080),),
    )
    monkeypatch.setattr(
        macos_display, "query_macos_monitors",
        lambda: (SimpleNamespace(display_id=1, primary=True),),
    )
    monkeypatch.setattr(
        psychopy_macos_display_module, "_macos_window_display_id", lambda window: window.screen + 1,
    )
    monkeypatch.setattr(
        psychopy_window_module, "_pyglet_screens",
        lambda: [
            SimpleNamespace(
                get_device_name=lambda index=index: rf"\\.\DISPLAY{index + 1}",
                _cg_display_id=index + 1,
            )
            for index in range(3)
        ],
    )
    presentation_app = SimpleNamespace(
        presentationOptions=lambda: 0,
        setPresentationOptions_=lambda value: None,
        activateIgnoringOtherApps_=lambda value: None,
    )
    appkit = SimpleNamespace(
        NSApplication=SimpleNamespace(sharedApplication=lambda: presentation_app),
        NSApplicationPresentationHideDock=2,
        NSApplicationPresentationHideMenuBar=8,
    )
    monkeypatch.setattr(psychopy_macos_display_module, "import_module", lambda _: appkit)
    # Keep resource barriers simulated even when real PsychoPy is installed.
    # Patch the loader so tests can still override synchronize_gpu to exercise failures.
    monkeypatch.setattr(psychopy_stimuli_module, "_load_psychopy_gl", lambda: fake_psychopy.gl)
    monkeypatch.setattr(
        psychopy_window_module,
        "_detect_fullscreen_size_px",
        lambda _display_index: (1920, 1080),
    )
    engine._psychopy = fake_psychopy
    engine._visual = fake_psychopy.visual
    engine._core = fake_psychopy.core
    engine._keyboard_module = fake_psychopy.hardware.keyboard
    engine._psychopy_logging = fake_psychopy.logging
    monkeypatch.setattr(engine, "_load_psychopy", lambda: fake_psychopy)


def test_fake_psychopy_gpu_barrier_never_imports_real_psychopy(monkeypatch) -> None:
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    _patch_fake_psychopy(monkeypatch, PsychoPyEngine(), fake_psychopy)

    def unexpected_import(module_name):
        raise AssertionError(f"Simulated engine tried to import {module_name}")

    monkeypatch.setattr(psychopy_stimuli_module, "import_module", unexpected_import)
    psychopy_stimuli_module.synchronize_gpu()

    assert captures["events"] == [("gpu_sync", None)]


def test_measure_refresh_hz_probes_once_across_windows_session_reopens(monkeypatch) -> None:
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[],
        actual_frame_rate=143.92,
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    options = {"display_index": 1}
    measured_hz = engine.measure_refresh_hz(runtime_options=options)

    assert measured_hz == pytest.approx(143.92)
    assert captures["window_kwargs"] == {
        "fullscr": True,
        "screen": 1,
        "allowGUI": False,
        "waitBlanking": True,
        "color": "black",
        "units": "pix",
        "winType": "pyglet",
        "size": [1920, 1080],
        "checkTiming": False,
    }
    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window.closed is True

    for _ in range(2):
        previous_window = window
        try:
            engine.open_session(runtime_options=options)
            window = captures["window"]
            assert isinstance(window, _FakeWindow)
            assert window is not previous_window
            assert window.kwargs["checkTiming"] is False
        finally:
            engine.close_session()
        assert window.closed is True

    measurements = [args for name, args in _events(captures) if name == "getActualFrameRate"]
    assert measurements == [
        {
            "nIdentical": 20,
            "nMaxFrames": 240,
            "nWarmUpFrames": 60,
            "threshold": 0.5,
            "infoMsg": "FPVS Studio is measuring this display's refresh rate...",
        }
    ]


@pytest.mark.parametrize("secondary_hz", [100, 240])
def test_secondary_probe_and_image_size_follow_the_same_output_after_reordering(
    monkeypatch, sample_project, sample_project_root, secondary_hz,
):
    """Use the real launch, preflight and engine with synthetic Windows and Pyglet outputs."""
    from fpvs_studio.runtime import display_mode, display_refresh, launcher, windows_display

    for module in (display_mode, display_refresh, launcher):
        set_module_platform(monkeypatch, module, "win32")
    primary, selected = r"\\.\DISPLAY1", r"\\.\DISPLAY2"
    rates = {primary: 240, selected: secondary_hz}
    screens = [
        SimpleNamespace(get_device_name=lambda: primary, width=1920, height=1080),
        SimpleNamespace(get_device_name=lambda: selected, width=3840, height=2160),
    ]
    engine = PsychoPyEngine()
    captures = {}
    fake = _build_fake_psychopy(
        captures, flip_times=[i / secondary_hz for i in range(1, 501)],
    )
    detect_size = psychopy_window_module._detect_fullscreen_size_px
    _patch_fake_psychopy(monkeypatch, engine, fake)
    monkeypatch.setattr(psychopy_window_module, "_detect_fullscreen_size_px", detect_size)
    monkeypatch.setattr(psychopy_window_module, "_pyglet_screens", lambda: screens)
    monkeypatch.setattr(launcher, "create_engine", lambda _: engine)
    monkeypatch.setattr(engine, "_show_text_screen", lambda **_: False)
    monkeypatch.setattr(windows_display, "_load_user32", object)
    monkeypatch.setattr(windows_display, "_query_active_display_paths", lambda _: [
        windows_display._ActiveDisplayPath(name, hz, 1, False) for name, hz in rates.items()
    ])
    monkeypatch.setattr(windows_display, "query_primary_windows_display_mode",
                        lambda: pytest.fail("A selected output must bypass primary-mode lookup"))

    windows = []
    measured = []
    create = fake.visual.Window

    def open_window(**kwargs):
        window = create(**kwargs)
        window.size = np.asarray(kwargs["size"])
        window.frameBufferSize = window.size
        window.winHandle._hwnd = len(windows) + 1
        window.device = screens[window.screen].get_device_name()
        windows.append(window)
        return window

    def measure(window, **kwargs):
        measured.append(window.device)
        screens.reverse()  # The subsequent playback window must resolve the name again.
        return rates[window.device]

    fake.visual.Window = open_window
    monkeypatch.setattr(_FakeWindow, "getActualFrameRate", measure)
    monkeypatch.setattr(windows_display, "windows_window_device_name",
                        lambda hwnd: windows[hwnd - 1].device)
    sample_project.settings.protocol.base_hz = 5.0
    sample_project.settings.display.use_current_screen_resolution = True
    sample_project.settings.fixation_task.enabled = False
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 1
    run = compile_run_spec(sample_project, project_root=sample_project_root,
                           refresh_hz=secondary_hz, random_seed=317)
    result = launcher.launch_run(
        sample_project_root, run, participant_number="0",
        launch_settings=launcher.LaunchSettings(
            display_device_name=selected, experiment_test_mode=True, serial_enabled=False,
            verify_refresh_rate=True, verify_graphics_memory=False, timing_warmup_frames=0,
        ),
    )

    assert not result.aborted and result.completed_frames == run.display.total_frames
    assert measured == [selected]
    assert [(w.screen, w.device) for w in windows] == [(1, selected), (0, selected)]
    assert all(w.kwargs["fullscr"] and not w.kwargs["checkTiming"] and w.closed for w in windows)
    expected = visual_angle_width_px(
        degrees=run.display.stimulus_width_degrees,
        viewing_distance_cm=run.display.viewing_distance_cm,
        screen_width_cm=run.display.screen_width_cm,
        screen_width_px=3840,
    )
    assert {stim.size for stim in _image_stims(captures)} == {(expected, expected)}


@pytest.mark.parametrize("case", ["probe", "move", "playback", "changed", "ok"])
def test_realized_windows_output_must_match_probe_and_playback(monkeypatch, case):
    from fpvs_studio.runtime import display_mode, windows_display

    first, second = r"\\.\DISPLAY1", r"\\.\DISPLAY2"
    engine = PsychoPyEngine()
    captures = {}
    fake = _build_fake_psychopy(captures, flip_times=[], actual_frame_rate=100.0)
    _patch_fake_psychopy(monkeypatch, engine, fake)
    original = fake.visual.Window

    def create(**kwargs):
        window = original(**kwargs)
        window.winHandle._hwnd = 123
        return window

    fake.visual.Window = create
    devices = iter((first if case == "probe" else second,
                    first if case == "move" else second,
                    first if case == "playback" else second))
    monkeypatch.setattr(windows_display, "windows_window_device_name", lambda _: next(devices))
    mode = display_mode.NativeDisplayMode("Windows", second, 100, "QueryDisplayConfig", True)
    current = display_mode.NativeDisplayMode(
        "Windows", second, 240 if case == "changed" else 100, "QueryDisplayConfig", True,
    )
    monkeypatch.setattr(display_mode, "query_native_display_mode", lambda _: current)
    options = {"display_device_name": second}
    if case in {"probe", "move"}:
        with pytest.raises(RuntimeError, match="PsychoPy opened"):
            engine.measure_refresh_hz(runtime_options=options)
    else:
        assert engine.measure_refresh_hz(runtime_options=options) == 100.0
        assert captures["window"].closed
        options["verified_display_mode"] = mode
        if case == "ok":
            engine.open_session(runtime_options=options)
            assert captures["window"].screen == 1
            engine.close_session()
        else:
            with pytest.raises(RuntimeError, match="changed after|PsychoPy opened"):
                engine.open_session(runtime_options=options)
    assert captures["window"].closed
    assert sum(n == "getActualFrameRate" for n, _ in _events(captures)) == (case != "probe")


def test_measure_refresh_hz_rejects_unstable_measurement_and_closes_window(monkeypatch) -> None:
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[],
        actual_frame_rate=None,
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    with pytest.raises(RuntimeError, match="could not obtain a stable"):
        engine.measure_refresh_hz()

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window.closed is True


@pytest.mark.parametrize("endpoint", ["session", "refresh_probe"])
@pytest.mark.parametrize("failure", [None, "cursor", "close", "both"])
def test_presentation_exit_restores_cursor_before_native_close(
    monkeypatch, caplog, endpoint, failure,
) -> None:
    cursor_error = (
        OSError("native cursor restoration failed") if failure in {"cursor", "both"} else None
    )
    close_error = RuntimeError("native close failed") if failure in {"close", "both"} else None
    window = _CursorCloseWindow(cursor_error=cursor_error, close_error=close_error)
    captures: dict[str, object] = {"window": window}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    fake_psychopy.visual.Window = lambda **kwargs: window
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    def exit_presentation():
        if endpoint == "refresh_probe":
            return engine.measure_refresh_hz()
        # No response screen has run: fullscreen setup alone can hide the pointer.
        engine.open_session(runtime_options={"fullscreen": True})
        engine.close_session()
        return None

    expected_error = close_error or cursor_error
    if expected_error is None:
        result = exit_presentation()
        assert result == (60.0 if endpoint == "refresh_probe" else None)
    else:
        with pytest.raises(type(expected_error)) as caught:
            exit_presentation()
        assert caught.value is expected_error

    assert window.close_events == [("cursor", True), ("close", cursor_error is None)]
    assert window.mouseVisible is (cursor_error is None)
    assert window.closed is (close_error is None)
    assert engine._window is None
    if cursor_error is not None:
        assert any(
            record.exc_info and record.exc_info[1] is cursor_error for record in caplog.records
        )


def test_failed_refresh_measurement_restores_cursor_before_native_close(monkeypatch) -> None:
    window = _CursorCloseWindow(actual_frame_rate=None)
    captures: dict[str, object] = {"window": window}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    fake_psychopy.visual.Window = lambda **kwargs: window
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    with pytest.raises(RuntimeError, match="could not obtain a stable"):
        engine.measure_refresh_hz()

    assert window.close_events == [("cursor", True), ("close", True)]
    assert window.mouseVisible
    assert window.closed


@pytest.mark.parametrize(
    ("platform_name", "window_type", "software_cursor"),
    [("win32", "pyglet", True), ("win32", "glfw", False), ("darwin", "pyglet", False)],
)
def test_engine_selects_software_cursor_for_windows_pyglet_response_screens(
    monkeypatch, tmp_path, platform_name, window_type, software_cursor,
) -> None:
    captures: dict[str, object] = {}
    engine = PsychoPyEngine()
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy, platform_name=platform_name)
    engine.open_session(runtime_options={"fullscreen": False})
    window = captures["window"]
    window.winType = window_type
    engine._event = SimpleNamespace()
    renderer_calls = []
    expected_result = TaskEngineInput(selected_item_ids=("target",))

    def capture_renderer(**kwargs):
        renderer_calls.append(kwargs)
        return expected_result

    def cursor_factory(window):
        raise AssertionError("The fake renderer must not import or create native cursor resources.")

    monkeypatch.setattr(psychopy_engine_module, "render_task_step", capture_renderer)
    monkeypatch.setattr(psychopy_engine_module, "create_task_cursor", cursor_factory)
    try:
        result = engine.render_task_step(
            ResolvedTaskStep(
                task_id="recognition", step_id="select", kind="choice_grid",
                response_kind="single_choice",
            ),
            tmp_path,
        )
    finally:
        engine.close_session()

    assert result is expected_result
    assert len(renderer_calls) == 1
    assert renderer_calls[0]["cursor_factory"] is (cursor_factory if software_cursor else None)


def _tiny_run_spec(sample_project, sample_project_root):
    sample_project.settings.fixation_task.enabled = False
    sample_project.settings.fixation_task.accuracy_task_enabled = False
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 1
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id="timing-smoke",
    )
    return run_spec.model_copy(update={"pre_stream_fixation_frames": 0})


def _two_event_run_spec(sample_project, sample_project_root, *, duplicate_image: bool):
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    first_event = run_spec.stimulus_sequence[0].model_copy(
        update={"sequence_index": 0, "on_start_frame": 0, "on_frames": 1, "off_frames": 0}
    )
    second_source = next(
        event
        for event in run_spec.stimulus_sequence
        if duplicate_image or event.image_path != first_event.image_path
    )
    second_event = second_source.model_copy(
        update={
            "sequence_index": 1,
            "image_path": first_event.image_path if duplicate_image else second_source.image_path,
            "stimulus_id": first_event.stimulus_id
            if duplicate_image
            else second_source.stimulus_id,
            "on_start_frame": 1,
            "on_frames": 1,
            "off_frames": 0,
        }
    )
    run_spec.stimulus_sequence = [first_event, second_event]
    run_spec.fixation_events = []
    run_spec.display.total_frames = 2
    return run_spec


def _two_cycle_image_run_spec(
    sample_project,
    sample_project_root,
    *,
    duty_cycle_mode: DutyCycleMode,
    base_hz: float = 6.0,
):
    sample_project.settings.fixation_task.enabled = False
    sample_project.settings.fixation_task.accuracy_task_enabled = False
    sample_project.settings.protocol.base_hz = base_hz
    sample_project.settings.display.background_color = "#808080"
    sample_project.conditions[0].duty_cycle_mode = duty_cycle_mode
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 1
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        project_root=sample_project_root,
        run_id=f"{duty_cycle_mode.value}-{base_hz:g}-hz-smoke",
    )
    first_event = run_spec.stimulus_sequence[0].model_copy(update={"sequence_index": 0})
    second_source = next(
        event for event in run_spec.stimulus_sequence if event.image_path != first_event.image_path
    )
    second_event = second_source.model_copy(
        update={
            "sequence_index": 1,
            "on_start_frame": run_spec.display.frames_per_stimulus,
        }
    )
    run_spec.stimulus_sequence = [first_event, second_event]
    run_spec.fixation_events = []
    run_spec.trigger_events = [
        event for event in run_spec.trigger_events if event.label == "condition_start"
    ]
    run_spec.display.total_frames = 2 * run_spec.display.frames_per_stimulus
    return run_spec.model_copy(update={"pre_stream_fixation_frames": 0})


def _two_word_event_run_spec(sample_project):
    sample_project.settings.fixation_task.enabled = False
    sample_project.settings.fixation_task.accuracy_task_enabled = False
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 1
    sample_project.stimulus_sets[0] = sample_project.stimulus_sets[0].model_copy(
        update={
            "modality": StimulusModality.WORD,
            "source_dir": None,
            "resolution": None,
            "image_count": 0,
            "words": ["cat", "dog"],
        }
    )
    sample_project.stimulus_sets[1] = sample_project.stimulus_sets[1].model_copy(
        update={
            "modality": StimulusModality.WORD,
            "source_dir": None,
            "resolution": None,
            "image_count": 0,
            "words": ["tool"],
        }
    )
    run_spec = compile_run_spec(
        sample_project,
        refresh_hz=60.0,
        run_id="word-timing-smoke",
    )
    run_spec.stimulus_sequence = [
        run_spec.stimulus_sequence[0].model_copy(
            update={"sequence_index": 0, "on_start_frame": 0, "on_frames": 1, "off_frames": 0}
        ),
        run_spec.stimulus_sequence[1].model_copy(
            update={"sequence_index": 1, "on_start_frame": 1, "on_frames": 1, "off_frames": 0}
        ),
    ]
    run_spec.fixation_events = []
    run_spec.display.total_frames = 2
    return run_spec


def _image_stims(captures: dict[str, object]) -> list[Any]:
    image_stims = captures["image_stims"]
    assert isinstance(image_stims, list)
    return image_stims


def _text_stims(captures: dict[str, object]) -> list[Any]:
    text_stims = captures["text_stims"]
    assert isinstance(text_stims, list)
    return text_stims


def _events(captures: dict[str, object]) -> list[tuple[str, object]]:
    events = captures["events"]
    assert isinstance(events, list)
    return events


def _timed_image_draws(captures: dict[str, object]) -> list[tuple[Any, float]]:
    events = _events(captures)
    preload_clear_index = next(
        index for index, event in enumerate(events) if event[0] == "clearBuffer"
    )
    return [
        event[1]
        for index, event in enumerate(events)
        if index > preload_clear_index and event[0] == "image_draw"
    ]


def _graphics_readiness_result(
    status: GraphicsReadinessStatus,
    *reasons: str,
) -> SimpleNamespace:
    return SimpleNamespace(
        status=status,
        reasons=reasons,
        renderer=SimpleNamespace(
            vendor="NVIDIA Corporation",
            renderer="NVIDIA GeForce GTX 1660 Ti/PCIe/SSE2",
            version="4.6",
            classification=SimpleNamespace(value="hardware"),
        ),
        estimate=SimpleNamespace(
            estimated_gpu_bytes=1_000,
            conservative_gpu_bytes=1_500,
        ),
        budget_status=BudgetObservationStatus.VERIFIED,
        adapter_assessments=(),
        system_memory_assessment=None,
    )


def test_psychopy_engine_opens_fullscreen_window_for_launched_session(monkeypatch) -> None:
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])

    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.open_session(
            runtime_options={
                "fullscreen": True,
                "display_index": 2,
            }
        )
    finally:
        engine.close_session()

    assert captures["window_kwargs"] == {
        "fullscr": True,
        "screen": 2,
        "allowGUI": False,
        "waitBlanking": True,
        "color": "black",
        "units": "pix",
        "winType": "pyglet",
        "checkTiming": False,
        "size": [1920, 1080],
    }


def test_psychopy_engine_preserves_windowed_session_size(monkeypatch) -> None:
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])

    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.open_session(
            runtime_options={
                "fullscreen": False,
                "windowed_size_px": (1280, 720),
            }
        )
    finally:
        engine.close_session()

    assert captures["window_kwargs"] == {
        "fullscr": False,
        "screen": 0,
        "allowGUI": True,
        "waitBlanking": True,
        "color": "black",
        "units": "pix",
        "winType": "pyglet",
        "checkTiming": False,
        "size": [1280, 720],
    }


@pytest.mark.parametrize("display_api_module", ["pyglet.display", "pyglet.canvas"])
def test_fullscreen_window_uses_selected_pyglet_screen_size(
    monkeypatch,
    display_api_module: str,
) -> None:
    screens = [
        SimpleNamespace(width=1920, height=1080),
        SimpleNamespace(width=2560, height=1440),
    ]
    fake_display_module = SimpleNamespace(
        get_display=lambda: SimpleNamespace(get_screens=lambda: screens)
    )

    def _fake_import(module_name: str) -> object:
        if module_name == display_api_module:
            return fake_display_module
        raise ModuleNotFoundError(module_name)

    monkeypatch.setattr(psychopy_window_module, "import_module", _fake_import)

    window_kwargs = psychopy_window_module.build_window_kwargs(
        {"fullscreen": True, "display_index": 1}
    )

    assert window_kwargs["screen"] == 1
    assert window_kwargs["size"] == [2560, 1440]


def test_fullscreen_window_rejects_unavailable_screen_enumeration(
    monkeypatch,
) -> None:
    set_module_platform(monkeypatch, psychopy_window_module, "win32")
    def _fail_import(_module_name: str) -> object:
        raise RuntimeError("display enumeration failed")

    monkeypatch.setattr(psychopy_window_module, "import_module", _fail_import)

    with pytest.raises(RuntimeError, match="Could not select the presentation monitor"):
        psychopy_window_module.build_window_kwargs(
            {"fullscreen": True, "display_index": 1}
        )


def test_refresh_probe_uses_fullscreen_size_when_launch_is_windowed(monkeypatch) -> None:
    set_module_platform(monkeypatch, psychopy_window_module, "win32")
    monkeypatch.setattr(psychopy_window_module, "_pyglet_screens", lambda: [object(), object()])
    monkeypatch.setattr(
        psychopy_window_module,
        "_detect_fullscreen_size_px",
        lambda display_index: (2560, 1440) if display_index == 1 else None,
    )

    window_kwargs = psychopy_window_module.build_refresh_probe_window_kwargs(
        {
            "fullscreen": False,
            "display_index": 1,
            "windowed_size_px": (1280, 720),
        }
    )

    assert window_kwargs["fullscr"] is True
    assert window_kwargs["allowGUI"] is False
    assert window_kwargs["size"] == [2560, 1440]


def test_psychopy_engine_closes_partial_session_when_keyboard_creation_fails(monkeypatch) -> None:
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])

    def _fail_keyboard_creation():
        raise RuntimeError("keyboard creation failed")

    fake_psychopy.hardware.keyboard.Keyboard = _fail_keyboard_creation
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    with pytest.raises(RuntimeError, match="keyboard creation failed"):
        engine.open_session(runtime_options={"fullscreen": False})

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window.closed is True
    assert engine._window is None
    assert engine._keyboard is None


@pytest.mark.parametrize("operation", ["open_session", "measure_refresh_hz"])
def test_failed_window_constructor_releases_native_locals_on_presentation_thread(
    monkeypatch, operation: str,
) -> None:
    destructions = []
    cause = OSError("cannot initialize graphics")
    failure = RuntimeError("window construction failed")

    class FailingWindow:
        def __init__(self, **kwargs):
            self.native_id = 123
            assert kwargs["fullscr"] is True
            raise failure from cause

        def __del__(self):
            destructions.append((get_ident(), self.native_id))

    fake_psychopy = _build_fake_psychopy({}, flip_times=[])
    fake_psychopy.visual.Window = FailingWindow
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    with ThreadPoolExecutor(max_workers=1) as executor:
        presentation_thread = executor.submit(get_ident).result(timeout=5)
        error = executor.submit(getattr(engine, operation)).exception(timeout=5)

    assert error is failure
    assert failure.__cause__ is cause
    assert str(failure) == "window construction failed"
    assert "__init__" in [frame.name for frame in extract_tb(failure.__traceback__)]
    assert engine._window is None
    assert presentation_thread != get_ident()
    assert destructions == [(presentation_thread, 123)]


def test_psychopy_engine_uses_final_thanks_copy_and_preserves_duration(monkeypatch) -> None:
    captures: dict[str, object] = {}
    engine = PsychoPyEngine()

    def _capture_text_screen(**kwargs) -> bool:
        captures.update(kwargs)
        return False

    monkeypatch.setattr(engine, "_show_text_screen", _capture_text_screen)
    engine._runtime_options = {"completion_screen_seconds": 0.5}

    aborted = engine.show_completion_screen(
        completed_condition_count=2,
        total_condition_count=2,
        was_aborted=False,
    )

    assert aborted is False
    assert captures["heading"] == "All done!"
    assert captures["body"] == "Thanks for your time!\n\nCompleted all 2 conditions."
    assert captures["countdown_seconds"] == 0.5


def test_text_screen_uses_custom_space_begin_prompt() -> None:
    captured_text: list[str] = []

    class _PromptStim(_TextMetrics):
        def __init__(self, *args, text: str, **kwargs) -> None:
            self.text = text
            self.height = kwargs.get("height", 28)
            self.wrapWidth = kwargs.get("wrapWidth", 1200)
            captured_text.append(text)

        def draw(self) -> None:
            return None

    class _PromptKeyboard:
        def clearEvents(self) -> None:
            return None

        def getKeys(self, **kwargs) -> list[object]:
            return [SimpleNamespace(name="space")]

    window = _FakeWindow()
    aborted = show_text_screen(
        visual=SimpleNamespace(TextStim=_PromptStim),
        core=SimpleNamespace(Clock=lambda: _FakeClock(window)),
        window=window,
        keyboard=_PromptKeyboard(),
        is_aborted=lambda: False,
        set_aborted=lambda: None,
        heading="Condition 1 of 1",
        body=None,
        countdown_seconds=None,
        continue_key="space",
        continue_prompt="Press Space to begin.",
    )

    assert aborted is False
    assert "Press Space to begin. Press Escape to abort." in captured_text


def test_psychopy_engine_fixation_tutorial_attempt_returns_hit_with_rt(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    run_spec = run_spec.model_copy(
        update={
            "fixation": run_spec.fixation.model_copy(
                update={
                    "accuracy_task_enabled": True,
                    "participant_tutorial_enabled": True,
                    "response_key": "space",
                    "response_window_frames": 60,
                    "response_keys": ["space"],
                }
            )
        }
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[],
        key_batches=[[], [SimpleNamespace(name="space", rt=0.22)]],
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.open_session(runtime_options={"fullscreen": False})
        result = engine.run_fixation_tutorial_attempt(run_spec, target_delay_seconds=0.0)
    finally:
        engine.close_session()

    assert result.hit is True
    assert result.reaction_time_s == pytest.approx(0.22)
    assert result.aborted is False


@pytest.mark.parametrize("mode", [DutyCycleMode.BLANK_50, DutyCycleMode.SINUSOIDAL])
def test_fixation_tutorial_renders_one_real_cycle_without_sending_markers(
    monkeypatch, sample_project, sample_project_root, mode,
):
    condition = sample_project.conditions[0]
    condition.oddball_cycle_repeats_per_sequence = 12
    condition.duty_cycle_mode = mode
    sample_project.settings.protocol.base_hz = 6
    oddball = next(
        item for item in sample_project.stimulus_sets
        if item.set_id == condition.oddball_stimulus_set_id
    )
    for index, path in enumerate(sorted((sample_project_root / oddball.source_dir).glob("*.png"))):
        Image.new("RGB", (256, 256), (0, 20 * (index + 1), 0)).save(path)
    run_spec = compile_run_spec(sample_project, refresh_hz=60, project_root=sample_project_root)
    assert run_spec.supports_tutorial_images
    original_run = run_spec.model_dump_json()
    cycle = run_spec.stimulus_sequence[:run_spec.condition.oddball_every_n]
    cycle_frames = len(cycle) * run_spec.display.frames_per_stimulus
    captures = {}
    fake = _build_fake_psychopy(
        captures, flip_times=[],
        key_batches=[[] for _ in range(cycle_frames)] + [
            [SimpleNamespace(name=run_spec.fixation.response_key, rt=0.1)]
        ],
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake)

    try:
        result = engine.run_fixation_tutorial_attempt(
            run_spec, target_delay_seconds=0, project_root=sample_project_root,
        )
    finally:
        engine.close_session()

    assert result.hit and not result.aborted
    assert result.reaction_time_s == pytest.approx(0.1)
    events = captures["events"]
    window = captures["window"]
    assert window._flip_index == cycle_frames + 1
    assert window.callback_names == []
    assert run_spec.model_dump_json() == original_run
    draws = [value[0].image.getpixel((0, 0)) for kind, value in events if kind == "image_draw"]

    def source_pixel(event):
        with Image.open(sample_project_root / event.image_path) as image:
            return image.getpixel((0, 0))

    # GPU priming draws each resource once before the first measured tutorial frame.
    expected = [source_pixel(event) for event in cycle for _ in range(event.on_frames)]
    expected.append(source_pixel(run_spec.stimulus_sequence[len(cycle)]))
    assert expected[-2][1] > 0
    assert draws[-len(expected):] == expected
    assert all(stim.clear_textures_count == 1 for stim in captures["image_stims"])


def test_psychopy_engine_fixation_tutorial_attempt_returns_miss(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    run_spec = run_spec.model_copy(
        update={
            "fixation": run_spec.fixation.model_copy(
                update={
                    "accuracy_task_enabled": True,
                    "participant_tutorial_enabled": True,
                    "response_key": "space",
                    "response_window_frames": 2,
                    "response_keys": ["space"],
                }
            )
        }
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[], key_batches=[[], [], []])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.open_session(runtime_options={"fullscreen": False})
        result = engine.run_fixation_tutorial_attempt(run_spec, target_delay_seconds=0.0)
    finally:
        engine.close_session()

    assert result.hit is False
    assert result.reaction_time_s is None
    assert result.aborted is False


def test_psychopy_engine_preloads_unique_images_before_playback_flip(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    events = _events(captures)
    first_flip_index = next(index for index, event in enumerate(events) if event[0] == "flip")
    image_indices = [index for index, event in enumerate(events) if event[0] == "image"]
    assert summary.runtime_metadata.test_mode is True
    assert summary.runtime_metadata.pilot_mode is False

    assert len(_image_stims(captures)) == 2
    assert image_indices
    assert max(image_indices) < first_flip_index
    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window._flip_index == run_spec.display.total_frames + 1
    assert ("clearBuffer", 0) in events


@pytest.mark.parametrize(("slow", "lead_in"), [(False, 0), (True, 0), (False, 120)])
def test_image_feedback_finishes_before_warmup_and_keeps_trigger_frames(
    monkeypatch, sample_project, sample_project_root, slow, lead_in,
) -> None:
    from fpvs_studio.engines import psychopy_preload

    spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    assert spec.display.image_sampling == "lanczos_v1"
    spec.display.background_color = "yellow"
    spec.pre_stream_fixation_frames = lead_in
    spec.trigger_events = [TriggerEvent(code=55, label="oddball", frame_index=1)]
    times = iter([0.0])
    monkeypatch.setattr(psychopy_preload, "perf_counter", lambda: next(times, float(slow)))
    captures: dict[str, object] = {}
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, _build_fake_psychopy(captures, flip_times=[]))
    backend = _RecordingTriggerBackend()
    observations = []
    owner = get_ident()
    engine.preparation_progress = lambda info: observations.append((info, get_ident()))
    try:
        summary = engine.run_condition(
            spec, sample_project_root,
            runtime_options={"experiment_test_mode": True, "strict_timing": False},
            trigger_backend=backend,
        )
    finally:
        engine.close_session()

    assert all(thread == owner for _, thread in observations)
    assert [(p.phase, p.prepared, p.total) for p, _ in observations] == [
        ("images", 0, 1), ("images", 1, 1), ("checks", 1, 1), ("presentation", 1, 1),
    ]
    waiting = [
        stim for stim in _text_stims(captures) if stim.text == "Preparing the next condition.."
    ]
    assert len(waiting) == int(slow)
    if slow:
        assert waiting[0].draw_count == 1 and waiting[0].color == "#000000"
    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window._flip_index == int(slow) + max(36, lead_in) + 2 + 1
    assert [(r["code"], r["frame_index"]) for r in backend.records] == [(55, 1)]
    assert summary.runtime_metadata.timing_qc_warmup_frames == max(36, lead_in)
    prepared = summary.runtime_metadata.image_preparation
    assert prepared.method == "lanczos_v1" and len(prepared.source_to_target_px) == 1
    stim, = _image_stims(captures)
    assert stim.image.size == stim.size == prepared.source_to_target_px[0][2:]
    assert stim.interpolate is False
    assert all((axis + 2 * pos - n) % 2 == 0
               for axis, pos, n in zip(window.size, stim.pos, stim.size, strict=True))


def test_frozen_image_run_without_sampling_tag_round_trips_unchanged(
    sample_project, sample_project_root,
) -> None:
    spec = _tiny_run_spec(sample_project, sample_project_root)
    data = spec.model_dump(mode="json")
    assert data["display"].pop("image_sampling") == "lanczos_v1"
    frozen = RunSpec.model_validate(data)
    assert frozen.display.image_sampling is None
    assert frozen.model_dump(mode="json") == data


@pytest.mark.parametrize("key", [None, 0, 255, 32768, 65535])
def test_prepared_unsigned_gray_png_uses_full_range_and_original_transparency(tmp_path, key):
    values = np.arange(65536, dtype=np.uint16).reshape(256, 256)
    path = tmp_path / "ramp.png"
    Image.fromarray(values).save(path, **({"transparency": key} if key is not None else {}))
    with Image.open(path) as source:
        prepared = psychopy_stimuli_module.prepare_image_pixels(source, source.size)
    expected = np.rint(values.astype(np.float64) * 255 / 65535).astype(np.uint8)
    rgba = np.asarray(prepared.convert("RGBA"))
    for channel in range(3):
        np.testing.assert_array_equal(rgba[:, :, channel], expected)
    alpha = np.full(values.shape, 255, dtype=np.uint8)
    if key is not None:
        alpha[values == key] = 0
    np.testing.assert_array_equal(rgba[:, :, 3], alpha)


def test_image_filter_bypasses_equal_grid_and_preserves_transparency(monkeypatch) -> None:
    prepare = psychopy_stimuli_module.prepare_image_pixels
    palette = Image.new("P", (16, 16))
    palette.putpalette([255, 0, 0, 0, 255, 0])
    palette.info["transparency"] = 0
    palette.paste(1, (8, 0, 16, 16))
    result = prepare(palette, (7, 7))
    assert result.mode == "RGBA"
    assert result.getpixel((3, 3))[:3] == (0, 255, 0)
    assert 0 < result.getpixel((3, 3))[3] < 255
    with Image.new("RGB", (13, 17), (10, 23, 47)) as original:
        monkeypatch.setattr(Image.Image, "resize", lambda *_a, **_k: pytest.fail("resampled"))
        exact = prepare(original, original.size)
    assert exact.getpixel((12, 16)) == (10, 23, 47)


def test_psychopy_engine_blocks_on_post_upload_gate_before_first_condition_flip(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)
    calls: list[str] = []
    context = object()

    def _before(_project_root, _run_spec, _preload):
        calls.append("before")
        return context

    def _after(received_context):
        assert received_context is context
        calls.append("after")
        assert len(_image_stims(captures)) == 2
        assert not any(event[0] == "flip" for event in _events(captures))
        raise RuntimeError("post-upload graphics gate rejected")

    monkeypatch.setattr(engine, "_graphics_readiness_before_preparation", _before)
    monkeypatch.setattr(engine, "_graphics_readiness_after_preparation", _after)

    try:
        with pytest.raises(RuntimeError, match="post-upload graphics gate rejected"):
            engine.run_condition(
                run_spec,
                sample_project_root,
                runtime_options={
                    "experiment_test_mode": True,
                    "timing_warmup_frames": 0,
                    "verify_graphics_memory": True,
                },
                trigger_backend=_RecordingTriggerBackend(),
            )
    finally:
        engine.close_session()

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window._flip_index == 0
    assert calls == ["before", "after"]
    assert [stim.clear_textures_count for stim in _image_stims(captures)] == [1, 1]


def test_psychopy_engine_runs_and_reports_when_graphics_telemetry_is_unverified(
    monkeypatch,
    caplog,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)
    readiness = _graphics_readiness_result(
        GraphicsReadinessStatus.UNVERIFIED,
        "No active DXGI adapter budget was identified.",
    )
    context = object()

    monkeypatch.setattr(
        engine,
        "_graphics_readiness_before_preparation",
        lambda _project_root, _run_spec, _preload: context,
    )

    def _after(received_context):
        assert received_context is context
        engine._require_graphics_readiness(readiness, phase="after image upload")
        return readiness

    monkeypatch.setattr(engine, "_graphics_readiness_after_preparation", _after)

    try:
        with caplog.at_level(logging.WARNING):
            summary = engine.run_condition(
                run_spec,
                sample_project_root,
                runtime_options={
                    "experiment_test_mode": True,
                    "timing_warmup_frames": 0,
                    "verify_graphics_memory": True,
                },
                trigger_backend=_RecordingTriggerBackend(),
            )
    finally:
        engine.close_session()

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window._flip_index == run_spec.display.total_frames + 1
    assert summary.aborted is False
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.graphics_readiness_status == "unverified"
    assert "could not be fully verified" in summary.warnings[0]
    assert "playback will proceed" in caplog.text


def test_psychopy_engine_still_rejects_known_graphics_resource_failure() -> None:
    engine = PsychoPyEngine()
    readiness = _graphics_readiness_result(
        GraphicsReadinessStatus.REJECTED,
        "Measured graphics-memory headroom is insufficient.",
    )

    with pytest.raises(RuntimeError, match="graphics readiness rejected"):
        engine._require_graphics_readiness(readiness, phase="before image upload")


@pytest.mark.parametrize("unverified_phase", ["before", "after"])
def test_psychopy_engine_preserves_unverified_status_across_both_memory_checks(
    unverified_phase: str,
) -> None:
    ready = _graphics_readiness_result(
        GraphicsReadinessStatus.READY,
        "Hardware renderer and memory budgets meet policy.",
    )
    unverified = _graphics_readiness_result(
        GraphicsReadinessStatus.UNVERIFIED,
        f"{unverified_phase} upload telemetry was unavailable.",
    )
    before = unverified if unverified_phase == "before" else ready
    after = unverified if unverified_phase == "after" else ready

    merged = PsychoPyEngine._merge_graphics_readiness(before, after)

    assert merged.status == GraphicsReadinessStatus.UNVERIFIED
    assert merged.reasons == unverified.reasons


def test_psychopy_engine_reuses_prepared_stimulus_within_condition(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    image_stims = _image_stims(captures)
    assert len(image_stims) == 1
    assert image_stims[0].draw_count == 3
    assert image_stims[0].clear_textures_count == 1


@pytest.mark.parametrize(("base_hz", "expected_frames"), [(4.0, 15), (5.0, 12), (6.0, 10)])
def test_psychopy_engine_applies_frequency_agnostic_sinusoidal_contrast_per_cycle(
    monkeypatch,
    sample_project,
    sample_project_root,
    base_hz: float,
    expected_frames: int,
) -> None:
    run_spec = _two_cycle_image_run_spec(
        sample_project,
        sample_project_root,
        duty_cycle_mode=DutyCycleMode.SINUSOIDAL,
        base_hz=base_hz,
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert run_spec.display.frames_per_stimulus == expected_frames
    timed_draws = _timed_image_draws(captures)
    image_stims = _image_stims(captures)
    expected_envelope = sinusoidal_contrast_envelope(expected_frames)
    assert len(image_stims) == 2
    assert [stimulus.contrast_assignment_count for stimulus in image_stims] == [
        expected_frames,
        expected_frames,
    ]
    assert [contrast for _stimulus, contrast in timed_draws] == pytest.approx(
        [*expected_envelope, *expected_envelope]
    )
    assert all(stimulus is image_stims[0] for stimulus, _contrast in timed_draws[:expected_frames])
    assert all(stimulus is image_stims[1] for stimulus, _contrast in timed_draws[expected_frames:])


@pytest.mark.parametrize("background", ["#000000", "#2357AB", "#FFFFFF"])
def test_sinusoidal_images_fade_to_window_color_each_cycle(
    monkeypatch, sample_project, sample_project_root, background,
) -> None:
    run = _two_cycle_image_run_spec(
        sample_project, sample_project_root,
        duty_cycle_mode=DutyCycleMode.SINUSOIDAL, base_hz=5,
    )
    run.display.background_color = background
    captures: dict[str, object] = {}
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, _build_fake_psychopy(captures, flip_times=[]))
    try:
        engine.run_condition(
            run, sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert len(_timed_image_draws(captures)) == 24
    assert len(_image_stims(captures)) == 2
    for image in _image_stims(captures):
        assert image.contrast_assignment_count == 0
        assert image.draw_contrasts[-12:] == [1.0] * 12
        alpha = image.draw_opacities[-12:]
        assert alpha[::3] == pytest.approx([0, 0.5, 1, 0.5])
        assert alpha == pytest.approx(sinusoidal_contrast_envelope(12))


@pytest.mark.parametrize("mode", list(DutyCycleMode))
@pytest.mark.parametrize("background", [GaussianNoise(), GaussianGradient(), GaussianGray()])
def test_image_background_on_every_flip_without_changing_foreground_or_markers(
    monkeypatch, sample_project, sample_project_root, mode, background,
) -> None:
    sample_project.conditions[0].presentation.gaussian_background = background
    run = _two_cycle_image_run_spec(
        sample_project, sample_project_root, duty_cycle_mode=mode,
    )
    run.display.gray_levels = run.display.gray_levels[:2]
    run.trigger_events.append(TriggerEvent(code=55, label="oddball", frame_index=10))
    captures: dict[str, object] = {}
    engine = PsychoPyEngine()
    backend = _RecordingTriggerBackend()
    _patch_fake_psychopy(monkeypatch, engine, _build_fake_psychopy(captures, flip_times=[]))
    try:
        engine.run_condition(
            run, sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=backend,
        )
    finally:
        engine.close_session()

    first, second, field = _image_stims(captures)
    assert all(stim.clear_textures_count == 1 for stim in (first, second, field))
    assert field.interpolate is False
    assert field.image.size == ((2, 2) if run.display.gray_levels else field.size)
    expected = []
    for image in (first, second):
        for frame in range(10):
            expected.append(field)
            if frame < run.display.on_frames:
                expected.append(image)
        if mode == DutyCycleMode.SINUSOIDAL:
            assert image.draw_opacities[1:] == pytest.approx(sinusoidal_contrast_envelope(10))
        assert image.contrast_assignment_count == 0
    expected.append(field)  # measured offset
    assert [stim for stim, _ in _timed_image_draws(captures)] == expected
    if run.display.gray_levels:
        assert field.draw_contrasts[1:] == pytest.approx([
            2 * run.display.gray_levels[min(i // 10, 1)] / 255 - 1 for i in range(21)
        ])
    assert [(row["code"], row["frame_index"]) for row in backend.records] == [
        (event.code, event.frame_index) for event in run.trigger_events
    ]
    assert captures["window"]._flip_index == 21


@pytest.mark.parametrize("mode", list(DutyCycleMode))
@pytest.mark.parametrize("value", [GaussianAperture(), SoftEdgeAperture()])
def test_aperture_preloaded_and_reused_without_extra_draws(
    monkeypatch, sample_project, sample_project_root, mode, value,
) -> None:
    sample_project.conditions[0].presentation.aperture = value
    run = _two_cycle_image_run_spec(
        sample_project, sample_project_root, duty_cycle_mode=mode,
    )
    run.trigger_events.append(TriggerEvent(code=55, label="oddball", frame_index=10))
    captures: dict[str, object] = {}
    engine = PsychoPyEngine()
    backend = _RecordingTriggerBackend()
    _patch_fake_psychopy(monkeypatch, engine, _build_fake_psychopy(captures, flip_times=[]))
    calls = []
    make_mask = psychopy_stimuli_module.aperture_mask

    def record_mask(aperture, size):
        assert captures["window"]._flip_index == 0
        calls.append(size)
        return make_mask(aperture, size)

    monkeypatch.setattr(psychopy_stimuli_module, "aperture_mask", record_mask)
    try:
        engine.run_condition(
            run, sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=backend,
        )
    finally:
        engine.close_session()

    first, second = _image_stims(captures)
    assert len(calls) == len({first.image.size, second.image.size})
    expected = []
    for image in (first, second):
        assert image.clear_textures_count == 1
        assert image.image.mode == "RGBA"
        assert image.image.getchannel("A").getextrema() == (0, 255)
        assert image.interpolate is False
        expected.extend([image] * run.display.on_frames)
        if mode == DutyCycleMode.SINUSOIDAL:
            assert image.draw_opacities[1:] == pytest.approx(sinusoidal_contrast_envelope(10))
        assert image.contrast_assignment_count == 0
    assert [stim for stim, _ in _timed_image_draws(captures)] == expected
    assert [(row["code"], row["frame_index"]) for row in backend.records] == [
        (event.code, event.frame_index) for event in run.trigger_events
    ]
    assert captures["window"]._flip_index == 21


def test_aperture_failure_releases_prior_upload_before_markers_and_accepts_retry(
    monkeypatch, sample_project, sample_project_root,
) -> None:
    sample_project.conditions[0].presentation.aperture = GaussianAperture(sigma_percent=5)
    run = _two_cycle_image_run_spec(
        sample_project, sample_project_root, duty_cycle_mode=DutyCycleMode.SINUSOIDAL,
    )
    second_path = sample_project_root / run.stimulus_sequence[1].image_path
    pixels = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    pixels.paste((255, 255, 255, 255), (2, 80, 30, 160))
    pixels.save(second_path)
    engine = PsychoPyEngine()
    backend = _RecordingTriggerBackend()
    captures = {}
    _patch_fake_psychopy(monkeypatch, engine, _build_fake_psychopy(captures, flip_times=[]))
    options = {"experiment_test_mode": True, "timing_warmup_frames": 0}
    try:
        with pytest.raises(ValueError, match="aperture hides all visible content") as error:
            engine.run_condition(
                run, sample_project_root, runtime_options=options, trigger_backend=backend,
            )
        assert second_path.name in str(error.value)
        assert not backend.records
        uploaded, = _image_stims(captures)
        assert uploaded.clear_textures_count == 1
        assert not any(name == "image_draw" for name, _ in _events(captures))

        run.display.aperture = GaussianAperture(sigma_percent=35)
        engine.run_condition(
            run, sample_project_root, runtime_options=options, trigger_backend=backend,
        )
        assert len(_timed_image_draws(captures)) == run.display.total_frames
        assert [row["code"] for row in backend.records] == [e.code for e in run.trigger_events]
        assert all(stim.clear_textures_count == 1 for stim in _image_stims(captures))
    finally:
        engine.close_session()


def test_engine_validation_uses_explicit_sinusoidal_mode(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_cycle_image_run_spec(
        sample_project,
        sample_project_root,
        duty_cycle_mode=DutyCycleMode.SINUSOIDAL,
    )

    report = PsychoPyEngine().validate_run_spec(run_spec)

    assert report.compatible is True
    assert report.duty_cycle_mode == DutyCycleMode.SINUSOIDAL


@pytest.mark.parametrize(
    ("duty_cycle_mode", "expected_draws_per_cycle"),
    [(DutyCycleMode.CONTINUOUS, 10), (DutyCycleMode.BLANK_50, 5)],
)
def test_psychopy_engine_keeps_existing_image_modes_at_full_contrast(
    monkeypatch,
    sample_project,
    sample_project_root,
    duty_cycle_mode: DutyCycleMode,
    expected_draws_per_cycle: int,
) -> None:
    run_spec = _two_cycle_image_run_spec(
        sample_project,
        sample_project_root,
        duty_cycle_mode=duty_cycle_mode,
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    timed_draws = _timed_image_draws(captures)
    image_stims = _image_stims(captures)
    assert [stimulus.contrast_assignment_count for stimulus in image_stims] == [0, 0]
    assert [contrast for _stimulus, contrast in timed_draws] == [1.0] * (
        expected_draws_per_cycle * 2
    )
    assert all(
        stimulus is image_stims[0] for stimulus, _contrast in timed_draws[:expected_draws_per_cycle]
    )
    assert all(
        stimulus is image_stims[1] for stimulus, _contrast in timed_draws[expected_draws_per_cycle:]
    )


def test_psychopy_engine_rejects_sinusoidal_word_runs_before_playback(
    sample_project,
) -> None:
    run_spec = _two_word_event_run_spec(sample_project)
    run_spec.display = run_spec.display.model_copy(
        update={"duty_cycle_mode": DutyCycleMode.SINUSOIDAL}
    )
    engine = PsychoPyEngine()

    with pytest.raises(RuntimeError, match="supports image conditions only"):
        engine._build_playback_plan(
            run_spec,
            prepared_sequence=[_FakeStim(), _FakeStim()],
            default_fixation_stim=_FakeStim(),
            target_fixation_stim=_FakeStim(),
        )


def test_psychopy_engine_reuses_prebound_contrast_draws_across_repeated_cycles(
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_cycle_image_run_spec(
        sample_project,
        sample_project_root,
        duty_cycle_mode=DutyCycleMode.SINUSOIDAL,
    )
    engine = PsychoPyEngine()
    prepared_stimulus = _FakeStim()

    playback_plan = engine._build_playback_plan(
        run_spec,
        prepared_sequence=[prepared_stimulus, prepared_stimulus],
        default_fixation_stim=_FakeStim(),
        target_fixation_stim=_FakeStim(),
    )

    frames_per_cycle = run_spec.display.frames_per_stimulus
    first_cycle_draws = [frame[0] for frame in playback_plan[:frames_per_cycle]]
    second_cycle_draws = [frame[0] for frame in playback_plan[frames_per_cycle:]]
    assert len({id(draw) for draw in first_cycle_draws}) == frames_per_cycle
    assert all(
        first_draw is second_draw
        for first_draw, second_draw in zip(first_cycle_draws, second_cycle_draws, strict=True)
    )


def test_psychopy_engine_prepares_and_draws_word_stimuli(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_word_event_run_spec(sample_project)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    text_stims = _text_stims(captures)
    assert [stim.text for stim in text_stims] == [
        event.text for event in run_spec.stimulus_sequence
    ]
    assert [stim.draw_count for stim in text_stims] == [2, 2]
    assert all(stim.color == "#FFFFFF" for stim in text_stims)
    assert all(stim.font == "Arial" for stim in text_stims)
    assert not _image_stims(captures)


def test_psychopy_engine_releases_word_stimuli_after_playback_error(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_word_event_run_spec(sample_project)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[], raise_on_flip_index=0)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        with pytest.raises(RuntimeError, match="flip failed"):
            engine.run_condition(
                run_spec,
                sample_project_root,
                runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
                trigger_backend=_RecordingTriggerBackend(),
            )
    finally:
        engine.close_session()

    assert len(_text_stims(captures)) == 2
    assert engine._active_run_clock is None


def test_psychopy_engine_releases_prepared_stimuli_when_priming_fails(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)
    engine.open_session(runtime_options={"fullscreen": False})
    window = captures["window"]
    assert isinstance(window, _FakeWindow)

    def _fail_clear_buffer() -> None:
        raise RuntimeError("clear buffer failed")

    monkeypatch.setattr(window, "clearBuffer", _fail_clear_buffer)

    try:
        with pytest.raises(RuntimeError, match="clear buffer failed"):
            engine.run_condition(
                run_spec,
                sample_project_root,
                runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
                trigger_backend=_RecordingTriggerBackend(),
            )
    finally:
        engine.close_session()

    assert len(_image_stims(captures)) == 2
    assert all(stimulus.clear_textures_count == 1 for stimulus in _image_stims(captures))


def test_psychopy_engine_invalidates_session_when_stimulus_construction_fails(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    def _fail_image_stimulus(*args, **kwargs):
        raise RuntimeError("image construction failed")

    monkeypatch.setattr(fake_psychopy.visual, "ImageStim", _fail_image_stimulus)

    with pytest.raises(RuntimeError, match="image construction failed"):
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window.closed is True
    assert engine._window is None


@pytest.mark.parametrize("current", [True, False])
def test_image_size_uses_real_numpy_viewport_only_for_current_resolution(
    sample_project, sample_project_root, current,
):
    run = _tiny_run_spec(sample_project, sample_project_root)
    display = run.display
    display.use_current_screen_resolution = current
    display.screen_width_px = 1920
    window = SimpleNamespace(size=np.array([3840, 2160]))
    source = sample_project_root / "wide.png"
    Image.new("RGB", (800, 400)).save(source)
    before = source.read_bytes()
    _, size = psychopy_stimuli_module._prepared_image_source_and_size(
        absolute_path=source, window=window, display=display, geometry=None,
    )
    expected = visual_angle_width_px(
        degrees=display.stimulus_width_degrees,
        viewing_distance_cm=display.viewing_distance_cm,
        screen_width_cm=display.screen_width_cm,
        screen_width_px=3840 if current else 1920,
    )
    assert size == (expected, round(expected / 2))
    assert source.read_bytes() == before


@pytest.mark.parametrize("size", [None, (0, 1440), (2560,), (1920, float("nan"))])
def test_invalid_viewport_cannot_silently_substitute_full_hd(size):
    with pytest.raises(RuntimeError, match="drawable display size"):
        psychopy_window_module.drawable_size_px(SimpleNamespace(size=size))


def test_psychopy_engine_sizes_images_from_visual_angle_without_changing_aspect_ratio(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.display.stimulus_width_degrees = 8.0
    run_spec.display.viewing_distance_cm = 80.0
    run_spec.display.screen_width_cm = 53.0
    run_spec.display.screen_width_px = 1920
    run_spec.display.use_current_screen_resolution = False
    run_spec = run_spec.model_copy(update={"presentation": None})
    wide_image_path = sample_project_root / "stimuli" / "original-images" / "base-set" / "wide.png"
    wide_image_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 100), color=(20, 40, 80)).save(wide_image_path)
    run_spec.stimulus_sequence[0] = run_spec.stimulus_sequence[0].model_copy(
        update={"image_path": "stimuli/original-images/base-set/wide.png"}
    )
    run_spec.stimulus_sequence = [run_spec.stimulus_sequence[0]]
    run_spec.display.total_frames = 1
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "fullscreen": False,
                "timing_warmup_frames": 0,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    expected_width = visual_angle_width_px(
        degrees=8.0,
        viewing_distance_cm=80.0,
        screen_width_cm=53.0,
        screen_width_px=1920,
    )
    assert _image_stims(captures)[0].size == (expected_width, round(expected_width / 2))


@pytest.mark.parametrize(
    ("transform", "expected_flip_horiz", "expected_flip_vert", "expected_orientation"),
    [
        (StimulusTransform.NONE, False, False, 0.0),
        (StimulusTransform.MIRROR_HORIZONTAL, True, False, 0.0),
        (StimulusTransform.MIRROR_VERTICAL, False, True, 0.0),
        (StimulusTransform.ROT180, False, False, 180.0),
    ],
)
def test_psychopy_engine_applies_runtime_image_transforms_at_preload(
    monkeypatch,
    sample_project,
    sample_project_root,
    transform,
    expected_flip_horiz,
    expected_flip_vert,
    expected_orientation,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    assert run_spec.presentation is not None
    base_presentation = run_spec.presentation.base.model_copy(update={"transform": transform})
    run_spec.presentation = run_spec.presentation.model_copy(update={"base": base_presentation})
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    stimulus = _image_stims(captures)[0]
    assert stimulus.flipHoriz is expected_flip_horiz
    assert stimulus.flipVert is expected_flip_vert
    assert stimulus.ori == expected_orientation
    events = _events(captures)
    assert events.index(("clearBuffer", 0)) < next(
        index for index, event in enumerate(events) if event[0] == "flip"
    )


@pytest.mark.parametrize(
    ("transform", "expected_flip_horiz", "expected_flip_vert", "expected_orientation"),
    [
        (StimulusTransform.NONE, False, False, 0.0),
        (StimulusTransform.MIRROR_HORIZONTAL, True, False, 0.0),
        (StimulusTransform.MIRROR_VERTICAL, False, True, 0.0),
        (StimulusTransform.ROT180, False, False, 180.0),
    ],
)
def test_psychopy_engine_applies_word_transform_and_resolves_height_fraction(
    monkeypatch,
    sample_project,
    transform,
    expected_flip_horiz,
    expected_flip_vert,
    expected_orientation,
) -> None:
    run_spec = _two_word_event_run_spec(sample_project)
    assert run_spec.presentation is not None
    text_spec = run_spec.presentation.base.text
    assert text_spec is not None
    text_spec = text_spec.model_copy(
        update={
            "color": "#12AB34",
            "position_unit": PresentationUnit.WINDOW_HEIGHT_FRACTION,
            "position_x": 0.1,
            "position_y": 0.02,
            "height_unit": PresentationUnit.WINDOW_HEIGHT_FRACTION,
        }
    )
    base_presentation = run_spec.presentation.base.model_copy(
        update={
            "transform": transform,
            "text": text_spec,
        }
    )
    run_spec.presentation = run_spec.presentation.model_copy(update={"base": base_presentation})
    run_spec.stimulus_sequence = [
        event.model_copy(update={"text_height_value": 0.05}) for event in run_spec.stimulus_sequence
    ]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            Path.cwd(),
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    stimuli = _text_stims(captures)
    assert [stimulus.text for stimulus in stimuli] == [
        event.text for event in run_spec.stimulus_sequence
    ]
    assert all(stimulus.flipHoriz is expected_flip_horiz for stimulus in stimuli)
    assert all(stimulus.flipVert is expected_flip_vert for stimulus in stimuli)
    assert all(stimulus.ori == expected_orientation for stimulus in stimuli)
    assert all(stimulus.font == "Arial" for stimulus in stimuli)
    assert all(stimulus.color == "#12AB34" for stimulus in stimuli)
    assert all(stimulus.height == 54 for stimulus in stimuli)
    assert all(stimulus.pos == (108, 22) for stimulus in stimuli)


def test_psychopy_engine_preloads_distinct_text_height_render_variants(
    monkeypatch,
    sample_project,
) -> None:
    run_spec = _two_word_event_run_spec(sample_project)
    first_event = run_spec.stimulus_sequence[0]
    run_spec.stimulus_sequence = [
        first_event.model_copy(update={"sequence_index": 0, "text_height_value": 1.0}),
        first_event.model_copy(
            update={
                "sequence_index": 1,
                "on_start_frame": 1,
                "text_height_value": 2.0,
            }
        ),
    ]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            Path.cwd(),
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    stimuli = _text_stims(captures)
    assert len(stimuli) == 2
    assert [stimulus.height for stimulus in stimuli] == [
        visual_angle_width_px(
            degrees=value,
            viewing_distance_cm=run_spec.display.viewing_distance_cm,
            screen_width_cm=run_spec.display.screen_width_cm,
            screen_width_px=run_spec.display.screen_width_px,
        )
        for value in (1.0, 2.0)
    ]
    assert [stimulus.draw_count for stimulus in stimuli] == [2, 2]


def test_psychopy_engine_prioritizes_legacy_width_fraction_for_word_height(
    monkeypatch,
    sample_project,
) -> None:
    run_spec = _two_word_event_run_spec(sample_project)
    assert run_spec.presentation is not None
    text_spec = run_spec.presentation.base.text
    assert text_spec is not None
    text_spec = text_spec.model_copy(update={"legacy_stimulus_width_fraction": 0.25})
    run_spec.presentation = run_spec.presentation.model_copy(
        update={"base": run_spec.presentation.base.model_copy(update={"text": text_spec})}
    )
    run_spec.stimulus_sequence = [
        run_spec.stimulus_sequence[0].model_copy(
            update={"on_frames": 1, "off_frames": 0, "text_height_value": 99.0}
        )
    ]
    run_spec.display.total_frames = 1
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            Path.cwd(),
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    stimulus_width_px = visual_angle_width_px(
        degrees=run_spec.display.stimulus_width_degrees,
        viewing_distance_cm=run_spec.display.viewing_distance_cm,
        screen_width_cm=run_spec.display.screen_width_cm,
        screen_width_px=run_spec.display.screen_width_px,
    )
    assert _text_stims(captures)[0].height == max(1, round(stimulus_width_px * 0.25))


def test_psychopy_engine_resolves_text_degrees_for_height_and_signed_position(
    monkeypatch,
    sample_project,
) -> None:
    run_spec = _two_word_event_run_spec(sample_project)
    assert run_spec.presentation is not None
    text_spec = run_spec.presentation.base.text
    assert text_spec is not None
    text_spec = text_spec.model_copy(
        update={
            "position_unit": PresentationUnit.DEGREES,
            "position_x": 1.0,
            "position_y": -2.0,
            "height_unit": PresentationUnit.DEGREES,
        }
    )
    run_spec.presentation = run_spec.presentation.model_copy(
        update={"base": run_spec.presentation.base.model_copy(update={"text": text_spec})}
    )
    run_spec.stimulus_sequence = [
        run_spec.stimulus_sequence[0].model_copy(
            update={"on_frames": 1, "off_frames": 0, "text_height_value": 1.5}
        )
    ]
    run_spec.display.total_frames = 1
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            Path.cwd(),
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    stimulus = _text_stims(captures)[0]

    def convert(degrees: float) -> int:
        return visual_angle_width_px(
            degrees=degrees,
            viewing_distance_cm=run_spec.display.viewing_distance_cm,
            screen_width_cm=run_spec.display.screen_width_cm,
            screen_width_px=run_spec.display.screen_width_px,
        )

    assert stimulus.height == convert(1.5)
    assert stimulus.pos == (convert(1.0), -convert(2.0))


def test_release_stimuli_discards_texture_ids_and_clears_mapping() -> None:
    class _Stimulus:
        def __init__(self) -> None:
            self._texID = object()
            self._maskID = object()
            self._pixBuffID = object()
            self.clear_textures_count = 0

        def clearTextures(self) -> None:
            self.clear_textures_count += 1

    stimulus = _Stimulus()
    stimuli = {"stimulus": stimulus}

    release_stimuli(stimuli)

    assert stimuli == {}
    assert stimulus.clear_textures_count == 1
    assert not hasattr(stimulus, "_texID")
    assert not hasattr(stimulus, "_maskID")
    assert not hasattr(stimulus, "_pixBuffID")


def test_release_stimuli_suppresses_texture_cleanup_errors(caplog) -> None:
    class _Stimulus:
        def __init__(self) -> None:
            self._texID = object()
            self._maskID = object()
            self._pixBuffID = object()

        def clearTextures(self) -> None:
            raise OSError("OpenGL texture cleanup failed")

    stimulus = _Stimulus()
    stimuli = {"stimulus": stimulus}

    release_stimuli(stimuli)

    assert stimuli == {}
    assert not hasattr(stimulus, "_texID")
    assert not hasattr(stimulus, "_maskID")
    assert not hasattr(stimulus, "_pixBuffID")
    assert "Ignored 1 PsychoPy stimulus texture cleanup error" in caplog.text


def test_psychopy_engine_uses_same_display_size_for_different_square_resolutions(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec.display.stimulus_width_degrees = 8.0
    run_spec.display.viewing_distance_cm = 80.0
    run_spec.display.screen_width_cm = 53.0
    run_spec.display.screen_width_px = 1920
    run_spec.display.use_current_screen_resolution = False
    run_spec = run_spec.model_copy(update={"presentation": None})
    base_dir = sample_project_root / "stimuli" / "original-images" / "base-set"
    high_res_path = base_dir / "square-1024.png"
    low_res_path = base_dir / "square-512.png"
    Image.new("RGB", (1024, 1024), color=(20, 40, 80)).save(high_res_path)
    Image.new("RGB", (512, 512), color=(80, 40, 20)).save(low_res_path)
    run_spec.stimulus_sequence[0] = run_spec.stimulus_sequence[0].model_copy(
        update={"image_path": "stimuli/original-images/base-set/square-1024.png"}
    )
    run_spec.stimulus_sequence[1] = run_spec.stimulus_sequence[1].model_copy(
        update={"image_path": "stimuli/original-images/base-set/square-512.png"}
    )
    run_spec.stimulus_sequence = run_spec.stimulus_sequence[:2]
    run_spec.display.total_frames = 2
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "fullscreen": False,
                "timing_warmup_frames": 0,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    expected_width = visual_angle_width_px(
        degrees=8.0,
        viewing_distance_cm=80.0,
        screen_width_cm=53.0,
        screen_width_px=1920,
    )
    assert [stim.size for stim in _image_stims(captures)] == [
        (expected_width, expected_width),
        (expected_width, expected_width),
    ]


@pytest.mark.parametrize(
    ("mode", "height_degrees", "expected_height_from_width"),
    [
        (ImageGeometryMode.EXACT_BOX, 6.0, False),
        (ImageGeometryMode.CONTAIN, 6.0, True),
        (ImageGeometryMode.NATURAL_ASPECT, None, True),
    ],
)
def test_psychopy_engine_resolves_native_image_geometry_modes(
    monkeypatch,
    sample_project,
    sample_project_root,
    mode,
    height_degrees,
    expected_height_from_width,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.display.viewing_distance_cm = 80.0
    run_spec.display.screen_width_cm = 53.0
    run_spec.display.screen_width_px = 1920
    run_spec.display.use_current_screen_resolution = False
    wide_image_path = sample_project_root / "stimuli" / "original-images" / "base-set" / "wide.png"
    wide_image_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 100), color=(20, 40, 80)).save(wide_image_path)
    run_spec.stimulus_sequence = [
        run_spec.stimulus_sequence[0].model_copy(
            update={
                "image_path": "stimuli/original-images/base-set/wide.png",
                "on_frames": 1,
                "off_frames": 0,
            }
        )
    ]
    run_spec.display.total_frames = 1
    assert run_spec.presentation is not None
    geometry = run_spec.presentation.base.image_geometry
    assert geometry is not None
    geometry = geometry.model_copy(
        update={
            "mode": mode,
            "width_degrees": 8.0,
            "height_degrees": height_degrees,
            "source_resolution": geometry.source_resolution.model_copy(
                update={"width_px": 200, "height_px": 100}
            ),
        }
    )
    run_spec.presentation = run_spec.presentation.model_copy(
        update={"base": run_spec.presentation.base.model_copy(update={"image_geometry": geometry})}
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    expected_width = visual_angle_width_px(
        degrees=8.0,
        viewing_distance_cm=80.0,
        screen_width_cm=53.0,
        screen_width_px=1920,
    )
    expected_height = (
        round(expected_width / 2)
        if expected_height_from_width
        else visual_angle_width_px(
            degrees=6.0,
            viewing_distance_cm=80.0,
            screen_width_cm=53.0,
            screen_width_px=1920,
        )
    )
    assert _image_stims(captures)[0].size == (expected_width, expected_height)


@pytest.mark.parametrize(("mode", "width", "height"), [
    (ImageGeometryMode.NATURAL_ASPECT, 5.0, None),
    (ImageGeometryMode.NATURAL_ASPECT, None, 3.5),
    (ImageGeometryMode.EXACT_BOX, 5.0, 3.5),
    (ImageGeometryMode.CONTAIN, 5.0, 3.5),
    (ImageGeometryMode.COVER, 5.0, 3.5),
])
def test_authored_image_axes_survive_save_compile_and_render_without_changing_timing(
    monkeypatch, sample_project, sample_project_root, mode, width, height,
):
    sample_project.settings.fixation_task.enabled = False
    sample_project.settings.fixation_task.accuracy_task_enabled = False
    sample_project.settings.presentation.pre_stream_fixation_seconds = 0
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 1
    for stimulus_set in sample_project.stimulus_sets:
        stimulus_set.resolution = ImageResolution(width_px=256, height_px=128)
        for path in (sample_project_root / stimulus_set.source_dir).glob("*.png"):
            Image.new("RGB", (256, 128), color=(20, 40, 80)).save(path)
    compile_options = {
        "refresh_hz": 60.0, "project_root": sample_project_root,
        "run_id": "image-axes", "random_seed": 42,
    }
    baseline = compile_run_spec(sample_project, **compile_options)
    geometry = ImageGeometrySettings(mode=mode, width_degrees=width, height_degrees=height)
    sample_project.settings.presentation.defaults.image_geometry = geometry
    source_bytes = {
        path: path.read_bytes() for path in (sample_project_root / "stimuli").rglob("*.png")
    }
    project_path = sample_project_root / "project.json"
    save_project_file(sample_project, project_path)
    restored = load_project_file(project_path)
    assert restored.settings.presentation.defaults.image_geometry == geometry
    run_spec = compile_run_spec(restored, **compile_options)
    assert run_spec.model_dump(exclude={"presentation"}) == baseline.model_dump(
        exclude={"presentation"},
    )
    for role in (run_spec.presentation.base, run_spec.presentation.oddball):
        assert role.image_geometry.mode == mode
        assert role.image_geometry.width_degrees == width
        assert role.image_geometry.height_degrees == height

    display = run_spec.display

    def pixels(degrees):
        return visual_angle_width_px(
            degrees=degrees, viewing_distance_cm=display.viewing_distance_cm,
            screen_width_cm=display.screen_width_cm, screen_width_px=display.screen_width_px,
        )

    if mode == ImageGeometryMode.NATURAL_ASPECT:
        if width is not None:
            expected_size = (pixels(width), round(pixels(width) / 2))
        else:
            expected_size = (round(pixels(height) * 2), pixels(height))
    elif mode == ImageGeometryMode.CONTAIN:
        scale = min(pixels(width) / 256, pixels(height) / 128)
        expected_size = (round(256 * scale), round(128 * scale))
    else:
        expected_size = (pixels(width), pixels(height))

    captures = {}
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, _build_fake_psychopy(captures, flip_times=[]))
    try:
        result = engine.run_condition(
            run_spec, sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()
    assert not result.aborted
    stimuli = _image_stims(captures)
    assert stimuli and all(stim.size == expected_size for stim in stimuli)
    assert {path: path.read_bytes() for path in source_bytes} == source_bytes


def test_psychopy_engine_rejects_compiled_source_resolution_drift(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    source_path = sample_project_root / "stimuli" / "original-images" / "base-set" / "wide.png"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (200, 100), color=(20, 40, 80)).save(source_path)
    run_spec.stimulus_sequence = [
        run_spec.stimulus_sequence[0].model_copy(
            update={"image_path": "stimuli/original-images/base-set/wide.png"}
        )
    ]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        with pytest.raises(
            ValueError,
            match="decoded as 200x100, but its compiled source resolution is 256x256",
        ):
            engine.run_condition(
                run_spec,
                sample_project_root,
                runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
                trigger_backend=_RecordingTriggerBackend(),
            )
    finally:
        engine.close_session()


@pytest.mark.parametrize("frozen", [False, True])
def test_psychopy_engine_cover_crops_centrally_in_memory_and_preserves_alpha(
    frozen, monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    if frozen:
        run_spec.display.image_sampling = None
    source_path = sample_project_root / "stimuli" / "original-images" / "base-set" / "rgba.png"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source = np.zeros((100, 200, 4), dtype=np.uint8)
    source[:, :, 0] = np.arange(200, dtype=np.uint8)
    source[:, :, 1] = np.arange(100, dtype=np.uint8)[:, np.newaxis]
    source[:, :, 3] = 127
    Image.fromarray(source).save(source_path)
    files_before = sorted(path.name for path in source_path.parent.iterdir())
    run_spec.stimulus_sequence = [
        run_spec.stimulus_sequence[0].model_copy(
            update={
                "image_path": "stimuli/original-images/base-set/rgba.png",
                "on_frames": 1,
                "off_frames": 0,
            }
        )
    ]
    run_spec.display.total_frames = 1
    assert run_spec.presentation is not None
    geometry = run_spec.presentation.base.image_geometry
    assert geometry is not None
    geometry = geometry.model_copy(
        update={
            "mode": ImageGeometryMode.COVER,
            "width_degrees": 6.0,
            "height_degrees": 6.0,
            "source_resolution": geometry.source_resolution.model_copy(
                update={"width_px": 200, "height_px": 100}
            ),
        }
    )
    run_spec.presentation = run_spec.presentation.model_copy(
        update={"base": run_spec.presentation.base.model_copy(update={"image_geometry": geometry})}
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    rendered_source = _image_stims(captures)[0].image
    assert isinstance(rendered_source, Image.Image)
    assert rendered_source.mode == "RGBA"
    expected = Image.fromarray(source).crop((50, 0, 150, 100))
    if not frozen:
        expected = expected.resize((310, 310), Image.Resampling.LANCZOS)
    assert rendered_source.size == expected.size
    assert rendered_source.tobytes() == expected.tobytes()
    assert sorted(path.name for path in source_path.parent.iterdir()) == files_before


def test_psychopy_engine_emits_compiled_triggers_on_presentation_flip(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec.trigger_events = [
        TriggerEvent(frame_index=0, code=1, label="condition_start"),
        TriggerEvent(frame_index=1, code=55, label="oddball_onset"),
    ]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[0.1, 0.2])
    trigger_backend = _RecordingTriggerBackend()
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=trigger_backend,
        )
    finally:
        engine.close_session()

    assert trigger_backend.records == [
        {"code": 1, "frame_index": 0, "label": "condition_start", "time_s": 0.1},
        {"code": 55, "frame_index": 1, "label": "oddball_onset", "time_s": 0.2},
    ]
    call_on_flip_events = [event for event in _events(captures) if event[0] == "callOnFlip"]
    assert len(call_on_flip_events) == 2


def test_egi_din_exports_compiled_markers_from_the_presentation_flips(
    monkeypatch, sample_project, sample_project_root, tmp_path,
) -> None:
    _assert_parallel_markers_on_flips(
        monkeypatch, sample_project, sample_project_root, tmp_path / "egi-transfer", "egi-din",
        {"recording_backend": "egi_din", "egi_parallel_address": 0xDC00, "egi_pulse_width_ms": 1},
    )


def test_ant_mylab_ttl_exports_compiled_markers_from_the_presentation_flips(
    monkeypatch, sample_project, sample_project_root, tmp_path,
) -> None:
    _assert_parallel_markers_on_flips(
        monkeypatch, sample_project, sample_project_root, tmp_path / "ant-transfer", "ant-mylab",
        {"recording_backend": "ant_mylab_ttl", "ant_parallel_address": 0xDC00,
         "ant_pulse_width_ms": 6, "ant_sampling_rate_hz": 512},
    )


def _assert_parallel_markers_on_flips(
    monkeypatch, sample_project, sample_project_root, output, run_id, options,
) -> None:
    sample_project.settings.fixation_task.enabled = False
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 2
    run_spec = compile_run_spec(
        sample_project, project_root=sample_project_root, refresh_hz=60.0, run_id=run_id,
    )
    captures: dict[str, Any] = {}
    writes: list[int] = []
    rising_edges: list[dict[str, int | float]] = []

    def wire_write(address: int, code: int) -> None:
        assert address == 0xDC00
        if code:
            assert writes[-1] == 0
            rising_edges.append({"code": code, "time_s": captures["window"].last_flip_time})
        writes.append(code)

    driver = SimpleNamespace(connect=lambda: None, write=wire_write, close=lambda: None)
    monkeypatch.setattr(parallel_backend, "_InpOutDriver", lambda: driver)
    # Give the production reset worker wall-clock time between synthetic display flips.
    original_flip = _FakeWindow.flip

    def paced_flip(window):
        time.sleep(0.002)
        return original_flip(window)

    monkeypatch.setattr(_FakeWindow, "flip", paced_flip)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, _build_fake_psychopy(captures, flip_times=[]))
    monkeypatch.setattr(engine, "show_transition_screen", lambda **_kwargs: False)
    monkeypatch.setattr(engine, "show_completion_screen", lambda **_kwargs: None)
    summary = RuntimeWorker(engine).execute(
        sample_project_root, run_spec, output, participant_number="001",
        runtime_options={**options, "timing_warmup_frames": 0},
    )
    assert not summary.aborted
    assert [event.label for event in run_spec.trigger_events] == [
        "condition_start", "oddball_onset", "oddball_onset",
    ]
    codes = [event.code for event in run_spec.trigger_events]
    assert codes[0] != codes[1] == codes[2]
    assert writes[-1] == 0
    assert [edge["code"] for edge in rising_edges] == codes
    with (output / "trigger_log.csv").open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert [(int(row["frame_index"]), int(row["code"]), row["label"]) for row in rows] == [
        (event.frame_index, event.code, event.label) for event in run_spec.trigger_events
    ]
    assert all(
        row["backend_name"] == options["recording_backend"] and row["status"] == "sent"
        for row in rows
    )
    first_edge = rising_edges[0]["time_s"]
    first_frame = run_spec.trigger_events[0].frame_index
    assert [edge["time_s"] - first_edge for edge in rising_edges] == pytest.approx([
        (event.frame_index - first_frame) / 60 for event in run_spec.trigger_events
    ])
    (output / "mock_wire_edges.json").write_text(json.dumps(rising_edges), encoding="utf-8")


@pytest.mark.parametrize("transport", ["serial", "unicorn_udp"])
def test_psychopy_engine_preserves_marker_frames_and_clock_for_external_transports(
    monkeypatch, sample_project, sample_project_root, transport,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec.trigger_events = [
        TriggerEvent(frame_index=0, code=1, label="condition_start"),
        TriggerEvent(frame_index=1, code=55, label="oddball_onset"),
    ]
    submissions: list[bytes] = []

    def submit(payload: bytes, *_args) -> int:
        submissions.append(payload)
        return len(payload)

    adapter: TriggerBackend
    if transport == "serial":
        serial_module = SimpleNamespace(
            EIGHTBITS=8, PARITY_NONE="N", STOPBITS_ONE=1,
            Serial=lambda **_kwargs: SimpleNamespace(write=submit, close=lambda: None),
        )
        adapter = SerialBackend(serial_module=serial_module)
    else:
        fake_socket = SimpleNamespace(
            setblocking=lambda _flag: None, sendto=submit, close=lambda: None,
        )
        adapter = UnicornUDPBackend(socket_factory=lambda *_args: fake_socket)
    backend = LoggedTriggerBackend(adapter, backend_name=transport)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[0.1, 0.2, 0.3, 0.4, 0.5])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)
    backend.connect()
    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"timing_warmup_frames": 2},
            trigger_backend=backend,
        )
    finally:
        backend.close()
        engine.close_session()

    assert submissions == ([b"\x01", b"7"] if transport == "serial" else [b"1", b"55"])
    assert [record.code for record in backend.records] == [1, 55]
    assert [record.frame_index for record in backend.records] == [0, 1]
    assert [record.time_s for record in backend.records] == pytest.approx([0.1, 0.2])
    assert [record.backend_name for record in backend.records] == [transport, transport]
    assert [record.status for record in backend.records] == ["sent", "sent"]


@pytest.mark.parametrize("selected", ["serial", "biosemi_active_three"])
@pytest.mark.parametrize("codes", [
    (1, 55), (55, 55), (128, 255), (255, 1),
    (1, 2), (4, 8), (16, 32), (64, 128),
])
def test_biosemi_selected_port_submits_exact_codes_on_flip_despite_legacy_disabled_flag(
    monkeypatch, sample_project, sample_project_root, selected, codes,
) -> None:
    """Pin real adapter bytes at the flip boundary, without opening real hardware."""

    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec.trigger_events = [
        TriggerEvent(frame_index=0, code=codes[0], label="condition_start"),
        TriggerEvent(
            frame_index=1, code=codes[1],
            label="oddball_onset" if codes[1] == 55 else "validation_marker",
        ),
    ]
    submissions: list[bytes] = []
    opens: list[dict[str, object]] = []
    closed: list[bool] = []

    def submit(payload: bytes) -> int:
        submissions.append(payload)
        return len(payload)

    def open_port(**parameters):
        opens.append(parameters)
        return SimpleNamespace(write=submit, close=lambda: closed.append(True))

    serial_module = SimpleNamespace(
        EIGHTBITS=8, PARITY_NONE="N", STOPBITS_ONE=1, Serial=open_port,
    )
    monkeypatch.setattr(
        "fpvs_studio.triggers.serial_backend._load_serial_module", lambda: serial_module,
    )
    options = {
        "recording_backend": selected,
        "serial_enabled": False,  # Legacy project flag must not suppress a normal recording.
        "serial_port": "COM193",
        "serial_baudrate": 115200,
        "timing_warmup_frames": 2,
    }
    backend, warnings = build_trigger_backend(options)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[0.1, 0.2, 0.3, 0.4, 0.5])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)
    backend.connect()
    backend.reset()
    assert submissions == []
    try:
        engine.run_condition(
            run_spec, sample_project_root, runtime_options=options, trigger_backend=backend,
        )
    finally:
        backend.reset()
        backend.close()
        engine.close_session()

    assert warnings == []
    assert opens == [{
        "port": "COM193", "baudrate": 115200, "bytesize": 8, "parity": "N",
        "stopbits": 1, "timeout": 0, "write_timeout": 0,
        "rtscts": False, "dsrdtr": False, "xonxoff": False,
    }]
    assert closed == [True]
    assert submissions == [bytes([code]) for code in codes]
    assert [record.code for record in backend.records] == list(codes)
    assert [record.status for record in backend.records] == ["sent", "sent"]
    assert [record.frame_index for record in backend.records] == [0, 1]
    assert [record.time_s for record in backend.records] == pytest.approx([0.1, 0.2])
    assert len([event for event in _events(captures) if event[0] == "callOnFlip"]) == 2


@pytest.mark.parametrize("mode", ["experiment_test_mode", "pilot_mode"])
def test_psychopy_engine_rejects_external_output_in_explicit_no_output_modes(
    sample_project, sample_project_root, mode,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    engine = PsychoPyEngine()
    # The guard must reject before opening a socket or a PsychoPy window.
    with pytest.raises(ValueError, match="require a log-only backend"):
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={mode: True},
            trigger_backend=UnicornUDPBackend(),
        )


@pytest.mark.parametrize("mode", ["experiment_test_mode", "pilot_mode"])
@pytest.mark.parametrize("invalid_flag", [None, 0, 1, "true", "false"])
def test_psychopy_engine_does_not_treat_nonboolean_flags_as_test_permission(
    sample_project, sample_project_root, mode, invalid_flag,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    engine = PsychoPyEngine()
    with pytest.raises(ValueError, match="requires an external marker backend"):
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={mode: invalid_flag},
            trigger_backend=_RecordingTriggerBackend(),
        )


@pytest.mark.parametrize(
    ("last_frame_is_blank", "expected_image_draw_count"),
    [(False, 3), (True, 2)],
)
def test_psychopy_engine_terminal_offset_closes_continuous_and_blank_final_frames(
    monkeypatch,
    sample_project,
    sample_project_root,
    last_frame_is_blank,
    expected_image_draw_count,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.stimulus_sequence = [
        run_spec.stimulus_sequence[0].model_copy(
            update={
                "on_start_frame": 0,
                "on_frames": 1 if last_frame_is_blank else 2,
                "off_frames": 1 if last_frame_is_blank else 0,
            }
        )
    ]
    run_spec.display.total_frames = 2
    run_spec.trigger_events = [TriggerEvent(frame_index=0, code=1, label="condition_start")]
    interval_s = 1.0 / run_spec.display.refresh_hz
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[interval_s, interval_s * 2, interval_s * 3],
    )
    trigger_backend = _RecordingTriggerBackend()
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=trigger_backend,
        )
    finally:
        engine.close_session()

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window._flip_index == 3
    assert window.recordFrameIntervals is False
    assert window.frameIntervals == []
    assert summary.completed_frames == 2
    assert [record.frame_index for record in summary.frame_intervals] == [0, 1]
    assert [record.interval_s for record in summary.frame_intervals] == pytest.approx(
        [interval_s, interval_s]
    )
    assert summary.playback_cadence is not None
    assert summary.playback_cadence.status == "measured"
    assert summary.playback_cadence.observed_duration_s == pytest.approx(2 * interval_s)
    assert _image_stims(captures)[0].draw_count == expected_image_draw_count
    assert [record["frame_index"] for record in trigger_backend.records] == [0]
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.frame_interval_recording is True
    assert summary.runtime_metadata.condition_cache_gpu_synchronized is True
    assert summary.runtime_metadata.condition_cache_cleanup_succeeded is True
    assert summary.runtime_metadata.condition_cache_unique_variant_count == 1


@pytest.mark.parametrize(
    ("missing_flips", "interval_count"), [({0, 1, 2}, 2), ({2}, 1)],
)
def test_psychopy_engine_cadence_requires_native_flip_timestamps(
    monkeypatch, sample_project, sample_project_root, missing_flips, interval_count,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    fake_psychopy = _build_fake_psychopy({}, flip_times=[], flip_return_none_indices=missing_flips)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.completed_frames == 2
    assert len(summary.frame_intervals) == interval_count
    assert summary.playback_cadence is not None
    assert summary.playback_cadence.status == "incomplete_flip_timing"
    assert summary.playback_cadence.observed_duration_s is None


def test_psychopy_engine_terminal_offset_captures_final_frame_response(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.fixation = run_spec.fixation.model_copy(
        update={"response_key": "space", "response_keys": ["space"]}
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[0.1, 0.2, 0.3],
        key_batches=[[], [], [SimpleNamespace(name="space", rt=0.25)]],
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert len(summary.response_log) == 1
    assert summary.response_log[0].frame_index == 1
    assert summary.response_log[0].time_s == pytest.approx(0.25)


def test_psychopy_engine_keeps_trigger_flip_callback_exclusive_and_records_fixation_onset(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.fixation_events = [FixationEvent(event_index=0, start_frame=1, duration_frames=1)]
    run_spec.trigger_events = [TriggerEvent(frame_index=1, code=55, label="oddball_onset")]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[0.1, 0.2, 0.3],
    )
    trigger_backend = _RecordingTriggerBackend()
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=trigger_backend,
        )
    finally:
        engine.close_session()

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window.callback_names == ["_emit_trigger"]
    assert trigger_backend.records[0]["frame_index"] == 1
    assert trigger_backend.records[0]["time_s"] == pytest.approx(0.2)
    assert len(summary.fixation_target_onsets) == 1
    assert summary.fixation_target_onsets[0].event_index == 0
    assert summary.fixation_target_onsets[0].frame_index == 1
    assert summary.fixation_target_onsets[0].time_s == pytest.approx(0.2)
    shape_stims = captures["shape_stims"]
    assert isinstance(shape_stims, list)
    assert [stim.lineColor for stim in shape_stims] == [
        run_spec.fixation.default_color,
        run_spec.fixation.target_color,
    ]
    assert [stim.draw_count for stim in shape_stims] == [3, 2]


def test_psychopy_engine_converts_flip_time_into_keyboard_clock_time_base() -> None:
    engine = PsychoPyEngine()
    engine._psychopy_logging = SimpleNamespace(
        defaultClock=SimpleNamespace(getLastResetTime=lambda: 100.0)
    )
    keyboard_clock = SimpleNamespace(getLastResetTime=lambda: 99.25)

    assert engine._keyboard_flip_time_offset(keyboard_clock) == pytest.approx(0.75)


def test_psychopy_engine_does_not_invent_fixation_onset_when_clock_conversion_is_missing(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.fixation_events = [FixationEvent(event_index=0, start_frame=1, duration_frames=1)]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[0.1, 0.2, 0.3])
    fake_psychopy.logging = None
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.fixation_target_onsets == []


def test_psychopy_engine_event_keyboard_backend_forces_frame_timestamp_fallback(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.fixation = run_spec.fixation.model_copy(
        update={"response_key": "space", "response_keys": ["space"]}
    )
    run_spec.fixation_events = [FixationEvent(event_index=0, start_frame=1, duration_frames=1)]
    key = SimpleNamespace(name="space", rt=0.2)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[0.1, 0.2, 0.3],
        key_batches=[[], [key], []],
        keyboard_backend="event",
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.fixation_target_onsets == []
    assert len(summary.response_log) == 1
    assert summary.response_log[0].time_s is None


def test_psychopy_engine_trigger_timestamps_exclude_warmup_period(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec.trigger_events = [
        TriggerEvent(frame_index=0, code=1, label="condition_start"),
        TriggerEvent(frame_index=1, code=55, label="oddball_onset"),
    ]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[0.1, 0.2, 0.3, 0.4, 0.5],
    )
    trigger_backend = _RecordingTriggerBackend()
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "timing_warmup_frames": 3,
                "strict_timing": False,
            },
            trigger_backend=trigger_backend,
        )
    finally:
        engine.close_session()

    assert [
        {key: value for key, value in record.items() if key != "time_s"}
        for record in trigger_backend.records
    ] == [
        {"code": 1, "frame_index": 0, "label": "condition_start"},
        {"code": 55, "frame_index": 1, "label": "oddball_onset"},
    ]
    assert trigger_backend.records[0]["time_s"] == pytest.approx(0.1)
    assert trigger_backend.records[1]["time_s"] == pytest.approx(0.2)


def test_psychopy_engine_omits_mixed_clock_domain_warmup_intervals(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
        flip_return_none_indices={1},
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)
    evaluate_timing_qc = engine._evaluate_timing_qc
    captured_warmup_intervals: list[float] = []

    def _capture_timing_qc(**kwargs):
        captured_warmup_intervals.extend(kwargs["warmup_intervals"])
        return evaluate_timing_qc(**kwargs)

    monkeypatch.setattr(engine, "_evaluate_timing_qc", _capture_timing_qc)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True, "timing_warmup_frames": 3, "strict_timing": False,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert captured_warmup_intervals == []


@pytest.mark.parametrize("show_cross,mark_fixation", [(True, False), (False, False), (True, True)])
def test_psychopy_engine_uses_final_warmup_frames_for_fixation_lead_in(
    monkeypatch,
    sample_project,
    sample_project_root,
    show_cross,
    mark_fixation,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec = run_spec.model_copy(update={"pre_stream_fixation_frames": 2})
    run_spec.fixation.show_cross = show_cross
    run_spec.trigger_events = [
        TriggerEvent(frame_index=0, code=1, label="condition_start"),
        TriggerEvent(frame_index=1, code=55, label="oddball_onset"),
    ]
    if mark_fixation:
        run_spec.trigger_events.insert(
            0, TriggerEvent(frame_index=-2, code=101, label="fixation_lead_in"),
        )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
    )
    trigger_backend = _RecordingTriggerBackend()
    send_trigger = trigger_backend.send_trigger
    flip_indices = []

    def record_flip(code, **kwargs):
        flip_indices.append(captures["window"]._flip_index - 1)
        send_trigger(code, **kwargs)

    monkeypatch.setattr(trigger_backend, "send_trigger", record_flip)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True, "timing_warmup_frames": 4, "strict_timing": False,
            },
            trigger_backend=trigger_backend,
        )
    finally:
        engine.close_session()

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window._flip_index == 7
    shape_stims = captures["shape_stims"]
    assert isinstance(shape_stims, list)
    assert len(shape_stims) == (2 if show_cross else 0)
    assert [stim.draw_count for stim in shape_stims] == ([6, 1] if show_cross else [])
    assert summary.completed_frames == 2
    assert flip_indices == ([2, 4, 5] if mark_fixation else [4, 5])
    assert [record["frame_index"] for record in trigger_backend.records] == (
        [-2, 0, 1] if mark_fixation else [0, 1]
    )
    if mark_fixation:
        assert trigger_backend.records[0] == {
            "code": 101, "frame_index": -2, "label": "fixation_lead_in", "time_s": None,
        }
    assert trigger_backend.records[-2]["time_s"] == pytest.approx(0.1)
    assert trigger_backend.records[-1]["time_s"] == pytest.approx(0.2)


def test_two_second_lead_in_uses_final_half_of_explicit_warmup_at_sixty_hz(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec = run_spec.model_copy(update={"pre_stream_fixation_frames": 120})
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True, "timing_warmup_frames": 240, "strict_timing": False,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window._flip_index == 240 + run_spec.display.total_frames + 1
    shape_stims = captures["shape_stims"]
    assert isinstance(shape_stims, list)
    assert [stim.draw_count for stim in shape_stims] == [
        120 + run_spec.display.total_frames + 2,
        1,
    ]
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.timing_qc_warmup_frames == 240


def test_psychopy_engine_reports_long_lead_in_as_actual_pre_stream_qc_frames(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec.display.refresh_hz = 240.0
    run_spec = run_spec.model_copy(update={"pre_stream_fixation_frames": 480})
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True, "timing_warmup_frames": 240, "strict_timing": False,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.timing_qc_warmup_frames == 480
    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window._flip_index == 483


def test_psychopy_engine_blank_warmup_escape_aborts_before_stream_and_triggers(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec = run_spec.model_copy(update={"pre_stream_fixation_frames": 2})
    run_spec.trigger_events = [
        TriggerEvent(frame_index=0, code=1, label="condition_start"),
    ]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[0.1],
        key_batches=[[SimpleNamespace(name="escape")]],
    )
    trigger_backend = _RecordingTriggerBackend()
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True, "timing_warmup_frames": 4, "strict_timing": False,
            },
            trigger_backend=trigger_backend,
        )
    finally:
        engine.close_session()

    assert summary.aborted is True
    assert summary.abort_reason == "Escape pressed before condition playback."
    assert summary.completed_frames == 0
    assert trigger_backend.records == []
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.timing_qc_warmup_frames == 1
    shape_stims = captures["shape_stims"]
    assert isinstance(shape_stims, list)
    assert [stim.draw_count for stim in shape_stims] == [1, 1]


def test_psychopy_engine_uses_compiled_trigger_events_not_stimulus_roles(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    run_spec.stimulus_sequence[1] = run_spec.stimulus_sequence[1].model_copy(
        update={"role": "oddball"}
    )
    run_spec.trigger_events = [TriggerEvent(frame_index=0, code=1, label="condition_start")]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[0.1, 0.2])
    trigger_backend = _RecordingTriggerBackend()
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=trigger_backend,
        )
    finally:
        engine.close_session()

    assert trigger_backend.records == [
        {"code": 1, "frame_index": 0, "label": "condition_start", "time_s": 0.1}
    ]


def test_psychopy_engine_releases_condition_stimuli_after_timing_violation(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    expected_interval_s = 1.0 / run_spec.display.refresh_hz
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[expected_interval_s, expected_interval_s + 0.05],
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "strict_timing": True,
                "timing_warmup_frames": 0,
                "timing_miss_threshold_multiplier": 1.5,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.aborted is False
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.timing_qc_strict_violation is True
    assert [stim.clear_textures_count for stim in _image_stims(captures)] == [1, 1]


def test_psychopy_engine_releases_condition_stimuli_after_playback_error(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=False)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[], raise_on_flip_index=0)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        with pytest.raises(RuntimeError, match="flip failed"):
            engine.run_condition(
                run_spec,
                sample_project_root,
                runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
                trigger_backend=_RecordingTriggerBackend(),
            )
    finally:
        engine.close_session()

    assert [stim.clear_textures_count for stim in _image_stims(captures)] == [1, 1]
    assert engine._active_run_clock is None


def test_psychopy_engine_invalidates_session_after_flip_failure_with_queued_trigger(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.trigger_events = [TriggerEvent(frame_index=0, code=1, label="condition_start")]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[], raise_on_flip_index=0)
    trigger_backend = _RecordingTriggerBackend()
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    with pytest.raises(RuntimeError, match="flip failed"):
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=trigger_backend,
        )

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window.closed is True
    assert window._call_on_flip == []
    assert trigger_backend.records == []
    assert engine._window is None


def test_psychopy_engine_rejects_multiple_trigger_bytes_on_one_flip_before_frame_zero(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.trigger_events = [
        TriggerEvent(frame_index=0, code=1, label="condition_start"),
        TriggerEvent(frame_index=0, code=55, label="oddball_onset"),
    ]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    trigger_backend = _RecordingTriggerBackend()
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    with pytest.raises(ValueError, match="at most one trigger marker"):
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=trigger_backend,
        )

    assert [event for event in _events(captures) if event[0] == "flip"] == []
    assert trigger_backend.records == []


def test_psychopy_engine_invalidates_session_after_trigger_callback_failure(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    class _FailingTriggerBackend(_RecordingTriggerBackend):
        def send_trigger(self, *args, **kwargs) -> None:
            raise RuntimeError("trigger write failed")

    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    run_spec.trigger_events = [TriggerEvent(frame_index=0, code=1, label="condition_start")]
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[0.1])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    with pytest.raises(RuntimeError, match="trigger write failed"):
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_FailingTriggerBackend(),
        )

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert window.closed is True
    assert len([event for event in _events(captures) if event[0] == "flip"]) == 1
    assert engine._window is None


def test_psychopy_engine_closes_session_when_cleanup_barrier_fails(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[0.1, 0.2, 0.3])
    sync_count = 0

    def _sync() -> None:
        nonlocal sync_count
        sync_count += 1
        if sync_count == 2:
            raise OSError("cleanup barrier failed")

    monkeypatch.setattr("fpvs_studio.engines.psychopy_stimuli.synchronize_gpu", _sync)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    with pytest.raises(ConditionResourceCleanupError) as error_info:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )

    window = captures["window"]
    assert isinstance(window, _FakeWindow)
    assert sync_count == 2
    assert [failure.operation for failure in error_info.value.report.failures] == [
        "synchronize_cleanup"
    ]
    assert window.closed is True
    assert engine._window is None


def test_psychopy_engine_does_not_reuse_stimuli_between_condition_runs(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=[])
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.open_session(runtime_options={})
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
        first_condition_stim = _image_stims(captures)[0]
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
            trigger_backend=_RecordingTriggerBackend(),
        )
        second_condition_stim = _image_stims(captures)[1]
    finally:
        engine.close_session()

    assert first_condition_stim is not second_condition_stim
    assert first_condition_stim.clear_textures_count == 1
    assert second_condition_stim.clear_textures_count == 1
    assert not hasattr(engine, "_image_stim_cache")


def test_psychopy_engine_strict_timing_keeps_stable_intervals_running(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    warmup_frames = 4
    expected_interval_s = 1.0 / run_spec.display.refresh_hz
    flip_times = _build_flip_times(
        total_flips=warmup_frames + run_spec.display.total_frames,
        interval_s=expected_interval_s,
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=flip_times)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "fullscreen": True,
                "strict_timing": True,
                "strict_timing_warmup": True,
                "timing_warmup_frames": warmup_frames,
                "timing_miss_threshold_multiplier": 1.5,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.aborted is False
    assert summary.abort_reason is None
    assert summary.completed_frames == run_spec.display.total_frames
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.timing_qc_strict_abort is False
    assert summary.runtime_metadata.timing_qc_strict_violation is False
    assert summary.runtime_metadata.timing_qc_first_bad_frame_index is None


def test_psychopy_engine_strict_timing_tolerates_single_early_warmup_miss(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    warmup_frames = 40
    expected_interval_s = 1.0 / run_spec.display.refresh_hz
    flip_times = _build_flip_times(
        total_flips=warmup_frames + run_spec.display.total_frames,
        interval_s=expected_interval_s,
        long_interval_flip_indices={19},
        long_interval_s=0.03,
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=flip_times)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "fullscreen": True,
                "strict_timing": True,
                "strict_timing_warmup": True,
                "timing_warmup_frames": warmup_frames,
                "timing_miss_threshold_multiplier": 1.5,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.aborted is False
    assert summary.completed_frames == run_spec.display.total_frames
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.timing_qc_strict_abort is False
    assert summary.runtime_metadata.timing_qc_strict_violation is False
    assert summary.runtime_metadata.timing_qc_first_bad_phase == "warmup"
    assert summary.runtime_metadata.timing_qc_first_bad_frame_index == 18


def test_psychopy_engine_strict_timing_flags_post_settle_warmup_misses(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    warmup_frames = 60
    expected_interval_s = 1.0 / run_spec.display.refresh_hz
    flip_times = _build_flip_times(
        total_flips=warmup_frames + run_spec.display.total_frames,
        interval_s=expected_interval_s,
        long_interval_flip_indices={35, 38},
        long_interval_s=0.03,
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=flip_times)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "fullscreen": True,
                "strict_timing": True,
                "timing_warmup_frames": warmup_frames,
                "timing_miss_threshold_multiplier": 1.5,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.aborted is False
    assert summary.abort_reason is None
    assert summary.completed_frames == run_spec.display.total_frames
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.timing_qc_strict_abort is False
    assert summary.runtime_metadata.timing_qc_strict_violation is True
    assert summary.runtime_metadata.timing_qc_first_bad_phase == "warmup"
    assert summary.runtime_metadata.timing_qc_first_bad_frame_index == 34
    assert summary.runtime_metadata.timing_qc_strict_violation_reason is not None
    assert "Strict timing QC flagged playback during warmup" in (
        summary.runtime_metadata.timing_qc_strict_violation_reason
    )


def test_psychopy_engine_softened_warmup_does_not_abort_before_run_phase(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    warmup_frames = 60
    expected_interval_s = 1.0 / run_spec.display.refresh_hz
    flip_times = _build_flip_times(
        total_flips=warmup_frames + run_spec.display.total_frames,
        interval_s=expected_interval_s,
        long_interval_flip_indices={35, 38},
        long_interval_s=0.03,
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=flip_times)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "fullscreen": True,
                "strict_timing": True,
                "strict_timing_warmup": False,
                "timing_warmup_frames": warmup_frames,
                "timing_miss_threshold_multiplier": 1.5,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.aborted is False
    assert summary.abort_reason is None
    assert summary.completed_frames == run_spec.display.total_frames
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.timing_qc_strict_abort is False
    assert summary.runtime_metadata.timing_qc_strict_violation is False
    assert summary.runtime_metadata.timing_qc_first_bad_phase == "warmup"
    assert summary.runtime_metadata.timing_qc_first_bad_frame_index == 34


def test_psychopy_engine_strict_timing_flags_run_phase_miss_without_aborting(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    warmup_frames = 4
    expected_interval_s = 1.0 / run_spec.display.refresh_hz
    long_interval_flip_index = warmup_frames + 2
    flip_times = _build_flip_times(
        total_flips=warmup_frames + run_spec.display.total_frames,
        interval_s=expected_interval_s,
        long_interval_flip_indices={long_interval_flip_index},
        long_interval_s=0.05,
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=flip_times)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "fullscreen": True,
                "strict_timing": True,
                "strict_timing_warmup": False,
                "timing_warmup_frames": warmup_frames,
                "timing_miss_threshold_multiplier": 1.5,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.aborted is False
    assert summary.completed_frames == run_spec.display.total_frames
    assert summary.abort_reason is None
    assert summary.runtime_metadata is not None
    assert summary.runtime_metadata.timing_qc_strict_abort is False
    assert summary.runtime_metadata.timing_qc_strict_violation is True
    assert summary.runtime_metadata.timing_qc_first_bad_phase == "run"
    assert summary.runtime_metadata.timing_qc_first_bad_frame_index is not None
    assert summary.runtime_metadata.timing_qc_strict_violation_reason is not None
    assert "Strict timing QC flagged playback during run" in (
        summary.runtime_metadata.timing_qc_strict_violation_reason
    )


def test_psychopy_engine_logs_playback_timing_diagnostic(
    monkeypatch,
    caplog,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    warmup_frames = 0
    expected_interval_s = 1.0 / run_spec.display.refresh_hz
    flip_times = _build_flip_times(
        total_flips=run_spec.display.total_frames,
        interval_s=expected_interval_s,
        long_interval_flip_indices={2},
        long_interval_s=0.05,
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(captures, flip_times=flip_times)
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)
    caplog.set_level(logging.WARNING, logger="fpvs_studio.engines.psychopy_engine")

    try:
        summary = engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "fullscreen": False,
                "strict_timing": False,
                "timing_warmup_frames": warmup_frames,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    assert summary.aborted is False
    assert "PsychoPy timing diagnostic" in caplog.text
    assert "phase=playback" in caplog.text
    assert "long_interval_count=1" in caplog.text
    assert "max_long_interval_ms=50.00" in caplog.text


def test_psychopy_engine_uses_psychopy_warning_channel_for_timing_diagnostic(
    monkeypatch,
    sample_project,
    sample_project_root,
) -> None:
    run_spec = _tiny_run_spec(sample_project, sample_project_root)
    expected_interval_s = 1.0 / run_spec.display.refresh_hz
    flip_times = _build_flip_times(
        total_flips=run_spec.display.total_frames,
        interval_s=expected_interval_s,
        long_interval_flip_indices={2},
        long_interval_s=0.05,
    )
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=flip_times,
        record_psychopy_warnings=True,
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.run_condition(
            run_spec,
            sample_project_root,
            runtime_options={
                "experiment_test_mode": True,
                "fullscreen": False,
                "strict_timing": False,
                "timing_warmup_frames": 0,
            },
            trigger_backend=_RecordingTriggerBackend(),
        )
    finally:
        engine.close_session()

    events = captures["events"]
    assert any(
        event_name == "psychopy_warning"
        and "PsychoPy timing diagnostic" in str(message)
        and "phase=playback" in str(message)
        for event_name, message in events
    )


def test_psychopy_engine_disables_frame_interval_recording_for_text_screens(
    monkeypatch,
) -> None:
    captures: dict[str, object] = {}
    fake_psychopy = _build_fake_psychopy(
        captures,
        flip_times=[0.0, 0.04],
        record_psychopy_warnings=True,
    )
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake_psychopy)

    try:
        engine.open_session(runtime_options={"fullscreen": False})
        window = captures["window"]
        window.recordFrameIntervals = True
        engine._show_text_screen(
            heading="Instruction Screen",
            body=None,
            countdown_seconds=0.01,
            continue_key=None,
            continue_prompt=None,
        )
    finally:
        engine.close_session()

    events = captures["events"]
    assert not any(event_name == "psychopy_warning" for event_name, _message in events)
    assert window.recordFrameIntervals is True
    assert window.frameIntervals == []


class _DeletionContext:
    def __init__(self, object_space=None) -> None:
        self.object_space = object_space or SimpleNamespace(
            _doomed_textures=[], _doomed_buffers=[],
        )
        self.deleted: list[tuple[str, int]] = []

    def delete_texture(self, texture_id: int) -> None:
        self.deleted.append(("texture", texture_id))

    def delete_buffer(self, buffer_id: int) -> None:
        self.deleted.append(("buffer", buffer_id))


def _deletion_window(context: _DeletionContext) -> object:
    def switch_to() -> None:
        # Match Pyglet's activation barrier, without native GL or a GUI import.
        for kind in ("texture", "buffer"):
            pending = getattr(context.object_space, f"_doomed_{kind}s")
            context.deleted.extend((kind, item) for item in pending)
            pending.clear()

    return SimpleNamespace(
        backend=SimpleNamespace(winHandle=SimpleNamespace(context=context, switch_to=switch_to)),
    )


def test_graphics_finalizers_defer_foreign_thread_gc_until_owner_activation() -> None:
    context = _DeletionContext()
    lifetime = GraphicsLifetime(_deletion_window(context))

    class TextureCycle:
        def __init__(self) -> None:
            self.cycle = self

        def __del__(self) -> None:
            context.delete_texture(41)
            context.delete_buffer(42)

    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        texture = TextureCycle()
        del texture
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(gc.collect).result(timeout=5)
        assert context.deleted == []
        assert context.object_space._doomed_textures == [41]
        assert context.object_space._doomed_buffers == [42]
        lifetime.activate()
        assert context.deleted == [("texture", 41), ("buffer", 42)]
        lifetime.activate()
        assert len(context.deleted) == 2
    finally:
        lifetime.retire()
        if gc_was_enabled:
            gc.enable()


def test_graphics_owner_deletes_normally_and_rejects_foreign_activation() -> None:
    context = _DeletionContext()
    lifetime = GraphicsLifetime(_deletion_window(context))
    context.delete_texture(9)
    assert context.deleted == [("texture", 9)]
    with ThreadPoolExecutor(max_workers=1) as executor:
        for operation in (lifetime.activate, lifetime.retire):
            with pytest.raises(RuntimeError, match="presentation thread"):
                executor.submit(operation).result(timeout=5)
    lifetime.retire()
    with pytest.raises(RuntimeError, match="already been closed"):
        lifetime.activate()


def test_graphics_late_finalizers_after_close_defer_to_shared_live_context() -> None:
    old_context = _DeletionContext()
    old_lifetime = GraphicsLifetime(_deletion_window(old_context))
    old_lifetime.retire()
    # Even an owner-thread destructor must not call a destroyed context.
    old_context.delete_texture(7)
    with ThreadPoolExecutor(max_workers=1) as executor:
        executor.submit(old_context.delete_buffer, 8).result(timeout=5)
    assert old_context.deleted == []
    next_context = _DeletionContext(old_context.object_space)
    next_lifetime = GraphicsLifetime(_deletion_window(next_context))
    next_lifetime.activate()
    assert next_context.deleted == [("texture", 7), ("buffer", 8)]
    next_lifetime.retire()


def test_graphics_cleanup_rejects_unrecognized_pyglet_interface() -> None:
    context = SimpleNamespace(object_space=SimpleNamespace())
    window = SimpleNamespace(winHandle=SimpleNamespace(context=context))
    with pytest.raises(RuntimeError, match="cleanup interface is unsupported"):
        GraphicsLifetime(window)


@pytest.mark.parametrize("termination", ["space", "escape", "flip_error"])
def test_text_screens_reuse_stimuli_and_release_on_all_exits(termination) -> None:
    created = []

    class TextStim(_TextMetrics):
        def __init__(self, *args, text, **kwargs):
            self.text = text
            self.height = kwargs.get("height", 28)
            self.wrapWidth = kwargs.get("wrapWidth", 1200)
            self.draw_count = 0
            self.cleanup_count = 0
            created.append(self)

        def draw(self):
            self.draw_count += 1

        def clearTextures(self):
            self.cleanup_count += 1

    window = _FakeWindow(raise_on_flip_index=119 if termination == "flip_error" else None)
    keyboard = _FakeKeyboard(
        window,
        key_batches=[[]] * 119 + [[SimpleNamespace(name=termination)]],
    )
    kwargs = dict(
        visual=SimpleNamespace(TextStim=TextStim),
        core=SimpleNamespace(Clock=lambda: _FakeClock(window)),
        window=window, keyboard=keyboard,
        is_aborted=lambda: False, set_aborted=lambda: None,
        heading="Condition 6", body="Instructions", countdown_seconds=None,
        continue_key="space", continue_prompt="Press Space to begin.",
    )
    if termination == "flip_error":
        with pytest.raises(RuntimeError, match="flip failed"):
            show_text_screen(**kwargs)
    else:
        assert show_text_screen(**kwargs) is (termination == "escape")
    assert len(created) == 3
    assert [item.draw_count for item in created] == [120, 120, 120]
    assert [item.cleanup_count for item in created] == [1, 1, 1]


def test_text_screens_release_partial_construction_and_preserve_original_error() -> None:
    created = []

    class TextStim:
        def __init__(self, *args, **kwargs):
            if created:
                raise ValueError("text allocation failed")
            self.cleaned = False
            created.append(self)

        def clearTextures(self):
            self.cleaned = True
            raise RuntimeError("secondary cleanup failure")

    window = _FakeWindow()
    with pytest.raises(ValueError, match="text allocation failed"):
        show_text_screen(
            visual=SimpleNamespace(TextStim=TextStim),
            core=SimpleNamespace(Clock=lambda: _FakeClock(window)),
            window=window, keyboard=_FakeKeyboard(window),
            is_aborted=lambda: False, set_aborted=lambda: None,
            heading="Condition", body="Instructions", countdown_seconds=None,
            continue_key="space",
        )
    assert created[0].cleaned


def test_session_close_retires_finalizers_even_when_context_activation_fails(monkeypatch) -> None:
    captures = {}
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, _build_fake_psychopy(captures, flip_times=[]))
    engine.open_session(runtime_options={"fullscreen": False})
    window = captures["window"]
    context = _DeletionContext()
    guarded_window = _deletion_window(context)
    engine._graphics_lifetime = GraphicsLifetime(guarded_window)

    def fail_activation():
        raise RuntimeError("lost context")

    guarded_window.backend.winHandle.switch_to = fail_activation
    with pytest.raises(RuntimeError, match="lost context"):
        engine.close_session()
    assert window.closed
    assert engine._window is None
    context.delete_texture(11)
    assert context.deleted == []
    assert context.object_space._doomed_textures == [11]
    engine.close_session()


@pytest.mark.parametrize("chaining", ["direct", "cause", "context"])
def test_failed_text_constructor_releases_native_locals_before_worker_error_delivery(
    chaining,
) -> None:
    destructions = []
    worker_thread = []

    class FailingTextStim:
        def __init__(self, *args, **kwargs):
            self.native_id = 123
            raise ValueError("constructor failed after native allocation")

        def __del__(self):
            destructions.append((get_ident(), self.native_id))

    def construct(*args, **kwargs):
        try:
            return FailingTextStim(*args, **kwargs)
        except ValueError as error:
            if chaining == "cause":
                raise RuntimeError("wrapped constructor failure") from error
            if chaining == "context":
                raise RuntimeError("cleanup also failed") from None
            raise

    def render():
        worker_thread.append(get_ident())
        window = _FakeWindow()
        show_text_screen(
            visual=SimpleNamespace(TextStim=construct),
            core=SimpleNamespace(Clock=lambda: _FakeClock(window)),
            window=window, keyboard=_FakeKeyboard(window),
            is_aborted=lambda: False, set_aborted=lambda: None,
            heading="Condition", body=None, countdown_seconds=None,
            continue_key="space",
        )

    with ThreadPoolExecutor(max_workers=1) as executor:
        error = executor.submit(render).exception(timeout=5)
    assert isinstance(error, ValueError if chaining == "direct" else RuntimeError)
    # The GUI can retain the error indefinitely without retaining its native id.
    assert destructions == [(worker_thread[0], 123)]
    assert worker_thread[0] != get_ident()
    original = error.__cause__ or error.__context__ or error
    assert isinstance(original, ValueError)
    assert "__init__" in [frame.name for frame in extract_tb(original.__traceback__)]


def test_engine_installs_context_guard_and_drains_after_feedback(monkeypatch) -> None:
    captures = {}
    fake = _build_fake_psychopy(
        captures, flip_times=[], key_batches=[[SimpleNamespace(name="space")]],
    )
    original_window_factory = fake.visual.Window
    context = _DeletionContext()

    def create_window(**kwargs):
        window = original_window_factory(**kwargs)
        window.backend = _deletion_window(context).backend
        return window

    fake.visual.Window = create_window
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake)
    engine.open_session(runtime_options={"fullscreen": False})
    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            executor.submit(context.delete_texture, 5).result(timeout=5)
        assert context.deleted == []
        engine.show_condition_feedback_screen(
            heading="Feedback", body="Complete", continue_key="space",
        )
        assert context.deleted == [("texture", 5)]
    finally:
        engine.close_session()
    context.delete_texture(6)
    assert context.deleted == [("texture", 5)]
    assert context.object_space._doomed_textures == [6]


def test_graphics_failed_frame_cleanup_handles_cycles_without_changing_exception_chains() -> None:
    first = RuntimeError("first")
    second = ValueError("second")
    first.__cause__ = second
    second.__context__ = first
    release_failed_graphics_frames(first)
    assert first.__cause__ is second
    assert second.__context__ is first
    assert str(first) == "first"
    assert str(second) == "second"


@pytest.fixture
def playback_cadence_run(sample_project, sample_project_root) -> RunSpec:
    sample_project.settings.fixation_task.enabled = False
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 3
    return compile_run_spec(sample_project, refresh_hz=60.0, project_root=sample_project_root)


def test_playback_cadence_measures_offsets_through_the_terminal_boundary(
    playback_cadence_run: RunSpec,
) -> None:
    durations = [1 / 60.0] * 150
    durations[0] -= 0.001
    durations[75] += 0.003
    durations[-1] -= 0.0015
    cadence = measure_playback_cadence(
        playback_cadence_run,
        completed_frames=150,
        frame_intervals=tuple(
            FrameIntervalRecord(frame_index=index, interval_s=interval_s)
            for index, interval_s in enumerate(durations)
        ),
        flip_timestamps_complete=True,
    )

    assert cadence.status == "measured"
    assert cadence.expected_duration_s == 2.5
    assert cadence.observed_duration_s == pytest.approx(2.5005)
    assert cadence.duration_error_ms == pytest.approx(0.5)
    assert cadence.earliest_offset_ms == pytest.approx(-1.0)
    assert cadence.latest_offset_ms == pytest.approx(2.0)
    assert cadence.observed_refresh_hz == pytest.approx(150 / 2.5005)
    assert cadence.observed_oddball_hz == pytest.approx(2 / (100 / 60.0 + 0.003))


@pytest.mark.parametrize(
    ("problem", "status"),
    [
        ("partial", "incomplete_playback"),
        ("fallback", "incomplete_flip_timing"),
        ("missing_terminal", "incomplete_flip_timing"),
        ("wrong_index", "incomplete_flip_timing"),
        ("nonfinite", "incomplete_flip_timing"),
        ("nonpositive", "incomplete_flip_timing"),
    ],
)
def test_playback_cadence_requires_complete_observed_flip_coverage(
    playback_cadence_run: RunSpec, problem: str, status: str,
) -> None:
    intervals = [FrameIntervalRecord(frame_index=index, interval_s=1 / 60) for index in range(150)]
    if problem == "missing_terminal":
        intervals.pop()
    elif problem == "wrong_index":
        intervals[40], intervals[41] = intervals[41], intervals[40]
    elif problem in ("nonfinite", "nonpositive"):
        invalid_interval = float("inf") if problem == "nonfinite" else 0.0
        intervals[75] = FrameIntervalRecord.model_construct(
            frame_index=75, interval_s=invalid_interval,
        )
    cadence = measure_playback_cadence(
        playback_cadence_run,
        completed_frames=149 if problem == "partial" else 150,
        frame_intervals=intervals,
        flip_timestamps_complete=problem != "fallback",
    )

    assert cadence.status == status
    assert cadence.expected_duration_s == 2.5
    assert cadence.observed_duration_s is None
    assert cadence.duration_error_ms is None
    assert cadence.observed_refresh_hz is None
    assert cadence.observed_oddball_hz is None
    assert cadence.earliest_offset_ms is None
    assert cadence.latest_offset_ms is None


def test_playback_cadence_reports_an_empty_stream_as_incomplete(
    playback_cadence_run: RunSpec,
) -> None:
    playback_cadence_run.display.total_frames = 0
    cadence = measure_playback_cadence(
        playback_cadence_run,
        completed_frames=0,
        frame_intervals=[],
        flip_timestamps_complete=True,
    )

    assert cadence.status == "incomplete_playback"
    assert cadence.expected_duration_s == 0.0


@pytest.mark.parametrize("oddball_frames", [(), (40,), (40, 90, 139), (40, 40, 90), (40, 150)])
def test_playback_cadence_only_measures_regular_planned_oddballs(
    playback_cadence_run: RunSpec, oddball_frames: tuple[int, ...],
) -> None:
    playback_cadence_run.trigger_events = [
        TriggerEvent(frame_index=frame, code=55, label="oddball_onset") for frame in oddball_frames
    ]
    cadence = measure_playback_cadence(
        playback_cadence_run,
        completed_frames=150,
        frame_intervals=[
            FrameIntervalRecord(frame_index=index, interval_s=1 / 60) for index in range(150)
        ],
        flip_timestamps_complete=True,
    )

    assert cadence.status == "measured"
    assert cadence.observed_duration_s == pytest.approx(2.5)
    assert cadence.observed_oddball_hz is None


@pytest.mark.parametrize("interrupt", [False, True])
@pytest.mark.parametrize("detailed_markers", [False, True])
def test_explicit_detection_native_trial_offsets_and_responses(
    monkeypatch, sample_project, sample_project_root, interrupt, detailed_markers,
):
    from fpvs_studio.core.special_conditions import DetectionMarkerCodes, ExplicitDetection
    from fpvs_studio.runtime.preflight import preflight_run_spec

    codes = DetectionMarkerCodes(
        trial_start_code=101, base_image_code=102, matched_neutral_code=103,
    ) if detailed_markers else None
    design = ExplicitDetection(mouse=False, event_markers=codes)
    sample_project.conditions[0].special_condition = design
    run = compile_run_spec(sample_project, project_root=sample_project_root, refresh_hz=60)
    captures = {}
    engine = PsychoPyEngine()
    fake = _build_fake_psychopy(captures, flip_times=[])
    fake.visual.Rect = fake.visual.ShapeStim
    _patch_fake_psychopy(monkeypatch, engine, fake)
    monkeypatch.setattr(engine, "show_transition_screen", lambda **_: False)
    monkeypatch.setattr(engine, "show_completion_screen", lambda **_: None)
    order = design.trial_order()
    seen = {True: 0, False: 0}
    decisions = []
    pending = False

    def keys(self, *, keyList, **kwargs):
        nonlocal pending
        if "y" not in keyList:
            return []
        if not pending:
            pending = True
            return ["y"]  # Stale input before the question flip.
        pending = False
        captures["window"]._last_flip_time += 4
        if interrupt and len(decisions) == 3:
            return ["escape"]
        present = order[len(decisions)]
        seen[present] += 1
        decisions.append(seen[present] % 2 == 1)
        return ["y" if decisions[-1] else "n"]

    monkeypatch.setattr(_FakeKeyboard, "getKeys", keys)
    options = {"experiment_test_mode": True, "timing_warmup_frames": 0}
    preflight_run_spec(
        sample_project_root, run, engine=engine, runtime_options=options,
        verify_connected_refresh=False,
    )
    summary = RuntimeWorker(engine).execute(
        sample_project_root, run, sample_project_root / "out", participant_number="0",
        runtime_options=options,
    )
    assert summary.aborted is interrupt
    count = 4 if interrupt else 40
    assert summary.completed_frames == count * 9 * 10
    assert len(summary.frame_intervals) == summary.completed_frames
    assert max(f.interval_s for f in summary.frame_intervals) == pytest.approx(1 / 60)
    scores = summary.detection
    if detailed_markers:
        actual_frames = [event.frame_index for event in summary.trigger_log]
        assert actual_frames == list(range(0, count * 90, 10))
        assert [event.code for event in summary.trigger_log[4::9]] == [
            55 if present else 103 for present in order[:count]
        ]
        plan_path = sample_project_root / scores.marker_plan_file
        with plan_path.open(encoding="utf-8", newline="") as f:
            marker_plan = list(csv.DictReader(f))
        assert len(marker_plan) == 360
        assert marker_plan[0]["trial"] == marker_plan[0]["image_position"] == "1"
        assert marker_plan[4]["image_position"] == "5"
        assert marker_plan[4]["marker_code"] == ("55" if order[0] else "103")
        assert marker_plan[-1]["trial"] == "40"
    else:
        assert len(summary.trigger_log) == 1 + sum(order[:count])
        assert scores.marker_plan_file is None
    with (sample_project_root / scores.results_file).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == count
    for index, row in enumerate(rows):
        assert int(row["trial"]) == index + 1 and row["mode"] == "test"
        assert row["oddball_position"] == ("5" if order[index] else "")
        assert row["image_5"] == Path(run.stimulus_sequence[index * 9 + 4].image_path).name
        if index < len(decisions):
            assert row["source"] == "keyboard" and float(row["rt_ms"]) >= 0
            assert int(row["correct"]) == (order[index] == decisions[index])
    if interrupt:
        assert scores.omissions == 1
        assert rows[-1]["outcome"] == "omission"
        assert rows[-1]["answer"] == rows[-1]["correct"] == rows[-1]["rt_ms"] == ""
    else:
        assert scores.hits == scores.misses == 10
        assert scores.false_alarms == scores.correct_rejections == 10
        assert scores.accuracy == 0.5 and scores.omissions == 0


@pytest.mark.parametrize("mixed", [True, False])
@pytest.mark.parametrize("detailed_markers", [False, True])
def test_detection_in_session(
    monkeypatch, sample_project, sample_project_root,
    multi_condition_project, multi_condition_project_root, mixed, detailed_markers,
):
    from fpvs_studio.core.compiler import compile_session_plan
    from fpvs_studio.core.special_conditions import DetectionMarkerCodes, ExplicitDetection
    from fpvs_studio.runtime import preflight

    project, root = (
        (multi_condition_project, multi_condition_project_root) if mixed
        else (sample_project, sample_project_root)
    )
    for condition in project.conditions:
        condition.oddball_cycle_repeats_per_sequence = 2
    project.settings.fixation_task.enabled = False
    codes = DetectionMarkerCodes(
        trial_start_code=101, base_image_code=102, matched_neutral_code=103,
    ) if detailed_markers else None
    project.conditions[0].special_condition = ExplicitDetection(
        mouse=False, trials=3, images_per_trial=2, oddball_position=1, target_trials=3,
        event_markers=codes,
    )
    plan = compile_session_plan(project, project_root=root, refresh_hz=60)
    captures = {}
    engine = PsychoPyEngine()
    fake = _build_fake_psychopy(captures, flip_times=[])
    fake.visual.Rect = fake.visual.ShapeStim
    _patch_fake_psychopy(monkeypatch, engine, fake)
    monkeypatch.setattr(engine, "show_transition_screen", lambda **_: False)
    monkeypatch.setattr(engine, "show_completion_screen", lambda **_: False)
    monkeypatch.setattr(preflight, "_verify_connected_refresh_rate", lambda *_, **__: None)
    monkeypatch.setattr(
        _FakeKeyboard, "getKeys", lambda self, keyList, **_: ["y"] if "y" in keyList else [],
    )
    options = {"experiment_test_mode": True, "timing_warmup_frames": 0}
    preflight.preflight_session_plan(root, plan, engine=engine, runtime_options=options)
    summary = RuntimeWorker(engine).execute_session(
        root, plan, root / "runs" / "test", participant_number="0",
        participant_session_number=1, runtime_options=options,
    )
    assert not summary.aborted and len(summary.run_results) == len(plan.ordered_entries())
    results = [result for result in summary.run_results if result.detection is not None]
    assert results and len(results) == sum(
        entry.run_spec.detection is not None for entry in plan.ordered_entries()
    )
    assert (len(summary.run_results) > len(results)) == mixed
    for result in results:
        assert result.detection.hits == 3
        assert result.playback_cadence.observed_oddball_hz is None
        first = result.trigger_log[0]
        if detailed_markers:
            # The timed lead-in is blank when Detection's fixation cross is off.
            assert (first.frame_index, first.label, first.time_s) == (
                -120, "detection_condition_start", None,
            )
            assert [event.code for event in result.trigger_log[1:]] == [55, 102] * 3
        else:
            assert first.frame_index == -1
        with (root / result.detection.results_file).open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 3 and rows[0]["visit"] == "1"
        assert rows[0]["session"] == plan.session_id


@pytest.mark.parametrize(("layout", "region", "changed"), [
    ("vertical_bars", "left", (True, False)),
    ("vertical_bars", "right", (False, True)),
    ("horizontal_bars", "top", (True, False)),
    ("horizontal_bars", "bottom", (False, True)),
    ("vertical_bars", "both", (True, True)),
    ("horizontal_bars", "both", (True, True)),
    ("border", "border", (True, True, True, True)),
])
def test_peripheral_colors_share_the_existing_flip_and_marker(
    monkeypatch, sample_project, sample_project_root, layout, region, changed,
):
    from fpvs_studio.core.models import PeripheralFixation

    spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    task = PeripheralFixation(layout=layout, thickness_px=18)
    spec.fixation.peripheral = task
    spec.fixation_events = [
        FixationEvent(event_index=0, start_frame=1, duration_frames=1, cue=task.cue_for(region)),
    ]
    spec.fixation.realized_target_count = 1
    spec.trigger_events = [TriggerEvent(frame_index=1, code=55, label="oddball_onset")]
    captures = {}
    fake = _build_fake_psychopy(captures, flip_times=[0.1, 0.2, 0.3])
    frames = {}
    created = []

    class Rect:
        def __init__(self, window, **kwargs):
            assert window._flip_index == 0
            created.append(kwargs)
            self.window = window
            self.kwargs = kwargs

        def draw(self):
            frames.setdefault(self.window._flip_index, []).append(self.kwargs["fillColor"])

    fake.visual.Rect = Rect
    engine = PsychoPyEngine()
    _patch_fake_psychopy(monkeypatch, engine, fake)
    backend = _RecordingTriggerBackend()
    try:
        result = engine.run_condition(
            spec, sample_project_root, trigger_backend=backend,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
        )
    finally:
        engine.close_session()
    assert len(created) == 2 * len(changed)
    assert all(item["units"] == "pix" and item["lineColor"] is None for item in created)
    assert frames[0][-len(changed):] == [spec.fixation.default_color] * len(changed)
    assert frames[1] == [
        spec.fixation.target_color if active else spec.fixation.default_color for active in changed
    ]
    assert result.fixation_target_onsets[0].time_s == pytest.approx(0.2)
    assert backend.records[0]["time_s"] == pytest.approx(0.2)
    assert result.completed_frames == 2


@pytest.mark.parametrize("disconnect", [False, True])
def test_oddball_gamepad_evidence_preserves_trigger_and_terminal_flips(
    monkeypatch, sample_project, sample_project_root, disconnect,
):
    from fpvs_studio.runtime import gamepad, gamepad_input

    spec = _two_event_run_spec(sample_project, sample_project_root, duplicate_image=True)
    spec.fixation = spec.fixation.model_copy(update={"accuracy_task_enabled": True})
    spec.fixation_events = [FixationEvent(event_index=0, start_frame=1, duration_frames=1)]
    spec.trigger_events = [TriggerEvent(frame_index=1, code=55, label="oddball_onset")]
    captures = {}
    engine = PsychoPyEngine()
    _patch_fake_psychopy(
        monkeypatch, engine, _build_fake_psychopy(captures, flip_times=[.1, .2, .3]),
    )
    device = gamepad.Gamepad(0, "Synthetic", "test", 10)
    sampler = gamepad_input.FixationSampler(
        gamepad_input.ResponsePress(gamepad.GamepadVisit(), device, {4: "fixation"}), 2,
    )
    ticks = iter([5.0, 5.1, 5.2])
    monkeypatch.setattr(gamepad_input, "perf_counter", lambda: next(ticks))
    monkeypatch.setattr(gamepad_input.FixationSampler, "start", lambda frames: sampler)
    monkeypatch.setattr(sampler._thread, "join", lambda timeout: None)
    sampler._presses = [(5.12, .005), (5.21, .002)]
    sampler.reader.visit.lost_responses = disconnect
    backend = _RecordingTriggerBackend()
    try:
        result = engine.run_condition(
            spec, sample_project_root, trigger_backend=backend,
            runtime_options={"experiment_test_mode": True, "timing_warmup_frames": 0},
        )
    finally:
        engine.close_session()
    assert captures["window"].callback_names == ["_emit_trigger"]
    assert backend.records[0]["time_s"] == pytest.approx(.2)
    assert result.completed_frames == 2 and result.gamepad_onsets_s[0] == pytest.approx(.1)
    press, = result.response_log
    assert press.frame_index == 1 and press.time_s is None
    assert press.gamepad.button == 4 and press.gamepad.observed_s == pytest.approx(.12)
    assert (gamepad.RESPONSE_WARNING in result.warnings) is disconnect
    from fpvs_studio.runtime.run_worker import RuntimeWorker

    finalized = RuntimeWorker(engine)._finalize_run_summary(
        result, spec, runtime_options={"experiment_test_mode": True},
        relative_output_dir=None, session_id="visit", participant_number="0",
        participant_metadata=None, trigger_backend=backend, trigger_start_index=0, warnings=[],
    )
    assert finalized.runtime_metadata.fixation_rt_scoring_source == "frame_fallback"
    assert finalized.response_log[0].gamepad.observed_rt_s == pytest.approx(.02)
    assert finalized.fixation_responses[0].rt_s is None
