"""Fake-window tests. No native renderer, trigger transport or physical timing claims."""

from __future__ import annotations

import json
from threading import Event
from types import SimpleNamespace

import pytest
from tests.platform_adapters import set_module_platform
from tests.unit.test_participant_engine import rig  # noqa: F401
from tests.unit.test_psychopy_engine import (
    _build_fake_psychopy,
    _FakeStim,
    _patch_fake_psychopy,
    _RecordingTriggerBackend,
)

from fpvs_studio.core.compiler import compile_run_spec, compile_session_plan
from fpvs_studio.core.enums import DutyCycleMode
from fpvs_studio.core.models import PeripheralFixation
from fpvs_studio.core.optical_marker import OpticalSettings, compile_marker
from fpvs_studio.core.run_spec import TriggerEvent
from fpvs_studio.engines import optical_marker, psychopy_engine
from fpvs_studio.engines.optical_marker import patch_geometry, preview_marker
from fpvs_studio.runtime import windows_display


def _run(project, root, refresh=60.0):
    project.settings.fixation_task.enabled = False
    project.conditions[0].oddball_cycle_repeats_per_sequence = 2
    project.conditions[0].duty_cycle_mode = DutyCycleMode.SINUSOIDAL
    return compile_run_spec(
        project, refresh_hz=refresh, project_root=root, run_id="optical",
    )


@pytest.mark.parametrize("refresh,period", [(60, 10), (120, 20), (144, 24), (59.94, 10)])
def test_compiled_cadence(sample_project, sample_project_root, refresh, period):
    run = _run(sample_project, sample_project_root, refresh)
    snapshot = run.model_dump_json()
    oddballs = compile_marker(run, OpticalSettings(pattern="oddball"))
    assert [(o.frame_index, o.sequence_index, o.code) for o in oddballs.onsets] == [
        (period * 4, 4, 55), (period * 9, 9, 55),
    ]
    assert [i for i, level in enumerate(oddballs.states) if level] == [
        period * 4, period * 4 + 1, period * 9, period * 9 + 1,
    ]
    start = compile_marker(run, OpticalSettings(pattern="oddball", include_condition_start=True))
    assert start.onsets[0].label == "condition_start" and start.onsets[0].code == 1
    assert start.states[:3] == b"\x01\x01\x00"
    inverted = compile_marker(run, OpticalSettings(pattern="oddball", inverted=True))
    assert inverted.states == bytes(1 - value for value in oddballs.states)
    every = compile_marker(run, OpticalSettings(pattern="stimulus", pulse_frames=3))
    assert [o.frame_index for o in every.onsets] == list(range(0, 10 * period, period))
    assert [o.code for o in every.onsets] == [1, None, None, None, 55, None, None, None, None, 55]
    assert every.states == (bytes([1] * 3 + [0] * (period - 3))) * 10
    alternating = compile_marker(run, OpticalSettings(pattern="alternation"))
    assert alternating.states == bytes([1, 0]) * (5 * period)
    assert not alternating.onsets
    assert run.model_dump_json() == snapshot


def test_actual_mapping(sample_project, sample_project_root):
    sample_project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    sample_project.settings.triggers.oddball_trigger_code = 78
    sample_project.settings.triggers.marker_mode = "every_image"
    sample_project.conditions[0].base_trigger_code = 17
    run = _run(sample_project, sample_project_root)
    plan = compile_marker(run, OpticalSettings(pattern="stimulus"))
    assert [o.code for o in plan.onsets] == [1, 17, 17, 17, 78, 17, 17, 17, 17, 78]
    assert not plan.warnings


