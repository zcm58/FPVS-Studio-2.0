"""Measure retained resources across visible, synthetic Windows QtPresenter visits.

Run with python -B -m scripts.participant_probe.soak from a source checkout.
Keep the desktop available. This exercise uses temporary cards, no study,
no PsychoPy playback or hardware output. Each cycle shows an instruction,
crosses the neutral covers and selects a picture. Escape on the final cycle
of every fifth visit exercises cancellation before a fresh launch. The last
visit always completes. Compare early and late samples after warmup. Windows
process counters do not measure GPU memory, panel timing or physical inputs.
"""

from __future__ import annotations

import argparse
import ctypes as ct
import faulthandler
import gc
import json
import logging
import os
import platform
import sys
from concurrent.futures import Future, ThreadPoolExecutor
from ctypes import wintypes as wt
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fpvs_studio.engines.base import ResolvedTaskStep
    from fpvs_studio.gui.participant_playback import QtPresenter


class _Memory(ct.Structure):
    """Win32 PROCESS_MEMORY_COUNTERS_EX."""

    _fields_ = [
        ("cb", wt.DWORD),
        ("faults", wt.DWORD),
        *((field, ct.c_size_t) for field in (
            "peak_working_set", "working_set", "peak_paged_pool", "paged_pool",
            "peak_nonpaged_pool", "nonpaged_pool", "pagefile", "peak_pagefile", "private",
        )),
    ]


def _resources() -> dict[str, int]:
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    process = wt.HANDLE(-1)
    memory = _Memory(cb=ct.sizeof(_Memory))
    handles = wt.DWORD()
    if not kernel.K32GetProcessMemoryInfo(process, ct.byref(memory), memory.cb):
        raise ct.WinError(ct.get_last_error())
    if not kernel.GetProcessHandleCount(process, ct.byref(handles)):
        raise ct.WinError(ct.get_last_error())
    gui = ct.WinDLL("user32", use_last_error=True).GetGuiResources
    return {
        "private_bytes": memory.private, "working_set_bytes": memory.working_set,
        "peak_working_set_bytes": memory.peak_working_set, "handles": handles.value,
        "gdi": gui(process, 0), "user": gui(process, 1),
    }


def _record(**data: object) -> None:
    logging.getLogger("studio.soak").info("SOAK %s", json.dumps(data, sort_keys=True))


def _pictures(root: Path) -> ResolvedTaskStep:
    from fpvs_studio.engines.base import ResolvedTaskItem, ResolvedTaskStep

    from .fixture import make_cards

    make_cards(root)
    folder = root / "stimuli" / "task-assets" / "memory"
    folder.mkdir(parents=True)
    items = []
    for name in ("leaf", "moon", "mug", "sun"):
        file = folder / f"{name}.png"
        file.write_bytes((root / "cards" / file.name).read_bytes())
        items.append(ResolvedTaskItem(
            name, image_path=file.relative_to(root).as_posix(), selectable=True,
        ))
    return ResolvedTaskStep(
        "memory", "pictures", "choice_grid", response_kind="single_choice",
        body="Select the leaf.", items=tuple(items), columns=2, timeout_s=5,
    )


def _visit(
    presenter: QtPresenter, size: tuple[int, int], root: Path,
    step: ResolvedTaskStep, cycles: int, cancel: bool,
) -> None:
    """Only the presentation worker touches the synchronous API."""
    try:
        if presenter.open({"fullscreen": False, "windowed_size_px": size}) != size:
            raise RuntimeError("Unexpected presentation size.")
        for index in range(cycles):
            if presenter.show_text(
                heading="Picture selection", body="Watch for the leaf.",
                countdown_seconds=0.1, continue_key=None, continue_prompt=None,
            ):
                raise RuntimeError("Unexpected interruption during instructions.")
            presenter.cover()
            presenter.hide()
            presenter.cover()
            answer = presenter.show_task(step, root)
            interrupted = cancel and index == cycles - 1
            if (
                answer.timed_out or answer.aborted != interrupted
                or answer.selected_item_ids != (() if interrupted else ("leaf",))
                or answer.displayed_item_ids != tuple(item.item_id for item in step.items)
            ):
                raise RuntimeError(f"Unexpected result at cycle {index + 1}: {answer}")
    finally:
        presenter.close()


