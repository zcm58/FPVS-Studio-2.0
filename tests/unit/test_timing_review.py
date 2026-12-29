"""Independent report summaries exercise history without devices or live application data."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fpvs_studio.tools import timing_workstation
from fpvs_studio.tools.timing_logs import Row, read_object
from fpvs_studio.tools.timing_review import compare, guidance, methods, remember


def _report(number: int, mean: float = 8.0, *, pattern: str = "oddball", cycles: int = 12) -> Row:
    cfg = {
        "workstation": {
            "station": "station-1234567890abcdef",
            "monitor": "Model A",
            "driver": "1.2",
            "os": "Windows 10.0",
            "gpu": "GPU A",
            "refresh": "120",
        },
        "standard_protocol": "fpvs-6hz-v1",
        "standard_cycles": cycles,
        "marker": {"pattern": pattern, "pulse_frames": 2},
        "started_utc": f"20261217T1200{number:02}Z",
        "mode": "bench",
        "backend": "serial",
        "operator_confirmed": True,
        "serial_port": "private port",
    }
    run: Row = {
        "evidence": "recorded hardware",
        "state": "completed",
        "comparison_refresh_hz": 120 + number / 10000,
        "requested_refresh_hz": 120,
        "comparison_refresh_source": "preflight",
        "software": {"long_count": 0, "expected_count": 1200, "valid_count": 1200},
        "pulse_count": cycles,
        "warnings": [],
    }
    if pattern == "waveform":
        run["waveform"] = {
            "trigger_count": cycles + 1,
            "code_sequence_match": True,
            "sample_rate_hz": 2048,
            "measured_hz": 6.001,
            "thd_pct": 1.2,
            "harmonics": [{"order": 1}, {"order": 2}],
            "modulation_depth_pct": 89.1,
        }
    else:
        run["receiver"] = {
            "delay_ms": {"mean": mean, "sd": 0.6, "n": cycles}
            if pattern != "alternation"
            else {"mean": None, "sd": None, "n": 0},
            "optical_gap_count": 0,
            "matched_edge_count": 2 * cycles,
            "expected_edge_count": 2 * cycles,
            "code_sequence_match": True,
            "trigger_count": cycles + 1,
            "window_ms": 100.0,
            "sample_rate_hz": 2048,
            "active_low": True,
            "detector_mask": 1024,
        }
    return {
        "sidecar_sha256": f"{number:064x}",
        "configuration": cfg,
        "evidence": "recorded hardware",
        "schema": "fpvs-timing-analysis/1",
        "acquisition_state": "completed",
        "runs": [run],
    }


def test_repeats_deduplicate_imports_and_history_by_acquisition(tmp_path: Path) -> None:
    history, other = tmp_path / "history.json", tmp_path / "summary.json"
    remember(_report(1, 4), history)
    remember(_report(1, 6), history)
    remember(_report(2, 8), history)
    assert len(read_object(history)["observations"]) == 2
    assert "private port" not in history.read_text()
    other.write_text(json.dumps(_report(1, 10)))
    current = _report(2, 12)
    compare(current, (other, other), history)
    rows = current["comparison"]["runs"]
    assert [row["mean_ms"] for row in rows] == [12, 10]
    stats = next(x for x in current["comparison"]["statistics"] if x["metric"] == "mean_ms")
    assert stats["mean"] == 11 and stats["sd"] == pytest.approx(2**0.5)
    assert stats["n"] == 2 and stats["setup"] == rows[0]["setup"]


@pytest.mark.parametrize(
    "change",
    [
        "driver",
        "station",
        "sample_rate_hz",
        "detector_mask",
        "active_low",
        "backend",
        "requested_refresh_hz",
        "window_ms",
        "flag",
    ],
)
def test_keep_different_setups_and_flagged_runs_out_of_repeat_statistics(
    tmp_path: Path,
    change: str,
) -> None:
    earlier, current = _report(1), _report(2)
    history = tmp_path / "history.json"
    run = earlier["runs"][0]
    if change == "flag":
        run["receiver"]["code_sequence_match"] = False
    elif change in ("station", "driver"):
        earlier["configuration"]["workstation"][change] = "different"
    elif change == "backend":
        earlier["configuration"]["backend"] = "parallel"
    elif change == "requested_refresh_hz":
        run[change] = 60
    elif change == "window_ms":
        run["receiver"]["window_ms"] = 20.0
    else:
        run["receiver"][change] = False if change == "active_low" else 512
    remember(earlier, history)
    compare(current, (), history)
    previous = current["comparison"]["runs"][1]
    assert previous["review"] is (change == "flag")
    assert current["comparison"]["statistics"] == []


@pytest.mark.parametrize("issue", ["partial", "unverified", "no_triggers"])
def test_incomplete_trigger_evidence_needs_review(tmp_path: Path, issue: str) -> None:
    report = _report(1)
    rx = report["runs"][0]["receiver"]
    if issue == "partial":
        rx["delay_ms"]["n"] -= 1
    elif issue == "unverified":
        rx["code_sequence_match"] = None
    else:
        rx["trigger_count"] = 0
    history = tmp_path / "history.json"
    remember(report, history)
    current = _report(2)
    compare(current, (), history)
    assert current["comparison"]["runs"][1]["review"]
    assert not current["comparison"]["statistics"]
    assert "flagged" in methods(report)


def test_default_matching_window_tracks_refresh_estimate_across_repeats(tmp_path: Path) -> None:
    earlier, current = _report(1, pattern="alternation"), _report(2, pattern="alternation")
    for report in (earlier, current):
        run = report["runs"][0]
        run["receiver"].update(
            window_ms=490 / run["comparison_refresh_hz"], requested_window_ms=None
        )
    history = tmp_path / "history.json"
    remember(earlier, history)
    compare(current, (), history)
    assert current["comparison"]["statistics"][0]["metric"] == "optical_gaps"


@pytest.mark.parametrize("issue", ["cycles", "patch", "synthetic", "aborted", "missing"])
def test_import_requires_the_same_recorded_standard_test(tmp_path: Path, issue: str) -> None:
    other = _report(1)
    if issue == "cycles":
        other["configuration"]["standard_cycles"] = 120
    elif issue == "patch":
        other["configuration"]["marker"]["width_px"] = 64
    elif issue == "synthetic":
        other["evidence"] = "synthetic"
    elif issue == "aborted":
        other["runs"][0]["state"] = "aborted"
    else:
        other.pop("configuration")
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(other))
    with pytest.raises(ValueError, match="standard"):
        compare(_report(2), (path,), None)


def test_bad_history_rows_do_not_block_reports_or_contaminate_statistics(tmp_path: Path) -> None:
    history = tmp_path / "history.json"
    history.write_text("incomplete")
    remember(_report(1), history)
    (row,) = read_object(history)["observations"]
    broken = [
        {"mean_ms": float("nan")},
        {"mean_ms": []},
        {"station": {}},
        {"pairs": 0},
        {"long_frames": "1"},
        {"test": []},
        {"review": "no"},
        {"private": "private info"},
    ]
    items = [row, *[dict(row, id=f"{i + 10:064x}", **entry) for i, entry in enumerate(broken)]]
    history.write_text(json.dumps({"observations": items}))
    current = _report(2)
    compare(current, (), history)
    assert len(current["comparison"]["runs"]) == 2
    remember(current, history)
    assert len(read_object(history)["observations"]) == 2
    assert "private" not in history.read_text()


def test_only_current_complete_local_checks_update_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    history = tmp_path / "history.json"
    station = _report(1)["configuration"]["workstation"]
    monkeypatch.setattr(timing_workstation, "workstation", lambda device: station)
    monkeypatch.setattr(timing_workstation, "_directory", lambda: tmp_path)
    remember(_report(1), history)
    assert not (tmp_path / "baseline.json").exists()
    current = _report(3, cycles=120)
    remember(current, history)
    for index in (2, 4, 5):
        other = _report(index, cycles=120)
        other["configuration"]["workstation"]["driver"] = "different"
        if index == 4:
            other["runs"][0]["software"]["long_count"] = 1
        elif index == 5:
            other["configuration"]["workstation"]["station"] = "different"
        remember(other, history)
    assert read_object(tmp_path / "baseline.json") == station


def test_history_rechecks_oddball_pair_count_including_start(tmp_path: Path) -> None:
    history = tmp_path / "history.json"
    earlier, current = _report(1), _report(2)
    for report in (earlier, current):
        report["configuration"]["marker"]["include_condition_start"] = True
        run = report["runs"][0]
        run["pulse_count"] = 13
        run["receiver"].update(matched_edge_count=26, expected_edge_count=26)
        run["receiver"]["delay_ms"]["n"] = 13
    remember(earlier, history)
    saved = read_object(history)
    saved["observations"][0]["pairs"] = 12
    history.write_text(json.dumps(saved))
    compare(current, (), history)
    assert [row["review"] for row in current["comparison"]["runs"]] == [False, True]
    assert not current["comparison"]["statistics"]


def test_methods_distinguish_onsets_alternation_waveform_and_unrecorded_runs() -> None:
    report = _report(1)
    report["configuration"]["marker"]["inverted"] = True
    report["runs"][0].update(requested_base_hz=6, requested_oddball_hz=1.2)
    report["runs"][0]["receiver"].update(detector_threshold=1.5, units="mV")
    draft = methods(report)
    assert "at or below 1.5 mV" in draft and "oddballs at 1.2 Hz" in draft
    assert "dark for 2 frames at oddball onsets" in draft
    assert "8.000 ms" in draft and "sample SD 0.600 ms" in draft
    assert "each stimulus onset" in methods(_report(1, pattern="stimulus"))
    assert "without estimating trigger delay" in methods(_report(1, pattern="alternation"))
    waveform = methods(_report(1, pattern="waveform"))
    assert "6.001 Hz" in waveform and "89.1%" in waveform and "onset minus" not in waveform
    report["runs"][0]["receiver"]["unmatched_edge_count"] = 1
    assert "flagged" in methods(report)
    assert "Missing transitions" in guidance(report["runs"][0])[0]
    report["runs"][0]["state"] = "aborted"
    assert not methods(report)
    report["runs"][0]["state"] = "completed"
    report["evidence"] = "synthetic"
    assert not methods(report)


def test_waveform_history_is_distinct_from_pulses(tmp_path: Path) -> None:
    history = tmp_path / "history.json"
    remember(_report(1), history)
    remember(_report(2, pattern="waveform"), history)
    current = _report(3, pattern="waveform")
    compare(current, (), history)
    assert len(current["comparison"]["runs"]) == 2
    assert {row["metric"] for row in current["comparison"]["statistics"]} == {
        "thd_pct",
        "measured_hz",
    }
