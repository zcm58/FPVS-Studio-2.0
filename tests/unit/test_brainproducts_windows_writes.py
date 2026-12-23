"""Real pyserial Windows write/close paths with intercepted WinAPI, never COM I/O."""

from __future__ import annotations

import csv
import ctypes
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from tests.unit.runtime_launcher_helpers import StubEngine

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.execution import AcquisitionEvidence
from fpvs_studio.core.models import ProjectRecordingSettings
from fpvs_studio.core.serialization import read_json_file, save_project_file
from fpvs_studio.runtime.run_worker import RuntimeWorker
from fpvs_studio.runtime.triggers import LoggedTriggerBackend, TriggerEmissionError
from fpvs_studio.triggers import brainproducts_backend as backend_module
from fpvs_studio.triggers import brainproducts_windows as windows_module
from fpvs_studio.triggers.brainproducts_backend import (
    BrainProductsTriggerBoxBackend,
    BrainProductsTriggerBoxError,
)

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Native pyserial Windows path")


class _NativeDriver:
    def __init__(self, monkeypatch):
        import serial
        from serial import serialwin32

        self.win32 = serialwin32.win32
        self.changed = threading.Condition()
        self.local = threading.local()
        self.writes = []
        self.blocked = set()
        self.errors = {}
        self.submission_errors = {}
        self.query_error = None
        self.short = set()
        self.reused_pending = False
        self.cancelled = False
        self.cancel_completes = True
        self.cancel_error = None
        self.closed = False
        self.port = serialwin32.Serial(port=None, timeout=0, write_timeout=0)
        self.port._port_handle = 123456
        self.port._overlapped_read = None
        self.port._overlapped_write = self.win32.OVERLAPPED()
        self.port._overlapped_write.hEvent = 234567
        self.port._orgTimeouts = self.win32.COMMTIMEOUTS()
        self.port.is_open = True
        self.module = SimpleNamespace(
            Serial=lambda **kwargs: self.port, EIGHTBITS=serial.EIGHTBITS,
            PARITY_NONE=serial.PARITY_NONE, STOPBITS_ONE=serial.STOPBITS_ONE,
        )
        monkeypatch.setattr(self.win32, "CreateFile", self._forbid_open)
        monkeypatch.setattr(self.win32, "WriteFile", self._write)
        monkeypatch.setattr(self.win32, "GetLastError", lambda: getattr(self.local, "error", 0))
        monkeypatch.setattr(self.win32, "GetOverlappedResult", self._result)
        monkeypatch.setattr(self.win32, "CancelIoEx", self._cancel)
        monkeypatch.setattr(self.win32, "SetCommTimeouts", lambda *args: True)
        monkeypatch.setattr(self.win32, "CloseHandle", self._close)

    @staticmethod
    def _forbid_open(*args):
        raise AssertionError("These tests must never open a native handle")

    def _write(self, handle, payload, size, count, overlapped):
        with self.changed:
            self.reused_pending |= len(self.writes) in self.blocked
            self.writes.append((bytes(payload), time.perf_counter()))
            index = len(self.writes)
            self.changed.notify_all()
        ctypes.cast(count, ctypes.POINTER(self.win32.DWORD))[0] = size
        if index in self.submission_errors:
            self.local.error = self.submission_errors[index]
            return False
        self.local.error = self.win32.ERROR_IO_PENDING if index in self.blocked else 0
        return index not in self.blocked

    def _result(self, handle, overlapped, count, wait):
        assert wait is False, "No native blocking wait is allowed"
        if self.query_error is not None:
            self.local.error = self.query_error
            return False
        index = len(self.writes)
        if index in self.blocked:
            self.local.error = self.win32.ERROR_IO_INCOMPLETE
            return False
        if index in self.errors:
            self.local.error = self.errors[index]
            return False
        ctypes.cast(count, ctypes.POINTER(self.win32.DWORD))[0] = 0 if index in self.short else 1
        self.local.error = 0
        return True

    def _cancel(self, handle, overlapped):
        self.cancelled = True
        if self.cancel_completes:
            self.blocked.discard(len(self.writes))
            if self.cancel_error is None:
                self.errors[len(self.writes)] = self.win32.ERROR_OPERATION_ABORTED
        if self.cancel_error is not None:
            self.local.error = self.cancel_error
            return False
        return True

    def _close(self, handle):
        if handle == 123456:
            self.closed = True
        return True

    def wait_for_writes(self, count):
        with self.changed:
            assert self.changed.wait_for(lambda: len(self.writes) >= count, timeout=2)


