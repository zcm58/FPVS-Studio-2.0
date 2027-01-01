"""Derived-control image generation for preprocessing manifests. It materializes
deterministic rot180 and phase-scrambled PNG variants that preprocessing records before
core compilation consumes manifest paths. This module owns offline asset transforms
only; it must not take on runtime presentation or scheduling concerns."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from fpvs_studio.core.paths import filesystem_path
from fpvs_studio.preprocessing.image_depth import GRAY16_CONVERSION, grayscale16_to_8


def generate_rot180_png(source_path: Path, destination_path: Path) -> None:
    """Generate a 180-degree orientation-inverted PNG derivative."""

    source_path = filesystem_path(source_path)
    destination_path = filesystem_path(destination_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source_path, formats=("JPEG", "PNG")) as image:
        image.transpose(Image.Transpose.ROTATE_180).save(destination_path, format="PNG")


def generate_phase_scrambled_png(
    source_path: Path, destination_path: Path, *, seed: int, legacy_gray16: bool = False,
) -> str | None:
    """Generate a deterministic Fourier phase-scrambled PNG derivative."""

    source_path = filesystem_path(source_path)
    destination_path = filesystem_path(destination_path)
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)

    with Image.open(source_path, formats=("JPEG", "PNG")) as image:
        scale = image.mode.startswith("I;16") and not legacy_gray16
        pixels = grayscale16_to_8(image) if scale else image
        image_array = np.asarray(pixels.convert("RGB"))

    # Keep the source and finished planes as bytes. Draw in the original RGB order.
    scrambled_array = np.empty_like(image_array)
    for index in range(image_array.shape[2]):
        scrambled_array[:, :, index] = _phase_scramble_channel(image_array[:, :, index], rng)
    Image.fromarray(scrambled_array).save(destination_path, format="PNG")
    return GRAY16_CONVERSION if scale else None


def _phase_scramble_channel(channel: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Preserve the amplitude spectrum while replacing phase deterministically."""

    amplitude = np.abs(np.fft.fft2(channel.astype(np.float64)))
    # Match fft2's last-axis-first order. Promote the original real draw once
    # and release each full image plane before starting the next transform.
    phase = rng.standard_normal(channel.shape).astype(np.complex128)
    phase = np.fft.fft(phase, axis=-1)
    phase = np.fft.fft(phase, axis=-2)
    np.multiply(1j, np.angle(phase), out=phase)
    np.exp(phase, out=phase)
    np.multiply(amplitude, phase, out=phase)
    phase = np.fft.ifft(phase, axis=-1)
    phase = np.fft.ifft(phase, axis=-2)
    spatial = phase.real
    # The spectrum no longer needs its magnitudes. Reuse the dense real
    # buffer for normalization, keeping each original rounding step.
    scrambled: np.ndarray = np.subtract(spatial, spatial.min(), out=amplitude)
    max_value = scrambled.max()
    if max_value > 0:
        scrambled /= max_value
    scrambled *= 255.0
    np.rint(scrambled, out=scrambled)
    return scrambled.astype(np.uint8)
