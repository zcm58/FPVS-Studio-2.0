"""Execute launch continuation methods without constructing Qt objects."""

from __future__ import annotations

import ast
from pathlib import Path
from types import MethodType, SimpleNamespace
from unittest.mock import Mock

import pytest

from fpvs_studio.support.error_explanations import describe_error


def _bind_methods(instance, filename, owner, names, **namespace):
    source = Path(__file__).resolve().parents[2] / "src/fpvs_studio/gui" / filename
    parsed = ast.parse(source.read_text(encoding="utf-8"))
    cls = next(node for node in parsed.body if isinstance(node, ast.ClassDef)
               and node.name == owner)
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef)
               and node.name in names]
    assert {node.name for node in methods} == set(names)
    for method in methods:
        method.decorator_list = []
    module = ast.Module(body=[
        ast.ImportFrom(module="__future__", names=[ast.alias(name="annotations")], level=0),
        *methods,
    ], type_ignores=[])
    exec(compile(ast.fix_missing_locations(module), str(source), "exec"), namespace)
    for name in names:
        setattr(instance, name, MethodType(namespace[name], instance))


@pytest.mark.parametrize("cleanup_cycles", [0, 1, 2])
def test_application_exit_drains_active_workers_and_preserves_exit_status(cleanup_cycles):
    events = []
    worker_states = iter([True] * cleanup_cycles + [False])
    lifecycle = SimpleNamespace(request_shutdown=lambda: events.append("shutdown"))

    def run_events():
        events.append("exec")
        lifecycle.has_active_jobs = next(worker_states)
        return 23 if len(events) == 1 else 0

    lifecycle._app = SimpleNamespace(exec=run_events)
    _bind_methods(lifecycle, "update_lifecycle.py", "UpdateLifecycle", ["run_event_loop"])

    assert lifecycle.run_event_loop() == 23
    assert events == ["exec", *(["shutdown", "exec"] * cleanup_cycles)]


def test_automatic_condition_names_and_codes_survive_removal_and_custom_markers(
    tmp_path, sample_project,
):
    from fpvs_studio.gui.document_conditions import DocumentConditionMixin

    class Document(DocumentConditionMixin):
        def _replace_project(self, project):
            self._project = project

    document = Document()
    document._project_root = tmp_path
    document._project = sample_project
    original = sample_project.conditions[0]
    original.trigger_code = 2
    sample_project.settings.triggers.oddball_trigger_code = 1
    sample_project.settings.triggers.allow_nonstandard_oddball_trigger_code = True
    first = document.create_condition()
    second = document.create_condition()
    assert [item.trigger_code for item in document.ordered_conditions()] == [2, 3, 4]
    document.remove_condition(first)
    added = document.get_condition(document.create_condition())
    assert added.name == "Condition 4"
    assert added.trigger_code == 3
    copied = document.get_condition(document.duplicate_condition(second))
    assert copied.trigger_code == 5
    assert document.get_condition(original.condition_id).trigger_code == 2


@pytest.fixture
def wizard_steps():
    source = Path(__file__).resolve().parents[2] / "src/fpvs_studio/gui/setup_wizard_page.py"
    parsed = ast.parse(source.read_text(encoding="utf-8"))
    declaration = next(node for node in parsed.body if isinstance(node, ast.AnnAssign)
                       and isinstance(node.target, ast.Name) and node.target.id == "_WIZARD_STEPS")
    return ast.literal_eval(declaration.value)


def test_setup_routes_conditions_through_event_markers_before_display(wizard_steps):
    assert wizard_steps == (
        ("project", "Project"), ("demographics", "Demographics"),
        ("conditions", "Conditions"), ("event_markers", "Event Markers"),
        ("display", "Display"), ("image_size", "Image Size"),
        ("experiment", "Timing"), ("session", "Session"), ("fixation", "Fixation"),
        ("tutorial", "Tutorial"), ("review", "Review"),
    )


