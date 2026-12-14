"""Observe only the probe's own Windows surfaces. No display capture or input injection."""

from __future__ import annotations

import ctypes
from ctypes import wintypes as wt


class _CursorInfo(ctypes.Structure):
    _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD), ("cursor", wt.HANDLE), ("pos", wt.POINT)]


def cursor_visible():
    info = _CursorInfo()
    info.size = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetCursorInfo(ctypes.byref(info)):
        raise ctypes.WinError()
    return bool(info.flags & 1 and info.cursor)


def check_surface(hwnd, size):
    """Primary screen is at (0, 0) in physical pixels at the required 100% scale."""
    api = ctypes.windll.user32
    handle = wt.HWND(hwnd)
    bounds = wt.RECT()
    origin = wt.POINT()
    if not api.GetClientRect(handle, ctypes.byref(bounds)) or not api.ClientToScreen(
        handle, ctypes.byref(origin)
    ):
        raise ctypes.WinError()
    if (
        not api.IsWindowVisible(handle)
        or api.IsIconic(handle)
        or (origin.x, origin.y) != (0, 0)
        or (bounds.right, bounds.bottom) != size
    ):
        raise RuntimeError(
            "A presentation window is minimized or does not cover the primary display."
        )


def check_hidden(hwnd):
    """Focus alone cannot tell us whether a competing fullscreen surface is still mapped."""
    if ctypes.windll.user32.IsWindowVisible(wt.HWND(hwnd)):
        raise RuntimeError("The inactive fullscreen window is still visible.")


def check_closed(hwnd):
    """Verify native destruction even if the graphics backend suppressed a close error."""
    if ctypes.windll.user32.IsWindow(wt.HWND(hwnd)):
        raise RuntimeError("PsychoPy's fullscreen window survived session shutdown.")
