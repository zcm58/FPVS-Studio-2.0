"""Fixation target-count realization and event scheduling for compilation."""

from __future__ import annotations

import random

from fpvs_studio.core.compiler_support import CompileError, check_compilation_cancelled
from fpvs_studio.core.fixation_planning import fixation_start_spacing, response_tail_frames
from fpvs_studio.core.models import FixationTaskSettings
from fpvs_studio.core.run_spec import FixationEvent


def build_fixation_events(
    *,
    total_frames: int,
    total_event_count: int,
    target_duration_frames: int,
    min_gap_frames: int,
    rng: random.Random,
    response_window_frames: int = 0,
    peripheral: bool = False,
    onset_window_frames: tuple[int, int] | None = None,
    randomized_onsets: bool = False,
) -> list[FixationEvent]:
    """Generate seeded fixation events, optionally within a single-target window."""

    # Keep the actual stream length and the authored end-relative bounds fixed.
    # Only the scheduling interval is shortened when the normal tail is too short.
    total_frames -= response_tail_frames(
        target_duration_frames, min_gap_frames, response_window_frames,
    )
    if onset_window_frames is not None:
        first_start_frame, last_start_frame = onset_window_frames
        if total_event_count != 1 or target_duration_frames <= 0 or total_frames <= 0:
            raise CompileError(
                "A fixation target onset window requires exactly one positive-duration "
                "target in a non-empty condition run."
            )
        if (
            first_start_frame > last_start_frame
            or first_start_frame < min_gap_frames
            or last_start_frame + target_duration_frames > total_frames - min_gap_frames
        ):
            raise CompileError(
                "Fixation target onset window does not fit within one condition run "
                "after reserving the target duration, minimum gap and response window."
            )
        return [FixationEvent(
            event_index=0,
            start_frame=rng.randint(first_start_frame, last_start_frame),
            duration_frames=target_duration_frames,
        )]

    if total_event_count <= 0 or target_duration_frames <= 0 or total_frames <= 0:
        return []

    available_gap_space = total_frames - (total_event_count * target_duration_frames)
    required_start_spacing = fixation_start_spacing(
        target_duration_frames, min_gap_frames, response_window_frames, peripheral=peripheral,
    )
    required_minimum = 2 * min_gap_frames + (
        (total_event_count - 1) * (required_start_spacing - target_duration_frames)
    )
    if available_gap_space < required_minimum:
        raise CompileError(
            "Fixation settings do not fit within one condition run at the selected refresh rate. "
            f"Need at least {required_minimum} gap frames but only "
            f"{available_gap_space} are available "
            "after allocating fixation target durations."
        )

    first_start_frame = min_gap_frames
    last_start_frame = total_frames - min_gap_frames - target_duration_frames
    if last_start_frame < first_start_frame:
        raise CompileError(
            "Fixation settings do not fit within one condition run after reserving "
            "the minimum-gap edge buffers."
        )

    if total_event_count == 1:
        anchor = (first_start_frame + last_start_frame) / 2
        jitter_radius = (last_start_frame - first_start_frame) * 0.25
        start_frame = _clamped_jittered_start(
            anchor=anchor,
            jitter_radius=jitter_radius,
            lower_bound=first_start_frame,
            upper_bound=last_start_frame,
            rng=rng,
        )
        return [
            FixationEvent(
                event_index=0,
                start_frame=start_frame,
                duration_frames=target_duration_frames,
            )
        ]

    anchor_step = (last_start_frame - first_start_frame) / (total_event_count - 1)
    slack_per_interval = anchor_step - required_start_spacing
    if slack_per_interval < 0:
        raise CompileError(
            "Fixation settings do not fit within one condition run after applying "
            "minimum-gap spacing between balanced target anchors."
        )

    jitter_radius = min(slack_per_interval / 2, anchor_step * 0.25)
    fixation_events: list[FixationEvent] = []
    for event_index in range(total_event_count):
        check_compilation_cancelled(event_index)
        anchor = first_start_frame + (event_index * anchor_step)
        earliest_start = (
            first_start_frame
            if event_index == 0
            else fixation_events[-1].start_frame + required_start_spacing
        )
        latest_start = last_start_frame - (
            (total_event_count - event_index - 1) * required_start_spacing
        )
        lower_bound = max(earliest_start, round(anchor - jitter_radius))
        upper_bound = min(latest_start, round(anchor + jitter_radius))
        start_frame = _clamped_jittered_start(
            anchor=anchor,
            jitter_radius=jitter_radius,
            lower_bound=lower_bound,
            upper_bound=upper_bound,
            rng=rng,
            reflect_edges=randomized_onsets,
        )
        fixation_events.append(
            FixationEvent(
                event_index=event_index,
                start_frame=start_frame,
                duration_frames=target_duration_frames,
            )
        )

    _validate_balanced_fixation_events(
        fixation_events,
        total_frames=total_frames,
        target_duration_frames=target_duration_frames,
        min_gap_frames=min_gap_frames,
        required_start_spacing=required_start_spacing,
    )
    return fixation_events


