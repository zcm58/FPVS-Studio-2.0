"""Vendor-neutral sample exports share the BDF event and analysis semantics."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from fpvs_studio.tools.biosemi import analyze_csv
from fpvs_studio.tools.timing_analysis import analyze_timing, main
from fpvs_studio.tools.timing_csv import is_sample_csv, read_samples


@pytest.mark.parametrize(
    ("header", "values", "message"),
    [
        ("sample,hz,status", "0,2048,0\n2,2048,1", "discontinuity"),
        ("sample,hz,status", "0,2048,0\n0,2048,1", "discontinuity"),
        ("sample,hz,status", "0,2048,0\n1,2047,1", "fixed positive"),
        ("sample,hz,status", "0,nan,0\n1,nan,1", "fixed positive"),
        ("sample,hz,status", "0,2048,-1\n1,2048,0", "unsigned"),
        ("sample,hz,code,light", "0,2048,0,0\n1,2048,0,9", "Logical"),
        ("sample,hz,code,light", "0,2048,256,1\n1,2048,0,0", "received code"),
        ("sample,hz,code,light", "0,2048,0", "fields"),
        ("sample,hz,code,light", "0,2048,0,0", "at least two"),
        ("sample,hz,status,status", "0,2048,0,0", "sample CSV"),
        ("time_s,hz,code,light", "0,2048,0,0", "sample CSV"),
        ("sample,hz,code,detector", "0,2048,0,0", "threshold"),
    ],
)
def test_csv_validation(tmp_path: Path, header: str, values: str, message: str) -> None:
    source = tmp_path / "samples.csv"
    source.write_text(header + "\n" + values, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        read_samples(source)


def test_packed_status_direct_code_changes_clipping_and_disjoint_masks(tmp_path: Path) -> None:
    source = tmp_path / "packed.txt"
    source.write_text(
        "sample,hz,status\n0,1000,0\n1,1000,0x80000001\n"
        "2,1000,0x1\n3,1000,0x0\n4,1000,0x80000037\n"
        "5,1000,0x37\n6,1000,0x38\n7,1000,0",
        encoding="utf-8-sig",
    )
    assert is_sample_csv(source)
    data, schema = read_samples(source, detector_mask=0x80000000, start_sample=1, stop_sample=7)
    assert schema == "csv_status"
    assert data.optical == [(2, "rising"), (4, "falling"), (5, "rising")]
    assert data.triggers == [(4, 55), (6, 56)]
    assert data.sample_count == 8
    assert sum("clipped" in warning for warning in data.warnings) == 2
    with pytest.raises(ValueError, match="disjoint"):
        read_samples(source, detector_mask=2)
    with pytest.raises(ValueError, match="threshold"):
        read_samples(source, detector_threshold=0.3)
    with pytest.raises(ValueError, match="samples"):
        read_samples(source, stop_sample=9)


@pytest.mark.parametrize("active_low", [False, True])
def test_calibrated_threshold_is_inclusive(tmp_path: Path, active_low: bool) -> None:
    path = tmp_path / "analog.csv"
    dark = 4 if active_low else 0
    path.write_text(
        "hz,code,detector,sample\n"
        f"1000,0,{dark},0\n1000,55,{dark},1\n1000,55,2.5,2\n"
        f"1000,0,{dark},3\n",
        encoding="utf-8",
    )
    result = analyze_csv(
        path,
        [{"frame_index": 0, "edge": "rising", "code": 55}],
        60,
        active_low=active_low,
        detector_threshold=2.5,
    )
    assert result["summary"]["delay_ms"]["mean"] == 1
    assert result["summary"]["detector_threshold"] == 2.5
    assert result["summary"]["active_low"] is active_low
    assert result["summary"]["detector_mask"] is None
    with pytest.raises(ValueError, match="calibrated"):
        read_samples(path, detector_threshold=float("nan"))
    path.write_text(path.read_text().replace(",2.5,", ",inf,"))
    with pytest.raises(ValueError, match="finite"):
        read_samples(path, detector_threshold=2.5)


def _export(path: Path, kind: str) -> None:
    # Construct independent words on the same 2,048 Hz timebase as the documented BDF.
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out)
        writer.writerow(
            [
                "sample",
                "hz",
                *(
                    {
                        "status": ["status"],
                        "logical": ["code", "light"],
                        "analog": ["code", "detector"],
                    }[kind]
                ),
            ]
        )
        times = [100 + round(f * 2048 / 120) for f in (80, 180, 280)]
        for i in range(6144):
            code = 1 if 100 <= i < 116 else 0
            bright = False
            for t, lag in zip(times, (8, 10, 12), strict=True):
                if t <= i < t + 16:
                    code = 55
                if t + lag <= i < t + lag + 34:
                    bright = True
            if kind == "status":
                writer.writerow([i, 2048, code | (0 if bright else 0x0400)])
            else:
                writer.writerow(
                    [i, 2048, code, int(bright) if kind == "logical" else (-3 if bright else 4)]
                )


@pytest.mark.parametrize("kind", ["logical", "analog", "status"])
def test_receiver_formats_match_existing_synthetic_bdf(tmp_path: Path, kind: str) -> None:
    from tests.unit.timing_examples import synthetic

    folder = tmp_path / "bench"
    bdf = synthetic(folder)
    recorded = folder / "samples.csv"
    _export(recorded, kind)
    raw = recorded.read_bytes()
    reference = analyze_timing(folder, bdf=bdf)
    b = json.loads((reference.parent / "summary.json").read_text())["runs"][0]
    args = ["--recording", str(recorded)]
    if kind == "analog":
        args.extend(["--detector-threshold", "0"])
    assert main([str(folder), *args]) == 0
    output = folder / "analysis-2"
    doc = json.loads((output / "summary.json").read_text())
    assert doc["evidence"] == "synthetic"
    r = doc["runs"][0]
    assert recorded.read_bytes() == raw
    assert r["recording_sha256"] == hashlib.sha256(raw).hexdigest()
    assert r["recording_format"] == "csv_" + kind
    for key in (
        "delay_ms",
        "absolute_error_ms",
        "drift_ms",
        "code_sequence_match",
        "by_edge",
        "optical_interval_count",
        "matched_edge_count",
        "agreement_count",
    ):
        assert r["receiver"][key] == b["receiver"][key]
    assert (reference.parent / "intervals.csv").read_bytes() == (
        output / "intervals.csv"
    ).read_bytes()
    assert ",CSV," in (output / "events.csv").read_text()
    assert "BDF clock" not in (output / "report.html").read_text()
    if kind == "logical":
        assert r["receiver"]["active_low"] is None
        with pytest.raises(ValueError, match="decoded CSV"):
            read_samples(recorded, code_mask=0x03)


def test_supported_transports_and_wrong_evidence_refusal(tmp_path: Path) -> None:
    from tests.unit.timing_examples import synthetic

    from fpvs_studio.core.recording_hardware import (
        recording_hardware_definitions,
        recording_trigger_transport,
    )

    root = tmp_path / "bench"
    original = synthetic(root)
    path = root / "recording.csv"
    _export(path, "logical")
    sidecar = root / "timing.json"
    manifest = json.loads(sidecar.read_text())
    manifest["runs"][0]["geometry"] = {"height_px": 80}
    manifest.update(
        mode="bench", operator_confirmed=True, ant_sampling_rate_hz=512, udp_host="not-for-report"
    )
    mapping = root / "map.json"
    mapping.write_text(json.dumps({"synthetic-01": {"recording": path.name}}))
    for item in recording_hardware_definitions():
        choice = item.recording_backend
        manifest.update(recording_backend=choice, backend=recording_trigger_transport(choice))
        sidecar.write_text(json.dumps(manifest))
        report = analyze_timing(root, mapping=mapping)
        doc = json.loads((report.parent / "summary.json").read_text())
        assert doc["configuration"]["recording_backend"] == choice
        assert "udp_host" not in doc["configuration"]
        if choice == "ant_mylab_ttl":
            assert any("CSV rate differs" in w for w in doc["runs"][0]["warnings"])
        assert doc["runs"][0]["receiver"]["delay_ms"]["n"] == 3
    manifest.update(recording_backend="brainproducts_parallel", backend="brainproducts_parallel")
    sidecar.write_text(json.dumps(manifest))
    renamed = original.with_suffix(".CSV")
    renamed.write_bytes(original.read_bytes())
    assert not is_sample_csv(renamed)
    with pytest.raises(ValueError, match="confirmed serial"):
        analyze_timing(root, bdf=renamed)
    for key, value in [
        ("mode", "test"),
        ("mode", "pilot"),
        ("backend", "null"),
        ("operator_confirmed", False),
        ("recording_backend", "unknown"),
    ]:
        sidecar.write_text(json.dumps({**manifest, key: value}))
        with pytest.raises(ValueError, match="confirmed Studio|Test/Pilot"):
            analyze_timing(root, bdf=path)
    mapping.write_text(json.dumps({"synthetic-01": {"recording": path.name, "bdf": original.name}}))
    with pytest.raises(ValueError, match="exactly one"):
        analyze_timing(root, mapping=mapping)
