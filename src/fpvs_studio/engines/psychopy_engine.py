"""PsychoPy-backed renderer for compiled FPVS runs. It lazily imports PsychoPy and executes
one RunSpec at a time while honoring runtime-owned transition, feedback, and trigger
seams. This module owns presentation details only; session flow, fixation scoring, and
neutral export contracts stay outside the engine."""

from __future__ import annotations

import gc
import logging
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from importlib import import_module
from itertools import chain, islice
from pathlib import Path
from time import perf_counter
from typing import Any

from PIL import Image

from fpvs_studio.core.contrast_modulation import (
    is_sinusoidal_neutral_background,
    sinusoidal_contrast_envelope,
)
from fpvs_studio.core.enums import DutyCycleMode, EngineName, RunMode, StimulusModality
from fpvs_studio.core.execution import (
    AttentionalBlinkOnsetRecord,
    FixationTargetOnsetRecord,
    FrameIntervalRecord,
    ImagePreparationMetadata,
    ResponseRecord,
    RunExecutionSummary,
    RuntimeMetadata,
)
from fpvs_studio.core.experiment_categories import RETIRED_IMAGE_PAIR_MESSAGE
from fpvs_studio.core.models import FixationCue
from fpvs_studio.core.paths import resolve_project_relative_path
from fpvs_studio.core.run_spec import FixationEvent, RunSpec, TriggerEvent
from fpvs_studio.engines.base import (
    DetectionHooks,
    FixationTutorialAttemptResult,
    PresentationEngine,
    ResolvedTaskStep,
    TaskEngineInput,
)
from fpvs_studio.engines.graphics_readiness import (
    BudgetEvaluationPhase,
    GraphicsReadinessResult,
    GraphicsReadinessStatus,
    estimate_run_spec_image_memory,
    evaluate_graphics_readiness,
    observe_windows_graphics_budget,
    probe_renderer_from_gl,
)
from fpvs_studio.engines.psychopy_detection import DetectionPrompt
from fpvs_studio.engines.psychopy_graphics_lifetime import (
    GraphicsLifetime,
    release_failed_graphics_frames,
)
from fpvs_studio.engines.psychopy_loader import load_psychopy_modules
from fpvs_studio.engines.psychopy_macos_display import (
    confirm_macos_window_display,
    create_macos_test_keyboard,
    guard_macos_display_link,
    prepare_macos_fullscreen_presentation,
    use_macos_framebuffer_pixels,
)
from fpvs_studio.engines.psychopy_metadata import runtime_metadata_for_run
from fpvs_studio.engines.psychopy_preload import ImagePreload, PreparationProgress
from fpvs_studio.engines.psychopy_scenes import (
    estimate_scene_image_memory,
    prepare_scene_resources,
    scene_frame_draws,
)
from fpvs_studio.engines.psychopy_stimuli import (
    ConditionResourceCleanupError,
    PreparedConditionResources,
    StimulusCleanupReport,
    prepare_condition_resources,
    should_draw_stimulus,
)
from fpvs_studio.engines.psychopy_task_cursor import create_task_cursor
from fpvs_studio.engines.psychopy_tasks import render_task_step
from fpvs_studio.engines.psychopy_text_screens import show_text_screen
from fpvs_studio.engines.psychopy_timing import (
    TimingConfig,
    measure_playback_cadence,
    measure_window_refresh_hz,
    timing_config_for_run,
    timing_violation_reason,
)
from fpvs_studio.engines.psychopy_triggers import build_trigger_lookup, emit_trigger
from fpvs_studio.engines.psychopy_window import (
    build_refresh_probe_window_kwargs,
    build_window_kwargs,
    close_presentation_window,
    confirm_windows_window_display,
    create_fixation_stim,
    create_peripheral_stimuli,
    create_presentation_window,
    drawable_size_px,
    selected_macos_display_id,
    validate_macos_framebuffer,
)
from fpvs_studio.engines.windows_graphics_budget import (
    WindowsGraphicsBudgetObserver,
    activate_renderer_candidates_conservatively,
)
from fpvs_studio.runtime.gamepad import RESPONSE_WARNING
from fpvs_studio.runtime.gamepad_input import FIXATION_BUTTON, FixationSampler
from fpvs_studio.triggers.base import TriggerBackend

LOGGER = logging.getLogger(__name__)
TIMING_DIAGNOSTIC_THRESHOLD_MULTIPLIER = 1.5


@dataclass
class _PreparedPlayback:
    run_spec: RunSpec
    project_root: Path
    resources: PreparedConditionResources
    default_fixation_stim: Any
    graphics_readiness: GraphicsReadinessResult | None
    playback_plan: list[
        tuple[Any | None, Any, tuple[TriggerEvent, ...], tuple[FixationEvent, ...]]
    ]
    image_preparation: ImagePreparationMetadata | None = None


def _draw_layers(background: Any, foreground: Any) -> None:
    background()
    foreground()


def _draw_image_with_contrast(
    stimulus: Any,
    stimulus_draw: Any,
    contrast: float,
) -> None:
    """Apply one precomputed contrast sample immediately before drawing an image."""

    stimulus.contrast = contrast
    stimulus_draw()


def _draw_image_over_background(
    stimulus: Any,
    stimulus_draw: Any,
    opacity: float,
) -> None:
    """Blend a full-contrast image with the cleared window at this sample."""

    stimulus.opacity = opacity
    stimulus_draw()


