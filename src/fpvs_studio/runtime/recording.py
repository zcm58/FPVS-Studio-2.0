"""Resolve local recording choices without changing portable experiment contracts."""

from __future__ import annotations

from collections.abc import Mapping
from typing import cast

from fpvs_studio.core.brainproducts import AMPLIFIER_LABELS, minimum_pulse_width_ms
from fpvs_studio.core.execution import RecordingSnapshot
from fpvs_studio.core.recording_hardware import (
    RecordingBackend,
    acquisition_profile_for_recording,
    recording_trigger_transport,
    validate_ant_pulse_timing,
    validate_electrode_montage,
)
from fpvs_studio.core.run_spec import RunSpec
from fpvs_studio.core.trigger_codes import (
    DETECTION_CONDITION_LEAD_IN,
    DETECTION_IMAGE_MARKERS,
    is_reserved_assignment,
    reserved_code_message,
)
from fpvs_studio.triggers.serial_backend import resolve_serial_port

UNICORN_VALIDATION_NOTE = (
    "Check received markers in the saved recording. Use a photodiode on the "
    "participant display to measure physical timing for this setup."
)

_TTL_OUTPUTS = {"egi_din": ("egi", "EGI DIN"), "ant_mylab_ttl": ("ant", "ANT eego mylab TTL")}


class RecordingConfigurationError(ValueError):
    """The requested local recording configuration cannot be used."""


def resolve_recording_backend(options: Mapping[str, object] | None = None) -> str:
    """Return the effective transport, preserving the legacy serial default."""

    values = options or {}
    selected = values.get("recording_backend")
    if selected not in (
        None, "serial", "unicorn_udp", "biosemi_active_three", "brainproducts_triggerbox",
        "brainproducts_parallel", *_TTL_OUTPUTS,
    ):
        raise RecordingConfigurationError(
            "Unknown recording backend. Open Settings > Recording and choose a "
            "supported recording device."
        )
    for key in ("experiment_test_mode", "pilot_mode"):
        if not isinstance(values.get(key, False), bool):
            raise RecordingConfigurationError(f"{key} must be a boolean.")
    if values.get("experiment_test_mode", False) or values.get("pilot_mode", False):
        return "null"
    return recording_trigger_transport(cast(RecordingBackend, selected or "serial"))


