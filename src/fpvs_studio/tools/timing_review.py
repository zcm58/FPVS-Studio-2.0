"""Operator guidance and de-identified comparisons of completed standard checks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from statistics import fmean, stdev
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.core.serialization import atomic_text_write
from fpvs_studio.support.storage import support_directory
from fpvs_studio.tools.timing_logs import Row, read_object

_INVALID = (
    TypeError,
    ValueError,
    KeyError,
    IndexError,
    AttributeError,
    OverflowError,
    RecursionError,
)


def guidance(run: Row) -> list[str]:
    """Point the operator to relevant next checks without setting lab acceptance limits."""
    if run.get("assessment") and run.get("evidence") == "synthetic":
        return ["For real measurements, repeat the guided test with a detector and recorder."]
    tips = []
    sw = run["software"]
    if run["state"] != "completed" or sw["expected_count"] != sw["valid_count"]:
        tips.append("Incomplete run. Repeat the whole test and keep the detailed timing files.")
    if sw["long_count"]:
        tips.append(
            "Long frames detected. Check display refresh and background activity, then repeat."
        )
    rx = run.get("receiver") or run.get("waveform")
    if not rx:
        if run.get("software_only_launch"):
            tips.append("No light measurement. Repeat with Send real markers checked.")
        else:
            tips.append("No light measurement. Add a recording made with real markers enabled.")
    else:
        if rx.get("code_sequence_match") is not True or not rx.get("trigger_count"):
            tips.append("Check the recording segment, trigger cable and codes with Trigger Tester.")
        if rx.get("possible_chatter_count") or rx.get("extra_edge_count"):
            tips.append("Extra transitions. Shield the detector from room light and recalibrate.")
        if rx.get("unmatched_edge_count"):
            tips.append("Missing transitions. Check patch position, input and signal polarity.")
        if rx.get("optical_gap_count"):
            tips.append("Optical gaps detected. Compare them with the software intervals.")
        if "waveform" in run and rx.get("modulation_depth_pct") is None:
            tips.append("Calibrate black and white with the same analog channel to measure depth.")
        if not tips and not run.get("warnings"):
            tips.append("Review measurements against your lab limits and repeat for consistency.")
    if run.get("warnings"):
        tips.append(str(run["warnings"][0]))
    return list(dict.fromkeys(tips))


def _review(run: Row, rx: Row, pattern: str) -> bool:
    sw = run["software"]
    return bool(
        run.get("warnings")
        or run.get("assessment", {}).get("color") == "red"
        or sw["long_count"] != 0
        or sw["valid_count"] != sw["expected_count"]
        or not sw["valid_count"]
        or rx.get("matched_edge_count") != rx.get("expected_edge_count")
        or rx.get("code_sequence_match") is not True
        or not rx.get("trigger_count")
        or (pattern in {"oddball", "stimulus"} and rx["delay_ms"]["n"] < 2)
        or (pattern == "oddball" and rx["delay_ms"]["n"] != run.get("pulse_count"))
        or rx.get("optical_gap_count")
        or rx.get("possible_chatter_count")
        or rx.get("unmatched_edge_count")
        or rx.get("extra_edge_count")
    )


def _patch(marker: Row) -> str:
    pattern = marker["pattern"]
    if pattern == "alternation":
        return "The patch alternated between dark and bright on successive frames."
    if pattern == "waveform":
        return "A grayscale patch followed the commanded image contrast envelope."
    event = "each stimulus onset" if pattern == "stimulus" else "oddball onsets"
    if marker.get("include_condition_start"):
        event += " and condition start"
    polarity = "dark" if marker.get("inverted") else "bright"
    frames = marker.get("pulse_frames")
    width = (f" for {frames} frame" + ("s" if frames != 1 else "")) if frames else ""
    return f"The patch pulsed {polarity}{width} at {event}."


def methods(report: Row) -> str:
    """Describe completed hardware recordings without extrapolating from demos or logs."""
    if report["evidence"] != "recorded hardware" or report["acquisition_state"] != "completed":
        return ""
    paragraphs = []
    marker = report["configuration"]["marker"]
    for i, run in enumerate(report["runs"], 1):
        if run["state"] != "completed" or run["evidence"] != "recorded hardware":
            continue
        rx = run.get("receiver") or run.get("waveform")
        if not rx:
            continue
        text = (
            f"Run {i}. {_patch(marker)} We analyzed detector and trigger channels on a shared "
            f"{rx['sample_rate_hz']:g} Hz sample grid. "
            f"The display refresh estimate was {run['comparison_refresh_hz']:.3f} Hz "
            f"({run['comparison_refresh_source']}). "
        )
        if run.get("requested_base_hz") and run.get("requested_oddball_hz"):
            text += (
                f"The requested image rate was {run['requested_base_hz']:g} Hz "
                f"with oddballs at {run['requested_oddball_hz']:g} Hz. "
            )
        if "receiver" in run:
            if rx.get("detector_threshold") is not None:
                side = "below" if rx["active_low"] else "above"
                text += (
                    f"We classified values at or {side} {rx['detector_threshold']:.6g} "
                    f"{rx.get('units') or 'recorded units'} as bright. "
                )
            text += (
                f"We matched {rx['matched_edge_count']} of {rx['expected_edge_count']} "
                f"planned optical transitions. "
            )
            delay = rx["delay_ms"]
            if marker["pattern"] == "alternation":
                text += (
                    "We compared consecutive light transitions without estimating trigger delay. "
                )
            elif delay["n"]:
                text += (
                    f"Mean detector onset minus received trigger time was {delay['mean']:.3f} ms "
                    f"across {delay['n']} uniquely matched pairs"
                )
                if delay["sd"] is not None:
                    text += f" (sample SD {delay['sd']:.3f} ms)"
                text += ". "
            else:
                text += "No unique trigger and light pairs were available to estimate delay. "
        else:
            text += (
                "We aligned the signal to the received condition-start code. "
                f"The measured optical peak was {rx['measured_hz']:.3f} Hz "
                f"with {rx['thd_pct']:.2f}% total harmonic distortion "
                f"through harmonic {len(rx['harmonics'])}. "
            )
            if rx["modulation_depth_pct"] is not None:
                text += (
                    f"The 0.5th to 99.5th percentile span was {rx['modulation_depth_pct']:.1f}% "
                    "of the calibrated detector range. "
                )
        if _review(run, rx, marker["pattern"]):
            text += "Timing checks flagged this run for review."
        paragraphs.append(text.strip())
    return "\n\n".join(paragraphs)


class _Observation(BaseModel):
    """Keep the local history strictly bounded, finite and free of raw recordings."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False, str_max_length=256, extra="forbid")
    id: str = Field(pattern="^[0-9a-f]{64}$")
    setup: str = Field(pattern="^[0-9a-f]{12}$")
    test: list[Any]
    station: str = Field(min_length=1)
    monitor: str | None
    driver: str | None
    recorded: str | None
    refresh_hz: float = Field(gt=0)
    sample_hz: float = Field(gt=0)
    mean_ms: float | None = Field(ge=-1e9, le=1e9)
    sd_ms: float | None = Field(ge=0, le=1e9)
    pairs: int | None = Field(ge=0, le=2**63)
    measured_hz: float | None = Field(gt=0, le=1e9)
    thd_pct: float | None = Field(ge=0, le=1e9)
    long_frames: int | None = Field(ge=0, le=2**63)
    optical_gaps: int | None = Field(ge=0, le=2**63)
    review: bool

    @field_validator("test")
    @classmethod
    def _protocol(cls, test: list[Any]) -> list[Any]:
        protocol, cycles, patch = test
        if protocol != "fpvs-6hz-v1" or type(cycles) is not int or cycles not in (12, 120):
            raise ValueError("Unknown standard test.")
        marker = OpticalSettings.model_validate(patch)
        if marker.pattern == "off":
            raise ValueError("No detector test.")
        return [protocol, cycles, marker.model_dump()]

    @model_validator(mode="after")
    def _consistent(self) -> _Observation:
        waveform = self.test[2]["pattern"] == "waveform"
        if any(waveform != (value is not None) for value in (self.measured_hz, self.thd_pct)):
            raise ValueError("Missing or inconsistent waveform measurements.")
        if waveform != (self.pairs is None) or bool(self.pairs) != (self.mean_ms is not None):
            raise ValueError("Inconsistent delay count.")
        if ((self.pairs or 0) > 1) != (self.sd_ms is not None):
            raise ValueError("Inconsistent delay standard deviation.")
        if self.long_frames != 0 or self.optical_gaps:
            self.review = True
        # Saved history lacks the original trigger plan. The fixed standard
        # test has one oddball per cycle and optionally one condition pulse.
        if self.test[2]["pattern"] == "oddball":
            expected = self.test[1] + int(self.test[2]["include_condition_start"])
            if self.pairs != expected:
                self.review = True
        return self


