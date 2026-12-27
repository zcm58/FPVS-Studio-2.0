"""Portable, self-contained timing reports. No browser script or plotting dependency."""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from html import escape
from pathlib import Path
from typing import Any

from fpvs_studio.tools.figure_style import FIGURE_DOUBLE_COLUMN_WIDTH_MM, FIGURE_FONT_FAMILY
from fpvs_studio.tools.timing_logs import Row

_EVENT_COLUMNS = (
    "run_id source frame_index sequence_index event_id edge mapping code label requested_s "
    "callback_s backend write_status trigger_sample optical_sample delay_ms phase_error_ms "
    "requested_error_ms delay_window_ms possible_chatter reason"
).split()
_INTERVAL_COLUMNS = (
    "run_id source frame_index start_frame edge start_sample stop_sample interval_ms expected_ms "
    "threshold_ms long missed_estimate software_long agreement unmatched_between reason"
).split()


def _csv(path: Path, rows: list[Row], columns: list[str]) -> None:
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream,
            lineterminator="\n",
            fieldnames=columns + sorted({k for row in rows for k in row} - set(columns)),
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    k: "'" + v
                    if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                    else v
                    for k, v in row.items()
                }
            )


def _text(value: Any) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.8g}"
    return escape(str(value))


def _table(headings: str, rows: list[list[Any]]) -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in headings.split("|"))
    body = "".join("<tr>" + "".join(f"<td>{_text(v)}</td>" for v in row) + "</tr>" for row in rows)
    return f"<div><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def _plot(
    title: str,
    points: list[tuple[float, float]],
    xlabel: str,
    *,
    limit: float | None = None,
    bars: bool = False,
) -> str:
    """Vector diagnostic. Preserve extrema on dense runs by grouping by display column."""
    heading = f"<h3>{title}</h3>"
    if not points:
        return heading + "<p>No observations available.</p>"
    xs = [pair[0] for pair in points]
    ys = [pair[1] for pair in points]
    lo, hi = min(xs), max(xs)
    if lo == hi:
        lo, hi = lo - 0.5, hi + 0.5
    lower, upper = min(min(ys), 0), max(max(ys), limit or 0)
    if lower == upper:
        upper += 1

    def x(value: float) -> int:
        padding = 16 if bars else 0
        return 78 + padding + round((550 - 2 * padding) * (value - lo) / (hi - lo))

    def y(value: float) -> int:
        return 162 - round(140 * (value - lower) / (upper - lower))

    svg = [
        f'<svg viewBox="0 0 660 214" role="img" aria-label="{title}">',
        f'<path d="M78 20V162H632 M78 {y(0)}H632" stroke="#818a93" fill="none"/>',
    ]
    middle = (upper + lower) / 2
    for v in sorted({lower, round(middle) if bars else middle, upper}):
        svg.append(f'<text x="69" y="{y(v) + 4}" text-anchor="end">{v:.4g}</text>')
    ticks: tuple[float, ...] = (lo, (hi + lo) / 2, hi)
    if "frame" in xlabel.casefold():
        ticks = tuple(sorted({round(u) for u in ticks if lo <= round(u) <= hi}))
    for v in ticks:
        svg.append(f'<text x="{x(v)}" y="181" text-anchor="middle">{v:.5g}</text>')
    svg.append(f'<text x="350" y="204" text-anchor="middle">{xlabel}</text>')
    if limit is not None:
        svg.append(f'<path d="M78 {y(limit)}H632" stroke="#ad4615" stroke-dasharray="5 4"/>')
    if bars:
        width = max(1, min(22, 300 / len(points)))
        for u, v in points:
            svg.append(
                f'<rect x="{x(u) - width / 2}" y="{y(v)}" width="{width}" '
                f'height="{162 - y(v)}" fill="#115368"/>'
            )
    else:
        bins: dict[int, list[int]] = defaultdict(list)
        for u, v in points:
            bins[x(u)].append(y(v))
        for col, values in bins.items():
            low, high = min(values), max(values)
            color = "#ad4615" if limit and low < y(limit) else "#14546a"
            svg.append(
                f'<path d="M{col} {low}V{high + 1}" stroke="{color}" '
                'stroke-width="2" stroke-linecap="round"/>'
            )
    return heading + "".join(svg) + "</svg>"