def validate_recording_configuration(options: Mapping[str, object] | None = None) -> str:
    """Validate configuration without claiming receiver or acquisition readiness."""

    values = options or {}
    effective = resolve_recording_backend(values)
    try:
        validate_electrode_montage(
            str(values.get("recording_backend") or "serial"), values.get("electrode_montage"),
        )
    except ValueError as exc:
        raise RecordingConfigurationError(str(exc)) from exc
    if not isinstance(values.get("serial_enabled", True), bool):
        raise RecordingConfigurationError("serial_enabled must be a boolean.")
    if (effective == "serial" and values.get("recording_backend") is None
            and not values.get("serial_enabled", True)):
        raise RecordingConfigurationError(
            "Serial trigger output is required for recording. Null output is only allowed "
            "in Experiment Test Mode or Pilot Study Mode."
        )
    if values.get("recording_backend") == "unicorn_udp":
        port = values.get("unicorn_udp_port", 1000)
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise RecordingConfigurationError(
                "Unicorn UDP port must be an integer from 1 to 65535."
            )
    selected = values.get("recording_backend")
    if isinstance(selected, str) and selected in _TTL_OUTPUTS:
        prefix, family = _TTL_OUTPUTS[selected]
        for key, maximum, label in (
            (f"{prefix}_parallel_address", 65535, "parallel-port I/O address"),
            (f"{prefix}_pulse_width_ms", 1000, "pulse width in milliseconds"),
        ):
            value = values.get(key)
            if value is None and effective == "null":
                continue
            if type(value) is not int or not 1 <= value <= maximum:
                raise RecordingConfigurationError(
                    f"Set the {family} {label} in Settings > Recording (integer 1–{maximum})."
                )
        if selected == "ant_mylab_ttl":
            rate = values.get("ant_sampling_rate_hz")
            width = values.get("ant_pulse_width_ms")
            if rate is not None or effective != "null":
                try:
                    validate_ant_pulse_timing(cast(int | None, width), rate)
                except ValueError as exc:
                    raise RecordingConfigurationError(str(exc)) from exc
    if selected in ("brainproducts_triggerbox", "brainproducts_parallel"):
        parallel = selected == "brainproducts_parallel"
        if parallel:
            address = values.get("brainproducts_parallel_address")
            if address is not None and (
                isinstance(address, bool) or not isinstance(address, int)
                or not 1 <= address <= 65535
            ):
                raise RecordingConfigurationError(
                    "Brain Products parallel-port address must be an integer from 1 to 65535."
                )
            if effective != "null" and address is None:
                raise RecordingConfigurationError(
                    "Open Settings > Recording and enter the parallel port's actual I/O address "
                    "before recording."
                )
            if values.get("brainproducts_amplifier") not in (None, "actichamp"):
                raise RecordingConfigurationError(
                    "Brain Products parallel-port output supports actiCHamp / actiCHamp Plus only."
                )
        else:
            port = values.get("brainproducts_serial_port", "COM3")
            if not isinstance(port, str) or not port.strip():
                raise RecordingConfigurationError("Brain Products COM port must be nonblank text.")
        pulse = values.get("brainproducts_pulse_width_ms", 10)
        if isinstance(pulse, bool) or not isinstance(pulse, int) or not 1 <= pulse <= 1000:
            raise RecordingConfigurationError(
                "Brain Products pulse width must be an integer from 1 to 1000 ms."
            )
        amplifier = "actichamp" if parallel else values.get("brainproducts_amplifier")
        if amplifier is not None and (
            not isinstance(amplifier, str) or amplifier not in AMPLIFIER_LABELS
        ):
            raise RecordingConfigurationError(
                "Choose a supported Brain Products amplifier family in Settings > Recording."
            )
        sampling_rate = values.get("brainproducts_sampling_rate_hz")
        if sampling_rate is not None and (
            isinstance(sampling_rate, bool) or not isinstance(sampling_rate, int)
            or sampling_rate < 1
        ):
            raise RecordingConfigurationError(
                "Brain Products EEG sampling rate must be a positive integer in Hz."
            )
        if effective != "null" and (amplifier is None or sampling_rate is None):
            if parallel:
                raise RecordingConfigurationError(
                    "Open Settings > Recording and select the actiCHamp EEG sampling rate "
                    "configured in Recorder before recording."
                )
            raise RecordingConfigurationError(
                "Open Settings > Recording and select the Brain Products amplifier family "
                "and EEG sampling rate configured in Recorder before recording."
            )
        if amplifier is not None and sampling_rate is not None:
            try:
                minimum_ms = minimum_pulse_width_ms(amplifier, sampling_rate)
            except ValueError as exc:
                raise RecordingConfigurationError(str(exc)) from exc
            if pulse < minimum_ms:
                raise RecordingConfigurationError(
                    f"{AMPLIFIER_LABELS[amplifier]} at {sampling_rate} Hz requires "
                    f"a Brain Products pulse of at least {minimum_ms:g} ms. "
                    "Increase the pulse width in Settings > Recording."
                )
    if not isinstance(values.get("recording_operator_confirmed", False), bool):
        raise RecordingConfigurationError("recording_operator_confirmed must be a boolean.")
    for key in ("recording_association", "recorder_version"):
        value = values.get(key)
        if value is not None and (
            not isinstance(value, str) or not value.strip() or len(value) > 256
        ):
            raise RecordingConfigurationError(
                f"{key} must be nonblank text of at most 256 characters."
            )
    return effective


def validate_production_recording(options: Mapping[str, object] | None = None) -> str:
    """Validate normal recording output without blocking receiver validation runs.

    Recorder readiness is checked by the shared launcher before presentation. This
    validation also protects direct backend construction, but does not claim receiver
    or physical timing qualification. Test/Pilot still resolve to null output.
    """

    return validate_recording_configuration(options)