@pytest.fixture
def native_driver(monkeypatch):
    driver = _NativeDriver(monkeypatch)
    yield driver
    # Synthetic handles must never reach native finalizers after patches are undone.
    driver.port.is_open = False
    driver.port._port_handle = None


def test_pending_event_completes_before_pulse_timer_and_reset(native_driver):
    driver = native_driver
    driver.blocked.add(2)
    backend = BrainProductsTriggerBoxBackend("COM4", pulse_width_ms=5, serial_module=driver.module)
    backend.connect()
    try:
        backend.send(55)
        time.sleep(.02)
        assert len(driver.writes) == 2, "Reset must not overwrite a pending event"
        assert not driver.reused_pending
        completed_at = time.perf_counter()
        driver.blocked.remove(2)
        driver.wait_for_writes(3)
        assert driver.writes[2][1] - completed_at >= .005
        backend.reset()
    finally:
        driver.blocked.clear()
        backend.close()


def test_native_write_completion_error_is_retained_and_aborts(native_driver):
    driver = native_driver
    driver.blocked.add(2)
    backend = BrainProductsTriggerBoxBackend("COM4", pulse_width_ms=5, serial_module=driver.module)
    backend.connect()
    backend.send(55)
    driver.errors[2] = 1117
    driver.blocked.remove(2)
    try:
        with pytest.raises(BrainProductsTriggerBoxError, match="1117"):
            backend.reset()
        with pytest.raises(BrainProductsTriggerBoxError, match="1117"):
            backend.send(55)
    finally:
        with pytest.raises(BrainProductsTriggerBoxError, match="1117"):
            backend.close()
    assert driver.closed
    assert not driver.reused_pending


@pytest.mark.parametrize("observed_at", ["next_flip", "condition_end", "early_stop", "close"])
def test_triggerbox_late_write_failure_identifies_original_marker(native_driver, observed_at):
    driver = native_driver
    driver.blocked.add(2)
    adapter = BrainProductsTriggerBoxBackend("COM4", pulse_width_ms=10, serial_module=driver.module)
    backend = LoggedTriggerBackend(adapter, backend_name=adapter.backend_name)
    backend.connect()
    try:
        backend.send_trigger(55, frame_index=30, label="oddball_onset")
        with adapter._condition:
            driver.errors[2] = 1117
            driver.blocked.remove(2)
            assert adapter._condition.wait_for(lambda: adapter._failure is not None, timeout=2)
        if observed_at == "next_flip":
            with pytest.raises(TriggerEmissionError, match="1117"):
                backend.send_trigger(55, frame_index=80, label="oddball_onset")
        elif observed_at == "condition_end":
            with pytest.raises(BrainProductsTriggerBoxError, match="1117"):
                backend.reset()
        elif observed_at == "early_stop":
            with pytest.raises(TriggerEmissionError, match="1117"):
                backend.send_session_marker(58)
        if observed_at != "close":
            assert backend.records[0].status == "error"
    finally:
        driver.blocked.clear()
        with pytest.raises(BrainProductsTriggerBoxError, match="1117"):
            backend.close()

    records = backend.records
    assert (records[0].frame_index, records[0].code, records[0].status) == (30, 55, "error")
    if observed_at == "next_flip":
        assert len(records) == 2 and records[1].frame_index == 80
        assert "This marker was not sent" in (records[1].message or "")
    else:
        assert len(records) == 1
    assert [byte for byte, _ in driver.writes if byte != b"\x00"] == [b"\x37"]
    assert driver.closed


