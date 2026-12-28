"""Bench-only optical commands derived from, and never added to, the compiled protocol."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fpvs_studio.core.contrast_modulation import sinusoidal_contrast_envelope
from fpvs_studio.core.enums import DutyCycleMode, StimulusModality
from fpvs_studio.core.run_spec import RunSpec, TriggerEvent

MarkerPattern = Literal["off", "oddball", "stimulus", "alternation", "waveform"]
PreviewMode = Literal["auto", "black", "white", "slow"]


def preview_steps(mode: PreviewMode) -> tuple[tuple[bool, int], ...]:
    """Untimed detector setup as (bright, seconds) pairs, separate from playback."""
    if mode == "auto":
        return ((False, 2), (True, 2)) + ((False, 1), (True, 1)) * 3
    if mode == "slow":
        return ((False, 1), (True, 1)) * 5
    if mode in ("black", "white"):
        return ((mode == "white", 10),)
    raise ValueError("Choose an automatic, black, white or slow preview.")


class OpticalSettings(BaseModel):
    """One launch's optical commands, independent of the saved experiment."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    pattern: MarkerPattern = "off"
    width_px: int = Field(default=80, gt=0)
    height_px: int = Field(default=80, gt=0)
    edge: Literal["left", "right", "top", "bottom"] = "right"
    offset_px: int = Field(default=0, ge=0)
    black: int = Field(default=0, ge=0, le=255)
    white: int = Field(default=255, ge=0, le=255)
    inverted: bool = False
    pulse_frames: int = Field(default=2, gt=0)
    include_condition_start: bool = False

    @model_validator(mode="after")
    def validate_commands(self) -> OpticalSettings:
        if self.black >= self.white:
            raise ValueError("Choose a black level below the white level.")
        if self.include_condition_start and self.pattern != "oddball":
            raise ValueError("Only Oddball onset needs the optional condition-start pulse.")
        if self.inverted and (self.pattern != "oddball" or self.include_condition_start):
            raise ValueError(
                "A dark pulse at frame zero cannot be distinguished from black warmup. "
                "Use Oddball onset without condition start, or choose bright pulses."
            )
        return self


def marker_bounds(
    width: int, height: int, settings: OpticalSettings,
) -> tuple[int, int, int, int]:
    """Top-left coordinates and size shared by the setup diagram and both renderers."""
    w, h, inset = settings.width_px, settings.height_px, settings.offset_px
    x, y = (width - w) // 2, (height - h) // 2
    if settings.edge in ("left", "right"):
        x = inset if settings.edge == "left" else width - w - inset
    else:
        y = inset if settings.edge == "top" else height - h - inset
    if x < 0 or y < 0 or x + w > width or y + h > height:
        raise ValueError(
            f"The optical marker clips the {width} × {height} framebuffer. "
            "Choose a smaller patch or offset."
        )
    return x, y, w, h


@dataclass(frozen=True)
class PatchGeometry:
    """Actual backing pixels. x_px and y_px measure from the framebuffer's top left."""

    x_px: int
    y_px: int
    width_px: int
    height_px: int
    framebuffer_width_px: int
    framebuffer_height_px: int
    drawable_width_px: int
    drawable_height_px: int


@dataclass(frozen=True)
class MarkerOnset:
    frame_index: int
    sequence_index: int
    label: str
    code: int | None
    mapping: Literal["matched", "absent", "ambiguous"]


@dataclass(frozen=True)
class MarkerPlan:
    """One command per stimulation frame. The lead-in and offset are separate."""

    states: bytes  # Indices into the waveform palette, or 0 = dark and 1 = bright.
    onsets: tuple[MarkerOnset, ...] = ()
    warnings: tuple[str, ...] = ()
    baseline: int = 0
    palette: tuple[int, ...] = ()


