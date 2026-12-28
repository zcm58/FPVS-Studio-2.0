"""Built-in photodiode playback, with only the display and device boundaries faked."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image
from tests.platform_adapters import set_module_platform, windows_runtime

from fpvs_studio.core.compiler import compile_session_plan
from fpvs_studio.core.enums import DutyCycleMode, ExperimentCategory
from fpvs_studio.core.models import ProjectRecordingSettings
from fpvs_studio.core.optical_marker import OpticalSettings, compile_marker
from fpvs_studio.core.validation import validate_project
from fpvs_studio.gui import document_runtime, participant_appearance
from fpvs_studio.gui.document_runtime import DocumentRuntimeMixin
from fpvs_studio.gui.document_support import DocumentError
from fpvs_studio.gui.standard_bench import STANDARD_PROTOCOL, standard_inputs, standard_project
from fpvs_studio.runtime import launcher, timing_bench


@pytest.mark.parametrize("cycles, hz", [(12, 60), (120, 120), (12, 144)])
def test_standard_plan_is_reproducible_and_uses_real_fpvs_schedule(tmp_path, cycles, hz):
    with standard_inputs(tmp_path, cycles) as (project, root):
        assert validate_project(project, refresh_hz=hz).is_valid
        plan = compile_session_plan(project, project_root=root, refresh_hz=hz)
        (entry,) = plan.ordered_entries()
        run = entry.run_spec
        assert not run.fixation.show_cross and not run.fixation_events
        assert not run.fixation.participant_tutorial_enabled
        assert run.display.duty_cycle_mode == DutyCycleMode.SINUSOIDAL
        assert run.pre_stream_fixation_frames == 2 * hz
        assert run.display.total_frames == cycles * 5 * hz // 6
        assert [item.role for item in run.stimulus_sequence] == (
            ["base"] * 4 + ["oddball"]
        ) * cycles
        assert [(t.frame_index, t.code) for t in run.trigger_events] == [(0, 1)] + [
            (i * hz // 6, 55) for i in range(4, 5 * cycles, 5)
        ]
        for path in {item.image_path for item in run.stimulus_sequence}:
            with Image.open(root / path) as image:
                assert image.getextrema() == ((0, 255),) * 3
        for pattern in ("oddball", "stimulus", "alternation", "waveform"):
            commands = compile_marker(run, OpticalSettings(pattern=pattern))
            assert len(commands.states) == run.display.total_frames
    assert not root.exists()
    with standard_inputs(tmp_path, cycles) as (project, root):
        second = compile_session_plan(project, project_root=root, refresh_hz=hz)
        (repeat,) = second.ordered_entries()
        assert run.stimulus_sequence == repeat.run_spec.stimulus_sequence


class _BenchDocument(DocumentRuntimeMixin):
    experiment_test_mode_enabled = False
    attentional_blink_pilot_mode_enabled = False
    local_testing_enabled = False
    uses_default_recording_configuration = True
    recording_configuration = ProjectRecordingSettings(
        recording_backend="biosemi_active_three",
    ).model_dump(mode="json")
    companion_required = False


@pytest.fixture
def document(tmp_path, sample_project):
    doc = _BenchDocument()
    doc._project = sample_project.model_copy(update={
        "experiment_category": ExperimentCategory.ATTENTIONAL_BLINK,
    })
    doc._project.settings.triggers.serial_port = "COM15"
    doc._project_root = tmp_path / "unsaved"
    return doc


@pytest.mark.parametrize("software_only", [True, False])
def test_standard_launch_is_isolated_and_preserves_recording_gates(
    tmp_path, monkeypatch, document, software_only,
):
    windows_runtime(monkeypatch)
    set_module_platform(monkeypatch, timing_bench, "win32")
    set_module_platform(monkeypatch, document_runtime, "win32")
    before = document._project.model_dump_json()
    marker = OpticalSettings(pattern="oddball")
    notes = {"monitor": "bench"}
    settings = document.timing_launch_settings(
        marker, notes, "display", standard_cycles=12, software_only=software_only,
    )
    assert notes == {"monitor": "bench"}
    assert settings.serial_enabled is not software_only
    assert settings.experiment_test_mode is software_only

    factory = Mock(return_value=lambda: SimpleNamespace(engine_id="psychopy"))
    monkeypatch.setattr(participant_appearance, "participant_engine_factory", factory)
    preflight, worker = Mock(return_value=None), Mock()
    worker.return_value.execute_session.return_value = SimpleNamespace(aborted=True, run_results=[])
    monkeypatch.setattr(launcher, "preflight_session_plan", preflight)
    monkeypatch.setattr(timing_bench, "RuntimeWorker", worker)
    monkeypatch.setattr(timing_bench, "_revision", lambda: {})
    monkeypatch.setattr("fpvs_studio.tools.timing_analysis.analyze_timing", Mock())
    monkeypatch.setattr(
        "fpvs_studio.core.randomization.generate_randomization_seeds",
        Mock(side_effect=AssertionError("Standard tests must use fixed seeds.")),
    )
    if not software_only:
        with pytest.raises(launcher.LaunchSettingsError, match="Confirm"):
            document.launch_timing_validation(settings, 60, standard_cycles=12)
        preflight.assert_not_called()
        worker.assert_not_called()
        assert not list(tmp_path.iterdir())
        settings = replace(settings, recording_operator_confirmed=True)
    folder = document.launch_timing_validation(settings, 60, standard_cycles=12)
    preflight.assert_called_once()
    root = worker.call_args.kwargs["bench_asset_root"]
    assert root == preflight.call_args.args[0] and not root.exists()
    assert folder.parent == tmp_path / ".fpvs-studio" / "timing-validation"
    meta = json.loads((folder / "timing.json").read_text(encoding="utf-8"))
    assert meta["notes"] == {
        "monitor": "bench", "standard_protocol": STANDARD_PROTOCOL, "standard_cycles": "12",
    }
    assert meta["state"] == "cancelled"
    assert meta["recording_backend"] == "biosemi_active_three"
    assert meta["serial_port"] == (None if software_only else "COM15")
    assert meta["runs"][0]["oddball_count"] == 12
    assert not document._project_root.exists()
    assert before == document._project.model_dump_json()


def test_standard_launch_refuses_stale_or_unsupported_selections(tmp_path, document):
    marker = OpticalSettings(pattern="oddball")
    with pytest.raises(DocumentError, match="ordinary"):
        document.timing_launch_settings(marker, {}, "display")
    with pytest.raises(DocumentError, match="selector"):
        document.timing_launch_settings(marker, {"standard_cycles": "12"}, "display")
    for value in (0, True, 12.0, 121):
        with pytest.raises(ValueError, match="cycles"):
            standard_project(value)
    settings = document.timing_launch_settings(
        marker, {}, "display", standard_cycles=12, software_only=True,
    )
    for cycles in (None, 120):
        with pytest.raises(DocumentError, match="changed"):
            document.launch_timing_validation(settings, 60, standard_cycles=cycles)
    with pytest.raises(DocumentError, match="refresh"):
        document.launch_timing_validation(settings, 75, standard_cycles=12)
    assert not list(tmp_path.iterdir())