def _setup(report: Row, run: Row, rx: Row) -> str:
    """Group only matching configurations. Ignore normal refresh-estimate jitter."""
    cfg = report["configuration"]
    display = cfg.get("display") or {}
    nominal = display.get("approved_hz") or run.get("requested_refresh_hz")
    settings = [
        report.get("analysis_version"),
        [
            cfg.get(k)
            for k in (
                "workstation",
                "studio_version",
                "backend",
                "recording_backend",
                "pulse_width_ms",
                "baudrate",
                "brainproducts_amplifier",
                "serial_port",
                "parallel_port_address",
            )
        ],
        display.get("display_mode"),
        nominal or run["comparison_refresh_hz"],
        run.get("geometry"),
        run.get("plan_sha256"),
        run.get("recording_format", "bdf"),
        run["software"].get("threshold_multiplier"),
        # Automatic windows follow the measured refresh. Earlier summaries only
        # recorded the effective window, so compare those by its exact value.
        rx.get("requested_window_ms", rx.get("window_ms")),
        [
            rx.get(k)
            for k in (
                "channel",
                "units",
                "active_low",
                "code_mask",
                "detector_mask",
                "detector_threshold",
                "sample_rate_hz",
                "codes",
                "condition_code",
            )
        ],
    ]
    payload = json.dumps(settings, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(payload).hexdigest()[:12]


def _observation(report: Row) -> Row | None:
    cfg = report["configuration"]
    if (
        report.get("schema") != "fpvs-timing-analysis/1"
        or report["evidence"] != "recorded hardware"
        or cfg.get("mode") != "bench"
        or cfg.get("operator_confirmed") is not True
        or cfg.get("standard_protocol") != "fpvs-6hz-v1"
        or cfg.get("standard_cycles") not in (12, 120)
        or report["acquisition_state"] != "completed"
        or len(report["runs"]) != 1
    ):
        return None
    run = report["runs"][0]
    if run["state"] != "completed" or run["evidence"] != "recorded hardware":
        return None
    hardware = cfg.get("workstation") or {}
    waveform = cfg["marker"]["pattern"] == "waveform"
    if ("receiver" in run) == ("waveform" in run):
        return None
    rx = run["waveform" if waveform else "receiver"]
    delay = {} if waveform else rx["delay_ms"]
    return _Observation(
        id=report["sidecar_sha256"],
        setup=_setup(report, run, rx),
        test=[cfg["standard_protocol"], cfg["standard_cycles"], cfg["marker"]],
        station=hardware.get("station") or "unknown",
        monitor=hardware.get("monitor"),
        driver=hardware.get("driver"),
        recorded=cfg.get("started_utc"),
        refresh_hz=run["comparison_refresh_hz"],
        sample_hz=rx["sample_rate_hz"],
        mean_ms=delay.get("mean"),
        sd_ms=delay.get("sd"),
        pairs=delay.get("n"),
        measured_hz=rx.get("measured_hz"),
        thd_pct=rx.get("thd_pct"),
        long_frames=run["software"]["long_count"],
        optical_gaps=rx.get("optical_gap_count"),
        review=_review(run, rx, cfg["marker"]["pattern"]),
    ).model_dump()


def _history(path: Path | None) -> dict[str, Row]:
    """Read each saved row independently so one invalid row cannot block a new report."""
    if path is None:
        return {}
    try:
        if path.stat().st_size > 2_000_000:
            return {}
        items = read_object(path).get("observations")
    except (OSError, ValueError, RecursionError):
        return {}
    rows: dict[str, Row] = {}
    if isinstance(items, list):
        for item in items[-100:]:
            try:
                row = _Observation.model_validate(item).model_dump()
            except _INVALID:
                continue
            rows[row["id"]] = row
    return rows


def compare(report: Row, others: tuple[Path, ...], history: Path | None) -> None:
    """Compare like tests. A re-analysis of one sidecar is never a new repeat."""
    current = _observation(report)
    if current is None:
        if others:
            raise ValueError("Choose a completed standard test with a recording for comparison.")
        return
    observations = _history(history)
    for path in others:
        try:
            row = _observation(read_object(path))
        except _INVALID as exc:
            raise ValueError("Choose a valid completed standard test summary.json.") from exc
        if not row or row["test"] != current["test"]:
            raise ValueError("Compare recorded standard tests with the same duration and patch.")
        observations[row["id"]] = row
    observations.pop(current["id"], None)
    rows = [current] + [x for x in reversed(observations.values()) if x["test"] == current["test"]]
    statistics = []
    groups: dict[tuple[str, str], list[Row]] = {}
    for row in rows:
        if row["station"].strip().casefold() not in {"", "unknown", "n/a"} and not row["review"]:
            groups.setdefault((row["station"], row["setup"]), []).append(row)
    for (station, setup), group in sorted(groups.items()):
        for metric in ("mean_ms", "measured_hz", "thd_pct", "optical_gaps"):
            values = [x[metric] for x in group if x[metric] is not None]
            if len(values) > 1:
                statistics.append(
                    {
                        "station": station,
                        "setup": setup,
                        "metric": metric,
                        "n": len(values),
                        "mean": fmean(values),
                        "sd": stdev(values),
                    }
                )
    report["comparison"] = {"runs": rows, "statistics": statistics}


def history_path() -> Path | None:
    try:
        return support_directory().parent / "timing-validation" / "history.json"
    except (OSError, RuntimeError):
        return None


def remember(report: Row, history: Path) -> None:
    """Update local history only after the result has been written successfully."""
    current = _observation(report)
    if current is None:
        return
    saved = _history(history)
    saved.pop(current["id"], None)
    items = list(saved.values())[-99:] + [current]
    try:
        atomic_text_write(history, json.dumps({"observations": items}, allow_nan=False))
    except OSError:
        return
    # Reopening an older acquisition must not roll the saved workstation back.
    newer = any(
        row["station"] == current["station"]
        and row["test"][1] == 120
        and not row["review"]
        and (row["recorded"] or "") > (current["recorded"] or "")
        for row in saved.values()
    )
    if not newer and not current["review"] and current["test"][1] == 120:
        from fpvs_studio.tools.timing_workstation import changes, workstation

        recorded = report["configuration"].get("workstation") or {}
        if recorded.get("station") and recorded["station"] == workstation(None).get("station"):
            changes(recorded, remember=True)
