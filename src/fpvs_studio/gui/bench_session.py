"""Ephemeral choices shared by the steps of one workstation's bench wizard."""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING

from fpvs_studio.core.optical_marker import OpticalSettings

if TYPE_CHECKING:
    from fpvs_studio.tools.detector_calibration import Calibration


@dataclass
class BenchSession:
    cycles: int | None = 12
    patch: OpticalSettings | None = None
    display: str = ""
    calibrated_screen: str = ""
    calibration: Calibration | None = None
    guided: bool = False
    check_file: Path | None = None
    recording_folder: Path | None = None
    companion_file: str = ""
    companion_root: str = ""
    started: float = 0
    result_folder: Path | None = None
    live: bool = False

    def begin(
        self, name: str, companion: str, display: str, patch: OpticalSettings, *, live: bool
    ) -> None:
        self.live = live
        self.companion_file = name if live else ""
        self.companion_root = companion
        self.started = time.time()
        self.result_folder = None
        self.patch = patch
        self.display = display

    def find_recording(self) -> Path | None:
        """Companion supplies a basename only. Never scan for another operator's newest file."""
        name = self.companion_file
        file = PureWindowsPath(name)
        if (
            file.name != name
            or ":" in name
            or file.is_reserved()
            or file.suffix.casefold() not in {".bdf", ".csv"}
        ):
            return None
        root = self.recording_folder or Path(self.companion_root)
        if not root.is_absolute():
            return None
        try:
            path = root / name
            if path.is_symlink() or not path.is_file():
                return None
            before = path.stat()
            if not before.st_size or before.st_mtime < self.started - 2:
                return None
            time.sleep(0.5)
            after = path.stat()
            if (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns):
                return path
        except OSError:
            pass
        return None
