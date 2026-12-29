"""Runtime preflight validation before execution begins. It checks compiled RunSpec and
SessionPlan artifacts against asset availability and conservative display-timing
expectations before engine launch. This module is a launch gatekeeper only; session
ordering stays in SessionPlan and playback stays with runtime orchestration plus the
engine."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from math import isclose
from pathlib import Path

from PIL import Image

from fpvs_studio.core.attentional_blink_stream import (
    GRID_TOLERANCE,
    preview_attentional_blink_stream,
)
from fpvs_studio.core.enums import BLOCK_ORDERING_POLICIES, DutyCycleMode, StimulusModality
from fpvs_studio.core.experiment_categories import RETIRED_IMAGE_PAIR_MESSAGE
from fpvs_studio.core.frame_validation import FrameValidationError, on_off_frames
from fpvs_studio.core.paths import ProjectPathResolver
from fpvs_studio.core.run_spec import (
    AttentionalBlinkRunSpec,
    AttentionalBlinkStreamRunSpec,
    FixationEvent,
    FixationStyleSpec,
    RunSpec,
    event_presentation,
)
from fpvs_studio.core.session_ordering import condition_order_blocks, validate_saved_condition_order
from fpvs_studio.core.session_plan import SessionEntry, SessionPlan
from fpvs_studio.core.task_models import (
    TaskItemModality,
    TaskModuleSpec,
    validate_task_module_repeat_capacity,
)
from fpvs_studio.core.validation import validate_display_refresh
from fpvs_studio.engines.base import PresentationEngine
from fpvs_studio.runtime.display_refresh import (
    DisplayRefreshVerification,
    DisplayRefreshVerificationError,
    verify_primary_display_refresh,
)
from fpvs_studio.runtime.gamepad import ControllerError, open_gamepad
from fpvs_studio.runtime.recording import (
    RecordingConfigurationError,
    validate_recording_trigger_schedule,
)

LOGGER = logging.getLogger(__name__)


class PreflightError(ValueError):
    """Raised when runtime prerequisites are not satisfied."""


def _strict_timing_enabled(runtime_options: Mapping[str, object] | None) -> bool:
    return bool((runtime_options or {}).get("strict_timing", True))


def _refresh_verification_enabled(runtime_options: Mapping[str, object] | None) -> bool:
    return bool((runtime_options or {}).get("verify_refresh_rate", False))


def _verify_connected_refresh_rate(
    run_specs: list[RunSpec],
    *,
    engine: PresentationEngine,
    runtime_options: Mapping[str, object] | None,
) -> DisplayRefreshVerification | None:
    if not run_specs or not _refresh_verification_enabled(runtime_options):
        return None
    try:
        verification = verify_primary_display_refresh(
            engine,
            runtime_options=runtime_options,
        )
    except DisplayRefreshVerificationError as exc:
        raise PreflightError(
            f"Run preflight failed because display refresh verification did not pass: {exc}"
        ) from exc

    configured_rates = {run_spec.display.refresh_hz for run_spec in run_specs}
    mismatched_rates = sorted(
        rate for rate in configured_rates if not verification.compatible_with(rate)
    )
    if mismatched_rates:
        configured_text = ", ".join(f"{refresh_hz:g} Hz" for refresh_hz in mismatched_rates)
        display_mode = verification.display_mode
        scan_timing = (
            f", scan timing {display_mode.signal_refresh_hz:.6f} Hz"
            if display_mode.signal_refresh_hz is not None else ""
        )
        raise PreflightError(
            f"Run preflight failed because {display_mode.platform_name} reports display mode "
            f"{display_mode.mode_text}{scan_timing}, matching approved FPVS rate "
            f"{verification.approved_hz:g} Hz and verified by "
            f"PsychoPy at {verification.psychopy_measured_hz:.3f} Hz, but the compiled "
            f"session expects {configured_text}. "
            "Return to Experiment settings and detect the display refresh rate again."
        )
    if verification.approved_hz != 60.0 and 60.0 in configured_rates:
        LOGGER.info(
            "Using the compiled 60 Hz schedule with Windows nominal 60 Hz mode "
            "and %.6f Hz scan timing.",
            verification.display_mode.signal_refresh_hz,
        )
    return verification


def _validate_display_refresh_timing(run_spec: RunSpec) -> None:
    if (run_spec.randomization is not None or run_spec.detection is not None
            or run_spec.schema_version in {"1.7.0", "1.8.0"}):
        try:
            RunSpec.model_validate(run_spec)
        except ValueError as exc:
            raise PreflightError(f"Compiled randomization provenance is invalid: {exc}") from exc
    requested_seconds = run_spec.condition.requested_duration_seconds
    if requested_seconds is not None and (
        run_spec.schema_version not in {"1.6.0", "1.7.0"}
        or not isclose(
            requested_seconds * run_spec.display.refresh_hz,
            run_spec.display.total_frames,
            rel_tol=0.0,
            abs_tol=1e-6,
        )
    ):
        raise PreflightError(
            "Run preflight failed because requested stream duration does not match "
            "the compiled frame timing or schema."
        )
    display_report = validate_display_refresh(
        run_spec.display.refresh_hz,
        duty_cycle_mode=run_spec.display.duty_cycle_mode,
        base_hz=run_spec.condition.base_hz,
        oddball_every_n=run_spec.condition.oddball_every_n,
    )
    if not display_report.compatible:
        raise PreflightError(
            "Run preflight failed because display timing is incompatible: "
            f"{'; '.join(display_report.errors)}"
        )
    if (
        display_report.frames_per_cycle is not None
        and display_report.frames_per_cycle != run_spec.display.frames_per_stimulus
    ):
        raise PreflightError(
            "Run preflight failed because compiled frames_per_stimulus does not match "
            "the requested refresh rate and base frequency."
        )


def validate_stimulus_exposure(run_spec: RunSpec) -> None:
    """Check the actual draw intervals before opening any trigger connection."""
    _validate_stimulus_timing(run_spec)
    display = run_spec.display
    mode = display.duty_cycle_mode
    if mode == DutyCycleMode.SINUSOIDAL and (
        run_spec.condition.stimulus_modality != StimulusModality.IMAGE
        or any(e.stimulus_modality != StimulusModality.IMAGE for e in run_spec.stimulus_sequence)
    ):
        raise PreflightError(
            "Run preflight failed because Contrast Modulation supports image stimuli only."
        )
    frames = display.frames_per_stimulus
    if type(frames) is not int or frames < 1:
        raise PreflightError("Compiled frames_per_stimulus must be a positive integer.")
    try:
        on, off = on_off_frames(frames, mode)
    except FrameValidationError as exc:
        raise PreflightError(str(exc)) from exc
    if ((display.on_frames, display.off_frames) != (on, off)
            or not isclose(display.duty_cycle, on / frames, rel_tol=0.0, abs_tol=1e-9)):
        expected = "the full stimulus cycle" if not off else "half the stimulus cycle"
        raise PreflightError(
            f"The {mode.value} duty cycle requires {expected} ({on} frames on, {off} off)."
        )
    if any(e.on_frames != on or e.off_frames != off for e in run_spec.stimulus_sequence):
        raise PreflightError(
            "Run preflight failed because stimulus event timing does not "
            "match the compiled display timing."
        )


def _validate_stimulus_timing(run_spec: RunSpec) -> None:
    if run_spec.scene_stream is not None:
        _validate_scene_timing(run_spec)
        return
    stimulus_sequence = run_spec.stimulus_sequence
    if len(stimulus_sequence) != run_spec.condition.total_stimuli:
        raise PreflightError(
            "Run preflight failed because compiled stimulus event count does not "
            "match condition.total_stimuli."
        )
    if not stimulus_sequence:
        raise PreflightError(
            "Run preflight failed because the compiled run contains no stimulus events."
        )

    if run_spec.attentional_blink is not None:
        _validate_attentional_blink_timing(run_spec)
        return
    if any(event.phase is not None or event.slot_index is not None for event in stimulus_sequence):
        raise PreflightError("Attentional-blink event phases require compiled target-pair timing.")

    expected_start_frame = 0
    for expected_index, event in enumerate(stimulus_sequence):
        if event.sequence_index != expected_index:
            raise PreflightError(
                "Run preflight failed because stimulus event indices are not contiguous."
            )
        if event.on_start_frame != expected_start_frame:
            raise PreflightError(
                "Run preflight failed because stimulus on_start_frame values "
                "do not align with frames_per_stimulus."
            )
        expected_start_frame += run_spec.display.frames_per_stimulus

    if expected_start_frame != run_spec.display.total_frames:
        raise PreflightError(
            "Run preflight failed because stimulus timing does not cover the "
            "compiled total frame count."
        )


def _validate_attentional_blink_timing(run_spec: RunSpec) -> None:
    timing = run_spec.attentional_blink
    assert timing is not None
    if isinstance(timing, AttentionalBlinkStreamRunSpec):
        _validate_attentional_blink_stream_timing(run_spec, timing)
        return
    raise PreflightError(RETIRED_IMAGE_PAIR_MESSAGE)


def _validate_attentional_blink_stream_timing(
    run_spec: RunSpec, timing: AttentionalBlinkStreamRunSpec,
) -> None:
    """Reject malformed character streams before preparing any display resources."""

    display = run_spec.display
    condition = run_spec.condition
    frames = timing.frames_per_item
    slots = timing.cycle_slots
    try:
        preview = preview_attentional_blink_stream(
            refresh_hz=display.refresh_hz, base_hz=condition.base_hz,
            cycle_slots=slots, soa_ms=timing.requested_soa_ms,
            t2_slot_index=timing.t2_slot_index,
            target_count=timing.target_count,
            target_interval_slots=timing.target_interval_slots,
            omit_first_t2=timing.omit_first_t2,
        )
    except ValueError as exc:
        raise PreflightError(f"Attentional-blink letter-stream timing is invalid: {exc}") from exc
    if (
        condition.stimulus_modality != StimulusModality.WORD
        or display.duty_cycle_mode != DutyCycleMode.CONTINUOUS
        or run_spec.presentation is None
        or display.on_frames != frames
        or display.frames_per_stimulus != frames
        or display.off_frames != 0
        or not isclose(display.duty_cycle, 1.0, rel_tol=0.0, abs_tol=1e-9)
    ):
        raise PreflightError(
            "Attentional-blink letter streams require continuous text presentation."
        )
    if (
        condition.oddball_every_n != slots
        or condition.oddball_hz != condition.base_hz / (timing.target_interval_slots or slots)
        or frames != preview.frames_per_item
        or timing.t1_slot_index != preview.description.t1_slot_index
        or timing.lag != preview.description.lag
        or not isclose(timing.achieved_soa_ms, preview.achieved_soa_ms,
                       rel_tol=0.0, abs_tol=GRID_TOLERANCE)
    ):
        raise PreflightError(
            "Attentional-blink SOA and item timing must match the exact frame grid."
        )
    repeats = condition.total_oddball_cycles
    if (
        repeats < 1
        or len(run_spec.stimulus_sequence) != repeats * slots
        or display.total_frames != repeats * slots * frames
    ):
        raise PreflightError("Attentional-blink letter streams must cover every complete cycle.")
    first_symbol = run_spec.stimulus_sequence[0].text or ""
    letter_distractors = len(first_symbol) == 1 and "A" <= first_symbol <= "Z"
    base_symbols = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if letter_distractors else "0123456789"
    target_symbols = "0123456789" if letter_distractors else "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    previous_distractor: str | None = None
    t1_symbol: str | None = None
    burst_targets: dict[str, str] = {}
    for index, event in enumerate(run_spec.stimulus_sequence):
        slot_index = index % slots
        if slot_index == 0:
            burst_targets.clear()
        phase = preview.description.roles[slot_index]
        if (
            event.sequence_index != index
            or event.slot_index != index
            or event.cycle_index != preview.description.target_cycle_index(index)
            or event.phase != phase
            or event.role != ("base" if phase == "base" else "oddball")
            or event.stimulus_modality != StimulusModality.WORD
            or event.is_blank
            or event.on_start_frame != index * frames
            or event.on_frames != frames
            or event.off_frames != 0
        ):
            raise PreflightError(
                f"Attentional-blink stream event {index} has invalid phase, slot, or frame timing."
            )
        symbol = event.text or ""
        allowed_symbols = base_symbols if phase == "base" else target_symbols
        if len(symbol) != 1 or symbol not in allowed_symbols:
            raise PreflightError(
                "Attentional-blink streams require single digits and uppercase letters."
            )
        if phase == "base":
            if symbol == previous_distractor:
                raise PreflightError(
                    "Attentional-blink streams cannot repeat adjacent distractors."
                )
            previous_distractor = symbol
        else:
            previous_distractor = None
            if timing.target_count > 1:
                if phase in burst_targets and burst_targets[phase] != symbol:
                    raise PreflightError(
                        "Repeated attentional-blink targets must keep one symbol per role "
                        "throughout each burst."
                    )
                burst_targets[phase] = symbol
            if phase == "t1":
                t1_symbol = symbol
            elif symbol == t1_symbol:
                raise PreflightError(
                    "Attentional-blink T1 and T2 symbols must differ within each cycle."
                )
    _validate_attentional_blink_markers(run_spec, timing.t2_trigger_code)
    starts = [event for event in run_spec.trigger_events if event.label == "condition_start"]
    t1_codes = {event.code for event in run_spec.trigger_events if event.label == "t1_onset"}
    distractor_code = timing.distractor_trigger_code
    expected_start_frame = -1 if distractor_code is not None else 0
    allowed_labels = {"condition_start", "t1_onset", "t2_onset"}
    if distractor_code is not None:
        allowed_labels.add("distractor_onset")
    if (
        len(starts) != 1
        or starts[0].frame_index != expected_start_frame
        or starts[0].code != condition.trigger_code
        or len(t1_codes) != 1
        or starts[0].code in t1_codes
        or any(b.frame_index <= a.frame_index for a, b in zip(
            run_spec.trigger_events, run_spec.trigger_events[1:], strict=False,
        ))
        or any(event.label not in allowed_labels for event in run_spec.trigger_events)
    ):
        raise PreflightError(
            "Attentional-blink stream markers need one condition start and distinct target codes."
        )
    if distractor_code is not None:
        expected_frames = [
            event.on_start_frame for event in run_spec.stimulus_sequence if event.phase == "base"
        ]
        distractors = [
            event for event in run_spec.trigger_events if event.label == "distractor_onset"
        ]
        if (
            sorted(event.frame_index for event in distractors) != expected_frames
            or any(event.code != distractor_code for event in distractors)
        ):
            raise PreflightError(
                "Attentional-blink distractor markers must match every distractor onset and code."
            )
        if distractor_code in {condition.trigger_code, timing.t2_trigger_code, *t1_codes}:
            raise PreflightError(
                "Attentional-blink distractor marker code must differ from condition "
                "and target codes."
            )


def _validate_attentional_blink_markers(run_spec: RunSpec, t2_trigger_code: int) -> None:
    for phase, label in (("t1", "t1_onset"), ("t2", "t2_onset")):
        expected_frames = [
            event.on_start_frame for event in run_spec.stimulus_sequence if event.phase == phase
        ]
        markers = [event for event in run_spec.trigger_events if event.label == label]
        if sorted(event.frame_index for event in markers) != expected_frames:
            raise PreflightError(f"Attentional-blink {label} markers do not match target onsets.")
        if any(
            (event.code != t2_trigger_code if phase == "t2"
             else event.code == t2_trigger_code)
            for event in markers
        ):
            raise PreflightError("Attentional-blink T1 and T2 marker codes must remain distinct.")
    if any(
        event.label == "condition_start" and event.code == t2_trigger_code
        for event in run_spec.trigger_events
    ):
        raise PreflightError("The T2 marker code must differ from the condition-start marker.")


def _validate_stimulus_payloads(run_spec: RunSpec) -> None:
    stimulus_payloads: dict[str, tuple[StimulusModality, str | None, str | None]] = {}
    for event in run_spec.stimulus_sequence:
        if event.is_blank:
            if (not isinstance(run_spec.attentional_blink, AttentionalBlinkRunSpec)
                    or event.phase != "separator"
                    or event.image_path is not None or event.text is not None):
                raise PreflightError("Invalid blank ISI payload.")
            continue
        if event.stimulus_modality == StimulusModality.IMAGE:
            if event.image_path is None or event.text is not None:
                raise PreflightError(
                    "Run preflight failed because an image stimulus event has an "
                    "inconsistent payload."
                )
        elif event.stimulus_modality == StimulusModality.WORD:
            if event.text is None or not event.text.strip() or event.image_path is not None:
                raise PreflightError(
                    "Run preflight failed because a word stimulus event has an "
                    "inconsistent payload."
                )
        else:
            raise PreflightError(
                "Run preflight failed because a stimulus event has an unknown modality."
            )
        payload = (event.stimulus_modality, event.image_path, event.text)
        previous_payload = stimulus_payloads.setdefault(event.stimulus_id, payload)
        if previous_payload != payload:
            raise PreflightError(
                "Run preflight failed because a compiled stimulus id maps to multiple payloads."
            )

        role_presentation = event_presentation(run_spec, event)
        if role_presentation is None:
            continue
        if event.stimulus_modality == StimulusModality.IMAGE:
            if role_presentation.image_geometry is None or role_presentation.text is not None:
                raise PreflightError(
                    "Run preflight failed because an image event has non-image "
                    "presentation settings."
                )
            if event.text_height_value is not None:
                raise PreflightError(
                    "Run preflight failed because an image event contains a word height."
                )
        elif (
            role_presentation.text is None
            or role_presentation.image_geometry is not None
            or event.text_height_value is None
        ):
            raise PreflightError(
                "Run preflight failed because a word event is missing resolved text "
                "presentation settings or height."
            )


def _validate_fixation_timing(run_spec: RunSpec) -> None:
    try:
        FixationStyleSpec.model_validate(run_spec.fixation)
        for event in run_spec.fixation_events:
            FixationEvent.model_validate(event)
        run_spec.validate_fixation_cues()
    except ValueError as exc:
        raise PreflightError(f"Invalid fixation schedule. {exc}") from exc
    previous_end_frame = -1
    ordered_events = sorted(run_spec.fixation_events, key=lambda item: item.event_index)
    for expected_index, event in enumerate(ordered_events):
        if event.event_index != expected_index:
            raise PreflightError(
                "Run preflight failed because fixation event indices are not contiguous."
            )
        if event.duration_frames != run_spec.fixation.target_duration_frames:
            raise PreflightError(
                "Run preflight failed because fixation event duration does not "
                "match fixation.target_duration_frames."
            )
        event_end_frame = event.start_frame + event.duration_frames
        if event_end_frame > run_spec.display.total_frames:
            raise PreflightError(
                "Run preflight failed because a fixation event extends beyond "
                "the compiled run duration."
            )
        if expected_index:
            previous = ordered_events[expected_index - 1]
            if (
                event.start_frame == previous.start_frame + previous.duration_frames
                and event.cue == previous.cue
            ):
                raise PreflightError(
                    "Identical changes require a return to normal fixation between events."
                )
        if event.start_frame < previous_end_frame:
            raise PreflightError(
                "Run preflight failed because fixation events overlap or are out of order."
            )
        if run_spec.fixation.peripheral and run_spec.fixation.accuracy_task_enabled:
            event_end_frame = max(
                event_end_frame, event.start_frame + run_spec.fixation.response_window_frames,
            )
            if event_end_frame > run_spec.display.total_frames:
                raise PreflightError("Fixation response window extends past the end of the run.")
        previous_end_frame = event_end_frame


def _validate_trigger_timing(run_spec: RunSpec) -> None:
    if not run_spec.trigger_events:
        raise PreflightError("Run preflight failed because the compiled trigger schedule is empty.")
    lead_in = run_spec.fixation_lead_in_marker
    if lead_in is not None:
        try:
            run_spec.validate_fixation_lead_in_marker(lead_in)
        except ValueError as exc:
            raise PreflightError(str(exc)) from exc
    detection_lead_in = run_spec.detection_lead_in_marker
    for trigger_event in run_spec.trigger_events:
        if trigger_event is lead_in or trigger_event is detection_lead_in:
            continue
        pre_stream_start = (
            trigger_event.frame_index == -1
            and trigger_event.label == "condition_start"
            and (run_spec.detection is not None or (
                isinstance(run_spec.attentional_blink, AttentionalBlinkStreamRunSpec)
                and run_spec.attentional_blink.distractor_trigger_code is not None
            ))
        )
        if (
            trigger_event.frame_index < 0 and not pre_stream_start
            or trigger_event.frame_index >= run_spec.display.total_frames
        ):
            raise PreflightError(
                "Run preflight failed because a trigger event falls outside "
                "the compiled run duration."
            )


def _validate_scene_timing(run_spec: RunSpec) -> None:
    scene = run_spec.scene_stream
    assert scene is not None
    try:
        scene.validate_frame_bounds(run_spec.display.total_frames)
    except ValueError as exc:
        raise PreflightError(str(exc)) from exc
    slot = run_spec.display.frames_per_stimulus
    every = run_spec.condition.oddball_every_n
    slots = run_spec.condition.total_stimuli
    bases = [event for event in scene.events if event.role in {"base", "mask"}]
    targets = [event for event in scene.events if event.role == "target"]
    catch = scene.is_catch_trial is True
    expected_targets = 0 if catch else run_spec.condition.total_oddball_cycles
    expected_schema = (
        "1.6.0" if run_spec.condition.requested_duration_seconds is not None
        else "1.5.0" if catch else "1.4.0"
    )
    if (run_spec.schema_version != expected_schema
            or run_spec.condition.stimulus_modality != StimulusModality.SCENE
            or run_spec.stimulus_sequence or run_spec.attentional_blink is not None
            or (scene.target_id is not None if catch else not scene.target_id)
            or every < 2 or slots < 1
            or slots != run_spec.condition.total_oddball_cycles * every
            or len(bases) != slots or len(targets) != expected_targets
            or run_spec.display.total_frames != slots * slot
            or not isclose(scene.requested_soa_ms * run_spec.display.refresh_hz / 1000,
                           scene.soa_frames, rel_tol=0, abs_tol=1e-6)):
        raise PreflightError(
            "Compiled masking scene metadata or item-grid coverage is inconsistent."
        )
    for index, event in enumerate(bases):
        expected_role = "mask" if (index + 1) % every == 0 else "base"
        if (event.role != expected_role or event.start_frame != index * slot + scene.soa_frames
                or scene.soa_frames + event.duration_frames > slot):
            raise PreflightError("Compiled masking base/mask windows do not match the item grid.")
    for index, event in enumerate(targets):
        if (event.visual_id != scene.target_id
                or event.start_frame != ((index + 1) * every - 1) * slot
                or event.duration_frames > scene.soa_frames):
            raise PreflightError("Compiled masking target windows do not match the item grid.")


def _resolve_project_image_path(project_paths: ProjectPathResolver, image_path: str) -> Path:
    relative_path = Path(image_path)
    if relative_path.is_absolute():
        raise PreflightError(
            "Run preflight failed because an image stimulus path is not project-relative: "
            f"{image_path}"
        )
    try:
        return project_paths.resolve(image_path)
    except ValueError as exc:
        raise PreflightError(
            "Run preflight failed because an image stimulus path is invalid or "
            "escapes the project root: "
            f"{image_path}"
        ) from exc


def _validate_image_assets(
    project_paths: ProjectPathResolver,
    run_spec: RunSpec,
    *,
    decode: bool,
) -> None:
    image_references: dict[str, set[tuple[str, int, int]] | None] = {}
    if run_spec.scene_stream is not None:
        for visual in run_spec.scene_stream.visuals:
            if visual.image_path is not None:
                image_references[visual.image_path] = None
    if decode:
        for event in run_spec.stimulus_sequence:
            if event.stimulus_modality != StimulusModality.IMAGE or event.image_path is None:
                continue
            expected_resolutions = image_references.get(event.image_path)
            if expected_resolutions is None:
                expected_resolutions = image_references[event.image_path] = set()
            role_presentation = event_presentation(run_spec, event)
            if role_presentation is None:
                continue
            if role_presentation.image_geometry is None:
                continue
            source_resolution = role_presentation.image_geometry.source_resolution
            expected_resolutions.add(
                (event.role, source_resolution.width_px, source_resolution.height_px)
            )
    else:
        # Routine preflight needs paths here; payload validation still checks presentation.
        image_references.update(
            dict.fromkeys(
                event.image_path for event in run_spec.stimulus_sequence
                if event.stimulus_modality == StimulusModality.IMAGE
                and event.image_path is not None
            )
        )
    missing_assets: list[str] = []
    unloadable_assets: list[str] = []
    resolution_mismatches: list[str] = []
    for image_path in sorted(image_references):
        absolute_path = _resolve_project_image_path(project_paths, image_path)
        if not absolute_path.is_file():
            missing_assets.append(image_path)
            continue
        if not decode:
            continue
        try:
            with Image.open(absolute_path, formats=("JPEG", "PNG")) as image:
                image.load()
                decoded_width_px, decoded_height_px = image.size
        except (OSError, ValueError) as exc:
            unloadable_assets.append(f"{image_path} ({exc})")
            continue
        expected_resolutions = image_references[image_path]
        for role, expected_width_px, expected_height_px in sorted(expected_resolutions or ()):
            if (decoded_width_px, decoded_height_px) == (
                expected_width_px,
                expected_height_px,
            ):
                continue
            resolution_mismatches.append(
                f"{image_path} ({role}: decoded {decoded_width_px}x{decoded_height_px}, "
                f"compiled {expected_width_px}x{expected_height_px})"
            )

    if missing_assets:
        raise PreflightError(
            "Run preflight failed because referenced assets are missing: "
            + ", ".join(missing_assets[:5])
        )
    if unloadable_assets:
        raise PreflightError(
            "Run preflight failed because referenced image assets could not be "
            "decoded: " + ", ".join(unloadable_assets[:5])
        )
    if resolution_mismatches:
        raise PreflightError(
            "Run preflight failed because decoded image dimensions do not match "
            "compiled role source resolutions: " + ", ".join(resolution_mismatches[:5])
        )


def _task_image_paths(modules: list[TaskModuleSpec]) -> set[str]:
    paths: set[str] = set()
    for module in modules:
        for step in module.steps:
            paths.update(
                item.image_path
                for item in step.items
                if item.modality == TaskItemModality.IMAGE and item.image_path is not None
            )
            paths.update(
                option.image_path
                for question in step.questions
                for option in question.options
                if option.image_path is not None
            )
    return paths


def _validate_task_assets(
    project_paths: ProjectPathResolver,
    modules: list[TaskModuleSpec],
    *,
    decode: bool,
) -> None:
    missing_assets: list[str] = []
    unloadable_assets: list[str] = []
    for module in modules:
        try:
            validate_task_module_repeat_capacity(module)
        except ValueError as exc:
            raise PreflightError(
                "Session preflight failed because task repeat capacity is invalid: "
                f"{exc}"
            ) from exc
    for image_path in sorted(_task_image_paths(modules)):
        absolute_path = _resolve_project_image_path(project_paths, image_path)
        if not absolute_path.is_file():
            missing_assets.append(image_path)
            continue
        if not decode:
            continue
        try:
            with Image.open(absolute_path, formats=("JPEG", "PNG")) as image:
                image.load()
        except (OSError, ValueError) as exc:
            unloadable_assets.append(f"{image_path} ({exc})")
    if missing_assets:
        raise PreflightError(
            "Session preflight failed because referenced task assets are missing: "
            + ", ".join(missing_assets[:5])
        )
    if unloadable_assets:
        raise PreflightError(
            "Session preflight failed because referenced task image assets could not be "
            "decoded: " + ", ".join(unloadable_assets[:5])
        )


def _validate_task_engine_support(
    engine: PresentationEngine,
    modules: list[TaskModuleSpec],
) -> None:
    if modules and type(engine).render_task_step is PresentationEngine.render_task_step:
        raise PreflightError(
            f"Session preflight failed because presentation engine '{engine.engine_id}' "
            "does not support modular condition tasks."
        )


def preflight_run_spec(
    project_root: Path,
    run_spec: RunSpec,
    *,
    engine: PresentationEngine,
    runtime_options: Mapping[str, object] | None = None,
    decode_image_assets: bool = False,
    verify_connected_refresh: bool = True,
) -> DisplayRefreshVerification | None:
    """Validate one run and return its launch-only display verification, if requested."""

    _preflight_run_spec(
        ProjectPathResolver(project_root),
        run_spec,
        engine=engine,
        runtime_options=runtime_options,
        decode_image_assets=decode_image_assets,
    )
    if verify_connected_refresh:
        return _verify_connected_refresh_rate(
            [run_spec],
            engine=engine,
            runtime_options=runtime_options,
        )
    return None


def _preflight_run_spec(
    project_paths: ProjectPathResolver,
    run_spec: RunSpec,
    *,
    engine: PresentationEngine,
    runtime_options: Mapping[str, object] | None,
    decode_image_assets: bool,
    session_codes: dict[int, str] | None = None,
) -> None:
    if isinstance(run_spec.attentional_blink, AttentionalBlinkRunSpec):
        raise PreflightError(RETIRED_IMAGE_PAIR_MESSAGE)
    strict_timing = _strict_timing_enabled(runtime_options)
    if strict_timing and not bool((runtime_options or {}).get("fullscreen", True)):
        raise PreflightError(
            "Run preflight failed because strict timing requires fullscreen presentation."
        )
    if strict_timing and bool((runtime_options or {}).get("variable_refresh_enabled", False)):
        raise PreflightError(
            "Run preflight failed because strict timing does not support variable-refresh displays."
        )

    if run_spec.detection is not None and run_spec.detection.gamepad:
        try:
            open_gamepad()
        except (ControllerError, OSError) as exc:
            raise PreflightError(str(exc)) from exc
    _validate_image_assets(project_paths, run_spec, decode=decode_image_assets)
    _validate_display_refresh_timing(run_spec)
    validate_stimulus_exposure(run_spec)
    _validate_stimulus_payloads(run_spec)
    _validate_fixation_timing(run_spec)
    _validate_trigger_timing(run_spec)
    try:
        validate_recording_trigger_schedule(run_spec, runtime_options, session_codes=session_codes)
    except RecordingConfigurationError as exc:
        raise PreflightError(str(exc)) from exc
    display_report = engine.validate_run_spec(run_spec)
    if not display_report.compatible:
        raise PreflightError(
            "Run preflight failed because display timing is incompatible: "
            f"{'; '.join(display_report.errors)}"
        )
    blocking_display_warnings = [
        warning
        for warning in display_report.warnings
        if not (
            not display_report.timing_is_exact and warning.startswith("Approximate frame timing:")
        )
    ]
    if strict_timing and blocking_display_warnings:
        raise PreflightError(
            "Run preflight failed because strict timing does not allow display warnings: "
            f"{'; '.join(blocking_display_warnings)}"
        )


def preflight_session_plan(
    project_root: Path,
    session_plan: SessionPlan,
    *,
    engine: PresentationEngine,
    runtime_options: Mapping[str, object] | None = None,
    decode_image_assets: bool = False,
) -> DisplayRefreshVerification | None:
    """Validate all entries and return the single display check for this visit."""

    ordered_entries = validate_session_structure(session_plan)
    project_paths = ProjectPathResolver(project_root)
    session_codes: dict[int, str] = {}
    for entry in ordered_entries:
        _preflight_run_spec(
            project_paths,
            entry.run_spec,
            session_codes=session_codes,
            engine=engine,
            runtime_options=runtime_options,
            decode_image_assets=decode_image_assets,
        )
        task_modules = [*entry.pre_tasks, *entry.post_tasks]
        for module in task_modules:
            if module.post_question_context is not None:
                try:
                    TaskModuleSpec.model_validate(module)
                except ValueError as exc:
                    raise PreflightError(
                        "Post-condition Questions are incompatible with their original "
                        f"compiled context: {exc}"
                    ) from exc
        _validate_task_assets(
            project_paths,
            task_modules,
            decode=decode_image_assets,
        )
        _validate_task_engine_support(engine, task_modules)
    return _verify_connected_refresh_rate(
        [entry.run_spec for entry in ordered_entries],
        engine=engine,
        runtime_options=runtime_options,
    )


def validate_session_structure(session_plan: SessionPlan) -> list[SessionEntry]:
    """Check the frozen visit before reservation or direct worker execution."""
    blocks = sorted(session_plan.blocks, key=lambda block: block.block_index)
    if not blocks or any(
        block.block_index != index or not block.entries
        or len(block.entries) != len(block.condition_order)
        for index, block in enumerate(blocks)
    ):
        raise PreflightError("Session blocks must be nonempty and numbered consecutively.")
    try:
        SessionPlan.model_validate(session_plan)
        for block in blocks:
            for entry in block.entries:
                SessionEntry.model_validate(entry)
    except ValueError as exc:
        raise PreflightError(
            f"Session randomization provenance or identity is invalid: {exc}"
        ) from exc
    entries = _validate_session_presentation_identity(session_plan)
    run_ids: set[str] = set()
    for index, entry in enumerate(entries):
        if not entry.run_id.strip() or entry.run_id in run_ids:
            raise PreflightError("Session run IDs must be nonempty and unique.")
        run_ids.add(entry.run_id)
        if (entry.run_spec.project_id != session_plan.project_id
                or entry.run_spec.display.refresh_hz != session_plan.refresh_hz):
            raise PreflightError("Session project and refresh rate must match every run.")
        if entry.global_order_index != index:
            raise PreflightError("Session entry ordering is invalid.")
    positions = [
        (block.block_index, index, condition_id)
        for block in blocks for index, condition_id in enumerate(block.condition_order)
    ]
    if positions != [(e.block_index, e.index_within_block, e.condition_id) for e in entries]:
        raise PreflightError("Session block order and positions must match the ordered runs.")
    return entries


def _validate_session_presentation_identity(session_plan: SessionPlan) -> list[SessionEntry]:
    """Check new pooled occurrence metadata while preserving historical plans/reruns."""
    entries = session_plan.ordered_entries()
    if session_plan.ordering_policy is None:
        if any(entry.condition_presentation_index is not None
               or entry.condition_presentation_count is not None for entry in entries):
            raise PreflightError("Presentation identity requires a pooled session ordering policy.")
        return entries
    if (session_plan.ordering_policy not in {"pooled_no_adjacent", "saved_no_adjacent",
                                                   "randomized_blocks", "saved_randomized_blocks"}
            or session_plan.schema_version not in {"1.6.0", "1.7.0", "1.8.0", "1.9.0", "1.10.0"}):
        raise PreflightError("Pooled presentations require SessionPlan schema 1.6.0 or newer.")
    if session_plan.ordering_policy == "saved_no_adjacent" and (
        session_plan.schema_version not in {"1.8.0", "1.9.0"}
    ):
        raise PreflightError("Saved ordering requires SessionPlan schema 1.8.0.")
    if (session_plan.ordering_policy in BLOCK_ORDERING_POLICIES
            and session_plan.schema_version != "1.10.0"):
        raise PreflightError("Randomized blocks require SessionPlan schema 1.10.0.")
    seen: dict[str, tuple[int, int]] = {}
    for entry in entries:
        index, count = entry.condition_presentation_index, entry.condition_presentation_count
        if (type(index) is not int or type(count) is not int
                or index < 1 or index > count):
            raise PreflightError("Session presentation identity is missing or invalid.")
        prior = seen.get(entry.condition_id)
        if prior is not None and (count != prior[1] or index <= prior[0]):
            raise PreflightError("Session presentation indices or counts are inconsistent.")
        seen[entry.condition_id] = (index, count)
    # A rerun or continuation retains the original occurrence numbers and totals.
    if session_plan.continuation is not None or (
        len(entries) == 1 and session_plan.session_id.startswith("recovery-")
    ):
        return entries
    order = [entry.condition_id for entry in entries]
    counts = {key: count for key, (_, count) in seen.items()}
    try:
        if session_plan.ordering_policy in BLOCK_ORDERING_POLICIES:
            expected = condition_order_blocks(order, counts)
        else:
            expected = [validate_saved_condition_order(order, counts)]
    except ValueError as exc:
        raise PreflightError(f"Session presentation order is invalid: {exc}") from exc
    if len(session_plan.blocks) != len(expected) or any(
        not 0 <= block.block_index < len(expected)
        or block.condition_order != expected[block.block_index] for block in session_plan.blocks
    ):
        raise PreflightError("Session block boundaries do not match the presentation counts.")
    return entries
