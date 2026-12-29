"""Lab limits are explicit, per acquisition, and never certify mock evidence."""

from __future__ import annotations

import csv
import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

import pytest
from tests.unit.timing_examples import synthetic

from fpvs_studio.tools.timing_analysis import analyze_timing
from fpvs_studio.tools.timing_criteria import LabCriteria, assess
from fpvs_studio.tools.timing_export import export_validation
from fpvs_studio.tools.timing_logs import Row, read_object

LIMITS = LabCriteria(max_delay_ms=5, max_jitter_ms=1)


@pytest.fixture
def recorded(tmp_path: Path) -> Row:
    """Only exercise the recorded branch with an isolated synthetic file."""
    root = tmp_path / "bench"
    bdf = synthetic(root, host_backend="serial")
    manifest = root / "timing.json"
    data = read_object(manifest)
    data["runs"][0]["geometry"] = {"width_px": 80}
    data.update(
        mode="bench",
        operator_confirmed=True,
        backend="serial",
        recording_backend="serial",
    )
    manifest.write_text(json.dumps(data), encoding="utf-8")
    report = analyze_timing(root, bdf=bdf)
    return read_object(report.parent / "summary.json")


@pytest.mark.parametrize("problem", ["status", "code", "frame_index", "backend_name", "missing"])
def test_host_conflict_keeps_receiver_measurements_but_requires_review(tmp_path, recorded, problem):
    root = tmp_path / "bench"
    path = root / "detail" / "trigger_log.csv"
    with path.open(newline="") as stream:
        rows = list(csv.reader(stream))
    if problem == "missing":
        rows.pop()
    else:
        rows[2][rows[0].index(problem)] = {
            "status": "error", "code": "12", "frame_index": "81", "backend_name": "null",
        }[problem]
    with path.open("w", newline="") as stream:
        csv.writer(stream).writerows(rows)
    report = analyze_timing(root, bdf=root / "synthetic.bdf", criteria=LIMITS)
    result = read_object(report.parent / "summary.json")
    run = result["runs"][0]
    assert run["receiver"]["delay_ms"] == recorded["runs"][0]["receiver"]["delay_ms"]
    assert any("host" in warning.lower() for warning in run["warnings"])
    assert run["assessment"]["color"] == "amber"


@pytest.mark.parametrize(
    "options",
    [
        {"max_delay_ms": -1},
        {"max_jitter_ms": float("inf")},
        {"max_delay_ms": float("nan")},
        {"max_jitter_ms": True},
        {"max_edge_errors": 0.5},
        {"max_long_frames": -1},
        {"max_edge_errors": False},
    ],
)
def test_invalid_limits(options: Row) -> None:
    with pytest.raises(ValueError):
        LabCriteria(**options)


def test_no_implicit_timing_limit_and_inclusive_absolute_comparison(recorded: Row) -> None:
    assert "assessment" not in recorded
    run = recorded["runs"][0]
    delay = run["receiver"]["delay_ms"]
    delay.update(mean=-5.0, sd=1.0)
    assess(recorded, LabCriteria())
    assert recorded["assessment"]["color"] == "amber"
    assert "limits" in recorded["assessment"]["message"]
    assess(recorded, LIMITS)
    assert recorded["assessment"]["color"] == "green"
    assert run["assessment"] == recorded["assessment"]
    assert recorded["criteria"] == asdict(LIMITS)
    delay.update(mean=-5.01, sd=1.2)
    assess(recorded, LIMITS)
    assert run["assessment"]["color"] == "red"
    assert len(run["assessment"]["issues"]) == 2
    assert delay["mean"] == -5.01  # signed value is preserved


