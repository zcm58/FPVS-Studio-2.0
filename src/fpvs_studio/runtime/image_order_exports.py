"""One local report comparing recorded FPVS image sequences across project visits."""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import os
import stat
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import asdict, fields
from itertools import groupby
from pathlib import Path

from fpvs_studio.core.execution import RunExecutionSummary, SessionExecutionSummary
from fpvs_studio.core.paths import filesystem_path, logs_dir, runs_dir
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.serialization import atomic_text_write
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.runtime.image_order_report import ImageOrder, image_order_table
from fpvs_studio.runtime.image_order_workbook import save_image_order_workbook
from fpvs_studio.runtime.reporting_lock import project_reporting_lock
from fpvs_studio.runtime.research_io import read_research_csv

_LOGGER = logging.getLogger(__name__)
IMAGE_ORDER_FILENAME = "image_order.xlsx"
_LEGACY_CSV = "image_order.csv"
IMAGE_ORDER_PENDING = (
    "The image order workbook is in use. Close it and choose Diagnostics > "
    "Open Image Order Workbook to include the saved run."
)

IMAGE_ORDER_RETRY = (
    "The image order workbook could not be updated. This visit is saved for retry. "
    "If you edited the report, restore the original file, then choose "
    "Diagnostics > Open Image Order Workbook."
)
IMAGE_ORDER_UNSAVED = (
    "Studio could not save this visit's image order. Check access to the project's logs "
    "folder before the next run."
)

# Read-only schema for the earlier one-row-per-presentation report.
_COLUMNS = (
    "comparison", "order_group", "condition", "repeat", "visit", "mode", "reference_visit",
    "first_difference", "reference_image", "run_image", "image_count", "completed_images",
    "partial_frames", "playback", "order_id", "condition_id", "run_id", "position_in_visit",
    "engine",
)


def _image(role: str, path: str) -> str:
    if role not in {"base", "oddball"} or not path or "\0" in path:
        raise ValueError("Invalid image order entry.")
    return f"{role} | {path}"


def _record(
    spec: RunSpec, result: RunExecutionSummary | None, *, visit: str, repeat: int,
    position: int, mode: str,
) -> ImageOrder | None:
    if spec.attentional_blink is not None or spec.scene_stream is not None:
        return None
    images = []
    complete = partial = 0
    for event in spec.stimulus_sequence:
        if event.is_blank or event.image_path is None:
            continue
        images.append(_image(event.role, event.image_path))
        if result is not None:
            frames = result.completed_frames - event.on_start_frame
            if frames >= event.on_frames:
                complete += 1
            elif frames > 0:
                partial = frames
    if not images:
        return None
    if result is None:
        playback = "NO RESULT"
    elif result.aborted:
        playback = "ABORTED"
    elif complete < len(images):
        playback = "PARTIAL"
    else:
        playback = "COMPLETE"
    return ImageOrder(
        visit, spec.condition.condition_id, spec.condition.name, repeat, spec.run_id,
        position, result.engine_name if result else "", mode, playback, complete, partial,
        tuple(images),
    )


def _mode(result: RunExecutionSummary | SessionExecutionSummary) -> str:
    info = result.runtime_metadata
    if info and info.test_mode:
        return "Test"
    if info and info.pilot_mode:
        return "Pilot"
    return "Experiment"


def record_session_orders(
    root: Path, plan: SessionPlan, summary: SessionExecutionSummary, execution_id: str,
) -> None:
    """Use the committed plan, never current project settings or replayed seeds."""
    number = summary.participant_session_number
    visit = f"P{summary.participant_number}_session{number:02d}" if number else execution_id
    results = {result.run_id: result for result in summary.run_results}
    occurrences: Counter[str] = Counter()
    incoming = []
    for entry in plan.ordered_entries():
        occurrences[entry.condition_id] += 1
        order = _record(
            entry.run_spec, results.get(entry.run_id), visit=visit,
            repeat=entry.condition_presentation_index or occurrences[entry.condition_id],
            position=entry.global_order_index + 1, mode=_mode(summary),
        )
        if order:
            incoming.append(order)
    if incoming:
        _save_after_playback(root, incoming, summary.warnings)


def record_standalone_order(
    root: Path, spec: RunSpec, result: RunExecutionSummary, execution_id: str,
) -> None:
    repeat = spec.randomization.condition_presentation_index if spec.randomization else None
    order = _record(
        spec, result, visit=f"P{result.participant_number}_run_{execution_id}",
        repeat=repeat or 1, position=1, mode=_mode(result),
    )
    if order:
        _save_after_playback(root, [order], result.warnings)


def _local_info(path: Path) -> os.stat_result:
    info = filesystem_path(path).lstat()
    # Windows junctions redirect lookups. Ordinary cloud placeholders need not.
    reparse = getattr(info, "st_file_attributes", 0) & 0x400
    tag = getattr(info, "st_reparse_tag", 0)
    if stat.S_ISLNK(info.st_mode) or tag & 0x20000000 or (reparse and not tag):
        raise ValueError("Image order paths cannot use links or directory redirects.")
    return info


