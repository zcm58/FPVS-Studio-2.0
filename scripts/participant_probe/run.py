"""Windowed, synthetic transition comparison. Run as python -m scripts.participant_probe.run."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep


def ms(start, finish):
    return round((finish - start) * 1000, 3)


def record(**data):
    logging.getLogger("studio.handoff").info("PROBE %s", json.dumps(data))


class Cancelled(Exception):
    pass


class Display:
    """Single-threaded diagnostic. Qt never processes a page during the measured stream."""

    def __init__(self, pages, engine, images):
        self.pages = pages
        self.engine = engine
        self.win = engine._require_window()
        self.handle = self.win.winHandle
        self.textures = {}
        self.page = 0
        self.down = set()
        self.dual = not images
        self.keys = pages.actions
        self.focus_misses = []
        self.foreground = ctypes.windll.user32.GetForegroundWindow
        self.foreground.restype = ctypes.c_void_p
        self.handle.set_caption("Studio probe | PsychoPy")
        width, height = pages.size
        if self.win.fullscr or tuple(self.win.frameBufferSize) != pages.size:
            raise RuntimeError("Unexpected display size or mode. Use 100% scaling.")
        if engine._require_keyboard().getBackend() != "event":
            raise RuntimeError("The foreground test keyboard was not retained.")
        if self.dual:
            pages.view.setPosition(*self.handle.get_location())
        else:
            for key, img in images.items():
                pos = (0, 0)
                if isinstance(key, str):
                    x, y, right, bottom = pages.rects[key]
                    pos = ((right + x - width) / 2, (height - y - bottom) / 2)
                self.textures[key] = engine._require_visual().ImageStim(
                    self.win,
                    image=img,
                    units="pix",
                    size=img.size,
                    pos=pos,
                    interpolate=False,
                    autoLog=False,
                )
                self.textures[key].draw()
                self.win.clearBuffer()
        self.listeners = dict(
            on_key_press=self.press,
            on_key_release=self.release,
            on_mouse_press=self.click,
            on_close=self.cancel,
        )
        self.handle.push_handlers(**self.listeners)

    def cancel(self):
        self.keys.append("abort")
        return True

    def press(self, symbol, modifiers):
        if symbol not in self.down:
            self.down.add(symbol)
            if symbol in (65293, 65421, 32, 65307):
                self.keys.append(
                    {65293: "return", 65421: "return", 32: "space", 65307: "abort"}[symbol]
                )
            elif 49 <= symbol <= 56:
                self.keys.append(chr(symbol))
        return True

    def release(self, symbol, modifiers):
        self.down.discard(symbol)
        return True

    def click(self, x, y, button, modifiers):
        if button == 1:
            token = self.pages.hit(self.page, x, self.pages.size[1] - y)
            if token:
                self.keys.append(token)
        return True

    def focus(self, where, qt=False):
        expected = int(self.pages.view.winId()) if qt else self.handle._hwnd
        if self.foreground() != expected:
            self.focus_misses.append(where)

    def show(self, page, bits=0):
        if not self.dual and self.page != page:
            self.pages.discard_previous()
        self.page = page
        if self.dual:
            self.pages.show(page, bits)
        else:
            self.handle.switch_to()
            self.win.mouseVisible = True
            self.textures[page].draw()
            if page == 2:
                for i in range(8):
                    if bits & (1 << i):
                        self.textures[f"card{i}"].draw()
                if bits.bit_count() == 4:
                    self.textures["next"].draw()
            self.win.flip()
        self.focus(f"page{page}", self.dual)

    def receive(self, scripted):
        from PySide6.QtGui import QGuiApplication

        start = perf_counter()
        while True:
            if self.dual:
                QGuiApplication.processEvents()
                if not self.pages.view.isVisible():
                    raise Cancelled
            self.handle.dispatch_events()
            self.check_exit()
            if self.keys:
                key = self.keys.popleft()
                if scripted is None:
                    return key
            if scripted is not None and perf_counter() - start >= 0.08:
                return next(scripted)
            if perf_counter() - start > 240:
                raise TimeoutError("No input for four minutes.")
            sleep(0.002)

    def check_exit(self):
        if "abort" in self.keys:
            raise Cancelled
        if "error" in self.keys:
            raise RuntimeError("QML failed to load an image.")

    def begin_playback(self):
        from PySide6.QtGui import QGuiApplication

        if self.dual:
            self.pages.view.hide()
            QGuiApplication.processEvents()
            self.handle.activate()
        self.handle.switch_to()
        self.check_exit()
        self.handle.remove_handlers(**self.listeners)
        self.down.clear()
        self.win.mouseVisible = False
        self.focus("stream")
        if "stream" in self.focus_misses:
            raise RuntimeError("The presentation window did not acquire focus.")

    def finish_playback(self):
        self.focus("offset")
        self.handle.push_handlers(**self.listeners)
        self.show(2)

    def close(self):
        self.pages.view.close()
        if self.engine._window is not None:
            self.handle.switch_to()
            for texture in self.textures.values():
                texture.clearTextures()
            self.textures.clear()


def trial(display, root, spec, options, scripted):
    from fpvs_studio.triggers.null_backend import NullBackend

    from .screens import EXPECTED, update_mask

    class ClockedNull(NullBackend):
        def __init__(self):
            self.first = None
            self.markers = []

        def send_trigger(self, code, *, frame_index=None, **kwargs):
            if frame_index == 0:
                self.first = perf_counter()
            self.markers.append((frame_index, code))

    # Exercise an edit, a premature submit and a fifth selection in the script.
    keys = (
        iter(
            ["space", "space", "2", "return", "2", "1", "3", "6", "8", "5", "return", "4", "return"]
        )
        if scripted
        else None
    )
    display.focus_misses.clear()
    for page in (0, 1):
        display.show(page)
        while display.receive(keys) != "space":
            pass
    backend = ClockedNull()
    start = perf_counter()
    display.begin_playback()
    acquired = perf_counter()
    summary = display.engine.run_condition(
        spec,
        root,
        runtime_options=options,
        trigger_backend=backend,
    )
    returned = perf_counter()
    if summary.aborted:
        raise Cancelled
    # Compare PsychoPy's terminal flip stamp with the same PsychoPy clock
    # after the first recognition-page draw, including engine finalization.
    offset = float(display.win._frameTime)
    display.finish_playback()
    ready = perf_counter()
    offset_ms = ms(offset, display.engine._psychopy_logging.defaultClock.getTime())
    if not summary.runtime_metadata.test_mode or backend.first is None:
        raise RuntimeError("Missing Test Mode or frame-zero callback.")
    markers = backend.markers
    intervals = [i.interval_s for i in summary.frame_intervals]
    if (
        summary.completed_frames != spec.display.total_frames
        or len(intervals) != summary.completed_frames
    ):
        raise RuntimeError("Incomplete stream or flip measurements.")
    if markers != [(e.frame_index, e.code) for e in spec.trigger_events]:
        raise RuntimeError("Marker sequence changed.")
    metrics = dict(
        enter_ms=ms(start, acquired),
        to_frame_zero_ms=ms(start, backend.first),
        return_ms=ms(returned, ready),
        offset_ms=offset_ms,
        frames=summary.completed_frames,
        markers=markers,
        hz=summary.playback_cadence.observed_refresh_hz,
        max_ms=round(max(intervals) * 1000, 3),
        over_25_ms=sum(t > 0.025 for t in intervals),
        stream_keys=len(summary.response_log),
    )
    bits = 0
    edits = []
    while True:
        key = display.receive(keys)
        if key == "return" and bits.bit_count() == 4:
            break
        if key in "12345678":
            changed = update_mask(bits, int(key) - 1)
            if changed != bits:
                bits = changed
                change = perf_counter()
                display.show(2, bits)
                edits.append(ms(change, perf_counter()))
    display.show(3)
    while (rating := display.receive(keys)) not in "12345":
        pass
    display.show(4)
    while display.receive(keys) != "return":
        pass
    if scripted and (bits != EXPECTED or rating != "4"):
        raise RuntimeError("Unexpected synthetic answers.")
    record(
        **metrics,
        selections=[i + 1 for i in range(8) if bits & (1 << i)],
        rating=int(rating),
        edits_ms=edits,
        focus_misses=display.focus_misses,
    )


def execute(args, root):
    from PySide6.QtGui import QGuiApplication

    from fpvs_studio.engines.psychopy_engine import PsychoPyEngine
    from fpvs_studio.engines.psychopy_loader import load_psychopy_modules
    from fpvs_studio.engines.psychopy_macos_display import create_macos_test_keyboard

    from .fixture import build_stream, make_cards
    from .screens import Pages

    app = QGuiApplication([])
    app.setQuitOnLastWindowClosed(False)
    screen = app.primaryScreen()
    if screen.devicePixelRatio() != 1:
        raise RuntimeError("This Windows comparison requires 100% display scaling.")
    size = (800, 500) if args.small else (960, 600)
    spec = build_stream(root)
    cards = make_cards(root)
    options = dict(
        fullscreen=False,
        windowed_size_px=size,
        experiment_test_mode=True,
        participant_number="0",
        strict_timing=False,
        strict_timing_warmup=False,
        timing_warmup_frames=12,
        display_index=0,
    )
    modules = load_psychopy_modules()
    create_macos_test_keyboard(modules.keyboard)
    started = perf_counter()
    pages = Pages(cards, size)
    images = pages.prepare() if args.mode == "single" else {}
    prepared = perf_counter()
    engine = PsychoPyEngine()
    display = None
    try:
        engine.open_session(runtime_options=options)
        opened = perf_counter()
        display = Display(pages, engine, images)
        record(
            mode=args.mode,
            auto=args.auto,
            size=size,
            device=screen.name(),
            plan=hashlib.sha256(spec.model_dump_json().encode()).hexdigest(),
            qml_ms=ms(started, prepared),
            engine_ms=ms(prepared, opened),
            setup_ms=ms(opened, perf_counter()),
        )
        images.clear()
        for _ in range(args.repeat):
            trial(display, root, spec, options, args.auto)
    finally:
        try:
            if display:
                display.close()
            pages.view.close()
        finally:
            engine.close_session()
            app.processEvents()
    record(status="finished")


def main():
    logger = logging.getLogger("studio.handoff")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(logging.StreamHandler(sys.stdout))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("dual", "single"))
    parser.add_argument("--small", action="store_true")
    parser.add_argument("--auto", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if sys.platform != "win32" or not 1 <= args.repeat <= 20:
        parser.error("Use Windows and 1 to 20 trials.")
    with TemporaryDirectory(prefix="studio-handoff-") as folder:
        root = Path(folder)
        for name in ("APPDATA", "LOCALAPPDATA", "HOME", "USERPROFILE"):
            path = root / name
            path.mkdir()
            os.environ[name] = str(path)
        os.environ["QSG_RENDER_LOOP"] = "basic"
        try:
            execute(args, root)
        except Cancelled:
            record(status="aborted")
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