@pytest.mark.parametrize("alias,key", [
    ("experiment", "experiment"), ("timing", "experiment"), ("display", "display"),
    ("runtime", "display"), ("session", "session"), ("display_session", "display"),
    ("image_size", "image_size"), ("tutorial", "tutorial"),
])
def test_setup_shortcuts_open_the_matching_timing_or_display_step(wizard_steps, alias, key):
    wizard = SimpleNamespace(_active_step_index=0, _step_jump_enabled=False, refresh=Mock(),
                             flush_pending_edits=Mock(return_value=True))
    wizard._select_step = lambda selected: setattr(wizard, "_active_step_index", selected)
    _bind_methods(
        wizard, "setup_wizard_page.py", "SetupWizardPage", ["_step_index_for_key", "open_wizard"],
        _WIZARD_STEPS=wizard_steps,
    )
    wizard.open_wizard(step_key=alias)
    assert wizard_steps[wizard._active_step_index][0] == key
    wizard.flush_pending_edits.assert_called_once_with(
        defer_timing=key in {"display", "image_size", "session"},
    )


@pytest.mark.parametrize(
    "start_key,deferred", [("image_size", True), ("experiment", True), ("session", False)],
)
def test_next_keeps_timing_drafts_until_the_session_step(
    wizard_steps, start_key, deferred,
):
    start_index = [key for key, _ in wizard_steps].index(start_key)
    wizard = SimpleNamespace(
        _active_step_index=start_index, _completed_steps=set(), _next_navigation_busy=lambda: False,
        _editing_from_review=False,
        _document=SimpleNamespace(project=SimpleNamespace(settings=SimpleNamespace(
            display=SimpleNamespace(preferred_refresh_hz=60.0),
        ))),
        flush_pending_edits=Mock(return_value=True), _current_step_valid=lambda: True,
        refresh=Mock(),
    )
    wizard._select_step = lambda selected: setattr(wizard, "_active_step_index", selected)
    _bind_methods(
        wizard, "setup_wizard_page.py", "SetupWizardPage",
        ["_go_next", "_current_step_key", "_advance_to_next_step"], _WIZARD_STEPS=wizard_steps,
    )
    wizard._go_next()
    assert wizard._active_step_index == start_index + 1
    assert wizard._completed_steps == {start_index}
    wizard.flush_pending_edits.assert_called_once_with(defer_timing=deferred)



def test_persisted_order_mismatch_does_not_block_timing_count_feasibility(multi_condition_project):
    from fpvs_studio.core.models import SessionSettings
    from fpvs_studio.core.session_ordering import (
        active_saved_condition_order,
        validate_condition_presentation_counts,
    )

    project = multi_condition_project
    project.settings.session = SessionSettings.model_validate({
        **project.settings.session.model_dump(), "randomization_mode": "fixed",
        "session_seed": 1, "stimulus_seed": 2, "fixation_seed": 3,
        "saved_condition_order": [item.condition_id for item in project.conditions] * 2,
    })
    project.conditions.pop()
    before = project.model_dump_json()
    table = SimpleNamespace(_document=SimpleNamespace(project=project))
    _bind_methods(
        table, "condition_timing_table.py", "ConditionTimingTable", ["presentation_count_blocker"],
        active_saved_condition_order=active_saved_condition_order,
        validate_condition_presentation_counts=validate_condition_presentation_counts,
        describe_error=describe_error,
    )
    assert table.presentation_count_blocker()
    assert table.presentation_count_blocker(include_saved_order=False) == ""
    assert project.model_dump_json() == before



