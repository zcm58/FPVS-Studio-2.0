"""Resolve condition timing and propose atomic frequency/duration edits."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import floor, isclose, isfinite
from typing import Literal

from fpvs_studio.core.enums import ExperimentCategory
from fpvs_studio.core.frame_validation import FRAME_TOLERANCE, frames_per_stimulus
from fpvs_studio.core.masking import (
    condition_masking,
    masking_frame_counts,
    validate_masking_catch_trials,
)
from fpvs_studio.core.models import Condition, ProjectFile, ProtocolSettings, RandomizationSeeds


@dataclass(frozen=True)
class ConditionStreamTiming:
    """Resolved stream timing, excluding lead-in and participant tasks."""

    total_oddball_cycles: int
    total_stimuli: int
    frames_per_stimulus: int
    total_frames: int
    duration_seconds: float


class ConditionDurationError(ValueError):
    """An authored duration cannot fit complete oddball cycles on this display."""

    def __init__(
        self, condition: Condition, *, requested_seconds: float,
        cycle_frames: int, refresh_hz: float,
    ) -> None:
        self.condition_id = condition.condition_id
        self.requested_seconds = requested_seconds
        lower = max(1, floor(requested_seconds * refresh_hz / cycle_frames))
        self.valid_durations = tuple(
            count * cycle_frames / refresh_hz for count in (lower, lower + 1)
        )
        durations = " or ".join(f"{value:.12g}" for value in self.valid_durations)
        super().__init__(
            f"{condition.name}: {requested_seconds:.12g} seconds does not fit complete oddball "
            f"cycles on the {refresh_hz:g} Hz display. Valid durations: {durations} seconds."
        )


def effective_condition_base_hz(project: ProjectFile, condition: Condition) -> float:
    """Return an explicit condition frequency or its inherited project frequency."""

    return condition.base_hz if condition.base_hz is not None else project.settings.protocol.base_hz


def resolve_condition_stream_timing(
    project: ProjectFile, condition: Condition, refresh_hz: float,
) -> ConditionStreamTiming:
    """Resolve requested seconds or unchanged legacy continuous cycle counts.

    A one-millionth-frame tolerance accommodates floating arithmetic and copying
    valid durations displayed to nine decimal places. It cannot admit a neighboring
    frame or a partial oddball cycle.
    """

    rate = effective_condition_base_hz(project, condition)
    cadence = project.settings.protocol.oddball_every_n
    frame_count = frames_per_stimulus(refresh_hz, rate)
    recipe = condition.special_condition
    if recipe is not None:
        frames = recipe.image_count * frame_count
        return ConditionStreamTiming(
            total_oddball_cycles=recipe.target_trials, total_stimuli=recipe.image_count,
            frames_per_stimulus=frame_count, total_frames=frames,
            duration_seconds=frames / refresh_hz,
        )
    cycle_frames = cadence * frame_count
    if condition.stream_duration_seconds is None:
        cycles = condition.sequence_count * condition.oddball_cycle_repeats_per_sequence
    else:
        requested_frames = condition.stream_duration_seconds * refresh_hz
        if not isfinite(requested_frames):
            raise ValueError(
                f"{condition.name}: stream duration is too large for this display rate."
            )
        count = exact_cycle_count(condition.stream_duration_seconds, refresh_hz, cycle_frames)
        if count is None:
            raise ConditionDurationError(
                condition, requested_seconds=condition.stream_duration_seconds,
                cycle_frames=cycle_frames, refresh_hz=refresh_hz,
            )
        cycles = count
    total_frames = cycles * cycle_frames
    return ConditionStreamTiming(
        total_oddball_cycles=cycles, total_stimuli=cycles * cadence,
        frames_per_stimulus=frame_count, total_frames=total_frames,
        duration_seconds=total_frames / refresh_hz,
    )


def cycle_based_project(project: ProjectFile) -> ProjectFile:
    """Convert exactly resolvable authoring durations without touching the saved revision."""

    refresh = project.settings.display.preferred_refresh_hz
    defaults = project.settings.condition_defaults
    if refresh is None or project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
        return project
    if defaults.stream_duration_seconds is None and all(
        c.stream_duration_seconds is None for c in project.conditions
    ):
        return project
    draft = project.model_copy(deep=True)
    for condition in draft.conditions:
        if condition.stream_duration_seconds is None or condition.attentional_blink is not None:
            continue
        try:
            timing = resolve_condition_stream_timing(draft, condition, refresh)
        except ValueError:
            continue  # Keep unresolved seconds visible for explicit correction.
        condition.sequence_count = 1
        condition.oddball_cycle_repeats_per_sequence = timing.total_oddball_cycles
        condition.stream_duration_seconds = None
    if defaults.stream_duration_seconds is not None:
        protocol = project.settings.protocol
        try:
            cycle_frames = frames_per_stimulus(refresh, protocol.base_hz) * protocol.oddball_every_n
        except ValueError:
            return draft
        count = exact_cycle_count(defaults.stream_duration_seconds, refresh, cycle_frames)
        if count is not None:
            target = draft.settings.condition_defaults
            target.sequence_count = 1
            target.oddball_cycle_repeats_per_sequence = count
            target.stream_duration_seconds = None
    return draft


def exact_cycle_count(seconds: float, refresh_hz: float, cycle_frames: int) -> int | None:
    """Return a whole number of oddball cycles only if it fits the display clock."""
    frames = seconds * refresh_hz
    if not isfinite(frames):
        return None
    count = round(frames / cycle_frames)
    if count < 1 or not isclose(frames, count * cycle_frames, rel_tol=0, abs_tol=FRAME_TOLERANCE):
        return None
    return count


def condition_stream_duration_seconds(
    project: ProjectFile, condition: Condition, refresh_hz: float | None,
) -> float | None:
    """Return authored seconds, or legacy seconds only with a known refresh target."""

    if condition.stream_duration_seconds is not None:
        return condition.stream_duration_seconds
    if refresh_hz is None:
        return None
    return resolve_condition_stream_timing(project, condition, refresh_hz).duration_seconds


def propose_condition_timing(
    project: ProjectFile,
    *,
    shared_base_hz: float | None = None,
    overrides: Mapping[str, float | None] | None = None,
    durations: Mapping[str, float] | None = None,
    cycle_counts: Mapping[str, int] | None = None,
    presentation_counts: Mapping[str, int] | None = None,
    saved_condition_order: Sequence[str] | None = None,
    order_seeds: RandomizationSeeds | None = None,
    clear_saved_condition_order: bool = False,
    condition_ordering: Literal["randomized_blocks"] | None = None,
    refresh_hz: float | None = None,
) -> ProjectFile:
    """Validate a whole draft. Passing cycle_counts selects cycle-based editing."""

    from fpvs_studio.core.validation import (
        condition_fixation_guidance,
        validate_condition_repeat_cycle_consistency,
        validate_display_refresh,
        validate_mixed_image_refresh_rates,
    )

    draft = project.model_copy(deep=True)
    if condition_ordering is not None:
        draft.settings.session = type(draft.settings.session).model_validate({
            **draft.settings.session.model_dump(), "condition_ordering": condition_ordering,
        })
    if saved_condition_order is not None:
        from fpvs_studio.core.randomization import (
            configured_randomization_seeds,
            effective_randomization_modes,
        )

        if clear_saved_condition_order or isinstance(saved_condition_order, (str, bytes)):
            raise ValueError("Supply one saved condition-order list or explicitly clear it.")
        configured = configured_randomization_seeds(project)
        captured = (configured if order_seeds is None else
                    RandomizationSeeds.model_validate(order_seeds.model_dump()))
        if (captured.stimulus_seed != configured.stimulus_seed
                or captured.fixation_seed != configured.fixation_seed):
            raise ValueError(
                "Stimulus or fixation seeds changed. Reopen Condition order before saving."
            )
        modes = effective_randomization_modes(project).model_copy(
            update={"condition_order": "fixed"},
        )
        stored_modes = (
            None if modes.aggregate == "fixed"
            and project.settings.session.randomization_modes is None else modes
        )
        draft.settings.session = type(draft.settings.session).model_validate({
            **draft.settings.session.model_dump(),
            "randomization_mode": modes.aggregate,
            "randomization_modes": stored_modes,
            "session_seed": captured.condition_order_seed,
            "stimulus_seed": captured.stimulus_seed, "fixation_seed": captured.fixation_seed,
            "saved_condition_order": list(saved_condition_order),
        })
    elif order_seeds is not None:
        raise ValueError("Order seed snapshots require a saved condition-order list.")
    elif clear_saved_condition_order:
        draft.settings.session.saved_condition_order = None
    if shared_base_hz is not None:
        draft.settings.protocol = ProtocolSettings.model_validate({
            **draft.settings.protocol.model_dump(), "base_hz": shared_base_hz,
        })
    by_id = {condition.condition_id: condition for condition in draft.conditions}
    if durations and cycle_counts is not None:
        raise ValueError("Edit stream length in cycles or seconds, not both.")
    edited_ids = set(overrides or {}) | set(durations or {}) | set(presentation_counts or {})
    edited_ids.update(cycle_counts or {})
    for condition_id in edited_ids:
        if condition_id not in by_id:
            raise ValueError(f"Unknown condition '{condition_id}'.")
        if by_id[condition_id].special_condition is not None and (
            condition_id in (durations or {}) or condition_id in (cycle_counts or {})
        ):
            raise ValueError("Edit the number of trials in Conditions.")
        updates: dict[str, object] = {}
        if condition_id in (overrides or {}):
            updates["base_hz"] = (overrides or {})[condition_id]
        if condition_id in (durations or {}):
            value = (durations or {})[condition_id]
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not isfinite(value) or value <= 0):
                raise ValueError(
                    f"{by_id[condition_id].name}: stream duration must be a finite number "
                    "greater than zero."
                )
            updates["stream_duration_seconds"] = value
        if cycle_counts is not None and condition_id in cycle_counts:
            cycles = cycle_counts[condition_id]
            if type(cycles) is not int or cycles < 1:
                raise ValueError(f"{by_id[condition_id].name}: enter at least one oddball cycle.")
            updates.update(sequence_count=1, oddball_cycle_repeats_per_sequence=cycles,
                           stream_duration_seconds=None)
        if condition_id in (presentation_counts or {}):
            count = (presentation_counts or {})[condition_id]
            if type(count) is not int or count < 1:
                raise ValueError(
                    f"{by_id[condition_id].name}: total presentations must be a positive integer."
                )
            updates["presentation_count"] = count
        by_id[condition_id] = Condition.model_validate({
            **by_id[condition_id].model_dump(), **updates,
        })
    draft.conditions = [by_id[condition.condition_id] for condition in draft.conditions]
    draft = ProjectFile.model_validate(draft.model_dump())
    if presentation_counts is not None or condition_ordering is not None:
        from fpvs_studio.core.session_ordering import validate_condition_presentation_counts

        validate_condition_presentation_counts(draft)
    from fpvs_studio.core.session_ordering import active_saved_condition_order

    active_saved_condition_order(draft)
    changed = (
        bool(durations or cycle_counts)
        or draft.settings.protocol.base_hz != project.settings.protocol.base_hz
        or any(condition.base_hz != original.base_hz
               or condition.stream_duration_seconds != original.stream_duration_seconds
               for original, condition in zip(project.conditions, draft.conditions, strict=True))
    )
    if not changed:
        return draft
    if project.experiment_category == ExperimentCategory.ATTENTIONAL_BLINK:
        raise ValueError("Edit Attentional-Blink timing in the letter-stream designer.")
    if refresh_hz is None:
        raise ValueError("Select a monitor refresh rate before changing presentation timing.")
    mixed_rate_issues = validate_mixed_image_refresh_rates(draft, refresh_hz=refresh_hz)
    if mixed_rate_issues:
        raise ValueError(" ".join(issue.message for issue in mixed_rate_issues))
    if draft.settings.protocol.base_hz != project.settings.protocol.base_hz:
        shared_report = validate_display_refresh(
            refresh_hz, base_hz=draft.settings.protocol.base_hz,
            oddball_every_n=draft.settings.protocol.oddball_every_n,
        )
        if not shared_report.compatible:
            raise ValueError(" ".join(shared_report.errors))
    edited: set[str] = set()
    for original, condition in zip(project.conditions, draft.conditions, strict=True):
        before = effective_condition_base_hz(project, original)
        after = effective_condition_base_hz(draft, condition)
        if (before == after
                and condition.stream_duration_seconds == original.stream_duration_seconds
                and condition.condition_id not in (durations or {})
                and condition.condition_id not in (cycle_counts or {})):
            continue
        report = validate_display_refresh(
            refresh_hz, base_hz=after, duty_cycle_mode=condition.duty_cycle_mode,
            oddball_every_n=draft.settings.protocol.oddball_every_n,
        )
        if not report.compatible:
            raise ValueError(f"{condition.name}: {' '.join(report.errors)}")
        masking = condition_masking(draft, condition)
        if masking is not None:
            masking_frame_counts(masking, refresh_hz=refresh_hz, base_hz=after)
        if condition.special_condition is not None:
            continue  # Timing can change the rate, never the trial recipe.
        if cycle_counts is not None:
            # Setup edits preserve count when frequency changes. An unresolved
            # legacy duration must be corrected explicitly before changing rate.
            if condition.stream_duration_seconds is not None:
                prior = resolve_condition_stream_timing(project, original, refresh_hz)
                condition.stream_duration_seconds = None
                condition.oddball_cycle_repeats_per_sequence = prior.total_oddball_cycles
                condition.sequence_count = 1
        elif condition.stream_duration_seconds is None:
            condition.stream_duration_seconds = condition_stream_duration_seconds(
                project, original, refresh_hz,
            )
        resolved = resolve_condition_stream_timing(draft, condition, refresh_hz)
        condition.sequence_count = 1
        condition.oddball_cycle_repeats_per_sequence = resolved.total_oddball_cycles
        edited.add(condition.condition_id)
    validate_masking_catch_trials(draft, draft.conditions, refresh_hz=refresh_hz)
    issues = validate_condition_repeat_cycle_consistency(draft, refresh_hz=refresh_hz)
    if issues:
        raise ValueError(" ".join(issue.message for issue in issues))
    if draft.settings.fixation_task.enabled:
        settings = draft.settings.fixation_task
        required = (settings.target_count_min if settings.target_count_mode == "randomized"
                    else settings.changes_per_sequence)
        for row in condition_fixation_guidance(draft, refresh_hz=refresh_hz):
            if (row.condition_id in edited
                    and required > row.estimated_max_color_changes_per_condition):
                raise ValueError(
                    f"{row.condition_name}: fixation color-change settings do not fit this "
                    "stream duration. Increase the duration or reduce the fixation target "
                    "count, target duration or minimum gap."
                )
    return ProjectFile.model_validate(draft.model_dump())


def propose_condition_frequencies(
    project: ProjectFile,
    *,
    shared_base_hz: float | None = None,
    overrides: Mapping[str, float | None] | None = None,
    refresh_hz: float | None = None,
) -> ProjectFile:
    """Preserve the public frequency-edit route through the shared timing owner."""

    return propose_condition_timing(
        project, shared_base_hz=shared_base_hz, overrides=overrides, refresh_hz=refresh_hz,
    )
