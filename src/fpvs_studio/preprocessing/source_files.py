"""Enumerate source images, name generated PNGs and protect standalone output files."""

from __future__ import annotations

import os
from collections.abc import Callable
from hashlib import sha256
from itertools import chain, islice
from operator import methodcaller
from pathlib import Path, WindowsPath
from typing import BinaryIO

from fpvs_studio.core.portable_paths import portable_path_key

_WINDOWS_INVENTORY_MIN_ENTRIES = 64


def output_identity(stream: BinaryIO) -> tuple[int, int]:
    """Keep only the file identity from the exclusive handle, not a later path lookup."""
    try:
        entry = os.fstat(stream.fileno())
    except OSError as exc:
        raise OSError(
            f"Cannot verify newly created output {stream.name}. Inspect the retained file. {exc}"
        ) from exc
    return entry.st_dev, entry.st_ino


def is_created_output(path: Path, identity: tuple[int, int]) -> bool:
    try:
        current = path.lstat()
    except FileNotFoundError:
        return False
    return (current.st_dev, current.st_ino) == identity


def remove_created_output(path: Path, identity: tuple[int, int]) -> None:
    """Do not remove another writer's replacement when unwinding a failed batch."""
    if is_created_output(path, identity):
        path.unlink(missing_ok=True)


def generated_png_name(
    source: Path, digest: str, used_paths: set[str], *, prefix: str = "",
) -> str:
    """Keep the original stem/hash name unless another input already claimed it."""

    stem = source.stem
    filename = f"{stem}-{digest[:12]}.png"
    key = portable_path_key(prefix + filename)
    attempt = 0
    while key in used_paths:
        # JPEG/JPG and TIFF/TIF copies can share both their stem and their bytes.
        # A separate delimiter keeps the alternative disjoint from ordinary names.
        attempt += 1
        identity = f"{source.name}\0{digest}\0{attempt}".encode()
        filename = f"{stem}.{sha256(identity).hexdigest()[:12]}.png"
        key = portable_path_key(prefix + filename)
    used_paths.add(key)
    return filename


def is_finder_metadata_file(path: Path) -> bool:
    """Recognize metadata by its conventional name and binary format signature."""

    if path.name != ".DS_Store" and not path.name.startswith("._"):
        return False
    with path.open("rb") as handle:
        header = handle.read(26)
    if path.name == ".DS_Store":
        return header.startswith(b"\x00\x00\x00\x01Bud1")
    return (
        len(header) == 26
        and header[:4] == b"\x00\x05\x16\x07"
        and header[4:8] in {b"\x00\x01\x00\x00", b"\x00\x02\x00\x00"}
    )


def source_file_test(directory: Path, count: int) -> Callable[[Path], bool]:
    """Use a live file probe without native startup costs for small folders."""
    if type(directory) is WindowsPath and count >= _WINDOWS_INVENTORY_MIN_ENTRIES:
        from fpvs_studio.preprocessing.windows_source_files import source_file_probe

        return source_file_probe(directory)
    return methodcaller("is_file")


def source_image_directory_files(
    source_dir: Path, *, sort_key: Callable[[Path], str] | None = None,
) -> list[Path]:
    """Return regular source entries, omitting only recognized Finder metadata."""

    paths = iter(source_dir.iterdir())
    count = _WINDOWS_INVENTORY_MIN_ENTRIES if type(source_dir) is WindowsPath else 0
    start = list(islice(paths, count))
    is_file = source_file_test(source_dir, len(start))
    files = (path for path in chain(start, paths) if is_file(path))
    return sorted(
        (path for path in files if not is_finder_metadata_file(path)),
        key=sort_key,
    )
