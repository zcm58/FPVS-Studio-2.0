"""Windows synthetic transition comparison. Run as python -m scripts.participant_probe.run."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import logging
import os
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

from .desktop import check_closed, check_hidden, check_surface, cursor_visible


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
        self.win = None
        self.handle = None
        self.textures = {}
        self.page = None
        self.down = set()
        self.dual = not images
        self.keys = pages.actions
        self.focus_misses = []
        self.cursor = {}
        self.interrupted = False
        self.foreground = ctypes.windll.user32.GetForegroundWindow
        self.foreground.restype = ctypes.c_void_p
        if not (self.dual and pages.fullscreen):
            self.attach_window(images)

    def attach_window(self, images):
        pages, engine = self.pages, self.engine
        self.win = engine._require_window()
        self.handle = self.win.winHandle
        self.handle.set_caption("Studio probe | PsychoPy")
        width, height = pages.size
        if (
            bool(self.win.fullscr) != pages.fullscreen
            or tuple(self.win.frameBufferSize) != pages.size
        ):
            raise RuntimeError("Unexpected display size or mode. Use 100% scaling.")
        if engine._require_keyboard().getBackend() != "event":
            raise RuntimeError("The foreground test keyboard was not retained.")
        if self.dual:
            if not pages.fullscreen:
                pages.view.setPosition(*self.handle.get_location())
        else:
            for (matched, key), img in images.items():
                pos = (0, 0)
                if isinstance(key, str):
                    x, y, right, bottom = pages.rects[key]
                    pos = ((right + x - width) / 2, (height - y - bottom) / 2)
                self.textures[matched, key] = engine._require_visual().ImageStim(
                    self.win,
                    image=img,
                    units="pix",
                    size=img.size,
                    pos=pos,
                    interpolate=False,
                    autoLog=False,
                )
                self.textures[matched, key].draw()
                self.win.clearBuffer()
        self.listeners = dict(
            on_key_press=self.press,
            on_key_release=self.release,
            on_mouse_press=self.click,
            on_close=self.cancel,
        )
        self.handle.push_handlers(**self.listeners)

    def interrupt(self):
        self.interrupted = True
        self.engine.abort()
        return True

    def playback_key(self, symbol, modifiers):
        # The engine clears its event queue during setup and on the last warmup
        # frame. Preserve Escape across those clears without consuming other keys.
        if symbol == 65307:
            self.engine.abort()
            return self.cancel()
        return None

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
            if self.pages.fullscreen:
                raise RuntimeError(f"Foreground check failed at {where}.")
        if self.pages.fullscreen:
            check_surface(expected, self.pages.size)
            if qt and self.handle is not None:
                raise RuntimeError("The playback session still owns a window during a Qt page.")
            if self.dual and not qt:
                check_hidden(int(self.pages.view.winId()))
            visible = cursor_visible()
            self.cursor.setdefault(where, visible)
            if visible != where.startswith("page"):
                self.cursor["mismatch_" + where] = visible

    def show(self, page, bits=0):
        changed = self.page != page
        self.page = page
        self.bits = bits
        if self.dual:
            self.pages.show(page, bits)
        else:
            self.handle.switch_to()
            self.win.mouseVisible = True
            self.textures[self.matched, page].draw()
            if page == 2:
                for i in range(8):
                    if bits & (1 << i):
                        self.textures[self.matched, f"card{i}"].draw()
                if bits.bit_count() == 4:
                    self.textures[self.matched, "next"].draw()
            self.win.flip()
            if changed:
                self.pages.discard_previous()
        self.focus(f"page{page}", self.dual)

    def receive(self, scripted):
        from PySide6.QtGui import QGuiApplication

        if scripted is None and self.pages.fullscreen and not self.dual:
            # Windows capture can hold an old OpenGL frame. Expose the prompt
            # in the native window title after its flip for manual checks.
            label = ("Instructions", "Study", "Recognition", "Confidence", "Finish")[self.page]
            if self.page == 2:
                label += f" ({self.bits.bit_count()} of 4)"
            self.handle.set_caption(f"Studio probe | PsychoPy | {label}")
        if self.dual and scripted is None and self.pages.fullscreen:
            record(page=self.page, selected=self.bits.bit_count(), engine_open=self.win is not None)
        start = perf_counter()
        while True:
            if self.dual:
                QGuiApplication.processEvents()
                if not self.pages.view.isVisible():
                    raise Cancelled
            if self.handle is not None:
                self.handle.dispatch_events()
            self.check_exit()
            if self.pages.fullscreen:
                wanted = int(self.pages.view.winId()) if self.dual else self.handle._hwnd
                if self.foreground() != wanted:
                    raise Cancelled("Participant page lost focus.")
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
            raise Cancelled(f"Participant page {self.page} cancelled.")
        if "error" in self.keys:
            raise RuntimeError("QML failed to load an image.")

    def interrupt_with_own_window(self):
        # Simulate another foreground owner without switching to unrelated apps.
        self.pages.root.setProperty("covered", True)
        self.pages.view.showFullScreen()
        self.pages.view.raise_()
        self.pages.view.requestActivate()
        self.handle.dispatch_events()

    def begin_playback(self, interrupt, options, background):
        from PySide6.QtGui import QGuiApplication

        self.open_ms = 0
        if self.dual:
            if self.pages.fullscreen:
                self.pages.cover()
                self.check_exit()
                # Keep every participant page independent of the OpenGL session.
                started = perf_counter()
                self.engine.open_session(runtime_options=options)
                self.attach_window({})
                self.open_ms = ms(started, perf_counter())
                self.handle.switch_to()
                self.win.color = background
                self.win.clearBuffer()
                self.win.flip()
            self.pages.view.hide()
            QGuiApplication.processEvents()
            self.handle.activate()
            self.handle.dispatch_events()
        self.handle.switch_to()
        self.check_exit()
        self.win.mouseVisible = False
        if self.pages.fullscreen:
            self.handle.set_mouse_platform_visible(False)
            self.handle.push_handlers(on_deactivate=self.interrupt, on_close=self.interrupt)
        # Give the Windows compositor a few neutral flips to settle after changing
        # foreground windows. Keep this time in the measured handoff and still
        # run the entire normal engine warmup. Do not advance the stimulus plan.
        self.settle_ms = []
        if interrupt == "handoff":
            self.interrupt_with_own_window()
            if not self.interrupted:
                raise RuntimeError("Did not detect interrupted handoff.")
            raise Cancelled("Focus lost during the handoff.")
        if self.pages.fullscreen and self.dual:
            for _ in range(5):
                before = perf_counter()
                self.win.flip()
                self.settle_ms.append(ms(before, perf_counter()))
                self.check_exit()
                if self.interrupted:
                    raise Cancelled("Focus lost during the handoff.")
        self.handle.remove_handlers(**self.listeners)
        self.handle.push_handlers(on_key_press=self.playback_key)
        self.down.clear()
        self.focus("stream")
        if "stream" in self.focus_misses:
            raise RuntimeError("The presentation window did not acquire focus.")

    def finish_playback(self):
        if self.pages.fullscreen:
            self.handle.remove_handlers(on_deactivate=self.interrupt, on_close=self.interrupt)
        self.focus("offset")
        if self.pages.fullscreen and self.dual:
            # Replace the terminal fixation with the next handoff's matching background.
            self.win.flip()
        self.handle.remove_handlers(on_key_press=self.playback_key)
        self.check_exit()
        self.win.mouseVisible = True
        self.close_ms = 0
        if self.dual and self.pages.fullscreen:
            # Keep a solid Qt layer over the desktop while tearing down WGL.
            # Never accept answers behind a hidden fullscreen PsychoPy window.
            self.pages.cover()
            self.handle.switch_to()
            old_hwnd = self.handle._hwnd
            started = perf_counter()
            try:
                self.engine.close_session()
            finally:
                self.win = self.handle = None
            check_closed(old_hwnd)
            self.close_ms = ms(started, perf_counter())
            self.check_exit()
        else:
            self.handle.push_handlers(**self.listeners)
        self.show(2)

    def close(self):
        if self.win is not None:
            self.win.mouseVisible = True
        self.pages.view.close()
        if self.handle is not None and self.engine._window is not None:
            self.handle.switch_to()
            for texture in self.textures.values():
                texture.clearTextures()
            self.textures.clear()


def trial(display, root, spec, options, args, matched):
    from fpvs_studio.triggers.null_backend import NullBackend

    from .check_frames import check_frames, validate_counts
    from .screens import EXPECTED, update_mask

    interrupt = args.interrupt
    scripted = args.auto

    class ClockedNull(NullBackend):
        def __init__(self):
            self.first = None
            self.markers = []

        def send_trigger(self, code, *, frame_index=None, **kwargs):
            if frame_index == 0:
                self.first = perf_counter()
                if interrupt == "stream":
                    display.interrupt_with_own_window()
            if options["fullscreen"] and not interrupt:
                # Only sample the three existing null callbacks. No Qt calls here.
                if display.foreground() != display.handle._hwnd:
                    display.interrupt()
                display.cursor[f"marker{frame_index}"] = cursor_visible()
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
    display.cursor.clear()
    display.matched = matched
    if display.dual:
        display.pages.theme(matched)
    for page in (0, 1):
        display.show(page)
        while display.receive(keys) != "space":
            pass
    backend = ClockedNull()
    if not scripted and display.pages.fullscreen and not display.dual:
        display.handle.set_caption("Studio probe | PsychoPy | Sequence")
    start = perf_counter()
    display.begin_playback(interrupt, options, spec.display.background_color)
    acquired = perf_counter()
    audit = check_frames(display.win, display.pages.size) if args.check_draws else nullcontext()
    with audit as counts:
        summary = display.engine.run_condition(
            spec,
            root,
            runtime_options=options,
            trigger_backend=backend,
        )
    returned = perf_counter()
    if display.interrupted:
        raise Cancelled("Playback lost focus.")
    if summary.aborted:
        raise Cancelled("Playback cancelled.")
    if interrupt:
        raise RuntimeError("Did not detect interrupted playback.")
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
        matched=matched,
        open_ms=display.open_ms,
        close_ms=display.close_ms,
        settle_ms=display.settle_ms,
        onset_ms=display.engine.onset_ms,
        first_ms=round(intervals[0] * 1000, 3),
        warmup_over_25_ms=display.engine.warmup_outliers,
        total_ms=ms(start, ready),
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
    if counts is not None:
        metrics["draw_check"] = validate_counts(counts)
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
        cursor=display.cursor,
    )


def execute(args, root):
    from PySide6.QtGui import QGuiApplication

    from fpvs_studio.engines.psychopy_engine import PsychoPyEngine
    from fpvs_studio.engines.psychopy_loader import load_psychopy_modules
    from fpvs_studio.engines.psychopy_macos_display import create_macos_test_keyboard

    from .fixture import build_stream, make_cards
    from .screens import Pages

    class ProbeEngine(PsychoPyEngine):
        def _log_timing_diagnostics(self, run_spec, **data):
            # Read already collected flip stamps after playback, outside the timed loop.
            onset = data["stream_onset_interval_s"]
            self.onset_ms = None if onset is None else round(1000 * onset, 3)
            self.warmup_outliers = sum(t > 0.025 for t in data["warmup_intervals"])
            super()._log_timing_diagnostics(run_spec, **data)

    app = QGuiApplication([])
    app.setQuitOnLastWindowClosed(False)
    screen = app.primaryScreen()
    if screen.devicePixelRatio() != 1:
        raise RuntimeError("This Windows comparison requires 100% display scaling.")
    size = (800, 500) if args.small else (960, 600)
    if args.fullscreen:
        size = (screen.size().width(), screen.size().height())
    spec = build_stream(root, fullscreen=args.fullscreen)
    cards = make_cards(root)
    options = dict(
        fullscreen=args.fullscreen,
        windowed_size_px=size,
        experiment_test_mode=True,
        participant_number="0",
        strict_timing=False,
        strict_timing_warmup=False,
        timing_warmup_frames=240 if args.fullscreen else 12,
        display_index=0,
    )
    modules = load_psychopy_modules()
    create_macos_test_keyboard(modules.keyboard)
    started = perf_counter()
    engine = ProbeEngine()
    pages = None
    display = None
    try:
        deferred = args.fullscreen and args.mode == "dual"
        if not deferred:
            engine.open_session(runtime_options=options)
        opened = perf_counter()
        if args.fullscreen and not deferred:
            win = engine._require_window()
            check_surface(win.winHandle._hwnd, size)
            win.mouseVisible = True
            win.color = spec.display.background_color
            win.clearBuffer()
            win.flip()
        pages = Pages(cards, size, fullscreen=args.fullscreen)
        styles = [
            args.fullscreen and (not args.alternate or i % 2 == 0) for i in range(args.repeat)
        ]
        images = {}
        if args.mode == "single":
            variants = list(dict.fromkeys(styles))
            for i, matched in enumerate(variants):
                pages.theme(matched)
                prepared_images = pages.prepare(close=i + 1 == len(variants))
                images.update({(matched, k): v for k, v in prepared_images.items()})
                del prepared_images
            engine._require_window().winHandle.activate()
        prepared = perf_counter()
        display = Display(pages, engine, images)
        record(
            mode=args.mode,
            fullscreen=args.fullscreen,
            auto=args.auto,
            size=size,
            device=screen.name(),
            plan=hashlib.sha256(spec.model_dump_json().encode()).hexdigest(),
            qml_ms=ms(opened, prepared),
            engine_ms=None if deferred else ms(started, opened),
            setup_ms=ms(prepared, perf_counter()),
        )
        images.clear()
        for matched in styles:
            trial(display, root, spec, options, args, matched)
    finally:
        try:
            if display:
                display.close()
            elif pages:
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
    sizes = parser.add_mutually_exclusive_group()
    sizes.add_argument("--small", action="store_true")
    sizes.add_argument("--fullscreen", action="store_true")
    parser.add_argument("--alternate", action="store_true")
    parser.add_argument("--check-draws", action="store_true")
    parser.add_argument("--interrupt", choices=("handoff", "stream"))
    parser.add_argument("--auto", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    if args.check_draws and not args.fullscreen:
        parser.error("--check-draws requires --fullscreen.")
    if args.alternate and not args.fullscreen:
        parser.error("--alternate requires --fullscreen.")
    if args.interrupt and not (args.auto and args.fullscreen):
        parser.error("Use --fullscreen --auto for controlled interruption.")
    if sys.platform != "win32" or not 1 <= args.repeat <= 20:
        parser.error("Use Windows and 1 to 20 trials.")
    with TemporaryDirectory(prefix="studio-handoff-") as folder:
        root = Path(folder)
        for name in ("APPDATA", "LOCALAPPDATA", "HOME", "USERPROFILE"):
            path = root / name
            path.mkdir()
            os.environ[name] = str(path)
        os.environ["QSG_RENDER_LOOP"] = "basic"
        if args.fullscreen and args.mode == "dual":
            # Live pages use a raster surface independent of PsychoPy's GL context.
            os.environ["QT_QUICK_BACKEND"] = "software"
        try:
            execute(args, root)
        except Cancelled as exc:
            record(status="aborted", reason=str(exc))
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