def _section(run: Row, events: list[Row], intervals: list[Row]) -> str:
    qc = run["software"]
    native = qc["native"]
    rx = run.get("receiver")
    parts = [
        f"<h2>{_text(run['run_id'])} · {_text(run['state'])}</h2>",
        f"<p>{_text(run['evidence'])} · {_text(qc['export_level'])} export</p>",
        *[f'<p class="warning">{_text(w)}</p>' for w in run["warnings"]],
        _table(
            "Requested Hz|Measured Hz|Base Hz requested / realized|Oddball Hz requested / realized"
            "|Images|Oddballs|Host records",
            [
                [
                    run.get("requested_refresh_hz") or native.get("requested_refresh_hz"),
                    run.get("measured_refresh_hz"),
                    " / ".join(
                        _text(run.get(f"{kind}_base_hz")) for kind in ("requested", "realized")
                    ),
                    " / ".join(
                        _text(run.get(f"{kind}_oddball_hz")) for kind in ("requested", "realized")
                    ),
                    run.get("stimulus_count"),
                    run.get("oddball_count"),
                    qc["write_records"],
                ]
            ],
        ),
        _table(
            "T (ms)|Limit (ms)|Valid / planned|Coverage %|Long / valid|Long %|Missed estimate",
            [
                [
                    qc["expected_ms"],
                    qc["threshold_ms"],
                    f"{qc['valid_count']} / {qc['expected_count']}",
                    qc["coverage_pct"],
                    f"{_text(qc['long_count'])} / {qc['valid_count']}",
                    qc["long_pct"],
                    qc["missed_estimate"],
                ]
            ],
        ),
        _table(
            "Studio strict flag|First phase|First bad frame|Native threshold (s)",
            [
                [
                    native.get(k)
                    for k in (
                        "timing_qc_strict_violation",
                        "timing_qc_first_bad_phase",
                        "timing_qc_first_bad_frame_index",
                        "timing_qc_threshold_interval_s",
                    )
                ]
            ],
        ),
    ]
    if rx:
        if run.get("recording_format"):
            if run["recording_format"] == "csv_logical":
                signal = "decoded light, 1 means bright"
            elif run["recording_format"] == "csv_analog":
                sign = "≤" if rx["active_low"] else "≥"
                signal = (
                    f"bright when detector {sign} {_text(rx['detector_threshold'])} in source units"
                )
            else:
                polarity = "low" if rx["active_low"] else "high"
                signal = f"packed status, active-{polarity} detector"
            parts.append(f"<p>Sample CSV · {signal}. Verify both channels share one clock.</p>")
        parts.append(
            _table(
                "Sample Hz|ms/sample|Triggers|Edges|Matched / planned|Extra|Gaps|Window ±ms",
                [
                    [
                        rx["sample_rate_hz"],
                        rx["resolution_ms"],
                        rx["trigger_count"],
                        rx["optical_count"],
                        f"{rx['matched_edge_count']} / {rx['expected_edge_count']}",
                        rx["extra_edge_count"],
                        rx["optical_gap_count"],
                        rx["window_ms"],
                    ]
                ],
            )
        )
        parts.append(
            _table(
                "Timing (ms)|n|Mean|Median|Sample SD|Min|Max|P5|P95",
                [
                    [
                        label,
                        *(
                            rx[key][k]
                            for k in ("n", "mean", "median", "sd", "min", "max", "p05", "p95")
                        ),
                    ]
                    for label, key in (
                        ("Light − trigger", "delay_ms"),
                        ("Absolute phase error", "absolute_error_ms"),
                        ("Absolute error vs requested", "requested_absolute_error_ms"),
                    )
                ],
            )
        )
        parts.append(
            _table(
                "Light edge|Planned|Observed|Matched|Intervals|Gaps",
                [
                    [
                        edge,
                        *(
                            item[k]
                            for k in (
                                "planned",
                                "observed",
                                "matched",
                                "interval_count",
                                "gap_count",
                            )
                        ),
                    ]
                    for edge, item in rx["by_edge"].items()
                ],
            )
        )
        agreement = Counter(i.get("agreement") for i in intervals if i["source"] == "optical")
        comparison = (
            f"{agreement[True]} agree, {agreement[False]} disagree, {agreement[None]} unavailable"
            if rx["comparison_count"]
            else "unavailable"
        )
        parts.append(
            f"<p>Phase reference {_text(run['comparison_refresh_hz'])} Hz "
            f"({_text(run['comparison_refresh_source'])}). "
            f"Drift at last matched edge {_text(rx['drift_ms'])} ms. Drift vs requested "
            f"{_text(rx['requested_drift_ms'])} ms. Gap comparisons with software "
            f"&nbsp;·&nbsp; {comparison}.</p>"
        )
        if rx["event_reasons"]:
            parts.append(
                _table(
                    "Event annotation|Count",
                    [[name, n] for name, n in sorted(rx["event_reasons"].items())],
                )
            )
        counts = Counter(e["delay_ms"] for e in events if e.get("delay_ms") is not None)
        parts.append(
            _plot(
                "Delay distribution · count",
                sorted(counts.items()),
                "Light − trigger (ms)",
                bars=True,
            )
        )
        parts.append(
            _plot(
                "Elapsed phase error (ms)",
                [
                    (e["frame_index"], e["phase_error_ms"])
                    for e in events
                    if e.get("phase_error_ms") is not None
                ],
                "Planned frame",
            )
        )
        parts.append(
            _plot(
                "Optical interval / expected interval",
                [
                    (i["frame_index"], i["interval_ms"] / i["expected_ms"])
                    for i in intervals
                    if i["source"] == "optical" and i.get("frame_index") is not None
                ],
                "Planned frame",
                limit=qc["threshold_multiplier"],
            )
        )
    parts.append(
        _plot(
            "Flip intervals (ms)",
            [
                (i["frame_index"], i["interval_ms"])
                for i in intervals
                if i["source"] == "flip" and i["interval_ms"] is not None
            ],
            "Frame index",
            limit=qc["threshold_ms"],
        )
    )
    anomalies = Counter(
        r["frame_index"]
        for r in events + intervals
        if r.get("frame_index") is not None and (r.get("long") or r.get("reason"))
    )
    parts.append(
        _plot("Flagged observations by frame", sorted(anomalies.items()), "Frame index", bars=True)
        if anomalies
        else "<p>No frame-indexed flags available. See event rows for unassigned edges.</p>"
    )
    parts.append(
        "<details><summary>Run settings and provenance</summary><pre>"
        + escape(json.dumps(run, indent=2, sort_keys=True))
        + "</pre></details>"
    )
    return "".join(parts)