@pytest.mark.parametrize("state", [
    "valid", "staged_counts", "persisted_mismatch",
    "invalid_cycles", "invalid_counts", "inactive",
])
def test_saved_order_blocker_classifies_only_order_conflicts_without_mutation(
    multi_condition_project, state,
):
    from fpvs_studio.core.condition_timing import propose_condition_timing
    from fpvs_studio.core.models import SessionSettings
    from fpvs_studio.core.randomization import (
        effective_randomization_modes,
        supports_independent_randomization,
    )
    from fpvs_studio.core.session_ordering import (
        condition_presentation_counts,
        validate_saved_condition_order,
    )

    project = multi_condition_project
    project.settings.display.preferred_refresh_hz = 60.0
    project.settings.session = SessionSettings.model_validate({
        **project.settings.session.model_dump(), "randomization_mode": "fixed",
        "session_seed": 1, "stimulus_seed": 2, "fixation_seed": 3,
        "saved_condition_order": [item.condition_id for item in project.conditions] * 2,
    })
    first = project.conditions[0].condition_id
    cycles, counts = {}, {}
    if state == "staged_counts":
        counts[first] = 3
    elif state == "persisted_mismatch":
        project.conditions.pop()
    elif state == "invalid_cycles":
        cycles[first] = 0
        counts[first] = 3
    elif state == "invalid_counts":
        counts[first] = 8
    elif state == "inactive":
        project.settings.session.randomization_mode = "new"
        project.conditions.pop()
    before = project.model_dump_json()
    table = SimpleNamespace(
        _document=SimpleNamespace(project=project), _shared_dirty=False,
        shared_frequency_spin=SimpleNamespace(value=lambda: 6.0),
        _overrides={}, _cycles=cycles, _presentation_counts=counts,
    )
    _bind_methods(
        table, "condition_timing_table.py", "ConditionTimingTable", ["saved_order_blocker"],
        propose_condition_timing=propose_condition_timing,
        supports_independent_randomization=supports_independent_randomization,
        effective_randomization_modes=effective_randomization_modes,
        condition_presentation_counts=condition_presentation_counts,
        validate_saved_condition_order=validate_saved_condition_order,
    )
    message = table.saved_order_blocker()
    assert bool(message) == (state in {"staged_counts", "persisted_mismatch"})
    if message:
        assert "Edit condition order" in message
        assert "Session" in message
    assert project.model_dump_json() == before


def test_saved_order_validation_belongs_to_session_after_timing(wizard_steps):
    order_message = "Update the saved condition order in Session."
    table = SimpleNamespace(
        presentation_count_blocker=Mock(return_value=""),
        saved_order_blocker=Mock(return_value=order_message),
    )
    step_keys = [key for key, _ in wizard_steps]
    session_index = step_keys.index("session")
    wizard = SimpleNamespace(
        _active_step_index=session_index, condition_timing_table=table,
        runtime_settings_editor=SimpleNamespace(
            timing_is_compatible=lambda: True, timing_blocker=lambda: "",
        ),
    )
    _bind_methods(
        wizard, "setup_wizard_page.py", "SetupWizardPage",
        ["_step_valid", "_current_step_blocker"], _WIZARD_STEPS=wizard_steps,
    )
    assert wizard._step_valid(step_keys.index("experiment"))
    table.presentation_count_blocker.assert_called_once_with(include_saved_order=False)
    assert not wizard._step_valid(session_index)
    assert wizard._current_step_blocker() == order_message



@pytest.mark.parametrize("order_conflict,expected_key", [(True, "session"), (False, "experiment")])
def test_failed_timing_flush_routes_order_repair_to_its_single_session_entry(
    wizard_steps, order_conflict, expected_key,
):
    table = SimpleNamespace(
        apply_pending_edits=Mock(return_value=False),
        saved_order_blocker=Mock(return_value="Edit condition order" if order_conflict else ""),
    )
    step_keys = [key for key, _ in wizard_steps]
    wizard = SimpleNamespace(
        _active_step_index=step_keys.index("session"), _next_navigation_busy=lambda: False,
        event_markers_editor=SimpleNamespace(flush_pending_edits=lambda: True),
        tutorial_setup_step=SimpleNamespace(
            editor=SimpleNamespace(apply_pending_edits=lambda: True),
        ),
        condition_timing_table=table,
        session_structure_editor=SimpleNamespace(randomization_editor=SimpleNamespace(
            apply_pending_edits=lambda: True,
        )),
        _step_index_for_key=step_keys.index,
        refresh=Mock(),
    )
    _bind_methods(wizard, "setup_wizard_page.py", "SetupWizardPage", ["flush_pending_edits"])
    assert not wizard.flush_pending_edits()
    assert step_keys[wizard._active_step_index] == expected_key
    wizard.refresh.assert_called_once()


