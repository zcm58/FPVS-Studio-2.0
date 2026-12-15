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
from dataclasses import asdict, dataclass
from functools import cached_property
from itertools import groupby, zip_longest
from pathlib import Path

from fpvs_studio.core.execution import RunExecutionSummary, SessionExecutionSummary
from fpvs_studio.core.paths import filesystem_path, logs_dir, runs_dir
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.serialization import atomic_text_write
from fpvs_studio.core.session_plan import SessionPlan
from fpvs_studio.runtime.reporting_lock import project_reporting_lock
from fpvs_studio.runtime.research_io import read_research_csv, safe_csv_text
from fpvs_studio.runtime.session_export import _write_csv

_LOGGER = logging.getLogger(__name__)
IMAGE_ORDER_FILENAME = "image_order.csv"
IMAGE_ORDER_PENDING = (
    "The image order CSV is in use. Close it and choose Diagnostics > Open Image Order CSV "
    "to include the saved run."
)

IMAGE_ORDER_RETRY = (
    "The image order CSV could not be updated. This visit is saved for retry. "
    "If you edited the report, restore the original file, then choose "
    "Diagnostics > Open Image Order CSV."
)
IMAGE_ORDER_UNSAVED = (
    "Studio could not save this visit's image order. Check access to the project's logs "
    "folder before the next run."
)

# Keep the comparison and first mismatch visible before the potentially long sequence.
_COLUMNS = (
    "comparison", "order_group", "condition", "repeat", "visit", "mode", "reference_visit",
    "first_difference", "reference_image", "run_image", "image_count", "completed_images",
    "partial_frames", "playback", "order_id", "condition_id", "run_id", "position_in_visit",
    "engine",
)


@dataclass(frozen=True)
class _Order:
    visit: str
    condition_id: str
    condition: str
    repeat: int
    run_id: str
    position: int
    engine: str
    mode: str
    playback: str
    complete: int
    partial: int
    images: tuple[str, ...]

    @property
    def key(self) -> tuple[str, int, str]:
        return self.condition_id, self.repeat, self.mode

    @cached_property
    def digest(self) -> str:
        # Paths cannot contain NUL. The role prefix also keeps paths safe in spreadsheets.
        return hashlib.sha256("\0".join(self.images).encode("utf-8")).hexdigest()


def _image(role: str, path: str) -> str:
    if role not in {"base", "oddball"} or not path or "\0" in path:
        raise ValueError("Invalid image order entry.")
    return f"{role} | {path}"


def _record(
    spec: RunSpec, result: RunExecutionSummary | None, *, visit: str, repeat: int,
    position: int, mode: str,
) -> _Order | None:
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
    return _Order(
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


def _comparison_rows(orders: Iterable[_Order], width: int) -> Iterator[list[object]]:
    references: dict[tuple[str, int, str], _Order] = {}
    groups: dict[str, int] = {}
    for order in orders:
        reference = references.get(order.key)
        difference: int | None = None
        expected = actual = ""
        if order.playback != "COMPLETE":
            status = "INCOMPLETE"
        elif reference is None:
            references[order.key] = order
            status = "REFERENCE"
        elif order.images == reference.images:
            status = "MATCH"
        else:
            status = "DIFFERENT"
            pairs = zip_longest(reference.images, order.images, fillvalue="(end)")
            difference, expected, actual = next(
                (i, left, right) for i, (left, right) in enumerate(pairs, 1) if left != right
            )
        group = (groups.setdefault(order.digest, len(groups) + 1)
                 if order.playback == "COMPLETE" else None)
        fields = [
            status, group, order.condition, order.repeat, order.visit, order.mode,
            reference.visit if reference else "", difference, expected, actual,
            len(order.images), order.complete if order.playback != "NO RESULT" else None,
            order.partial or None, order.playback, order.digest, order.condition_id,
            order.run_id, order.position, order.engine,
        ]
        yield [*(safe_csv_text(value) for value in fields), *order.images,
               *([""] * (width - len(order.images)))]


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


def _legacy(root: Path) -> Iterator[_Order]:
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
        path = folder / IMAGE_ORDER_FILENAME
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
            yield _Order(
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


def _read(path: Path, width: int) -> Iterator[_Order]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        next(reader)
        for row in reader:
            if len(row) != len(_COLUMNS) + width:
                raise ValueError("Image order row has the wrong number of columns.")
            fields = dict(zip(_COLUMNS, row[:len(_COLUMNS)], strict=True))
            count = int(fields["image_count"])
            data = row[len(_COLUMNS):]
            order = _Order(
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


def _merge(
    path: Path, previous_width: int, replacements: dict[tuple[str, str], _Order],
) -> None:
    width = max(previous_width, max(len(item.images) for item in replacements.values()))

    def merged() -> Iterator[_Order]:
        if previous_width:
            for original in _read(path, previous_width):
                yield replacements.pop((original.visit, original.run_id), original)
        yield from replacements.values()

    _write_csv(path, _header(width), _comparison_rows(merged(), width))


def _pending_orders(path: Path) -> list[_Order]:
    if not _regular(path):
        return []
    records = json.loads(path.read_text(encoding="utf-8"))
    orders = []
    for record in records:
        digest = record.pop("digest")
        order = _Order(**{**record, "images": tuple(record["images"])})
        if not order.images or order.digest != digest or any(
            not image.startswith(("base | ", "oddball | ")) for image in order.images
        ):
            raise ValueError("The pending image order record is invalid.")
        orders.append(order)
    return orders


def _save_after_playback(root: Path, orders: list[_Order], warnings: list[str]) -> None:
    """Keep a report failure distinct from the committed acquisition state."""
    try:
        _update(root, orders, warnings)
    except Exception as exc:
        # A damaged checkpoint or an unwritable folder can also block the retry.
        # Never replace a prior checkpoint or hide the original playback error.
        warnings.append(IMAGE_ORDER_UNSAVED)
        _LOGGER.warning("Image order could not be saved (%s).", type(exc).__name__)


def _update(
    root: Path, incoming: list[_Order], warnings: list[str] | None = None,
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
            previous = _width(path) if _regular(path) else 0
            if not previous:
                historical = {(item.visit, item.run_id): item for item in _legacy(root)}
                historical.update(orders)
                orders = historical
            if not orders:
                return result if previous else None
            _merge(path, previous, orders.copy())
        except (OSError, ValueError, csv.Error, KeyError) as exc:
            if not incoming or warnings is None:
                raise
            # Excel can hold the CSV across several sessions. Keep only uncommitted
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
