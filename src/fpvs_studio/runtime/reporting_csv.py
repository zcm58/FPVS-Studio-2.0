"""Atomic CSV replacement, numbered-visit row commits and spreadsheet formatting."""

from __future__ import annotations

import csv
import io
import os
from collections.abc import Iterable
from pathlib import Path
from tempfile import NamedTemporaryFile

from fpvs_studio.core.serialization import replace_file_atomically


def write_csv(path: Path, header: Iterable[str], rows: Iterable[Iterable[object]] = ()) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.writer(handle)
            writer.writerow(list(header))
            writer.writerows(rows)
            handle.flush()
            os.fsync(handle.fileno())
        replace_file_atomically(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def commit_numbered_rows(
    path: Path, header: list[str], rows: Iterable[Iterable[object]], *, identity: tuple[str, ...],
) -> None:
    """Atomically replace numbered execution rows; retain unnumbered legacy batches.

    The caller holds the project reporting lock. A numbered visit is the execution
    identity; a compiled session ID alone is deliberately never enough to replace data.
    """

    incoming_buffer = io.StringIO(newline="")
    writer = csv.writer(incoming_buffer)
    writer.writerow(header)
    writer.writerows(rows)
    incoming_buffer.seek(0)
    incoming = list(csv.DictReader(incoming_buffer))
    existing: list[dict[str, str]] = []
    if path.is_file() and path.stat().st_size:
        _upgrade_csv_header(path, header)
        existing = read_csv_rows(path)
    replacements = {
        tuple(row.get(column, "") for column in identity): row
        for row in incoming if row.get("participant_session_number")
    }
    replacement_keys = set(replacements)
    committed: list[dict[str, str]] = []
    for row in existing:
        key = tuple(row.get(column, "") for column in identity)
        if row.get("participant_session_number") and key in replacement_keys:
            replacement = replacements.pop(key, None)
            if replacement is not None:
                committed.append(replacement)
        else:
            committed.append(row)
    committed.extend(replacements.values())
    committed.extend(row for row in incoming if not row.get("participant_session_number"))
    write_csv(path, header, ([row.get(column, "") for column in header]
                              for row in committed))


def spreadsheet_safe_value(value: object) -> object:
    """Protect raw task text from spreadsheet formula interpretation."""

    if not isinstance(value, str):
        return value
    visible_prefix = value.lstrip(" \t\r\n")
    return f"'{value}" if visible_prefix.startswith(("=", "+", "-", "@")) else value


def _upgrade_csv_header(path: Path, header: list[str]) -> None:
    """Add compatible export fields with an atomic replacement of the old table."""

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames and len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(
                f"{path.name} has duplicate column names; existing data was preserved."
            )
        if reader.fieldnames == header:
            return
        if not reader.fieldnames or any(column not in header for column in reader.fieldnames):
            raise ValueError(
                f"{path.name} has an incompatible header; existing data was preserved."
            )
        rows = list(reader)
    if any(None in row for row in rows):
        raise ValueError(f"{path.name} has malformed rows; existing data was preserved.")
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            writer = csv.writer(handle)
            writer.writerow(header)
            writer.writerows([row.get(column, "") for column in header] for row in rows)
        replace_file_atomically(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def read_csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames and len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError(f"{path.name} contains duplicate column names.")
        rows = list(reader)
        if any(None in row for row in rows):
            raise ValueError(f"{path.name} contains malformed rows.")
        return [
            {str(key): "" if value is None else value for key, value in row.items() if key}
            for row in rows
        ]


def format_float(value: float | None) -> str:
    return "" if value is None else f"{value:.2f}"
