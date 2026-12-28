"""Portable, vector PDF and auditable tables for one finished timing analysis."""

from __future__ import annotations

import csv
import math
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String  # type: ignore[import-untyped]
from reportlab.lib.colors import HexColor  # type: ignore[import-untyped]
from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
from reportlab.lib.styles import ParagraphStyle  # type: ignore[import-untyped]
from reportlab.lib.units import mm  # type: ignore[import-untyped]
from reportlab.pdfbase import pdfmetrics  # type: ignore[import-untyped]
from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-untyped]
from reportlab.platypus import (  # type: ignore[import-untyped]
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from fpvs_studio.assets import bundled_task_font_path
from fpvs_studio.tools.figure_style import (
    FIGURE_DOUBLE_COLUMN_WIDTH_MM,
    FIGURE_FONT_FAMILY,
    FIGURE_LABEL_SIZE_PT,
    FIGURE_TICK_SIZE_PT,
    FIGURE_TITLE_SIZE_PT,
)
from fpvs_studio.tools.timing_criteria import ASSESSMENT_COLORS, describe_limits
from fpvs_studio.tools.timing_logs import Row, read_object
from fpvs_studio.tools.timing_review import guidance, methods

_WIDTH = FIGURE_DOUBLE_COLUMN_WIDTH_MM * mm
_INK = HexColor("#122d3d")
_TEAL = HexColor("#006b66")
_BRICK = HexColor("#ad4819")
_PALE = HexColor("#ebf4f4")
_FONT = "StudioSans"


def _value(v: Any) -> str:
    if v is None:
        return "—"
    return f"{v:.5g}" if isinstance(v, float) else str(v)


def _text(v: Any, size: float = 9, color: Any = _INK) -> Any:
    style = ParagraphStyle(
        "body", fontName=_FONT, fontSize=size, leading=size * 1.4, textColor=color
    )
    return Paragraph(escape(_value(v)).replace("\n", "<br/>"), style)


def _table(columns: str, rows: list[list[Any]]) -> Any:
    labels = columns.split("|")
    table = Table(
        [[_text(x, 8, _TEAL) for x in labels]] + [[_text(x, 8) for x in row] for row in rows],
        colWidths=[_WIDTH / len(labels)] * len(labels),
        repeatRows=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("BACKGROUND", (0, 0), (-1, 0), _PALE),
                ("LINEBELOW", (0, 1), (-1, -1), 0.4, _PALE),
            ]
        )
    )
    return table