def _validate_fpvs_marker_coverage(run_spec: RunSpec) -> None:
    """Check ordinary image and word streams before a device can be opened."""
    condition = run_spec.condition
    every = condition.oddball_every_n
    count = condition.total_oddball_cycles
    stimuli = run_spec.stimulus_sequence
    step = run_spec.display.frames_per_stimulus
    if (
        type(every) is not int or every < 2 or type(count) is not int or count < 1
        or condition.oddball_hz != condition.base_hz / every
        or condition.total_stimuli != count * every or len(stimuli) != condition.total_stimuli
        or len(stimuli) * step != run_spec.display.total_frames
    ):
        raise RecordingConfigurationError(
            "Compiled oddball frequency or cycle count disagrees with the stream."
        )
    for index, stimulus in enumerate(stimuli):
        expected_role = "oddball" if (index + 1) % every == 0 else "base"
        if stimulus.role != expected_role or stimulus.on_start_frame != index * step:
            raise RecordingConfigurationError(
                "Stimulus roles or onsets disagree with the compiled oddball cadence."
            )
    if run_spec.marker_mode == "every_image":
        return  # validate_marker_schedule already checks each individual image and marker.

    markers = run_spec.trigger_events
    offset = int(run_spec.fixation_lead_in_marker is not None)
    has_start = offset < len(markers) and markers[offset].label == "condition_start"
    if condition.trigger_code is not None and not has_start:
        raise RecordingConfigurationError("The compiled condition start marker is missing.")
    if has_start:
        if markers[offset].frame_index != 0:
            raise RecordingConfigurationError("The condition start must mark stimulus frame zero.")
        offset += 1
    if len(markers) != offset + count:
        raise RecordingConfigurationError("Expected one trigger per compiled oddball.")
    for cycle in range(count):
        marker = markers[offset + cycle]
        stimulus = stimuli[(cycle + 1) * every - 1]
        if marker.label != "oddball_onset" or marker.frame_index != stimulus.on_start_frame:
            raise RecordingConfigurationError("An oddball marker misses its compiled onset.")


def _validate_masking_marker_coverage(run_spec: RunSpec) -> None:
    scene = run_spec.scene_stream
    assert scene is not None
    markers = run_spec.trigger_events
    condition = run_spec.condition
    if (not markers or markers[0].label != "condition_start" or markers[0].frame_index != 0
            or markers[0].code != condition.trigger_code or condition.oddball_every_n < 2
            or condition.oddball_hz != condition.base_hz / condition.oddball_every_n):
        raise RecordingConfigurationError("Invalid masking condition start or target frequency.")
    if len(markers) == 1:
        return  # Target and mask markers are optional as a set.
    masks = [event for event in scene.events if event.role == "mask"]
    if len(masks) != condition.total_oddball_cycles or len(markers) != 1 + 2 * len(masks):
        raise RecordingConfigurationError("Expected one marker pair per masking cycle.")
    label = "catch_slot_onset" if scene.is_catch_trial else "oddball_onset"
    for mask, target, pulse in zip(masks, markers[1::2], markers[2::2], strict=True):
        if (target.label != label or target.frame_index != mask.start_frame - scene.soa_frames
                or pulse.label != "mask_onset" or pulse.frame_index != mask.start_frame
                or target.code != markers[1].code or pulse.code != markers[2].code):
            raise RecordingConfigurationError(
                "Markers disagree with the compiled masking onsets or codes."
            )


