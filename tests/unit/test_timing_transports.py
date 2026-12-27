"""Photodiode launch routing using fake readiness, preflight and playback boundaries."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from tests.platform_adapters import set_module_platform, windows_runtime

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.runtime import launcher, timing_bench
from fpvs_studio.runtime.launcher import LaunchSettings, LaunchSettingsError
from fpvs_studio.runtime.recording import resolve_recording_backend

_DEVICES = {
    "serial": {"serial_port": "COM17", "serial_pulse_width_ms": 9},
    "biosemi_active_three": {"serial_port": "COM18", "serial_pulse_width_ms": 8},
    "unicorn_udp": {"unicorn_udp_port": 2386},
    "brainproducts_triggerbox": {
        "brainproducts_serial_port": "COM19",
        "brainproducts_amplifier": "actichamp",
        "brainproducts_sampling_rate_hz": 500,
        "brainproducts_pulse_width_ms": 20,
    },
    "brainproducts_parallel": {
        "brainproducts_parallel_address": 0x378,
        "brainproducts_sampling_rate_hz": 500,
        "brainproducts_pulse_width_ms": 14,
    },
    "egi_din": {"egi_parallel_address": 0xD120, "egi_pulse_width_ms": 7},
    "ant_mylab_ttl": {
        "ant_parallel_address": 0xD130,
        "ant_pulse_width_ms": 6,
        "ant_sampling_rate_hz": 512,
    },
}


@pytest.fixture
def bench(monkeypatch, sample_project_root, sample_project):
    windows_runtime(monkeypatch)
    set_module_platform(monkeypatch, timing_bench, "win32")
    sample_project.settings.fixation_task.enabled = False
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 3
    plan = compile_session_plan(sample_project, refresh_hz=60, project_root=sample_project_root)
    recorder = Mock()
    preflight = Mock(return_value=None)
    worker = Mock()
    worker.return_value.execute_session.return_value = SimpleNamespace(aborted=True, run_results=[])
    monkeypatch.setattr(launcher, "require_unicorn_recorder_recording", recorder)
    monkeypatch.setattr(launcher, "preflight_session_plan", preflight)
    monkeypatch.setattr(timing_bench, "RuntimeWorker", worker)
    monkeypatch.setattr(timing_bench, "_revision", lambda: {})
    monkeypatch.setattr("fpvs_studio.tools.timing_analysis.analyze_timing", Mock())

    def launch(settings):
        folder = launcher.launch_timing_session(
            sample_project_root,
            plan,
            launch_settings=settings,
            engine_factory=lambda: SimpleNamespace(engine_id="psychopy"),
        )
        return json.loads((folder / "timing.json").read_text(encoding="utf-8"))

    return SimpleNamespace(launch=launch, recorder=recorder, preflight=preflight, worker=worker)


def _settings(device):
    return LaunchSettings(
        timing_validation=OpticalSettings(pattern="oddball"),
        recording_operator_confirmed=True,
        recording_backend=device,
        recording_selection_source="project_settings",
        **_DEVICES[device],
    )


@pytest.mark.parametrize("device", _DEVICES)
def test_confirmed_device_reaches_preflight_worker_and_evidence(bench, device):
    settings = _settings(device)
    for blocked in (
        replace(settings, recording_operator_confirmed=False),
        replace(settings, serial_enabled=False),
    ):
        with pytest.raises(LaunchSettingsError, match="Confirm"):
            bench.launch(blocked)
    bench.recorder.assert_not_called()
    bench.preflight.assert_not_called()
    bench.worker.assert_not_called()

    metadata = bench.launch(settings)
    assert bench.recorder.call_count == int(device == "unicorn_udp")
    bench.preflight.assert_called_once()
    options = bench.preflight.call_args.kwargs["runtime_options"]
    assert bench.worker.return_value.execute_session.call_args.kwargs["runtime_options"] is options
    assert metadata["mode"] == "bench" and metadata["operator_confirmed"]
    assert metadata["recording_selection_source"] == "project_settings"
    assert metadata["recording_backend"] == options["recording_backend"] == device
    transport = "serial" if device == "biosemi_active_three" else device
    assert metadata["backend"] == resolve_recording_backend(options) == transport
    for key, value in _DEVICES[device].items():
        assert options[key] == value
        if key.endswith("parallel_address"):
            assert metadata["parallel_port_address"] == value
        elif key.endswith("pulse_width_ms"):
            assert metadata["pulse_width_ms"] == value
        elif key.endswith("serial_port"):
            assert metadata["serial_port"] == value
        elif key == "unicorn_udp_port":
            assert metadata["udp_port"] == value and metadata["udp_host"] == "127.0.0.1"
        else:
            assert metadata[key] == value
    if metadata["serial_port"]:
        assert metadata["baudrate"] == (115200 if transport == "serial" else 2_000_000)


@pytest.mark.parametrize("device", _DEVICES)
@pytest.mark.parametrize("mode", ["test", "pilot"])
def test_local_modes_do_not_probe_recorder_or_expose_live_endpoints(bench, device, mode):
    settings = replace(
        _settings(device),
        experiment_test_mode=mode == "test",
        pilot_mode=mode == "pilot",
        recording_operator_confirmed=False,
        serial_enabled=False,
    )
    metadata = bench.launch(settings)
    bench.recorder.assert_not_called()
    options = bench.worker.return_value.execute_session.call_args.kwargs["runtime_options"]
    assert resolve_recording_backend(options) == metadata["backend"] == "null"
    assert metadata["recording_backend"] == device and metadata["mode"] == mode
    assert not metadata["operator_confirmed"]
    for key in ("serial_port", "parallel_port_address", "udp_host", "udp_port", "pulse_width_ms"):
        assert metadata[key] is None


def test_unready_or_unknown_transport_never_falls_back_to_display_only(bench):
    settings = _settings("unicorn_udp")
    for invalid in (
        replace(settings, recording_backend="unknown"),
        replace(settings, unicorn_udp_port=0),
        replace(_settings("brainproducts_parallel"), brainproducts_parallel_address=None),
        replace(_settings("ant_mylab_ttl"), ant_sampling_rate_hz=None),
    ):
        with pytest.raises(LaunchSettingsError):
            bench.launch(invalid)
    bench.recorder.assert_not_called()
    bench.recorder.side_effect = RuntimeError("Recorder unavailable")
    with pytest.raises(RuntimeError, match="Recorder unavailable"):
        bench.launch(settings)
    bench.preflight.assert_not_called()
    bench.worker.assert_not_called()
