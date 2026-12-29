"""Offline, sample-domain reconciliation of planned edges and recorded sample streams."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from itertools import pairwise
from math import isfinite
from pathlib import Path
from statistics import fmean, median, stdev
from typing import Any

from fpvs_studio.tools.biosemi_status import StatusEvents, read_status

_Row = dict[str, Any]


def _statistics(values: list[float]) -> _Row:
    """Sample SD and percentiles with linear interpolation at (n-1)*p."""
    ordered = sorted(values)

    def percentile(p: float) -> float | None:
        if not ordered:
            return None
        rank = (len(ordered) - 1) * p
        lower = int(rank)
        upper = min(lower + 1, len(ordered) - 1)
        return ordered[lower] + (ordered[upper] - ordered[lower]) * (rank - lower)

    return {
        "n": len(values),
        "mean": fmean(values) if values else None,
        "median": median(values) if values else None,
        "sd": stdev(values) if len(values) >= 2 else None,
        "min": percentile(0),
        "max": percentile(1),
        "p05": percentile(0.05),
        "p95": percentile(0.95),
    }


def _plan(edges: Sequence[Mapping[str, Any]], code_mask: int) -> list[_Row]:
    rows: list[_Row] = []
    for edge in edges:
        frame, name, code = edge.get("frame_index"), edge.get("edge"), edge.get("code")
        if not isinstance(frame, int) or frame < 0 or name not in {"rising", "falling"}:
            raise ValueError("Expected planned edges with a nonnegative frame and rising/falling.")
        if rows and frame <= rows[-1]["frame_index"]:
            raise ValueError("Plan must contain one optical edge per frame in increasing order.")
        if code is not None and (not isinstance(code, int) or code <= 0 or code & ~code_mask):
            raise ValueError("A planned trigger code cannot be represented by the code mask.")
        requested = edge.get("requested_s")
        if requested is not None and not isfinite(requested):
            raise ValueError("Requested elapsed times must be finite.")
        rows.append(
            {
                "frame_index": frame,
                "edge": name,
                "code": code,
                "event_id": edge.get("event_id"),
                "requested_s": requested,
                "trigger_sample": None,
                "optical_sample": None,
                "delay_ms": None,
                "phase_error_ms": None,
                "requested_error_ms": None,
                "reason": "",
            }
        )
    if not rows:
        raise ValueError("Supply a compiled optical edge plan for recording analysis.")
    return rows


def _window(
    rows: list[_Row], hz: float, alternating: bool, window_ms: float | None
) -> tuple[float, float]:
    # Pulse polarity disambiguates the return edge. Use onset spacing, not pulse width.
    sets = (
        [rows]
        if alternating
        else [[r for r in rows if r["edge"] == direction] for direction in ("rising", "falling")]
    )
    spacing = (
        min(
            (b["frame_index"] - a["frame_index"] for seq in sets for a, b in pairwise(seq)),
            default=float("inf"),
        )
        * 1000
        / hz
    )
    if window_ms is None:
        window_ms = min(100.0, 0.49 * spacing)
    if not isfinite(window_ms) or window_ms <= 0 or window_ms >= spacing / 2:
        raise ValueError("Choose a positive matching window under half the event spacing.")
    # Use the larger disjoint *plan* aperture for clock drift. Delay measurements
    # still require light within the specified window of the received code.
    return window_ms, max(window_ms, 0.49 * spacing) if isfinite(spacing) else window_ms


def _unique(samples: list[int], target: float, radius: float) -> tuple[int | None, str]:
    """Withhold collisions. Do not label the nearest of several possibilities as observed."""
    lo = bisect_left(samples, target - radius)
    hi = bisect_right(samples, target + radius)
    if hi - lo > 1:
        return None, "ambiguous"
    if hi == lo:
        return None, "missing_or_out_of_window"
    return samples[lo], ""


def _anchor(
    data: StatusEvents,
    rows: list[_Row],
    scale: float,
    condition_code: int | None,
    condition_frame: int,
    alternating: bool,
    radius: float,
) -> tuple[float | None, int | None]:
    """Project planned frame zero *only* in recording samples. No host clock is involved."""
    if condition_code is not None:
        starts = [i for i, code in data.triggers if code == condition_code]
        if len(starts) > 1:
            raise ValueError(
                "Multiple condition starts or code collision. Select one run by sample."
            )
        if any(r["code"] == condition_code and r["frame_index"] != condition_frame for r in rows):
            raise ValueError("Condition code collides with another planned event. Check mapping.")
        if starts:
            return starts[0] - condition_frame * scale, starts[0]
        data.warnings.append("Missing condition start. Check the run selection and marker inputs.")
    coded = [r for r in rows if r["code"] is not None] if not alternating else []
    if coded:
        sequence = [r["code"] for r in coded]
        planned = set(sequence)
        observed = [(i, c) for i, c in data.triggers if c in planned]
        if observed:
            first, last = observed[0], observed[-1]
            origin = first[0] - coded[0]["frame_index"] * scale
            span = (coded[-1]["frame_index"] - coded[0]["frame_index"]) * scale
            if (
                first[1] != sequence[0]
                or last[1] != sequence[-1]
                or abs(last[0] - first[0] - span) > radius
            ):
                raise ValueError(
                    "Ambiguous trigger sequence. Select one run and its condition start."
                )
            data.warnings.append("Frame alignment uses the first mapped trigger in this selection.")
            return origin, None
    if data.optical:
        if data.optical[0][1] != rows[0]["edge"]:
            data.warnings.append("Clipped leading light transition. No unique alignment.")
            return None, None
        expected_span = (rows[-1]["frame_index"] - rows[0]["frame_index"]) * scale
        if len(data.optical) > len(rows) + 1 and data.optical[-1][0] - data.optical[0][
            0
        ] > expected_span + max(2 * radius, 2 * scale):
            raise ValueError("Ambiguous optical train. Select only one run by sample.")
        data.warnings.append(
            "Frame alignment assumes the first selected light edge is the first "
            "planned edge. Verify the selected run boundaries."
        )
        return data.optical[0][0] - rows[0]["frame_index"] * scale, None
    return None, None


def _match(
    rows: list[_Row],
    data: StatusEvents,
    scale: float,
    window_ms: float,
    plan_radius: float,
    alternating: bool,
    codes: set[int] | None,
    condition_code: int | None,
    condition_frame: int,
) -> tuple[list[_Row], float | None]:
    rate = data.sample_rate_hz
    radius = window_ms * rate / 1000
    origin, start = _anchor(
        data, rows, scale, condition_code, condition_frame, alternating, plan_radius
    )
    lights: dict[str, list[int]] = defaultdict(list)
    markers: dict[int, list[int]] = defaultdict(list)
    for sample, edge in data.optical:
        lights[edge].append(sample)
    for sample, code in data.triggers:
        markers[code].append(sample)
    if alternating and data.optical and origin is not None:
        # A detector may have a constant delay longer than half a refresh. Anchor the
        # alternating train to its baseline transition, never to individual markers.
        first = data.optical[0]
        if first[1] != rows[0]["edge"]:
            data.warnings.append("Missing alternating baseline. Check selected sample boundaries.")
            origin = None
        elif start is not None and abs(first[0] - origin - rows[0]["frame_index"] * scale) > (
            data.sample_rate_hz * 0.1
        ):
            raise ValueError("Alternation start and condition disagree. Select one run by sample.")
        else:
            origin = first[0] - rows[0]["frame_index"] * scale
    # A complete, polarity-consistent train with no sub-half-refresh chatter can
    # be compared ordinally. This preserves sustained phase drift and isolated
    # holds. For missing/extra transitions recover only within the anchored grid.
    ordinal = (
        alternating
        and len(data.optical) == len(rows)
        and all(row["edge"] == event[1] for row, event in zip(rows, data.optical, strict=True))
        and all(b - a >= scale / 2 for (a, _), (b, _) in pairwise(data.optical))
    )
    used_codes: set[int] = set()
    used_light: set[int] = set()
    previous = -1
    marker_samples = [sample for sample, _ in data.triggers if sample != start]
    wrong_codes: set[int] = set()
    planned_codes = {r["code"] for r in rows if r["code"] is not None}
    # Actual codes can be closer than planned, even when both are within their
    # plan gates. Do not arbitrarily allocate a shared edge to the earlier code.
    local_limits: dict[int, float] = {}
    eligible = (sample for sample, code in data.triggers if code in planned_codes)
    for earlier, later in pairwise(eligible):
        gap = later - earlier
        if gap <= 2 * radius:
            local_limits[earlier] = min(local_limits.get(earlier, radius), gap * 0.49)
            local_limits[later] = gap * 0.49
    if local_limits and not alternating:
        data.warnings.append(
            "Close trigger entries. Affected delay windows reduced below half their separation."
        )
    for index, row in enumerate(rows):
        if origin is None:
            row["reason"] = "unavailable_alignment"
            continue
        target = origin + row["frame_index"] * scale
        code = row["code"]
        reasons = []
        marker = None
        local_radius = radius
        if not alternating and code is not None and (codes is None or code in codes):
            marker, reason = _unique(markers[code], target, plan_radius)
            if marker in used_codes:
                marker, reason = None, "ambiguous"
            if marker is not None:
                row["trigger_sample"] = marker
                used_codes.add(marker)
                limit = 1000 * local_limits[marker] / rate if marker in local_limits else window_ms
                row["delay_window_ms"] = limit
                # Compare the reported delay before adding a potentially large sample index.
                local_radius = round(limit * rate / 1000)
                if 1000 * local_radius / rate > limit:
                    local_radius -= 1
                target = marker
            else:
                other, _ = _unique(marker_samples, target, plan_radius)
                if other is not None and other != start:
                    wrong_codes.add(other)
                    reason = "wrong_code"
                reasons.append(reason + "_trigger")
        elif not alternating and code is not None:
            reasons.append("filtered_code")
        elif not alternating and index and rows[index - 1]["trigger_sample"] is not None:
            prior = rows[index - 1]
            if prior["edge"] != row["edge"]:
                target = (
                    prior["trigger_sample"] + (row["frame_index"] - prior["frame_index"]) * scale
                )
        light: int | None
        if ordinal:
            light, reason = data.optical[index][0], ""
            if abs(light - target) > radius:
                reasons.append("ordinal_out_of_window")
        else:
            light, reason = _unique(lights[row["edge"]], target, local_radius)
        if light is not None and light <= previous:
            light, reason = None, "ambiguous_order"
        if light is not None:
            row["optical_sample"] = light
            previous = light
            used_light.add(light)
            if marker is not None:
                row["delay_ms"] = 1000 * (light - marker) / data.sample_rate_hz
        else:
            reasons.append(reason + "_optical")
        row["reason"] = ", ".join(reasons)

    # Keep unmatched raw events, including expected non-patch codes and rejected candidates.
    extras: list[_Row] = []
    for sample, actual_code in data.triggers:
        if sample in used_codes:
            continue
        reason = "unmapped_trigger"
        if sample == start:
            reason = "condition_start"
        elif sample in wrong_codes:
            reason = "unexpected_trigger_code"
        elif not alternating and actual_code in planned_codes:
            reason = (
                "filtered_code"
                if codes is not None and actual_code not in codes
                else "extra_or_out_of_window_trigger"
            )
        extras.append({"code": actual_code, "trigger_sample": sample, "reason": reason})
    for sample, actual_edge in data.optical:
        if sample not in used_light:
            extras.append(
                {
                    "edge": actual_edge,
                    "optical_sample": sample,
                    "reason": "extra_or_out_of_window_optical",
                }
            )
    return extras, origin


def _elapsed(rows: list[_Row], hz: float, rate: float) -> _Row:
    matched = [r for r in rows if r["optical_sample"] is not None]
    errors: list[float] = []
    requested: list[float] = []
    if len(matched) > 1:
        first = matched[0]
        for row in matched:
            elapsed = (row["optical_sample"] - first["optical_sample"]) / rate
            expected = (row["frame_index"] - first["frame_index"]) / hz
            row["phase_error_ms"] = 1000 * (elapsed - expected)
            if row is not first:
                errors.append(row["phase_error_ms"])
            if row["requested_s"] is not None and first["requested_s"] is not None:
                row["requested_error_ms"] = 1000 * (
                    elapsed - (row["requested_s"] - first["requested_s"])
                )
                if row is not first:
                    requested.append(row["requested_error_ms"])
    return {
        "absolute_error_ms": _statistics([abs(e) for e in errors]),
        "drift_ms": errors[-1] if errors else None,
        "requested_absolute_error_ms": _statistics([abs(e) for e in requested]),
        "requested_drift_ms": requested[-1] if requested else None,
    }


def _intervals(
    rows: list[_Row],
    data: StatusEvents,
    hz: float,
    alternating: bool,
    software_long_frames: Sequence[int] | None,
    threshold: float,
    origin: float | None,
    radius: float,
) -> list[_Row]:
    """Time actual transitions, even where chatter or lost parity precludes frame labels."""
    if origin is None:
        return []
    # Compare adjacent transitions for alternation, like polarities for sparse pulses.
    # Split by planned groups so the short return edge cannot dilute onset cadence.
    software = sorted(software_long_frames or [])
    intervals: list[_Row] = []
    for direction in ("both",) if alternating else ("rising", "falling"):
        group = [r for r in rows if alternating or r["edge"] == direction]
        if len(group) < 2:
            continue
        frames = [r["frame_index"] for r in group]
        periods = [1000 * (b - a) / hz for a, b in pairwise(frames)]
        uniform = len(set(periods)) == 1
        indices = {
            r["optical_sample"]: i for i, r in enumerate(group) if r["optical_sample"] is not None
        }
        first = origin + frames[0] * data.sample_rate_hz / hz - radius
        last = origin + frames[-1] * data.sample_rate_hz / hz + radius
        samples = [
            (s, edge)
            for s, edge in data.optical
            if (alternating or edge == direction) and (first <= s <= last or s in indices)
        ]
        for (start, _), (stop, edge) in pairwise(samples):
            i, j = indices.get(start), indices.get(stop)
            actual = 1000 * (stop - start) / data.sample_rate_hz
            # Where alignment is lost, use a period only if it is unique.
            if i is not None and i < len(periods):
                expected = periods[i]
            elif uniform:
                expected = periods[0]
            else:
                continue
            limit = threshold * expected
            long = actual > limit
            host = None
            if i is not None and j is not None and software_long_frames is not None:
                host = bisect_right(software, frames[j]) > bisect_right(software, frames[i])
            intervals.append(
                {
                    "frame_index": frames[j] if j is not None else None,
                    "start_frame": frames[i] if i is not None else None,
                    "edge": edge,
                    "start_sample": start,
                    "stop_sample": stop,
                    "interval_ms": actual,
                    "expected_ms": expected,
                    "threshold_ms": limit,
                    "long": long,
                    "software_long": host,
                    "agreement": None if host is None else long == host,
                    "unmatched_between": j - i - 1 if i is not None and j is not None else None,
                }
            )
    return sorted(intervals, key=lambda item: item["stop_sample"])


def _audit_codes(
    data: StatusEvents,
    trigger_plan: Sequence[Mapping[str, Any]] | None,
    condition_codes: Sequence[int],
    condition_code: int | None,
    code_mask: int,
) -> _Row:
    """Audit all received codes, including markers with no paired optical command."""
    observed_codes = [code for _, code in data.triggers]
    expected_codes = None
    if trigger_plan is not None:
        expected_codes = [event["code"] for event in trigger_plan]
        if any(not isinstance(c, int) or c <= 0 or c & ~code_mask for c in expected_codes):
            raise ValueError("A compiled trigger code cannot be represented by the code mask.")
        # Only known sibling starts are boundaries. A valid base or fixation
        # lead-in may share a number with a condition in a different protocol.
        planned = set(expected_codes)
        other_starts = set(condition_codes) - planned
        if other_starts.intersection(observed_codes):
            raise ValueError(
                "Different or multiple condition starts. Select the intended run by sample."
            )
        if condition_code is not None:
            if expected_codes.count(condition_code) > 1:
                raise ValueError("The selected condition code collides with another trigger.")
            if condition_code not in observed_codes and set(observed_codes) - planned:
                raise ValueError(
                    "Missing intended condition start and unexpected codes. Check the selected run."
                )
        if expected_codes != observed_codes:
            data.warnings.append(
                "Full trigger code sequence differs from the compiled plan. "
                "Inspect losses, insertions, code collisions and sample boundaries."
            )
    return {
        "trigger_count": len(data.triggers),
        "received_codes": dict(Counter(str(c) for c in observed_codes)),
        "expected_codes": (
            dict(Counter(str(c) for c in expected_codes)) if expected_codes is not None else None
        ),
        "code_sequence_match": (
            observed_codes == expected_codes if expected_codes is not None else None
        ),
    }


def analyze_bdf(
    path: Path,
    edges: Sequence[Mapping[str, Any]],
    refresh_hz: float,
    *,
    start_sample: int = 0,
    stop_sample: int | None = None,
    code_mask: int = 0xFF,
    detector_mask: int = 0x0400,
    active_low: bool = True,
    detector_threshold: float | None = None,
    channel: str | None = None,
    **options: Any,
) -> _Row:
    """Read BioSemi Status and reconcile the planned optical commands."""
    data = read_status(
        path,
        start_sample=start_sample,
        stop_sample=stop_sample,
        code_mask=code_mask,
        detector_mask=detector_mask,
        active_low=active_low,
        detector_threshold=detector_threshold,
        channel=channel,
    )
    return _analyze_events(
        data,
        edges,
        refresh_hz,
        code_mask=code_mask,
        detector_mask=detector_mask,
        active_low=active_low,
        detector_threshold=detector_threshold,
        **options,
    )


def analyze_csv(
    path: Path,
    edges: Sequence[Mapping[str, Any]],
    refresh_hz: float,
    *,
    start_sample: int = 0,
    stop_sample: int | None = None,
    code_mask: int = 0xFF,
    detector_mask: int = 0x0400,
    active_low: bool = True,
    detector_threshold: float | None = None,
    channel: str | None = None,
    **options: Any,
) -> _Row:
    """Use synchronized trigger and optical samples from a vendor-neutral export."""
    from fpvs_studio.tools.timing_csv import read_samples

    if channel is not None:
        raise ValueError("Choose an analog channel only for BDF. CSV uses the detector column.")
    data, schema = read_samples(
        path,
        start_sample=start_sample,
        stop_sample=stop_sample,
        code_mask=code_mask,
        detector_mask=detector_mask,
        active_low=active_low,
        detector_threshold=detector_threshold,
    )
    return _analyze_events(
        data,
        edges,
        refresh_hz,
        code_mask=code_mask,
        detector_mask=detector_mask,
        active_low=active_low,
        recording_format=schema,
        detector_threshold=detector_threshold,
        **options,
    )


def _analyze_events(
    data: StatusEvents,
    edges: Sequence[Mapping[str, Any]],
    refresh_hz: float,
    *,
    pattern: str = "oddball",
    recording_format: str = "bdf",
    detector_threshold: float | None = None,
    code_mask: int = 0x00FF,
    detector_mask: int = 0x0400,
    active_low: bool = True,
    window_ms: float | None = None,
    software_long_frames: Sequence[int] | None = None,
    condition_code: int | None = None,
    condition_frame: int = 0,
    threshold: float = 1.5,
    codes: Sequence[int] | None = None,
    trigger_plan: Sequence[Mapping[str, Any]] | None = None,
    condition_codes: Sequence[int] = (),
) -> _Row:
    """Reconcile one run. Frame indices and samples are zero-based.

    Positive delay means later detector onset. First-edge elapsed alignment removes
    a constant offset. It does not remove drift. No delay is inferred from host time.
    """
    if pattern not in {"oddball", "stimulus", "alternation"}:
        raise ValueError("Choose oddball, stimulus or alternation for optical reconciliation.")
    if not isfinite(refresh_hz) or refresh_hz <= 0 or not isfinite(threshold) or threshold <= 1:
        raise ValueError("Provide a positive measured refresh and threshold greater than 1.")
    selected = set(codes) if codes is not None else None
    if selected == set() or any(
        c <= 0 or c & ~code_mask
        for c in (list(codes or []) + ([condition_code] if condition_code is not None else []))
    ):
        raise ValueError("Choose nonzero trigger codes within the code mask.")
    alternating = pattern == "alternation"
    rows = _plan(edges, code_mask)
    window, plan_window = _window(rows, refresh_hz, alternating, window_ms)
    rate = data.sample_rate_hz
    scale = rate / refresh_hz
    code_audit = _audit_codes(data, trigger_plan, condition_codes, condition_code, code_mask)
    if scale < 2:
        data.warnings.append("Fewer than two samples per refresh. Short states may be unresolved.")
    if window * rate < 1000:
        data.warnings.append("Matching window is shorter than one saved sample.")
    extras, origin = _match(
        rows,
        data,
        scale,
        window,
        plan_window * rate / 1000,
        alternating,
        selected,
        condition_code,
        condition_frame,
    )
    intervals = _intervals(
        rows,
        data,
        refresh_hz,
        alternating,
        software_long_frames,
        threshold,
        origin,
        window * rate / 1000,
    )
    comparisons = [r["agreement"] for r in intervals if r["agreement"] is not None]
    chatter = [b for (a, _), (b, _) in pairwise(data.optical) if b - a < scale / 2]
    if chatter:
        data.warnings.append(
            "Possible detector chatter. Adjacent transitions below half a refresh."
        )
        noisy = set(chatter)
        for e in rows + extras:
            if e.get("optical_sample") in noisy:
                e["possible_chatter"] = True
    delays = [r["delay_ms"] for r in rows if r["delay_ms"] is not None]
    by_edge = {}
    for direction in ("rising", "falling"):
        subset = [r for r in rows if r["edge"] == direction]
        gaps = [r["long"] for r in intervals if r["edge"] == direction]
        by_edge[direction] = {
            "planned": len(subset),
            "observed": sum(edge == direction for _, edge in data.optical),
            "matched": sum(r["optical_sample"] is not None for r in subset),
            "interval_count": len(gaps),
            "gap_count": sum(gaps) if gaps else None,
        }
    unmatched = sum(r["optical_sample"] is None for r in rows)
    extra_count = sum("optical_sample" in r for r in extras)
    issues = Counter(r["reason"] for r in rows + extras if r["reason"])
    if issues.get("ordinal_out_of_window"):
        data.warnings.append(
            "Complete ordered alternating train exceeds the phase window. "
            "Ordinal elapsed errors retain these deviations. Check for compensating edge losses."
        )
    if unmatched or extra_count:
        data.warnings.append("Optical plan mismatch. Inspect missing, extra and ambiguous edges.")
    if any("trigger" in reason and reason != "unmapped_trigger" for reason in issues):
        data.warnings.append("Trigger sequence mismatch. Verify the condition and event mapping.")
    if extra_count:
        data.warnings.append("Check detector chatter, thresholds and recording boundaries.")
    if not delays and not alternating:
        data.warnings.append("No uniquely paired trigger and optical samples. Delay unavailable.")
    summary = {
        "sample_rate_hz": rate,
        "sample_count": data.sample_count,
        "resolution_ms": 1000 / rate,
        "start_sample": data.start_sample,
        "stop_sample": data.stop_sample,
        "requested_window_ms": float(window_ms) if window_ms is not None else None,
        "window_ms": window,
        "plan_window_ms": plan_window,
        "code_mask": code_mask,
        "detector_mask": detector_mask,
        "active_low": active_low,
        "condition_code": condition_code,
        "condition_frame": condition_frame,
        "codes": sorted(selected) if selected else None,
        **code_audit,
        "optical_count": len(data.optical),
        "expected_edge_count": len(rows),
        "matched_edge_count": len(rows) - unmatched,
        "unmatched_edge_count": unmatched,
        "extra_edge_count": extra_count,
        "by_edge": by_edge,
        "event_reasons": dict(issues),
        "delay_ms": _statistics(delays),
        **_elapsed(rows, refresh_hz, rate),
        "optical_interval_count": len(intervals),
        "optical_gap_count": sum(r["long"] for r in intervals) if intervals else None,
        "possible_chatter_count": len(chatter) if len(data.optical) > 1 else None,
        "agreement_count": sum(comparisons) if comparisons else None,
        "comparison_count": len(comparisons) if comparisons else None,
        "assumptions": [
            "Status records assumed continuous. No independent sample counter is checked.",
            "Delay is optical minus received trigger on the BDF clock. Host clocks are separate.",
            "First matched edge removes constant offset and is excluded from error statistics.",
            "Drift is the signed final elapsed error. No clock fit is subtracted.",
            "Alternation compares successive edges. Pulses compare like polarities.",
            "Only intervals with two aligned endpoints are compared with available software.",
            "Optical gaps alone do not identify individual lost frames.",
        ],
    }
    if data.channel is not None:
        summary.update(
            recording_format="bdf_analog", channel=data.channel, units=data.units,
            detector_threshold=detector_threshold, detector_mask=None,
        )
        summary["assumptions"].append(
            "Physical units from BDF scaling, same sample grid as Status. "
            "Threshold crossings include sensor response and acquisition delay."
        )
    elif recording_format != "bdf":
        masks = recording_format == "csv_status"
        summary.update(
            recording_format=recording_format,
            detector_threshold=detector_threshold,
            code_mask=code_mask if masks else None,
            detector_mask=detector_mask if masks else None,
            active_low=None if recording_format == "csv_logical" else active_low,
        )
        summary["assumptions"][:2] = [
            "Contiguous CSV indices and constant Hz checked. Original acquisition continuity "
            "and synchronization must be verified at the recorder.",
            "Delay is optical minus received trigger on one saved sample clock. "
            "No host timestamps are used.",
            {
                "csv_logical": "Light is predecoded. 0 means dark and 1 means bright.",
                "csv_status": "Code and detector inputs are masked before detecting changes.",
                "csv_analog": (
                    "Detector values at or below the threshold mean bright."
                    if active_low
                    else "Detector values at or above the threshold mean bright."
                ),
            }[recording_format],
        ]
    return {
        "summary": summary,
        "events": rows + extras,
        "intervals": intervals,
        "warnings": data.warnings,
    }