def test_no_guessed_mappings_or_overlap(sample_project, sample_project_root):
    run = _run(sample_project, sample_project_root)
    run.trigger_events = [
        TriggerEvent(frame_index=40, code=9, label="oddball_onset"),
        TriggerEvent(frame_index=40, code=10, label="oddball_onset"),
    ]
    plan = compile_marker(run, OpticalSettings(pattern="oddball"))
    assert [(o.code, o.mapping) for o in plan.onsets] == [(None, "ambiguous"), (None, "absent")]
    assert len(plan.warnings) == 2
    with pytest.raises(ValueError, match="Condition-start"):
        compile_marker(run, OpticalSettings(pattern="oddball", include_condition_start=True))
    with pytest.raises(ValueError, match="pulse"):
        compile_marker(run, OpticalSettings(pattern="stimulus", pulse_frames=10))
    with pytest.raises(ValueError, match="pulse"):
        compile_marker(run, OpticalSettings(pattern="oddball", pulse_frames=11))
    with pytest.raises(ValueError, match="black"):
        OpticalSettings(black=45, white=45)
    with pytest.raises(ValueError, match="frame zero"):
        OpticalSettings(pattern="stimulus", inverted=True)
    run.stimulus_sequence[0].role = "oddball"
    run.trigger_events = [TriggerEvent(frame_index=0, code=80, label="oddball_onset")]
    plan = compile_marker(run, OpticalSettings(pattern="oddball"))
    assert (plan.onsets[0].code, plan.onsets[0].frame_index) == (80, 0)
    assert plan.states[0] == 1


@pytest.mark.parametrize("field", ["scene_stream", "attentional_blink", "detection"])
def test_reject_specialized_streams(sample_project, sample_project_root, field):
    run = _run(sample_project, sample_project_root).model_copy(update={field: object()})
    with pytest.raises(ValueError, match="ordinary FPVS"):
        compile_marker(run, OpticalSettings(pattern="alternation"))


@pytest.mark.parametrize("edge,xy", [
    ("left", (7, 500)), ("right", (1833, 500)), ("top", (920, 7)), ("bottom", (920, 993)),
])
def test_backing_pixels_and_clipping(edge, xy):
    window = SimpleNamespace(size=(960, 540), frameBufferSize=(1920, 1080))
    geometry = patch_geometry(window, OpticalSettings(edge=edge, offset_px=7))
    assert (geometry.x_px, geometry.y_px) == xy
    assert geometry.width_px == geometry.height_px == 80
    with pytest.raises(ValueError, match="clips"):
        patch_geometry(window, OpticalSettings(width_px=1921))


def test_occlusion_in_backing_pixels(sample_project, sample_project_root):
    run = _run(sample_project, sample_project_root)
    window = SimpleNamespace(size=(960, 540), frameBufferSize=(1920, 1080))
    geometry = patch_geometry(window, OpticalSettings())
    image = SimpleNamespace(size=(890, 200), pos=(0, 0))
    with pytest.raises(ValueError, match="covers an image"):
        optical_marker._check_occlusion(geometry, run, [image])
    run.fixation.peripheral = PeripheralFixation(layout="border")
    with pytest.raises(ValueError, match="covers a fixation"):
        optical_marker._check_occlusion(geometry, run, [])


class _GL:
    GL_VIEWPORT, GL_SCISSOR_BOX, GL_COLOR_CLEAR_VALUE = range(3)
    GL_COLOR_BUFFER_BIT, GL_SCISSOR_TEST = (3, 4)
    original_color = (0.5, 0.5, 0.5, 1.0)
    original_box = (0, 0, 1920, 1080)

    def __init__(self, events):
        self.events = events
        self.color = self.original_color
        self.box = self.original_box

    def glGetIntegerv(self, name, dest):
        dest[:] = self.box

    def glGetFloatv(self, name, dest):
        dest[:] = self.color

    def glIsEnabled(self, name):
        return True

    def glScissor(self, *args):
        self.box = args

    def glClearColor(self, *args):
        self.color = args

    def glClear(self, mask):
        assert mask == self.GL_COLOR_BUFFER_BIT
        self.events.append(("patch", (self.box, self.color)))


