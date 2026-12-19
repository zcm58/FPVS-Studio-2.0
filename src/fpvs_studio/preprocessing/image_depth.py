"""Convert unsigned 16-bit grayscale sources to the display's 8-bit channel range."""

from __future__ import annotations

import numpy as np
from PIL import Image

GRAY16_CONVERSION = "gray16-to-8-v1"


def grayscale16_to_8(image: Image.Image) -> Image.Image:
    """Scale the fixed file range, never the extrema of an individual stimulus."""
    samples = np.asarray(image)
    # Pillow's convert("L") clips to 255. Round to the nearest of 256 gray
    # levels instead. Widen before adding so the brightest shades cannot wrap.
    levels = np.add(samples, 128, dtype=np.uint32)
    levels //= 257
    pixels = Image.fromarray(levels.astype(np.uint8))
    key = image.info.get("transparency")
    if key is not None:
        # A PNG transparency key identifies one original shade. Building the
        # mask after quantization would also hide its opaque neighbors.
        pixels = pixels.convert("RGBA")
        pixels.putalpha(Image.fromarray(samples != key))
    return pixels
