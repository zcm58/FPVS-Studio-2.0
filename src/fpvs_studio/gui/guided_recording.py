"""Worker calls for the guided test. No Qt objects or device access."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fpvs_studio.gui.bench_simulation import make_check, make_test
from fpvs_studio.support.storage import support_directory
from fpvs_studio.tools.detector_calibration import Calibration, calibrate
from fpvs_studio.tools.timing_analysis import analyze_timing
from fpvs_studio.tools.timing_criteria import LabCriteria
from fpvs_studio.tools.timing_logs import read_object
from fpvs_studio.tools.timing_review import history_path


@dataclass(frozen=True)
class GuidedResult:
    report: Path
    summary: dict[str, Any]


def practice_check() -> Calibration:
    """Only the displayed trace and detected levels leave the temporary folder."""
    with TemporaryDirectory(prefix="fpvs-check-") as folder:
        return calibrate(make_check(Path(folder)))


def _analyze(
    source: Path,
    recording: Path,
    calibration: Calibration,
    criteria: LabCriteria,
    *,
    simulated: bool,
) -> GuidedResult:
    if not calibration.ok or calibration.active_low is None:
        raise ValueError("Repeat the detector check before analyzing a timed run.")
    manifest = read_object(source / "timing.json")
    if manifest.get("mode") != ("synthetic" if simulated else "bench"):
        raise ValueError("Use the matching test folder and recording. Repeat the test if needed.")
    if not simulated and manifest.get("operator_confirmed") is not True:
        raise ValueError("Repeat the test with real markers enabled.")
    output = None
    if simulated:
        output = support_directory().parent / "timing-validation" / "simulations" / "practice"
    path = analyze_timing(
        source,
        bdf=recording,
        channel=calibration.channel,
        detector_mask=calibration.detector_mask or 0x0400,
        active_low=calibration.active_low,
        detector_threshold=calibration.detector_threshold,
        criteria=criteria,
        calibration=calibration,
        output=output,
        history=None if simulated else history_path(),
    )
    return GuidedResult(path, read_object(path.parent / "summary.json"))


def practice_result(cycles: int, calibration: Calibration, criteria: LabCriteria) -> GuidedResult:
    """Run the same analysis as a hardware test with explicitly synthetic data."""
    with TemporaryDirectory(prefix="fpvs-simulation-") as folder:
        source, recording = make_test(Path(folder), cycles)
        return _analyze(source, recording, calibration, criteria, simulated=True)


def recorded_result(
    source: Path, recording: Path, check: Path, calibration: Calibration, criteria: LabCriteria
) -> GuidedResult:
    if recording.resolve() == check.resolve() or (check.exists() and recording.samefile(check)):
        raise ValueError("That is the calibration file. Select the new timed recording.")
    if check.suffix.casefold() != recording.suffix.casefold():
        raise ValueError("Use the same file format for the calibration and timed recording.")
    return _analyze(source, recording, calibration, criteria, simulated=False)
