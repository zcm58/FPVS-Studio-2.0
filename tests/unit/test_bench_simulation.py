"""The training path exercises the regular file readers without any hardware."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fpvs_studio.gui.bench_simulation import make_check, make_test
from fpvs_studio.tools.detector_calibration import calibrate
from fpvs_studio.tools.timing_analysis import analyze_timing
from fpvs_studio.tools.timing_review import methods


@pytest.mark.parametrize("cycles", [12, 120])
def test_simulated_check_and_full_analysis(tmp_path: Path, cycles: int) -> None:
    check = make_check(tmp_path)
    calibration = calibrate(check)
    assert calibration.ok and calibration.active_low is False
    assert calibration.dark_level == 0.3 and calibration.white_level == 4.7
    assert calibration.detector_threshold == 2.5

    folder, recording = make_test(tmp_path, cycles)
    assert recording.parent == folder and folder != check.parent
    history = tmp_path / "history.json"
    html = analyze_timing(
        folder,
        bdf=recording,
        active_low=calibration.active_low,
        detector_threshold=calibration.detector_threshold,
        history=history,
    )
    result = json.loads((html.parent / "summary.json").read_text(encoding="utf-8"))
    assert result["evidence"] == "synthetic"
    assert result["configuration"]["operator_confirmed"] is False
    assert result["configuration"]["standard_cycles"] == cycles
    assert not history.exists() and not methods(result) and "comparison" not in result
    assert "synthetic" in html.read_text(encoding="utf-8")
    (run,) = result["runs"]
    assert run["evidence"] == "synthetic" and not run["warnings"]
    assert run["software"]["valid_count"] == cycles * 100
    assert run["software"]["long_count"] == 0
    receiver = run["receiver"]
    assert receiver["code_sequence_match"] and receiver["trigger_count"] == cycles + 1
    assert receiver["matched_edge_count"] == 2 * cycles
    assert receiver["extra_edge_count"] == receiver["unmatched_edge_count"] == 0
    assert receiver["delay_ms"]["n"] == cycles
    assert receiver["delay_ms"]["mean"] == pytest.approx(1000 / 120)
    assert 0.68 < receiver["delay_ms"]["sd"] < 0.72


def test_retraining_never_replaces_a_previous_file(tmp_path: Path) -> None:
    root = tmp_path / "training"
    with pytest.raises(ValueError):
        make_test(root, 8)
    assert not root.exists()
    check = make_check(root)
    folder, recording = make_test(root, 12)
    assert check.is_relative_to(root) and recording.is_relative_to(root)
    assert not list(folder.glob(".fpvs-bench-*"))
    assert make_check(root) != check
    assert make_test(root, 12)[0] != folder
    assert check.is_file() and recording.is_file()
