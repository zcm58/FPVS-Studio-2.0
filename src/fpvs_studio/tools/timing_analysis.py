"""Offline timing analysis for Studio logs, BioSemi BDFs and synchronized sample CSVs."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fpvs_studio import __version__
from fpvs_studio.tools.timing_criteria import LabCriteria, assess
from fpvs_studio.tools.timing_logs import (
    Row,
    RunLog,
    file_digest,
    load_logs,
    log_integer,
    read_object,
    software_qc,
)
from fpvs_studio.tools.timing_report import write_report

if TYPE_CHECKING:
    from fpvs_studio.tools.detector_calibration import Calibration

Selection = tuple[Path, int, int | None]


def _selections(
    runs: dict[str, RunLog],
    bdf: Path | None,
    mapping: Path | None,
    run_id: str | None,
    start: int,
    stop: int | None,
) -> dict[str, Selection]:
    if run_id is not None and run_id not in runs:
        raise ValueError("Unknown run ID. Choose one of: " + ", ".join(runs))
    if mapping is None:
        if bdf is None:
            if start or stop is not None:
                raise ValueError("Select a recording before setting sample boundaries.")
            return {}
        if len(runs) > 1 and not run_id:
            raise ValueError("Select a run ID and one recording segment, or provide a run mapping.")
        return {run_id or next(iter(runs)): (bdf, start, stop)}
    if bdf or run_id or start or stop is not None:
        raise ValueError("Use a mapping alone or a single recording selection.")
    selections: dict[str, Selection] = {}
    for key, entry in read_object(mapping).items():
        if key not in runs or not isinstance(entry, dict):
            raise ValueError("Map existing run IDs to objects with a recording path.")
        fields = set(entry) & {"recording", "bdf"}
        if len(fields) != 1:
            raise ValueError("Use exactly one recording or bdf path for each run.")
        name = entry[fields.pop()]
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Select a recording path for each mapped run.")
        path = (mapping.parent / name).resolve(strict=True)
        first, last = entry.get("start_sample", 0), entry.get("stop_sample")
        if (
            type(first) is not int
            or first < 0
            or (last is not None and (type(last) is not int or last <= first))
        ):
            raise ValueError("Supply ordered, nonnegative integer sample boundaries.")
        for other, a, b in selections.values():
            if path.samefile(other) and (b is None or first < b) and (last is None or a < last):
                raise ValueError("A recording sample range cannot be assigned to two runs.")
        selections[key] = path, first, last
    if not selections:
        raise ValueError("The recording mapping is empty.")
    return selections


def _commands(run: RunLog) -> list[Row]:
    """Preserve planned commands separately from PC callbacks and receiver observations."""
    rows = [
        {
            "source": "compiled",
            "frame_index": t["frame_index"],
            "code": t["code"],
            "label": t.get("label"),
        }
        for t in run.info.get("triggers", [])
    ]
    for item in run.writes:
        rows.append(
            {
                "source": "host",
                "frame_index": log_integer(item["frame_index"]),
                "code": log_integer(item["code"]),
                "callback_s": float(item["time_s"])
                if item.get("time_s") not in (None, "")
                else None,
                "write_status": item.get("status"),
                "backend": item.get("backend_name"),
                "label": item.get("label"),
            }
        )
    return rows


def _revision(path: Path) -> tuple[int, ...]:
    status = path.stat()
    return status.st_dev, status.st_ino, status.st_size, status.st_mtime_ns


def _confirmed_backend(manifest: Row, sample_csv: bool) -> bool:
    if manifest.get("operator_confirmed") is not True:
        return False
    transport = manifest.get("backend")
    selected = manifest.get("recording_backend") or transport
    if not sample_csv:
        return transport == "serial" and selected in {"serial", "biosemi_active_three"}
    from fpvs_studio.core.recording_hardware import (
        recording_hardware_definitions,
        recording_trigger_transport,
    )

    return any(
        item.recording_backend == selected
        and recording_trigger_transport(item.recording_backend) == transport
        for item in recording_hardware_definitions()
    )


def _check_csv_rate(manifest: Row, saved_hz: float, warnings: list[str]) -> None:
    setting = {
        "ant_mylab_ttl": "ant_sampling_rate_hz",
        "brainproducts_parallel": "brainproducts_sampling_rate_hz",
        "brainproducts_triggerbox": "brainproducts_sampling_rate_hz",
    }.get(manifest.get("recording_backend", ""))
    if setting and manifest.get(setting) and manifest[setting] != saved_hz:
        warnings.append(
            "Saved CSV rate differs from the recorder setting. "
            "Analysis uses the saved rate. Verify the export was not resampled."
        )


def _analyze(
    source: Path,
    *,
    threshold: float,
    bdf: Path | None,
    mapping: Path | None,
    run_id: str | None,
    start_sample: int,
    stop_sample: int | None,
    active_low: bool,
    code_mask: int,
    detector_mask: int,
    detector_threshold: float | None,
    channel: str | None,
    dark_level: float | None,
    white_level: float | None,
    codes: Sequence[int] | None,
    window_ms: float | None,
) -> tuple[Row, list[Row], list[Row]]:
    manifest, runs = load_logs(source)
    selections = _selections(runs, bdf, mapping, run_id, start_sample, stop_sample)
    if not selections and any(
        item is not None for item in (detector_threshold, channel, dark_level, white_level)
    ):
        raise ValueError("Choose a sample CSV or BDF before setting analog detector options.")
    mode = manifest.get("mode")
    if selections and (not manifest or mode in {"test", "pilot"}):
        raise ValueError("Receiver matching requires a bench marker plan outside Test/Pilot.")
    if selections and mode not in {"bench", "synthetic"}:
        raise ValueError("Cannot identify the acquisition mode for this recording.")
    synthetic = mode == "synthetic"
    report: Row = {
        "schema": "fpvs-timing-analysis/1",
        "analysis_version": __version__,
        "evidence": "synthetic"
        if synthetic
        else ("recorded hardware" if selections else "software-only"),
        "configuration": {
            key: manifest[key]
            for key in (
                "studio_version",
                "commit",
                "dirty",
                "os",
                "mode",
                "marker",
                "backend",
                "recording_backend",
                "recording_selection_source",
                "parallel_port_address",
                "udp_port",
                "brainproducts_amplifier",
                "brainproducts_sampling_rate_hz",
                "ant_sampling_rate_hz",
                "serial_port",
                "baudrate",
                "pulse_width_ms",
                "display",
                "warmup_frames",
                "native_threshold_multiplier",
                "started_utc",
                "operator_confirmed",
            )
            if key in manifest
        },
        "acquisition_state": manifest.get("state", "legacy export"),
        "sidecar_sha256": file_digest(source / "timing.json") if manifest else None,
        "runs": [],
    }
    notes = manifest.get("notes") or {}
    if notes.get("standard_protocol") == "fpvs-6hz-v1" and notes.get("standard_cycles") in (
        "12",
        "120",
    ):
        report["configuration"].update(
            standard_protocol="fpvs-6hz-v1", standard_cycles=int(notes["standard_cycles"])
        )
    station = manifest.get("workstation") or {}
    if station:
        report["configuration"]["workstation"] = {
            key: station[key]
            for key in ("station", "os", "monitor", "gpu", "driver", "refresh")
            if isinstance(station.get(key), str)
        }
    events: list[Row] = []
    intervals: list[Row] = []
    digests: dict[Path, str] = {}
    revisions: dict[Path, tuple[int, ...]] = {}
    for key, run in runs.items():
        if run_id is not None and key != run_id:
            continue
        qc, software = software_qc(run, threshold)
        warnings = list(run.info.get("warnings", []))
        full = qc["valid_count"] == qc["expected_count"]
        if not full:
            warnings.append("Incomplete flip coverage. Missing intervals are unknown.")
        cadence = (run.info.get("playback_cadence") or {}).get("status")
        if cadence == "incomplete_flip_timing":
            full = False
            warnings.append(
                "Flip timestamps are incomplete. Interval coverage may include host clock "
                "fallbacks. Optical agreement is unavailable."
            )
        if run.info["state"] != "completed" or manifest.get("state", "completed") != "completed":
            warnings.append("Incomplete or unconfirmed playback. Review run state and boundaries.")
        # Keep arbitrary user-entered notes, full file paths and research data out of reports.
        metadata = {
            k: v
            for k, v in run.info.items()
            if k
            in (
                "run_id",
                "state",
                "plan_sha256",
                "geometry",
                "requested_refresh_hz",
                "measured_refresh_hz",
                "lead_in_frames",
                "requested_base_hz",
                "requested_oddball_hz",
                "frames_per_stimulus",
                "realized_base_hz",
                "realized_oddball_hz",
                "oddball_every_n",
                "stimulus_count",
                "oddball_count",
                "pulse_count",
                "completed_frames",
                "playback_cadence",
            )
        }
        result = {
            **metadata,
            "software": qc,
            "warnings": warnings,
            "evidence": "synthetic"
            if synthetic
            else ("recorded hardware" if key in selections else "software-only"),
        }
        if mode in {"test", "pilot"}:
            result["software_only_launch"] = True
        report["runs"].append(result)
        commands = _commands(run)
        if run.info["state"] == "completed" and mode in {"bench", "synthetic"}:
            backend = "synthetic" if synthetic else manifest.get("backend")
            status = "synthetic" if synthetic else "sent"
            triggers_planned = run.info["triggers"]
            host = commands[len(triggers_planned):]
            if len(host) != len(triggers_planned) or any(
                write["write_status"] != status or write["backend"] != backend
                or any(write[k] != event[k] for k in ("frame_index", "code", "label"))
                for write, event in zip(host, triggers_planned, strict=True)
            ):
                warnings.append(
                    "Host trigger writes are incomplete or disagree with the bench plan. "
                    "Review the trigger log."
                )
        events.extend({"run_id": key, **row} for row in commands)
        intervals.extend({"run_id": key, "source": "flip", **r} for r in software)
        if key not in selections:
            events.extend({"run_id": key, "source": "planned light", **r} for r in run.edges)
            continue
        from fpvs_studio.tools.biosemi import analyze_bdf, analyze_csv
        from fpvs_studio.tools.timing_csv import is_sample_csv

        path, start, end = selections[key]
        if run.info["state"] in {"not_started", "planned"} or run.info.get("completed_frames") == 0:
            raise ValueError("Cannot align a run without recorded stimulation frames.")
        revision = revisions.setdefault(path, _revision(path))
        sample_csv = is_sample_csv(path)
        if not synthetic and (
            not _confirmed_backend(manifest, sample_csv)
            or not run.info.get("geometry")
            or run.native.get("test_mode")
            or run.native.get("pilot_mode")
        ):
            if sample_csv:
                raise ValueError(
                    "CSV matching requires a confirmed Studio recording bench and patch geometry."
                )
            raise ValueError("BDF matching requires a confirmed serial bench and patch geometry.")
        completed = run.info.get("completed_frames")
        if type(completed) is not int or not 0 < completed <= run.info["expected_frames"]:
            raise ValueError("Recording matching needs a valid count of presented frames.")
        edges = [row for row in run.edges if row["frame_index"] < completed]
        triggers = [t for t in run.info["triggers"] if t["frame_index"] < completed]
        if completed < run.info["expected_frames"]:
            full = False
            warnings.append("Only the presented prefix was eligible for receiver matching.")
            events.extend(
                {"run_id": key, "source": "planned light", **r, "reason": "not_presented"}
                for r in run.edges
                if r["frame_index"] >= completed
            )
        if not edges and manifest["marker"]["pattern"] != "waveform":
            raise ValueError("No optical edges were commanded before playback stopped.")
        if path not in digests:
            digests[path] = file_digest(path)
        pattern = manifest["marker"]["pattern"]
        measured = (manifest.get("display") or {}).get("psychopy_measured_hz")
        result["comparison_refresh_source"] = "preflight"
        if not measured:
            measured = metadata.get("measured_refresh_hz")
            result["comparison_refresh_source"] = "run estimate"
            warnings.append(
                "No independent preflight rate. The run estimate can absorb stalls or drift."
            )
        if not measured:
            raise ValueError("Receiver comparison needs a measured playback or preflight refresh.")
        if pattern == "waveform":
            from fpvs_studio.tools.timing_waveform import analyze_waveform

            if completed != run.info["expected_frames"] or run.info["state"] != "completed":
                raise ValueError(
                    "Repeat the complete waveform test before analyzing the recording."
                )
            wave = analyze_waveform(
                path,
                source / run.info["plan"],
                run.info,
                measured,
                channel=channel,
                active_low=active_low,
                start_sample=start,
                stop_sample=end,
                code_mask=code_mask,
                dark_level=dark_level,
                white_level=white_level,
            )
            if _revision(path) != revision:
                raise ValueError("Recording changed during analysis. Select a finalized recording.")
            result["waveform"] = {**wave, "channel": channel}
            result["comparison_refresh_hz"] = measured
            result["recording_sha256" if sample_csv else "bdf_sha256"] = digests[path]
            result["recording_format"] = "csv_analog" if sample_csv else "bdf_analog"
            warnings.extend(wave["warnings"])
            if sample_csv:
                _check_csv_rate(manifest, wave["sample_rate_hz"], warnings)
            events.append(
                {
                    "run_id": key,
                    "source": "CSV" if sample_csv else "BDF",
                    "trigger_sample": wave["condition_sample"],
                    "label": "condition_start",
                }
            )
            continue
        starts = [t for t in triggers if t["label"] == "condition_start"]
        if len(starts) > 1:
            raise ValueError("Multiple condition markers. Select an unambiguous bench run.")
        condition = starts[0] if starts else {}
        analyze = analyze_csv if sample_csv else analyze_bdf
        observed = analyze(
            path,
            edges,
            measured,
            trigger_plan=triggers,
            condition_codes=[
                t["code"]
                for candidate in runs.values()
                for t in candidate.info.get("triggers", [])
                if t["label"] == "condition_start"
            ],
            pattern=pattern,
            start_sample=start,
            stop_sample=end,
            code_mask=code_mask,
            detector_mask=detector_mask,
            detector_threshold=detector_threshold,
            active_low=active_low,
            window_ms=window_ms,
            channel=channel,
            codes=codes,
            threshold=threshold,
            condition_code=condition.get("code"),
            condition_frame=condition.get("frame_index", 0),
            software_long_frames=[r["frame_index"] + 1 for r in software if r["long"]]
            if full
            else None,
        )
        if _revision(path) != revision:
            raise ValueError("Recording changed during analysis. Select a finalized recording.")
        if sample_csv:
            result["recording_format"] = observed["summary"]["recording_format"]
            result["recording_sha256"] = digests[path]
            _check_csv_rate(manifest, observed["summary"]["sample_rate_hz"], warnings)
        else:
            result["bdf_sha256"] = digests[path]
            if channel:
                result["recording_format"] = "bdf_analog"
        result["comparison_refresh_hz"] = measured
        result["receiver"] = observed["summary"]
        warnings.extend(observed["warnings"])
        planned = {r["frame_index"]: r for r in run.edges}
        for item in observed["events"]:
            events.append(
                {
                    "run_id": key,
                    "source": "CSV" if sample_csv else "BDF",
                    **planned.get(item.get("frame_index"), {}),
                    **item,
                }
            )
        intervals.extend({"run_id": key, "source": "optical", **r} for r in observed["intervals"])
    return report, events, intervals


def analyze_timing(
    source: Path,
    *,
    output: Path | None = None,
    threshold: float = 1.5,
    bdf: Path | None = None,
    mapping: Path | None = None,
    run_id: str | None = None,
    start_sample: int = 0,
    stop_sample: int | None = None,
    active_low: bool = True,
    code_mask: int = 0xFF,
    detector_mask: int = 0x0400,
    detector_threshold: float | None = None,
    channel: str | None = None,
    dark_level: float | None = None,
    white_level: float | None = None,
    codes: Sequence[int] | None = None,
    window_ms: float | None = None,
    comparisons: tuple[Path, ...] = (),
    history: Path | None = None,
    criteria: LabCriteria | None = None,
    calibration: Calibration | None = None,
) -> Path:
    """Create a fresh report directory. Never update a source or a previous analysis."""
    if source.is_file():
        if source.name not in {
            "timing.json",
            "run_summary.json",
            "session_summary.json",
            "frame_intervals.csv",
            "runspec.json",
            "session_plan.json",
        }:
            raise ValueError("Choose the Studio timing export folder or its timing.json.")
        source = source.parent
    try:
        report, events, intervals = _analyze(
            source,
            threshold=threshold,
            bdf=bdf,
            mapping=mapping,
            run_id=run_id,
            start_sample=start_sample,
            stop_sample=stop_sample,
            active_low=active_low,
            code_mask=code_mask,
            detector_mask=detector_mask,
            detector_threshold=detector_threshold,
            channel=channel,
            dark_level=dark_level,
            white_level=white_level,
            codes=codes,
            window_ms=window_ms,
        )
    except (KeyError, TypeError, IndexError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Malformed Studio timing export or mapping: {exc}") from exc
    if output is None:
        if (source / "timing.json").is_file():
            output = source / "analysis"
        else:
            # A detailed legacy session can sit several levels below project/runs.
            # Keep all generated files outside the selected study.
            output = source.parent / "timing-analysis"
            for parent in source.resolve().parents:
                if parent.name.casefold() == "runs":
                    output = parent.parent.parent / ".fpvs-studio" / "timing-analysis"
                    break
    from fpvs_studio.tools.timing_review import compare, remember

    if calibration is not None:
        # A logical light column and a packed Status word are both digital CSV
        # recordings. Only the latter can use the calibrated input bit.
        for run in report["runs"]:
            rx = run.get("receiver") or {}
            if (
                not calibration.ok
                or calibration.active_low is None
                or rx.get("sample_rate_hz") != calibration.sample_rate_hz
                or rx.get("detector_mask") != calibration.detector_mask
                or rx.get("detector_threshold") != calibration.detector_threshold
                or rx.get("channel") != calibration.channel
                or rx.get("units") != calibration.units
                or rx.get("active_low") not in (None, calibration.active_low)
            ):
                raise ValueError(
                    "The detector settings or sample rate changed. Choose the matching "
                    "timed recording or repeat the check with the new settings."
                )
        report["calibration"] = calibration.as_dict()
    if criteria is not None:
        assess(report, criteria)
    if history or comparisons:
        compare(report, comparisons, history)
    result = write_report(output, report, events, intervals)
    if history:
        remember(report, history)
    return result


def _mask(value: str) -> int:
    return int(value, 0)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Bench or detailed Studio export folder")
    parser.add_argument("--output", type=Path, help="New report folder (existing data kept)")
    parser.add_argument("--threshold", type=float, default=1.5, help="Diagnostic multiplier of T")
    parser.add_argument("--run-id")
    parser.add_argument(
        "--recording", "--bdf", dest="bdf", type=Path, help="BioSemi BDF or synchronized sample CSV"
    )
    parser.add_argument(
        "--mapping", type=Path, help="JSON from run ID to recording and sample bounds"
    )
    parser.add_argument("--start-sample", type=int, default=0)
    parser.add_argument("--stop-sample", type=int, help="Exclusive end sample")
    parser.add_argument("--code-mask", type=_mask, default=0x00FF)
    parser.add_argument("--detector-mask", type=_mask, default=0x0400)
    parser.add_argument(
        "--detector-threshold", type=float, help="Calibrated cutoff in analog detector units"
    )
    parser.add_argument(
        "--compare",
        dest="comparisons",
        type=Path,
        action="append",
        default=[],
        help="Another standard run summary.json, repeatable",
    )
    parser.add_argument("--channel", help="Analog BDF detector channel label")
    parser.add_argument(
        "--dark-level", type=float, help="Measured dark reference for waveform depth"
    )
    parser.add_argument(
        "--white-level", type=float, help="Measured white reference for waveform depth"
    )
    parser.add_argument("--active-high", dest="active_low", action="store_false")
    parser.add_argument("--code", dest="codes", type=_mask, action="append", help="Filter a code")
    parser.add_argument("--window-ms", type=float, help="Symmetric matching radius in ms")
    args: dict[str, Any] = vars(parser.parse_args(argv))
    try:
        sys.stdout.write(str(analyze_timing(**args)) + "\n")
    except (ValueError, OSError, csv.Error) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
