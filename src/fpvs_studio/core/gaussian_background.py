"""Compute uniform image-cycle levels independently of all experiment RNGs."""

from __future__ import annotations

import random

from fpvs_studio.core.models import GaussianBackground, GaussianGray


def gray_schedule(background: GaussianBackground | None, count: int) -> tuple[int, ...]:
    """Freeze one clipped 8-bit sample per onset, including repeat images."""
    if not isinstance(background, GaussianGray):
        return ()
    rng = random.Random(background.seed)
    return tuple(
        min(255, max(0, round(rng.gauss(background.mean, background.standard_deviation))))
        for _ in range(count)
    )
