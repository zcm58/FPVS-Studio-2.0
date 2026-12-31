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
    if isinstance(background, GaussianNoise):
        pixels = np.empty((height, width), dtype=np.uint8)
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
            np.rint(samples, out=samples)
            np.clip(samples, 0, 255, out=samples)
            if grain == 1:
                strip[:] = samples
            else:
                # Broadcast complete grains directly into the output. Only
                # the last grain can end partway through its vertical repeat.
                values = samples.astype(np.uint8).repeat(grain, axis=1)[:, :width]
                count = len(strip) // grain
                strip[:count * grain].reshape(count, grain, width)[:] = values[:count, None, :]
                if len(strip) % grain:
                    strip[count * grain:] = values[-1]
    else:
        sigma = min(size) * background.sigma_percent / 100
        # Opposite pixel centers share the same gain on each axis.
        columns, lines = (width + 1) // 2, (height + 1) // 2
        x = (np.arange(columns) - (width - 1) / 2) / sigma
        y = (np.arange(lines) - (height - 1) / 2) / sigma
        horizontal = 255 * np.exp(-0.5 * x**2)
        vertical = np.exp(-0.5 * y**2)
        # Paste strips into the final RGB buffer without a full grayscale copy.
        result = Image.new("RGB", size, None)
        rows = max(1, 65536 // columns)
        for top in range(0, lines, rows):
            block = vertical[top:top + rows, None] * horizontal
            np.rint(block, out=block)
            strip = np.empty((len(block), width), dtype=np.uint8)
            strip[:, :columns] = block
            strip[:, columns:] = strip[:, :width // 2][:, ::-1]
            band = Image.fromarray(strip)
            result.paste(band, (0, top))
            result.paste(
                band.transpose(Image.Transpose.FLIP_TOP_BOTTOM), (0, height - top - len(block)),
            )
        return result
    # RGB avoids the float luminance path and retains 8-bit black and white.
    return Image.fromarray(pixels).convert("RGB")
