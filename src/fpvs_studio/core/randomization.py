"""Configured/resolved seed snapshots and stable independent schedule namespaces."""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final, Literal

from fpvs_studio.core.compiler_support import CompileError
from fpvs_studio.core.models import (
    Condition,
    ProjectFile,
    RandomizationModes,
    RandomizationSeeds,
    SessionSettings,
)
from fpvs_studio.core.session_ordering import has_ordinary_conditions, uses_pooled_condition_order

if TYPE_CHECKING:
    from fpvs_studio.core.run_spec import RunRandomizationSpec

RANDOMIZATION_ALGORITHM_VERSION: Final = 1


def supports_independent_randomization(
    project: ProjectFile, conditions: Sequence[Condition] | None = None,
) -> bool:
    """Keep native AB and specialized masking controls on their existing contracts."""

    return uses_pooled_condition_order(project, conditions)


def effective_randomization_mode(project: ProjectFile) -> Literal["fixed", "new"]:
    """Legacy absence means fresh launch resolution, without rewriting the source."""

    return project.settings.session.randomization_mode or "new"


def effective_randomization_modes(project: ProjectFile) -> RandomizationModes:
    """Expand historical overall choices without mutating authored state."""

    mode = effective_randomization_mode(project)
    return project.settings.session.randomization_modes or RandomizationModes(
        condition_order=mode, stimulus=mode, fixation=mode,
    )


def needs_detection_draw(project: ProjectFile) -> bool:
    """A fresh detection order may be requested even when ordinary images are fixed."""

    return any(
        recipe is not None and (recipe.image_order == "new" or recipe.trial_order_mode == "new")
        for recipe in (condition.special_condition for condition in project.conditions)
    )


def participant_randomization_seeds(
    project: ProjectFile, fresh: RandomizationSeeds,
) -> RandomizationSeeds:
    """Keep configured roots for repeatable domains and refresh only the others."""

    configured = configured_randomization_seeds(project)
    modes = effective_randomization_modes(project)
    return RandomizationSeeds(
        condition_order_seed=(fresh.condition_order_seed if modes.condition_order == "new"
                              else configured.condition_order_seed),
        stimulus_seed=(fresh if modes.stimulus == "new" else configured).stimulus_seed,
        fixation_seed=(fresh if modes.fixation == "new" else configured).fixation_seed,
        detection_seed=(fresh.stimulus_seed if modes.stimulus != "new"
                        and needs_detection_draw(project) else None),
    )


def derive_schedule_seed(
    seed: int, *, domain: str, condition_id: str, presentation_index: int,
) -> int:
    """Hash stable scientific identities; never use Python hash or execution IDs."""

    if type(seed) is not int or seed < 0:
        raise ValueError("Schedule seed must be a nonnegative integer.")
    if type(presentation_index) is not int or presentation_index < 1:
        raise ValueError("Presentation index must be a positive integer.")
    encoded = json.dumps(
        ["fpvs-independent-randomization", RANDOMIZATION_ALGORITHM_VERSION,
         domain, seed, condition_id, presentation_index], separators=(",", ":"),
    ).encode("utf-8")
    return int.from_bytes(hashlib.sha256(encoded).digest()[:8], "big") % (2**31)


def configured_randomization_seeds(project: ProjectFile) -> RandomizationSeeds:
    """Read explicit seeds or derive a deterministic bridge from the old shared seed."""

    session = SessionSettings.model_validate(project.settings.session.model_dump())
    if not 0 <= session.session_seed < 2**31:
        raise ValueError(
            "Edit the condition-order seed to an integer from 0 to 2147483647 "
            "before using independent randomization."
        )
    return RandomizationSeeds(
        condition_order_seed=session.session_seed,
        stimulus_seed=(session.stimulus_seed if session.stimulus_seed is not None else
                       derive_schedule_seed(session.session_seed, domain="legacy-stimulus-root",
                                            condition_id="", presentation_index=1)),
        fixation_seed=(session.fixation_seed if session.fixation_seed is not None else
                       derive_schedule_seed(session.session_seed, domain="legacy-fixation-root",
                                            condition_id="", presentation_index=1)),
    )


def generate_randomization_seeds() -> RandomizationSeeds:
    """Resolve fresh entropy once in authoring/launch coordination, never in compilation."""

    entropy = random.SystemRandom()
    return RandomizationSeeds(
        condition_order_seed=entropy.randrange(2**31),
        stimulus_seed=entropy.randrange(2**31), fixation_seed=entropy.randrange(2**31),
    )


