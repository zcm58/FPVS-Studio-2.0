"""Spatial contrast masks shared by the Setup preview and image preload."""

from __future__ import annotations

import numpy as np
from PIL import Image

from fpvs_studio.core.models import ImageAperture, SoftEdgeAperture


def aperture_mask(value: ImageAperture, size: tuple[int, int]) -> Image.Image:
    """Return an 8-bit circular opacity mask sampled at final pixel centers."""
    width, height = size
    if min(size) < 1 or (Image.MAX_IMAGE_PIXELS and width * height > Image.MAX_IMAGE_PIXELS):
        raise ValueError("Invalid aperture dimensions. Check image geometry.")
    scale = min(size) / 100.0
    inner = value.inner_radius_percent * scale if isinstance(value, SoftEdgeAperture) else 0.0
    sigma = value.sigma_percent * scale
    x = np.arange(width, dtype=np.float64) - (width - 1) / 2.0
    alpha = np.empty((height, width), dtype=np.uint8)
    # Bound the floating-point workspace even on large displays.
    rows = max(1, 65536 // width)
    for start in range(0, height, rows):
        stop = min(height, start + rows)
        y = np.arange(start, stop, dtype=np.float64) - (height - 1) / 2.0
        radius = np.hypot(x, y[:, None])
        radius -= inner
        np.maximum(radius, 0, out=radius)
        radius /= sigma
        np.square(radius, out=radius)
        radius *= -0.5
        np.exp(radius, out=radius)
        radius *= 255
        alpha[start:stop] = np.rint(radius)
    return Image.fromarray(alpha)


def apply_aperture(pixels: Image.Image, mask: Image.Image) -> Image.Image:
    """Preserve image samples and multiply existing alpha by the aperture."""
    if pixels.size != mask.size or mask.mode != "L":
        raise ValueError("An aperture must match the prepared image dimensions.")
    result = pixels.convert("RGBA")
    if "A" in pixels.getbands():
        mask = Image.composite(pixels.getchannel("A"), Image.new("L", mask.size), mask)
    result.putalpha(mask)
    return result