def _play(monkeypatch, run, root, settings):
    captured = {}
    engine = psychopy_engine.PsychoPyEngine()
    fake = _build_fake_psychopy(captured, flip_times=[])
    _patch_fake_psychopy(monkeypatch, engine, fake)
    events = captured["events"]
    gl = _GL(events)
    monkeypatch.setattr(optical_marker, "_load_psychopy_gl", lambda: gl)
    monkeypatch.setattr(_FakeStim, "draw", lambda self: events.append(("stimulus", None)))
    backend = _RecordingTriggerBackend()
    options = {"timing_warmup_frames": 4, "experiment_test_mode": True}
    actual = {}
    if settings:
        options.update(optical_marker=settings, optical_geometry=actual)
    try:
        result = engine.run_condition(run, root, runtime_options=options, trigger_backend=backend)
    finally:
        engine.close_session()
    assert gl.box == gl.original_box and gl.color == gl.original_color
    assert all(stim.clear_textures_count == 1 for stim in captured["image_stims"])
    callbacks = captured["window"].callback_names
    timing = result.model_dump_json(exclude={
        "started_at": True, "finished_at": True,
        "runtime_metadata": {"image_preparation": {"duration_s"}},
    })
    order = [name for name, _ in events if name != "patch"]
    captured["parity"] = (timing, callbacks, order, backend.records)
    captured["actual"] = actual
    return captured


@pytest.mark.parametrize("pattern", ["off", "oddball", "stimulus", "alternation"])
def test_only_patch_changes_under_ramps(monkeypatch, sample_project, sample_project_root, pattern):
    run = _run(sample_project, sample_project_root)
    run.pre_stream_fixation_frames = 5
    run.trigger_events.insert(0, TriggerEvent(frame_index=-5, code=44, label="fixation_lead_in"))
    settings = OpticalSettings(pattern=pattern, black=15, white=230)
    ordinary = _play(monkeypatch, run, sample_project_root, None)
    marked = _play(monkeypatch, run, sample_project_root, settings)
    assert ordinary["parity"] == marked["parity"]
    events = marked["events"]
    patches = [payload for name, payload in events if name == "patch"]
    assert not any(name == "patch" for name, _ in ordinary["events"])
    if pattern == "off":
        assert not patches and not marked["actual"]
        return
    assert marked["actual"][run.run_id].x_px == 1840
    assert all(events[i - 1][0] == "patch" for i, (name, _) in enumerate(events) if name == "flip")
    expected = [0] * 5 + list(compile_marker(run, settings).states) + [0]
    assert patches == [
        ((1840, 500, 80, 80), ((230 if level else 15) / 255,) * 3 + (1.0,))
        for level in expected
    ]


def test_cancelled_detector_check_skips_display_lookup(monkeypatch):
    set_module_platform(monkeypatch, optical_marker, "win32")
    cancel = Event()
    cancel.set()
    monkeypatch.setattr(windows_display, "query_windows_monitor_choices", lambda: pytest.fail())
    assert not preview_marker(OpticalSettings(), "auto", display_device_name="A", cancel=cancel)


