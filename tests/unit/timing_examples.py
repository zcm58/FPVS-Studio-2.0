"""Build small synthetic timing reports for documentation, without a display or device."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.conftest import _build_project, _populate_project_root
from tests.unit.test_biosemi import DARK, RATE, example, write_fixture

from fpvs_studio.core.compiler import compile_run_spec
from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.runtime.timing_bench import write_plan
from fpvs_studio.tools.timing_analysis import analyze_timing


def synthetic(
    root: Path, *, alternating: bool = False, cycles: int = 3, host_backend: str = "synthetic"
) -> Path:
    """Oddball pulses, or alternation with a two-transition dropout."""
    root.mkdir()
    project = _build_project("synthetic", "Synthetic", condition_count=1)
    project.settings.fixation_task.enabled = False
    project.conditions[0].oddball_cycle_repeats_per_sequence = cycles
    _populate_project_root(root, project)
    spec = compile_run_spec(project, project_root=root, refresh_hz=120, run_id="synthetic-01")
    marker = OpticalSettings(pattern="alternation" if alternating else "oddball")
    info = write_plan(root / "plan-000.csv", spec, marker)
    frames = info["expected_frames"]
    info.update(state="completed", completed_frames=frames, measured_refresh_hz=120)
    manifest = {
        "schema": "fpvs-timing/1",
        "state": "completed",
        "mode": "synthetic",
        "display": {"psychopy_measured_hz": 120},
        "marker": marker.model_dump(),
        "runs": [info],
    }
    (root / "timing.json").write_text(json.dumps(manifest), encoding="utf-8")
    detail = root / "detail"
    detail.mkdir()
    with (detail / "frame_intervals.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["run_id", "frame_index", "interval_s"])
        for i in range(frames):
            writer.writerow([spec.run_id, i, 0.025 if alternating and i == 99 else 1 / 120])
    with (detail / "trigger_log.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["run_id", "frame_index", "time_s", "code", "label", "backend_name", "status"]
        )
        for t in spec.trigger_events:
            writer.writerow(
                [
                    spec.run_id,
                    t.frame_index,
                    t.frame_index / 120,
                    t.code,
                    t.label,
                    host_backend,
                    "synthetic" if host_backend == "synthetic" else "sent",
                ]
            )
    bdf = root / "synthetic.bdf"
    if alternating:
        words = [DARK] * (100 + round(frames * RATE / 120))
        for i in range(0, frames, 2):
            if i != 100:
                for j in range(108 + round(i * RATE / 120), 108 + round((i + 1) * RATE / 120)):
                    words[j] = 0
        for t in spec.trigger_events:
            sample = 100 + round(t.frame_index * RATE / 120)
            for j in range(sample, sample + 16):
                words[j] |= t.code
        write_fixture(bdf, words)
    else:
        example(bdf, cycles=cycles)
    return bdf


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        for name in ("oddball", "alternation"):
            recording = synthetic(Path(tmp) / name, alternating=name == "alternation")
            analyze_timing(recording.parent, bdf=recording, output=Path(sys.argv[1]) / name)
