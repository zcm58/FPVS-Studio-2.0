"""Independent updater entry point; worker and packaging modes never import Qt."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from fpvs_studio import APP_NAME, IS_PREVIEW, __version__
from fpvs_studio.updates.helper_protocol import PROTOCOL_VERSION


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"{APP_NAME} Maintenance")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--review", choices=("repair", "uninstall", "reset"))
    mode.add_argument("--stdio", action="store_true")
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--packaging-check", type=Path, metavar="REPORT_JSON")
    mode.add_argument("--gui-smoke", type=Path, metavar="REPORT_JSON")
    args = parser.parse_args(argv)
    if IS_PREVIEW and (args.stdio or args.apply):
        parser.error("Preview cannot apply production updates.")
    if args.packaging_check is not None:
        args.packaging_check.write_text(
            json.dumps(
                {
                    "version": __version__,
                    "preview": IS_PREVIEW,
                    "frozen": bool(getattr(sys, "frozen", False)),
                    "protocol_version": PROTOCOL_VERSION,
                    "gui_loaded": any(
                        name.startswith("PySide6") or name.startswith("fpvs_studio.gui.")
                        for name in sys.modules
                    ),
                }
            ),
            encoding="utf-8",
        )
        return 0

    from fpvs_studio.updates.helper_service import serve_stdio

    if args.stdio:
        return serve_stdio()

    from fpvs_studio.updates.helper_client import installer_updates_supported
    from fpvs_studio.updates.helper_runtime import (
        helper_command,
        is_staged_helper,
        spawn_helper_command,
    )

    # The Start Menu launches the installed copy. Move execution outside the app
    # directory before showing a window so setup can replace this helper as well.
    startup_error: Exception | None = None
    try:
        if installer_updates_supported() and not args.gui_smoke and not is_staged_helper():
            if args.apply:
                raise RuntimeError("An install handoff must use the staged updater.")
            review = ["--review", args.review] if args.review else []
            spawn_helper_command(helper_command(*review))
            return 0
    except Exception as error:
        logging.getLogger(__name__).exception("updater_start_failed")
        startup_error = error

    from fpvs_studio.gui.updater_window import run_updater_gui

    if args.review:
        return run_updater_gui(review=args.review, startup_error=startup_error)
    return run_updater_gui(
        apply_mode=args.apply, smoke_report=args.gui_smoke, startup_error=startup_error
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