@pytest.mark.parametrize("mode,expected", [
    ("auto", [0, 0, 1, 1, 0, 1, 0, 1, 0, 1]),
    ("black", [0] * 10),
    ("white", [1] * 10),
    ("slow", [0, 1] * 5),
])
def test_detector_setup(monkeypatch, mode, expected):
    set_module_platform(monkeypatch, optical_marker, "win32")
    monitor = windows_display.WindowsMonitor(
        "A", True, 1920, 1080, mode=windows_display.WindowsDisplayMode("A", 60, 1),
    )
    monkeypatch.setattr(windows_display, "query_windows_monitor_choices", lambda: (monitor,))
    captured = {}
    engine = psychopy_engine.PsychoPyEngine()
    fake = _build_fake_psychopy(captured, flip_times=[])
    _patch_fake_psychopy(monkeypatch, engine, fake)
    monkeypatch.setattr(psychopy_engine, "PsychoPyEngine", lambda: engine)
    monkeypatch.setattr(psychopy_engine, "confirm_windows_window_display", lambda *_: None)
    monkeypatch.setattr(psychopy_engine, "build_window_kwargs", lambda _: {})
    monkeypatch.setattr(optical_marker, "_load_psychopy_gl", lambda: _GL(captured["events"]))
    # Sample both the start and the last millisecond of every dwell.
    samples = [second + offset for second in range(10) for offset in (0, 0.999)]
    times = iter([0.0, *samples, 10.0])
    monkeypatch.setattr(optical_marker, "perf_counter", lambda: next(times))
    settings = OpticalSettings(black=13, white=240)
    assert preview_marker(settings, mode, display_device_name="A", cancel=Event())
    colors = [data[1][0] for name, data in captured["events"] if name == "patch"]
    assert colors == [(240 if bright else 13) / 255 for bright in expected for _ in range(2)]
    assert captured["window"].closed and not captured["window"].callback_names


@pytest.mark.parametrize("failure", ["invalid_size", "draw_error", "cancel"])
def test_patch_safety_on_error_and_abort(monkeypatch, sample_project, sample_project_root, failure):
    run = _run(sample_project, sample_project_root)
    run.pre_stream_fixation_frames = 0
    captured = {}
    engine = psychopy_engine.PsychoPyEngine()
    fake = _build_fake_psychopy(
        captured, flip_times=[], key_batches=[["escape"]] if failure == "cancel" else [],
    )
    _patch_fake_psychopy(monkeypatch, engine, fake)
    gl = _GL(captured["events"])
    if failure == "draw_error":
        def error(mask):
            raise RuntimeError("Cannot draw")
        monkeypatch.setattr(gl, "glClear", error)
    monkeypatch.setattr(optical_marker, "_load_psychopy_gl", lambda: gl)
    settings = OpticalSettings(
        pattern="alternation", width_px=3000 if failure == "invalid_size" else 80,
    )
    backend = _RecordingTriggerBackend()

    def play():
        return engine.run_condition(
            run, sample_project_root,
            runtime_options={
                "experiment_test_mode": True, "timing_warmup_frames": 1, "optical_marker": settings,
            },
            trigger_backend=backend,
        )

    try:
        if failure == "cancel":
            result = play()
            assert result.aborted and result.completed_frames == 1
            levels = [payload[1][0] for name, payload in captured["events"] if name == "patch"]
            assert levels == [0, 1, 0]
            assert len(backend.records) == 1
        else:
            with pytest.raises((ValueError, RuntimeError), match="clips|Cannot draw"):
                play()
            assert captured["window"].closed
            assert not backend.records
    finally:
        engine.close_session()
    assert gl.box == gl.original_box and gl.color == gl.original_color
    assert all(stim.clear_textures_count == 1 for stim in captured["image_stims"])


def test_windows_handoff_preserves_baseline_and_geometry(monkeypatch, rig):  # noqa: F811
    events = rig.captures["events"]
    monkeypatch.setattr(optical_marker, "_load_psychopy_gl", lambda: _GL(events))
    geometry = {}
    marker = OpticalSettings(pattern="alternation")
    options = {
        "experiment_test_mode": True, "timing_warmup_frames": 4,
        "optical_marker": marker, "optical_geometry": geometry,
    }
    try:
        rig.engine.open_session(runtime_options=options)
        result = rig.engine.run_condition(
            rig.run, rig.root, runtime_options=options, trigger_backend=rig.backend,
        )
    finally:
        rig.engine.close_session()
    assert geometry[rig.run.run_id].x_px == 1840
    states = list(compile_marker(rig.run, marker).states)
    levels = [payload[1][0] for name, payload in events if name == "patch"]
    assert levels == [0] * (6 + 4) + states + [0]
    assert len(result.frame_intervals) == len(states)
    assert len(rig.backend.records) == len(rig.run.trigger_events)
    assert len([name for name, _ in events if name == "flip"]) == len(levels)


