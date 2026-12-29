"""Bench isolation, legacy timing exports and synthetic receiver reports."""

from __future__ import annotations

import csv
import json
from dataclasses import replace

import pytest
from tests.platform_adapters import set_module_platform, windows_runtime
from tests.unit.runtime_launcher_helpers import StubEngine
from tests.unit.timing_examples import synthetic

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.runtime import display_refresh, launcher, timing_bench
from fpvs_studio.runtime.display_mode import NativeDisplayMode
from fpvs_studio.runtime.launcher import LaunchSettings, LaunchSettingsError, launch_timing_session
from fpvs_studio.tools.timing_analysis import analyze_timing, main
from fpvs_studio.tools.timing_logs import RunLog, load_logs, read_object, software_qc


def _summary(html):
    return read_object(html.parent / "summary.json")


def _write(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")


def test_logged_only_coverage_legacy_input_no_duplicates_or_private_data(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    info = {"run_id": "r1", "display": {"total_frames": 4, "refresh_hz": 120}}
    _write(source / "session_plan.json", {"blocks": [{"entries": [{"run_spec": info}]}]})
    result = {
        "run_id": "r1",
        "completed_frames": 3,
        "aborted": True,
        "participant_metadata": {"age": 42, "name": "private-name"},
        "runtime_metadata": {
            "timing_qc_strict_violation": False,
            "timing_qc_threshold_interval_s": 0.026,
        },
    }
    _write(source / "session_summary.json", {"run_results": [result]})
    (source / "frame_intervals.csv").write_text(
        "run_id,frame_index,interval_s\nr1,0,0.025\nr1,1,0.008\nr1,2,nan\n",
        encoding="utf-8",
    )
    sub = source / "r1"
    sub.mkdir()
    _write(sub / "runspec.json", info)
    _write(sub / "run_summary.json", result)
    (sub / "frame_intervals.csv").write_text("frame_index,interval_s\n0,0.009\n")
    html = analyze_timing(source)
    data = _summary(html)
    assert data["evidence"] == "software-only"
    assert data["runs"][0]["state"] == "aborted"
    qc = data["runs"][0]["software"]
    assert qc["native"]["timing_qc_strict_violation"] is False
    assert qc["valid_count"] == 2 and qc["invalid_count"] == 1
    assert qc["long_count"] == 1 and qc["missed_estimate"] == 2
    assert qc["long_pct"] == qc["coverage_pct"] == 50
    assert all(
        "private-name" not in path.read_text(encoding="utf-8") for path in html.parent.iterdir()
    )
    assert _summary(analyze_timing(sub))["runs"][0]["software"]["valid_count"] == 1
    assert _summary(analyze_timing(source, threshold=3.1))["runs"][0]["software"]["long_count"] == 0
    with pytest.raises(ValueError, match="marker plan"):
        analyze_timing(source, bdf=tmp_path / "unknown.bdf")
    with (source / "frame_intervals.csv").open("a") as stream:
        stream.write("r1,1,0.01\n")
    with pytest.raises(ValueError, match="Repeated"):
        analyze_timing(source)


@pytest.mark.parametrize("field,value", [
    ("frame_index", 80.5), ("frame_index", 81), ("code", 12), ("label", "base_onset"),
    ("oddball_count", 4), ("oddball_every_n", 6),
    ("requested_base_hz", 7.5), ("requested_oddball_hz", 1.5),
    ("realized_base_hz", 7.5), ("realized_oddball_hz", 1.5),
    ("requested_refresh_hz", 100), ("frames_per_stimulus", 21), ("pulse_count", 2),
    ("lead_in_frames", -5), ("stimulus_count", 15.0),
])
def test_bench_schedule_must_match_saved_frame_commands(tmp_path, field, value):
    source = tmp_path / "bench"
    bdf = synthetic(source)
    doc = read_object(source / "timing.json")
    run = doc["runs"][0]
    target = run if field in run else run["triggers"][1]
    target[field] = value
    _write(source / "timing.json", doc)
    with pytest.raises(ValueError, match="frame plan"):
        analyze_timing(source, bdf=bdf)


def test_consistent_new_rates_cannot_relabel_original_frame_times(tmp_path):
    source = tmp_path / "bench"
    bdf = synthetic(source)
    doc = read_object(source / "timing.json")
    doc["runs"][0].update(requested_base_hz=6.01, requested_oddball_hz=6.01 / 5)
    _write(source / "timing.json", doc)
    with pytest.raises(ValueError, match="frame plan"):
        analyze_timing(source, bdf=bdf)


def test_checked_plan_keeps_a_fixation_lead_before_every_image_markers(
    tmp_path, sample_project, sample_project_root,
):
    from tests.unit.test_optical_marker import _run

    sample_project.settings.triggers.marker_mode = "every_image"
    sample_project.settings.triggers.fixation_lead_in_code = 101
    sample_project.settings.presentation.pre_stream_fixation_seconds = 2
    sample_project.conditions[0].base_trigger_code = 17
    spec = _run(sample_project, sample_project_root)
    info = timing_bench.write_plan(tmp_path / "plan.csv", spec, OpticalSettings(pattern="stimulus"))
    _write(tmp_path / "timing.json", {"schema": "fpvs-timing/1", "runs": [info]})
    _, runs = load_logs(tmp_path)
    assert runs[spec.run_id].info["triggers"][0]["frame_index"] == -120
    assert [e["code"] for e in runs[spec.run_id].edges if e["edge"] == "rising"] == [
        1, 17, 17, 17, 55, 17, 17, 17, 17, 55,
    ]


def test_duplicate_interval_columns_cannot_hide_a_long_frame(tmp_path):
    source = tmp_path / "bench"
    synthetic(source)
    path = source / "detail" / "frame_intervals.csv"
    path.write_text("run_id,frame_index,interval_s,interval_s\nsynthetic-01,0,0.25,0.008\n")
    with pytest.raises(ValueError, match="columns"):
        analyze_timing(source)


@pytest.mark.parametrize("index", [0.5, False])
def test_fractional_or_boolean_interval_indices_cannot_fill_a_missing_frame(index):
    run = RunLog({"expected_frames": 1, "requested_refresh_hz": 60})
    run.intervals = [{"frame_index": index, "interval_s": 1 / 60}]
    with pytest.raises(ValueError, match="integer"):
        software_qc(run, 1.5)


def test_no_interval_evidence_or_invalid_threshold():
    run = RunLog({"expected_frames": 10, "requested_refresh_hz": 60})
    qc, rows = software_qc(run, 1.5)
    assert not rows and qc["valid_count"] == 0
    assert qc["long_count"] is qc["long_pct"] is qc["missed_estimate"] is None
    for value in (1, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="threshold"):
            software_qc(run, value)


@pytest.mark.parametrize("alternating", [False, True])
def test_reproducible_synthetic_reports(tmp_path, alternating, capsys):
    folder = tmp_path / "bench"
    bdf = synthetic(folder, alternating=alternating)
    original = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    report = analyze_timing(folder, bdf=bdf)
    assert main([str(folder / "timing.json"), "--bdf", str(bdf)]) == 0
    assert "analysis-2" in capsys.readouterr().out
    assert {p: p.read_bytes() for p in original} == original
    for name in ("events.csv", "intervals.csv", "summary.json", "report.html"):
        assert (report.parent / name).read_bytes() == (folder / "analysis-2" / name).read_bytes()
    data = _summary(report)
    assert data["evidence"] == "synthetic"
    html = report.read_text(encoding="utf-8")
    assert "<svg" in html and "FPVS timing · synthetic" in html
    (run,) = data["runs"]
    rx = run["receiver"]
    assert run["stimulus_count"] == 15 and run["oddball_count"] == 3
    if alternating:
        assert rx["delay_ms"]["mean"] is None
        assert rx["optical_gap_count"] == 1
        assert run["software"]["missed_estimate"] == 2
    else:
        assert rx["window_ms"] == 100
        assert rx["delay_ms"]["mean"] == 4.8828125
        assert rx["delay_ms"]["sd"] == 0.9765625
        with (report.parent / "events.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert {r["source"] for r in rows} == {"compiled", "host", "BDF"}
        assert len([r for r in rows if r["delay_ms"]]) == 3
    (folder / "plan-000.csv").write_text("changed")
    with pytest.raises(ValueError, match="checksum"):
        analyze_timing(folder)


def test_mapping_no_reuse_and_mode_gate(tmp_path):
    folder = tmp_path / "bench"
    bdf = synthetic(folder)
    doc = read_object(folder / "timing.json")
    doc["runs"].append(dict(doc["runs"][0], run_id="second"))
    _write(folder / "timing.json", doc)
    with pytest.raises(ValueError, match="Select a run"):
        analyze_timing(folder, bdf=bdf)
    mapping = folder / "map.json"
    first = {"bdf": bdf.name}
    _write(mapping, {"synthetic-01": first, "second": first})
    with pytest.raises(ValueError, match="two runs"):
        analyze_timing(folder, mapping=mapping)
    other = folder / "second.bdf"
    other.write_bytes(bdf.read_bytes())
    _write(mapping, {"synthetic-01": first, "second": {"bdf": other.name}})
    summary = _summary(analyze_timing(folder, mapping=mapping))
    assert len(summary["runs"]) == 2
    assert all(run["receiver"]["delay_ms"]["n"] == 3 for run in summary["runs"])
    for mode in ("test", "pilot"):
        _write(folder / "timing.json", dict(doc, mode=mode))
        with pytest.raises(ValueError, match="Test/Pilot"):
            analyze_timing(folder, bdf=bdf, run_id="second")


@pytest.fixture
def plan(monkeypatch, sample_project, sample_project_root):
    windows_runtime(monkeypatch)
    set_module_platform(monkeypatch, timing_bench, "win32")
    set_module_platform(monkeypatch, display_refresh, "win32")
    monkeypatch.setattr(
        "fpvs_studio.runtime.display_refresh.query_primary_native_display_mode",
        lambda: NativeDisplayMode("Windows", "display", 60, "mock", True),
    )
    sample_project.settings.fixation_task.enabled = False
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 3
    return compile_session_plan(sample_project, refresh_hz=60, project_root=sample_project_root)


def test_disabled_and_refused_before_any_reservation_or_connection(plan, sample_project_root):
    options = LaunchSettings()
    assert not any(
        k.startswith(("optical", "timing_validation", "timing_notes"))
        for k in options.as_runtime_options()
    )
    bench = replace(options, timing_validation=OpticalSettings(pattern="oddball"))
    with pytest.raises(LaunchSettingsError, match="participant"):
        launcher.launch_session(
            sample_project_root, plan, participant_number="1", launch_settings=bench
        )
    for item in (
        options,
        bench,
        replace(bench, fullscreen=False),
        replace(
            bench, recording_backend="biosemi_active_three", recording_operator_confirmed=False
        ),
    ):
        with pytest.raises(LaunchSettingsError):
            launch_timing_session(
                sample_project_root,
                plan,
                launch_settings=item,
                engine_factory=lambda: pytest.fail("reached engine"),
            )
    assert not (sample_project_root / "logs").exists()


@pytest.mark.parametrize("case", ["cancel", "error", "partial"])
def test_bench_cancellation_error_and_export_isolation(plan, sample_project_root, case):
    captures = {}

    class Engine(StubEngine):
        @property
        def engine_id(self):
            return "psychopy"

        def show_transition_screen(self, **kwargs):
            if case == "error":
                raise RuntimeError("simulated failure")
            return case == "cancel"

    settings = LaunchSettings(
        experiment_test_mode=True,
        export_mode="compact",
        timing_notes={"monitor": "private-note"},
        serial_enabled=False,
        timing_validation=OpticalSettings(pattern="oddball"),
    )
    before = plan.model_dump_json()

    def launch():
        return launch_timing_session(
            sample_project_root,
            plan,
            launch_settings=settings,
            engine_factory=lambda: Engine(captures),
        )

    if case == "error":
        with pytest.raises(RuntimeError, match="simulated failure"):
            launch()
        (root,) = (sample_project_root.parent / ".fpvs-studio" / "timing-validation").iterdir()
    else:
        root = launch()
    state = {"error": "failed", "cancel": "cancelled", "partial": "incomplete"}[case]
    assert read_object(root / "timing.json")["state"] == state
    report = _summary(root / "analysis" / "report.html")
    assert report["acquisition_state"] == state and report["evidence"] == "software-only"
    assert "private-note" not in json.dumps(report)
    assert settings.export_mode == "compact"
    assert captures["runtime_options"]["export_mode"] == "full"
    assert captures["close_count"] == 1 and plan.model_dump_json() == before
    assert not (sample_project_root / "logs").exists()
    if case == "partial":
        assert captures["project_roots"] == [sample_project_root]
        assert (root / "detail" / "session_summary.json").exists()
        assert len(load_logs(root / "detail")[1]) == 1
    assert "optical_marker" not in LaunchSettings().as_runtime_options()


def test_cancelled_prefix_excludes_unpresented_commands(tmp_path):
    folder = tmp_path / "bench"
    bdf = synthetic(folder)
    doc = read_object(folder / "timing.json")
    doc["state"] = "cancelled"
    doc["runs"][0].update(state="incomplete", completed_frames=100)
    _write(folder / "timing.json", doc)
    intervals = folder / "detail" / "frame_intervals.csv"
    intervals.write_text("\n".join(intervals.read_text().splitlines()[:101]) + "\n")
    report = analyze_timing(folder, bdf=bdf, stop_sample=1800)
    data = _summary(report)["runs"][0]
    assert data["receiver"]["delay_ms"]["n"] == 1
    assert data["receiver"]["delay_ms"]["sd"] is None
    assert data["software"]["valid_count"] == 100
    with (report.parent / "events.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert sum(row["reason"] == "not_presented" for row in rows) == 4
    assert all(not row["delay_ms"] for row in rows if row["reason"] == "not_presented")


def test_reject_stale_or_conflicting_receiver_evidence(tmp_path, monkeypatch):
    from fpvs_studio.tools import biosemi

    folder = tmp_path / "bench"
    bdf = synthetic(folder)
    doc = read_object(folder / "timing.json")
    path = folder / "timing.json"
    _write(path, dict(doc, mode="bench", backend="null"))
    with pytest.raises(ValueError, match="confirmed serial"):
        analyze_timing(folder, bdf=bdf)
    _write(path, doc)
    mapping = folder / "map.json"
    mapping.write_text('{"synthetic-01": {}, "synthetic-01": {}}')
    with pytest.raises(ValueError, match="Repeated JSON"):
        analyze_timing(folder, mapping=mapping)
    read_bdf = biosemi.analyze_bdf

    def change_recording(*args, **kwargs):
        result = read_bdf(*args, **kwargs)
        with bdf.open("ab") as stream:
            stream.write(b"new")
        return result

    monkeypatch.setattr(biosemi, "analyze_bdf", change_recording)
    with pytest.raises(ValueError, match="changed during analysis"):
        analyze_timing(folder, bdf=bdf)
    assert not (folder / "analysis").exists()


def test_legacy_audit_writes_outside_study(tmp_path):
    source = tmp_path / "study" / "runs" / "001" / "session"
    source.mkdir(parents=True)
    _write(
        source / "runspec.json",
        {
            "run_id": "test",
            "display": {"total_frames": 2, "refresh_hz": 60},
        },
    )
    (source / "frame_intervals.csv").write_text("frame_index,interval_s\n0,0.0167\n")
    report = analyze_timing(source)
    assert report.parent == tmp_path / ".fpvs-studio" / "timing-analysis"
    assert not list((tmp_path / "study").rglob("report.html"))
