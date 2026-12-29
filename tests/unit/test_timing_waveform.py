"""Synthetic shared-clock ramps and mocked renderer. No optical hardware required."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np
import pytest
from tests.unit.test_optical_marker import _play, _run

from fpvs_studio.core.contrast_modulation import sinusoidal_contrast_envelope
from fpvs_studio.core.enums import DutyCycleMode
from fpvs_studio.core.optical_marker import OpticalSettings, compile_marker
from fpvs_studio.runtime.timing_bench import write_plan
from fpvs_studio.tools.timing_analysis import analyze_timing
from fpvs_studio.tools.timing_waveform import _measure, analyze_waveform


def test_patch_follows_image_contrast(monkeypatch, sample_project, sample_project_root):
    run = _run(sample_project, sample_project_root)
    run.pre_stream_fixation_frames = 5
    settings = OpticalSettings(pattern="waveform", black=10, white=210)
    ordinary = _play(monkeypatch, run, sample_project_root, None)
    marked = _play(monkeypatch, run, sample_project_root, settings)
    assert ordinary["parity"] == marked["parity"]
    patches = [value[1] for name, value in marked["events"] if name == "patch"]
    cycle = [round(10 + 200 * c) for c in sinusoidal_contrast_envelope(10)]
    expected = [10] * 5 + cycle * len(run.stimulus_sequence) + [10]
    assert patches == [(v / 255,) * 3 + (1.0,) for v in expected]

    with pytest.raises(ValueError, match="grayscale"):
        compile_marker(run, OpticalSettings(pattern="waveform", black=2, white=3))
    run.display.duty_cycle_mode = DutyCycleMode.CONTINUOUS
    with pytest.raises(ValueError, match="Contrast Modulation"):
        compile_marker(run, settings)


@pytest.fixture
def plan(tmp_path, sample_project, sample_project_root):
    spec = _run(sample_project, sample_project_root, refresh=120)
    marker = OpticalSettings(pattern="waveform")
    path = tmp_path / "plan.csv"
    info = write_plan(path, spec, marker)
    info.update(state="completed", completed_frames=200, measured_refresh_hz=120)
    manifest = {
        "schema": "fpvs-timing/1",
        "state": "completed",
        "mode": "synthetic",
        "display": {"psychopy_measured_hz": 120},
        "marker": marker.model_dump(),
        "runs": [info],
    }
    (tmp_path / "timing.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path, info


def _record(
    path: Path,
    *,
    rate=1200,
    hz=6,
    lag=5,
    active_low=True,
    harmonic=0,
    digital=False,
    missing=False,
):
    """10 images. Light delayed by lag samples relative to the recorded start at 50."""
    codes = {50: 1, 50 + round(80 * rate / 120): 55}
    if not missing:
        codes[50 + round(180 * rate / 120)] = 55
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["sample", "hz", "code", "detector"])
        for sample in range(round(10 * rate / 6) + 100):
            frame = math.floor((sample - 50 - lag) * hz * 20 / rate)
            phase = math.tau * (frame % 20) / 20
            light = round(127.5 * (1 - math.cos(phase))) / 255
            light += 0.5 * harmonic * math.cos(2 * phase)
            if digital:
                light = int(light > 0.5)
            value = 5 - 3 * light if active_low else 2 + 3 * light
            writer.writerow([sample, rate, codes.get(sample, 0), value])


@pytest.mark.parametrize("active_low,rate", [(True, 1200), (False, 1200), (False, 2048)])
def test_recover_lag_and_calibrated_depth(tmp_path, plan, active_low, rate):
    path = tmp_path / "samples.csv"
    _record(path, rate=rate, active_low=active_low)
    summary = analyze_waveform(
        path,
        *plan,
        120,
        start_sample=10,
        active_low=active_low,
        dark_level=5 if active_low else 2,
        white_level=2 if active_low else 5,
    )
    json.dumps(summary, allow_nan=False)
    assert summary["condition_sample"] == 50
    assert summary["trigger_count"] == 3 and summary["code_sequence_match"]
    assert not summary["warnings"]
    assert summary["planned_hz"] == summary["requested_hz"] == 6
    assert summary["measured_hz"] == pytest.approx(6, abs=0.02)
    assert summary["lag_ms"] == pytest.approx(5000 / rate, abs=1000 / rate)
    assert summary["phase_deg"] == pytest.approx(5 * 360 * 6 / rate, abs=1)
    assert summary["signal_span"] == pytest.approx(3)
    assert summary["modulation_depth_pct"] == pytest.approx(100)
    assert summary["waveform_rmse_pct"] > 1
    assert summary["ramp_rmse_pct"] < 2
    assert summary["thd_pct"] == pytest.approx(summary["planned_thd_pct"], abs=1)
    assert 35 < summary["rise_ms"] < 65
    assert 35 < summary["fall_ms"] < 65


@pytest.mark.parametrize(
    "period,rate,refresh,images",
    [(10, 125, 60, 8), (11, 200, 240, 8), (9, 60, 60, 30), (15, 125, 144, 8)],
)
def test_exact_optical_copy_has_no_excess_distortion_or_timing_error(period, rate, refresh, images):
    cycle = np.array([round(255 * v) for v in sinusoidal_contrast_envelope(period)], dtype=float)
    samples = np.arange(round(period * images * rate / refresh))
    level = cycle[(samples * refresh // rate) % period]
    measured = _measure(cycle, 5 - 3 * level / 255, refresh, rate, True, 5, 2, [])
    assert measured["planned_hz"] == refresh / period
    assert measured["sampled_plan_hz"] == pytest.approx(measured["measured_hz"])
    for harmonic in measured["harmonics"]:
        assert harmonic["planned_hz"] == measured["planned_hz"] * harmonic["order"]
        assert harmonic["sampled_plan_hz"] == pytest.approx(harmonic["measured_hz"])
    assert measured["thd_pct"] == pytest.approx(measured["planned_thd_pct"], abs=1e-9)
    assert measured["rise_ms"] == pytest.approx(measured["planned_rise_ms"])
    assert measured["fall_ms"] == pytest.approx(measured["planned_fall_ms"])
    for field in ("waveform_rmse_pct", "ramp_rmse_pct", "lag_ms"):
        assert measured[field] == pytest.approx(0.0, abs=1e-10)


@pytest.mark.parametrize(
    "period,rate,refresh,images,lag",
    [
        (9, 60, 60.02, 30, -3),
        (23, 60, 60, 8, 5),
        (32, 1200, 60, 8, 147),
        (12, 50, 59.94, 20, 3),
        (15, 125, 144, 8, -4),
    ],
)
def test_delayed_copy_preserves_ramp_and_transitions(period, rate, refresh, images, lag):
    cycle = np.array([round(255 * v) for v in sinusoidal_contrast_envelope(period)], dtype=float)
    samples = np.arange(round(period * images * rate / refresh))
    frames = np.floor((samples - lag) * refresh / rate + 1e-10).astype(int)
    measured = _measure(cycle, cycle[frames % period], refresh, rate, False, 0, 255, [])
    assert measured["lag_ms"] == pytest.approx(1000 * lag / rate, abs=500 / rate)
    assert measured["waveform_rmse_pct"] > 0
    assert measured["ramp_rmse_pct"] == pytest.approx(0, abs=1e-10)
    assert measured["rise_ms"] == pytest.approx(measured["planned_rise_ms"])
    assert measured["fall_ms"] == pytest.approx(measured["planned_fall_ms"])
    assert measured["phase_step_ms"] == pytest.approx(1000 / rate)


def test_wrong_frequency_distortion_missing_codes(tmp_path, plan):
    path = tmp_path / "samples.csv"
    _record(path, hz=7, harmonic=0.10, missing=True)
    summary = analyze_waveform(path, *plan, 120)
    assert not summary["code_sequence_match"]
    assert len(summary["warnings"]) == 2
    assert summary["measured_hz"] == pytest.approx(7, abs=0.02)
    assert summary["harmonics"][1]["measured_pct"] == pytest.approx(10, abs=1)
    assert summary["thd_pct"] > summary["planned_thd_pct"] + 5
    assert summary["lag_ms"] is summary["phase_deg"] is summary["ramp_rmse_pct"] is None
    assert summary["modulation_depth_pct"] is None


def test_reject_inadequate_evidence(tmp_path, plan):
    path = tmp_path / "samples.csv"
    _record(path, digital=True)
    with pytest.raises(ValueError, match="varying analog"):
        analyze_waveform(path, *plan, 120)
    _record(path)
    with pytest.raises(ValueError, match="polarity"):
        analyze_waveform(path, *plan, 120, dark_level=1, white_level=5)
    with pytest.raises(ValueError, match="condition start"):
        analyze_waveform(path, *plan, 120, start_sample=60)
    with pytest.raises(ValueError, match="entire waveform"):
        analyze_waveform(path, *plan, 120, stop_sample=1500)
    with pytest.raises(ValueError, match="at least eight"):
        analyze_waveform(path, plan[0], {**plan[1], "completed_frames": 50}, 120)
    plan[0].write_text("changed\n", encoding="utf-8")
    with pytest.raises(ValueError, match="plan has changed"):
        analyze_waveform(path, *plan, 120)


def test_waveform_report(tmp_path, plan):
    path = tmp_path / "samples.csv"
    _record(path)
    html = analyze_timing(tmp_path, bdf=path, output=tmp_path / "report")
    summary = json.loads((html.parent / "summary.json").read_text(encoding="utf-8"))
    recorded = summary["runs"][0]["waveform"]
    assert recorded["condition_sample"] == 50
    assert recorded["lag_ms"] == pytest.approx(5000 / 1200)
    report = html.read_text(encoding="utf-8")
    assert "Optical waveform" in report
    assert "Sampled plan Hz" in report
    assert "Contrast trace" in report and "Frequency spectrum" in report
    from fpvs_studio.tools.timing_export import export_validation

    pdf = export_validation(html)
    assert pdf.read_bytes().startswith(b"%PDF-")
    for key, name in (("time_ms", "trace"), ("spectrum_hz", "spectrum")):
        table = (pdf.parent / f"{name}-1.csv").read_text().splitlines()
        assert len(table) == len(recorded[key]) + 1
    assert not (pdf.parent / "Methods.txt").exists()


@pytest.mark.parametrize(
    "backend,setting",
    [
        ("ant_mylab_ttl", "ant_sampling_rate_hz"),
        ("brainproducts_parallel", "brainproducts_sampling_rate_hz"),
        ("brainproducts_triggerbox", "brainproducts_sampling_rate_hz"),
    ],
)
def test_waveform_reports_mismatched_csv_recorder_rate(tmp_path, plan, backend, setting):
    path = tmp_path / "samples.csv"
    _record(path, rate=1000)
    sidecar = tmp_path / "timing.json"
    manifest = json.loads(sidecar.read_text(encoding="utf-8"))
    manifest["recording_backend"] = backend
    for configured in (500, 1000):
        manifest[setting] = configured
        sidecar.write_text(json.dumps(manifest), encoding="utf-8")
        report = analyze_timing(tmp_path, bdf=path)
        summary = json.loads((report.parent / "summary.json").read_text(encoding="utf-8"))
        run = summary["runs"][0]
        assert run["waveform"]["sample_rate_hz"] == 1000
        assert any("CSV rate differs" in w for w in run["warnings"]) == (configured != 1000)


def test_analog_bdf_and_condition_clock(tmp_path, plan):
    from tests.unit.test_detector_calibration import write_analog_fixture

    rate = 2048
    light, status = [], [0] * (rate * 2)
    for frame, code in ((0, 1), (80, 55), (180, 55)):
        sample = 100 + round(frame * rate / 120)
        status[sample : sample + 8] = [code] * 8
    for i in range(len(status)):
        frame = math.floor((i - 108) * 120 / rate) % 20
        light.append(round(-1000 * math.cos(math.tau * frame / 20)))
    path = tmp_path / "erg.bdf"
    write_analog_fixture(path, status, light, rate)
    html = analyze_timing(
        tmp_path,
        bdf=path,
        channel="Erg1",
        start_sample=80,
        active_low=False,
        dark_level=-490,
        white_level=510,
        output=tmp_path / "report",
    )
    report = json.loads((html.parent / "summary.json").read_text(encoding="utf-8"))
    run = report["runs"][0]
    assert run["recording_format"] == "bdf_analog"
    wave = run["waveform"]
    assert wave["code_sequence_match"] and wave["condition_sample"] == 100
    assert wave["modulation_depth_pct"] == pytest.approx(100)
    assert wave["lag_ms"] == pytest.approx(8000 / rate, abs=1000 / rate)
    assert wave["measured_hz"] == pytest.approx(6, abs=0.02)
    assert wave["channel"] == "Erg1"


def test_low_rate_harmonics_and_negative_lag(tmp_path, plan):
    path = tmp_path / "samples.csv"
    _record(path, lag=-1, rate=60)
    summary = analyze_waveform(path, *plan, 120)
    assert summary["lag_ms"] == pytest.approx(-1000 / 60)
    assert summary["thd_pct"] == pytest.approx(summary["planned_thd_pct"], abs=0.25)
    assert len(summary["harmonics"]) == 4
    _record(path, rate=40)
    with pytest.raises(ValueError, match="eight detector samples"):
        analyze_waveform(path, *plan, 120)


def test_waveform_recording_requires_analyzable_plan(
    monkeypatch,
    sample_project,
    sample_project_root,
):
    from dataclasses import replace

    from tests.platform_adapters import set_module_platform
    from tests.unit.test_timing_transports import _settings

    from fpvs_studio.core.compiler import compile_session_plan
    from fpvs_studio.runtime import timing_bench
    from fpvs_studio.runtime.launcher import LaunchSettingsError

    set_module_platform(monkeypatch, timing_bench, "win32")
    settings = replace(_settings("serial"), timing_validation=OpticalSettings(pattern="waveform"))
    sample_project.settings.fixation_task.enabled = False
    for condition in sample_project.conditions:
        condition.oddball_cycle_repeats_per_sequence = 2
        condition.duty_cycle_mode = DutyCycleMode.SINUSOIDAL
    session = compile_session_plan(sample_project, refresh_hz=60, project_root=sample_project_root)
    timing_bench.validate_bench(settings, session)
    run = list(session.ordered_entries())[0].run_spec
    run.trigger_events = run.trigger_events[1:]
    with pytest.raises(LaunchSettingsError, match="unique condition-start"):
        timing_bench.validate_bench(settings, session)
    for condition in sample_project.conditions:
        condition.oddball_cycle_repeats_per_sequence = 1
    session = compile_session_plan(sample_project, refresh_hz=60, project_root=sample_project_root)
    with pytest.raises(LaunchSettingsError, match="eight images"):
        timing_bench.validate_bench(settings, session)