def _regular(path: Path) -> bool:
    try:
        info = _local_info(path)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Expected a regular project file.")
    return True


def _legacy(root: Path) -> Iterator[ImageOrder]:
    """Import the previous visit CSVs once, leaving every original file in place."""
    runs = runs_dir(root)
    try:
        _local_info(runs)
    except FileNotFoundError:
        return
    visits = []
    for folder in filesystem_path(runs).iterdir():
        if not stat.S_ISDIR(_local_info(folder).st_mode):
            continue
        path = folder / _LEGACY_CSV
        if _regular(path):
            visits.append((_local_info(path).st_mtime_ns, path))
    for _, path in sorted(visits):
        conditions = path.with_name("conditions.csv")
        ids = {}
        if _regular(conditions):
            ids = {
                row["run_id"]: row["condition_id"]
                for row in read_research_csv(conditions)[1]
            }
        occurrences: Counter[str] = Counter()
        _, rows = read_research_csv(path)
        for run_id, group in groupby(rows, key=lambda row: row["run_id"]):
            images = list(group)
            row = images[0]
            name = row["condition_name"]
            condition_id = ids.get(run_id, f"legacy:{name}")
            occurrences[condition_id] += 1
            statuses = Counter(item["frame_status"] for item in images)
            if statuses["no_run_result"]:
                state = "NO RESULT"
            elif row["run_aborted"] == "True":
                state = "ABORTED"
            elif statuses["complete"] != len(images):
                state = "PARTIAL"
            else:
                state = "COMPLETE"
            yield ImageOrder(
                path.parent.name, condition_id, name,
                int(row["condition_presentation_index"] or occurrences[condition_id]),
                run_id, int(row["global_order_index"] or 0) + 1, row["engine"],
                "Legacy", state, statuses["complete"],
                sum(int(i["completed_on_frames"]) for i in images
                    if i["frame_status"] == "partial"),
                tuple(_image(i["role"], i["image_path"]) for i in images),
            )


def _header(width: int) -> list[str]:
    return [*_COLUMNS, *(f"image_{position + 1}" for position in range(width))]


def _width(path: Path) -> int:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle, strict=True), [])
    width = len(header) - len(_COLUMNS)
    if width < 1 or header != _header(width):
        raise ValueError("Unexpected image order columns. The existing file was preserved.")
    return width


def _read(path: Path, width: int) -> Iterator[ImageOrder]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        next(reader)
        for row in reader:
            if len(row) != len(_COLUMNS) + width:
                raise ValueError("Image order row has the wrong number of columns.")
            fields = dict(zip(_COLUMNS, row[:len(_COLUMNS)], strict=True))
            count = int(fields["image_count"])
            data = row[len(_COLUMNS):]
            order = ImageOrder(
                fields["visit"], fields["condition_id"], fields["condition"],
                int(fields["repeat"]), fields["run_id"], int(fields["position_in_visit"]),
                fields["engine"], fields["mode"], fields["playback"],
                int(fields["completed_images"] or 0), int(fields["partial_frames"] or 0),
                tuple(data[:count]),
            )
            if (
                count < 1 or count > width or any(data[count:])
                or any(not item.startswith(("base | ", "oddball | ")) for item in order.images)
                or order.digest != fields["order_id"]
                or (order.playback == "COMPLETE" and order.complete != count)
            ):
                raise ValueError("Stored image order is inconsistent. The file was preserved.")
            yield order


def _report_file(root: Path) -> Path:
    directory = logs_dir(root)
    try:
        _local_info(directory)
    except FileNotFoundError:
        pass
    return filesystem_path(directory / IMAGE_ORDER_FILENAME)


def _fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stamp(path: Path) -> list[int]:
    info = path.stat()
    return [info.st_ino, info.st_size, info.st_mtime_ns]


def _save_history(
    history: Path, orders: Iterable[ImageOrder], previous: str | None, staged: Path,
) -> None:
    """Keep the exact inputs privately so the visible workbook needs no identifiers."""
    # Share long paths and repeated sequences across launches.
    catalog: dict[str, int] = {}
    sequences: dict[str, list[int]] = {}
    records = []
    for order in orders:
        if order.digest not in sequences:
            sequences[order.digest] = [
                catalog.setdefault(image, len(catalog)) for image in order.images
            ]
        record = {f.name: getattr(order, f.name) for f in fields(order) if f.name != "images"}
        records.append({**record, "digest": order.digest})
    data = json.dumps(
        {"catalog": list(catalog), "sequences": sequences, "orders": records},
        ensure_ascii=False, separators=(",", ":"),
    )
    header = json.dumps({
        "version": 2, "report": _fingerprint(staged), "previous": previous,
        "stamp": _stamp(staged), "checksum": hashlib.sha256(data.encode()).hexdigest(),
    })
    atomic_text_write(history, header + "\n" + data + "\n", newline="")


