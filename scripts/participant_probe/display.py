"""Participant windows, input ownership and the reversible Qt/PsychoPy handoff."""

from __future__ import annotations

import ctypes
from time import perf_counter, sleep

from .desktop import check_closed, check_hidden, check_surface, cursor_visible
from .diagnostics import Cancelled, ms, record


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
        if qt and self.pages.fullscreen and where == "page0":
            # Windows may activate a probe launched in the background after
            # its first swap. Wait before the instructions, never in a stream.
            from .screens import wait_until

            wait_until(
                lambda: self.foreground() == expected and self.pages.view.isActive(),
                "Activate the fullscreen Qt Quick instructions before starting the probe.",
            )
            self.pages.discard_previous()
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
