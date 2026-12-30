"""JSON serialization helpers for persisted core contracts. It reads and writes ProjectFile
data and related models using stable engine-neutral schemas that other layers can trust.
The module owns file-format translation only, not business rules, compilation, or
runtime export policy."""

from __future__ import annotations

import io
import json
import logging
import os
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TypeVar
from uuid import uuid4

from pydantic import BaseModel

from fpvs_studio.core.experiment_categories import require_valid_experiment_category
from fpvs_studio.core.migrations import migrate_project_payload
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.paths import filesystem_path

ModelT = TypeVar("ModelT", bound=BaseModel)
logger = logging.getLogger(__name__)


def model_to_json(model: BaseModel, *, indent: int = 2) -> str:
    """Serialize a Pydantic model to formatted JSON."""

    if isinstance(model, ProjectFile):
        require_valid_experiment_category(model)
        if not model.condition_modifiers:
            return model.model_dump_json(
                indent=indent, exclude_none=True, exclude={"condition_modifiers"},
            )
    return model.model_dump_json(indent=indent, exclude_none=True)


def write_json_file(path: Path, model: BaseModel, *, indent: int = 2) -> None:
    """Write a model as UTF-8 JSON."""

    payload = model_to_json(model, indent=indent)
    atomic_text_write(path, payload)


def atomic_text_write(path: Path, text: str, *, newline: str | None = None) -> None:
    """Replace one UTF-8 file only after a complete, flushed sibling write."""

    with staged_text_write(path, (text,), newline=newline) as paths:
        replace_file_atomically(*paths)


@contextmanager
def staged_text_write(
    path: Path, chunks: Iterable[str], *, newline: str | None = None,
) -> Iterator[tuple[Path, Path]]:
    """Yield the flushed temporary file and its target for atomic publication."""
    path = filesystem_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    created = False
    try:
        with temporary.open("x", encoding="utf-8", newline=newline) as handle:
            created = True
            for chunk in chunks:
                handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())
        yield temporary, path
    finally:
        if created:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove incomplete save %s", temporary, exc_info=True)


def replace_file_atomically(source: Path, destination: Path) -> None:
    """Commit a closed sibling file, tolerating only brief Windows replacement locks.

    The same atomic operation is retried for at most 150 ms. Persistent access errors
    still propagate; the destination is never truncated or removed as a fallback.
    """

    for delay in (0.01, 0.02, 0.04, 0.08, None):
        try:
            os.replace(source, destination)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in {5, 32, 33} or delay is None:
                raise
            logger.debug("Windows replacement lock for %s; retrying in %.2f s", destination, delay)
            time.sleep(delay)


def read_json_file(
    path: Path, model_type: type[ModelT], *, maximum_bytes: int | None = None,
) -> ModelT:
    """Read a UTF-8 JSON file into a Pydantic model."""

    return model_type.model_validate_json(_read_json_text(path, maximum_bytes))


def _read_json_text(path: Path, maximum_bytes: int | None) -> str:
    if maximum_bytes is None:
        return filesystem_path(path).read_text(encoding="utf-8")
    return read_json_bytes(path, maximum_bytes=maximum_bytes).decode("utf-8")


def read_file_prefix(path: Path, byte_count: int) -> bytes:
    """Read up to byte_count without allocating the entire limit for small files."""
    if byte_count < 1:
        raise ValueError("Byte count must be positive.")
    with path.open("rb") as stream:
        block = 128 * 1024
        first = stream.read(min(byte_count, block))
        if len(first) < block or len(first) == byte_count:
            return first
        with io.BytesIO() as buffer:
            buffer.write(first)
            while buffer.tell() < byte_count:
                chunk = stream.read(min(block, byte_count - buffer.tell()))
                if not chunk:
                    break
                buffer.write(chunk)
            return buffer.getvalue()


def read_json_bytes(path: Path, *, maximum_bytes: int) -> bytes:
    """Read at most the explicit JSON budget, including when a file changes during access."""
    if maximum_bytes < 1:
        raise ValueError("JSON byte limit must be positive.")
    payload = read_file_prefix(filesystem_path(path), maximum_bytes + 1)
    if len(payload) > maximum_bytes:
        raise ValueError(f"JSON exceeds its {maximum_bytes:,}-byte safety limit: {path.name}")
    return payload


def save_project_file(project: ProjectFile, path: Path) -> None:
    """Write a project JSON file."""

    write_json_file(path, project)


def load_project_file(path: Path, *, maximum_bytes: int | None = None) -> ProjectFile:
    """Load a project JSON file."""

    return project_from_json(_read_json_text(path, maximum_bytes))


def same_project_revision(saved: ProjectFile, opened: ProjectFile) -> bool:
    """Compare the full models without treating generated legacy dates as edits."""
    if saved == opened:
        return True
    generated = {"created_at", "updated_at"}.difference(
        saved.meta.model_fields_set, opened.meta.model_fields_set,
    )
    if not generated:
        return False
    comparable = saved.meta.model_copy(
        update={field: getattr(opened.meta, field) for field in generated}
    )
    return saved.model_copy(update={"meta": comparable}) == opened


def project_from_json(text: str | bytes) -> ProjectFile:
    """Decode and migrate the canonical project contract, including bounded archive reads."""

    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ValueError("Project file must contain a JSON object.")
    return migrate_project_payload(payload)