def _history(
    history: Path, path: Path, *, published: bool, updating: bool,
) -> tuple[list[ImageOrder], str | None, bool] | None:
    with history.open("rb") as stream:
        header = json.loads(stream.readline(4096))
        # Version 1 describes the earlier project CSV. Its private orders are
        # sufficient for conversion even if that CSV has been moved.
        if header["version"] not in (1, 2):
            raise ValueError("Unsupported image order history. The file was preserved.")
        if published and header["version"] == 1:
            raise ValueError("An unrecognized image order workbook already exists.")
        # Fast lookup only. Every write verifies the full published file and history.
        if not updating and published and header["stamp"] == _stamp(path):
            return None
        visible = _fingerprint(path) if published else None
        # A lock or writer exit can leave the last published workbook beside newer history.
        if published and visible not in (header["report"], header["previous"]):
            raise ValueError("Stored image order is inconsistent. The file was preserved.")
        if published and not updating and visible == header["report"]:
            return None
        payload = stream.read().rstrip(b"\r\n")
    if hashlib.sha256(payload).hexdigest() != header["checksum"]:
        raise ValueError("Damaged image order history. The file was preserved.")
    data = json.loads(payload)
    catalog = data["catalog"]
    sequences: dict[str, tuple[str, ...]] = {}
    orders = []
    for record in data["orders"]:
        digest = record.pop("digest")
        if digest not in sequences:
            images = tuple(catalog[i] for i in data["sequences"][digest])
            order = _checked_order(record, images, digest)
            sequences[digest] = images
        else:
            order = ImageOrder(**record, images=sequences[digest])
        orders.append(order)
    if not orders:
        raise ValueError("Empty image order history. The file was preserved.")
    return orders, visible, published and visible == header["report"]


def _checked_order(record: dict, images: tuple[str, ...], digest: str) -> ImageOrder:
    order = ImageOrder(**record, images=images)
    if not images or order.digest != digest or any(
        not image.startswith(("base | ", "oddball | ")) for image in images
    ):
        raise ValueError("The recorded image order is invalid.")
    return order


def _pending_orders(path: Path) -> list[ImageOrder]:
    if not _regular(path):
        return []
    records = json.loads(path.read_text(encoding="utf-8"))
    orders = []
    for record in records:
        images = tuple(record.pop("images"))
        digest = record.pop("digest")
        orders.append(_checked_order(record, images, digest))
    return orders


def _save_after_playback(root: Path, orders: list[ImageOrder], warnings: list[str]) -> None:
    """Keep a report failure distinct from the committed acquisition state."""
    try:
        _update(root, orders, warnings)
    except Exception as exc:
        # A damaged checkpoint or an unwritable folder can also block the retry.
        # Never replace a prior checkpoint or hide the original playback error.
        warnings.append(IMAGE_ORDER_UNSAVED)
        _LOGGER.warning("Image order could not be saved (%s).", type(exc).__name__)


def _update(
    root: Path, incoming: list[ImageOrder], warnings: list[str] | None = None,
) -> Path | None:
    """Serialize visit updates and leave the previous file intact until replace succeeds."""
    path = _report_file(root)
    pending = path.with_name(".image-order.pending.json")
    result = logs_dir(root) / IMAGE_ORDER_FILENAME
    with project_reporting_lock(root):
        retry = _pending_orders(pending)
        # Numbered retries replace only the original visit and run ID. A compiled
        # run ID alone can recur for every participant.
        orders = {(item.visit, item.run_id): item for item in [*retry, *incoming]}
        try:
            history = path.with_name(".image-order.jsonl")
            published = _regular(path)
            current = False
            if _regular(history):
                saved = _history(history, path, published=published, updating=bool(orders))
                if saved is None:
                    return result
                previous, visible, current = saved
            elif published:
                raise ValueError("Missing image order history. The workbook was preserved.")
            else:
                visible = None
                legacy = path.with_name(_LEGACY_CSV)
                if _regular(legacy):
                    previous = list(_read(legacy, _width(legacy)))
                else:
                    previous = list(_legacy(root))
            merged = {(item.visit, item.run_id): item for item in previous}
            if current and not retry and all(merged.get(k) == v for k, v in orders.items()):
                return result
            merged.update(orders)
            if not merged:
                return None

            def retain(staged: Path) -> None:
                _save_history(history, merged.values(), visible, staged)

            header, rows = image_order_table(merged.values())
            save_image_order_workbook(path, header, rows, before_replace=retain)
        except (OSError, ValueError, csv.Error, KeyError, IndexError, TypeError) as exc:
            if not incoming or warnings is None:
                raise
            # Excel can hold the workbook across several sessions. Keep only uncommitted
            # visits in a private checkpoint, including compact and test launches.
            atomic_text_write(pending, json.dumps([
                {**asdict(order), "digest": order.digest} for order in orders.values()
            ], ensure_ascii=False))
            warnings.append(
                IMAGE_ORDER_PENDING if isinstance(exc, PermissionError) else IMAGE_ORDER_RETRY
            )
            _LOGGER.warning("Image order update deferred (%s).", type(exc).__name__)
            return None
        if retry:
            pending.unlink(missing_ok=True)
    return result


def project_image_order(root: Path) -> Path | None:
    """Find the single report or merge outstanding and historical visits on demand."""
    return _update(root, [])