def test_display_check_worker_blocks_navigation_from_every_setup_step(wizard_steps):
    wizard = SimpleNamespace(
        _condition_image_task_active=lambda: False,
        runtime_settings_editor=SimpleNamespace(is_verifying_display=lambda: True),
    )
    _bind_methods(wizard, "setup_wizard_page.py", "SetupWizardPage", ["_next_navigation_busy"])
    for index in range(len(wizard_steps)):
        wizard._active_step_index = index
        assert wizard._next_navigation_busy()


@pytest.mark.parametrize("check_state", ["unchecked", "checked", "failed"])
@pytest.mark.parametrize("compatible", [True, False])
def test_optional_refresh_check_does_not_gate_timing_readiness(check_state, compatible):
    errors = [] if compatible else ["The selected base rate needs at least one display frame."]
    editor = SimpleNamespace(
        timing_report=lambda: SimpleNamespace(compatible=compatible, errors=errors),
        refresh_is_verified=lambda: check_state == "checked",
        _refresh_probe_task=None,
        _refresh_measurement_error="Measurement unavailable" if check_state == "failed" else None,
    )
    _bind_methods(
        editor, "runtime_settings_page.py", "DisplaySettingsEditor",
        ["timing_is_compatible", "timing_blocker"],
    )
    assert editor.timing_is_compatible() is compatible
    assert editor.timing_blocker() == ("" if compatible else errors[0])


def test_an_optional_refresh_check_in_progress_still_waits_for_worker_cleanup():
    editor = SimpleNamespace(
        timing_report=lambda: SimpleNamespace(compatible=True, errors=[]),
        _refresh_probe_task=object(),
    )
    _bind_methods(
        editor, "runtime_settings_page.py", "DisplaySettingsEditor", ["timing_blocker"],
    )
    assert editor.timing_blocker() == "Wait for display verification to finish"


@pytest.mark.parametrize("closed_at", ["before_completion", "before_dispatch", None])
@pytest.mark.parametrize("shutting_down", [False, True])
def test_deferred_seed_launch_does_not_resume_after_close_or_shutdown(
    closed_at, shutting_down,
):
    callbacks = []
    lifecycle = SimpleNamespace(is_shutting_down=False)
    window = SimpleNamespace(
        _session_seed_task=object(), _launch_after_session_seed_ready=True,
        isVisible=Mock(return_value=True), launch_session=Mock(),
    )
    _bind_methods(
        window, "main_window.py", "StudioMainWindow",
        ["_on_deferred_session_seed_finished", "_resume_deferred_launch"],
        QTimer=SimpleNamespace(singleShot=lambda _delay, callback: callbacks.append(callback)),
        update_lifecycle=lambda: lifecycle,
    )
    if closed_at == "before_completion":
        window.isVisible.return_value = False
    window._on_deferred_session_seed_finished()
    assert window._session_seed_task is None
    assert not window._launch_after_session_seed_ready
    if closed_at == "before_dispatch":
        window.isVisible.return_value = False
    lifecycle.is_shutting_down = shutting_down
    for callback in callbacks:
        callback()
    assert window.launch_session.call_count == int(closed_at is None and not shutting_down)


