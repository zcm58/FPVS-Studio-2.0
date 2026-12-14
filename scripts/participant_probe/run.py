"""Windows synthetic transition comparison. Run as python -m scripts.participant_probe.run."""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from .desktop import check_surface
from .diagnostics import Cancelled, ProbeEngine, ms, play_condition, record
from .display import Display


def trial(display, root, spec, options, args, matched):
    from .screens import EXPECTED, update_mask

    scripted = args.auto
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
    metrics = play_condition(display, root, spec, options, args)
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

    from fpvs_studio.engines.psychopy_loader import load_psychopy_modules
    from fpvs_studio.engines.psychopy_macos_display import create_macos_test_keyboard
    from fpvs_studio.runtime.preflight import preflight_run_spec

    from .fixture import build_stream, make_cards
    from .screens import Pages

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
        verify_refresh_rate=args.fullscreen,
    )
    modules = load_psychopy_modules()
    create_macos_test_keyboard(modules.keyboard)
    started = perf_counter()
    engine = ProbeEngine()
    pages = None
    display = None
    try:
        # One explicit launch check covers every repetition, even when the live
        # Qt route must retire the native playback window between conditions.
        preflight_run_spec(root, spec, engine=engine, runtime_options=options)
        checked = perf_counter()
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
            preflight_ms=ms(started, checked),
            measured_hz=engine.measured_hz,
            engine_ms=None if deferred else ms(checked, opened),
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
        # Both routes use the same Qt raster surface. A D3D view can keep the
        # driver's shader cache locked past cleanup of the temporary profile.
        os.environ["QT_QUICK_BACKEND"] = "software"
        try:
            execute(args, root)
        except Cancelled as exc:
            record(status="aborted", reason=str(exc))
            return 2
    record(status="finished")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