def validate_recording_trigger_schedule(
    run_spec: RunSpec, options: Mapping[str, object] | None = None,
    *, session_codes: dict[int, str] | None = None,
) -> None:
    """Reject ambiguous markers and impossible pulse spacing before playback."""

    try:
        if run_spec.marker_mode == "every_image" or run_spec.fixation_lead_in_marker is not None:
            run_spec.validate_marker_schedule()
        if run_spec.detection is not None:
            run_spec.validate_detection_schedule()
    except ValueError as error:
        raise RecordingConfigurationError(str(error)) from error

    # A repeated presentation keeps its start code. Automatic catch trials can
    # sample a different source condition in each block but share a catch marker.
    owners = {} if session_codes is None else session_codes
    scene = run_spec.scene_stream
    ordinary = scene is None and run_spec.attentional_blink is None and run_spec.detection is None

    def claim(code: int, role: str) -> None:
        if type(code) is not int or not 1 <= code <= 255:
            raise RecordingConfigurationError("Trigger codes must be integers from 1 to 255.")
        if ordinary and code not in owners and role in owners.values():
            previous = next(key for key, value in owners.items() if value == role)
            raise RecordingConfigurationError(
                f"Trigger code for {role} changes from {previous} to {code} in this session."
            )
        if owners.setdefault(code, role) != role:
            raise RecordingConfigurationError(
                f"Trigger code {code} is shared by {role} and {owners[code]}."
            )

    owner = (
        "catch trial" if scene is not None and scene.is_catch_trial
        else f"condition {run_spec.condition.condition_id}"
    )
    start = run_spec.condition.trigger_code
    if start is not None and is_reserved_assignment(start):
        raise RecordingConfigurationError(reserved_code_message(start, "the condition start"))
    if start is not None:
        claim(start, owner)
    for event in run_spec.trigger_events:
        if type(event.frame_index) is not int:
            raise RecordingConfigurationError("Trigger frame indices must be integers.")
        oddball = event.label in ("oddball_onset", "t1_onset")
        if is_reserved_assignment(event.code, oddball=oddball):
            raise RecordingConfigurationError(reserved_code_message(event.code))
        if event.label in ("condition_start", DETECTION_CONDITION_LEAD_IN):
            if start is not None and event.code != start:
                raise RecordingConfigurationError(
                    f"Trigger code {event.code} does not match the condition start ({start})."
                )
            role = owner
        elif event.label == "base_onset":
            role = f"base images in {owner}"
        elif event.label in DETECTION_IMAGE_MARKERS:
            role = f"{event.label.removeprefix('detection_').replace('_', ' ')} in {owner}"
        else:
            role = "oddball onset" if oddball else event.label
        claim(event.code, role)
    if ordinary:
        _validate_fpvs_marker_coverage(run_spec)
    elif scene is not None:
        _validate_masking_marker_coverage(run_spec)
    effective = validate_recording_configuration(options)
    if effective not in ("brainproducts_triggerbox", "brainproducts_parallel", *_TTL_OUTPUTS):
        return
    if effective in _TTL_OUTPUTS:
        prefix, family = _TTL_OUTPUTS[effective]
        pulse_ms = cast(int, (options or {})[f"{prefix}_pulse_width_ms"])
        transport = "Parallel-port output"
    else:
        pulse_ms = cast(int, (options or {}).get("brainproducts_pulse_width_ms", 10))
        family = "Brain Products"
        transport = (
            "Parallel-port output" if effective == "brainproducts_parallel" else "TriggerBox"
        )
    frames = sorted(event.frame_index for event in run_spec.trigger_events)
    for previous, current in zip(frames, frames[1:], strict=False):
        gap_ms = (current - previous) * 1000 / run_spec.display.refresh_hz
        if gap_ms <= 2 * pulse_ms:
            raise RecordingConfigurationError(
                f"{family} markers at frames {previous} and {current} are "
                f"{gap_ms:g} ms apart. {transport} needs more than {2 * pulse_ms} ms "
                f"for the configured {pulse_ms} ms pulse and low interval. "
                "Choose a shorter pulse only if supported by the amplifier sampling "
                "rate, or revise the marker schedule."
            )