def _html(report: Row, events: list[Row], intervals: list[Row]) -> str:
    grouped: dict[str, list[Row]] = defaultdict(list)
    spans: dict[str, list[Row]] = defaultdict(list)
    for event in events:
        grouped[event["run_id"]].append(event)
    for interval in intervals:
        spans[interval["run_id"]].append(interval)
    parts = [
        f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FPVS timing report</title>
<style>
body{{font:16px/1.5 "{FIGURE_FONT_FAMILY}",Arial,sans-serif;color:#142d38;max-width:960px;
margin:auto;padding:3vw}}h1,h2,h3{{line-height:1.2}}h2{{border-top:2px solid #16647a;
padding-top:1em;overflow-wrap:anywhere}}h3{{font-size:1rem}}div{{overflow:auto}}
table{{border-collapse:collapse;font-size:.87rem;width:100%;margin:.7em 0}}
td,th{{padding:.55em;text-align:right;border-bottom:1px solid #dae4e7}}th{{background:#eff5f6}}
th:first-child,td:first-child{{text-align:left}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}
.warning{{border-left:4px solid #ad4615;padding-left:.7em}}svg{{display:block;width:100%;
max-width:{FIGURE_DOUBLE_COLUMN_WIDTH_MM}mm;font-size:12px}}details{{margin:1em 0}}
@media print{{table,svg{{break-inside:avoid}}h2,h3{{break-after:avoid}}}}
</style><body><h1>FPVS timing · {_text(report["evidence"])}</h1>
<p>Acquisition state <strong>{_text(report["acquisition_state"])}</strong>.
An em dash means unavailable. Dashed lines mark diagnostic thresholds.</p>
<details><summary>Configuration and software</summary><pre>{
            escape(json.dumps(report["configuration"], indent=2, sort_keys=True))
        }</pre></details>"""
    ]
    for run in report["runs"]:
        parts.append(_section(run, grouped[run["run_id"]], spans[run["run_id"]]))
    parts.append("""<h2>Interpretation</h2>
<p>Software intervals span stimulation flips through the neutral offset. Warmup and lead-in
are outside the denominator. Long means strictly above the chosen multiple of T.
The percentage uses valid intervals only. For each long interval the missed opportunity
estimate is max(0, round(interval / T) − 1), with exact ties rounded to even.</p>
<p>Planned levels are commands. A host callback or completed write does not establish
receipt or light output. Optical delay uses only the shared recording clock, in milliseconds
from received code to detector edge. Negative values mean light was earlier.
Sample SD measures relative timing variation across pairs, including the display,
detector and acquisition path. It cannot isolate USB jitter.</p>
<p>Elapsed phase compares optical sample differences with planned frames divided by measured
refresh. Alignment at the first matched edge removes a constant offset. Drift is retained.
Requested cadence uses the original image rate. Detector threshold, scan position and
sampling resolution matter. Sparse pulses, parity alone or missing data cannot identify
individual lost frames. A patch does not measure when a modulated image becomes perceptible.</p>
<p>See events.csv for exclusions, intervals.csv for individual observations and summary.json
for settings and raw counts. This report makes no hardware qualification decision.</p></body></html>
""")
    return "\n".join(parts)


def write_report(destination: Path, report: Row, events: list[Row], intervals: list[Row]) -> Path:
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2)
    html = _html(report, events, intervals)
    destination = destination.absolute()
    if not destination.name:
        raise ValueError("Choose a new report folder below the drive root.")
    directory = destination
    index = 1
    while True:
        try:
            directory.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            index += 1
            directory = destination.with_name(f"{destination.name}-{index}")
    _csv(directory / "events.csv", events, _EVENT_COLUMNS)
    _csv(directory / "intervals.csv", intervals, _INTERVAL_COLUMNS)
    (directory / "summary.json").write_text(payload + "\n", encoding="utf-8", newline="\n")
    path = directory / "report.html"
    path.write_text(html, encoding="utf-8", newline="\n")
    return path