def resolve_randomization_seeds(
    project: ProjectFile, *, resolved_seeds: RandomizationSeeds | None,
    condition_order_seed: int | None = None,
) -> RandomizationSeeds:
    """Validate one snapshot, rejecting stale overrides of configured fixed seeds."""

    configured = configured_randomization_seeds(project)
    resolved = (RandomizationSeeds.model_validate(resolved_seeds.model_dump())
                if resolved_seeds is not None else configured)
    if condition_order_seed is not None:
        if resolved_seeds is not None and condition_order_seed != resolved.condition_order_seed:
            raise CompileError("Condition-order seed disagrees with the resolved seed snapshot.")
        resolved = RandomizationSeeds.model_validate({
            **resolved.model_dump(), "condition_order_seed": condition_order_seed,
        })
    modes = effective_randomization_modes(project)
    if resolved.detection_seed is not None and (
        modes.stimulus == "new" or not needs_detection_draw(project)
    ):
        raise CompileError("Unexpected independent detection seed.")
    for domain, field in (("condition_order", "condition_order_seed"),
                          ("stimulus", "stimulus_seed"), ("fixation", "fixation_seed")):
        if (getattr(modes, domain) != "new"
                and getattr(resolved, field) != getattr(configured, field)):
            raise CompileError("Fixed randomization must use the configured seed for each domain.")
    return resolved


def run_randomization_spec(
    project: ProjectFile, seeds: RandomizationSeeds, *, condition_id: str,
    presentation_index: int,
) -> RunRandomizationSpec:
    """Resolve stimulus, count and onset namespaces for one chronological occurrence."""

    from fpvs_studio.core.run_spec import RunRandomizationSpec

    return RunRandomizationSpec(
        mode=effective_randomization_mode(project), seeds=seeds,
        modes=project.settings.session.randomization_modes,
        condition_presentation_index=presentation_index,
        stimulus_order_seed=derive_schedule_seed(
            seeds.stimulus_seed, domain="stimulus-order", condition_id=condition_id,
            presentation_index=presentation_index,
        ),
        fixation_count_seed=derive_schedule_seed(
            seeds.fixation_seed, domain="fixation-count", condition_id=condition_id,
            presentation_index=presentation_index,
        ),
        fixation_onset_seed=derive_schedule_seed(
            seeds.fixation_seed, domain="fixation-onset", condition_id=condition_id,
            presentation_index=presentation_index,
        ),
    )


def detection_order_seeds(
    project: ProjectFile, condition: Condition, provenance: RunRandomizationSpec | None,
    run_seed: int,
) -> tuple[int, int]:
    """Use the normal stimulus namespace and an independent trial permutation."""

    recipe = condition.special_condition
    assert recipe is not None
    index = provenance.condition_presentation_index if provenance else 1
    fresh_seed = run_seed
    if provenance is not None and provenance.seeds.detection_seed is not None:
        fresh_seed = derive_schedule_seed(
            provenance.seeds.detection_seed, domain="stimulus-order",
            condition_id=condition.condition_id, presentation_index=index,
        )
    image_seed = run_seed
    if recipe.image_order == "fixed":
        image_seed = derive_schedule_seed(
            configured_randomization_seeds(project).stimulus_seed, domain="stimulus-order",
            condition_id=condition.condition_id, presentation_index=index,
        )
    elif recipe.image_order == "new":
        image_seed = fresh_seed
    trial_seed = recipe.trial_seed
    if recipe.trial_order_mode == "new":
        trial_seed = derive_schedule_seed(
            fresh_seed, domain="detection-trials", condition_id=condition.condition_id,
            presentation_index=index,
        )
    return image_seed, trial_seed


def randomization_protocol_identity(project: ProjectFile) -> dict[str, object] | None:
    """Include fixed authored seeds; fresh seed values are execution provenance only."""

    if not has_ordinary_conditions(project):
        return None
    mode = effective_randomization_mode(project)
    identity: dict[str, object] = {
        "mode": mode, "algorithm_version": RANDOMIZATION_ALGORITHM_VERSION,
    }
    modes = effective_randomization_modes(project)
    if mode == "fixed" and modes.stimulus == "fixed":
        identity["seeds"] = configured_randomization_seeds(project).model_dump()
    elif modes.stimulus == "sequential" or "fixed" in modes.model_dump().values():
        identity["modes"] = modes.model_dump()
        seeds = configured_randomization_seeds(project)
        identity["seeds"] = {
            field: getattr(seeds, field)
            for domain, field in (("condition_order", "condition_order_seed"),
                                  ("stimulus", "stimulus_seed"), ("fixation", "fixation_seed"))
            if getattr(modes, domain) == "fixed"
        }
    if modes.stimulus != "fixed" and any(
        c.special_condition is not None and c.special_condition.image_order == "fixed"
        for c in project.conditions
    ):
        seeds = configured_randomization_seeds(project)
        identity["detection_fixed_image_seed"] = seeds.stimulus_seed
    return identity
