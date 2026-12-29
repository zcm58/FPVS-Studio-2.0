"""File-level checks for the guided workflow. No GUI, physical devices or user data."""

from __future__ import annotations

import json
import os

import pytest
from tests.unit.timing_examples import synthetic

from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.gui import bench_session
from fpvs_studio.tools.timing_analysis import analyze_timing
from fpvs_studio.tools.timing_export import export_validation


@pytest.mark.parametrize("alternating", [True, False])
def test_synthetic_pdf_is_fresh_and_has_no_methods(tmp_path, alternating):
    source = tmp_path / "bench"
    bdf = synthetic(source, alternating=alternating)
    report = analyze_timing(source, bdf=bdf, history=tmp_path / "history.json")
    assert not (tmp_path / "history.json").exists()
    before = {p.name: p.read_bytes() for p in report.parent.iterdir()}
    pdf = export_validation(report)
    assert pdf.read_bytes().startswith(b"%PDF-")
    assert pdf.read_bytes().rstrip().endswith(b"%%EOF")
    assert {p.name for p in pdf.parent.iterdir()} == {
        "Validation.pdf",
        "events.csv",
        "intervals.csv",
        "summary.json",
    }
    assert export_validation(report).parent.name == "Validation-2"
    for name, data in before.items():
        assert (report.parent / name).read_bytes() == data
        if name != "report.html":
            assert (pdf.parent / name).read_bytes() == data
    assert not (pdf.parent / bdf.name).exists()


def test_recorded_standard_fixture_and_interrupted_export(tmp_path):
    folder = tmp_path / "bench"
    # Exercise the hardware evidence branches with a simulated Status recording.
    bdf = synthetic(folder, cycles=12, host_backend="serial")
    sidecar = folder / "timing.json"
    doc = json.loads(sidecar.read_text())
    doc["runs"][0]["geometry"] = {"width_px": 80}
    doc.update(
        mode="bench",
        operator_confirmed=True,
        backend="serial",
        recording_backend="serial",
        notes={"standard_cycles": "12", "standard_protocol": "fpvs-6hz-v1", "gpu": "Free text"},
        workstation={"station": "station-1234567890abcdef", "monitor": "test", "user": "private"},
    )
    history = tmp_path / "results" / "history.json"
    for stamp in ("20261217T100000Z", "20261217T100100Z"):
        doc["started_utc"] = stamp
        sidecar.write_text(json.dumps(doc))
        path = analyze_timing(folder, bdf=bdf, history=history)
    html = path.read_text()
    assert "Repeated standard tests" in html and "Between-run SD" in html
    assert "Free text" not in html and "private" not in html
    pdf = export_validation(path)
    draft = (pdf.parent / "Methods.txt").read_text()
    assert "4.883" in draft
    (path.parent / "events.csv").unlink()
    with pytest.raises(ValueError, match="events.csv"):
        export_validation(path)
    assert pdf.is_file() and not (path.parent / "Validation-2").exists()


def test_companion_uses_only_a_stable_recent_exact_file(tmp_path, monkeypatch):
    session = bench_session.BenchSession()
    patch = OpticalSettings(pattern="oddball")
    session.begin("target.bdf", "192.0.2.30", "display", patch, live=True)
    selected = tmp_path / "target.bdf"
    selected.write_bytes(b"target")
    (tmp_path / "newest.bdf").write_bytes(b"other")
    assert session.find_recording() is None
    session.recording_folder = tmp_path
    monkeypatch.setattr(bench_session.time, "sleep", lambda _: None)
    assert session.find_recording() == selected
    monkeypatch.setattr(bench_session.time, "sleep", lambda _: selected.write_bytes(b"changing"))
    assert session.find_recording() is None
    os.utime(selected, (1, 1))
    assert session.find_recording() is None
    for name in ("../target.bdf", "sub\\target.bdf", "NUL.csv", str(selected), "summary.json"):
        session.companion_file = name
        assert session.find_recording() is None
    session.begin("newest.bdf", str(tmp_path), "display", patch, live=False)
    assert not session.companion_file


def test_analog_pulse_report_identifies_bdf_channel_and_units(tmp_path):
    from tests.unit.test_detector_calibration import write_analog_fixture

    folder = tmp_path / "test"
    synthetic(folder)
    rate = 2048
    samples = [0] * (3 * rate)
    signal = [-1000] * len(samples)
    samples[100:116] = [1] * 16
    for frame in (80, 180, 280):
        trigger = 100 + round(frame * rate / 120)
        samples[trigger:trigger + 16] = [55] * 16
        signal[trigger + 8:trigger + 42] = [1000] * 34
    path = tmp_path / "erg.bdf"
    write_analog_fixture(path, samples, signal, rate)
    html = analyze_timing(folder, bdf=path, channel="Erg1", active_low=False, detector_threshold=10)
    text = html.read_text(encoding="utf-8")
    assert "Analog BDF · Erg1" in text and "10 mV" in text and "Sample CSV" not in text
    summary = json.loads((html.parent / "summary.json").read_text(encoding="utf-8"))
    assert summary["runs"][0]["receiver"]["delay_ms"]["n"] == 3
