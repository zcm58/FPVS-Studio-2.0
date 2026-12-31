"""Convert unsigned 16-bit grayscale sources to the display's 8-bit channel range."""

from __future__ import annotations

import numpy as np
from PIL import Image

GRAY16_CONVERSION = "gray16-to-8-v1"


def grayscale16_to_8(image: Image.Image) -> Image.Image:
    """Scale the fixed file range, never the extrema of an individual stimulus."""
    width, height = image.size
    key = image.info.get("transparency")
    # Pillow exports a copy to NumPy. Bound both that copy and the widened
    # arithmetic to a strip, even for a full-resolution stimulus.
    rows = min(height, max(1, 65536 // width))
    levels = np.empty((rows, width), dtype=np.uint32)
    gray = np.empty((height, width), dtype=np.uint8)
    opaque = np.empty(gray.shape, dtype=bool) if key is not None else None
    for top in range(0, height, rows):
        bottom = min(top + rows, height)
        strip = image if rows == height else image.crop((0, top, width, bottom))
        samples = np.asarray(strip)
        block = levels[:bottom - top]
        # Widen before adding so the brightest shades cannot wrap.
        np.add(samples, 128, dtype=np.uint32, out=block)
        block //= 257
        gray[top:bottom] = block
        if opaque is not None and key is not None:
            # Only the original shade matches, not its quantized neighbors.
            np.not_equal(samples, key, out=opaque[top:bottom])
    pixels = Image.fromarray(gray)
    if opaque is not None:
        pixels = pixels.convert("RGBA")
        pixels.putalpha(Image.fromarray(opaque))
    return pixels
