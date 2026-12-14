"""Optional slow checks of the probe's own drawing buffer. Exclude from timing runs."""

from __future__ import annotations

from contextlib import contextmanager


@contextmanager
def check_frames(window, size):
    """Check the content prepared for each swap, independently of Windows capture."""
    import numpy as np

    flip = window.flip
    rect = (size[0] // 2 - 96, size[1] // 2 - 96, 192, 192)
    counts = []
    background = np.array([48, 60, 70], dtype=np.int16)

    def inspect_flip(*args, **kwargs):
        rgb = window._getPixels(rect=rect, buffer="back", includeAlpha=False)
        different = np.any(np.abs(rgb - background) > 1, axis=2)
        counts.append(int(np.count_nonzero(different)))
        return flip(*args, **kwargs)

    window.flip = inspect_flip
    try:
        yield counts
    finally:
        window.flip = flip


def validate_counts(counts):
    """This fixed fixture has 120 blanks, 120 crosses, 100 shapes and a terminal cross."""
    if len(counts) != 341:
        raise RuntimeError(f"Unexpected number of swaps in frame check: {len(counts)}")
    blank, cross, stream = counts[:120], counts[120:240], counts[240:340]
    if any(blank) or not 0 < cross[0] < 1000 or set(cross) != {counts[-1]} or min(stream) < 1000:
        raise RuntimeError(
            f"Unexpected pixel counts: blank={set(blank)}, fixation={set(cross)}, "
            f"shapes={set(stream)}, terminal={counts[-1]}"
        )
    return dict(
        draws=len(counts), fixation_pixels=cross[0], shape_pixels=[min(stream), max(stream)]
    )
