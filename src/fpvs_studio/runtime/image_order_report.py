"""Arrange recorded image positions for side-by-side inspection in a spreadsheet."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cached_property, lru_cache


@dataclass(frozen=True)
class ImageOrder:
    visit: str
    condition_id: str
    condition: str
    repeat: int
    run_id: str
    position: int
    engine: str
    mode: str
    playback: str
    complete: int
    partial: int
    images: tuple[str, ...]

    @property
    def shown(self) -> int:
        """Only positions reached by the software frame prefix may be shown."""
        return self.complete + int(self.partial > 0)

    @cached_property
    def digest(self) -> str:
        # Preserve exact role and relative path identity for earlier project reports.
        return hashlib.sha256("\0".join(self.images).encode("utf-8")).hexdigest()


def image_order_table(
    orders: Iterable[ImageOrder],
) -> tuple[list[str], Iterator[list[object]]]:
    """Compare like presentations even when a launch selected or shuffled conditions."""
    groups: dict[tuple[str, int], tuple[list[ImageOrder], list[ImageOrder]]] = {}
    for order in orders:
        runs, interrupted = groups.setdefault((order.condition_id, order.repeat), ([], []))
        (runs if order.playback == "COMPLETE" else interrupted).append(order)

    repeats = any(repeat > 1 for _, repeat in groups)
    run_count = max(1, max(len(runs) for runs, _ in groups.values()))
    interrupted_count = max(len(stopped) for _, stopped in groups.values())
    header = ["Condition"]
    if repeats:
        header.append("Repeat")
    header.extend(["Position", "Type", "Reference"])
    header.extend(f"Run {i}" for i in range(2, run_count + 1))
    header.extend(f"Incomplete {i + 1}" for i in range(interrupted_count))

    @lru_cache(maxsize=4096)
    def label(image: str) -> tuple[str, str]:
        role, _, path = image.partition(" | ")
        return role.capitalize(), path.replace("\\", "/").rsplit("/", 1)[-1]

    def cell(order: ImageOrder, i: int, reference: str | None, role: str) -> object:
        if i >= order.shown:
            if order.playback == "COMPLETE":
                return "! Missing" if reference else ""
            if i == 0:
                return "No result" if order.playback == "NO RESULT" else "Stopped"
            return ""
        image = order.images[i]
        return display(image, reference, role, bool(order.partial and i == order.complete))

    @lru_cache(maxsize=4096)
    def display(image: str, reference: str | None, role: str, partial: bool) -> str:
        if image == reference and not partial:
            return label(image)[1]
        kind, name = label(image)
        if reference is not None and image != reference:
            if reference and (kind, name) == label(reference):
                name += " (different folder)"
            name = "! " + name
        if kind != role:
            name += f" ({kind})"
        if partial:
            name += " (partial)"
        return name

    def rows() -> Iterator[list[object]]:
        for runs, stopped in groups.values():
            group = runs + stopped
            first = group[0]
            prefix: list[object] = [first.condition]
            if repeats:
                prefix.append(first.repeat)
            longest = max(group, key=lambda order: order.shown)
            # The usual repeatable order matches once for the entire sequence.
            comparisons = [None if run.images == first.images else run for run in runs]
            matching = all(run is None for run in comparisons)
            for i in range(max(1, longest.shown)):
                reference = first.images[i] if runs and i < first.shown else ""
                image = reference or (longest.images[i] if longest.shown else "")
                role, name = label(image) if image else ("", "")
                if not reference:
                    name = ""
                row = [*prefix, i + 1 if image else "", role]
                if matching:
                    row.extend([name] * len(runs))
                else:
                    row.extend(
                        name if run is None else cell(run, i, reference, role)
                        for run in comparisons
                    )
                if len(runs) < run_count:
                    row.extend([""] * (run_count - len(runs)))
                if interrupted_count:
                    ref = reference if runs else None
                    row.extend(cell(run, i, ref, role) for run in stopped)
                    row.extend([""] * (interrupted_count - len(stopped)))
                yield row

    return header, rows()
