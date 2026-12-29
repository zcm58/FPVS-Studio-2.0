"""Read one authoritative export level. Only timing fields leave this module."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fpvs_studio.core.frame_validation import frames_per_stimulus
from fpvs_studio.core.trigger_codes import FIXATION_LEAD_IN, validate_event_trigger_code

Row = dict[str, Any]


def read_object(path: Path) -> Row:
    def unique(pairs: list[tuple[str, Any]]) -> Row:
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError(f"Repeated JSON key in {path.name}. Use a unique key per entry.")
        return obj

    obj = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    if not isinstance(obj, dict):
        raise ValueError(f"Expected a JSON object in {path.name}.")
    return obj


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class RunLog:
    info: Row
    native: Row = field(default_factory=dict)
    intervals: list[Row] = field(default_factory=list)
    writes: list[Row] = field(default_factory=list)
    edges: list[Row] = field(default_factory=list)
    level: str = "unavailable"
    source_hashes: dict[str, str] = field(default_factory=dict)


def log_integer(value: object) -> int:
    """CSV contains integer text. JSON must have an actual integer."""
    if type(value) is int or isinstance(value, str):
        return int(value)
    raise ValueError("Expected an integer frame index or code in the timing log.")


def _planned_triggers(info: Row) -> dict[int, Row]:
    commands: dict[int, Row] = {}
    for event in info["triggers"]:
        frame = event["frame_index"]
        if (type(frame) is not int or frame in commands or frame >= info["expected_frames"]
                or type(event["code"]) is not int):
            raise ValueError("Invalid trigger coordinate in the bench frame plan.")
        validate_event_trigger_code(event["code"])
        if frame < 0 and (event["label"] != FIXATION_LEAD_IN or frame != -info["lead_in_frames"]):
            raise ValueError("Invalid fixation trigger in the bench frame plan.")
        commands[frame] = event
    if list(commands) != sorted(commands):
        raise ValueError("Triggers are out of order in the bench frame plan.")
    return commands


def _check_plan_timing(info: Row) -> None:
    for key in (
        "expected_frames", "lead_in_frames", "frames_per_stimulus", "oddball_every_n",
        "stimulus_count", "oddball_count", "pulse_count",
    ):
        if type(info.get(key)) is not int or info[key] < 0:
            raise ValueError(f"Invalid {key} in the bench frame plan.")
    for key in (
        "requested_refresh_hz", "requested_base_hz", "requested_oddball_hz",
        "realized_base_hz", "realized_oddball_hz",
    ):
        value = info.get(key)
        if (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value <= 0
        ):
            raise ValueError(f"Invalid {key} in the bench frame plan.")
    refresh, base = info["requested_refresh_hz"], info["requested_base_hz"]
    period, every = info["frames_per_stimulus"], info["oddball_every_n"]
    if (
        every < 2 or period != frames_per_stimulus(refresh, base)
        or not info["expected_frames"]
        or info["expected_frames"] != period * info["stimulus_count"]
        or info["requested_oddball_hz"] != base / every
        or info["realized_base_hz"] != refresh / period
        or info["realized_oddball_hz"] != refresh / period / every
    ):
        raise ValueError("Inconsistent rates or counts in the bench frame plan.")


def _read_plan(root: Path, info: Row) -> list[Row]:
    path = (root / info["plan"]).resolve()
    if path.parent != root.resolve() or file_digest(path) != info["plan_sha256"]:
        raise ValueError("Frame plan location or checksum differs from the bench sidecar.")
    edges: list[Row] = []
    _check_plan_timing(info)
    commands = _planned_triggers(info)
    every = info["oddball_every_n"]
    images = oddballs = pulses = 0
    count = 0
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("Ambiguous columns in the bench frame plan.")
        for row in reader:
            if int(row["frame_index"]) != count:
                raise ValueError("Frame indices must be consecutive, starting at zero.")
            index, within = divmod(count, info["frames_per_stimulus"])
            onset = within == 0
            requested = index / info["requested_base_hz"] + within / info["requested_refresh_hz"]
            if (
                row["stimulus_onset"] != str(int(onset))
                or int(row["sequence_index"]) != index
                or float(row["requested_s"]) != requested
            ):
                raise ValueError("Image timing differs from the bench frame plan.")
            pulses += bool(row["mapping"])
            if onset:
                images += 1
                oddballs += int(row["role"] == "oddball")
                if row["role"] != ("oddball" if images % every == 0 else "base"):
                    raise ValueError("Oddball interval differs from the bench frame plan.")
            event = commands.get(count)
            expected = str(event["code"]) if event else ""
            label = "condition_start" if count == 0 else f"{row['role']}_onset"
            if row["expected_codes"] != expected or (
                event and (not onset or event["label"] != label)
            ):
                raise ValueError("Trigger schedule differs from the bench frame plan.")
            count += 1
            if row["edge"]:
                edges.append(
                    {
                        "frame_index": count - 1,
                        "edge": row["edge"],
                        "event_id": row["event_id"],
                        "code": int(row["code"]) if row["code"] else None,
                        "sequence_index": int(row["sequence_index"]),
                        "mapping": row["mapping"],
                        "requested_s": float(row["requested_s"]),
                    }
                )
    if count != info["expected_frames"]:
        raise ValueError("Incomplete bench frame plan.")
    if (images, oddballs, pulses) != (
        info["stimulus_count"], info["oddball_count"], info["pulse_count"]
    ):
        raise ValueError("Image or pulse counts differ from the bench frame plan.")
    return edges


def _index(rows: list[Row]) -> dict[str, Row]:
    result: dict[str, Row] = {}
    for row in rows:
        key = row.get("run_id")
        if not isinstance(key, str) or not key or key in result:
            raise ValueError("Expected one unambiguous record per run ID.")
        result[key] = row
    return result


def _table(folder: Path, name: str, ids: set[str], session: bool) -> dict[str, list[Row]]:
    path = folder / name
    if not path.is_file():
        return {}
    grouped: dict[str, list[Row]] = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if (not reader.fieldnames or ("run_id" in reader.fieldnames) != session
                or len(set(reader.fieldnames)) != len(reader.fieldnames)):
            raise ValueError(f"Ambiguous session/run columns in {name}.")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"Wrong number of columns in {name} at line {reader.line_num}.")
            key = row["run_id"] if session else next(iter(ids))
            if key not in ids:
                raise ValueError(f"Unidentified run in {name}.")
            grouped[key].append(row)
    return grouped


def _attach(
    folder: Path, runs: dict[str, RunLog], *, session: bool, session_id: str | None = None
) -> None:
    prefix = "session" if session else "run"
    path = folder / f"{prefix}_summary.json"
    summary = read_object(path) if path.is_file() else {}
    if session_id and summary and summary.get("session_id") != session_id:
        raise ValueError("The detailed export belongs to a different session.")
    results = _index(summary["run_results"] if session else [summary]) if summary else {}
    if results.keys() - runs.keys():
        raise ValueError("Summary and timing plan identify different runs.")
    intervals = _table(folder, "frame_intervals.csv", set(runs), session)
    writes = _table(folder, "trigger_log.csv", set(runs), session)
    sources = [path, folder / "frame_intervals.csv", folder / "trigger_log.csv"]
    if session:
        sources.append(folder / "session_plan.json")
    else:
        sources.extend([folder / "runspec.json", folder / "runtime_metadata.json"])
    hashes = {source.name: file_digest(source) for source in sources if source.is_file()}
    for key, run in runs.items():
        run.source_hashes = hashes
        record = results.get(key, {})
        if record:
            if (
                (session_id and record.get("session_id", session_id) != session_id)
                or (
                    "completed_frames" in run.info
                    and record.get("completed_frames") != run.info["completed_frames"]
                )
                or (record.get("aborted") and run.info.get("state") == "completed")
            ):
                raise ValueError("Completion or identity differs from the selected timing plan.")
            if record.get("playback_cadence"):
                run.info["playback_cadence"] = record["playback_cadence"]
        native = record.get("runtime_metadata") or {}
        if not native and not session and (folder / "runtime_metadata.json").is_file():
            native = read_object(folder / "runtime_metadata.json")
        run.native = {
            name: native.get(name)
            for name in (
                "actual_refresh_hz",
                "requested_refresh_hz",
                "timing_qc_measured_refresh_hz",
                "timing_qc_expected_interval_s",
                "timing_qc_threshold_interval_s",
                "timing_qc_first_bad_phase",
                "timing_qc_first_bad_frame_index",
                "timing_qc_strict_violation",
                "timing_qc_max_interval_s",
                "screen_width_px",
                "screen_height_px",
                "timing_qc_warmup_frames",
                "test_mode",
                "pilot_mode",
            )
        }
        run.intervals = intervals[key] if key in intervals else record.get("frame_intervals", [])
        run.writes = writes[key] if key in writes else record.get("trigger_log", [])
        run.level = prefix
        if "state" not in run.info:
            run.info["state"] = (
                "aborted"
                if record.get("aborted")
                else "completed"
                if record.get("completed_frames") == run.info["expected_frames"]
                else "unknown"
            )
        if record:
            run.info["completed_frames"] = record.get("completed_frames")
        run.info["measured_refresh_hz"] = (
            native.get("timing_qc_measured_refresh_hz")
            or native.get("actual_refresh_hz")
            or run.info.get("measured_refresh_hz")
        )


def _legacy(spec: Row) -> RunLog:
    display = spec["display"]
    if spec.get("attentional_blink") or spec.get("scene_stream") or spec.get("detection"):
        raise ValueError("Only ordinary FPVS frame logs are supported.")
    return RunLog(
        {
            "run_id": spec["run_id"],
            "requested_refresh_hz": display["refresh_hz"],
            "expected_frames": display["total_frames"],
            "frames_per_stimulus": display.get("frames_per_stimulus"),
            "triggers": [
                {k: item.get(k) for k in ("frame_index", "label", "code")}
                for item in spec.get("trigger_events", [])
            ],
            "warnings": ["No optical sidecar. This is a software-only audit."],
        }
    )


def load_logs(root: Path) -> tuple[Row, dict[str, RunLog]]:
    """Prefer session data. Per-run directories are a separate fallback, never additive."""
    manifest: Row = {}
    bench = (root / "timing.json").is_file()
    folder = root / "detail" if bench else root
    runs: dict[str, RunLog] = {}
    session_id = None
    if bench:
        manifest = read_object(root / "timing.json")
        if manifest.get("schema") != "fpvs-timing/1":
            raise ValueError("Unsupported timing sidecar version.")
        session_id = manifest.get("session_id")
        for key, info in _index(manifest["runs"]).items():
            runs[key] = RunLog(info, edges=_read_plan(root, info))
    elif (folder / "session_plan.json").is_file():
        plan = read_object(folder / "session_plan.json")
        blocks = plan["blocks"]
        session_id = plan.get("session_id")
        specs = _index([e["run_spec"] for b in blocks for e in b["entries"]])
        runs = {key: _legacy(spec) for key, spec in specs.items()}
    elif (folder / "runspec.json").is_file():
        run = _legacy(read_object(folder / "runspec.json"))
        runs[run.info["run_id"]] = run
        _attach(folder, runs, session=False)
        return manifest, runs
    elif (folder / "run_summary.json").is_file():
        record = read_object(folder / "run_summary.json")
        if record.get("aborted") is not False or not record.get("completed_frames"):
            raise ValueError("An incomplete run requires its runspec.json for coverage.")
        key = record["run_id"]
        runs[key] = RunLog(
            {
                "run_id": key,
                "expected_frames": record["completed_frames"],
                "warnings": ["Coverage denominator from completed run summary."],
            }
        )
        _attach(folder, runs, session=False)
        return manifest, runs
    if not runs:
        raise ValueError("Select the folder with timing.json, session_plan.json or runspec.json.")
    if (folder / "frame_intervals.csv").is_file() or (folder / "session_summary.json").is_file():
        _attach(folder, runs, session=True, session_id=session_id)
    else:
        for key, run in runs.items():
            subdir = (folder / key).resolve()
            if subdir.parent != folder.resolve():
                raise ValueError("Invalid run directory.")
            if subdir.is_dir():
                _attach(subdir, {key: run}, session=False, session_id=session_id)
            elif not bench:
                raise ValueError("Missing session data. Select a single detailed run folder.")
    return manifest, runs


def software_qc(run: RunLog, threshold: float) -> tuple[Row, list[Row]]:
    """Interval i spans flip i to i+1, including the final image to neutral offset."""
    native = run.native
    hz = native.get("requested_refresh_hz") or run.info.get("requested_refresh_hz")
    period = native.get("timing_qc_expected_interval_s") or (1 / hz if hz else None)
    expected = run.info["expected_frames"]
    if (
        not period
        or not math.isfinite(period)
        or period <= 0
        or type(expected) is not int
        or expected < 1
        or not math.isfinite(threshold)
        or threshold <= 1
    ):
        raise ValueError("Require a positive period, frame count and threshold above 1T.")
    limit = threshold * period
    seen: set[int] = set()
    rows: list[Row] = []
    for item in run.intervals:
        index = log_integer(item["frame_index"])
        if index in seen or not 0 <= index < expected:
            raise ValueError("Repeated or out-of-plan interval ID. Select one export level.")
        seen.add(index)
        try:
            duration = float(item["interval_s"])
            valid = duration > 0 and math.isfinite(duration)
        except (ValueError, TypeError):
            valid = False
        long = duration > limit if valid else None
        rows.append(
            {
                "frame_index": index,
                "interval_ms": 1000 * duration if valid else None,
                "expected_ms": 1000 * period,
                "threshold_ms": 1000 * limit,
                "long": long,
                "missed_estimate": (max(0, round(duration / period) - 1) if long else 0)
                if valid
                else None,
                "reason": "" if valid else "invalid_interval",
            }
        )
    valid_rows = [r for r in rows if r["long"] is not None]
    count = len(valid_rows)
    flagged = sum(r["long"] for r in valid_rows)
    return {
        "expected_ms": 1000 * period,
        "threshold_ms": 1000 * limit,
        "threshold_multiplier": threshold,
        "expected_count": expected,
        "valid_count": count,
        "invalid_count": len(rows) - count,
        "coverage_pct": 100 * count / expected,
        "long_count": flagged if count else None,
        "long_pct": 100 * flagged / count if count else None,
        "missed_estimate": sum(r["missed_estimate"] for r in valid_rows) if count else None,
        "native": native,
        "export_level": run.level,
        "source_sha256": run.source_hashes,
        "write_records": len(run.writes) if run.writes else None,
    }, rows
