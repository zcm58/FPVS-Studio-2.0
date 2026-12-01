"""Export the independently versioned Windows companion shipped with Studio."""
from __future__ import annotations

from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

COMPANION_VERSION = "1.3.3"
INSTALLER_NAME = f"FPVS-Recording-Companion-{COMPANION_VERSION}-Setup.exe"
PAYLOAD = Path(__file__).with_name("assets") / "recording-companion.zip"


def save_installer(destination: Path) -> None:
    """Publish only a complete installer, including on removable drives."""
    temporary: Path | None = None
    try:
        with ZipFile(PAYLOAD) as bundle, bundle.open(INSTALLER_NAME) as source:
            with NamedTemporaryFile(dir=destination.parent, delete=False) as output:
                temporary = Path(output.name)
                copyfileobj(source, output)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