def test_triggerbox_refused_flip_does_not_hide_pending_event_failure(native_driver):
    driver = native_driver
    driver.blocked.add(2)
    adapter = BrainProductsTriggerBoxBackend("COM4", pulse_width_ms=10, serial_module=driver.module)
    backend = LoggedTriggerBackend(adapter, backend_name=adapter.backend_name)
    backend.connect()
    try:
        backend.send_trigger(55, frame_index=30, label="oddball_onset")
        with pytest.raises(TriggerEmissionError, match="overlaps"):
            backend.send_trigger(55, frame_index=80, label="oddball_onset")
        with adapter._condition:
            driver.errors[2] = 1117
            driver.blocked.remove(2)
        with pytest.raises(BrainProductsTriggerBoxError, match="1117"):
            backend.reset()
    finally:
        driver.blocked.clear()
        with pytest.raises(BrainProductsTriggerBoxError, match="1117"):
            backend.close()

    first, refused = backend.records
    assert first.status == refused.status == "error"
    assert "1117" in (first.message or "")
    assert "overlaps" in (refused.message or "")
    assert [byte for byte, _ in driver.writes if byte != b"\x00"] == [b"\x37"]
    assert driver.closed


def test_triggerbox_failed_automatic_zero_marks_its_event(native_driver):
    driver = native_driver
    driver.errors[3] = 1117
    adapter = BrainProductsTriggerBoxBackend("COM4", pulse_width_ms=10, serial_module=driver.module)
    backend = LoggedTriggerBackend(adapter, backend_name=adapter.backend_name)
    backend.connect()
    try:
        backend.send_trigger(55, frame_index=30, label="oddball_onset")
        with pytest.raises(BrainProductsTriggerBoxError, match="clear the trigger signal"):
            backend.reset()
    finally:
        with pytest.raises(BrainProductsTriggerBoxError, match="clear the trigger signal"):
            backend.close()

    event, = backend.records
    assert event.status == "error"
    assert "code 0" in (event.message or "")
    assert driver.closed


def test_triggerbox_20_hz_slot_with_coarse_condition_waits(native_driver, monkeypatch):
    driver = native_driver
    adapter = BrainProductsTriggerBoxBackend("COM4", pulse_width_ms=10, serial_module=driver.module)
    adapter.connect()
    elapsed = time.perf_counter()
    started = elapsed
    condition_wait = adapter._condition.wait

    def wait_for_fake_device(seconds):
        nonlocal elapsed
        with adapter._condition:
            elapsed += seconds
            driver.blocked.discard(len(driver.writes))

    def coarse_worker_wait(timeout=None):
        if timeout is not None and threading.current_thread() is adapter._worker:
            # One coarse Windows wait tick readily covers a 0.8 ms fake USB write.
            assert 0 < timeout < 0.015625
            wait_for_fake_device(0.015625)
            return False
        return condition_wait(timeout)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(
                backend_module, "time",
                SimpleNamespace(perf_counter=lambda: elapsed, sleep=wait_for_fake_device),
            )
            with adapter._condition:
                patch.setattr(adapter._condition, "wait", coarse_worker_wait)
                # The marker and its zero both complete after the first wait.
                driver.blocked.update({2, 3})
                adapter.send(55)
                assert adapter._condition.wait_for(lambda: not adapter._pulse_active, timeout=2)
                assert adapter._ready_at <= started + 0.050
                elapsed = started + 0.050
                adapter.send(31)
                assert adapter._condition.wait_for(lambda: not adapter._pulse_active, timeout=2)
    finally:
        driver.blocked.clear()
        adapter.close()
    assert [byte for byte, _ in driver.writes[:5]] == [
        b"\x00", b"\x37", b"\x00", b"\x1f", b"\x00",
    ]
    assert not driver.reused_pending
    assert driver.closed


