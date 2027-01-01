"""Spatial contrast masks shared by the Setup preview and image preload."""

from __future__ import annotations

import numpy as np
from PIL import Image

from fpvs_studio.core.image_layout import aperture_radii
from fpvs_studio.core.models import ImageAperture


class InvisibleApertureError(ValueError):
    """The aperture would remove every visible pixel of a stimulus."""


def aperture_mask(value: ImageAperture, size: tuple[int, int]) -> Image.Image:
    """Return an 8-bit circular opacity mask sampled at final pixel centers."""
    width, height = size
    if min(size) < 1 or (Image.MAX_IMAGE_PIXELS and width * height > Image.MAX_IMAGE_PIXELS):
        raise ValueError("Invalid aperture dimensions. Check image geometry.")
    inner, sigma = aperture_radii(value, size)
    # Opposite pixel centers have equal radii. Include the center row and
    # column once on odd grids, then reflect the rounded opacity bytes.
    columns, lines = (width + 1) // 2, (height + 1) // 2
    x = np.arange(columns, dtype=np.float64) - (width - 1) / 2.0
    alpha = np.empty((height, width), dtype=np.uint8)
    # Bound the floating-point workspace even on large displays.
    rows = max(1, 65536 // columns)
    for start in range(0, lines, rows):
        stop = min(lines, start + rows)
        y = np.arange(start, stop, dtype=np.float64) - (height - 1) / 2.0
        radius = np.hypot(x, y[:, None])
        radius -= inner
        np.maximum(radius, 0, out=radius)
        radius /= sigma
        np.square(radius, out=radius)
        radius *= -0.5
        np.exp(radius, out=radius)
        radius *= 255
        np.rint(radius, out=radius)
        alpha[start:stop, :columns] = radius
        del radius
    alpha[:lines, columns:] = alpha[:lines, :width // 2][:, ::-1]
    alpha[lines:] = alpha[:height // 2][::-1]
    return Image.fromarray(alpha)


def apply_aperture(
    pixels: Image.Image, mask: Image.Image, *, inplace: bool = False,
) -> Image.Image:
    """Multiply alpha by the aperture. Only opt into reuse for detached pixels."""
    if pixels.size != mask.size or mask.mode != "L":
        raise ValueError("An aperture must match the prepared image dimensions.")
    # The radial mask reaches its maximum at a pixel adjacent to the center.
    if not mask.getpixel((mask.width // 2, mask.height // 2)):
        raise InvisibleApertureError(
            f"The aperture hides the entire image at {mask.width} × {mask.height} px. "
            "Widen the aperture or increase the image size."
        )
    if "A" in pixels.getbands():
        original = pixels.getchannel("A")
        combined = Image.new("L", mask.size)
        combined.paste(original, None, mask)
        mask = combined
        if mask.getbbox() is None and original.getbbox() is not None:
            raise InvisibleApertureError(
                "The aperture hides all visible content in this transparent image. "
                "Widen the aperture or check the image alignment."
            )
    # Keep Pillow's conversion for keyed transparency and other color modes.
    reuse = inplace and pixels.mode in ("RGB", "RGBA") and "transparency" not in pixels.info
    result = pixels if reuse else pixels.convert("RGBA")
    result.putalpha(mask)
    return result