class PsychoPyEngine(PresentationEngine):
    """PsychoPy-backed presentation engine."""

    def __init__(self) -> None:
        self._psychopy: Any | None = None
        self._visual: Any | None = None
        self._core: Any | None = None
        self._event: Any | None = None
        self._pointer_fade_ms = 0
        self.preparation_progress: Callable[[PreparationProgress], None] | None = None
        self._keyboard_module: Any | None = None
        self._psychopy_logging: Any | None = None
        self._window: Any | None = None
        self._keyboard: Any | None = None
        self._runtime_options: dict[str, object] = {}
        self._aborted = False
        self._interruption: str | None = None
        self._active_run_clock: Any | None = None
        self._prepared_scene: _PreparedPlayback | None = None
        self._graphics_lifetime: GraphicsLifetime | None = None
        self._restore_presentation: Callable[[], None] | None = None

    @property
    def engine_id(self) -> str:
        return EngineName.PSYCHOPY.value

    def probe_displays(self) -> list[dict[str, object]]:
        try:
            psychopy = self._load_psychopy()
        except RuntimeError:
            return []

        monitors = getattr(psychopy, "monitors", None)
        if monitors is None or not hasattr(monitors, "getAllMonitors"):
            return []
        return [{"monitor_name": name} for name in monitors.getAllMonitors()]

    def measure_refresh_hz(
        self,
        *,
        runtime_options: Mapping[str, object] | None = None,
    ) -> float:
        """Measure the current display with a temporary fullscreen PsychoPy window."""

        visual = self._require_visual()
        probe_window = create_presentation_window(
            visual, build_refresh_probe_window_kwargs(runtime_options),
        )
        graphics_lifetime = None
        restore_presentation = None
        try:
            presentation = prepare_macos_fullscreen_presentation()
            if presentation is not None:
                activate_presentation, restore_presentation = presentation
            if sys.platform == "darwin":
                confirm_macos_window_display(
                    probe_window, selected_macos_display_id(runtime_options or {}),
                )
            elif sys.platform == "win32":
                confirm_windows_window_display(probe_window, runtime_options or {})
            guard_macos_display_link(probe_window)
            use_macos_framebuffer_pixels(probe_window)
            if presentation is not None:
                activate_presentation()
            graphics_lifetime = GraphicsLifetime(probe_window)
            measured = measure_window_refresh_hz(probe_window)
            if sys.platform == "win32":
                confirm_windows_window_display(probe_window, runtime_options or {})
            return measured
        finally:
            try:
                if graphics_lifetime is not None:
                    graphics_lifetime.activate()
            finally:
                if graphics_lifetime is not None:
                    graphics_lifetime.retire()
                try:
                    close_presentation_window(probe_window)
                finally:
                    if restore_presentation is not None:
                        restore_presentation()

    def open_session(
        self,
        *,
        runtime_options: Mapping[str, object] | None = None,
    ) -> None:
        if self._window is not None:
            if self._graphics_lifetime is not None:
                self._graphics_lifetime.assert_owner()
            self._runtime_options = dict(runtime_options or {})
            return

        psychopy = self._load_psychopy()
        visual = psychopy.visual
        keyboard_module = psychopy.hardware.keyboard
        self._event = getattr(psychopy, "event", self._event)

        self._runtime_options = dict(runtime_options or {})
        # Mac source only supports Test/Pilot. Select foreground input before
        # opening its surface so denied global HID permissions cannot strand it.
        mac_keyboard = (
            create_macos_test_keyboard(keyboard_module) if sys.platform == "darwin" else None
        )
        LOGGER.info("Opening presentation window")
        self._window = create_presentation_window(
            visual, build_window_kwargs(self._runtime_options),
        )
        try:
            presentation = (
                prepare_macos_fullscreen_presentation()
                if self._runtime_options.get("fullscreen", True) else None
            )
            if presentation is not None:
                activate_presentation, self._restore_presentation = presentation
            if sys.platform == "darwin":
                confirm_macos_window_display(
                    self._window, selected_macos_display_id(self._runtime_options),
                )
            elif sys.platform == "win32":
                confirm_windows_window_display(self._window, self._runtime_options)
            guard_macos_display_link(self._window)
            use_macos_framebuffer_pixels(self._window)
            if presentation is not None:
                activate_presentation()
            self._graphics_lifetime = GraphicsLifetime(self._window)
            # Studio records the returned flip times and evaluates timing after playback.
            self._window.recordFrameIntervals = False
            self._keyboard = (
                mac_keyboard if mac_keyboard is not None else keyboard_module.Keyboard()
            )
            self._keyboard.clearEvents()
        except BaseException as error:
            release_failed_graphics_frames(error)
            self.close_session()
            raise
        self._aborted = False
        LOGGER.info("Presentation window and keyboard ready")

    def current_display_size_px(self) -> tuple[int, int] | None:
        window = self._window
        if window is None:
            return None
        if sys.platform == "darwin":
            # Report the realized backing pixels for the runtime mismatch guard.
            size = window.frameBufferSize
            return (int(size[0]), int(size[1]))
        return drawable_size_px(window)

    def show_transition_screen(
        self,
        *,
        heading: str,
        body: str | None = None,
        countdown_seconds: float | None = None,
        continue_key: str | None = None,
        continue_prompt: str | None = None,
    ) -> bool:
        return self._show_text_screen(
            heading=heading,
            body=body,
            countdown_seconds=countdown_seconds,
            continue_key=continue_key,
            continue_prompt=continue_prompt,
        )

    def show_block_break_screen(
        self,
        *,
        completed_block_index: int,
        total_block_count: int,
        next_block_index: int,
    ) -> bool:
        heading = f"Block {completed_block_index + 1} of {total_block_count} complete."
        body = f"Press Space to continue to Block {next_block_index + 1}."
        return self._show_text_screen(
            heading=heading,
            body=body,
            countdown_seconds=None,
            continue_key="space",
            continue_prompt=None,
        )

    def show_condition_feedback_screen(
        self,
        *,
        heading: str,
        body: str,
        continue_key: str,
    ) -> bool:
        return self._show_text_screen(
            heading=heading,
            body=body,
            countdown_seconds=None,
            continue_key=continue_key,
            continue_prompt=None,
        )

    def run_fixation_tutorial_attempt(
        self,
        run_spec: RunSpec,
        *,
        target_delay_seconds: float,
        practice_cue: FixationCue | None = None,
        project_root: Path | None = None,
    ) -> FixationTutorialAttemptResult:
        self.open_session(runtime_options=self._runtime_options)
        visual = self._require_visual()
        window = self._require_window()
        keyboard = self._require_keyboard()
        if run_spec.fixation.peripheral is not None:
            stimuli = create_peripheral_stimuli(visual=visual, window=window, run_spec=run_spec)
            if practice_cue is None or practice_cue != run_spec.fixation.peripheral.cue_for(
                practice_cue.region,
            ):
                raise ValueError("A peripheral practice attempt needs a matching cue.")
            fixation_stim: Any = stimuli["normal"]
            changed_stim = stimuli[practice_cue.region]
        else:
            fixation_stim = create_fixation_stim(visual=visual, window=window, run_spec=run_spec)
            changed_stim = fixation_stim
        target_delay_frames = max(
            1,
            round(float(target_delay_seconds) * float(run_spec.display.refresh_hz)),
        )
        response_window_frames = max(1, run_spec.fixation.response_window_frames)
        response_key = run_spec.fixation.response_key
        key_list = [response_key, "escape"]
        previous_record_frame_intervals = bool(getattr(window, "recordFrameIntervals", False))
        window.recordFrameIntervals = False
        if hasattr(window, "frameIntervals"):
            window.frameIntervals = []
        sampler = None
        prepared = None

        def draw_practice_image(frame: int) -> None:
            if prepared is not None:
                frames = prepared.playback_plan
                draw = frames[frame % len(frames)][0]
                if draw is not None:
                    draw()

        try:
            if project_root is not None:
                if not run_spec.supports_tutorial_images:
                    raise ValueError("Image practice requires a standard FPVS image condition.")
                cycle_frames = (
                    run_spec.condition.oddball_every_n * run_spec.display.frames_per_stimulus
                )
                target_delay_frames = max(target_delay_frames, cycle_frames)
                prepared = self._prepare_tutorial_images(
                    run_spec, project_root, target_delay_frames + response_window_frames,
                    cycle_frames,
                )
            if run_spec.fixation.accuracy_task_enabled:
                sampler = FixationSampler.start(response_window_frames)
            keyboard.clearEvents()
            if practice_cue is None:
                fixation_stim.lineColor = run_spec.fixation.default_color
            for frame_index in range(target_delay_frames):
                if self._aborted:
                    return FixationTutorialAttemptResult(hit=False, aborted=True)
                draw_practice_image(frame_index)
                fixation_stim.draw()
                window.flip()
                if self._tutorial_escape_pressed(keyboard, key_list=key_list):
                    return FixationTutorialAttemptResult(hit=False, aborted=True)

            keyboard.clock.reset()
            keyboard.clearEvents()
            if practice_cue is None:
                fixation_stim.lineColor = run_spec.fixation.target_color
            for frame_index in range(response_window_frames):
                if self._aborted:
                    return FixationTutorialAttemptResult(hit=False, aborted=True)
                draw_practice_image(target_delay_frames + frame_index)
                if practice_cue is None or frame_index < run_spec.fixation.target_duration_frames:
                    changed_stim.draw()
                else:
                    fixation_stim.draw()
                window.flip()
                if sampler:
                    sampler.present(frame_index)
                keys = keyboard.getKeys(
                    keyList=key_list,
                    waitRelease=False,
                    clear=True,
                )
                for key in keys:
                    key_name = getattr(key, "name", str(key))
                    if key_name == "escape":
                        self._aborted = True
                        return FixationTutorialAttemptResult(hit=False, aborted=True)
                    if key_name == response_key:
                        key_rt = getattr(key, "rt", None)
                        reaction_time_s = (
                            float(key_rt)
                            if key_rt is not None
                            else frame_index / float(run_spec.display.refresh_hz)
                        )
                        return FixationTutorialAttemptResult(
                            hit=True,
                            reaction_time_s=reaction_time_s,
                        )
                if sampler and (rt := sampler.practice_rt()) is not None:
                    return FixationTutorialAttemptResult(
                        hit=True,
                        reaction_time_s=rt,
                    )
            return FixationTutorialAttemptResult(hit=False)
        finally:
            if sampler:
                sampler.close()
            if prepared is not None:
                prepared.playback_plan.clear()
                prepared.resources.release()
            window.recordFrameIntervals = previous_record_frame_intervals
            if hasattr(window, "frameIntervals"):
                window.frameIntervals = []

    def _prepare_tutorial_images(
        self, run_spec: RunSpec, project_root: Path, frames_needed: int, cycle_frames: int,
    ) -> _PreparedPlayback:
        # Reuse the experiment renderer with a short, whole-cycle prefix.
        # This display-only copy never enters acquisition, scoring, or export.
        cycles = (frames_needed + cycle_frames - 1) // cycle_frames
        count = cycles * run_spec.condition.oddball_every_n
        sequence = run_spec.stimulus_sequence[:count]
        display = run_spec.display.model_copy(update={
            "total_frames": len(sequence) * run_spec.display.frames_per_stimulus,
            "gray_levels": run_spec.display.gray_levels[:count],
        })
        sample = run_spec.model_copy(update={
            "display": display,
            "fixation": run_spec.fixation.model_copy(update={"show_cross": False}),
            "stimulus_sequence": sequence,
            "trigger_events": [],
            "fixation_events": [],
        })
        return self._prepare_condition_playback(sample, project_root)

    def prepare_condition(
        self,
        run_spec: RunSpec,
        project_root: Path,
        *,
        runtime_options: Mapping[str, object] | None = None,
    ) -> None:
        """Upload a scene before its authored instructions and timed fixation."""

        if self._prepared_scene is not None:
            raise RuntimeError("A prepared scene must be played or its session closed first.")
        if run_spec.scene_stream is None:
            return
        self.open_session(runtime_options=runtime_options)
        self._prepared_scene = self._prepare_condition_playback(run_spec, project_root)

    def _prepare_condition_playback(
        self, run_spec: RunSpec, project_root: Path,
    ) -> _PreparedPlayback:
        visual = self._require_visual()
        window = self._require_window()
        resources: PreparedConditionResources | None = None
        try:
            self._drain_graphics_deletions()
            validate_macos_framebuffer(window, run_spec)
            if run_spec.scene_stream is not None:
                window.colorSpace = "rgb"
                window.color = run_spec.scene_stream.background_rgb
            else:
                window.color = run_spec.display.background_color
            default_fixation_stim = None
            target_fixation_stim = None
            fixation_stimuli: tuple[Any, ...] = ()
            peripheral: dict[str, Any] = {}
            if run_spec.fixation.show_cross and run_spec.fixation.peripheral is not None:
                peripheral = create_peripheral_stimuli(
                    visual=visual, window=window, run_spec=run_spec,
                )
                default_fixation_stim = peripheral["normal"]
                fixation_stimuli = tuple(peripheral.values())
            elif run_spec.fixation.show_cross:
                default_fixation_stim = create_fixation_stim(
                    visual=visual, window=window, run_spec=run_spec,
                    color=run_spec.fixation.default_color,
                )
                target_fixation_stim = create_fixation_stim(
                    visual=visual, window=window, run_spec=run_spec,
                    color=run_spec.fixation.target_color,
                )
                fixation_stimuli = (default_fixation_stim, target_fixation_stim)
            preload = (
                ImagePreload(run_spec, visual, window, self.preparation_progress)
                if run_spec.display.image_sampling is not None else None
            )
            try:
                graphics_context = self._graphics_readiness_before_preparation(
                    project_root, run_spec, preload,
                )
                prepare_resources = (
                    prepare_scene_resources if run_spec.scene_stream is not None
                    else prepare_condition_resources
                )
                resources = prepare_resources(
                    visual=visual, window=window, project_root=project_root,
                    run_spec=run_spec, fixation_stimuli=fixation_stimuli, preload=preload,
                )
            finally:
                if preload is not None:
                    preload.close()
            if not resources.ready:
                raise RuntimeError("Condition graphics resources did not reach READY state.")
            readiness = self._graphics_readiness_after_preparation(graphics_context)
            plan = self._build_playback_plan(
                run_spec, prepared_sequence=resources.prepared_sequence,
                background_draws=(
                    resources.background_draws if run_spec.display.gaussian_background else ()
                ),
                default_fixation_stim=default_fixation_stim,
                target_fixation_stim=target_fixation_stim, peripheral=peripheral,
            )
            image_preparation = None
            if preload is not None:
                image_preparation = ImagePreparationMetadata(
                    method="lanczos_v1", duration_s=perf_counter() - preload.start,
                    source_to_target_px=sorted(preload.grids),
                )
                preload.finish()
            return _PreparedPlayback(
                run_spec, project_root, resources, default_fixation_stim, readiness, plan,
                image_preparation,
            )
        except BaseException as error:
            release_failed_graphics_frames(error)
            if resources is not None:
                resources.release()
            self.close_session()
            raise

    def _begin_playback(
        self, run_spec: RunSpec, *, runtime_options: Mapping[str, object] | None,
    ) -> None:
        """Acquire the display after validating playback and trigger requirements."""
        self.open_session(runtime_options=runtime_options)
        self._aborted = False

    def run_condition(
        self,
        run_spec: RunSpec,
        project_root: Path,
        *,
        runtime_options: Mapping[str, object] | None = None,
        trigger_backend: TriggerBackend | None = None,
        detection_hooks: DetectionHooks | None = None,
    ) -> RunExecutionSummary:
        if (run_spec.detection is None) != (detection_hooks is None):
            raise ValueError("Detection playback requires a matching response recorder.")
        if trigger_backend is None:
            raise ValueError(
                "Runtime must supply a connected trigger backend before playback. "
                "Test and pilot launches must supply an explicit log-only backend."
            )
        options = runtime_options or {}
        no_output_mode = (
            options.get("experiment_test_mode") is True or options.get("pilot_mode") is True
        )
        if trigger_backend.emits_external_markers and no_output_mode:
            raise ValueError(
                "Experiment Test Mode and Pilot Study Mode require a log-only backend."
            )
        if not trigger_backend.emits_external_markers and not no_output_mode:
            raise ValueError(
                "Recording playback requires an external marker backend. Log-only output "
                "is permitted only in explicit Experiment Test Mode or Pilot Study Mode."
            )
        if not run_spec.trigger_events:
            raise ValueError("Condition playback requires a compiled trigger schedule.")
        if (
            run_spec.attentional_blink is not None
            and run_spec.attentional_blink.layout != "letter_stream"
        ):
            raise ValueError(RETIRED_IMAGE_PAIR_MESSAGE)
        self._begin_playback(run_spec, runtime_options=runtime_options)
        started_at = datetime.now(timezone.utc)

        core = self._require_core()
        window = self._require_window()
        keyboard = self._require_keyboard()
        self._runtime_options = dict(runtime_options or {})
        timing_config = self._timing_config_for_run(run_spec)
        abort_reason: str | None = None
        warmup_intervals: list[float] = []
        pre_stream_qc_frames = 0
        stream_onset_interval_s: float | None = None
        raw_frame_intervals: list[float | None] = [None] * run_spec.display.total_frames
        flip_timestamps_complete = True
        raw_responses: list[tuple[str, int, float | None]] = []
        raw_fixation_target_onsets: list[tuple[int, int, float]] = []
        ab_events = run_spec.stimulus_sequence if run_spec.attentional_blink is not None else []
        ab_onset_indices = {event.on_start_frame: event.sequence_index for event in ab_events}
        ab_onset_times: list[float | None] = [None] * len(ab_events)
        first_stream_flip_time: float | None = None
        completed_frames = 0
        resources: PreparedConditionResources | None = None
        cleanup_report: StimulusCleanupReport | None = None
        graphics_readiness: GraphicsReadinessResult | None = None
        keyboard_backend: str | None = None
        cache_gpu_synchronized = False
        cache_unique_variant_count = 0
        playback_plan: list[
            tuple[
                Any | None,
                Any,
                tuple[TriggerEvent, ...],
                tuple[FixationEvent, ...],
            ]
        ] = []
        preparation_succeeded = False
        condition_failed = False
        stimulus_draw: Any | None = None

        try:
            if run_spec.scene_stream is not None:
                prepared = self._prepared_scene
                if prepared is None:
                    raise RuntimeError(
                        "Call prepare_condition before scene pre-tasks and playback."
                    )
                if prepared.run_spec is not run_spec or prepared.project_root != project_root:
                    raise RuntimeError("Prepared scene does not match this condition run.")
                self._prepared_scene = None
                window.colorSpace = "rgb"
                window.color = run_spec.scene_stream.background_rgb
            else:
                if self._prepared_scene is not None:
                    raise RuntimeError("A different scene condition is already prepared.")
                prepared = self._prepare_condition_playback(run_spec, project_root)
            resources = prepared.resources
            default_fixation_stim = prepared.default_fixation_stim
            cache_gpu_synchronized = resources.gpu_synchronized
            cache_unique_variant_count = len(resources.stimuli)
            graphics_readiness = prepared.graphics_readiness
            playback_plan = prepared.playback_plan
            backgrounds = resources.background_draws if run_spec.display.gaussian_background else ()
            prompt = None
            trial_count = 1
            trial_frames = run_spec.display.total_frames
            if run_spec.detection is not None and detection_hooks is not None:
                recipe = run_spec.detection
                trial_count = recipe.trials
                trial_frames = recipe.images_per_trial * run_spec.display.frames_per_stimulus
                prompt = DetectionPrompt(
                    recipe=recipe, hooks=detection_hooks, keyboard=keyboard, window=window,
                    visual=self._require_visual(), event=self._event, aborted=lambda: self._aborted,
                    pointer_fade_ms=self._pointer_fade_ms,
                )
            pre_stream_trigger = next((
                event for event in run_spec.trigger_events
                if event.frame_index == -1 and event.label == "condition_start"
            ), None)
            detection_lead_in = run_spec.detection_lead_in_marker
            lead_in = run_spec.fixation_lead_in_marker or detection_lead_in
            lead_in_callback = (
                partial(
                    emit_trigger, trigger_backend=trigger_backend, active_run_clock=None,
                    code=lead_in.code, label=lead_in.label, frame_index=lead_in.frame_index,
                ) if lead_in is not None else None
            )
            response_keys = list(dict.fromkeys((*run_spec.fixation.response_keys, "escape")))
            escape_keys = ["escape"]
            flip = window.flip
            call_on_flip = window.callOnFlip
            get_keys = keyboard.getKeys
            keyboard_clock = keyboard.clock
            keyboard_backend = self._keyboard_backend_name(keyboard)
            capture_key_timestamps = keyboard_backend in {"ptb", "iohub"}
            keyboard_flip_time_offset: float | None = None
            self._active_run_clock = core.Clock()
            reset_run_clock = getattr(self._active_run_clock, "reset", None)
            run_clock_get_time = self._active_run_clock.getTime

            keyboard.clock.reset()
            keyboard.clearEvents()

            warmup_clock = core.Clock()
            warmup_last_flip_time: float | None = None
            warmup_last_flip_has_timestamp = False
            lead_in_frames = max(
                0,
                int(getattr(run_spec, "pre_stream_fixation_frames", 0)),
            )
            blank_warmup_frames = max(0, timing_config.warmup_frames - lead_in_frames)
            pre_stream_frame_count = max(timing_config.warmup_frames, lead_in_frames)
            if run_spec.scene_stream is not None:
                # Native scenes have their own authored pre-task fixation. Resources
                # are already synchronized; an ordinary warmup would inject blanks.
                pre_stream_frame_count = 0
            marker_baseline = None
            marker_draws: tuple[Callable[[], None], ...] = ()
            if options.get("optical_marker") is not None:
                from fpvs_studio.engines.optical_marker import prepare_patch

                marker_baseline, marker_draws = prepare_patch(
                    window, run_spec, resources.prepared_sequence, options,
                    pre_stream_frames=pre_stream_frame_count,
                )
            keyboard_clock_armed = False
            sampler = (
                FixationSampler.start(trial_frames)
                if run_spec.fixation.accuracy_task_enabled and run_spec.detection is None
                else None
            )
            gc_was_enabled = gc.isenabled()
            if gc_was_enabled:
                gc.disable()
            try:
                for warmup_frame_index in range(pre_stream_frame_count):
                    if lead_in_frames > 0 and warmup_frame_index > 0:
                        keys = get_keys(
                            keyList=escape_keys,
                            waitRelease=False,
                            clear=True,
                        )
                        if any(getattr(key, "name", str(key)) == "escape" for key in keys):
                            self._aborted = True
                            abort_reason = "Escape pressed before condition playback."
                            break

                    if warmup_frame_index + 1 == pre_stream_frame_count:
                        keyboard_clock.reset()
                        keyboard.clearEvents()
                        keyboard_flip_time_offset = (
                            self._keyboard_flip_time_offset(keyboard_clock)
                            if capture_key_timestamps
                            else None
                        )
                        keyboard_clock_armed = True

                    if backgrounds:
                        backgrounds[0]()
                    if (
                        warmup_frame_index >= blank_warmup_frames
                        and default_fixation_stim is not None
                    ):
                        default_fixation_stim.draw()
                    if (
                        lead_in_callback is not None
                        and warmup_frame_index == blank_warmup_frames
                        and (detection_lead_in is not None or default_fixation_stim is not None)
                    ):
                        call_on_flip(lead_in_callback)
                    if marker_baseline is not None:
                        marker_baseline()
                    flip_time = flip()
                    pre_stream_qc_frames += 1
                    current_time_s = (
                        float(flip_time) if flip_time is not None else warmup_clock.getTime()
                    )
                    current_has_timestamp = flip_time is not None
                    if (
                        warmup_last_flip_time is not None
                        and warmup_last_flip_has_timestamp == current_has_timestamp
                    ):
                        interval_s = current_time_s - warmup_last_flip_time
                        warmup_intervals.append(interval_s)
                    warmup_last_flip_time = current_time_s
                    warmup_last_flip_has_timestamp = current_has_timestamp

                if not self._aborted:
                    if not keyboard_clock_armed:
                        keyboard_clock.reset()
                        keyboard.clearEvents()
                        keyboard_flip_time_offset = (
                            self._keyboard_flip_time_offset(keyboard_clock)
                            if capture_key_timestamps
                            else None
                        )
                    # Exclude warmup while keeping the optional condition marker and
                    # subsequent stream markers on one continuous trigger clock.
                    if callable(reset_run_clock):
                        reset_run_clock()

                    if pre_stream_trigger is not None:
                        call_on_flip(
                            self._emit_trigger,
                            trigger_backend,
                            pre_stream_trigger.code,
                            pre_stream_trigger.label,
                            -1,
                        )
                        # One neutral flip keeps the condition byte separate from
                        # the first image marker without shifting stream frames.
                        if backgrounds:
                            backgrounds[0]()
                        marker_flip_time = flip()
                        warmup_last_flip_has_timestamp = marker_flip_time is not None
                        warmup_last_flip_time = (
                            float(marker_flip_time)
                            if marker_flip_time is not None else run_clock_get_time()
                        )

                    frames = enumerate(playback_plan)
                    for trial in range(1, trial_count + 1):
                        # End each trial on a measured offset flip. Response time and
                        # inter-trial work must never extend a stimulus frame interval.
                        segment = frames if prompt is None else islice(frames, trial_frames)
                        last_flip_time: float | None = None
                        last_flip_has_timestamp = False
                        for frame_index, frame_plan in segment:
                            if self._aborted:
                                break
                            (
                                stimulus_draw,
                                fixation_draw,
                                trigger_events,
                                target_onset_events,
                            ) = frame_plan
                            if stimulus_draw is not None:
                                stimulus_draw()
                            if fixation_draw is not None:
                                fixation_draw()

                            # Trigger writes are the only experiment callbacks on a timed
                            # flip; fixation timing uses the returned flip timestamp.
                            for trigger_event in trigger_events:
                                call_on_flip(
                                    self._emit_trigger,
                                    trigger_backend,
                                    trigger_event.code,
                                    trigger_event.label,
                                    frame_index,
                                )
                            if marker_draws:
                                marker_draws[frame_index]()
                            flip_time = flip()
                            if sampler:
                                sampler.present(frame_index)
                            current_has_timestamp = flip_time is not None
                            if current_has_timestamp:
                                current_time_s = float(flip_time)
                            else:
                                current_time_s = run_clock_get_time()
                                flip_timestamps_complete = False
                            if frame_index == 0 and current_has_timestamp:
                                first_stream_flip_time = current_time_s
                            ab_index = ab_onset_indices.get(frame_index)
                            if (
                                ab_index is not None and current_has_timestamp
                                and first_stream_flip_time is not None
                            ):
                                ab_onset_times[ab_index] = current_time_s - first_stream_flip_time
                            if (
                                target_onset_events
                                and current_has_timestamp
                                and keyboard_flip_time_offset is not None
                            ):
                                target_onset_time_s = current_time_s + keyboard_flip_time_offset
                                raw_fixation_target_onsets.extend(
                                    (
                                        fixation_event.event_index,
                                        frame_index,
                                        target_onset_time_s,
                                    )
                                    for fixation_event in target_onset_events
                                )
                            if (
                                frame_index == 0
                                and warmup_last_flip_time is not None
                                and warmup_last_flip_has_timestamp
                                and current_has_timestamp
                            ):
                                stream_onset_interval_s = current_time_s - warmup_last_flip_time
                            if (
                                last_flip_time is not None
                                and last_flip_has_timestamp == current_has_timestamp
                            ):
                                raw_frame_intervals[frame_index - 1] = (
                                    current_time_s - last_flip_time
                                )
                            last_flip_time = current_time_s
                            last_flip_has_timestamp = current_has_timestamp
                            completed_frames = frame_index + 1

                            if self._aborted:
                                break
                            abort_reason = self._capture_response_batch(
                                get_keys(
                                    keyList=response_keys,
                                    waitRelease=False,
                                    clear=True,
                                ),
                                frame_index=frame_index,
                                raw_responses=raw_responses,
                                abort_reason=abort_reason,
                                capture_timestamps=capture_key_timestamps,
                            )
                            if self._aborted:
                                break

                        if completed_frames > 0 and last_flip_time is not None:
                            # This is an offset boundary, not another compiled frame. It
                            # removes a continuous final image and closes a final blank_50
                            # interval without changing the compiled cadence or triggers.
                            if backgrounds:
                                frames_per_image = run_spec.display.frames_per_stimulus
                                cycle = (completed_frames - 1) // frames_per_image
                                backgrounds[cycle]()
                            if default_fixation_stim is not None:
                                default_fixation_stim.draw()
                            if marker_baseline is not None:
                                marker_baseline()
                            terminal_flip_time = flip()
                            if sampler:
                                sampler.finish()
                            terminal_has_timestamp = terminal_flip_time is not None
                            if terminal_has_timestamp:
                                terminal_time_s = float(terminal_flip_time)
                            else:
                                terminal_time_s = run_clock_get_time()
                                flip_timestamps_complete = False
                            if last_flip_has_timestamp == terminal_has_timestamp:
                                raw_frame_intervals[completed_frames - 1] = (
                                    terminal_time_s - last_flip_time
                                )
                            if not self._aborted:
                                abort_reason = self._capture_response_batch(
                                    get_keys(
                                        keyList=response_keys,
                                        waitRelease=False,
                                        clear=True,
                                    ),
                                    frame_index=completed_frames - 1,
                                    raw_responses=raw_responses,
                                    abort_reason=abort_reason,
                                    capture_timestamps=capture_key_timestamps,
                                )

                        if self._aborted or prompt is None or detection_hooks is None:
                            break
                        if gc_was_enabled:
                            gc.enable()
                        decision = prompt.ask(trial)
                        # Keep an accepted response even if the next swap fails.
                        detection_hooks.record(trial, decision)
                        flip()
                        if decision.answer is None:
                            self._aborted = True
                            abort_reason = "Aborted during the detection question."
                            break
                        if trial < trial_count:
                            if gc_was_enabled:
                                gc.disable()
                            if default_fixation_stim is not None:
                                default_fixation_stim.draw()
                            flip()
            finally:
                if gc_was_enabled:
                    gc.enable()
                if sampler:
                    sampler.close()

            finished_at = datetime.now(timezone.utc)
            observations = sampler.observations() if sampler else []
            if observations:
                raw_responses.extend((FIXATION_BUTTON, frame, None) for frame, _ in observations)
                raw_responses.sort(key=lambda response: response[1])
            preparation_succeeded = True
        except BaseException as error:
            release_failed_graphics_frames(error)
            condition_failed = True
            raise
        finally:
            stimulus_draw = None
            playback_plan.clear()
            if resources is not None:
                cleanup_report = resources.release()
                if not cleanup_report.succeeded:
                    self.close_session()
                    if preparation_succeeded:
                        raise ConditionResourceCleanupError(cleanup_report)
                    LOGGER.error(
                        "Condition cleanup failed while another playback error was active; "
                        "the graphics context was closed."
                    )
            if condition_failed:
                # A failed swap or callOnFlip callback leaves front-buffer and callback
                # state uncertain. Invalidate the session only after condition-owned GL
                # objects have had a chance to release against the live context.
                self.close_session()
            self._active_run_clock = None

        frame_intervals = [
            FrameIntervalRecord(frame_index=frame_index, interval_s=interval_s)
            for frame_index, interval_s in enumerate(raw_frame_intervals)
            if interval_s is not None
        ]
        playback_cadence = measure_playback_cadence(
            run_spec,
            completed_frames=completed_frames,
            frame_intervals=frame_intervals,
            flip_timestamps_complete=flip_timestamps_complete,
        )
        observed = iter(sample for _, sample in observations)
        response_log = [
            ResponseRecord(
                response_index=response_index,
                gamepad=next(observed) if key == FIXATION_BUTTON and observations else None,
                key=key,
                frame_index=frame_index,
                time_s=time_s,
            )
            for response_index, (key, frame_index, time_s) in enumerate(raw_responses)
        ]
        fixation_target_onsets = [
            FixationTargetOnsetRecord(
                event_index=event_index,
                frame_index=frame_index,
                time_s=time_s,
            )
            for event_index, frame_index, time_s in raw_fixation_target_onsets
        ]
        attentional_blink_onsets: list[AttentionalBlinkOnsetRecord] | None = None
        if run_spec.attentional_blink is not None:
            attentional_blink_onsets = []
            for event in ab_events:
                if event.on_start_frame >= completed_frames:
                    break
                assert event.phase is not None and event.slot_index is not None
                attentional_blink_onsets.append(
                    AttentionalBlinkOnsetRecord(
                        sequence_index=event.sequence_index,
                        phase=event.phase,
                        slot_index=event.slot_index,
                        frame_index=event.on_start_frame,
                        time_s=ab_onset_times[event.sequence_index],
                    )
                )
        (
            timing_max_interval_s,
            timing_first_bad_phase,
            timing_first_bad_frame_index,
            timing_strict_violation,
            timing_strict_violation_reason,
        ) = self._evaluate_timing_qc(
            timing_config=timing_config,
            warmup_intervals=warmup_intervals,
            stream_onset_interval_s=stream_onset_interval_s,
            frame_intervals=frame_intervals,
        )
        runtime_metadata = self._runtime_metadata_for_run(
            run_spec,
            frame_intervals,
            timing_config=timing_config,
            warmup_intervals=warmup_intervals,
            pre_stream_qc_frames=pre_stream_qc_frames,
            timing_max_interval_s=timing_max_interval_s,
            timing_first_bad_phase=timing_first_bad_phase,
            timing_first_bad_frame_index=timing_first_bad_frame_index,
            timing_strict_violation=timing_strict_violation,
            timing_strict_violation_reason=timing_strict_violation_reason,
        ).model_copy(
            update={
                **self._graphics_metadata_updates(
                    graphics_readiness=graphics_readiness,
                    cleanup_report=cleanup_report,
                    gpu_synchronized=cache_gpu_synchronized,
                    unique_variant_count=cache_unique_variant_count,
                ),
                "keyboard_backend": keyboard_backend,
                "image_preparation": prepared.image_preparation,
            }
        )
        self._log_timing_diagnostics(
            run_spec,
            timing_config=timing_config,
            warmup_intervals=warmup_intervals,
            stream_onset_interval_s=stream_onset_interval_s,
            frame_intervals=frame_intervals,
        )
        warnings = self._graphics_readiness_warnings(graphics_readiness)
        if sampler and sampler.reader.visit.lost_responses:
            warnings.append(RESPONSE_WARNING)
        return RunExecutionSummary(
            project_id=run_spec.project_id,
            session_id=None,
            run_id=run_spec.run_id,
            condition_id=run_spec.condition.condition_id,
            condition_name=run_spec.condition.name,
            engine_name=self.engine_id,
            run_mode=RunMode.SESSION,
            started_at=started_at,
            finished_at=finished_at,
            completed_frames=completed_frames,
            aborted=self._aborted,
            abort_reason=(abort_reason or self._interruption) if self._aborted else None,
            warnings=warnings,
            runtime_metadata=runtime_metadata,
            playback_cadence=playback_cadence,
            frame_intervals=frame_intervals,
            fixation_target_onsets=fixation_target_onsets,
            gamepad_sampling=sampler.sampling() if sampler else None,
            gamepad_onsets_s=(
                sampler.onsets(run_spec.fixation_events) if sampler and observations else {}
            ),
            attentional_blink_onsets=attentional_blink_onsets,
            fixation_responses=[],
            response_log=response_log,
            trigger_log=[],
        )

    def render_task_step(
        self,
        step: ResolvedTaskStep,
        project_root: Path,
    ) -> TaskEngineInput:
        """Render one runtime-owned modular task screen outside FPVS timing."""

        self.open_session(runtime_options=self._runtime_options)
        window = self._require_window()
        previous_record_frame_intervals = bool(getattr(window, "recordFrameIntervals", False))
        window.recordFrameIntervals = False
        if hasattr(window, "frameIntervals"):
            window.frameIntervals = []
        try:
            LOGGER.info("Presenting task screen (response_kind=%s)", step.response_kind)
            return render_task_step(
                visual=self._require_visual(),
                core=self._require_core(),
                event=self._require_event(),
                window=window,
                keyboard=self._require_keyboard(),
                project_root=project_root,
                step=step,
                is_aborted=lambda: self._aborted,
                set_aborted=self.abort,
                cursor_factory=(
                    create_task_cursor
                    if sys.platform == "win32" and getattr(window, "winType", None) == "pyglet"
                    else None
                ),
            )
        except BaseException as error:
            release_failed_graphics_frames(error)
            raise
        finally:
            window.recordFrameIntervals = previous_record_frame_intervals
            if hasattr(window, "frameIntervals"):
                window.frameIntervals = []
            if step.duration_frames is None:
                self._drain_graphics_deletions()

    def show_completion_screen(
        self,
        *,
        completed_condition_count: int,
        total_condition_count: int,
        was_aborted: bool,
    ) -> bool:
        heading = "Session aborted" if was_aborted else "All done!"
        body = (
            f"Completed {completed_condition_count} of {total_condition_count} conditions."
            if was_aborted
            else (
                "Thanks for your time!\n\n"
                f"Completed all {total_condition_count} conditions."
            )
        )
        raw_countdown_seconds = self._runtime_options.get(
            "completion_screen_seconds",
            0.5,
        )
        countdown_seconds = (
            float(raw_countdown_seconds)
            if isinstance(raw_countdown_seconds, (int, float))
            and not isinstance(raw_countdown_seconds, bool)
            and raw_countdown_seconds >= 0
            else 0.5
        )
        return self._show_text_screen(
            heading=heading,
            body=body,
            countdown_seconds=countdown_seconds,
            continue_key=None,
            continue_prompt=None,
        )

    def close_session(self) -> None:
        graphics_lifetime = self._graphics_lifetime
        if graphics_lifetime is not None:
            graphics_lifetime.assert_owner()
        window = self._window
        restore_presentation = self._restore_presentation
        self._restore_presentation = None
        prepared_scene = self._prepared_scene
        self._prepared_scene = None
        cleanup_report = None
        try:
            self._drain_graphics_deletions()
            if prepared_scene is not None:
                prepared_scene.playback_plan.clear()
                cleanup_report = prepared_scene.resources.release()
        finally:
            self._window = None
            self._keyboard = None
            self._active_run_clock = None
            self._graphics_lifetime = None
            if graphics_lifetime is not None:
                graphics_lifetime.retire()
            try:
                if window is not None:
                    close_presentation_window(window)
            finally:
                if restore_presentation is not None:
                    restore_presentation()
        if cleanup_report is not None and not cleanup_report.succeeded:
            raise ConditionResourceCleanupError(cleanup_report)

    def abort(self) -> None:
        self._aborted = True

    def _build_trigger_lookup(self, run_spec: RunSpec) -> dict[int, tuple[TriggerEvent, ...]]:
        return build_trigger_lookup(run_spec)

    def _emit_trigger(
        self,
        trigger_backend: TriggerBackend,
        code: int,
        label: str,
        frame_index: int,
    ) -> None:
        emit_trigger(
            trigger_backend=trigger_backend,
            active_run_clock=self._active_run_clock,
            code=code,
            label=label,
            frame_index=frame_index,
        )

    def _build_playback_plan(
        self,
        run_spec: RunSpec,
        *,
        prepared_sequence: Any,
        background_draws: Sequence[Any] = (),
        default_fixation_stim: Any,
        target_fixation_stim: Any,
        peripheral: Mapping[str, Any] | None = None,
    ) -> list[tuple[Any | None, Any, tuple[TriggerEvent, ...], tuple[FixationEvent, ...]]]:
        """Compile model-heavy frame decisions into bound draw calls before playback."""

        scene = run_spec.scene_stream
        scene_draws = (
            scene_frame_draws(scene, prepared_sequence, run_spec.display.total_frames)
            if scene is not None else None
        )
        if scene is None and len(prepared_sequence) != len(run_spec.stimulus_sequence):
            raise RuntimeError("Prepared stimulus sequence does not match the RunSpec.")
        if run_spec.display.gaussian_background and len(background_draws) != len(prepared_sequence):
            raise RuntimeError("Missing prepared background for the image sequence.")
        duty_cycle_mode = run_spec.display.duty_cycle_mode
        sinusoidal_mode = scene is None and duty_cycle_mode == DutyCycleMode.SINUSOIDAL
        if sinusoidal_mode and (
            run_spec.condition.stimulus_modality != StimulusModality.IMAGE
            or any(
                event.stimulus_modality != StimulusModality.IMAGE
                for event in run_spec.stimulus_sequence
            )
        ):
            raise RuntimeError("Contrast Modulation supports image conditions only.")
        contrast_envelope = (
            sinusoidal_contrast_envelope(run_spec.display.frames_per_stimulus)
            if sinusoidal_mode
            else None
        )
        # Keep the original gray-centered contrast path for existing studies.
        # Select once while preparing draws, outside timed playback.
        modulated_draw = (
            _draw_image_with_contrast
            if contrast_envelope is None
            or (not background_draws and run_spec.display.aperture is None
                and is_sinusoidal_neutral_background(run_spec.display.background_color))
            else _draw_image_over_background
        )
        trigger_lookup = self._build_trigger_lookup(run_spec)
        draw_by_stimulus_identity: dict[int, Any] = {}
        prepared_draw_sequence: list[Any] = []
        for stimulus in prepared_sequence:
            if stimulus is None:
                prepared_draw_sequence.append(None)
                continue
            stimulus_identity = id(stimulus)
            stimulus_draw = draw_by_stimulus_identity.get(stimulus_identity)
            if stimulus_draw is None:
                stimulus_draw = stimulus.draw
                draw_by_stimulus_identity[stimulus_identity] = stimulus_draw
            prepared_draw_sequence.append(stimulus_draw)
        contrast_draw_by_identity_and_frame: dict[tuple[int, int], Any] = {}
        default_fixation_draw = default_fixation_stim.draw if run_spec.fixation.show_cross else None
        target_fixation_draw = target_fixation_stim.draw if target_fixation_stim else None
        regional_draws = {name: stim.draw for name, stim in (peripheral or {}).items()}
        target_onset_lookup: dict[int, list[FixationEvent]] = {}
        ordered_fixation_events = sorted(
            run_spec.fixation_events,
            key=lambda event: (event.start_frame, event.event_index),
        )
        for fixation_event in ordered_fixation_events:
            target_onset_lookup.setdefault(fixation_event.start_frame, []).append(fixation_event)

        plan: list[tuple[Any | None, Any, tuple[TriggerEvent, ...], tuple[FixationEvent, ...]]] = []
        stimulus_index = 0
        fixation_index = 0
        for frame_index in range(run_spec.display.total_frames):
            while (
                stimulus_index + 1 < len(run_spec.stimulus_sequence)
                and run_spec.stimulus_sequence[stimulus_index + 1].on_start_frame <= frame_index
            ):
                stimulus_index += 1
            stimulus_event = (
                run_spec.stimulus_sequence[stimulus_index] if run_spec.stimulus_sequence else None
            )
            stimulus_draw = scene_draws[frame_index] if scene_draws is not None else None
            if scene is None and stimulus_event is not None and should_draw_stimulus(
                stimulus_event,
                frame_index,
            ):
                prepared_stimulus_draw = prepared_draw_sequence[stimulus_index]
                if contrast_envelope is not None:
                    local_frame = frame_index - stimulus_event.on_start_frame
                    prepared_stimulus = prepared_sequence[stimulus_index]
                    contrast_draw_key = (id(prepared_stimulus), local_frame)
                    stimulus_draw = contrast_draw_by_identity_and_frame.get(
                        contrast_draw_key
                    )
                    if stimulus_draw is None:
                        stimulus_draw = partial(
                            modulated_draw,
                            prepared_stimulus,
                            prepared_stimulus_draw,
                            contrast_envelope[local_frame],
                        )
                        contrast_draw_by_identity_and_frame[contrast_draw_key] = stimulus_draw
                else:
                    stimulus_draw = prepared_stimulus_draw

            if background_draws:
                draw_background = background_draws[stimulus_index]
                stimulus_draw = (
                    draw_background if stimulus_draw is None
                    else partial(_draw_layers, draw_background, stimulus_draw)
                )

            while (
                fixation_index + 1 < len(ordered_fixation_events)
                and ordered_fixation_events[fixation_index + 1].start_frame <= frame_index
            ):
                fixation_index += 1
            target_active = False
            if ordered_fixation_events:
                fixation_event = ordered_fixation_events[fixation_index]
                target_active = (
                    fixation_event.start_frame
                    <= frame_index
                    < fixation_event.start_frame + fixation_event.duration_frames
                )
            fixation_draw = default_fixation_draw
            if target_active:
                cue = ordered_fixation_events[fixation_index].cue
                fixation_draw = regional_draws[cue.region] if cue else target_fixation_draw
            plan.append(
                (
                    stimulus_draw,
                    fixation_draw,
                    trigger_lookup.get(frame_index, ()),
                    tuple(target_onset_lookup.get(frame_index, ())),
                )
            )
        return plan

    def _keyboard_flip_time_offset(self, keyboard_clock: Any) -> float | None:
        """Return the conversion from window flip time to keyboard-clock time."""

        default_clock = getattr(self._psychopy_logging, "defaultClock", None)
        default_reset_time = getattr(default_clock, "getLastResetTime", None)
        keyboard_reset_time = getattr(keyboard_clock, "getLastResetTime", None)
        if not callable(default_reset_time) or not callable(keyboard_reset_time):
            return None
        try:
            return float(default_reset_time()) - float(keyboard_reset_time())
        except (TypeError, ValueError):
            return None

    def _keyboard_backend_name(self, keyboard: Any) -> str | None:
        """Return PsychoPy's active input backend without assuming timestamp quality."""

        get_backend = getattr(keyboard, "getBackend", None)
        if not callable(get_backend):
            return None
        try:
            value = get_backend()
        except Exception:
            return None
        if not isinstance(value, str):
            return None
        normalized = value.strip().casefold()
        return normalized or None

    def _capture_response_batch(
        self,
        keys: list[Any],
        *,
        frame_index: int,
        raw_responses: list[tuple[str, int, float | None]],
        abort_reason: str | None,
        capture_timestamps: bool,
    ) -> str | None:
        """Collect primitive keyboard data without constructing validated models."""

        for key in keys:
            key_name = getattr(key, "name", None)
            if key_name is None:
                key_name = str(key)
            if key_name == "escape":
                self._aborted = True
                return abort_reason or "Escape pressed during condition playback."
            key_time = getattr(key, "rt", None) if capture_timestamps else None
            raw_responses.append(
                (
                    str(key_name),
                    frame_index,
                    float(key_time) if key_time is not None else None,
                )
            )
        return abort_reason

    def _graphics_readiness_before_preparation(
        self,
        project_root: Path,
        run_spec: RunSpec,
        preload: ImagePreload | None = None,
    ) -> tuple[Any, Any, WindowsGraphicsBudgetObserver, GraphicsReadinessResult] | None:
        """Evaluate renderer/RAM/VRAM headroom before condition allocation."""

        if not bool(self._runtime_options.get("verify_graphics_memory", False)):
            return None
        gl_module = import_module("psychopy.visual.basevisual").GL
        renderer = probe_renderer_from_gl(gl_module)
        read_metadata = partial(self._decoded_image_metadata, project_root, run_spec)
        decoded_dimensions, decoded_modes = (
            preload.read(read_metadata) if preload is not None else read_metadata()
        )
        estimate = (
            estimate_scene_image_memory(
                run_spec.scene_stream, decoded_dimensions, decoded_modes,
                display=run_spec.display, viewport=drawable_size_px(self._require_window()),
            )
            if run_spec.scene_stream is not None
            else estimate_run_spec_image_memory(
                run_spec,
                decoded_dimensions=decoded_dimensions,
                decoded_modes=decoded_modes,
                viewport=(
                    drawable_size_px(self._require_window())
                    if run_spec.display.gaussian_background else None
                ),
                screen_width_px=(
                    drawable_size_px(self._require_window())[0]
                    if run_spec.display.use_current_screen_resolution else None
                ),
            )
        )
        observer = WindowsGraphicsBudgetObserver(renderer_hint=renderer.renderer)
        observation = activate_renderer_candidates_conservatively(
            observe_windows_graphics_budget(observer),
            renderer_hint=renderer.renderer,
        )
        readiness = evaluate_graphics_readiness(
            renderer=renderer,
            estimate=estimate,
            observation=observation,
            phase=BudgetEvaluationPhase.BEFORE_UPLOAD,
        )
        self._require_graphics_readiness(readiness, phase="before image upload")
        return (renderer, estimate, observer, readiness)

    def _graphics_readiness_after_preparation(
        self,
        context: (
            tuple[Any, Any, WindowsGraphicsBudgetObserver, GraphicsReadinessResult] | None
        ),
    ) -> GraphicsReadinessResult | None:
        """Evaluate post-upload headroom after the explicit GPU barrier."""

        if context is None:
            return None
        renderer, estimate, observer, before_readiness = context
        observation = activate_renderer_candidates_conservatively(
            observe_windows_graphics_budget(observer),
            renderer_hint=renderer.renderer,
        )
        readiness = evaluate_graphics_readiness(
            renderer=renderer,
            estimate=estimate,
            observation=observation,
            phase=BudgetEvaluationPhase.AFTER_UPLOAD,
        )
        self._require_graphics_readiness(readiness, phase="after image upload")
        return self._merge_graphics_readiness(before_readiness, readiness)

    def _decoded_image_metadata(
        self,
        project_root: Path,
        run_spec: RunSpec,
    ) -> tuple[dict[str, tuple[int, int]], dict[str, str]]:
        """Read unique image geometry/modes through the contained resolver."""

        dimensions: dict[str, tuple[int, int]] = {}
        modes: dict[str, str] = {}
        image_definitions = (
            run_spec.scene_stream.visuals if run_spec.scene_stream is not None
            else run_spec.stimulus_sequence
        )
        for event in image_definitions:
            image_path = event.image_path
            if image_path is None or image_path in dimensions:
                continue
            absolute_path = resolve_project_relative_path(project_root, image_path)
            with Image.open(absolute_path, formats=("JPEG", "PNG")) as image:
                dimensions[image_path] = (int(image.width), int(image.height))
                modes[image_path] = image.mode
        return dimensions, modes

    def _require_graphics_readiness(
        self,
        readiness: GraphicsReadinessResult,
        *,
        phase: str,
    ) -> None:
        if readiness.status == GraphicsReadinessStatus.READY:
            return
        reasons = "; ".join(readiness.reasons) or "No readiness reason was reported."
        message = (
            "Condition graphics readiness "
            f"{readiness.status.value} {phase}; playback did not begin. {reasons}"
        )
        if readiness.status == GraphicsReadinessStatus.UNVERIFIED:
            LOGGER.warning(
                "Condition graphics readiness is unverified %s; playback will proceed "
                "and the uncertainty will be recorded. %s",
                phase,
                reasons,
            )
            return
        raise RuntimeError(message)

    def _graphics_readiness_warnings(
        self,
        readiness: GraphicsReadinessResult | None,
    ) -> list[str]:
        if readiness is None or readiness.status != GraphicsReadinessStatus.UNVERIFIED:
            return []
        reasons = "; ".join(readiness.reasons) or "No readiness reason was reported."
        return [
            "Graphics-memory readiness could not be fully verified, but playback "
            "proceeded after condition resources were prepared and GPU-synchronized "
            f"because no resource insufficiency was detected. {reasons}"
        ]

    @staticmethod
    def _merge_graphics_readiness(
        before: GraphicsReadinessResult,
        after: GraphicsReadinessResult,
    ) -> GraphicsReadinessResult:
        statuses = {before.status, after.status}
        if GraphicsReadinessStatus.REJECTED in statuses:
            status = GraphicsReadinessStatus.REJECTED
        elif GraphicsReadinessStatus.UNVERIFIED in statuses:
            status = GraphicsReadinessStatus.UNVERIFIED
        else:
            return after
        reasons = tuple(
            dict.fromkeys(
                reason
                for result in (before, after)
                if result.status != GraphicsReadinessStatus.READY
                for reason in result.reasons
            )
        )
        return GraphicsReadinessResult(
            status=status,
            reasons=reasons,
            renderer=after.renderer,
            estimate=after.estimate,
            budget_status=after.budget_status,
            adapter_assessments=(after.adapter_assessments or before.adapter_assessments),
            system_memory_assessment=(
                after.system_memory_assessment or before.system_memory_assessment
            ),
        )

    def _graphics_metadata_updates(
        self,
        *,
        graphics_readiness: GraphicsReadinessResult | None,
        cleanup_report: StimulusCleanupReport | None,
        gpu_synchronized: bool,
        unique_variant_count: int,
    ) -> dict[str, object]:
        cleanup_succeeded = cleanup_report.succeeded if cleanup_report is not None else None
        cleanup_failure_count = len(cleanup_report.failures) if cleanup_report is not None else 0
        updates: dict[str, object] = {
            "condition_cache_unique_variant_count": unique_variant_count,
            "condition_cache_gpu_synchronized": gpu_synchronized,
            "condition_cache_cleanup_succeeded": cleanup_succeeded,
            "condition_cache_cleanup_failure_count": cleanup_failure_count,
        }
        if graphics_readiness is None:
            updates.update(
                {
                    "graphics_readiness_status": "disabled",
                    "graphics_readiness_reasons": [
                        "Graphics-memory verification was explicitly disabled for this launch."
                    ],
                }
            )
            return updates

        renderer = graphics_readiness.renderer
        estimate = graphics_readiness.estimate
        updates.update(
            {
                "graphics_readiness_status": graphics_readiness.status.value,
                "graphics_readiness_reasons": list(graphics_readiness.reasons),
                "graphics_renderer_vendor": renderer.vendor,
                "graphics_renderer_name": renderer.renderer,
                "graphics_renderer_version": renderer.version,
                "graphics_renderer_classification": renderer.classification.value,
                "graphics_memory_estimated_gpu_bytes": estimate.estimated_gpu_bytes,
                "graphics_memory_conservative_gpu_bytes": (estimate.conservative_gpu_bytes),
            }
        )
        if graphics_readiness.adapter_assessments:
            tightest_adapter = min(
                graphics_readiness.adapter_assessments,
                key=lambda assessment: assessment.projected_headroom_bytes,
            )
            updates.update(
                {
                    "graphics_memory_budget_bytes": tightest_adapter.budget_bytes,
                    "graphics_memory_usage_bytes": tightest_adapter.current_usage_bytes,
                    "graphics_memory_headroom_bytes": (tightest_adapter.projected_headroom_bytes),
                }
            )
        if graphics_readiness.system_memory_assessment is not None:
            updates["graphics_system_available_bytes"] = (
                graphics_readiness.system_memory_assessment.available_bytes
            )
        return updates

    def _evaluate_timing_qc(
        self,
        *,
        timing_config: TimingConfig,
        warmup_intervals: list[float],
        stream_onset_interval_s: float | None,
        frame_intervals: list[FrameIntervalRecord],
    ) -> tuple[float | None, str | None, int | None, bool, str | None]:
        """Evaluate all timing records after the allocation-minimal display loop."""

        warmup = (("warmup", index, value) for index, value in enumerate(warmup_intervals))
        onset = (
            () if stream_onset_interval_s is None
            else (("stream_onset", 0, stream_onset_interval_s),)
        )
        stream = (("run", item.frame_index, item.interval_s) for item in frame_intervals)

        maximum = None
        first_bad_phase = None
        first_bad_index = None
        strict_reason = None
        for phase, index, interval in chain(warmup, onset, stream):
            if maximum is None or interval > maximum:
                maximum = interval
            if interval > timing_config.miss_threshold_s:
                if first_bad_phase is None:
                    first_bad_phase, first_bad_index = phase, index
                counts_for_strict_qc = phase != "warmup" or (
                    timing_config.strict_timing_warmup
                    and index + 1 >= timing_config.warmup_settle_frames
                )
                if timing_config.strict_timing and strict_reason is None and counts_for_strict_qc:
                    strict_reason = timing_violation_reason(
                        phase=phase, frame_index=index, interval_s=interval,
                        timing_config=timing_config,
                    )
        return maximum, first_bad_phase, first_bad_index, strict_reason is not None, strict_reason

    def _runtime_metadata_for_run(
        self,
        run_spec: RunSpec,
        frame_intervals: list[FrameIntervalRecord],
        *,
        timing_config: TimingConfig,
        warmup_intervals: list[float],
        pre_stream_qc_frames: int,
        timing_max_interval_s: float | None,
        timing_first_bad_phase: str | None,
        timing_first_bad_frame_index: int | None,
        timing_strict_violation: bool,
        timing_strict_violation_reason: str | None,
    ) -> RuntimeMetadata:
        psychopy = self._load_psychopy()
        return runtime_metadata_for_run(
            engine_name=self.engine_id,
            psychopy_version=getattr(psychopy, "__version__", None),
            window=self._require_window(),
            runtime_options=self._runtime_options,
            run_spec=run_spec,
            frame_intervals=frame_intervals,
            timing_config=timing_config,
            warmup_intervals=warmup_intervals,
            pre_stream_qc_frames=pre_stream_qc_frames,
            timing_max_interval_s=timing_max_interval_s,
            timing_first_bad_phase=timing_first_bad_phase,
            timing_first_bad_frame_index=timing_first_bad_frame_index,
            timing_strict_violation=timing_strict_violation,
            timing_strict_violation_reason=timing_strict_violation_reason,
        )

    def _timing_config_for_run(self, run_spec: RunSpec) -> TimingConfig:
        return timing_config_for_run(run_spec, self._runtime_options)

    def _log_timing_diagnostics(
        self,
        run_spec: RunSpec,
        *,
        timing_config: TimingConfig,
        warmup_intervals: list[float],
        stream_onset_interval_s: float | None,
        frame_intervals: list[FrameIntervalRecord],
    ) -> None:
        diagnostic_threshold_s = (
            timing_config.expected_interval_s * TIMING_DIAGNOSTIC_THRESHOLD_MULTIPLIER
        )
        self._log_timing_phase_diagnostics(
            run_spec,
            phase="warmup",
            intervals=[
                FrameIntervalRecord(frame_index=index, interval_s=interval_s)
                for index, interval_s in enumerate(warmup_intervals)
            ],
            expected_interval_s=timing_config.expected_interval_s,
            diagnostic_threshold_s=diagnostic_threshold_s,
        )
        if stream_onset_interval_s is not None:
            self._log_timing_phase_diagnostics(
                run_spec,
                phase="stream_onset",
                intervals=[
                    FrameIntervalRecord(
                        frame_index=0,
                        interval_s=stream_onset_interval_s,
                    )
                ],
                expected_interval_s=timing_config.expected_interval_s,
                diagnostic_threshold_s=diagnostic_threshold_s,
            )
        self._log_timing_phase_diagnostics(
            run_spec,
            phase="playback",
            intervals=frame_intervals,
            expected_interval_s=timing_config.expected_interval_s,
            diagnostic_threshold_s=diagnostic_threshold_s,
        )

    def _log_timing_phase_diagnostics(
        self,
        run_spec: RunSpec,
        *,
        phase: str,
        intervals: list[FrameIntervalRecord],
        expected_interval_s: float,
        diagnostic_threshold_s: float,
    ) -> None:
        long_intervals = [
            interval for interval in intervals if interval.interval_s > diagnostic_threshold_s
        ]
        if not long_intervals:
            return
        max_interval = max(long_intervals, key=lambda interval: interval.interval_s)
        first_interval = long_intervals[0]
        message = (
            f"PsychoPy timing diagnostic: run_id={run_spec.run_id} "
            f"condition_id={run_spec.condition.condition_id} phase={phase} "
            f"long_interval_count={len(long_intervals)} "
            f"first_long_frame={first_interval.frame_index} "
            f"first_long_interval_ms={first_interval.interval_s * 1000.0:.2f} "
            f"max_long_frame={max_interval.frame_index} "
            f"max_long_interval_ms={max_interval.interval_s * 1000.0:.2f} "
            f"expected_interval_ms={expected_interval_s * 1000.0:.2f} "
            f"diagnostic_threshold_ms={diagnostic_threshold_s * 1000.0:.2f}."
        )
        self._log_psychopy_warning(message)

    def _log_psychopy_warning(self, message: str) -> None:
        warning = getattr(self._psychopy_logging, "warning", None)
        if callable(warning):
            warning(message)
            return
        LOGGER.warning(message)

    def _show_text_screen(
        self,
        *,
        heading: str,
        body: str | None,
        countdown_seconds: float | None,
        continue_key: str | None,
        continue_prompt: str | None,
    ) -> bool:
        self.open_session(runtime_options=self._runtime_options)
        window = self._require_window()
        previous_record_frame_intervals = bool(getattr(window, "recordFrameIntervals", False))
        window.recordFrameIntervals = False
        if hasattr(window, "frameIntervals"):
            window.frameIntervals = []
        try:
            return show_text_screen(
                visual=self._require_visual(),
                core=self._require_core(),
                window=window,
                keyboard=self._require_keyboard(),
                is_aborted=lambda: self._aborted,
                set_aborted=self.abort,
                heading=heading,
                body=body,
                countdown_seconds=countdown_seconds,
                continue_key=continue_key,
                continue_prompt=continue_prompt,
            )
        finally:
            window.recordFrameIntervals = previous_record_frame_intervals
            if hasattr(window, "frameIntervals"):
                window.frameIntervals = []
            self._drain_graphics_deletions()

    def _tutorial_escape_pressed(self, keyboard: Any, *, key_list: list[str]) -> bool:
        keys = keyboard.getKeys(
            keyList=key_list,
            waitRelease=False,
            clear=True,
        )
        if any(getattr(key, "name", str(key)) == "escape" for key in keys):
            self._aborted = True
            return True
        return False

    def _load_psychopy(self) -> Any:
        if self._psychopy is not None:
            return self._psychopy

        modules = load_psychopy_modules()
        self._psychopy = modules.psychopy
        self._visual = modules.visual
        self._core = modules.core
        self._event = modules.event
        self._keyboard_module = modules.keyboard
        self._psychopy_logging = modules.logging
        return modules.psychopy

    def _require_core(self) -> Any:
        self._load_psychopy()
        return self._core

    def _require_visual(self) -> Any:
        self._load_psychopy()
        return self._visual

    def _require_event(self) -> Any:
        self._load_psychopy()
        if self._event is None:
            event_module = getattr(self._psychopy, "event", None)
            if event_module is None:
                raise RuntimeError("PsychoPy mouse support is unavailable.")
            self._event = event_module
        return self._event

    def _require_window(self) -> Any:
        if self._window is None:
            raise RuntimeError("PsychoPy session window has not been opened.")
        if self._graphics_lifetime is not None:
            self._graphics_lifetime.assert_owner()
        return self._window

    def _drain_graphics_deletions(self) -> None:
        if self._graphics_lifetime is not None:
            self._graphics_lifetime.activate()

    def _require_keyboard(self) -> Any:
        if self._keyboard is None:
            raise RuntimeError("PsychoPy keyboard has not been initialized.")
        return self._keyboard