def _waveform_plan(run_spec: RunSpec, settings: OpticalSettings) -> MarkerPlan:
    """Track the image contrast command, irrespective of individual image content."""
    display = run_spec.display
    period = display.frames_per_stimulus
    if (
        display.duty_cycle_mode != DutyCycleMode.SINUSOIDAL
        or display.total_frames != period * len(run_spec.stimulus_sequence)
        or any(
            event.on_start_frame != index * period or event.on_frames != period
            for index, event in enumerate(run_spec.stimulus_sequence)
        )
    ):
        raise ValueError(
            "Waveform requires image Contrast Modulation. Choose the built-in test "
            "or use a sinusoidal image project."
        )
    levels = tuple(
        round(settings.black + value * (settings.white - settings.black))
        for value in sinusoidal_contrast_envelope(period)
    )
    palette = tuple(sorted(set(levels)))
    if len(palette) < 3:
        raise ValueError("Increase the difference between black and white for a grayscale patch.")
    indices = {level: index for index, level in enumerate(palette)}
    cycle = bytes(indices[level] for level in levels)
    return MarkerPlan(cycle * len(run_spec.stimulus_sequence), palette=palette)


def compile_marker(run_spec: RunSpec, settings: OpticalSettings) -> MarkerPlan:
    """Read compiled event positions directly, including any rounded cadence."""
    if settings.pattern == "off":
        return MarkerPlan(b"")
    stimuli = run_spec.stimulus_sequence
    total = run_spec.display.total_frames
    if (
        run_spec.condition.stimulus_modality != StimulusModality.IMAGE
        or run_spec.attentional_blink or run_spec.scene_stream or run_spec.detection
        or not stimuli or not total
        or any(
            event.stimulus_modality != StimulusModality.IMAGE or event.is_blank
            or event.phase is not None or event.on_frames <= 0
            or event.on_start_frame + event.on_frames > total
            for event in stimuli
        )
    ):
        raise ValueError("Timing validation requires an ordinary FPVS image stream.")
    if settings.pattern == "waveform":
        return _waveform_plan(run_spec, settings)
    if settings.pattern == "alternation":
        return MarkerPlan((b"\x01\x00" * ((total + 1) // 2))[:total])

    markers: dict[int, list[TriggerEvent]] = defaultdict(list)
    roles: dict[int, set[str]] = defaultdict(set)
    for marker in run_spec.trigger_events:
        markers[marker.frame_index].append(marker)
        roles[marker.code].add(marker.label)

    states = bytearray([int(settings.inverted)]) * total
    onsets: list[MarkerOnset] = []
    previous_end = -1
    for stimulus in stimuli:
        frame = stimulus.on_start_frame
        if (
            settings.pattern == "oddball" and stimulus.role != "oddball"
            and not (frame == 0 and settings.include_condition_start)
        ):
            continue
        end = frame + settings.pulse_frames
        if (
            frame <= previous_end or end > total
            or (settings.inverted and (frame == 0 or end == total))
        ):
            raise ValueError(
                "Optical pulses must fit the stream with a distinct return to baseline. "
                "Reduce pulse width or change the pattern."
            )
        previous_end = end
        use_start = frame == 0 and (stimulus.role == "base" or settings.include_condition_start)
        label = "condition_start" if use_start else f"{stimulus.role}_onset"
        candidates = markers.get(frame, [])
        code = None
        mapping: Literal["matched", "absent", "ambiguous"]
        if not candidates:
            mapping = "absent"
        elif (
            len(candidates) != 1 or candidates[0].label != label
            or len(roles[candidates[0].code]) != 1
        ):
            mapping = "ambiguous"
        else:
            mapping = "matched"
            code = candidates[0].code
        if settings.include_condition_start and frame == 0 and code is None:
            raise ValueError(f"Condition-start trigger mapping is {mapping} at frame zero.")
        onsets.append(MarkerOnset(frame, stimulus.sequence_index, label, code, mapping))
        states[frame:end] = bytes([int(not settings.inverted)]) * settings.pulse_frames
    if not onsets:
        raise ValueError("No optical onsets in this stream. Check the selected pattern.")
    if settings.include_condition_start and onsets[0].frame_index != 0:
        raise ValueError("Condition start has no stimulus at frame zero.")
    counts = Counter(item.mapping for item in onsets if item.mapping != "matched")
    warnings = tuple(
        f"{count} optical onset(s) with {mapping} trigger mapping. Optical timing only."
        for mapping, count in counts.items()
    )
    return MarkerPlan(bytes(states), tuple(onsets), warnings)
