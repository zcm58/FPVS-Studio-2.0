"""Optional lab limits applied to saved observations after timing analysis."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite

from fpvs_studio.tools.timing_logs import Row

# Keep the same dark, readable colors in exported documents. Always include text.
ASSESSMENT_COLORS = {"green": "#00654a", "amber": "#895000", "red": "#a22623"}


@dataclass(frozen=True)
class LabCriteria:
    """Inclusive maxima per run. Unset timing limits cannot demonstrate acceptance."""

    max_delay_ms: float | None = None
    max_jitter_ms: float | None = None
    max_long_frames: int = 0
    max_edge_errors: int = 0

    def __post_init__(self) -> None:
        for value in (self.max_delay_ms, self.max_jitter_ms):
            if value is not None and (
                type(value) not in (float, int) or not isfinite(value) or value < 0
            ):
                raise ValueError("Use a finite, nonnegative timing limit or leave it blank.")
        for count in (self.max_long_frames, self.max_edge_errors):
            if type(count) is not int or count < 0:
                raise ValueError("Use whole numbers of zero or more for count limits.")


def describe_limits(limits: Row) -> str:
    def timing(key: str) -> str:
        return "unset" if limits[key] is None else f"{limits[key]:g} ms"

    return (
        f"Lab limits per run · Absolute mean delay {timing('max_delay_ms')} · "
        f"Jitter (sample SD) {timing('max_jitter_ms')} · "
        f"Long frames {limits['max_long_frames']} · "
        f"Missing + extra light changes {limits['max_edge_errors']}"
    )


def _result(color: str, title: str, message: str, issues: list[str]) -> Row:
    return {"color": color, "title": title, "message": message, "issues": issues}


def _assess_run(report: Row, run: Row, limits: LabCriteria) -> Row:
    sw = run["software"]
    cfg = report["configuration"]
    receiver = run.get("receiver")
    signal = receiver or run.get("waveform")
    synthetic = "synthetic" in (run["evidence"], report["evidence"], cfg.get("mode"))
    failures: list[str] = []
    review: list[str] = []

    if (
        report["acquisition_state"] != "completed"
        or run["state"] != "completed"
        or not sw["expected_count"]
        or sw["valid_count"] != sw["expected_count"]
        or sw["long_count"] is None
    ):
        review.append("Timing coverage is incomplete. Repeat the full recording.")
    if sw["long_count"] is not None and sw["long_count"] > limits.max_long_frames:
        failures.append(
            f"Long frames exceed the limit ({sw['long_count']} observed, "
            f"{limits.max_long_frames} allowed). "
            "Check display refresh and close background tasks."
        )

    if signal:
        if signal.get("code_sequence_match") is False or not signal.get("trigger_count"):
            failures.append("Trigger codes differ from the plan. Check the file and trigger cable.")
        elif signal.get("code_sequence_match") is not True:
            review.append("The trigger sequence could not be verified. Check the recording.")

    if receiver:
        errors = receiver["unmatched_edge_count"] + receiver["extra_edge_count"]
        if errors > limits.max_edge_errors:
            failures.append(
                f"Missing or extra light changes exceed the limit ({errors} observed, "
                f"{limits.max_edge_errors} allowed). Reposition the sensor and recalibrate."
            )
        if receiver.get("possible_chatter_count"):
            review.append("Rapid signal changes detected. Shield the sensor and recalibrate.")
        if receiver.get("optical_gap_count"):
            review.append("Gaps in the light signal need review. Compare the frame intervals.")

    if receiver and cfg["marker"]["pattern"] in {"oddball", "stimulus"}:
        delay = receiver["delay_ms"]
        if not receiver.get("matched_edge_count") or delay["n"] < 2:
            review.append("At least two paired light and trigger events are needed for jitter.")
        if cfg["marker"]["pattern"] == "oddball" and delay["n"] != run.get("pulse_count"):
            review.append("Some pulses could not be paired. Check the trigger and light signals.")
        if not synthetic and (limits.max_delay_ms is None or limits.max_jitter_ms is None):
            review.append(
                "Ask your lab lead for the delay and jitter limits. "
                "Enter them under Advanced settings > Lab limits to check this run."
            )
        for name, key, limit in (
            ("Absolute mean delay", "mean", limits.max_delay_ms),
            ("Jitter", "sd", limits.max_jitter_ms),
        ):
            value = delay[key]
            if value is None or not isfinite(value):
                review.append(f"{name} is unavailable. Check timing pairs and repeat.")
            elif limit is not None and abs(value) > limit:
                # Avoid showing e.g. "1 ms exceeds 1 ms" due to rounding.
                observed = f"{abs(value):.6g}"
                if observed == f"{limit:g}":
                    observed = str(abs(value))
                failures.append(
                    f"{name} of {observed} ms exceeds the {limit:g} ms limit. "
                    "Check the display and trigger setup, then repeat."
                )
    elif signal:
        review.append("Use the oddball test to assess trigger delay and jitter.")
    if run["warnings"] and not failures and not review:
        review.append("Review the recording warnings before accepting the timing.")

    issues = failures + review
    if synthetic:
        return _result(
            "amber",
            "Simulation only",
            "These are practice results. No equipment was tested.",
            issues,
        )
    if (
        not signal
        or run["evidence"] != "recorded hardware"
        or report["evidence"] != "recorded hardware"
        or cfg.get("mode") != "bench"
        or cfg.get("operator_confirmed") is not True
    ):
        return _result(
            "amber",
            "Hardware timing unverified",
            "Use a timed recording made with real triggers and a detector.",
            issues,
        )
    if failures:
        return _result("red", "Check failed", issues[0], issues)
    if review:
        return _result("amber", "Review needed", issues[0], issues)
    return _result(
        "green",
        "Within lab limits",
        "The recorded timing meets the selected limits for this run.",
        [],
    )


def assess(report: Row, criteria: LabCriteria) -> None:
    """Attach limits and outcomes to a fresh analysis without changing the raw metrics."""
    report["criteria"] = asdict(criteria)
    for run in report["runs"]:
        run["assessment"] = _assess_run(report, run, criteria)
    outcomes = [r["assessment"] for r in report["runs"]]
    if len(outcomes) == 1:
        report["assessment"] = outcomes[0]
        return
    if not outcomes:
        report["assessment"] = _result("amber", "No measurements", "Select a run.", [])
        return
    worst = max(outcomes, key=lambda r: ("green", "amber", "red").index(r["color"]))
    color = worst["color"]
    issues = [
        f"Run {i} · {a['message']}" for i, a in enumerate(outcomes, 1) if a["color"] != "green"
    ]
    report["assessment"] = _result(
        color,
        worst["title"],
        f"Review {len(issues)} of {len(outcomes)} runs."
        if issues
        else f"All {len(outcomes)} runs meet the selected limits.",
        issues,
    )
