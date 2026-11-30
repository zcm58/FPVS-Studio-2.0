"""Streaming digests for project assets and preprocessing provenance."""

from hashlib import sha256
from pathlib import Path


def file_sha256(path: Path) -> str:
    """Read the supplied filesystem path in bounded chunks."""
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65_536), b""):
            digest.update(chunk)
    return digest.hexdigest()