@pytest.mark.parametrize("export_mode", ["full", "compact"])
def test_interrupted_actichamp_visit_preserves_the_failed_marker_in_saved_evidence(
    native_driver, monkeypatch, sample_project, sample_project_root, export_mode,
):
    project, root = sample_project, sample_project_root
    project.settings.recording = ProjectRecordingSettings(
        recording_backend="brainproducts_triggerbox", brainproducts_amplifier="actichamp",
        brainproducts_sampling_rate_hz=500, brainproducts_serial_port="COM4",
    )
    project.settings.protocol.base_hz = 6
    project.settings.session.block_count = 3
    project.settings.fixation_task.enabled = False
    project.settings.presentation.pre_stream_fixation_seconds = 0
    project.conditions[0].oddball_cycle_repeats_per_sequence = 1
    save_project_file(project, root / "project.json")
    plan = compile_session_plan(project, project_root=root, refresh_hz=60, random_seed=77)
    first, second, third = plan.ordered_entries()
    driver = native_driver
    adapter = BrainProductsTriggerBoxBackend("COM4", pulse_width_ms=10, serial_module=driver.module)
    monkeypatch.setattr(
        "fpvs_studio.runtime.triggers.BrainProductsTriggerBoxBackend", lambda **options: adapter,
    )

    captures = {}
    engine = StubEngine(captures)
    summarize = engine.run_condition

    def display(run_spec, project_root, *, runtime_options=None, trigger_backend=None):
        result = summarize(run_spec, project_root, runtime_options=runtime_options)
        assert trigger_backend is not None
        start, oddball = run_spec.trigger_events
        assert start.frame_index == 0 and oddball.code == 55
        trigger_backend.send_prevalidated_trigger(start.code, frame_index=0, label=start.label)
        time.sleep(oddball.frame_index / run_spec.display.refresh_hz)
        with adapter._condition:
            fail_oddball = run_spec.run_id == second.run_id
            ordinal = len(driver.writes) + 1
            if fail_oddball:
                driver.blocked.add(ordinal)
            trigger_backend.send_prevalidated_trigger(
                oddball.code, frame_index=oddball.frame_index, label=oddball.label,
            )
            if fail_oddball:
                driver.errors[ordinal] = 1117
                driver.blocked.remove(ordinal)
        return result

    monkeypatch.setattr(engine, "run_condition", display)
    output = root / "runs" / "synthetic"
    with pytest.raises(TriggerEmissionError, match="1117"):
        RuntimeWorker(engine).execute_session(
            root, plan, output, participant_number="077", participant_session_number=1,
            relative_output_dir="runs/synthetic",
            runtime_options={**project.settings.recording.model_dump(), "export_mode": export_mode},
        )
    evidence_path, = (root / "logs" / "acquisition").glob("*.acquisition-v1.json")
    evidence = read_json_file(evidence_path, AcquisitionEvidence)
    assert evidence.recording.effective_backend == "brainproducts_triggerbox"
    assert evidence.recording.brainproducts_sampling_rate_hz == 500
    assert captures["run_ids"] == [first.run_id, second.run_id]
    assert [run.run_id for run in evidence.runs] == [first.run_id, second.run_id, third.run_id]
    assert evidence.runs[0].state == "completed"
    assert evidence.runs[2].state == "not_started"
    assert evidence.runs[2].attempted_events == []
    assert [event.status for event in evidence.runs[0].attempted_events] == ["sent", "sent"]
    start_event, failed_oddball = evidence.runs[1].attempted_events
    assert start_event.status == "sent"
    assert failed_oddball.code == 55 and failed_oddball.status == "error"
    assert "1117" in (failed_oddball.message or "")
    assert not tuple((root / "logs" / "acquisition").glob("*-completed.fpvsconfig"))
    assert driver.closed
    if export_mode == "full":
        with (output / "trigger_log.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert [row["status"] for row in rows if row["code"] == "55"] == ["sent", "error"]
    else:
        assert not (output / "trigger_log.csv").exists()


def _run_in_thread(action):
    errors = []

    def run():
        try:
            action()
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, errors


def test_connect_waits_for_initial_zero_completion(native_driver):
    driver = native_driver
    driver.blocked.add(1)
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    thread, errors = _run_in_thread(backend.connect)
    driver.wait_for_writes(1)
    try:
        time.sleep(.02)
        assert thread.is_alive()
        assert backend._worker is None
    finally:
        driver.blocked.clear()
        thread.join(timeout=2)
        backend.close()
    assert not thread.is_alive()
    assert not errors


def test_connect_preserves_native_initial_zero_failure_cause(native_driver):
    driver = native_driver
    driver.errors[1] = 1117
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    with pytest.raises(BrainProductsTriggerBoxError, match="1117") as failure:
        backend.connect()
    assert isinstance(failure.value.__cause__, OSError)
    assert failure.value.__cause__.winerror == 1117
    assert driver.closed


def test_pending_zero_prevents_next_event_and_starts_low_interval_on_completion(native_driver):
    driver = native_driver
    driver.blocked.add(3)
    backend = BrainProductsTriggerBoxBackend("COM4", pulse_width_ms=30, serial_module=driver.module)
    backend.connect()
    try:
        backend.send(55)
        driver.wait_for_writes(3)
        time.sleep(.04)
        with pytest.raises(BrainProductsTriggerBoxError, match="overlaps"):
            backend.send(55)
        driver.blocked.remove(3)
        with backend._condition:
            assert backend._condition.wait_for(lambda: not backend._pulse_active, timeout=2)
            with pytest.raises(BrainProductsTriggerBoxError, match="low interval"):
                backend.send(55)
        backend.reset()
        backend.send(55)
    finally:
        driver.blocked.clear()
        backend.close()
    assert not driver.reused_pending


def test_close_drains_final_zero_before_releasing_handle(native_driver):
    driver = native_driver
    driver.blocked.add(3)
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    backend.connect()
    thread, errors = _run_in_thread(backend.close)
    driver.wait_for_writes(3)
    try:
        time.sleep(.02)
        assert thread.is_alive()
        assert not driver.closed
        assert backend._native_write._payload == b"\x00"
    finally:
        driver.blocked.clear()
        thread.join(timeout=2)
    assert not thread.is_alive()
    assert not errors
    assert driver.closed
    assert not driver.cancelled


def test_close_surfaces_final_zero_completion_failure(native_driver):
    driver = native_driver
    driver.errors[3] = 1117
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    backend.connect()
    with pytest.raises(BrainProductsTriggerBoxError, match="1117"):
        backend.close()
    assert driver.closed


def test_native_short_completion_rejects_event(native_driver):
    driver = native_driver
    driver.short.add(2)
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    backend.connect()
    with pytest.raises(BrainProductsTriggerBoxError, match="completed with 0 bytes"):
        backend.send(55)
    with pytest.raises(BrainProductsTriggerBoxError, match="completed with 0 bytes"):
        backend.close()
    assert driver.closed


@pytest.mark.parametrize("cancel_completes", [True, False])
def test_timed_out_native_write_cancellation_preserves_storage_until_terminal(
    native_driver, monkeypatch, cancel_completes,
):
    driver = native_driver
    driver.blocked.add(2)
    driver.cancel_completes = cancel_completes
    retained = []
    monkeypatch.setattr(backend_module, "_WRITE_TIMEOUT_S", .04)
    monkeypatch.setattr(windows_module, "_RETAINED_WRITES", retained)
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    backend.connect()
    backend.send(55)
    with pytest.raises(BrainProductsTriggerBoxError, match="timed out while sending"):
        backend.reset()
    started = time.monotonic()
    with pytest.raises(BrainProductsTriggerBoxError) as failure:
        backend.close()
    assert time.monotonic() - started < 1
    assert driver.cancelled
    assert not driver.reused_pending
    if cancel_completes:
        assert driver.closed
        assert not retained
    else:
        assert "retained until process exit" in str(failure.value)
        assert not driver.closed
        assert driver.port.is_open
        assert len(driver.writes) == 2
        assert len(retained) == 1
        assert retained[0]._connection is driver.port
        assert retained[0]._payload == b"7"


@pytest.mark.parametrize("query_error", [6, 87])
def test_invalid_completion_query_retains_unconfirmed_native_storage(
    native_driver, monkeypatch, query_error,
):
    driver = native_driver
    retained = []
    monkeypatch.setattr(windows_module, "_RETAINED_WRITES", retained)
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    backend.connect()
    driver.query_error = query_error
    with pytest.raises(BrainProductsTriggerBoxError, match=f"WinError {query_error}"):
        backend.send(55)
    with pytest.raises(BrainProductsTriggerBoxError, match="retained until process exit"):
        backend.close()
    assert not driver.closed
    assert driver.port.is_open
    assert len(driver.writes) == 2
    assert len(retained) == 1
    assert retained[0]._connection is driver.port
    assert retained[0]._payload == b"7"


@pytest.mark.parametrize("error", [8, 995, 1784])
def test_native_submission_rejection_does_not_retry_or_retain_storage(native_driver, error):
    driver = native_driver
    driver.submission_errors[2] = error
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    backend.connect()
    with pytest.raises(BrainProductsTriggerBoxError, match="serial write returned 0"):
        backend.send(255)
    assert backend._native_write is not None and not backend._native_write.pending
    with pytest.raises(BrainProductsTriggerBoxError, match="serial write returned 0"):
        backend.close()
    assert [payload for payload, _when in driver.writes] == [b"\x00", b"\xff", b"\x00"]
    assert driver.closed
    assert not driver.reused_pending


@pytest.mark.parametrize("cancel_completes", [True, False])
def test_initial_zero_timeout_releases_only_confirmed_native_storage(
    native_driver, monkeypatch, cancel_completes,
):
    driver = native_driver
    driver.blocked.add(1)
    driver.cancel_completes = cancel_completes
    retained = []
    monkeypatch.setattr(backend_module, "_WRITE_TIMEOUT_S", .025)
    monkeypatch.setattr(windows_module, "_RETAINED_WRITES", retained)
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    with pytest.raises(BrainProductsTriggerBoxError, match="timed out while clearing") as caught:
        backend.connect()
    backend.close()
    assert backend._worker is None
    assert len(driver.writes) == 1
    assert driver.cancelled
    assert driver.closed is cancel_completes
    assert bool(retained) is not cancel_completes
    if not cancel_completes:
        assert "retained until process exit" in str(caught.value)
        assert retained[0]._payload == b"\x00"
        assert retained[0]._connection is driver.port


@pytest.mark.parametrize("cancel_error, completes", [(1168, True), (5, True), (5, False)])
def test_cancel_failure_never_substitutes_for_native_completion(
    native_driver, monkeypatch, cancel_error, completes,
):
    driver = native_driver
    driver.blocked.add(2)
    driver.cancel_error = cancel_error
    driver.cancel_completes = completes
    retained = []
    monkeypatch.setattr(backend_module, "_WRITE_TIMEOUT_S", .025)
    monkeypatch.setattr(windows_module, "_RETAINED_WRITES", retained)
    backend = BrainProductsTriggerBoxBackend("COM4", serial_module=driver.module)
    backend.connect()
    backend.send(128)
    with pytest.raises(BrainProductsTriggerBoxError, match="timed out while sending"):
        backend.reset()
    with pytest.raises(BrainProductsTriggerBoxError) as caught:
        backend.close()
    assert driver.closed is completes
    assert bool(retained) is not completes
    assert not driver.reused_pending
    assert len(driver.writes) == (3 if completes else 2)
    if cancel_error == 1168:
        assert "cancellation failed" not in str(caught.value)
        assert "could not finish shutting down" not in str(caught.value)
    else:
        assert "WinError 5" in str(caught.value)
    if not completes:
        assert "retained until process exit" in str(caught.value)
        assert retained[0]._payload == b"\x80"
