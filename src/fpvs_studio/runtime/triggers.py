"""Runtime helpers for trigger backend wiring and logging. It wraps trigger backends so
runtime execution can record neutral TriggerRecord data while keeping hardware-specific
behavior behind backend interfaces. The module owns runtime trigger selection and
logging, not core trigger schemas, session planning, or engine presentation."""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping

from fpvs_studio.core.execution import TriggerRecord, TriggerStatus
from fpvs_studio.core.trigger_codes import SESSION_MARKERS, validate_event_trigger_code
from fpvs_studio.runtime.recording import validate_production_recording
from fpvs_studio.triggers.base import (
    TriggerBackend,
    TriggerCompletionError,
    TriggerSubmissionBlockedError,
)
from fpvs_studio.triggers.brainproducts_backend import BrainProductsTriggerBoxBackend
from fpvs_studio.triggers.null_backend import NullBackend
from fpvs_studio.triggers.parallel_backend import (
    AntMylabParallelBackend,
    EgiDinParallelBackend,
    ParallelPortBackend,
)
from fpvs_studio.triggers.serial_backend import SerialBackend, resolve_serial_port
from fpvs_studio.triggers.unicorn_udp_backend import UnicornUDPBackend

LOGGER = logging.getLogger(__name__)


_RawTriggerAttempt = tuple[int, float | None, int, str, TriggerStatus, str | None]


class TriggerEmissionError(RuntimeError):
    """Raised when a connected trigger backend fails during marker emission."""


class LoggedTriggerBackend(TriggerBackend):
    """Wrap a trigger backend and retain execution-time trigger records."""

    def __init__(
        self, backend: TriggerBackend, *, backend_name: str
    ) -> None:
        if backend is None:
            raise ValueError("A trigger backend must be explicitly supplied.")
        expected_name = backend.backend_name
        if backend_name != expected_name:
            raise ValueError("Trigger backend name must match its actual transport identity.")
        if (backend_name == "null") == backend.emits_external_markers:
            raise ValueError(
                "Trigger transport identity must match its external-marker capability."
            )
        self._backend = backend
        self._backend_name = backend_name
        self._raw_records: list[_RawTriggerAttempt] = []
        self._last_output_attempt_index: int | None = None

    @property
    def emits_hardware_triggers(self) -> bool:
        return self._backend.emits_hardware_triggers

    @property
    def emits_external_markers(self) -> bool:
        return self._backend.emits_external_markers

    @property
    def backend_name(self) -> str:
        """Return the logical backend identifier used in trigger logs."""

        return self._backend_name

    @property
    def records(self) -> tuple[TriggerRecord, ...]:
        """Materialize neutral trigger records outside the display callback."""

        return tuple(
            TriggerRecord(
                trigger_index=index,
                frame_index=frame_index,
                time_s=time_s,
                code=code,
                label=label,
                backend_name=self._backend_name,
                status=status,
                message=message,
            )
            for index, (frame_index, time_s, code, label, status, message) in enumerate(
                self._raw_records
            )
        )

    def connect(self) -> None:
        self._backend.connect()

    def send_trigger(
        self,
        code: int,
        *,
        frame_index: int | None = None,
        label: str | None = None,
        time_s: float | None = None,
    ) -> None:
        trigger_code = validate_event_trigger_code(code, label=label or "trigger")
        self.send_prevalidated_trigger(
            trigger_code,
            frame_index=frame_index,
            label=label,
            time_s=time_s,
        )

    def send_prevalidated_trigger(
        self,
        code: int,
        *,
        frame_index: int | None = None,
        label: str | None = None,
        time_s: float | None = None,
    ) -> None:
        """Submit the marker and append only primitive callback-time data."""

        normalized_label = label or "trigger"
        normalized_frame_index = frame_index if frame_index is not None else 0
        status: TriggerStatus = "sent"
        message: str | None = (
            "Datagram submitted locally; Recorder receipt and recording are unverified."
            if self._backend_name == "unicorn_udp"
            else None
        )
        caught_exception: Exception | None = None
        if self._backend_name == "null":
            self._raw_records.append(
                (
                    normalized_frame_index,
                    time_s,
                    code,
                    normalized_label,
                    "skipped_disabled",
                    "Trigger output is disabled; marker was logged only.",
                )
            )
            return

        try:
            self._backend.send_prevalidated_trigger(
                code,
                frame_index=frame_index,
                label=label,
                time_s=time_s,
            )
        except Exception as exc:
            status = "error"
            message = str(exc)
            caught_exception = exc
            if isinstance(exc, TriggerCompletionError):
                self._mark_last_error(message)
                message = "This marker was not sent because the previous marker failed. " + message

        if not isinstance(caught_exception, TriggerSubmissionBlockedError):
            self._last_output_attempt_index = len(self._raw_records)
        self._raw_records.append(
            (normalized_frame_index, time_s, code, normalized_label, status, message)
        )
        if status == "error":
            raise TriggerEmissionError(message) from caught_exception

    def send_session_marker(self, code: int) -> None:
        """Send an untimed boundary without inserting a fake frame into run records."""
        label = SESSION_MARKERS[code]
        if not self.emits_external_markers:
            raise TriggerEmissionError("A session marker requires a recording backend.")
        pulsed = self.backend_name in {
            "brainproducts_triggerbox", "brainproducts_parallel", "egi_din", "ant_mylab_ttl",
        }
        try:
            # Establish idle before and after a boundary, even if Escape was pressed
            # on a marker frame. Never wait or submit these inside a flip callback.
            self.finish_pending_output()
            if pulsed:
                self._backend.reset()
            elif self.backend_name == "serial":
                time.sleep(0.010)  # BioSemi's automatic 8 ms pulse plus idle.
            self._last_output_attempt_index = None
            self._backend.send_trigger(code, label=label)
            self._backend.finish_pending_output()
            if pulsed:
                self._backend.reset()
            elif self.backend_name == "serial":
                time.sleep(0.010)
        except Exception as exc:
            raise TriggerEmissionError(f"Studio {label} marker {code} failed: {exc}") from exc

    def _mark_last_error(self, message: str) -> None:
        index = self._last_output_attempt_index
        if index is not None and self._raw_records[index][4] == "sent":
            frame, time_s, code, label, _status, _message = self._raw_records[index]
            self._raw_records[index] = (frame, time_s, code, label, "error", message)

    def finish_pending_output(self) -> None:
        try:
            self._backend.finish_pending_output()
        except Exception as exc:
            if isinstance(exc, TriggerCompletionError):
                self._mark_last_error(str(exc))
            raise TriggerEmissionError(str(exc)) from exc

    def reset(self) -> None:
        try:
            self._backend.reset()
        except Exception as exc:
            if isinstance(exc, TriggerCompletionError):
                self._mark_last_error(str(exc))
            LOGGER.exception(
                "Trigger backend reset failed.",
                extra={"backend_name": self._backend_name},
            )
            raise

    def close(self) -> None:
        try:
            self._backend.close()
        except TriggerCompletionError as exc:
            self._mark_last_error(str(exc))
            raise


