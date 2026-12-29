"""Runtime fixation-response scoring helpers. It turns raw response logs and compiled
FixationEvent data from RunSpec playback into neutral fixation summaries stored in
execution contracts. The module owns scoring math and summary derivation, not fixation
scheduling, participant feedback rendering, or engine input handling."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from decimal import Decimal

from fpvs_studio.core.execution import (
    FixationResponseRecord,
    FixationTargetOnsetRecord,
    FixationTaskSummary,
    ResponseRecord,
)
from fpvs_studio.core.run_spec import FixationEvent
from fpvs_studio.runtime.gamepad_input import FIXATION_BUTTON


def score_fixation_responses(
    fixation_events: Sequence[FixationEvent],
    response_log: Sequence[ResponseRecord],
    *,
    response_key: str,
    response_window_frames: int,
    fixation_target_onsets: Sequence[FixationTargetOnsetRecord] = (),
    refresh_hz: float | None = None,
    completed_frames: int | None = None,
    scoring_enabled: bool = True,
    gamepad_onsets_s: dict[int, float] | None = None,
) -> tuple[list[FixationResponseRecord], list[ResponseRecord]]:
    """Score responses against actual target times, with a frame-only fallback.

    Timestamp scoring is deliberately all-or-nothing for a run. It is used only when
    every target has one matching actual onset, every task-key response has a hardware
    timestamp, and the refresh rate needed to convert the compiled response window is
    available. Otherwise the legacy frame-index behavior is preserved.
    """

    attempted_events = [
        event
        for event in fixation_events
        if completed_frames is None or event.start_frame < completed_frames
    ]
    if not scoring_enabled:
        return [
            FixationResponseRecord(
                event_index=event.event_index, start_frame=event.start_frame,
                duration_frames=event.duration_frames, responded=False,
                cue=event.cue, outcome="unscored",
            )
            for event in attempted_events if event.cue is not None
        ], list(response_log)
    ordered_events = sorted(
        attempted_events,
        key=lambda item: (item.start_frame, item.event_index),
    )
    ordered_responses = list(response_log)
    event_lookup = {event.event_index: event for event in ordered_events}
    onset_lookup = _complete_timestamp_onset_lookup(
        attempted_events,
        ordered_responses,
        response_key=response_key,
        fixation_target_onsets=fixation_target_onsets,
        refresh_hz=refresh_hz,
    )
    if onset_lookup is not None:
        assert refresh_hz is not None
        ordered_events = sorted(
            ordered_events,
            key=lambda item: (onset_lookup[item.event_index].time_s, item.event_index),
        )
        response_indices = sorted(
            range(len(ordered_responses)),
            key=lambda index: (
                ordered_responses[index].time_s
                if ordered_responses[index].time_s is not None
                else math.inf,
                index,
            ),
        )
        # Round the exclusive end once, using the same decimal rate as the compiler.
        window_s = Decimal(response_window_frames) / Decimal(str(refresh_hz))
        window_ends = {
            index: float(Decimal(str(onset.time_s)) + window_s)
            for index, onset in onset_lookup.items()
        }
    else:
        response_indices = list(range(len(ordered_responses)))
    matched_response_indices: dict[int, int] = {}
    matched_event_indices: set[int] = set()

    # Adjacent timestamp windows can overlap slightly due to flip jitter. A new
    # bar onset owns subsequent presses, even if the previous target was missed.
    peripheral = bool(ordered_events and ordered_events[0].cue is not None)
    matching_order = ordered_events[::-1] if peripheral else ordered_events
    for response_index in response_indices:
        response = ordered_responses[response_index]
        if response.key not in (response_key, FIXATION_BUTTON):
            continue
        for event in matching_order:
            if onset_lookup is not None:
                assert response.time_s is not None
                onset_time_s = onset_lookup[event.event_index].time_s
                matches = onset_time_s <= response.time_s < window_ends[event.event_index]
            else:
                window_end_frame = event.start_frame + response_window_frames
                matches = event.start_frame <= response.frame_index < window_end_frame
            if matches:
                if event.event_index in matched_event_indices:
                    if peripheral:
                        break
                    continue
                matched_response_indices[response_index] = event.event_index
                matched_event_indices.add(event.event_index)
                break

    matched_event_to_response = {
        event_index: response_index
        for response_index, event_index in matched_response_indices.items()
    }
    fixation_results: list[FixationResponseRecord] = []
    for event in sorted(attempted_events, key=lambda item: item.event_index):
        matched_index = matched_event_to_response.get(event.event_index)
        target_onset_time_s = (
            onset_lookup[event.event_index].time_s if onset_lookup is not None else None
        )
        if matched_index is None:
            incomplete = (
                completed_frames is not None
                and event.start_frame + response_window_frames > completed_frames
            )
            fixation_results.append(
                FixationResponseRecord(
                    event_index=event.event_index,
                    start_frame=event.start_frame,
                    duration_frames=event.duration_frames,
                    responded=False,
                    target_onset_time_s=target_onset_time_s,
                    cue=event.cue,
                    outcome="unscored" if incomplete else (
                        "miss" if event.is_target else "correct_rejection"
                    ),
                )
            )
            continue

        matched_response = ordered_responses[matched_index]
        rt_frames = _nonnegative_frame_rt(
            response_frame=matched_response.frame_index,
            target_frame=event.start_frame,
        )
        if onset_lookup is not None:
            assert matched_response.time_s is not None
            assert target_onset_time_s is not None
            rt_s = matched_response.time_s - target_onset_time_s
        else:
            rt_s = None
        fixation_results.append(
            FixationResponseRecord(
                event_index=event.event_index,
                start_frame=event.start_frame,
                duration_frames=event.duration_frames,
                responded=True,
                first_response_key=matched_response.key,
                response_frame=matched_response.frame_index,
                response_time_s=matched_response.time_s,
                target_onset_time_s=target_onset_time_s,
                rt_frames=rt_frames,
                rt_s=rt_s,
                cue=event.cue,
                outcome="hit" if event.is_target else "false_alarm",
            )
        )

    scored_responses: list[ResponseRecord] = []
    for index, response in enumerate(ordered_responses):
        matched_event_index = matched_response_indices.get(index)
        matched_event = (
            event_lookup.get(matched_event_index) if matched_event_index is not None else None
        )
        if matched_event is not None:
            rt_frames = _nonnegative_frame_rt(
                response_frame=response.frame_index,
                target_frame=matched_event.start_frame,
            )
            if onset_lookup is not None:
                assert response.time_s is not None
                rt_s = response.time_s - onset_lookup[matched_event.event_index].time_s
            else:
                rt_s = None
        else:
            rt_frames = None
            rt_s = None
        hit = matched_event is not None and matched_event.is_target
        response_button = response.key in (response_key, FIXATION_BUTTON)
        is_false_alarm = not hit and response_button
        observation = response.gamepad
        if observation is not None:
            onset = (gamepad_onsets_s or {}).get(matched_event_index) if (
                matched_event_index is not None
            ) else None
            observed_rt = (
                observation.observed_s - onset
                if onset is not None and 0 <= onset <= observation.observed_s else None
            )
            observation = observation.model_copy(update={"observed_rt_s": observed_rt})
        scored_responses.append(
            response.model_copy(
                update={
                    "response_index": index,
                    "gamepad": observation,
                    "matched_event_index": matched_event_index,
                    "rt_frames": rt_frames,
                    "rt_s": rt_s,
                    "cue": matched_event.cue if matched_event else None,
                    "correct": hit if response_button else None,
                    "outcome": "hit"
                    if hit
                    else ("false_alarm" if is_false_alarm else None),
                }
            )
        )

    return fixation_results, scored_responses


def _nonnegative_frame_rt(*, response_frame: int, target_frame: int) -> int | None:
    rt_frames = response_frame - target_frame
    return rt_frames if rt_frames >= 0 else None


def _complete_timestamp_onset_lookup(
    fixation_events: Sequence[FixationEvent],
    response_log: Sequence[ResponseRecord],
    *,
    response_key: str,
    fixation_target_onsets: Sequence[FixationTargetOnsetRecord],
    refresh_hz: float | None,
) -> dict[int, FixationTargetOnsetRecord] | None:
    """Return the complete actual-onset map required for timestamp scoring."""

    if refresh_hz is None or refresh_hz <= 0:
        return None
    event_lookup = {event.event_index: event for event in fixation_events}
    if len(event_lookup) != len(fixation_events):
        return None
    if len(fixation_target_onsets) != len(fixation_events):
        return None
    onset_lookup = {onset.event_index: onset for onset in fixation_target_onsets}
    if len(onset_lookup) != len(fixation_target_onsets):
        return None
    if onset_lookup.keys() != event_lookup.keys():
        return None
    if any(
        onset_lookup[event.event_index].frame_index != event.start_frame
        for event in fixation_events
    ):
        return None
    if any(
        response.key == FIXATION_BUTTON
        or (response.key == response_key and response.time_s is None)
        for response in response_log
    ):
        return None
    return onset_lookup


def build_fixation_task_summary(
    fixation_results: Sequence[FixationResponseRecord],
    scored_responses: Sequence[ResponseRecord],
    *,
    refresh_hz: float,
) -> FixationTaskSummary:
    """Aggregate condition-level fixation-task metrics for feedback and export."""

    hit_count = sum(1 for event in fixation_results if event.outcome == "hit")
    miss_count = sum(1 for event in fixation_results if event.outcome == "miss")
    total_targets = hit_count + miss_count
    false_alarm_count = sum(1 for response in scored_responses if response.outcome == "false_alarm")
    accuracy_percent = (hit_count / total_targets * 100.0) if total_targets > 0 else 0.0
    hit_rt_ms: list[float] = []
    for event in fixation_results:
        if event.outcome != "hit":
            continue
        if event.rt_s is not None:
            hit_rt_ms.append(event.rt_s * 1000.0)
        elif event.rt_frames is not None:
            hit_rt_ms.append((event.rt_frames / refresh_hz) * 1000.0)
    mean_rt_ms = math.fsum(hit_rt_ms) / len(hit_rt_ms) if hit_rt_ms else None
    return FixationTaskSummary(
        total_targets=total_targets,
        hit_count=hit_count,
        miss_count=miss_count,
        false_alarm_count=false_alarm_count,
        accuracy_percent=accuracy_percent,
        mean_rt_ms=mean_rt_ms,
    )


def weighted_mean_rt_ms(observations: Iterable[tuple[int | None, float | None]]) -> float | None:
    """Pool reported reaction times in history order, weighted by hits with a measured RT."""
    weighted_rt_sum = 0.0
    observed_hits = 0
    for hits, mean_rt_ms in observations:
        if hits is not None and hits > 0 and mean_rt_ms is not None:
            weighted_rt_sum += mean_rt_ms * hits
            observed_hits += hits
    return weighted_rt_sum / observed_hits if observed_hits else None
