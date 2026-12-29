"""PySide6 GUI workflow tests for the Phase 5 authoring application."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import Qt, QThread, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
)
from tests.gui.helpers import (
    _assert_visible_children_within_parent,
    _ImmediateProgressTask,
    _open_created_project,
    _prepare_compile_ready_project,
    _write_image_directory,
)

from fpvs_studio.core.enums import RunMode, StimulusVariant
from fpvs_studio.core.execution import RunExecutionSummary, SessionExecutionSummary
from fpvs_studio.core.paths import filesystem_path, stimulus_manifest_path
from fpvs_studio.gui import assets_pages, workers
from fpvs_studio.gui.assets_pages import AssetsPage
from fpvs_studio.gui.components import apply_studio_theme
from fpvs_studio.gui.controller import StudioController
from fpvs_studio.gui.main_window import ParticipantNumberDialog
from fpvs_studio.gui.participant_launch import LaunchTaskResult
from fpvs_studio.runtime import launcher as runtime_launcher
from fpvs_studio.runtime.export_modes import EXPORT_MODE_COMPACT


@pytest.fixture(autouse=True)
def _finish_synthetic_visit(qtbot):
    """Allow multiple launches within a case, then join before disposing the test window."""
    yield
    if workers._persistent_thread is not None:
        workers._persistent_thread.quit()
        qtbot.waitUntil(lambda: workers._persistent_thread is None, timeout=10000)


def _stub_runtime_session_execution(monkeypatch, execute_session) -> None:
    """Keep shared runtime preflight ordering without reserving or presenting a visit."""

    monkeypatch.setattr(
        runtime_launcher, "create_engine", lambda engine_name: {"engine_name": engine_name},
    )
    monkeypatch.setattr(
        runtime_launcher, "reserve_participant_session",
        lambda _root, _participant, *, session_id, **_kwargs: SimpleNamespace(
            output_label=session_id, participant_session_number=1,
        ),
    )
    monkeypatch.setattr(
        runtime_launcher, "RuntimeWorker",
        lambda _engine: SimpleNamespace(execute_session=execute_session),
    )


def _select_assets_source(page, condition_id, role):
    table = page.assets_table
    row = next(
        index for index in range(table.rowCount())
        if table.item(index, 2).data(Qt.ItemDataRole.UserRole) == (condition_id, role)
    )
    table.selectRow(row)
    return row


def _hold_assets_intake(monkeypatch):
    intake = SimpleNamespace(entered=Event(), release=Event(), threads=[], prepared_roots=[])
    original = assets_pages.import_fresh_stimulus_source_directory

    def paused_intake(**kwargs):
        intake.threads.append(QThread.currentThread())
        intake.entered.set()
        assert intake.release.wait(10), "Assets intake was not released"
        result = original(**kwargs)
        intake.prepared_roots.append(kwargs["project_root"])
        return result

    monkeypatch.setattr(assets_pages, "import_fresh_stimulus_source_directory", paused_intake)
    return intake


def test_assets_preprocessing_import_and_materialize_updates_status(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Assets Project")
    condition_id = document.create_condition()

    base_dir = _write_image_directory(tmp_path / "asset-base")
    oddball_dir = _write_image_directory(tmp_path / "asset-oddball")
    selection = iter([str(base_dir), str(oddball_dir)])
    monkeypatch.setattr(
        "fpvs_studio.gui.assets_pages.QFileDialog.getExistingDirectory",
        lambda *args, **kwargs: next(selection),
    )

    page = window.assets_page
    page.refresh()
    for role in ("base", "oddball"):
        previous = document.get_condition_stimulus_set(condition_id, role)
        row = _select_assets_source(page, condition_id, role)
        page.import_source_button.click()
        qtbot.waitUntil(lambda: not page.is_importing(), timeout=10000)
        imported = document.get_condition_stimulus_set(condition_id, role)
        assert imported.set_id != previous.set_id
        assert imported.name == previous.name
        page.refresh()
        assert page.assets_table.item(row, 2).text() == imported.source_dir
    page.materialize_button.click()

    qtbot.waitUntil(
        lambda: page.materialize_button.isEnabled() and StimulusVariant.GRAYSCALE
        in document.project.stimulus_sets[0].available_variants,
        timeout=10000,
    )
    assert document.manifest is not None
    status = page.assets_status_text.toPlainText()
    assert "Catalog:" in status
    assert "Enabled variants:" not in status


@pytest.mark.parametrize("size", [(960, 640), (1120, 720)])
def test_assets_tools_fit_and_keep_full_source_path(
    qtbot, controller, tmp_path, monkeypatch, size,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Stimuli Manager")
    page = AssetsPage(document)
    qtbot.addWidget(page)
    apply_studio_theme(page)
    page.resize(*size)
    page.show()
    QApplication.processEvents()
    # Native Windows can constrain the initial show to the available desktop.
    page.resize(*size)
    QApplication.processEvents()
    assert "Add a condition in Setup" in page.assets_status_text.toPlainText()
    assert not page.import_source_button.isEnabled()

    source_parent = tmp_path / "long-experiment-stimulus-source-folder"
    _prepare_compile_ready_project(window, source_parent)
    with monkeypatch.context() as missing_sources:
        missing_sources.setattr(document, "condition_rows", lambda: [])
        page.refresh()
        assert page.assets_status_text.toPlainText() == (
            "Add stimulus sources in Setup → Conditions."
        )
    condition = document.ordered_conditions()[0]
    page.refresh()
    row = _select_assets_source(page, condition.condition_id, "base")
    QApplication.processEvents()

    def assert_assets_layout():
        assert page.size().toTuple() == size
        assert not page.shell.page_container.scroll_area.verticalScrollBar().isVisible()
        _assert_visible_children_within_parent(page)
        for button in (page.import_source_button, page.refresh_button, page.materialize_button):
            assert button.width() >= button.fontMetrics().horizontalAdvance(button.text())

    source_cell = page.assets_table.item(row, 2)
    previous = document.get_condition_stimulus_set(condition.condition_id, "base")
    assert source_cell.text() == previous.source_dir
    assert source_cell.toolTip() == previous.source_dir
    assert page.import_source_button.isEnabled()
    assert page.assets_table.accessibleName() == "Stimulus sources"
    assert_assets_layout()

    replacement = _write_image_directory(source_parent / "updated-source", count=4)
    picked = []

    def pick_replacement(*_args, **_kwargs):
        picked.append(replacement)
        return str(replacement)

    monkeypatch.setattr(assets_pages.QFileDialog, "getExistingDirectory", pick_replacement)
    intake = _hold_assets_intake(monkeypatch)
    apply_threads = []
    refreshes_during_apply = []
    refresh_count = 0
    original_apply = document.apply_designer_source
    original_refresh = page.refresh

    def count_refresh():
        nonlocal refresh_count
        refresh_count += 1
        return original_refresh()

    def apply_source(*args, **kwargs):
        apply_threads.append(QThread.currentThread())
        before_apply = refresh_count
        result = original_apply(*args, **kwargs)
        refreshes_during_apply.append(refresh_count - before_apply)
        return result

    monkeypatch.setattr(page, "refresh", count_refresh)
    monkeypatch.setattr(document, "apply_designer_source", apply_source)
    try:
        page.import_source_button.click()
        qtbot.waitUntil(intake.entered.is_set, timeout=5000)
        ticks = []
        QTimer.singleShot(0, lambda: ticks.append(True))
        qtbot.waitUntil(lambda: bool(ticks), timeout=5000)
        assert intake.threads[0] != QApplication.instance().thread()
        assert page.is_importing()
        for control in (page.import_source_button, page.refresh_button, page.materialize_button,
                        page._variant_checkboxes[StimulusVariant.GRAYSCALE]):
            assert not control.isEnabled()
        assert page.assets_table.isEnabled()
        page._import_selected_source()
        assert picked == [replacement]
        assert document.get_condition_stimulus_set(condition.condition_id, "base") == previous
        assert_assets_layout()
    finally:
        intake.release.set()
        qtbot.waitUntil(lambda: not page.is_importing(), timeout=10000)

    current = document.get_condition_stimulus_set(condition.condition_id, "base")
    assert apply_threads == [QApplication.instance().thread()]
    assert refreshes_during_apply == [1]
    before_notification = refresh_count
    document.manifest_changed.emit()
    assert refresh_count == before_notification + 1
    assert current.set_id != previous.set_id
    assert current.name == previous.name and current.image_count == 4
    assert page._selected_binding() == (condition.condition_id, "base")
    assert page.assets_table.item(row, 2).toolTip() == current.source_dir
    assert page.import_source_button.isEnabled()
    imported_folder = document.project_root / current.source_dir
    assert {path.name: path.read_bytes() for path in imported_folder.iterdir()} == {
        path.name: path.read_bytes() for path in replacement.iterdir()
    }
    assert_assets_layout()


def test_assets_import_allows_mixed_resolution_for_later_normalization(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Invalid Assets Project")
    condition_id = document.create_condition()

    invalid_dir = tmp_path / "invalid-assets"
    _write_image_directory(invalid_dir, size=(96, 96))
    Image.new("RGB", (128, 96), color=(255, 0, 0)).save(invalid_dir / "mismatch.png")

    messages: list[str] = []
    monkeypatch.setattr(
        "fpvs_studio.gui.assets_pages.QFileDialog.getExistingDirectory",
        lambda *args, **kwargs: str(invalid_dir),
    )

    def _capture_exec(dialog: QMessageBox) -> int:
        messages.append(dialog.text())
        return int(QMessageBox.StandardButton.Ok)

    monkeypatch.setattr("fpvs_studio.gui.window_helpers.QMessageBox.exec", _capture_exec)

    page = window.assets_page
    page.refresh()
    _select_assets_source(page, condition_id, "base")
    page.import_source_button.click()
    qtbot.waitUntil(lambda: not page.is_importing(), timeout=10000)

    imported_set = document.get_condition_stimulus_set(condition_id, "base")
    assert messages == []
    assert imported_set.image_count == 4
    assert imported_set.resolution is None


@pytest.mark.parametrize("cancel", [True, False], ids=["picker-cancelled", "import-failed"])
def test_assets_import_preserves_current_source_on_cancel_or_failure(
    qtbot, controller, tmp_path, monkeypatch, cancel,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Assets retry")
    _prepare_compile_ready_project(window, tmp_path / "originals")
    condition_id = document.ordered_conditions()[0].condition_id
    original_source = document.get_condition_stimulus_set(condition_id, "base")
    manifest_path = stimulus_manifest_path(document.project_root)
    original_manifest = manifest_path.read_bytes()
    page = window.assets_page
    page.refresh()
    _select_assets_source(page, condition_id, "base")
    invalid_source = tmp_path / "selected-folder"
    invalid_source.mkdir()
    imports, messages = [], []

    def fail_copy(**kwargs):
        imports.append(kwargs["source_dir"])
        raise PermissionError("The selected source could not be read.")

    monkeypatch.setattr(assets_pages.QFileDialog, "getExistingDirectory",
                        lambda *_args: "" if cancel else str(invalid_source))
    monkeypatch.setattr(assets_pages, "import_fresh_stimulus_source_directory", fail_copy)
    monkeypatch.setattr(assets_pages, "_show_error_dialog",
                        lambda _page, title, error: messages.append((title, str(error))))

    page.import_source_button.click()
    qtbot.waitUntil(lambda: not page.is_importing(), timeout=10000)

    assert imports == ([] if cancel else [invalid_source])
    assert messages == ([] if cancel else [
        ("Stimulus Import Error", "The selected source could not be read."),
    ])
    assert document.get_condition_stimulus_set(condition_id, "base") == original_source
    assert manifest_path.read_bytes() == original_manifest
    assert page.import_source_button.isEnabled()


@pytest.mark.parametrize("change", ["source", "resolved-root"])
def test_assets_import_blocks_project_handoff_and_rejects_stale_results(
    qtbot, controller, tmp_path, monkeypatch, change,
) -> None:
    document, window = _open_created_project(controller, qtbot, tmp_path, "Assets handoff")
    condition_id = document.create_condition()
    page = window.assets_page
    page.refresh()
    _select_assets_source(page, condition_id, "base")
    proposed = _write_image_directory(tmp_path / "proposed")
    initial_root = document.project_root
    redirected = tmp_path / "redirected"
    redirected.mkdir()
    physical_targets = [initial_root]
    guarded = []

    def record_busy_notice(_parent, title, _message):
        guarded.append(title)
        return QMessageBox.StandardButton.Ok

    def resolve_simulated_alias(path):
        return filesystem_path(physical_targets[0] if path == initial_root else path)

    if change == "resolved-root":
        monkeypatch.setattr(assets_pages, "filesystem_path", resolve_simulated_alias)
    monkeypatch.setattr(QMessageBox, "information", record_busy_notice)
    monkeypatch.setattr(assets_pages.QFileDialog, "getExistingDirectory", lambda *_: str(proposed))
    intake = _hold_assets_intake(monkeypatch)

    try:
        page.import_source_button.click()
        qtbot.waitUntil(intake.entered.is_set, timeout=5000)
        assert not window.flush_pending_edits()
        assert not window.prepare_project_handoff()
        assert not window.close()
        assert guarded == ["Images are still loading"] * 2
        assert controller.main_window is window and window.isVisible()

        if change == "source":
            rebound = _write_image_directory(tmp_path / "rebound", count=1)
            document.import_condition_stimulus_folder(condition_id, role="base", source_dir=rebound)
        else:
            physical_targets[0] = redirected
        current = document.get_condition_stimulus_set(condition_id, "base")
        manifest_path = stimulus_manifest_path(initial_root)
        current_manifest = manifest_path.read_bytes()
    finally:
        intake.release.set()
        qtbot.waitUntil(lambda: not page.is_importing(), timeout=10000)

    assert intake.prepared_roots == [filesystem_path(initial_root).resolve()]
    assert document.get_condition_stimulus_set(condition_id, "base") == current
    assert manifest_path.read_bytes() == current_manifest
    assert list(redirected.iterdir()) == []
    assert page.import_source_button.isEnabled()


def test_image_review_and_launch_progress_stay_in_the_researcher_window(
    qtbot, controller: StudioController, tmp_path: Path,
) -> None:
    from fpvs_studio.engines.psychopy_preload import PreparationProgress
    from fpvs_studio.gui.workers import ProgressTask

    document, window = _open_created_project(controller, qtbot, tmp_path, "Image preparation")
    _prepare_compile_ready_project(window, tmp_path / "images")
    guide = window.setup_wizard_page
    lines = next(rows for key, _, rows in guide._review_checklist_sections() if key == "image_size")
    assert any("Source" in row and "→" in row and "Enlarged" in row for row in lines)
    ready = Event()
    release = Event()

    def report():
        document.image_preparation_progress.emit(2, 3, PreparationProgress("r", "images", 4, 7))
        ready.wait(10)
        document.image_preparation_progress.emit(2, 3, PreparationProgress("r", "images", 7, 7))
        document.image_preparation_progress.emit(2, 3, PreparationProgress("r", "checks", 7, 7))
        document.image_preparation_progress.emit(
            2, 3, PreparationProgress("r", "presentation", 7, 7),
        )
        release.wait(10)

    task = ProgressTask(
        parent_widget=window, label="Launching experiment", callback=report, persistent_thread=True,
        image_progress=document.image_preparation_progress,
    )
    task.start()
    dialog, bar = task._dialog, task._bar
    closed = Event()
    dialog.destroyed.connect(closed.set)
    try:
        qtbot.waitUntil(lambda: bar.value() == 4)
        assert bar.maximum() == 7 and bar.isVisible()
        assert "Condition 2 of 3" in dialog.labelText() and "4 of 7" in dialog.labelText()
        ready.set()
        qtbot.waitUntil(lambda: dialog.labelText() == "Presentation in progress")
        assert dialog.isVisible() and not bar.isVisible()
    finally:
        with qtbot.waitSignal(task.finished, timeout=5000):
            ready.set()
            release.set()
    qtbot.waitUntil(closed.is_set)


def test_launch_collects_participant_prompt_before_backend_preflight(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    controller.save_recording_companion(False, "", "")
    _, window = _open_created_project(controller, qtbot, tmp_path, "Preflight Project")
    _prepare_compile_ready_project(window, tmp_path / "preflight")

    captures: dict[str, object] = {}
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.information",
        lambda *args, **kwargs: QMessageBox.StandardButton.Ok,
    )
    phase_trace: list[str] = []

    def _fake_prompt() -> str:
        phase_trace.append("prompt")
        return "00042"

    def _fake_launch(
        project_root, session_plan, _output_dir, *, participant_number, **_kwargs,
    ):
        phase_trace.append("launch")
        return SessionExecutionSummary(
            project_id=session_plan.project_id,
            session_id=session_plan.session_id,
            engine_name="stub",
            run_mode=RunMode.SESSION,
            participant_number=participant_number,
            random_seed=session_plan.random_seed,
            started_at=datetime(2026, 3, 8, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(2026, 3, 8, 10, 1, tzinfo=timezone.utc),
            total_condition_count=session_plan.total_runs,
            completed_condition_count=session_plan.total_runs,
            output_dir=f"runs/{session_plan.session_id}",
        )

    def _capture_preflight(project_root, session_plan, *, engine, **_kwargs):
        phase_trace.append("preflight")
        captures.update(
            {
                "project_root": project_root,
                "session_id": session_plan.session_id,
                "engine": engine,
            }
        )

    monkeypatch.setattr(runtime_launcher, "preflight_session_plan", _capture_preflight)
    monkeypatch.setattr(window.run_page, "_prompt_participant_number", _fake_prompt)
    _stub_runtime_session_execution(monkeypatch, _fake_launch)
    monkeypatch.setattr("fpvs_studio.gui.run_page.ProgressTask", _ImmediateProgressTask)

    window.run_page.launch_session()

    qtbot.waitUntil(lambda: "launch" in phase_trace)
    assert captures["project_root"] == window.document.project_root
    if sys.platform == "win32":
        from fpvs_studio.engines.participant_engine import ParticipantEngine

        assert isinstance(captures["engine"], ParticipantEngine)
        assert captures["engine"].engine_id == "psychopy"
    else:
        assert captures["engine"] == {"engine_name": "psychopy"}
    assert phase_trace == ["prompt", "preflight", "launch"]
    assert "runtime launch completed" in window.run_page.summary_text.toPlainText().lower()


def test_launch_action_wires_runtime_launcher_with_backend_launch_settings(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    controller.save_recording_companion(False, "", "")
    _, window = _open_created_project(controller, qtbot, tmp_path, "Launch Project")
    _prepare_compile_ready_project(window, tmp_path / "launch")
    reported = []
    window.document.image_preparation_progress.connect(
        lambda index, total, event: reported.append((index, total, event.prepared)),
    )

    captures: dict[str, object] = {}
    participant_number = "00042"
    prompt_calls = 0
    progress_events: list[str] = []
    progress_dialogs: list[object] = []
    opened_paths: list[str] = []

    class _FakeProgressDialog:
        def __init__(self, label, cancel_text, minimum, maximum, parent) -> None:
            self.label = label
            self.cancel_text = cancel_text
            self.minimum = minimum
            self.maximum = maximum
            self.parent = parent
            self.window_title = ""
            self.cancel_button = object()
            self.window_modality = None
            self.minimum_duration = None
            self.shown = False
            self.closed = False
            progress_events.append("created")
            progress_dialogs.append(self)

        def setWindowTitle(self, title) -> None:  # noqa: N802
            self.window_title = title

        def setCancelButton(self, button) -> None:  # noqa: N802
            self.cancel_button = button

        def setWindowModality(self, modality) -> None:  # noqa: N802
            self.window_modality = modality

        def setMinimumDuration(self, duration_ms) -> None:  # noqa: N802
            self.minimum_duration = duration_ms

        def show(self) -> None:
            self.shown = True
            progress_events.append("shown")

        def close(self) -> None:
            self.closed = True
            progress_events.append("closed")

    def _fake_launch(
        project_root, session_plan, participant_number, launch_settings,
        participant_session_number=None, engine_factory=None,
    ):
        assert progress_events == ["created", "shown", "closed", "created", "shown"]
        if sys.platform == "win32":
            from fpvs_studio.engines.psychopy_preload import PreparationProgress

            engine = engine_factory()
            entry = session_plan.ordered_entries()[0]
            engine.preparation_progress(PreparationProgress(entry.run_spec.run_id, "images", 1, 2))
        captures["project_root"] = project_root
        captures["session_plan"] = session_plan
        captures["participant_number"] = participant_number
        captures["launch_settings"] = launch_settings
        return SessionExecutionSummary(
            project_id=session_plan.project_id,
            session_id=session_plan.session_id,
            engine_name="stub",
            run_mode=RunMode.SESSION,
            participant_number=participant_number,
            random_seed=session_plan.random_seed,
            started_at=datetime(2026, 3, 8, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(2026, 3, 8, 10, 1, tzinfo=timezone.utc),
            total_condition_count=session_plan.total_runs,
            completed_condition_count=session_plan.total_runs,
            output_dir=f"runs/{session_plan.session_id}",
        )

    def _fake_prompt() -> str:
        nonlocal prompt_calls
        prompt_calls += 1
        return participant_number

    monkeypatch.setattr(
        window.document,
        "prepare_session_launch",
        lambda refresh_hz, engine_name="psychopy": window.document.compile_session(
            refresh_hz=refresh_hz
        ),
    )
    monkeypatch.setattr(window.run_page, "_prompt_participant_number", _fake_prompt)
    monkeypatch.setattr("fpvs_studio.gui.document.launch_session", _fake_launch)
    monkeypatch.setattr("fpvs_studio.gui.main_window.QProgressDialog", _FakeProgressDialog)
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.information",
        lambda *args, **kwargs: QMessageBox.StandardButton.Ok,
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.folder_actions.open_folder",
        lambda path: opened_paths.append(str(path)) or True,
    )

    assert not hasattr(window.run_page, "serial_port_edit")
    assert not hasattr(window.run_page, "display_index_edit")
    assert not hasattr(window.run_page, "serial_baudrate_spin")
    assert not hasattr(window.run_page, "fullscreen_checkbox")
    window.document.update_trigger_settings(serial_port="COM3", baudrate=57600)
    window.document.set_session_export_mode(EXPORT_MODE_COMPACT)

    window.run_page.launch_session()

    qtbot.waitUntil(lambda: "launch_settings" in captures)
    launch_settings = captures["launch_settings"]
    if sys.platform == "win32":
        qtbot.waitUntil(lambda: bool(reported))
        assert reported == [(1, captures["session_plan"].total_runs, 1)]
    assert len(progress_dialogs) == 2
    assert progress_dialogs[0].label == "Checking participant sessions: Please wait"
    assert progress_dialogs[0].closed
    progress_dialog = progress_dialogs[1]
    qtbot.waitUntil(lambda: progress_dialog.closed)
    assert prompt_calls == 1
    assert captures["participant_number"] == participant_number
    assert captures["project_root"] == window.document.project_root
    assert progress_dialog.label == "Launching experiment: Please wait"
    assert progress_dialog.window_title == "FPVS Studio"
    assert progress_dialog.minimum == 0
    assert progress_dialog.maximum == 0
    assert progress_dialog.cancel_button is None
    assert progress_dialog.window_modality == Qt.WindowModality.WindowModal
    assert progress_dialog.minimum_duration == 0
    assert progress_dialog.shown is True
    assert progress_dialog.closed is True
    assert progress_events == [
        "created", "shown", "closed", "created", "shown", "closed",
    ]
    assert launch_settings.serial_port == "COM3"
    assert launch_settings.serial_enabled is True
    assert launch_settings.serial_baudrate == 57600
    assert launch_settings.serial_pulse_width_ms == 10
    assert launch_settings.serial_reset_code is None
    assert launch_settings.serial_reset_delay_ms == 5
    assert launch_settings.display_index is None
    assert not hasattr(launch_settings, "test_mode")
    assert launch_settings.fullscreen is True
    assert launch_settings.strict_timing is True
    assert launch_settings.strict_timing_warmup is True
    assert launch_settings.verify_graphics_memory is True
    assert launch_settings.timing_miss_threshold_multiplier == 1.5
    assert launch_settings.timing_warmup_frames == 36
    assert launch_settings.completion_screen_seconds == 0.5
    assert launch_settings.export_mode == EXPORT_MODE_COMPACT
    assert (
        f"participant number: {participant_number}"
        in window.run_page.summary_text.toPlainText().lower()
    )
    assert "runtime launch completed" in window.run_page.summary_text.toPlainText().lower()
    open_folder_button = window.run_page.findChild(QPushButton, "run_open_folder_button")
    copy_folder_button = window.run_page.findChild(QPushButton, "run_copy_folder_button")
    expected_output_dir = f"runs/{captures['session_plan'].session_id}"
    assert open_folder_button is not None
    assert copy_folder_button is not None
    assert not open_folder_button.isHidden()
    assert not copy_folder_button.isHidden()
    qtbot.mouseClick(copy_folder_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(open_folder_button, Qt.MouseButton.LeftButton)
    assert QApplication.clipboard().text() == expected_output_dir
    assert opened_paths == [expected_output_dir]


def test_launch_after_preview_recompiles_and_preflights_once_per_click(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    controller.save_recording_companion(False, "", "")
    _, window = _open_created_project(controller, qtbot, tmp_path, "Preview Then Launch Project")
    _prepare_compile_ready_project(window, tmp_path / "preview-then-launch")

    window.run_page.compile_session()
    assert "Session ID:" in window.run_page.summary_text.toPlainText()

    original_compile = window.document.compile_session
    compile_calls: list[float] = []
    preflight_session_ids: list[str] = []
    launched_session_ids: list[str] = []

    def _capture_compile(*, refresh_hz, condition_ids=None, resolved_seeds=None):
        compile_calls.append(refresh_hz)
        assert condition_ids is None
        return original_compile(
            refresh_hz=refresh_hz, condition_ids=condition_ids, resolved_seeds=resolved_seeds,
        )

    def _capture_preflight_compiled(_project_root, session_plan, **_kwargs):
        preflight_session_ids.append(session_plan.session_id)

    def _capture_launch(
        project_root, session_plan, _output_dir, *, participant_number, **_kwargs,
    ):
        launched_session_ids.append(session_plan.session_id)
        return SessionExecutionSummary(
            project_id=session_plan.project_id,
            session_id=session_plan.session_id,
            engine_name="stub",
            run_mode=RunMode.SESSION,
            participant_number=participant_number,
            random_seed=session_plan.random_seed,
            started_at=datetime(2026, 3, 8, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(2026, 3, 8, 10, 1, tzinfo=timezone.utc),
            total_condition_count=session_plan.total_runs,
            completed_condition_count=session_plan.total_runs,
            output_dir=f"runs/{session_plan.session_id}",
        )

    monkeypatch.setattr(window.document, "compile_session", _capture_compile)
    monkeypatch.setattr(
        runtime_launcher, "preflight_session_plan", _capture_preflight_compiled,
    )
    monkeypatch.setattr(window.run_page, "_prompt_participant_number", lambda: "00052")
    _stub_runtime_session_execution(monkeypatch, _capture_launch)
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.information",
        lambda *args, **kwargs: QMessageBox.StandardButton.Ok,
    )

    with qtbot.waitSignal(window.run_page.launch_finished):
        window.run_page.launch_session()
    assert len(compile_calls) == 1
    assert len(preflight_session_ids) == 1
    assert launched_session_ids == preflight_session_ids
    assert "runtime launch completed" in window.run_page.summary_text.toPlainText().lower()


def test_launch_reports_unfinished_task_after_completed_playback(
    controller, qtbot, tmp_path, monkeypatch,
):
    document, window = _open_created_project(controller, qtbot, tmp_path)
    _prepare_compile_ready_project(window, tmp_path / "post-abort")
    plan = document.compile_session(refresh_hz=60)
    entry = plan.ordered_entries()[0]
    run = RunExecutionSummary(
        project_id=plan.project_id, run_id=entry.run_id, engine_name="stub",
        condition_id=entry.condition_id, condition_name=entry.condition_name,
        run_mode=RunMode.SESSION, task_flow_completed=False, task_flow_aborted=True,
        task_abort_stage="post_condition",
        task_abort_reason="Task 'Ready' was aborted during step 'press_space'.",
    )
    summary = SessionExecutionSummary(
        project_id=plan.project_id, session_id=plan.session_id, engine_name="stub",
        run_mode=RunMode.SESSION, participant_session_number=1, aborted=True,
        abort_reason=run.task_abort_reason, total_condition_count=1,
        completed_condition_count=1, run_results=[run],
    )
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _, title, text: messages.append(text))
    window._show_home_launch_summary("0001", LaunchTaskResult(session_plan=plan, summary=summary))
    window.run_page._apply_launch_summary(plan, "0001", summary)
    assert len(messages) == 2
    for text in [*messages, window.run_page.summary_text.toPlainText()]:
        assert "Playback finished for 1/1 run." in text
        assert "unfinished post-condition task" in text
        assert "Completed Conditions" not in text


def test_launch_action_surfaces_abort_reason_when_runtime_aborts(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    controller.save_recording_companion(False, "", "")
    _, window = _open_created_project(controller, qtbot, tmp_path, "Launch Abort Project")
    _prepare_compile_ready_project(window, tmp_path / "launch-abort")

    participant_number = "00043"
    info_calls = 0
    warning_payloads: list[tuple[str, str]] = []
    opened_paths: list[str] = []

    def _fake_launch(
        project_root, session_plan, participant_number, launch_settings,
        participant_session_number=None, engine_factory=None,
    ):
        return SessionExecutionSummary(
            project_id=session_plan.project_id,
            session_id=session_plan.session_id,
            engine_name="stub",
            run_mode=RunMode.SESSION,
            participant_number=participant_number,
            random_seed=session_plan.random_seed,
            started_at=datetime(2026, 3, 8, 10, 0, tzinfo=timezone.utc),
            finished_at=datetime(2026, 3, 8, 10, 0, 1, tzinfo=timezone.utc),
            total_condition_count=session_plan.total_runs,
            completed_condition_count=0,
            aborted=True,
            abort_reason="Escape pressed during condition playback.",
            output_dir="runs/00043",
        )

    def _capture_information(*_args, **_kwargs):
        nonlocal info_calls
        info_calls += 1
        return QMessageBox.StandardButton.Ok

    def _capture_warning(_parent, title, text):
        warning_payloads.append((title, text))
        return QMessageBox.StandardButton.Ok

    monkeypatch.setattr(
        window.document,
        "prepare_session_launch",
        lambda refresh_hz, engine_name="psychopy": window.document.compile_session(
            refresh_hz=refresh_hz
        ),
    )
    monkeypatch.setattr(
        window.run_page,
        "_prompt_participant_number",
        lambda: participant_number,
    )
    monkeypatch.setattr("fpvs_studio.gui.document.launch_session", _fake_launch)
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.information",
        _capture_information,
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.warning",
        _capture_warning,
    )
    monkeypatch.setattr(
        "fpvs_studio.gui.folder_actions.open_folder",
        lambda path: opened_paths.append(str(path)) or True,
    )

    window.run_page.launch_session()

    qtbot.waitUntil(lambda: bool(warning_payloads))
    summary_text = window.run_page.summary_text.toPlainText().lower()
    assert info_calls == 0
    assert len(warning_payloads) == 1
    assert warning_payloads[0][0] == "Launch Aborted"
    assert "escape pressed during condition playback" in warning_payloads[0][1].lower()
    assert "Playback finished for 0/1 run." in warning_payloads[0][1]
    assert "unfinished post-condition task" not in warning_payloads[0][1]
    assert "runtime launch completed" not in summary_text
    assert "runtime launch aborted" in summary_text
    assert "abort reason:" in summary_text
    open_folder_button = window.run_page.findChild(QPushButton, "run_open_folder_button")
    copy_folder_button = window.run_page.findChild(QPushButton, "run_copy_folder_button")
    assert open_folder_button is not None
    assert copy_folder_button is not None
    assert not open_folder_button.isHidden()
    assert not copy_folder_button.isHidden()
    qtbot.mouseClick(copy_folder_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(open_folder_button, Qt.MouseButton.LeftButton)
    assert QApplication.clipboard().text() == "runs/00043"
    assert opened_paths == ["runs/00043"]


def test_launch_action_closes_progress_dialog_when_runtime_launch_raises(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    controller.save_recording_companion(False, "", "")
    _, window = _open_created_project(controller, qtbot, tmp_path, "Launch Error Progress Project")
    _prepare_compile_ready_project(window, tmp_path / "launch-error-progress")

    events: list[str] = []
    captured_errors: list[tuple[str, str]] = []

    class _FakeProgressDialog:
        def __init__(self, label, cancel_text, minimum, maximum, parent) -> None:
            self.label = label
            self.cancel_text = cancel_text
            self.minimum = minimum
            self.maximum = maximum
            self.parent = parent
            self.window_title = ""
            self.cancel_button = object()
            self.window_modality = None
            self.minimum_duration = None
            self.closed = False
            events.append("created")

        def setWindowTitle(self, title) -> None:  # noqa: N802
            self.window_title = title

        def setCancelButton(self, button) -> None:  # noqa: N802
            self.cancel_button = button

        def setWindowModality(self, modality) -> None:  # noqa: N802
            self.window_modality = modality

        def setMinimumDuration(self, duration_ms) -> None:  # noqa: N802
            self.minimum_duration = duration_ms

        def show(self) -> None:
            events.append("shown")

        def close(self) -> None:
            self.closed = True
            events.append("closed")

    def _fake_launch(*_args, **_kwargs):
        events.append("launch_called")
        raise RuntimeError("Intentional launch failure.")

    def _capture_error_dialog(_parent, title, error) -> None:
        events.append("error_dialog")
        captured_errors.append((title, str(error)))

    monkeypatch.setattr(
        window.document,
        "prepare_session_launch",
        lambda refresh_hz, engine_name="psychopy": window.document.compile_session(
            refresh_hz=refresh_hz
        ),
    )
    monkeypatch.setattr(window.run_page, "_prompt_participant_number", lambda: "00077")
    monkeypatch.setattr("fpvs_studio.gui.document.launch_session", _fake_launch)
    monkeypatch.setattr("fpvs_studio.gui.main_window.QProgressDialog", _FakeProgressDialog)
    monkeypatch.setattr("fpvs_studio.gui.main_window._show_error_dialog", _capture_error_dialog)

    window.run_page.launch_session()

    qtbot.waitUntil(lambda: bool(captured_errors))
    assert captured_errors == [("Launch Error", "Intentional launch failure.")]
    assert events[0:2] == ["created", "shown"]
    assert "launch_called" in events
    assert "closed" in events
    assert "error_dialog" in events


def test_launch_action_cancelled_participant_prompt_aborts_launch(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    controller.save_recording_companion(False, "", "")
    _, window = _open_created_project(controller, qtbot, tmp_path, "Launch Cancel Project")
    _prepare_compile_ready_project(window, tmp_path / "launch-cancel")

    launch_calls = 0

    def _fake_launch(*args, **kwargs):
        nonlocal launch_calls
        launch_calls += 1
        raise AssertionError(
            "launch_session should not be called when participant entry is cancelled"
        )

    monkeypatch.setattr(
        window.document,
        "prepare_session_launch",
        lambda refresh_hz, engine_name="psychopy": window.document.compile_session(
            refresh_hz=refresh_hz
        ),
    )
    monkeypatch.setattr(window.run_page, "_prompt_participant_number", lambda: None)
    monkeypatch.setattr("fpvs_studio.gui.document.launch_session", _fake_launch)

    window.run_page.launch_session()

    assert launch_calls == 0
    assert "runtime launch completed" not in window.run_page.summary_text.toPlainText().lower()


def test_participant_number_dialog_requires_digits_and_trims_whitespace(qtbot, monkeypatch) -> None:
    dialog = ParticipantNumberDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    age = dialog.findChild(QLineEdit, "participant_age_edit")
    sex = dialog.findChild(QRadioButton, "participant_sex_option_0")
    handedness = dialog.findChild(QRadioButton, "participant_handedness_option_0")
    colorblind = dialog.findChild(QComboBox, "participant_colorblind_combo")
    assert [
        dialog.findChild(QRadioButton, f"participant_sex_option_{index}").text()
        for index in range(2)
    ] == ["Female", "Male"]
    assert [
        dialog.findChild(QRadioButton, f"participant_handedness_option_{index}").text()
        for index in range(3)
    ] == ["Right handed", "Left handed", "Ambidextrous"]
    assert [colorblind.itemText(index) for index in range(1, colorblind.count())] == ["No", "Yes"]

    messages: list[str] = []
    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.warning",
        lambda _parent, _title, message: messages.append(message),
    )

    dialog.participant_number_edit.setText("   ")
    dialog.accept()
    assert dialog.result() != int(dialog.DialogCode.Accepted)

    dialog.participant_number_edit.setText("A12")
    dialog.accept()
    assert dialog.result() != int(dialog.DialogCode.Accepted)

    dialog.participant_number_edit.setText(" 0012 ")
    dialog.accept()
    assert dialog.result() != int(dialog.DialogCode.Accepted)
    assert "age" in dialog.demographics_error.text().lower()

    age.setText("121")
    dialog.accept()
    assert dialog.result() != int(dialog.DialogCode.Accepted)
    assert "1 to 120" in dialog.demographics_error.text()

    age.setText("72")
    dialog.accept()
    assert dialog.result() != int(dialog.DialogCode.Accepted)
    assert "sex" in dialog.demographics_error.text().lower()

    sex.setChecked(True)
    dialog.accept()
    assert dialog.result() != int(dialog.DialogCode.Accepted)
    assert "handedness" in dialog.demographics_error.text().lower()

    handedness.setChecked(True)
    dialog.accept()
    assert dialog.result() != int(dialog.DialogCode.Accepted)
    assert "colorblind" in dialog.demographics_error.text().lower()

    colorblind.setCurrentIndex(colorblind.findData(True))
    dialog.accept()
    assert dialog.result() == int(dialog.DialogCode.Accepted)
    assert dialog.participant_number == "0012"
    assert dialog.participant_metadata.age == 72
    assert dialog.participant_metadata.sex == "Female"
    assert dialog.participant_metadata.handedness == "Right handed"
    assert dialog.participant_metadata.colorblind is True
    assert any("Enter a participant number" in message for message in messages)
    assert any("digits only" in message for message in messages)


def test_unsaved_changes_state_and_guard(
    qtbot,
    controller: StudioController,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _, window = _open_created_project(controller, qtbot, tmp_path, "Dirty Project")

    qtbot.mouseClick(window.conditions_page.add_condition_button, Qt.MouseButton.LeftButton)
    assert window.document.dirty is True
    assert window.windowTitle().startswith("*")

    assert window.save_project() is True
    assert window.document.dirty is False
    assert not window.windowTitle().startswith("*")

    window.setup_dashboard_page.project_overview_editor.project_name_edit.setText(
        "Dirty Project Updated"
    )
    window.setup_dashboard_page.project_overview_editor.project_name_edit.editingFinished.emit()
    assert window.document.dirty is True

    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Cancel,
    )
    assert window.maybe_save_changes() is False

    monkeypatch.setattr(
        "fpvs_studio.gui.main_window.QMessageBox.question",
        lambda *args, **kwargs: QMessageBox.StandardButton.Discard,
    )
    assert window.maybe_save_changes() is True
