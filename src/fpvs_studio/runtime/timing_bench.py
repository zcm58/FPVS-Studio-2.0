"""One-shot timing bench. Only assets are read from the study's project root."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import platform
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fpvs_studio import __version__
from fpvs_studio.core.enums import EngineName
from fpvs_studio.core.optical_marker import OpticalSettings, PatchGeometry, compile_marker
from fpvs_studio.core.paths import app_data_dir, validate_project_relative_path
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.serialization import atomic_text_write
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.engines.base import PresentationEngine
from fpvs_studio.runtime.display_refresh import DisplayRefreshVerification
from fpvs_studio.runtime.launcher import LaunchSettings, LaunchSettingsError
from fpvs_studio.runtime.recording import (
    RecordingConfigurationError,
    recording_snapshot,
    validate_recording_configuration,
)
from fpvs_studio.runtime.run_worker import RuntimeWorker

_NOTE_KEYS = {
    "monitor",
    "connection",
    "gpu",
    "variable_refresh",
    "sensor_threshold",
    "bdf_sampling",
    "standard_protocol",
    "standard_cycles",
}


def validate_bench(settings: LaunchSettings, session: SessionPlan) -> None:
    marker = settings.timing_validation
    if sys.platform != "win32" or settings.engine_name != EngineName.PSYCHOPY:
        raise LaunchSettingsError("The timing bench requires Windows and PsychoPy.")
    if (
        not settings.fullscreen
        or not settings.verify_refresh_rate
        or not settings.timing_warmup_frames
    ):
        raise LaunchSettingsError("Use fullscreen, refresh verification and a black warmup.")
    if not marker or marker.pattern == "off":
        raise LaunchSettingsError("Choose a timing pattern for this launch.")
    try:
        backend = validate_recording_configuration(asdict(settings))
    except RecordingConfigurationError as exc:
        raise LaunchSettingsError(str(exc)) from exc
    if backend != "null" and not (
        settings.serial_enabled and settings.recording_operator_confirmed
    ):
        raise LaunchSettingsError("Confirm the configured recording output or choose Test Mode.")
    if (
        session.continuation
        or not session.total_runs
        or settings.sharing_protocol_sha256
        or settings.toolbox_handoff_config
    ):
        raise LaunchSettingsError("Use an independent bench session without study handoff.")
    if set(settings.timing_notes or {}) - _NOTE_KEYS:
        raise LaunchSettingsError("Only device and display notes belong in timing evidence.")
    seen = set()
    for entry in session.ordered_entries():
        name = validate_project_relative_path(entry.run_id)
        if "/" in name or name.casefold() in seen or entry.run_id != entry.run_spec.run_id:
            raise LaunchSettingsError("Timing validation needs unique, safe run IDs.")
        seen.add(name.casefold())
        compile_marker(entry.run_spec, marker)
        if marker.pattern == "waveform" and backend != "null":
            if len(entry.run_spec.stimulus_sequence) < 8:
                raise LaunchSettingsError("Record at least eight images for waveform analysis.")
            events = entry.run_spec.trigger_events
            starts = [t for t in events if t.label == "condition_start"]
            if len(starts) != 1 or sum(t.code == starts[0].code for t in events) != 1:
                raise LaunchSettingsError("Waveform analysis needs a unique condition-start code.")


def _revision() -> dict[str, Any]:
    root = Path(__file__).resolve().parents[3]
    if (root / ".git").exists() and not getattr(sys, "frozen", False):

        def git(*args: str) -> str:
            return subprocess.check_output(
                ["git", *args],
                cwd=root,
                timeout=3,
                text=True,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).strip()

        try:
            return {"commit": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))}
        except (OSError, subprocess.SubprocessError):
            pass
    return {"commit": None, "dirty": None}


def write_plan(path: Path, spec: RunSpec, marker: OpticalSettings) -> dict[str, Any]:
    """Persist planned commands before exposure. No observed luminance is inferred."""
    plan = compile_marker(spec, marker)
    display, condition = spec.display, spec.condition
    pulses = {event.frame_index: event for event in plan.onsets}
    images = {image.on_start_frame: image for image in spec.stimulus_sequence}
    image = spec.stimulus_sequence[0]
    previous = plan.baseline
    levels = plan.palette or (marker.black, marker.white)
    triggers: dict[int, list[int]] = {}
    for event in spec.trigger_events:
        triggers.setdefault(event.frame_index, []).append(event.code)
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "frame_index",
                "sequence_index",
                "role",
                "stimulus_onset",
                "commanded_level",
                "edge",
                "event_id",
                "mapping",
                "code",
                "expected_codes",
                "requested_s",
            ]
        )
        for frame, state in enumerate(plan.states):
            image = images.get(frame, image)
            pulse = pulses.get(frame)
            # Grayscale commands have no binary edges or trigger-to-light pairs.
            edge = ""
            if not plan.palette and state != previous:
                edge = "rising" if state else "falling"
            # Preserve image-onset phase when cadence rounds to whole frames.
            requested = (
                image.sequence_index / condition.base_hz
                + (frame - image.on_start_frame) / display.refresh_hz
            )
            writer.writerow(
                [
                    frame,
                    image.sequence_index,
                    image.role,
                    int(frame in images),
                    levels[state],
                    edge,
                    f"f{frame}" if edge else "",
                    pulse.mapping if pulse else "",
                    pulse.code if pulse else None,
                    "|".join(map(str, triggers.get(frame, []))),
                    requested,
                ]
            )
            previous = state
    return {
        "run_id": spec.run_id,
        "plan": path.name,
        "plan_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "expected_frames": display.total_frames,
        "lead_in_frames": spec.pre_stream_fixation_frames,
        "baseline_level": marker.black,
        "offset_level": marker.black,
        "last_level": levels[previous],
        "requested_refresh_hz": display.refresh_hz,
        "requested_base_hz": condition.base_hz,
        "requested_oddball_hz": condition.oddball_hz,
        "oddball_every_n": condition.oddball_every_n,
        "frames_per_stimulus": display.frames_per_stimulus,
        "realized_base_hz": display.refresh_hz / display.frames_per_stimulus,
        "realized_oddball_hz": (
            display.refresh_hz / display.frames_per_stimulus / condition.oddball_every_n
        ),
        "stimulus_count": len(images),
        "oddball_count": sum(i.role == "oddball" for i in images.values()),
        "pulse_count": len(pulses),
        "triggers": [t.model_dump(mode="json") for t in spec.trigger_events],
        "warnings": list(plan.warnings),
        "state": "planned",
    }


def execute_bench(
    project_root: Path,
    session: SessionPlan,
    settings: LaunchSettings,
    options: dict[str, object],
    engine: PresentationEngine,
    verification: DisplayRefreshVerification | None,
) -> Path:
    from fpvs_studio.tools.timing_analysis import analyze_timing

    marker = settings.timing_validation
    assert marker is not None
    geometry: dict[str, PatchGeometry] = {}
    options["optical_geometry"] = geometry
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = app_data_dir(project_root.parent) / "timing-validation"
    if base.resolve() != project_root.parent.resolve() / ".fpvs-studio" / "timing-validation":
        raise LaunchSettingsError("Choose an unlinked Studio timing output directory.")
    root = base / f"{stamp}-{uuid4().hex[:12]}"
    root.mkdir(parents=True, exist_ok=False)
    recording = recording_snapshot(options)
    backend = recording.effective_backend
    runs: list[dict[str, Any]] = []
    from fpvs_studio.tools.timing_workstation import workstation

    station = workstation(settings.display_device_name)
    if session.total_runs:
        station["refresh"] = f"{session.ordered_entries()[0].run_spec.display.refresh_hz:g}"
    manifest: dict[str, Any] = {
        "workstation": station,
        "schema": "fpvs-timing/1",
        "state": "preparing",
        "session_id": session.session_id,
        "studio_version": __version__,
        **_revision(),
        "os": platform.platform(),
        "started_utc": stamp,
        "mode": "pilot"
        if settings.pilot_mode
        else ("test" if settings.experiment_test_mode else "bench"),
        "marker": marker.model_dump(mode="json"),
        "notes": settings.timing_notes or {},
        "recording_backend": recording.selected_backend,
        "recording_selection_source": recording.selection_source,
        "backend": backend,
        "serial_port": recording.serial_port,
        "baudrate": recording.serial_baudrate,
        "parallel_port_address": recording.parallel_port_address if backend != "null" else None,
        "udp_host": recording.udp_host if backend == "unicorn_udp" else None,
        "udp_port": recording.udp_port if backend == "unicorn_udp" else None,
        "pulse_width_ms": (
            settings.serial_pulse_width_ms
            if backend == "serial"
            else recording.trigger_pulse_width_ms
        ),
        "brainproducts_amplifier": recording.brainproducts_amplifier,
        "brainproducts_sampling_rate_hz": recording.brainproducts_sampling_rate_hz,
        "ant_sampling_rate_hz": recording.ant_sampling_rate_hz,
        "operator_confirmed": backend != "null" and settings.recording_operator_confirmed,
        "native_threshold_multiplier": settings.timing_miss_threshold_multiplier,
        "warmup_frames": settings.timing_warmup_frames,
        "display": asdict(verification) if verification else None,
        "runs": runs,
    }

    def save(state: str) -> None:
        manifest["state"] = state
        for run in runs:
            actual = geometry.get(run["run_id"])
            run["geometry"] = asdict(actual) if actual else None
        atomic_text_write(root / "timing.json", json.dumps(manifest, indent=2, allow_nan=False))

    save("preparing")
    try:
        for index, entry in enumerate(session.ordered_entries()):
            runs.append(write_plan(root / f"plan-{index:03}.csv", entry.run_spec, marker))
        save("running")
        summary = RuntimeWorker(engine, bench_asset_root=project_root).execute_session(
            root,
            session,
            root / "detail",
            participant_number="0",
            relative_output_dir="detail",
            runtime_options=options,
        )
        by_id = {r.run_id: r for r in summary.run_results}
        for run in runs:
            result = by_id.get(run["run_id"])
            if result is None:
                run["state"] = "not_started"
                continue
            observed = result.runtime_metadata
            count = len(result.frame_intervals)
            complete = (
                not result.aborted
                and result.completed_frames == run["expected_frames"]
                and result.run_id in geometry
            )
            run.update(
                state="completed" if complete else "incomplete",
                completed_frames=result.completed_frames,
                interval_count=count,
                coverage=count / run["expected_frames"],
                measured_refresh_hz=observed.actual_refresh_hz if observed else None,
                playback_cadence=result.playback_cadence.model_dump()
                if result.playback_cadence
                else None,
            )
        save(
            "cancelled"
            if summary.aborted
            else ("completed" if all(r["state"] == "completed" for r in runs) else "incomplete")
        )
    except Exception as exc:
        manifest["failure_type"] = type(exc).__name__
        try:
            save("failed")
            analyze_timing(root)
        except Exception:
            logging.getLogger(__name__).exception("Incomplete bench QC unavailable at %s", root)
        raise
    try:
        analyze_timing(root)
    except Exception as exc:
        raise RuntimeError(
            f"Playback evidence saved in {root}. Automatic timing analysis failed. "
            f"Retry in Photodiode Test > Analyze timing. {exc}"
        ) from exc
    return root