def _clamped_jittered_start(
    *,
    anchor: float,
    jitter_radius: float,
    lower_bound: int,
    upper_bound: int,
    rng: random.Random,
    reflect_edges: bool = False,
) -> int:
    if lower_bound > upper_bound:
        raise CompileError(
            "Fixation settings do not leave enough room for balanced seeded jitter."
        )
    if jitter_radius <= 0:
        return min(max(round(anchor), lower_bound), upper_bound)
    jittered_start = round(anchor + rng.uniform(-jitter_radius, jitter_radius))
    # Edge anchors sit at the time limits. Clamping would put half of all
    # fresh draws on one frame. Reflect only outward draws, without rerolling.
    if reflect_edges:
        if jittered_start < lower_bound:
            return 2 * lower_bound - jittered_start
        if jittered_start > upper_bound:
            return 2 * upper_bound - jittered_start
    return min(max(jittered_start, lower_bound), upper_bound)


def _validate_balanced_fixation_events(
    fixation_events: list[FixationEvent],
    *,
    total_frames: int,
    target_duration_frames: int,
    min_gap_frames: int,
    required_start_spacing: int,
) -> None:
    previous_event: FixationEvent | None = None
    for event in fixation_events:
        if event.duration_frames != target_duration_frames:
            raise CompileError("Fixation event duration changed during scheduling.")
        if event.start_frame < min_gap_frames:
            raise CompileError("Fixation event scheduling violated the starting edge buffer.")
        if event.start_frame + event.duration_frames > total_frames - min_gap_frames:
            raise CompileError("Fixation event scheduling violated the ending edge buffer.")
        if previous_event is not None:
            if event.start_frame - previous_event.start_frame < required_start_spacing:
                raise CompileError(
                    "Fixation event scheduling violated the configured minimum gap."
                )
        previous_event = event


def resolve_realized_target_count(
    fixation_settings: FixationTaskSettings,
    *,
    rng: random.Random,
    previous_count: int | None,
    max_supported_count: int | None = None,
) -> int:
    """Resolve a deterministic realized fixation target count for one run."""

    if not fixation_settings.enabled:
        return 0
    if fixation_settings.target_count_mode == "fixed":
        # Backward-compatible key name; interpreted as color changes per condition.
        return fixation_settings.changes_per_sequence

    low = fixation_settings.target_count_min
    high = fixation_settings.target_count_max
    if max_supported_count is not None:
        high = min(high, max_supported_count)
    exclude = previous_count if fixation_settings.no_immediate_repeat_count else None
    if exclude is not None and low <= exclude <= high:
        high -= 1
    else:
        exclude = None
    if high < low:
        raise CompileError(
            "Randomized fixation target count range cannot satisfy feasibility/no-immediate-repeat "
            "constraints for this condition duration."
        )
    # Draw the same index as choice() into the filtered list, without allocating it.
    count = rng.randint(low, high)
    return count + 1 if exclude is not None and count >= exclude else count