@pytest.mark.parametrize(
    "change, expected",
    [
        ("incomplete", "amber"),
        ("warning", "amber"),
        ("chatter", "amber"),
        ("optical_gap", "amber"),
        ("unmatched_pair", "amber"),
        ("one_pair", "amber"),
        ("software", "amber"),
        ("unconfirmed", "amber"),
        ("trigger", "red"),
        ("edges", "red"),
        ("frames", "red"),
        ("waveform", "amber"),
        ("alternation", "amber"),
    ],
)
def test_timing_mean_alone_cannot_pass(recorded: Row, change: str, expected: str) -> None:
    run = recorded["runs"][0]
    receiver = run["receiver"]
    if change == "incomplete":
        run["software"]["valid_count"] -= 1
    elif change == "warning":
        run["warnings"] = ["Check the rate."]
    elif change == "chatter":
        receiver["possible_chatter_count"] = 1
    elif change == "optical_gap":
        receiver["optical_gap_count"] = 1
    elif change == "unmatched_pair":
        receiver["delay_ms"]["n"] = 2
    elif change == "one_pair":
        receiver["delay_ms"].update(n=1, sd=None)
    elif change == "software":
        run["evidence"] = "software-only"
    elif change == "unconfirmed":
        recorded["configuration"]["operator_confirmed"] = False
    elif change == "trigger":
        receiver["code_sequence_match"] = False
    elif change == "edges":
        receiver.update(extra_edge_count=1, unmatched_edge_count=1)
    elif change == "frames":
        run["software"]["long_count"] = 1
    elif change == "waveform":
        run.pop("receiver")
        run["waveform"] = {"trigger_count": 4, "code_sequence_match": True}
    elif change == "alternation":
        recorded["configuration"]["marker"]["pattern"] = "alternation"
    assess(recorded, LIMITS)
    assert recorded["assessment"]["color"] == expected
    assert recorded["assessment"]["message"]


def test_separate_runs_and_count_limits(recorded: Row) -> None:
    a = recorded["runs"][0]
    b = deepcopy(a)
    recorded["runs"].append(b)
    b["receiver"].update(extra_edge_count=2, unmatched_edge_count=1)
    b["software"]["long_count"] = 1
    assess(recorded, LabCriteria(5, 1, 1, 2))
    assert recorded["assessment"]["color"] == "red"
    assert a["assessment"]["color"] == "green"
    assert b["assessment"]["color"] == "red"
    assert "Run 2" in recorded["assessment"]["issues"][0]
    assess(recorded, LabCriteria(5, 1, 1, 3))
    assert recorded["assessment"]["color"] == "green"
    b["state"] = "cancelled"
    assess(recorded, LabCriteria(5, 1, 1, 3))
    assert recorded["assessment"]["color"] == "amber"


def test_simulation_and_software_only_never_report_hardware_success(tmp_path: Path) -> None:
    root = tmp_path / "simulation"
    bdf = synthetic(root)
    demo = analyze_timing(root, bdf=bdf, criteria=LIMITS, history=tmp_path / "history.json")
    demo_data = read_object(demo.parent / "summary.json")
    assert demo_data["assessment"]["color"] == "amber"
    text = demo.read_text(encoding="utf-8")
    assert "Simulation only" in text and "repeat the guided test" in text
    assert not (tmp_path / "history.json").exists()
    assert not (export_validation(demo).parent / "Methods.txt").exists()
    manifest = root / "timing.json"
    data = read_object(manifest)
    data["mode"] = "test"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    result = analyze_timing(root, criteria=LIMITS)
    assert "Hardware timing unverified" in result.read_text(encoding="utf-8")


def test_report_html_and_export_record_limits_and_preserve_input(
    recorded: Row,
    tmp_path: Path,
) -> None:
    folder = tmp_path / "bench"
    bdf = folder / "synthetic.bdf"
    previous = (folder / "analysis" / "summary.json").read_bytes()
    limits = LabCriteria(max_delay_ms=3, max_jitter_ms=1)
    html = analyze_timing(folder, bdf=bdf, criteria=limits)
    assert (folder / "analysis" / "summary.json").read_bytes() == previous
    assert "assessment" not in recorded
    text = html.read_text(encoding="utf-8")
    assert "Absolute mean delay 3 ms" in text and "Check failed" in text
    pdf = export_validation(html)
    assert pdf.read_bytes().startswith(b"%PDF-")
    data = read_object(pdf.parent / "summary.json")
    assert data["criteria"] == asdict(limits)
    assert data["assessment"]["color"] == "red"
    assert "flagged" in (pdf.parent / "Methods.txt").read_text(encoding="utf-8")