def recording_backend_label(options: Mapping[str, object] | None = None) -> str:
    """Describe the effective launch transport for operator-facing readiness text."""

    effective = resolve_recording_backend(options)
    if effective == "null":
        return "No marker output (Test/Pilot)"
    if effective == "unicorn_udp":
        return f"Unicorn Recorder UDP — 127.0.0.1:{(options or {}).get('unicorn_udp_port', 1000)}"
    if effective == "brainproducts_triggerbox":
        values = options or {}
        return (
            f"Brain Products / BrainVision (TriggerBox/Plus) — "
            f"{values.get('brainproducts_serial_port', 'COM3')} "
            f"({values.get('brainproducts_pulse_width_ms', 10)} ms pulse)"
        )
    if effective in _TTL_OUTPUTS:
        values = options or {}
        prefix, family = _TTL_OUTPUTS[effective]
        address = values.get(f"{prefix}_parallel_address")
        endpoint = f"0x{address:X}" if type(address) is int else "address required"
        pulse = values.get(f"{prefix}_pulse_width_ms")
        timing = f"{pulse} ms pulse" if type(pulse) is int else "pulse width required"
        name = "EGI Net Amps 400 DIN" if effective == "egi_din" else family
        return f"{name} (parallel port) — {endpoint} ({timing})"
    if effective == "brainproducts_parallel":
        values = options or {}
        address = values.get("brainproducts_parallel_address")
        endpoint = f"0x{address:X}" if isinstance(address, int) else "address required"
        return (
            f"Brain Products / BrainVision (Parallel port) — {endpoint} "
            f"({values.get('brainproducts_pulse_width_ms', 10)} ms pulse)"
        )
    name = (
        "BioSemi ActiveThree serial"
        if (options or {}).get("recording_backend") == "biosemi_active_three"
        else "BioSemi serial"
    )
    if "serial_port" in (options or {}):
        return f"{name} — {resolve_serial_port((options or {}).get('serial_port'))}"
    return name


def recording_snapshot(options: Mapping[str, object] | None = None) -> RecordingSnapshot:
    """Capture the effective configuration; confirmation stays explicitly human."""

    values = options or {}
    effective = validate_recording_configuration(values)
    selected = cast(str, values.get("recording_backend") or "serial")
    triggerbox = effective == "brainproducts_triggerbox"
    brainproducts = effective in ("brainproducts_triggerbox", "brainproducts_parallel")
    serial_port = values.get("brainproducts_serial_port", "COM3") if triggerbox else values.get(
        "serial_port"
    )
    serial_output = effective in ("serial", "brainproducts_triggerbox")
    address = None
    if selected == "brainproducts_parallel":
        address = values.get("brainproducts_parallel_address")
    elif selected in _TTL_OUTPUTS:
        address = values.get(f"{_TTL_OUTPUTS[selected][0]}_parallel_address")
    pulse_width = values.get("brainproducts_pulse_width_ms", 10) if brainproducts else None
    if effective in _TTL_OUTPUTS:
        pulse_width = values.get(f"{_TTL_OUTPUTS[effective][0]}_pulse_width_ms")
    return RecordingSnapshot.model_validate(
        {
            "selected_backend": selected,
            "electrode_montage": values.get("electrode_montage"),
            "acquisition_profile": acquisition_profile_for_recording(selected),
            "effective_backend": effective,
            "selection_source": (
                "legacy_project"
                if values.get("recording_backend") is None
                else values.get("recording_selection_source", "local_settings")
            ),
            "udp_host": "127.0.0.1" if selected == "unicorn_udp" else None,
            "udp_port": values.get("unicorn_udp_port", 1000) if selected == "unicorn_udp" else None,
            "serial_port": (resolve_serial_port(serial_port) if serial_output else None),
            "serial_baudrate": (
                (2_000_000 if triggerbox else values.get("serial_baudrate", 115200))
                if serial_output else None
            ),
            "parallel_port_address": address,
            "trigger_pulse_width_ms": pulse_width,
            "ant_sampling_rate_hz": values.get("ant_sampling_rate_hz")
            if selected == "ant_mylab_ttl" else None,
            "brainproducts_amplifier": (
                "actichamp" if selected == "brainproducts_parallel" else (
                    values.get("brainproducts_amplifier")
                    if selected == "brainproducts_triggerbox" else None
                )
            ),
            "brainproducts_sampling_rate_hz": (
                values.get("brainproducts_sampling_rate_hz")
                if selected in ("brainproducts_triggerbox", "brainproducts_parallel") else None
            ),
            "operator_confirmed_raw_bdf_recording": (
                bool(values.get("recording_operator_confirmed", False))
                if effective == "unicorn_udp"
                else False
            ),
            "recording_association": values.get("recording_association"),
            "recorder_version": values.get("recorder_version"),
            "receiver_validation": (
                "pending" if selected in ("unicorn_udp", "biosemi_active_three",
                                           "brainproducts_triggerbox", "brainproducts_parallel",
                                           *_TTL_OUTPUTS)
                else "not_applicable"
            ),
        }
    )
