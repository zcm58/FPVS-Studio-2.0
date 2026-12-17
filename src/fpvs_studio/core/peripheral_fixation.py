"""Frame-independent cue allocation and shared pixel geometry for peripheral fixation."""

from __future__ import annotations

import random

from fpvs_studio.core.models import FixationCue, FixationRegion, PeripheralFixation


def schedule_cues(
    task: PeripheralFixation, changes: int, *, seed: int,
) -> list[FixationCue]:
    """Use a distinct stream so timing, counts, images and triggers stay unchanged."""
    if task.layout == "border":
        return [task.cue_for("border") for _ in range(changes)]
    rng = random.Random(f"peripheral-fixation-v1:{seed}")
    if task.rule == "any":
        # Sample all three patterns as evenly as possible, including short runs.
        patterns: list[FixationRegion] = [*task.sides, "both"]
        rng.shuffle(patterns)
        regions = [patterns[i % 3] for i in range(changes)]
    else:
        targets = task.target_count(changes)
        singles = targets if task.rule == "single" else changes - targets
        sides = list(task.sides)
        rng.shuffle(sides)
        regions = [sides[i % 2] for i in range(singles)]
        regions.extend(["both"] * (changes - singles))
    rng.shuffle(regions)
    return [task.cue_for(region) for region in regions]


def fixation_rectangles(
    task: PeripheralFixation, width: int, height: int,
) -> list[tuple[FixationRegion, int, int, int, int]]:
    """Return non-overlapping x, y, width, height in pixels from the top left."""
    t = task.thickness_px
    if ((task.layout != "horizontal_bars" and width <= 2 * t)
            or (task.layout != "vertical_bars" and height <= 2 * t)):
        raise ValueError("Reduce fixation thickness to leave space between opposite edges.")
    if task.layout == "vertical_bars":
        return [("left", 0, 0, t, height), ("right", width - t, 0, t, height)]
    if task.layout == "horizontal_bars":
        return [("top", 0, 0, width, t), ("bottom", 0, height - t, width, t)]
    return [
        ("border", 0, 0, width, t), ("border", 0, height - t, width, t),
        ("border", 0, t, t, height - 2 * t), ("border", width - t, t, t, height - 2 * t),
    ]
