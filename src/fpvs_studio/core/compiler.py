"""Compile editable project state into neutral execution contracts.

This module keeps the public compiler entry points stable. Focused helper modules own
condition validation, asset resolution, schedule construction, fixation planning, and
shared compiler support.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from fpvs_studio.core.attentional_blink_presets import RECALL_TASK_ID
from fpvs_studio.core.compiler_attentional_blink_stream import (
    compile_attentional_blink_stream_sequence,
)
from fpvs_studio.core.compiler_conditions import (
    select_condition,
    select_conditions,
)
from fpvs_studio.core.compiler_fixation import (
    build_fixation_events,
    resolve_realized_target_count,
)
from fpvs_studio.core.compiler_inputs import CompilationInputs
from fpvs_studio.core.compiler_limits import CompilationLimits, validate_compilation_workload
from fpvs_studio.core.compiler_masking import compile_masking_run, validate_masking_settings
from fpvs_studio.core.compiler_presentation import (
    build_interleaved_text_height_values,
)
from fpvs_studio.core.compiler_schedules import (
    build_detection_sequence,
    build_stimulus_sequence,
    build_trigger_events,
    compile_transition_spec,
)
from fpvs_studio.core.compiler_support import (
    RANDOM_SEED_UPPER_BOUND,
    CompileError,
    check_compilation_cancelled,
    color_to_string,
    compilation_cancellation,
    display_background_color,
    make_run_id,
    make_session_id,
    make_session_run_id,
)
from fpvs_studio.core.compiler_tasks import (
    TaskCompilationInputs,
    compile_condition_tasks,
    compile_modifier_baseline,
    condition_tasks_replace_start_gate,
    relocate_masking_lead_ins,
    resolve_modifier_baseline,
)
from fpvs_studio.core.condition_timing import (
    effective_condition_base_hz,
    resolve_condition_stream_timing,
)
from fpvs_studio.core.enums import SchemaVersion, StimulusModality
from fpvs_studio.core.experiment_categories import require_valid_experiment_category
from fpvs_studio.core.fixation_planning import (
    max_supported_color_changes,
    milliseconds_to_frames,
    minimum_cycles_required,
    onset_frame_bounds,
    required_fixation_frames,
    seconds_to_frames,
)
from fpvs_studio.core.frame_validation import (
    on_off_frames,
)
from fpvs_studio.core.gaussian_background import gray_schedule
from fpvs_studio.core.image_layout import aperture_grid_issue
from fpvs_studio.core.masking import (
    condition_masking,
    masking_catch_source_conditions,
    validate_masking_catch_trials,
)
from fpvs_studio.core.models import (
    AttentionalBlinkStreamSettings,
    Condition,
    ProjectFile,
    RandomizationSeeds,
)
from fpvs_studio.core.peripheral_fixation import fixation_rectangles, schedule_cues
from fpvs_studio.core.presentation import resolve_pre_stream_fixation_seconds
from fpvs_studio.core.randomization import (
    RANDOMIZATION_ALGORITHM_VERSION,
    detection_order_seeds,
    effective_randomization_mode,
    effective_randomization_modes,
    resolve_randomization_seeds,
    run_randomization_spec,
    supports_independent_randomization,
)
from fpvs_studio.core.run_spec import (
    AttentionalBlinkStreamRunSpec,
    ConditionRunSpec,
    DisplayRunSpec,
    FixationStyleSpec,
    RunRandomizationSpec,
    RunSpec,
    TriggerEvent,
)
from fpvs_studio.core.session_ordering import (
    active_saved_condition_order,
    condition_order_blocks,
    condition_presentation_counts,
    constrained_condition_order,
    ordinary_ordering_policy,
    randomized_condition_blocks,
    uses_pooled_condition_order,
    validate_condition_presentation_counts,
)
from fpvs_studio.core.session_plan import SessionBlock, SessionEntry, SessionPlan
from fpvs_studio.core.special_conditions import detection_marker_schedule
from fpvs_studio.core.task_models import TaskPhase, task_requires_text_alignment_schema
from fpvs_studio.core.trigger_codes import (
    FIXATION_LEAD_IN,
    require_available_codes,
    supports_every_image_markers,
    validate_oddball_trigger_code_policy,
)
from fpvs_studio.preprocessing.models import StimulusManifest

__all__ = ["CompileError", "compile_run_spec", "compile_session_plan"]


def compile_run_spec(
    project: ProjectFile,
    *,
    refresh_hz: float,
    condition_id: str | None = None,
    project_root: Path | None = None,
    random_seed: int | None = None,
    run_id: str | None = None,
    realized_target_count: int | None = None,
    manifest: StimulusManifest | None = None,
    resolved_seeds: RandomizationSeeds | None = None,
    condition_presentation_index: int = 1,
) -> RunSpec:
    """Compile one project condition into a dedicated frame-based RunSpec."""

    try:
        require_valid_experiment_category(project)
        require_available_codes(project)
    except ValueError as exc:
        raise CompileError(str(exc)) from exc
    condition = select_condition(project, condition_id)
    randomization = None
    if resolved_seeds is not None or project.settings.session.randomization_mode is not None:
        if not supports_independent_randomization(project, [condition]):
            raise CompileError("Independent randomization is unavailable for native AB/masking.")
        try:
            seeds = resolve_randomization_seeds(
                project, resolved_seeds=resolved_seeds, condition_order_seed=random_seed,
            )
            randomization = run_randomization_spec(
                project, seeds, condition_id=condition.condition_id,
                presentation_index=condition_presentation_index,
            )
        except ValueError as exc:
            raise CompileError(str(exc)) from exc
        random_seed = randomization.stimulus_order_seed
    return _compile_prepared_run(
        CompilationInputs(project, refresh_hz=refresh_hz, project_root=project_root,
                          manifest=manifest),
        condition, random_seed=random_seed if random_seed is not None else 0, run_id=run_id,
        realized_target_count=realized_target_count,
        randomization=randomization,
    )


def _compile_prepared_run(
    inputs: CompilationInputs, condition: Condition, *, random_seed: int,
    run_id: str | None, realized_target_count: int | None,
    previous_base_id: str | None = None,
    is_catch_trial: bool = False,
    masking_source_condition: Condition | None = None,
    randomization: RunRandomizationSpec | None = None,
) -> RunSpec:
    project, refresh_hz = inputs.project, inputs.refresh_hz
    masking = condition_masking(project, condition)
    aperture = condition.presentation.aperture
    if aperture is not None and (
        masking is not None or condition.masking_catch or condition.attentional_blink is not None
    ):
        raise CompileError("Image apertures are unavailable for AB or masking.")
    background = condition.presentation.gaussian_background
    if background is not None and (
        masking is not None or condition.masking_catch or condition.attentional_blink is not None
    ):
        raise CompileError("Gaussian backgrounds are unavailable for AB or masking.")
    if condition.masking_catch:
        try:
            validate_masking_catch_trials(project, [condition], refresh_hz=refresh_hz)
            sources = (
                [masking_source_condition] if masking_source_condition is not None
                else masking_catch_source_conditions(project, condition, refresh_hz=refresh_hz)
            )
            _validate_masking_catch_sources(project, sources, refresh_hz)
        except ValueError as exc:
            raise CompileError(str(exc)) from exc
        source = random.Random(random_seed).choice(sources)
        masking = condition_masking(project, source)
        is_catch_trial = True
    if masking is not None:
        return compile_masking_run(
            project, condition, masking, refresh_hz=refresh_hz,
            project_root=inputs.project_root, random_seed=random_seed, run_id=run_id,
            previous_base_id=previous_base_id,
            is_catch_trial=is_catch_trial,
        )
    prepared = inputs.condition(condition)
    base_set, oddball_set = prepared.base_set, prepared.oddball_set
    if aperture is not None and base_set.modality != StimulusModality.IMAGE:
        raise CompileError("Apertures require image stimuli.")
    if aperture is not None:
        issue = aperture_grid_issue(project.settings, condition.presentation, base_set, oddball_set)
        if issue:
            raise CompileError(f"{condition.name}: {issue}")
    if background is not None and base_set.modality != StimulusModality.IMAGE:
        raise CompileError("Gaussian backgrounds require image stimuli.")
    # Resolve even word-only launches once, preserving manifest errors at this boundary.
    _ = inputs.manifest
    template = inputs.template
    protocol = project.settings.protocol
    base_hz = effective_condition_base_hz(project, condition)
    try:
        stream_timing = resolve_condition_stream_timing(project, condition, refresh_hz)
    except ValueError as exc:
        raise CompileError(str(exc)) from exc
    frames_per_stimulus_value = stream_timing.frames_per_stimulus
    on_frames, off_frames = on_off_frames(
        frames_per_stimulus_value,
        condition.duty_cycle_mode,
    )
    total_oddball_cycles = stream_timing.total_oddball_cycles
    total_stimuli = stream_timing.total_stimuli
    total_frames = stream_timing.total_frames
    presentation = prepared.presentation.model_copy(deep=True)
    resolved_role_presentations = prepared.role_presentations
    attentional_blink: AttentionalBlinkStreamRunSpec | None = None
    recipe = condition.special_condition
    detection_image_seed = None
    if recipe is not None:
        detection_image_seed, trial_seed = detection_order_seeds(
            project, condition, randomization, random_seed,
        )
        if recipe.trial_order_mode == "new":
            recipe = recipe.model_copy(update={"trial_seed": trial_seed})
        stimulus_sequence = build_detection_sequence(
            recipe, base=inputs.stimulus_items(base_set, condition.stimulus_variant),
            oddball=inputs.stimulus_items(oddball_set, condition.stimulus_variant),
            image_seed=detection_image_seed, on_frames=on_frames, off_frames=off_frames,
        )
    elif isinstance(condition.attentional_blink, AttentionalBlinkStreamSettings):
        stimulus_sequence, attentional_blink, presentation = (
            compile_attentional_blink_stream_sequence(
                project, condition, base_set=base_set, t1_set=oddball_set,
                presentation=presentation, refresh_hz=refresh_hz,
                total_cycles=total_oddball_cycles, random_seed=random_seed,
            )
        )
    else:
        text_height_values_by_role = None
        if base_set.modality.value == "word":
            text_height_values_by_role = build_interleaved_text_height_values(
                {
                    "base": resolved_role_presentations["base"].text_height,
                    "oddball": resolved_role_presentations["oddball"].text_height,
                },
                total_stimuli=total_stimuli,
                oddball_every_n=protocol.oddball_every_n,
                random_seed=random_seed,
            )
        base_stimuli = inputs.stimulus_items(base_set, condition.stimulus_variant)
        oddball_stimuli = inputs.stimulus_items(oddball_set, condition.stimulus_variant)
        stimulus_sequence = build_stimulus_sequence(
            total_stimuli=total_stimuli,
            frames_per_stimulus_value=frames_per_stimulus_value,
            on_frames=on_frames, off_frames=off_frames,
            base_stimuli=base_stimuli, oddball_stimuli=oddball_stimuli,
            oddball_every_n=protocol.oddball_every_n, random_seed=random_seed,
            text_height_values_by_role=text_height_values_by_role,
            sequential=(randomization is not None and randomization.modes is not None
                        and randomization.modes.stimulus == "sequential"),
        )

    fixation_settings = project.settings.fixation_task
    if recipe is not None:
        fixation_settings = fixation_settings.model_copy(update={
            "show_cross": recipe.show_fixation, "enabled": False, "peripheral": None,
            "participant_tutorial_enabled": False, "accuracy_task_enabled": False,
        })
        realized_target_count = 0
    target_duration_frames = milliseconds_to_frames(
        fixation_settings.target_duration_ms,
        refresh_hz,
    )
    response_window_frames = seconds_to_frames(
        fixation_settings.response_window_seconds,
        refresh_hz,
    )
    min_gap_frames = milliseconds_to_frames(fixation_settings.min_gap_ms, refresh_hz)
    scored_window = response_window_frames if fixation_settings.accuracy_task_enabled else 0
    max_supported_count = max_supported_color_changes(
        response_window_frames=scored_window,
        peripheral=fixation_settings.peripheral is not None,
        total_frames=total_frames,
        target_duration_frames=target_duration_frames,
        min_gap_frames=min_gap_frames,
    )
    run_rng = random.Random(
        randomization.fixation_onset_seed if randomization is not None else random_seed,
    )
    count_rng = (random.Random(randomization.fixation_count_seed)
                 if randomization is not None else run_rng)
    if recipe is None and randomization is not None and realized_target_count is not None:
        expected_count = resolve_realized_target_count(
            fixation_settings, rng=random.Random(randomization.fixation_count_seed),
            previous_count=None, max_supported_count=max_supported_count,
        )
        if realized_target_count != expected_count:
            raise CompileError("Fixation count disagrees with its independent seed schedule.")
    resolved_target_count = (
        realized_target_count
        if realized_target_count is not None
        else resolve_realized_target_count(
            fixation_settings,
            rng=count_rng,
            previous_count=None,
            max_supported_count=max_supported_count,
        )
    )
    required_frames = required_fixation_frames(
        response_window_frames=scored_window,
        peripheral=fixation_settings.peripheral is not None,
        color_change_count=resolved_target_count,
        target_duration_frames=target_duration_frames,
        min_gap_frames=min_gap_frames,
    )
    if fixation_settings.enabled and total_frames < required_frames:
        minimum_total_cycles, minimum_cycles_per_repeat = minimum_cycles_required(
            required_frames=required_frames,
            frames_per_stimulus=frames_per_stimulus_value,
            oddball_every_n=protocol.oddball_every_n,
            condition_repeat_count=condition.sequence_count,
        )
        raise CompileError(
            "Fixation color-change settings do not fit this condition at the "
            "selected refresh rate. "
            f"Condition '{condition.name}' duration: {total_frames} frames / "
            f"{total_frames / refresh_hz:.2f} s at {refresh_hz:.2f} Hz across "
            f"{total_oddball_cycles} cycle(s). "
            f"Required duration: {required_frames} frames / "
            f"{required_frames / refresh_hz:.2f} s for "
            f"{resolved_target_count} color changes (targets), "
            f"{fixation_settings.target_duration_ms} ms target duration, and "
            f"{fixation_settings.min_gap_ms} ms minimum gap. "
            "Color changes are distributed across the full condition duration. "
            "Scored targets need the full response window within the condition. "
            "Adjust one of these settings: reduce color-change count per condition, "
            "reduce minimum gap, "
            "reduce target duration, or increase cycle count. "
            f"Minimum cycle count needed at {refresh_hz:.2f} Hz: {minimum_total_cycles} total "
            f"({minimum_cycles_per_repeat} per condition repeat with "
            f"{condition.sequence_count} repeat(s))."
        )
    fixation_events = (
        build_fixation_events(
            response_window_frames=scored_window,
            peripheral=fixation_settings.peripheral is not None,
            total_frames=total_frames,
            total_event_count=resolved_target_count,
            target_duration_frames=target_duration_frames,
            min_gap_frames=min_gap_frames,
            rng=run_rng,
            randomized_onsets=(
                randomization is not None
                and effective_randomization_modes(project).fixation == "new"
            ),
            onset_window_frames=(
                onset_frame_bounds(
                    total_frames, refresh_hz,
                    window.earliest_seconds_before_end, window.latest_seconds_before_end,
                )
                if (window := fixation_settings.target_onset_window) is not None
                else None
            ),
        )
        if fixation_settings.enabled
        else []
    )

    task = fixation_settings.peripheral
    if task is not None and fixation_settings.show_cross:
        display = project.settings.display
        if not display.use_current_screen_resolution:
            try:
                fixation_rectangles(task, display.screen_width_px, display.screen_height_px)
            except ValueError as exc:
                raise CompileError(str(exc)) from exc
        cues = schedule_cues(
            task, len(fixation_events),
            seed=randomization.fixation_onset_seed if randomization else random_seed,
        )
        fixation_events = [
            event.model_copy(update={"cue": cue})
            for event, cue in zip(fixation_events, cues, strict=True)
        ]

    every_image = (project.settings.triggers.marker_mode == "every_image"
                   and supports_every_image_markers(project, condition))
    lead_in_frames = seconds_to_frames(
        resolve_pre_stream_fixation_seconds(project.settings.presentation, condition.presentation),
        refresh_hz,
    )
    oddball_code = _project_oddball_trigger_code(project)
    if recipe is not None and recipe.event_markers is not None:
        trigger_events = []
        marker_schedule = detection_marker_schedule(
            recipe, condition_code=condition.trigger_code, oddball_code=oddball_code,
            frames_per_image=frames_per_stimulus_value, lead_in_frames=lead_in_frames,
        )
        for index, (frame, code, label) in enumerate(marker_schedule):
            check_compilation_cancelled(index)
            trigger_events.append(TriggerEvent(frame_index=frame, code=code, label=label))
    else:
        trigger_events = build_trigger_events(
            stimulus_sequence=stimulus_sequence,
            detection=recipe is not None,
            condition_trigger_code=condition.trigger_code,
            oddball_trigger_code=oddball_code,
            base_trigger_code=condition.base_trigger_code if every_image else None,
            t2_trigger_code=attentional_blink.t2_trigger_code if attentional_blink else None,
            distractor_trigger_code=(
                attentional_blink.distractor_trigger_code
                if isinstance(attentional_blink, AttentionalBlinkStreamRunSpec) else None
            ),
        )
    lead_in_code = project.settings.triggers.fixation_lead_in_code
    if (lead_in_code is not None and lead_in_frames and fixation_settings.show_cross
            and recipe is None and attentional_blink is None):
        trigger_events.insert(0, TriggerEvent(
            frame_index=-lead_in_frames, code=lead_in_code, label=FIXATION_LEAD_IN,
        ))
    return RunSpec(
        detection=recipe, detection_image_seed=detection_image_seed,
        marker_mode="every_image" if every_image else "standard",
        schema_version=(
            "1.8.0" if recipe is not None else
            "1.7.0" if randomization is not None else
            "1.6.0" if condition.stream_duration_seconds is not None else "1.3.0"
            if isinstance(attentional_blink, AttentionalBlinkStreamRunSpec)
            else SchemaVersion.V1_1.value
        ),
        run_id=run_id or make_run_id(condition.condition_id),
        project_id=project.meta.project_id,
        project_name=project.meta.name,
        template_id=template.template_id,
        random_seed=random_seed,
        randomization=randomization,
        condition=ConditionRunSpec(
            condition_id=condition.condition_id,
            name=condition.name,
            show_title_on_screen=project.settings.session.show_condition_title_on_screen,
            template_id=template.template_id,
            instructions_text=condition.instructions or None,
            base_hz=base_hz,
            oddball_every_n=protocol.oddball_every_n,
            oddball_hz=(
                base_hz / attentional_blink.target_interval_slots
                if attentional_blink is not None and attentional_blink.target_interval_slots
                else base_hz / protocol.oddball_every_n
            ),
            total_oddball_cycles=total_oddball_cycles,
            total_stimuli=len(stimulus_sequence),
            requested_duration_seconds=condition.stream_duration_seconds,
            stimulus_modality=base_set.modality,
            trigger_code=condition.trigger_code,
        ),
        display=DisplayRunSpec(
            aperture=aperture,
            gaussian_background=background,
            gray_levels=gray_schedule(background, len(stimulus_sequence)),
            image_sampling=(
                "lanczos_v1" if any(e.image_path for e in stimulus_sequence) else None
            ),
            refresh_hz=refresh_hz,
            background_color=display_background_color(project.settings.display.background_color),
            stimulus_width_degrees=project.settings.display.stimulus_width_degrees,
            viewing_distance_cm=project.settings.display.viewing_distance_cm,
            screen_width_cm=project.settings.display.screen_width_cm,
            screen_width_px=project.settings.display.screen_width_px,
            screen_height_px=project.settings.display.screen_height_px,
            use_current_screen_resolution=project.settings.display.use_current_screen_resolution,
            duty_cycle_mode=condition.duty_cycle_mode,
            frames_per_stimulus=frames_per_stimulus_value,
            on_frames=on_frames,
            off_frames=off_frames,
            duty_cycle=on_frames / frames_per_stimulus_value,
            total_frames=total_frames,
        ),
        fixation=FixationStyleSpec(
            peripheral=task.model_copy() if task and fixation_settings.show_cross else None,
            show_cross=fixation_settings.show_cross,
            accuracy_task_enabled=fixation_settings.accuracy_task_enabled,
            participant_tutorial_enabled=(
                fixation_settings.accuracy_task_enabled
                and fixation_settings.participant_tutorial_enabled
            ),
            tutorial=(
                fixation_settings.tutorial.model_copy(deep=True)
                if fixation_settings.tutorial and fixation_settings.accuracy_task_enabled
                and fixation_settings.participant_tutorial_enabled else None
            ),
            default_color=color_to_string(fixation_settings.base_color),
            target_color=color_to_string(fixation_settings.target_color),
            response_key=fixation_settings.response_key,
            response_window_frames=response_window_frames,
            response_keys=[fixation_settings.response_key]
            if fixation_settings.accuracy_task_enabled
            else [],
            cross_size_px=fixation_settings.cross_size_px,
            line_width_px=fixation_settings.line_width_px,
            target_duration_frames=target_duration_frames,
            realized_target_count=sum(event.is_target for event in fixation_events),
        ),
        presentation=presentation,
        attentional_blink=attentional_blink,
        pre_stream_fixation_frames=lead_in_frames,
        stimulus_sequence=stimulus_sequence,
        fixation_events=fixation_events,
        trigger_events=trigger_events,
    )


def _validate_masking_catch_sources(
    project: ProjectFile, sources: list[Condition], refresh_hz: float,
) -> None:
    for source in sources:
        settings = condition_masking(project, source)
        assert settings is not None
        validate_masking_settings(project, source, settings, refresh_hz)


def _project_oddball_trigger_code(project: ProjectFile) -> int:
    triggers = project.settings.triggers
    try:
        return validate_oddball_trigger_code_policy(
            triggers.oddball_trigger_code,
            allow_nonstandard=triggers.allow_nonstandard_oddball_trigger_code,
        )
    except (TypeError, ValueError) as exc:
        raise CompileError(str(exc)) from exc


def compile_session_plan(
    project: ProjectFile,
    *,
    refresh_hz: float,
    project_root: Path | None = None,
    random_seed: int | None = None,
    session_id: str | None = None,
    condition_ids: list[str] | None = None,
    manifest: StimulusManifest | None = None,
    limits: CompilationLimits | None = None,
    cancel_check: Callable[[], None] | None = None,
    resolved_seeds: RandomizationSeeds | None = None,
) -> SessionPlan:
    """Compile a session, optionally bounding untrusted input and honoring cancellation."""
    with compilation_cancellation(
        cancel_check, max_work_units=limits.max_schedule_work if limits is not None else None,
    ):
        if limits is not None:
            validate_compilation_workload(
                project, select_conditions(project, condition_ids),
                refresh_hz=refresh_hz, limits=limits,
            )
        return _compile_session_plan(
            project, refresh_hz=refresh_hz, project_root=project_root,
            random_seed=random_seed, session_id=session_id, condition_ids=condition_ids,
            manifest=manifest,
            resolved_seeds=resolved_seeds,
        )


def _compile_session_plan(
    project: ProjectFile,
    *,
    refresh_hz: float,
    project_root: Path | None = None,
    random_seed: int | None = None,
    session_id: str | None = None,
    condition_ids: list[str] | None = None,
    manifest: StimulusManifest | None = None,
    resolved_seeds: RandomizationSeeds | None = None,
) -> SessionPlan:
    """Compile exact pooled FPVS presentations or the native AB/masking grouping."""

    try:
        require_valid_experiment_category(project)
        require_available_codes(project)
    except ValueError as exc:
        raise CompileError(str(exc)) from exc
    selected_conditions = select_conditions(project, condition_ids)
    try:
        validate_condition_presentation_counts(project, selected_conditions)
    except ValueError as exc:
        raise CompileError(str(exc)) from exc
    pooled_ordering = uses_pooled_condition_order(project, selected_conditions)
    blocked_ordering = (pooled_ordering
                        and project.settings.session.condition_ordering == "randomized_blocks")
    saved_order = None
    seed_snapshot = None
    if pooled_ordering:
        try:
            saved_order = active_saved_condition_order(project, selected_conditions)
            seed_snapshot = resolve_randomization_seeds(
                project, resolved_seeds=resolved_seeds, condition_order_seed=random_seed,
            )
        except ValueError as exc:
            raise CompileError(str(exc)) from exc
        random_seed = seed_snapshot.condition_order_seed
    elif resolved_seeds is not None or project.settings.session.randomization_mode is not None:
        raise CompileError("Independent randomization is unavailable for native AB/masking.")
    presentation_counts = condition_presentation_counts(project, selected_conditions)
    baseline_requirements = resolve_modifier_baseline(project, selected_conditions)
    if random_seed is None:
        random_seed = project.settings.session.session_seed
    session_identifier = session_id or make_session_id(project.meta.project_id, random_seed)
    inputs = CompilationInputs(project, refresh_hz=refresh_hz, project_root=project_root,
                               manifest=manifest)
    _ = inputs.manifest
    session_rng = random.Random(random_seed)
    task_inputs = TaskCompilationInputs(project, project_root)
    fixation_settings = project.settings.fixation_task
    try:
        condition_timings = {
            condition.condition_id: resolve_condition_stream_timing(project, condition, refresh_hz)
            for condition in selected_conditions
        }
    except ValueError as exc:
        raise CompileError(str(exc)) from exc
    target_duration_frames = milliseconds_to_frames(
        fixation_settings.target_duration_ms,
        refresh_hz,
    )
    min_gap_frames = milliseconds_to_frames(fixation_settings.min_gap_ms, refresh_hz)
    scored_window = (
        seconds_to_frames(fixation_settings.response_window_seconds, refresh_hz)
        if fixation_settings.accuracy_task_enabled else 0
    )
    previous_realized_target_count: int | None = None

    blocks: list[SessionBlock] = []
    global_order_index = 0
    repetition_count = project.settings.session.block_count
    shuffle_all = project.settings.session.randomize_across_blocks
    compiled_block_count = 1 if shuffle_all else repetition_count
    # Keep each masking variant contiguous. Its introduction, timed lead-ins
    # and closing screen belong only to that group, even in a mixed visit.
    grouped: dict[str, list[Condition]] = {}
    standard: dict[str, Condition] = {}
    for item in selected_conditions:
        settings = condition_masking(project, item)
        if settings is None:
            standard[item.condition_id] = item
        else:
            grouped.setdefault(settings.variant, []).append(item)
    masking_groups = bool(grouped)
    mixed = masking_groups and bool(standard)
    group_conditions: list[list[tuple[Condition, bool, Condition | None]]] = []
    if masking_groups:
        try:
            validate_masking_catch_trials(project, selected_conditions, refresh_hz=refresh_hz)
            if mixed:
                if any(item.attentional_blink is not None for item in selected_conditions):
                    raise CompileError("Attentional Blink cannot share a visit with masking.")
                if project.settings.session.saved_condition_order is not None:
                    raise CompileError("Saved condition order is unavailable with masking groups.")
                validate_condition_presentation_counts(project, list(standard.values()))
        except ValueError as exc:
            raise CompileError(str(exc)) from exc
        for pool in grouped.values():
            ordinary = [condition for condition in pool if not condition.masking_catch]
            catches = [condition for condition in pool if condition.masking_catch]
            ordered: list[tuple[Condition, bool, Condition | None]] = []
            for _ in range(repetition_count):
                check_compilation_cancelled(_)
                triplet = list(ordinary)
                session_rng.shuffle(triplet)
                ordered.extend((condition, False, None) for condition in triplet)
            settings = condition_masking(project, pool[0])
            assert settings is not None
            if catches:
                catch_condition = catches[0]
                sources = masking_catch_source_conditions(
                    project, catch_condition, pool, refresh_hz=refresh_hz,
                )
                try:
                    _validate_masking_catch_sources(project, sources, refresh_hz)
                except ValueError as exc:
                    raise CompileError(str(exc)) from exc
                source = session_rng.choice(sources)
                ordered.insert(
                    session_rng.randrange(len(ordered) + 1), (catch_condition, True, source),
                )
            elif settings.catch_trial is not None:
                catch_condition = session_rng.choice(pool)
                ordered.insert(
                    session_rng.randrange(len(ordered) + 1), (catch_condition, True, None),
                )
            group_conditions.append(ordered)
        session_rng.shuffle(group_conditions)
    previous_masking_base: dict[str, str] = {}
    masking_occurrence_counts = Counter(
        condition.condition_id for group in group_conditions for condition, _, _ in group
    )
    # An ordinary prefix must not advance the masking variant's random
    # stream. Keep the same seed for its own pool and per-run choices.
    standard_rng = random.Random(random_seed) if mixed else session_rng
    standard_blocks: list[list[tuple[Condition, bool, Condition | None]]] = []
    if pooled_ordering or mixed:
        counts = {key: presentation_counts[key] for key in standard}
        if project.settings.session.condition_ordering == "randomized_blocks":
            try:
                orders = (condition_order_blocks(saved_order, counts)
                          if saved_order is not None else randomized_condition_blocks(
                              counts, seed=random_seed,
                          ))
            except ValueError as exc:
                raise CompileError(str(exc)) from exc
        else:
            orders = [saved_order if saved_order is not None else
                      constrained_condition_order(counts, rng=standard_rng)]
        standard_blocks = [[(standard[key], False, None) for key in order] for order in orders]
    if pooled_ordering or masking_groups:
        compiled_block_count = len(standard_blocks) + len(group_conditions)
    occurrences: dict[str, int] = {}
    for block_index in range(compiled_block_count):
        check_compilation_cancelled()
        masking_block = block_index >= len(standard_blocks) and masking_groups
        if mixed and block_index == len(standard_blocks):
            # Native scenes have their own fixation. An ordinary count must
            # not restrict the first masking draw or shift later scene seeds.
            previous_realized_target_count = None
        block_rng = session_rng if masking_block else standard_rng
        if masking_block:
            block_trials = group_conditions[block_index - len(standard_blocks)]
        elif standard_blocks:
            block_trials = standard_blocks[block_index]
        else:
            block_conditions = list(selected_conditions)
            if shuffle_all:
                block_conditions *= repetition_count
            session_rng.shuffle(block_conditions)
            block_trials = [(condition, False, None) for condition in block_conditions]

        entries: list[SessionEntry] = []
        for index_within_block, trial in enumerate(block_trials):
            check_compilation_cancelled()
            condition, is_catch_trial, masking_source = trial
            masking = condition_masking(project, condition)
            occurrence_index = occurrences.get(condition.condition_id, 0)
            occurrences[condition.condition_id] = occurrence_index + 1
            condition_occurrence_count = (
                masking_occurrence_counts[condition.condition_id] if masking else
                presentation_counts[condition.condition_id]
            )
            run_id = make_session_run_id(
                global_order_index=global_order_index,
                condition_id=condition.condition_id,
            )
            randomization = (
                run_randomization_spec(
                    project, seed_snapshot, condition_id=condition.condition_id,
                    presentation_index=occurrence_index + 1,
                ) if seed_snapshot is not None else None
            )
            run_random_seed = (randomization.stimulus_order_seed if randomization is not None
                               else block_rng.randrange(RANDOM_SEED_UPPER_BOUND))
            condition_total_frames = condition_timings[condition.condition_id].total_frames
            max_supported_count = max_supported_color_changes(
                response_window_frames=scored_window,
                peripheral=fixation_settings.peripheral is not None,
                total_frames=condition_total_frames,
                target_duration_frames=target_duration_frames,
                min_gap_frames=min_gap_frames,
            )
            try:
                realized_target_count = 0
                if condition.special_condition is None:
                    realized_target_count = resolve_realized_target_count(
                        fixation_settings,
                        rng=(random.Random(randomization.fixation_count_seed)
                             if randomization is not None else block_rng),
                        previous_count=(None if randomization is not None
                                        else previous_realized_target_count),
                        max_supported_count=max_supported_count,
                    )
                if (condition.special_condition is None and randomization is not None
                        and fixation_settings.enabled
                        and fixation_settings.target_count_mode == "randomized"
                        and fixation_settings.no_immediate_repeat_count
                        and realized_target_count == previous_realized_target_count):
                    raise CompileError(
                        "Independent fixation schedules conflict with the no-equal-neighbor-count "
                        "rule. Change the fixation seed or disable that count constraint; "
                        "the seeded count will not be rerolled."
                    )
                run_spec = _compile_prepared_run(
                    inputs, condition,
                    random_seed=run_random_seed,
                    run_id=run_id,
                    realized_target_count=realized_target_count,
                    previous_base_id=(
                        previous_masking_base.get(masking.variant) if masking else None
                    ),
                    is_catch_trial=is_catch_trial,
                    masking_source_condition=masking_source,
                    randomization=randomization,
                )
                if masking is not None and run_spec.scene_stream is not None:
                    base_events = [event for event in run_spec.scene_stream.events
                                   if event.role in {"base", "mask"}]
                    previous_masking_base[masking.variant] = base_events[-1].visual_id
                # Only the current entry shares a linked pre/post realization.
                task_inputs.memory_pairs.clear()
                pre_tasks, post_tasks = [
                    compile_condition_tasks(
                        project,
                        condition,
                        phase=phase,
                        block_index=occurrence_index,
                        block_count=condition_occurrence_count,
                        session_seed=random_seed,
                        run_id=run_id,
                        project_root=project_root,
                        run_spec=run_spec,
                        global_order_index=global_order_index,
                        inputs=task_inputs,
                        stream_group_index=index_within_block if masking else None,
                        stream_group_count=len(block_trials) if masking else None,
                    )
                    for phase in (TaskPhase.PRE_CONDITION, TaskPhase.POST_CONDITION)
                ]
                if global_order_index == 0 and baseline_requirements:
                    pre_tasks.insert(0, compile_modifier_baseline(
                        project, baseline_requirements, condition=condition,
                        session_seed=random_seed, run_id=run_id, project_root=project_root,
                        inputs=task_inputs,
                    ))
            except CompileError as exc:
                raise CompileError(
                    f"Condition '{condition.name}' (id '{condition.condition_id}') "
                    f"failed compilation: {exc}"
                ) from exc
            entries.append(
                SessionEntry(
                    global_order_index=global_order_index,
                    block_index=block_index,
                    index_within_block=index_within_block,
                    condition_id=condition.condition_id,
                    condition_name=condition.name,
                    run_id=run_id,
                    run_spec=run_spec,
                    pre_tasks=pre_tasks,
                    post_tasks=post_tasks,
                    condition_presentation_index=occurrence_index + 1 if pooled_ordering else None,
                    condition_presentation_count=(
                        condition_occurrence_count if pooled_ordering else None
                    ),
                    show_condition_start_gate=(
                        False if masking is not None else
                        any(task.task_id == RECALL_TASK_ID for task in post_tasks)
                        or not condition_tasks_replace_start_gate(
                            condition,
                            block_index=occurrence_index,
                            block_count=condition_occurrence_count,
                            global_order_index=global_order_index,
                        )
                    ),
                )
            )
            if (condition.special_condition is None and fixation_settings.enabled
                    and fixation_settings.target_count_mode == "randomized"):
                previous_realized_target_count = realized_target_count
            global_order_index += 1

        if masking_block:
            relocate_masking_lead_ins(entries)
        blocks.append(
            SessionBlock(
                block_index=block_index,
                condition_order=[condition.condition_id for condition, _, _ in block_trials],
                entries=entries,
            )
        )

    return SessionPlan(
        schema_version=(
            "1.10.0" if blocked_ordering else
            "1.9.0" if any(task.post_question_context is not None
                           for block in blocks for entry in block.entries
                           for task in [*entry.pre_tasks, *entry.post_tasks]) else
            "1.8.0" if saved_order is not None else
            "1.7.0" if seed_snapshot is not None else
            "1.5.0" if any(task_requires_text_alignment_schema(task)
                           for block in blocks for entry in block.entries
                           for task in [*entry.pre_tasks, *entry.post_tasks])
            else "1.4.0" if any(is_catch for group in group_conditions for _, is_catch, _ in group)
            else "1.3.0" if masking_groups else SchemaVersion.V1_2.value
        ),
        authored_task_flow=True if masking_groups else None,
        ordering_policy=(
            ordinary_ordering_policy(blocked=blocked_ordering, saved=saved_order is not None)
            if pooled_ordering else None
        ),
        randomization_mode=(
            effective_randomization_mode(project) if seed_snapshot is not None else None
        ),
        randomization_seeds=seed_snapshot,
        randomization_modes=(
            project.settings.session.randomization_modes if seed_snapshot is not None else None
        ),
        randomization_algorithm_version=(
            RANDOMIZATION_ALGORITHM_VERSION if seed_snapshot is not None else None
        ),
        session_id=session_identifier,
        project_id=project.meta.project_id,
        project_name=project.meta.name,
        random_seed=random_seed,
        refresh_hz=refresh_hz,
        block_count=compiled_block_count,
        transition=compile_transition_spec(project),
        blocks=blocks,
        total_runs=global_order_index,
    )