class LoggedNullBackend(LoggedTriggerBackend):
    """Compatibility alias for explicit log-only trigger output."""

    def __init__(self) -> None:
        super().__init__(backend=NullBackend(), backend_name="null")


def _build_serial_backend(options: Mapping[str, object]) -> SerialBackend:
    return SerialBackend(
        resolve_serial_port(options.get("serial_port")),
        _positive_int_option(options, "serial_baudrate", default=115200),
        pulse_width_ms=_non_negative_int_option(
            options,
            "serial_pulse_width_ms",
            default=10,
        ),
        reset_code=_optional_reset_code_option(options, "serial_reset_code", default=None),
        reset_delay_ms=_non_negative_int_option(
            options,
            "serial_reset_delay_ms",
            default=5,
        ),
    )


def build_trigger_backend(
    runtime_options: Mapping[str, object] | None = None,
) -> tuple[LoggedTriggerBackend, list[str]]:
    """Create the runtime trigger backend wrapper and any launch warnings."""

    options = runtime_options or {}
    backend_name = validate_production_recording(options)
    if backend_name == "serial":
        return LoggedTriggerBackend(_build_serial_backend(options), backend_name="serial"), []
    if backend_name == "unicorn_udp":
        return LoggedTriggerBackend(
            UnicornUDPBackend(
                _positive_int_option(options, "unicorn_udp_port", default=1000)
            ),
            backend_name="unicorn_udp",
        ), []
    if backend_name == "brainproducts_triggerbox":
        return LoggedTriggerBackend(
            BrainProductsTriggerBoxBackend(
                port=str(options.get("brainproducts_serial_port", "COM3")).strip(),
                pulse_width_ms=_positive_int_option(
                    options, "brainproducts_pulse_width_ms", default=10,
                ),
            ),
            backend_name="brainproducts_triggerbox",
        ), []
    if backend_name == "egi_din":
        return LoggedTriggerBackend(
            EgiDinParallelBackend(
                address=_positive_int_option(options, "egi_parallel_address"),
                pulse_width_ms=_positive_int_option(options, "egi_pulse_width_ms"),
            ),
            backend_name="egi_din",
        ), []
    if backend_name == "ant_mylab_ttl":
        return LoggedTriggerBackend(
            AntMylabParallelBackend(
                address=_positive_int_option(options, "ant_parallel_address"),
                pulse_width_ms=_positive_int_option(options, "ant_pulse_width_ms"),
                sampling_rate_hz=_positive_int_option(options, "ant_sampling_rate_hz"),
            ),
            backend_name="ant_mylab_ttl",
        ), []
    if backend_name == "brainproducts_parallel":
        return LoggedTriggerBackend(
            ParallelPortBackend(
                address=_positive_int_option(options, "brainproducts_parallel_address"),
                pulse_width_ms=_positive_int_option(
                    options, "brainproducts_pulse_width_ms", default=10,
                ),
            ),
            backend_name="brainproducts_parallel",
        ), []
    return LoggedNullBackend(), []


def _positive_int_option(
    options: Mapping[str, object],
    name: str,
    *,
    default: int | None = None,
) -> int:
    value = options.get(name, default)
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return value


def _non_negative_int_option(
    options: Mapping[str, object],
    name: str,
    *,
    default: int,
) -> int:
    value = options.get(name, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer.")
    return value


def _optional_reset_code_option(
    options: Mapping[str, object],
    name: str,
    *,
    default: int | None,
) -> int | None:
    value = options.get(name, default)
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value != 0:
        raise ValueError(f"{name} must be None or the integer 0.")
    return value