def _drive(
    future: Future[None], presenter: QtPresenter, cycles: int, cancel: bool,
) -> dict[str, float]:
    """Deliver input only to the probe's own armed Qt windows."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    from fpvs_studio.gui.participant_input import TaskView

    count = 0
    started = previous = perf_counter()
    longest_gap = 0.0
    while not future.done():
        QTest.qWait(5)
        now = perf_counter()
        longest_gap = max(longest_gap, now - previous)
        previous = now
        stage = presenter._stage
        if not stage or not stage._ready or not isinstance(stage._view, TaskView):
            continue
        view = stage._view
        count += 1
        if cancel and count == cycles:
            QTest.keyClick(view, Qt.Key.Key_Escape)
        else:
            item = next(
                child for child in view.rootObject().childItems()
                if child.objectName() == "option-leaf"
            )
            center = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
            QTest.mouseClick(
                view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                center.toPoint(),
            )
    future.result()
    if count != cycles:
        raise RuntimeError(f"Expected {cycles} picture responses, observed {count}.")
    return {
        "elapsed_ms": round((perf_counter() - started) * 1000, 1),
        "longest_gui_poll_gap_ms": round(longest_gap * 1000, 1),
    }


def _run(root: Path, args: argparse.Namespace) -> None:
    import PySide6
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtQuick import QQuickWindow
    from PySide6.QtWidgets import QApplication

    from fpvs_studio.gui.participant_playback import QtPresenter, _Stage
    from fpvs_studio.gui.update_lifecycle import update_lifecycle

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    if app.platformName() != "windows":
        raise RuntimeError("Use the native Windows Qt platform.")
    screen = app.primaryScreen()
    ratio = screen.devicePixelRatio()
    size = (round(960 * ratio), round(600 * ratio))
    lifecycle = update_lifecycle(app)
    step = _pictures(root)
    baseline = _resources()
    _record(
        phase="start", python=platform.python_version(), qt=PySide6.__version__,
        platform=platform.platform(), display=screen.name(), scale=ratio, window_px=size,
        visits=args.visits, cycles_per_visit=args.cycles, **baseline,
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        for visit in range(1, args.visits + 1):
            cancel = visit % 5 == 0 and visit < args.visits
            presenter = QtPresenter({})
            future = pool.submit(_visit, presenter, size, root, step, args.cycles, cancel)
            results = _drive(future, presenter, args.cycles, cancel)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
            windows = sum(isinstance(w, QQuickWindow) for w in app.allWindows())
            stages = len(lifecycle.findChildren(_Stage))
            resources = _resources()
            _record(
                phase="visit", visit=visit, cancelled=cancel, windows=windows,
                stages=stages, **results, **resources,
            )
            if windows or stages:
                raise RuntimeError("Participant window or stage retained after close.")
            if resources["private_bytes"] - baseline["private_bytes"] > 1024**3:
                raise RuntimeError("Private memory grew by more than 1 GiB. Stop and investigate.")
    gc.collect()
    app.processEvents()
    _record(phase="after_gc", **_resources())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--visits", type=int, default=12, help="fresh presenter launches, 1-60")
    parser.add_argument("--cycles", type=int, default=3, help="picture responses per visit, 1-20")
    args = parser.parse_args()
    if sys.platform != "win32" or os.environ.get("QT_QPA_PLATFORM", "windows") != "windows":
        parser.error("Use a visible Windows desktop.")
    if not 1 <= args.visits <= 60 or not 1 <= args.cycles <= 20:
        parser.error("Use 1-60 visits and 1-20 cycles.")
    logger = logging.getLogger("studio.soak")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.addHandler(logging.StreamHandler(sys.stdout))
    with TemporaryDirectory(prefix="studio-presenter-") as folder:
        root = Path(folder)
        os.environ["FPVS_STUDIO_SETTINGS_PATH"] = str(root / "settings.json")
        os.environ["XDG_CONFIG_HOME"] = str(root / "config")
        os.environ["QML_DISABLE_DISK_CACHE"] = "1"
        faulthandler.dump_traceback_later(300, exit=True)
        try:
            _run(root, args)
        finally:
            faulthandler.cancel_dump_traceback_later()


if __name__ == "__main__":
    main()
