"""Durable writes for research workbooks."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from fpvs_studio.core.serialization import replace_file_atomically


def save_workbook_atomically(workbook: Any, path: Path) -> None:
    """Replace the destination only after its complete workbook has been flushed to disk."""
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp",
                                delete=False) as handle:
            temporary_path = Path(handle.name)
        workbook.save(temporary_path)
        with temporary_path.open("r+b") as handle:
            os.fsync(handle.fileno())
        replace_file_atomically(temporary_path, path)
    finally:
        workbook.close()
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
