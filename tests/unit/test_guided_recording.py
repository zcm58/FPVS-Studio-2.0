"""Exercise guided worker calls with isolated files and no recorder, GUI or display."""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path

import pytest
from tests.unit.test_biosemi import write_fixture

from fpvs_studio.gui import guided_recording as guided
from fpvs_studio.gui.bench_simulation import make_check, make_test
from fpvs_studio.tools.detector_calibration import Calibration, calibrate
from fpvs_studio.tools.timing_criteria import LabCriteria
from fpvs_studio.tools.timing_logs import read_object
from fpvs_studio.tools.timing_review import methods

_LIMITS = LabCriteria(max_delay_ms=9.0, max_jitter_ms=1.0)


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(guided, "support_directory", lambda: tmp_path / "support")
    monkeypatch.setattr(guided, "history_path", lambda: tmp_path / "history.json")
    return tmp_path


@pytest.mark.parametrize("case", ["same_path", "hard_link", "wrong_format"])
def test_timed_input_must_be_a_new_recording_in_the_same_format(isolated: Path, case: str) -> None:
    check = isolated / "check.bdf"
    check.touch()
    timed = check
    message = "calibration file"
    if case == "hard_link":
        timed = isolated / "alias.bdf"
        try:
            timed.hardlink_to(check)
        except OSError:
            pytest.skip("Filesystem does not support hard links")
    elif case == "wrong_format":
        timed = isolated / "run.csv"
        timed.touch()
        message = "same file format"
    with pytest.raises(ValueError, match=message):
        guided.recorded_result(isolated, timed, check, Calibration(True, "", 2048, True), _LIMITS)


@pytest.mark.parametrize("ok, active_low", [(False, False), (True, None)])
def test_reject_failed_or_unresolved_calibration(
    isolated: Path, ok: bool, active_low: bool | None
) -> None:
    check, timed = isolated / "check.csv", isolated / "timed.csv"
    check.touch()
    timed.touch()
    with pytest.raises(ValueError, match="detector check"):
        guided.recorded_result(
            isolated, timed, check, Calibration(ok, "", 1200, active_low), _LIMITS
        )


@pytest.mark.parametrize(
    "mode, confirmed", [("synthetic", True), ("pilot", True), ("test", True), ("bench", False)]
)
def test_reject_simulated_test_or_unconfirmed_launch(
    isolated: Path, mode: str, confirmed: bool
) -> None:
    check = make_check(isolated)
    folder, timed = make_test(isolated, 12)
    manifest = folder / "timing.json"
    data = read_object(manifest)
    data.update(mode=mode, operator_confirmed=confirmed)
    manifest.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="matching test folder" if confirmed else "real markers"):
        guided.recorded_result(folder, timed, check, calibrate(check), _LIMITS)
    assert not (folder / "analysis").exists()
    assert not (isolated / "history.json").exists()


def _status_file(path: Path) -> Path:
    """Pack fixture data into BioSemi input 12, high in light (both non-defaults)."""
    with path.open(encoding="utf-8", newline="") as stream:
        rows = csv.DictReader(stream)
        words = [int(row["code"]) | (0x0800 if float(row["detector"]) > 2.5 else 0) for row in rows]
    target = path.with_suffix(".bdf")
    write_fixture(target, words, 1200)
    return target


@pytest.mark.parametrize("digital", [True, False])
def test_recorded_result_passes_calibration_and_lab_limits_to_analysis(
    isolated: Path, digital: bool
) -> None:
    check = make_check(isolated)
    folder, timed = make_test(isolated, 12)
    if digital:
        check, timed = _status_file(check), _status_file(timed)
    # Only this disposable fixture exercises the real-marker path.
    manifest = folder / "timing.json"
    data = read_object(manifest)
    data.update(mode="bench", operator_confirmed=True, backend="serial", recording_backend="serial")
    data["runs"][0]["geometry"] = {"width_px": 80}
    manifest.write_text(json.dumps(data), encoding="utf-8")
    host = folder / "detail" / "trigger_log.csv"
    writes = host.read_text(encoding="utf-8").replace(",synthetic,synthetic", ",serial,sent")
    host.write_text(writes, encoding="utf-8")
    before = [file.read_bytes() for file in (check, timed, manifest)]
    calibration = calibrate(check)
    result = guided.recorded_result(folder, timed, check, calibration, _LIMITS)
    assert result.report.is_file() and result.report.is_relative_to(folder)
    assert read_object(result.report.parent / "summary.json") == result.summary
    assert result.summary["criteria"] == asdict(_LIMITS)
    assert result.summary["calibration"] == calibration.as_dict()
    assert "trace" not in result.summary["calibration"]
    assert result.summary["assessment"]["color"] == "green"
    rx = result.summary["runs"][0]["receiver"]
    assert rx["active_low"] is False
    if digital:
        assert rx["detector_mask"] == 0x0800
    else:
        assert rx["detector_threshold"] == 2.5
    assert rx["delay_ms"]["n"] == 12 and rx["delay_ms"]["mean"] == pytest.approx(1000 / 120)
    assert (isolated / "history.json").is_file()
    assert [file.read_bytes() for file in (check, timed, manifest)] == before


def test_practice_result_preserves_report_without_history_or_hardware_claims(
    isolated: Path,
) -> None:
    calibration = guided.practice_check()
    assert calibration.ok and calibration.trace and calibration.detector_threshold == 2.5
    result = guided.practice_result(12, calibration, _LIMITS)
    assert result.report.is_relative_to(isolated / "timing-validation" / "simulations")
    assert result.report.is_file() and "Simulation only" in result.report.read_text(
        encoding="utf-8"
    )
    assert (
        result.summary["evidence"] == "synthetic"
        and result.summary["assessment"]["color"] == "amber"
    )
    assert result.summary["runs"][0]["receiver"]["delay_ms"]["n"] == 12
    assert not methods(result.summary) and "comparison" not in result.summary
    assert not (isolated / "history.json").exists()
    assert not list(isolated.rglob("simulated-*.csv"))


def test_changed_sample_rate_cannot_generate_a_guided_verdict(isolated: Path) -> None:
    check = make_check(isolated)
    folder, timed = make_test(isolated, 12)
    manifest = folder / "timing.json"
    data = read_object(manifest)
    data.update(mode="bench", operator_confirmed=True, backend="serial", recording_backend="serial")
    data["runs"][0]["geometry"] = {"width_px": 80}
    manifest.write_text(json.dumps(data), encoding="utf-8")
    timed.write_text(
        timed.read_text(encoding="utf-8").replace(",1200,", ",1201,"), encoding="utf-8"
    )
    calibration = calibrate(check)
    with pytest.raises(ValueError, match="sample rate changed"):
        guided.recorded_result(folder, timed, check, calibration, _LIMITS)
    assert not (folder / "analysis").exists()
    assert not (isolated / "history.json").exists()
