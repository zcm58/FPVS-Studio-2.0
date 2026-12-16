"""Typed authoring recipes and deterministic trial planning for special conditions."""

from __future__ import annotations

import random
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator


class ExplicitDetection(BaseModel):
    """One question after each short image stream. Image positions are one-based."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    kind: Literal["explicit_detection"] = "explicit_detection"
    trials: StrictInt = Field(default=40, ge=1, le=1000)
    images_per_trial: StrictInt = Field(default=9, ge=1, le=99)
    oddball_position: StrictInt = Field(default=5, ge=1, le=99)
    target_trials: StrictInt = Field(default=20, ge=0, le=1000)
    trial_seed: StrictInt = Field(default=0, ge=0, lt=2**31)
    question: str = Field(default="Did you see fear?", min_length=1, max_length=500)
    trial_order_mode: Literal["fixed", "new", "manual"] = "fixed"
    manual_targets: tuple[StrictInt, ...] | None = None
    # An earlier shuffled draft followed the session's image seed policy.
    image_order: Literal["fixed", "new", "sequential"] | None = "fixed"
    show_fixation: StrictBool = False
    keyboard: StrictBool = True
    mouse: StrictBool = True
    gamepad: StrictBool = False

    @model_validator(mode="before")
    @classmethod
    def read_earlier_draft(cls, value: Any) -> Any:
        """Preserve the earlier shuffle switches and exact whole percentages."""

        if not isinstance(value, dict):
            return value
        data = dict(value)
        for old, field, enabled, disabled in (
            ("shuffle_trials", "trial_order_mode", "fixed", "manual"),
            ("shuffle_images", "image_order", None, "sequential"),
        ):
            if old in data:
                if field in data or type(data[old]) is not bool:
                    raise ValueError(f"Invalid or conflicting {old} setting.")
                data[field] = enabled if data.pop(old) else disabled
        if "oddball_percent" not in data:
            return data
        if "target_trials" in data:
            raise ValueError("A trial design cannot specify both a count and a percentage.")
        total = value.get("trials", 40)
        percent = value["oddball_percent"]
        if type(total) is not int or type(percent) is not int or not 0 <= percent <= 100:
            raise ValueError("Invalid trial count or oddball percentage in the saved design.")
        count, remainder = divmod(total * percent, 100)
        if remainder:
            raise ValueError("The saved oddball percentage gives a partial trial.")
        del data["oddball_percent"]
        data["target_trials"] = count
        return data

    @model_validator(mode="after")
    def check_design(self) -> ExplicitDetection:
        if self.oddball_position > self.images_per_trial:
            raise ValueError("The oddball position must fit within the trial.")
        if self.target_trials > self.trials:
            raise ValueError("Trials with an oddball cannot exceed the total number of trials.")
        if self.manual_targets is not None:
            if (self.trial_order_mode != "manual" or len(self.manual_targets) != self.target_trials
                    or len(set(self.manual_targets)) != self.target_trials
                    or any(not 1 <= index <= self.trials for index in self.manual_targets)):
                raise ValueError("Select the requested number of distinct trials with an oddball.")
        if not (self.keyboard or self.mouse or self.gamepad):
            raise ValueError("Choose at least one way to answer.")
        return self

    @property
    def image_count(self) -> int:
        return self.trials * self.images_per_trial

    def trial_order(self, seed: int | None = None) -> tuple[bool, ...]:
        """Distribute exactly the chosen number, then optionally shuffle the flags."""

        if self.manual_targets is not None:
            targets = set(self.manual_targets)
            return tuple(i in targets for i in range(1, self.trials + 1))
        count = self.target_trials
        flags = [
            (index + 1) * count // self.trials != index * count // self.trials
            for index in range(self.trials)
        ]
        if self.trial_order_mode != "manual":
            seed = self.trial_seed if seed is None else seed
            random.Random(f"detection:trials:{seed}").shuffle(flags)
        return tuple(flags)

    def is_oddball(self, position: int, *, target_present: bool) -> bool:
        return target_present and position == self.oddball_position


def fit_manual_targets(
    targets: tuple[int, ...], trials: int, count: int,
) -> tuple[int, ...]:
    """Keep existing positions first. Fill new targets from the end of the trial list."""

    kept = {index for index in targets if index <= trials}
    if len(kept) < count:
        for index in range(trials, 0, -1):
            kept.add(index)
            if len(kept) == count:
                break
    return tuple(sorted(kept)[:count])


@dataclass(frozen=True)
class DetectionTrial:
    number: int
    oddball_position: int | None
    images: tuple[str, ...]
    question: str


def _deck(pool: Sequence[str], *, seed: str, shuffle: bool) -> Iterator[str]:
    """Use each available item once per pass. Avoid repeats across shuffled passes."""

    rng = random.Random(seed)
    cards = list(pool)
    previous = None
    while cards:
        if shuffle:
            rng.shuffle(cards)
            if len(cards) > 1 and cards[0] == previous:
                swap = rng.randrange(1, len(cards))
                cards[swap], cards[0] = cards[0], cards[swap]
        yield from cards
        previous = cards[-1]


def detection_trials(
    recipe: ExplicitDetection, base: Sequence[str], oddball: Sequence[str], *,
    image_seed: int, trial_seed: int | None = None,
) -> Iterator[DetectionTrial]:
    """Build a schedule from stable pool IDs, without reading or decoding media."""

    if recipe.image_count > recipe.target_trials and not base:
        raise ValueError("Choose base images for these trials.")
    if recipe.target_trials and not oddball:
        raise ValueError("Choose oddball images for these trials.")
    shuffle = recipe.image_order != "sequential"
    bases = _deck(base, seed=f"detection:base:{image_seed}", shuffle=shuffle)
    targets = _deck(oddball, seed=f"detection:target:{image_seed}", shuffle=shuffle)
    for number, present in enumerate(recipe.trial_order(trial_seed), start=1):
        position = recipe.oddball_position if present else None
        images = tuple(
            next(targets) if recipe.is_oddball(index, target_present=present) else next(bases)
            for index in range(1, recipe.images_per_trial + 1)
        )
        yield DetectionTrial(number, position, images, recipe.question)