@pytest.mark.parametrize("mode", ["test", "pilot", "mock_serial"])
def test_optical_bench_to_software_report(monkeypatch, sample_project, rig, mode, tmp_path):  # noqa: F811
    """Use the real presenter and exports with a memory-only transport."""
    from tests.unit.test_biosemi import DARK, RATE, write_fixture

    from fpvs_studio.runtime import launcher, timing_bench, triggers
    from fpvs_studio.tools.timing_analysis import analyze_timing

    class FakeSerial(_RecordingTriggerBackend):
        @property
        def emits_hardware_triggers(self):
            return True

    backend = FakeSerial()
    serial = mode == "mock_serial"

    def fake_backend(options):
        assert serial, "Test and Pilot must not even open the serial transport"
        return backend

    monkeypatch.setattr(triggers, "_build_serial_backend", fake_backend)
    set_module_platform(monkeypatch, launcher, "win32")
    set_module_platform(monkeypatch, timing_bench, "win32")
    monkeypatch.setattr(launcher, "preflight_session_plan", lambda *args, **kwargs: None)
    monkeypatch.setattr(optical_marker, "_load_psychopy_gl", lambda: _GL(rig.captures["events"]))
    sample_project.conditions[0].oddball_cycle_repeats_per_sequence = 2
    plan = compile_session_plan(
        sample_project, refresh_hz=60, project_root=rig.root, session_id="timing-bench",
    )
    settings = launcher.LaunchSettings(
        experiment_test_mode=mode == "test", pilot_mode=mode == "pilot",
        recording_backend="serial", serial_enabled=serial, recording_operator_confirmed=serial,
        verify_graphics_memory=False,
        timing_validation=OpticalSettings(pattern="oddball"),
    )
    assert launcher.resolve_recording_backend(settings.as_runtime_options()) == (
        "serial" if serial else "null"
    )
    before = {p: p.read_bytes() for p in rig.root.rglob("*") if p.is_file()}
    output = launcher.launch_timing_session(
        rig.root, plan, launch_settings=settings, engine_factory=lambda: rig.engine,
    )
    assert {p: p.read_bytes() for p in rig.root.rglob("*") if p.is_file()} == before
    assert not output.is_relative_to(rig.root)
    reports = output / "analysis"
    for name in ("events.csv", "intervals.csv", "report.html"):
        assert (reports / name).is_file()
    summary = json.loads((reports / "summary.json").read_text(encoding="utf-8"))
    run, = summary["runs"]
    assert run["evidence"] == "software-only"
    assert run["geometry"]["x_px"] == 1840
    assert run["software"]["valid_count"] == run["software"]["expected_count"] == 100
    assert run["pulse_count"] == 2

    if not serial:
        assert not backend.records
        with pytest.raises(ValueError, match="Test/Pilot"):
            analyze_timing(output, bdf=tmp_path / "unused.bdf")
        return

    spec = plan.ordered_entries()[0].run_spec
    assert [(r["frame_index"], r["code"]) for r in backend.records] == [
        (t.frame_index, t.code) for t in spec.trigger_events
    ]
    words = [DARK] * (RATE * 2)
    for t in spec.trigger_events:
        start = 100 + round(t.frame_index * RATE / 60)
        for i in range(start, start + 16):
            words[i] |= t.code
        if t.label == "oddball_onset":
            for i in range(start + 8, start + 8 + round(2 * RATE / 60)):
                words[i] &= ~DARK
    bdf = tmp_path / "fake.bdf"
    write_fixture(bdf, words)
    report = analyze_timing(output, bdf=bdf)
    payload = json.loads((report.parent / "summary.json").read_text(encoding="utf-8"))
    receiver = payload["runs"][0]["receiver"]
    assert receiver["code_sequence_match"]
    assert receiver["delay_ms"]["n"] == 2
    assert receiver["delay_ms"]["mean"] == 1000 * 8 / RATE
