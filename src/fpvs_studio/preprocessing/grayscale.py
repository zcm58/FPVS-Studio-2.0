"""Grayscale derivative generation for imported stimulus assets. Preprocessing uses this
helper to materialize reproducible PNG variants that become manifest-backed inputs to
later compilation. The module owns offline image conversion only; validation policy,
session planning, and runtime rendering stay elsewhere."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.preprocessing.image_depth import GRAY16_CONVERSION, grayscale16_to_8


def generate_grayscale_png(
    source_path: Path, destination_path: Path, *, legacy_gray16: bool = False,
) -> str | None:
    """Generate a grayscale PNG derivative from a source image."""

    source_path = filesystem_path(source_path)
    destination_path = filesystem_path(destination_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source_path, formats=("JPEG", "PNG")) as image:
        scale = image.mode.startswith("I;16") and not legacy_gray16
        pixels = grayscale16_to_8(image) if scale else image
        pixels.convert("L").save(destination_path, format="PNG")
        return GRAY16_CONVERSION if scale else None
