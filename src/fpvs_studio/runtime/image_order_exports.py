"""Read-only discovery of image order CSVs saved by the active project."""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from fpvs_studio.core.paths import filesystem_path, runs_dir

IMAGE_ORDER_FILENAME = "image_order.csv"


@dataclass(frozen=True)
class ImageOrderExport:
    path: Path
    modified_ns: int
    size: int


@dataclass(frozen=True)
class ImageOrderListing:
    exports: tuple[ImageOrderExport, ...] = ()
    incomplete: bool = False


def _local_info(path: Path) -> os.stat_result:
    info = filesystem_path(path).lstat()
    # Windows junctions redirect lookups. Ordinary cloud placeholders need not.
    reparse = getattr(info, "st_file_attributes", 0) & 0x400
    tag = getattr(info, "st_reparse_tag", 0)
    if stat.S_ISLNK(info.st_mode) or tag & 0x20000000 or (reparse and not tag):
        raise ValueError("Image order paths cannot use links or directory redirects.")
    return info


def _export_in(folder: Path) -> ImageOrderExport | None:
    if not stat.S_ISDIR(_local_info(folder).st_mode):
        return None
    path = folder / IMAGE_ORDER_FILENAME
    info = _local_info(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Expected a regular image order file.")
    return ImageOrderExport(path, info.st_mtime_ns, info.st_size)


def list_image_orders(project_root: Path) -> ImageOrderListing:
    """Check one file per direct run folder, without reading CSVs or following links."""
    root = runs_dir(project_root)
    try:
        if not stat.S_ISDIR(_local_info(root).st_mode):
            raise NotADirectoryError("The project's runs path is not a directory.")
    except FileNotFoundError:
        return ImageOrderListing()

    available = []
    incomplete = False
    for folder in filesystem_path(root).iterdir():
        try:
            export = _export_in(root / folder.name)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            incomplete = True
            continue
        if export is not None:
            available.append(export)
    available.sort(key=lambda item: (-item.modified_ns, item.path.parent.name))
    return ImageOrderListing(tuple(available), incomplete)


def checked_image_order_path(project_root: Path, selected: ImageOrderExport) -> Path:
    """Check the selected file again in case the visit changed since discovery."""
    root = runs_dir(project_root)
    folder = selected.path.parent
    if folder.parent != root or folder.name == ".." or selected.path.name != IMAGE_ORDER_FILENAME:
        raise ValueError("The selection is outside the current project runs.")
    if not stat.S_ISDIR(_local_info(root).st_mode) or _export_in(folder) != selected:
        raise ValueError("The selected image order has changed.")
    return selected.path