def _graph(
    title: str,
    xlabel: str,
    ylabel: str,
    series: list[tuple[str, list[tuple[float, float]]]],
    *,
    histogram: bool = False,
) -> Any:
    """Scaled data coordinates, line styles plus color. Preserve extrema on long runs."""
    chart = Drawing(_WIDTH, 154)
    left, low, w, h = 44, 32, _WIDTH - 66, 93

    def label(
        x: float, y: float, value: str, size: int = FIGURE_LABEL_SIZE_PT, anchor: str = "middle"
    ) -> None:
        chart.add(
            String(x, y, value, fontName=_FONT, fontSize=size, textAnchor=anchor, fillColor=_INK)
        )

    label(_WIDTH / 2, 140, title, FIGURE_TITLE_SIZE_PT)
    label(left, 129, ylabel, anchor="start")
    label(left + w / 2, 11, xlabel)
    xs = [x for _, entries in series for x, _ in entries]
    ys = [y for _, entries in series for _, y in entries]
    if not xs:
        label(_WIDTH / 2, 76, "No observations")
        return chart
    xmin, xmax, ymin, ymax = min(xs), max(xs), min(0.0, min(ys)), max(0.0, max(ys))
    if histogram:
        gap = ((xmax - xmin) / (len(xs) - 1)) if len(xs) > 1 else 1.0
        xmin, xmax = xmin - gap / 2, xmax + gap / 2
    if xmax <= xmin:
        xmax = xmin + 1
    if ymax <= ymin:
        ymax = ymin + 1
    chart.add(Line(left, low, left, low + h, strokeColor=_INK, strokeWidth=0.6))
    chart.add(Line(left, low, left + w, low, strokeColor=_INK, strokeWidth=0.6))
    for i in range(6):
        label(left + w * i / 5, low - 9, f"{xmin + (xmax - xmin) * i / 5:.4g}", FIGURE_TICK_SIZE_PT)
    for i in range(5):
        label(
            left - 5,
            low + h * i / 4 - 2,
            f"{ymin + (ymax - ymin) * i / 4:.4g}",
            FIGURE_TICK_SIZE_PT,
            "end",
        )
    for index, (name, entries) in enumerate(series):
        if not entries:
            continue
        color = _BRICK if index else _TEAL
        dash = [3, 2] if index else None
        legend = left + w / 2 + (index - len(series) / 2) * 120
        chart.add(
            Line(legend, 3, legend + 18, 3, strokeColor=color, strokeWidth=1, strokeDashArray=dash)
        )
        label(legend + 22, 1, name, anchor="start")
        points = []
        stride = max(1, len(entries) // 900)
        for pos in range(0, len(entries), stride):
            chunk = entries[pos : pos + stride]
            pair = [min(chunk, key=lambda xy: xy[1]), max(chunk, key=lambda xy: xy[1])]
            for x, y in sorted(set(pair)):
                px, py = left + w * (x - xmin) / (xmax - xmin), low + h * (y - ymin) / (ymax - ymin)
                if histogram:
                    width = w / len(entries) * 0.9
                    chart.add(
                        Rect(
                            px - width / 2, low, width, py - low, fillColor=color, strokeColor=None
                        )
                    )
                else:
                    points.extend([px, py])
        if len(points) >= 4:
            chart.add(PolyLine(points, strokeColor=color, strokeWidth=0.9, strokeDashArray=dash))
        elif len(points) == 2:
            chart.add(Rect(points[0] - 1, points[1] - 1, 2, 2, fillColor=color, strokeColor=None))
    return chart


def _histogram(title: str, xlabel: str, values: list[float]) -> Any:
    count = min(32, math.ceil(math.sqrt(len(values)))) if min(values) != max(values) else 1
    width = (max(values) - min(values)) / count or 1.0
    first = min(values) if count > 1 else min(values) - 0.5
    bins = [0] * count
    for v in values:
        bins[min(count - 1, int((v - first) / width))] += 1
    points = [(first + (i + 0.5) * width, float(v)) for i, v in enumerate(bins)]
    return _graph(title, xlabel, "Count", [(f"{len(values)} observations", points)], histogram=True)


def _assessment(story: list[Any], outcome: Row) -> None:
    story.append(_text(outcome["title"], 11, HexColor(ASSESSMENT_COLORS[outcome["color"]])))
    story.append(_text(outcome["message"]))
    for issue in outcome["issues"]:
        if issue != outcome["message"]:
            story.append(_text(issue, 8))


def _run(story: list[Any], run: Row, events: list[Row], spans: list[Row]) -> None:
    sw = run["software"]
    story.append(_text(f"{run['run_id']}    /    {run['evidence']}", 13, _TEAL))
    if "assessment" in run:
        _assessment(story, run["assessment"])
    story.extend([_text(" ".join(guidance(run))), Spacer(1, 8)])
    story.append(
        _table(
            "Intervals|Expected|Long frames|Frame period (ms)|Long above (ms)",
            [
                [
                    sw[k]
                    for k in (
                        "valid_count",
                        "expected_count",
                        "long_count",
                        "expected_ms",
                        "threshold_ms",
                    )
                ]
            ],
        )
    )
    if "receiver" in run:
        rx = run["receiver"]
        delay = rx["delay_ms"]
        story.append(
            _table(
                "Sample Hz|Matched edges|Missing|Extra|Pairs|Delay (ms)|SD (ms)",
                [
                    [
                        rx["sample_rate_hz"],
                        rx["matched_edge_count"],
                        rx["unmatched_edge_count"],
                        rx["extra_edge_count"],
                        delay["n"],
                        delay["mean"],
                        delay["sd"],
                    ]
                ],
            )
        )
        story.append(
            _text(
                "Delay is light minus received code. Positive values mean later light. "
                "SD is the sample standard deviation across paired events.",
                8,
            )
        )
        delays = [float(e["delay_ms"]) for e in events if e.get("delay_ms")]
        if delays:
            story.append(_histogram("Trigger to light", "Delay (ms)", delays))
    if "waveform" in run:
        wave = run["waveform"]
        story.append(
            _table(
                "Sample Hz|Plan Hz|Light Hz|Phase (°)|Lag (ms)|Depth (%)|THD (%)",
                [
                    [
                        wave[k]
                        for k in (
                            "sample_rate_hz",
                            "planned_hz",
                            "measured_hz",
                            "phase_deg",
                            "lag_ms",
                            "modulation_depth_pct",
                            "thd_pct",
                        )
                    ]
                ],
            )
        )
        story.append(
            _table(
                "Rise (ms)|Fall (ms)|Trace error (%)|Ramp error (%)|Plan THD (%)",
                [
                    [
                        wave[k]
                        for k in (
                            "rise_ms",
                            "fall_ms",
                            "waveform_rmse_pct",
                            "ramp_rmse_pct",
                            "planned_thd_pct",
                        )
                    ]
                ],
            )
        )
        story.append(
            _text(
                "Lag wraps at half a cycle. Depth is relative to calibration. "
                "Rise and fall describe the 10–90% contrast envelope.",
                8,
            )
        )
        for x, suffix, title, xlabel, ylabel in (
            ("time_ms", "trace", "Optical waveform", "Time (ms)", "Normalized signal (%)"),
            (
                "spectrum_hz",
                "spectrum",
                "Spectrum",
                "Frequency (Hz)",
                "Amplitude (% of fundamental)",
            ),
        ):
            story.append(
                _graph(
                    title,
                    xlabel,
                    ylabel,
                    [
                        (name.title(), list(zip(wave[x], wave[f"{name}_{suffix}"], strict=True)))
                        for name in ("planned", "measured")
                    ],
                )
            )
    else:
        lines = []
        flip_times = []
        for source, label in (("flip", "Software"), ("optical", "Optical")):
            points = []
            for r in spans:
                if (
                    r.get("source") != source
                    or not r.get("interval_ms")
                    or not r.get("expected_ms")
                ):
                    continue
                if source == "flip":
                    flip_times.append(float(r["interval_ms"]))
                if r.get("frame_index"):
                    points.append(
                        (float(r["frame_index"]), float(r["interval_ms"]) / float(r["expected_ms"]))
                    )
            if points:
                lines.append((label, sorted(points)))
        if lines:
            story.append(
                _graph(
                    "Interval relative to each planned duration",
                    "Frame",
                    "Observed / expected",
                    lines,
                )
            )
        if flip_times:
            story.append(_histogram("Software frame intervals", "Interval (ms)", flip_times))
    for warning in run["warnings"]:
        story.append(_text(warning, 8, _BRICK))


def _pdf(path: Path, report: Row, folder: Path, draft: str) -> None:
    font = bundled_task_font_path(FIGURE_FONT_FAMILY)
    if font is None or not font.is_file():
        raise ValueError("The bundled report font is missing. Check the Studio installation.")
    pdfmetrics.registerFont(TTFont(_FONT, str(font)))
    cfg = report["configuration"]
    station = cfg.get("workstation") or {}
    marker = cfg.get("marker") or {}
    scope = report["evidence"]
    edge = (A4[0] - _WIDTH) / 2 - 6
    doc = SimpleDocTemplate(
        str(path),
        pagesize=A4,
        leftMargin=edge,
        rightMargin=edge,
        topMargin=43,
        bottomMargin=39,
        title="Photodiode Test",
        author="FPVS Studio",
    )

    def header(canvas: Any, doc: Any) -> None:
        canvas.setFillColor(_TEAL if scope == "recorded hardware" else _BRICK)
        canvas.setFont(_FONT, 9)
        canvas.drawString(edge + 6, A4[1] - 32, f"FPVS STUDIO     /     {scope.upper()}")
        canvas.drawRightString(
            A4[0] - edge - 6, A4[1] - 32, f"{report['acquisition_state']}   /   {doc.page}"
        )
        canvas.setFont(_FONT, 8)
        canvas.drawString(
            edge + 6, 23, "A dash means unavailable. Review against lab criteria before use."
        )

    story = [
        _text("Photodiode Test", 20),
        _text(
            f"{cfg.get('standard_protocol', 'Custom sequence')}   ·   "
            f"{marker.get('pattern', 'Software timing')}   ·   "
            f"{cfg.get('started_utc', 'Time unavailable')}"
        ),
        Spacer(1, 8),
    ]
    if "assessment" in report:
        if len(report["runs"]) > 1:
            _assessment(story, report["assessment"])
        story.append(_text(describe_limits(report["criteria"]), 8))
    story.append(
        _table(
            "Workstation|Monitor|Graphics|Driver|System",
            [[station.get(k) for k in ("station", "monitor", "gpu", "driver", "os")]],
        )
    )
    story.append(
        _text(
            f"Studio {cfg.get('studio_version', '—')}   ·   "
            f"Recorder {cfg.get('recording_backend', '—')}   ·   "
            f"Patch {marker.get('edge', '—')}   "
            f"{_value(marker.get('width_px'))} × {_value(marker.get('height_px'))} px",
            8,
        )
    )
    grouped: list[dict[str, list[Row]]] = []
    for name in ("events.csv", "intervals.csv"):
        group: dict[str, list[Row]] = defaultdict(list)
        with (folder / name).open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                group[row["run_id"]].append(row)
        grouped.append(group)
    for i, run in enumerate(report["runs"]):
        if i:
            story.append(PageBreak())
        _run(story, run, grouped[0][run["run_id"]], grouped[1][run["run_id"]])
    comparison = report.get("comparison", {})
    if len(comparison.get("runs", [])) > 1:
        story.extend(
            [
                PageBreak(),
                _text("Repeated standard tests", 15, _TEAL),
                _text("Current run first. Flagged runs are excluded from repeat statistics."),
            ]
        )
        story.append(
            _table(
                "Station|Setup|Refresh Hz|Delay ms|SD ms|Light Hz|THD %|Review",
                [
                    [
                        row.get(k)
                        for k in (
                            "station",
                            "setup",
                            "refresh_hz",
                            "mean_ms",
                            "sd_ms",
                            "measured_hz",
                            "thd_pct",
                            "review",
                        )
                    ]
                    for row in comparison["runs"]
                ],
            )
        )
        if comparison["statistics"]:
            story.append(
                _table(
                    "Station|Setup|Metric|Runs|Mean|Between-run SD",
                    [
                        [row.get(k) for k in ("station", "setup", "metric", "n", "mean", "sd")]
                        for row in comparison["statistics"]
                    ],
                )
            )
    if draft:
        story.extend(
            [
                Spacer(1, 12),
                KeepTogether([_text("Draft methods · review before use", 12, _TEAL), _text(draft)]),
            ]
        )
    doc.build(story, onFirstPage=header, onLaterPages=header)


def export_validation(report_path: Path) -> Path:
    """Write a fresh, self-contained export without embedding the raw detector or EEG file."""
    folder = report_path.parent
    report = read_object(folder / "summary.json")
    if report.get("schema") != "fpvs-timing-analysis/1" or not report.get("runs"):
        raise ValueError("Open a completed Studio timing analysis before exporting.")
    draft = methods(report)
    for i in range(1, 10001):
        target = folder / ("Validation" if i == 1 else f"Validation-{i}")
        try:
            target.mkdir()
            break
        except FileExistsError:
            continue
    else:
        raise FileExistsError("Select a new analysis folder.")
    try:
        for name in ("summary.json", "events.csv", "intervals.csv"):
            source = folder / name
            if source.is_symlink() or not source.is_file():
                raise ValueError(f"Missing or linked {name}. Repeat the analysis.")
            shutil.copyfile(source, target / name)
        for i, run in enumerate(report["runs"], 1):
            if "waveform" in run:
                wave = run["waveform"]
                for name, keys in (
                    ("trace", ("time_ms", "planned_trace", "measured_trace")),
                    ("spectrum", ("spectrum_hz", "planned_spectrum", "measured_spectrum")),
                ):
                    with (target / f"{name}-{i}.csv").open("x", encoding="utf-8", newline="") as f:
                        writer = csv.writer(f)
                        writer.writerow(keys)
                        writer.writerows(zip(*(wave[k] for k in keys), strict=True))
        if draft:
            (target / "Methods.txt").write_text(draft + "\n", encoding="utf-8")
        path = target / "Validation.pdf"
        _pdf(path, report, target, draft)
        return path
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise
