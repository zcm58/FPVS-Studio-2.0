"""Participant font requirements and the exact distributable assets Studio trusts.

Study files choose family names, never font locations. A portable study can use
Windows' Arial and Studio's OFL-licensed Open Sans. Other installed families
remain available when designing and running a study on a local workstation.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from fpvs_studio.assets import bundled_task_font_path
from fpvs_studio.core.models import ProjectFile
from fpvs_studio.core.paths import ProjectPathResolver

FONT_DIRECTORY = "stimuli/participant-fonts"
FONT_PATH = f"{FONT_DIRECTORY}/v1/OpenSans-Regular.ttf"
LICENSE_PATH = f"{FONT_DIRECTORY}/v1/OpenSans-OFL.txt"
MAX_FONT_FILE_BYTES = 256 * 1024
# Anchor trust in this release, independently of a bundle's own file digests.
# The OFL is canonicalized to LF when packaging a Windows source checkout.
FONT_DIGESTS = {
    FONT_PATH: "c53aceea2dcf5b4098099c0c4d0a061d17e178a049317b42a422b1a9f7f8eb59",
    LICENSE_PATH: "01cd5ffb3a528c219a86e49a814c6c53bd8a69b9a3c305dd237074ba1c811af7",
}


def portable_font_families() -> frozenset[str]:
    return frozenset({"Arial", "Open Sans"})


def participant_font_families(project: ProjectFile) -> frozenset[str]:
    """Include saved defaults and overrides, even on pages not in this visit."""
    families: set[str] = set()
    if project.participant_style and project.participant_style.style.family:
        families.add(project.participant_style.style.family)
    for module in project.task_modules:
        for step in module.steps:
            families.add(step.font_family.value)
            for design in step.screen_designs.values():
                if design.style.family:
                    families.add(design.style.family)
                families.update(
                    item.style.family for item in design.elements.values() if item.style.family
                )
    return frozenset(families)


def _approved_bytes(source: Path, relative: str, *, packaged: bool = False) -> bytes:
    try:
        with source.open("rb") as stream:
            content = stream.read(MAX_FONT_FILE_BYTES + 1)
    except OSError as exc:
        raise ValueError(f"Cannot read the Open Sans font or license: {source.name}.") from exc
    if packaged and relative == LICENSE_PATH:
        content = content.replace(b"\r\n", b"\n")
    if hashlib.sha256(content).hexdigest() != FONT_DIGESTS[relative]:
        raise ValueError(f"Unrecognized Open Sans font or license: {source.name}.")
    return content


def _studio_font_payloads() -> dict[str, bytes]:
    font = bundled_task_font_path("Open Sans")
    if font is None:
        raise ValueError("Open Sans is missing from this installation of Studio.")
    return {
        relative: _approved_bytes(font.with_name(Path(relative).name), relative, packaged=True)
        for relative in FONT_DIGESTS
    }


def validate_participant_fonts(project: ProjectFile, project_root: Path) -> None:
    """Check Studio assets and any archived copies before a visit.

    Locally authored projects and legacy bundles can have no font directory.
    If present, both files must still match the approved release exactly.
    """
    if "Open Sans" in participant_font_families(project):
        _studio_font_payloads()
        _validate_archived_fonts(project_root)


def _validate_archived_fonts(project_root: Path) -> None:
    paths = ProjectPathResolver(project_root)
    if not paths.resolve(FONT_DIRECTORY).exists():
        return
    for relative in FONT_DIGESTS:
        source = paths.resolve(relative)
        if paths.relative_posix(source) != relative or not source.is_file():
            raise ValueError(f"Missing or linked Open Sans file: {relative}.")
        _approved_bytes(source, relative)


def participant_font_payloads(project: ProjectFile, project_root: Path) -> dict[str, bytes]:
    """Supply approved bytes without copying anything into the author's project."""
    families = participant_font_families(project)
    local = families - portable_font_families()
    if local:
        raise ValueError(
            "Studio cannot bundle locally installed fonts. "
            f"In Participant Screens, replace {', '.join(sorted(local))} "
            "with Arial or Open Sans, save the project and export again."
        )
    if "Open Sans" not in families:
        return {}
    _validate_archived_fonts(project_root)
    return _studio_font_payloads()
