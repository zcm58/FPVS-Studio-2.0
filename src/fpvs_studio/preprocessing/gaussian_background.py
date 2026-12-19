"""Deterministic, screen-sized background textures for previews and preparation."""

from __future__ import annotations

import numpy as np
from PIL import Image

from fpvs_studio.core.models import GaussianGradient, GaussianNoise


def background_image(
    background: GaussianNoise | GaussianGradient, size: tuple[int, int],
) -> Image.Image:
    """Rasterize at pixel centers, bounding temporary work to horizontal strips."""
    width, height = size
    if min(size) < 1 or max(size) > 16384 or width * height > 33_554_432:
        raise ValueError("Gaussian backgrounds support up to 33,554,432 display pixels.")
    pixels = np.empty((height, width), dtype=np.uint8)
    if isinstance(background, GaussianNoise):
        grain = background.grain_px
        columns = (width + grain - 1) // grain
        rng = np.random.Generator(np.random.PCG64(background.seed))
        rows = max(1, 128 // grain)
        for top in range(0, height, rows * grain):
            strip = pixels[top:top + rows * grain]
            samples = rng.normal(
                background.mean, background.standard_deviation,
                size=((len(strip) + grain - 1) // grain, columns),
            )
            values = np.clip(np.rint(samples), 0, 255).astype(np.uint8)
            if grain > 1:
                values = values.repeat(grain, axis=1).repeat(grain, axis=0)
            strip[:] = values[:len(strip), :width]
    else:
        sigma = min(size) * background.sigma_percent / 100
        x = (np.arange(width) - (width - 1) / 2) / sigma
        y = (np.arange(height) - (height - 1) / 2) / sigma
        horizontal = 255 * np.exp(-0.5 * x**2)
        vertical = np.exp(-0.5 * y**2)
        for top in range(0, height, 128):
            pixels[top:top + 128] = np.rint(vertical[top:top + 128, None] * horizontal)
    # RGB avoids the float luminance path and retains 8-bit black and white.
    return Image.fromarray(pixels).convert("RGB")