@pytest.mark.parametrize("session_number", [1, 2])
@pytest.mark.parametrize(
    "shutdown_at", ["before_completion", "during_finished", "during_dialog", None],
)
def test_participant_confirmation_does_not_continue_during_shutdown(session_number, shutdown_at):
    lifecycle = SimpleNamespace(is_shutting_down=shutdown_at == "before_completion")
    events = []
    dialogs = []

    def finished():
        events.append("finished")
        if shutdown_at == "during_finished":
            lifecycle.is_shutting_down = True

    def confirmation(*_args):
        dialogs.append("repeat")

        def execute():
            if shutdown_at == "during_dialog":
                lifecycle.is_shutting_down = True
            return 1

        return SimpleNamespace(exec=execute)

    check = SimpleNamespace(
        _session_number=session_number, _allow_repeated_sessions=True,
        _participant_number="0007", _parent_widget=object(),
        finished=SimpleNamespace(emit=finished),
        confirmed=SimpleNamespace(emit=lambda number: events.append(("confirmed", number))),
        deleteLater=Mock(),
    )
    _bind_methods(
        check, "run_page.py", "ParticipantSessionCheckTask", ["_on_finished"],
        isValid=lambda widget: widget is check,
        update_lifecycle=lambda: lifecycle,
        ParticipantSessionConfirmationDialog=confirmation,
        QDialog=SimpleNamespace(DialogCode=SimpleNamespace(Accepted=1)),
    )
    check._on_finished()
    continued = shutdown_at is None or (shutdown_at == "during_dialog" and session_number == 1)
    assert events == (["finished", ("confirmed", session_number)] if continued
                      else ["finished"])
    assert dialogs == (["repeat"] if session_number > 1
                       and shutdown_at != "before_completion" else [])
    check.deleteLater.assert_called_once()


@pytest.mark.parametrize("shutting_down", [False, True])
def test_launch_cleanup_does_not_start_recovery_worker_during_shutdown(shutting_down):
    task_factory = Mock()
    controller = SimpleNamespace(
        _active=True, _window=SimpleNamespace(isVisible=lambda: True),
        _is_busy=lambda: False, _task=None, _ack_task=None, _project_root=Path("project"),
        _loaded=Mock(), _failed=Mock(), _finished=Mock(),
    )
    _bind_methods(
        controller, "condition_recovery_dialog.py", "ConditionRecoveryController",
        ["_available", "check"], BackgroundTask=task_factory,
        update_lifecycle=lambda: SimpleNamespace(is_shutting_down=shutting_down),
    )
    controller.check(automatic=True)
    assert task_factory.call_count == int(not shutting_down)
    if not shutting_down:
        task_factory.return_value.start.assert_called_once()


def test_final_companion_check_cannot_switch_to_another_ready_recording_mid_probe():
    gate = SimpleNamespace(settings=(True, "127.0.0.1", "00" * 16), visit="visit",
                           family="brainvision", result=(True, "participant-01.vhdr"))

    def probe(*_):
        # Simulate the GUI poll updating while the launch worker waits for its reply.
        gate.result = (True, "participant-02.vhdr")
        return gate.result

    _bind_methods(gate, "companion_gate.py", "CompanionGate", ["verify_launch"], probe=probe)
    with pytest.raises(ValueError, match="recording selection changed"):
        gate.verify_launch()


def test_final_launch_check_blocks_after_shared_folder_disconnect(tmp_path):
    from fpvs_studio.recording_companion import probe

    gate = SimpleNamespace(settings=(True, str(tmp_path / "disconnected"), "00" * 16),
                           visit="11" * 16, family="biosemi", result=(True, "session.bdf"))
    _bind_methods(gate, "companion_gate.py", "CompanionGate", ["verify_launch"], probe=probe)
    with pytest.raises(ValueError, match="No fresh reply"):
        gate.verify_launch()


@pytest.mark.parametrize("request_time, enabled", [(9.0, True), (5.0, False)])
def test_launch_control_refresh_after_cached_recording_check_expires(request_time, enabled):
    now = 10.0
    gate = SimpleNamespace(result=(True, "visit.bdf"), until=8.0, request_started=request_time,
                           settings=(True, "127.0.0.1", "00" * 16), family="biosemi",
                           visit="visit", pending=Mock(), changed=Mock(),
                           playing=False, timer=Mock())
    gate.pending.done.return_value = True
    gate.pending.result.return_value = gate.result
    _bind_methods(gate, "companion_gate.py", "CompanionGate", ["poll", "blocker"],
                  monotonic=lambda: now, _pool=Mock(), probe=Mock())
    # A page refresh observes the expired result just before the completed poll is collected.
    launch_button = Mock()
    gate.changed.emit.side_effect = lambda: launch_button.setEnabled(not gate.blocker())
    launch_button.setEnabled(not gate.blocker())
    launch_button.setEnabled.assert_called_with(False)
    gate.poll()
    launch_button.setEnabled.assert_called_with(enabled)
