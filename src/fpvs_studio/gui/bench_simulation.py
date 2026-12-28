"""Offline training files for the guided Photodiode Test. No display or device calls."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from tempfile import mkdtemp

from fpvs_studio.core.compiler import compile_run_spec
from fpvs_studio.core.optical_marker import OpticalSettings, compile_marker, preview_steps
from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.gui.standard_bench import standard_inputs, standard_notes
from fpvs_studio.runtime.timing_bench import write_plan

_RATE = 1200
_REFRESH = 120
_SAMPLES_PER_FRAME = _RATE // _REFRESH


def _new_folder(root: Path, kind: str) -> Path:
    directory = filesystem_path(root)
    directory.mkdir(parents=True, exist_ok=True)
    # Keep the user-facing path free of the Windows extended namespace.
    created = Path(mkdtemp(prefix=f"simulated-{kind}-", dir=directory))
    return root / created.name


def _samples(path: Path, codes: bytearray, bright: bytearray) -> Path:
    # Fixed, small analog ripple keeps the exercise repeatable. The plateaus have
    # medians of 0.3 and 4.7 in arbitrary detector units.
    levels = (("0.30", "0.32", "0.30", "0.28"), ("4.70", "4.72", "4.70", "4.68"))
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("sample", "hz", "code", "detector"))
        for i, (code, state) in enumerate(zip(codes, bright, strict=True)):
            writer.writerow((i, _RATE, code, levels[state][i % 4]))
    return path


def make_check(root: Path) -> Path:
    """Generate one full check train with a quiet margin on both sides."""
    path = _new_folder(root, "check") / "simulated-check.csv"
    bright = bytearray(_RATE // 2)
    for level, seconds in preview_steps("auto"):
        bright.extend(bytes([int(level)]) * (seconds * _RATE))
    bright.extend(bytes(_RATE // 2))
    return _samples(path, bytearray(len(bright)), bright)


def make_test(root: Path, cycles: int) -> tuple[Path, Path]:
    """Create matching synthetic Studio logs and samples in a fresh training folder."""
    notes = standard_notes(cycles)
    folder = _new_folder(root, "bench")
    with standard_inputs(folder, cycles) as (project, inputs):
        run = compile_run_spec(
            project, project_root=inputs, refresh_hz=_REFRESH, run_id="simulated-oddball"
        )
    marker = OpticalSettings(pattern="oddball")
    info = write_plan(folder / "plan-000.csv", run, marker)
    frames = run.display.total_frames
    info.update(state="completed", completed_frames=frames, measured_refresh_hz=_REFRESH)
    detail = folder / "detail"
    detail.mkdir()
    with (detail / "frame_intervals.csv").open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(("run_id", "frame_index", "interval_s"))
        writer.writerows((run.run_id, i, 1 / _REFRESH) for i in range(frames))

    lead = run.pre_stream_fixation_frames * _SAMPLES_PER_FRAME
    codes = bytearray(lead + frames * _SAMPLES_PER_FRAME + _RATE // 2)
    bright = bytearray(len(codes))
    with (detail / "trigger_log.csv").open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ("run_id", "frame_index", "time_s", "code", "label", "backend_name", "status")
        )
        for event in run.trigger_events:
            frame = event.frame_index
            writer.writerow(
                (
                    run.run_id,
                    frame,
                    frame / _REFRESH,
                    event.code,
                    event.label,
                    "synthetic",
                    "synthetic",
                )
            )
            start = lead + frame * _SAMPLES_PER_FRAME
            codes[start : start + _SAMPLES_PER_FRAME] = bytes([event.code]) * _SAMPLES_PER_FRAME

    # Delay light independently of the code by 9, 10 or 11 samples, averaging
    # one display frame (8.333 ms) in both standard tests.
    width = marker.pulse_frames * _SAMPLES_PER_FRAME
    for i, pulse in enumerate(compile_marker(run, marker).onsets):
        start = lead + pulse.frame_index * _SAMPLES_PER_FRAME + 9 + i % 3
        bright[start : start + width] = b"\x01" * width
    recording = _samples(folder / "simulated-recording.csv", codes, bright)
    manifest = {
        "schema": "fpvs-timing/1",
        "mode": "synthetic",
        "operator_confirmed": False,
        "state": "completed",
        "notes": notes,
        "display": {"psychopy_measured_hz": _REFRESH},
        "marker": marker.model_dump(mode="json"),
        "runs": [info],
    }
    with (folder / "timing.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2, allow_nan=False)
    return folder, recording
