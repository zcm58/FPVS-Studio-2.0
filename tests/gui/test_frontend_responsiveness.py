"""Visible, isolated checks for project loading and authoring save feedback."""

import subprocess
import sys
import textwrap
from threading import Event

import pytest
from PySide6.QtCore import Qt, QThread, QTimer
from PySide6.QtGui import QColor, QKeySequence, QPalette
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QPushButton, QWidget
from shiboken6 import delete
from tests.gui.helpers import _open_created_project, assert_visible_children_within_parent

from fpvs_studio.gui import document as document_module
from fpvs_studio.gui.data_sharing_dialog import StartupReportNotice
from fpvs_studio.gui.document import ProjectDocument


def test_legacy_project_opens_home_and_enters_setup_without_a_snapshot(
    qtbot, controller, sample_project_root, sample_project, monkeypatch,
):
    from fpvs_studio.core import study_versions
    from fpvs_studio.core.serialization import save_project_file

    save_project_file(sample_project, sample_project_root / "project.json")
    monkeypatch.setattr(study_versions, "_assets",
                        lambda *args: pytest.fail("Entering Setup walked the stimuli"))
    controller.request_open_project(sample_project_root)
    qtbot.waitUntil(lambda: controller._project_open_job is None)
    window = controller.main_window
    qtbot.addWidget(window)
    assert window.isVisible() and window.main_stack.currentWidget() is window.home_page
    assert study_versions.current_version(sample_project_root) is None
    window.show_setup_wizard()
    assert window.main_stack.currentWidget() is window.setup_wizard_page
    window.show_home()
    window.show_setup_wizard()
    assert study_versions.list_versions(sample_project_root) == []


def test_late_startup_sharing_notice_ignores_destroyed_windows(controller, tmp_path):
    previous_welcome, previous_main = controller.welcome_window, controller.main_window
    disposed_welcome, disposed_main = QWidget(), QWidget()
    delete(disposed_welcome)
    delete(disposed_main)
    controller.welcome_window, controller.main_window = disposed_welcome, disposed_main
    try:
        controller._show_startup_sharing_notice((StartupReportNotice(
            tmp_path / "Affected study", "Saved reports need review.",
        ),))
        assert controller._saved_reports_dialog is None
    finally:
        controller.welcome_window, controller.main_window = previous_welcome, previous_main


@pytest.mark.parametrize("scenario", ["offline", "cache-error", "close-during-check"])
def test_native_studio_startup_and_shutdown_with_synthetic_library(tmp_path, scenario):
    # Exercise the real QApplication/controller/bootstrap in its own visible process,
    # including startup jobs. No live service or credential store is contacted.
    script = textwrap.dedent('''\
        import time
        from pathlib import Path
        from PySide6.QtCore import QSettings, QTimer
        root = Path(ROOT)
        for scope in (QSettings.UserScope, QSettings.SystemScope):
            QSettings.setPath(QSettings.IniFormat, scope, str(root / "qt-settings"))
        from fpvs_studio.gui import application
        from fpvs_studio.gui import library_access_dialog
        from fpvs_studio.gui.controller import StudioController
        from fpvs_studio.library.errors import LibraryError
        scenario = SCENARIO
        controllers = []
        observed = []
        class SyntheticClient:
            service_url = library_access_dialog.MANAGED_LIBRARY_SERVICE_URL

            def __init__(self):
                if scenario == "cache-error":
                    raise LibraryError("Synthetic unavailable Library cache")
            def connection_info(self):
                if scenario == "close-during-check":
                    time.sleep(0.5)
                return None
        library_access_dialog.LibraryClient = SyntheticClient
        class SyntheticController(StudioController):
            def __init__(self, app):
                super().__init__(app)
                self.startup_update_checks_enabled = False
                self.save_fpvs_root_dir(root)
                self.save_default_recording_configuration({"recording_backend": "serial"})
                self._startup_cache_cleanup_callback = lambda *_args, **_kwargs: None
                controllers.append(self)
                self._app = app
                QTimer.singleShot(100, inspect)
        def inspect():
            controller = controllers[0]
            if scenario == "close-during-check":
                assert controller._library_access_controller._job is not None
                observed.append("busy")
                controller._app.quit()
                return
            access = controller._library_access_controller
            if access is None or access.dialog is None:
                QTimer.singleShot(10, inspect)
                return
            dialog = access.dialog
            assert dialog.isVisible() and dialog.offline_button.isEnabled()
            if scenario == "cache-error":
                assert "unavailable Library cache" in dialog.status_label.text()
            observed.append("offline available")
            dialog.reject()
            controller.welcome_window.close()
        application.StudioController = SyntheticController
        assert application.run_gui_app([]) == 0
        assert observed
        assert not controllers[0]._update_lifecycle.has_active_jobs
        print("startup and shutdown complete", flush=True)
    ''').replace("SCENARIO", repr(scenario)).replace("ROOT", repr(str(tmp_path)))
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", script],
        capture_output=True, text=True, timeout=20, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "startup and shutdown complete" in result.stdout


@pytest.mark.parametrize("outcome", ["success", "cancel", "error"])
def test_project_open_keeps_ui_responsive_and_preserves_current_on_failure(
    qtbot, qapp, controller, tmp_path, monkeypatch, outcome,
):
    _, previous = _open_created_project(controller, qtbot, tmp_path, "Current project")
    incoming = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Incoming project")
    entered, release = Event(), Event()
    threads, errors, ticks = [], [], []
    original = document_module.load_project_file

    def delayed_load(path):
        threads.append(QThread.currentThread())
        entered.set()
        assert release.wait(5), "Project reading blocked the GUI thread"
        if outcome == "error":
            raise ValueError("The selected project file is damaged.")
        return original(path)

    monkeypatch.setattr(document_module, "load_project_file", delayed_load)
    monkeypatch.setattr("fpvs_studio.gui.controller._show_error", lambda *args: errors.append(args))
    timer = QTimer()
    timer.setInterval(10)
    timer.timeout.connect(lambda: ticks.append(True))
    timer.start()
    try:
        controller.open_recent_project(str(incoming.project_root))
        assert not controller._project_open_dialog.isVisible()
        qtbot.waitUntil(entered.is_set)
        ticks.clear()
        qtbot.waitUntil(lambda: bool(ticks))
        assert controller.main_window is previous
        assert threads == [threads[0]] and threads[0] != qapp.thread()
        dialog = controller._project_open_dialog
        qtbot.waitUntil(dialog.isVisible)
        assert "stimulus manifest" in dialog.labelText()
        if outcome == "cancel":
            qtbot.mouseClick(dialog.findChild(QPushButton), Qt.MouseButton.LeftButton)
            assert controller._project_open_job.cancel_event.is_set()
        release.set()
        qtbot.waitUntil(lambda: controller._project_open_job is None)
        if outcome == "success":
            window = controller.main_window
            qtbot.addWidget(window)
            assert window is not previous
            assert window.document.project_root == incoming.project_root
            assert window.document.thread() == qapp.thread()
            assert not errors
        else:
            assert controller.main_window is previous
            assert bool(errors) == (outcome == "error")
        assert controller._project_open_dialog is None
    finally:
        release.set()
        timer.stop()
        qtbot.waitUntil(lambda: getattr(controller, "_project_open_job", None) is None)


@pytest.mark.parametrize("dark", [False, True])
def test_save_feedback_and_shortcut_work_on_home_and_setup(
    qtbot, qapp, controller, tmp_path, monkeypatch, dark,
):
    palette = qapp.palette()
    qapp.setPalette(QPalette(QColor("#202124" if dark else "#f4f7fb")))
    try:
        _, window = _open_created_project(controller, qtbot, tmp_path, "Save feedback")
        window.show()
        badge = window.save_state_label
        assert window.save_project_action in window.file_menu.actions()
        assert window.save_project_action.shortcut() == QKeySequence(QKeySequence.StandardKey.Save)
        assert badge.text() == "Saved"
        assert not badge.isVisible()
        window.show_setup_wizard(step_key="project", allow_step_jumps=True)
        window.raise_()
        window.activateWindow()
        QApplication.processEvents()
        description = window.setup_wizard_page.project_overview_editor.project_description_edit
        description.setFocus()
        qtbot.keyClicks(description, "A new study description.")
        assert badge.text() == "Unsaved changes"
        assert badge.isVisible()
        native_save = QKeySequence(QKeySequence.StandardKey.Save).toString(
            QKeySequence.SequenceFormat.NativeText,
        )
        assert badge.toolTip() == f"Save your project with File > Save or {native_save}."
        QApplication.processEvents()
        assert badge.width() >= badge.sizeHint().width()
        assert badge.geometry().right() < window.menuBar().width()
        qtbot.keyClick(description, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
        QApplication.processEvents()
        assert not window.document.dirty
        assert window.document.project.meta.description.endswith("A new study description.")
        assert badge.text() == "Saved"
        assert not badge.isVisible()

        original_flush = window.flush_pending_edits
        monkeypatch.setattr(window, "flush_pending_edits", lambda: False)
        assert not window.save_project()
        assert badge.text() == "Save blocked"
        assert badge.isVisible()
        QApplication.processEvents()
        assert badge.width() >= badge.sizeHint().width()
        assert badge.geometry().right() < window.menuBar().width()
        monkeypatch.setattr(window, "flush_pending_edits", original_flush)
        window.document.update_project_name("An edited study")
        assert badge.text() == "Unsaved changes"
        assert badge.isVisible()
        original_save = window.document.save
        errors = []
        monkeypatch.setattr(
            "fpvs_studio.gui.main_window._show_error_dialog", lambda *a: errors.append(a),
        )

        def fail_save():
            raise OSError("Disk full")

        monkeypatch.setattr(window.document, "save", fail_save)
        assert not window.save_project()
        assert window.document.dirty
        assert badge.text() == "Save failed"
        assert badge.isVisible()
        QApplication.processEvents()
        assert badge.width() >= badge.sizeHint().width()
        assert badge.geometry().right() < window.menuBar().width()
        assert "free space" in badge.toolTip()
        assert "Your edits are still open" in badge.toolTip()
        assert errors
        monkeypatch.setattr(window.document, "save", original_save)
        assert window.save_project()
        window.show_home()
        QApplication.processEvents()
        assert badge.text() == "Saved"
        assert not badge.isVisible()
    finally:
        qapp.setPalette(palette)


def _type_focused_name(qtbot, controller, tmp_path, field):
    _, window = _open_created_project(controller, qtbot, tmp_path, "Name editing")
    condition_id = window.document.create_condition(name="Original condition")
    window.save_project()
    window.show_setup_wizard(
        step_key="project" if field == "project" else "conditions", allow_step_jumps=True,
    )
    window.raise_()
    window.activateWindow()
    QApplication.processEvents()
    wizard = window.setup_wizard_page
    edit = (wizard.project_overview_editor.project_name_edit if field == "project"
            else wizard.condition_setup_step.condition_name_edit)
    edit.setFocus()
    edit.selectAll()
    qtbot.keyClicks(edit, "A revised name")
    assert window.save_state_label.text() == "Unsaved changes"
    assert window.save_state_label.isVisible()
    assert edit.hasFocus()
    assert not window.document.dirty
    return window, edit, condition_id


@pytest.mark.parametrize("field", ["project", "condition"])
@pytest.mark.parametrize("decision", ["Save", "Discard", "Cancel", "handoff"])
def test_focused_rename_prompts_before_close(
    qtbot, controller, tmp_path, monkeypatch, field, decision,
):
    window, edit, condition_id = _type_focused_name(qtbot, controller, tmp_path, field)
    root = window.document.project_root
    original = (window.document.project.meta.name if field == "project"
                else window.document.get_condition(condition_id).name)
    questions = []

    def answer(parent, title, *args):
        questions.append(title)
        if decision == "handoff":
            return QMessageBox.StandardButton.Cancel
        return getattr(QMessageBox.StandardButton, decision)

    monkeypatch.setattr(QMessageBox, "question", answer)
    accepted = window.prepare_project_handoff() if decision == "handoff" else window.close()
    assert questions == ["Unsaved Changes"]
    assert accepted == (decision in {"Save", "Discard"})
    assert window.isVisible() != accepted
    if not accepted:
        assert edit.text() == "A revised name"
        assert window.save_state_label.text() == "Unsaved changes"

    reopened = ProjectDocument.open_existing(root)
    actual = (reopened.project.meta.name if field == "project"
              else reopened.get_condition(condition_id).name)
    assert actual == ("A revised name" if decision == "Save" else original)


@pytest.mark.parametrize("field", ["project", "condition"])
def test_close_save_requires_a_nonempty_name(qtbot, controller, tmp_path, monkeypatch, field):
    window, edit, _ = _type_focused_name(qtbot, controller, tmp_path, field)
    edit.selectAll()
    qtbot.keyClick(edit, Qt.Key.Key_Backspace)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Save)
    assert not window.close()
    assert window.isVisible() and edit.hasFocus() and not edit.text()
    assert window.save_state_label.text() == "Save blocked"
    assert window.save_state_label.toolTip() == f"Enter a {field} name."
    qtbot.keyClicks(edit, "Corrected")
    assert window.close()
    assert not window.document.dirty


@pytest.mark.parametrize("field", ["project", "condition"])
def test_save_shortcut_commits_the_focused_name(qtbot, controller, tmp_path, field):
    window, edit, condition_id = _type_focused_name(qtbot, controller, tmp_path, field)
    qtbot.keyClick(edit, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    QApplication.processEvents()
    actual = (window.document.project.meta.name if field == "project"
              else window.document.get_condition(condition_id).name)
    assert actual == "A revised name"
    assert not window.document.dirty
    assert window.save_state_label.text() == "Saved"
    assert not window.save_state_label.isVisible()


@pytest.mark.parametrize("dark", [False, True])
def test_home_long_project_identity_fits_and_preserves_full_name(
    qtbot, qapp, controller, tmp_path, dark,
):
    palette = qapp.palette()
    qapp.setPalette(QPalette(QColor("#202124" if dark else "#f4f7fb")))
    try:
        _, window = _open_created_project(controller, qtbot, tmp_path, "Long identity")
        name = (
            "Visual Categorization and Attentional Processing — Counterbalanced Session " * 3
        ).strip()
        window.document.update_project_name(name)
        window.document.update_project_description(
            "Compare face and object categorization across repeated participant visits "
            "with counterbalanced visual conditions and condition-specific instructions."
        )
        window.show_home()
        window.resize(1120, 720)
        window.show()
        QApplication.processEvents()
        assert window.size().width() == 1120
        assert window.size().height() == 720
        header = window.home_page.current_project_header
        assert header.width() >= header.fontMetrics().horizontalAdvance(header.text())
        assert header.toolTip() == name.strip()
        assert header.accessibleDescription() == name.strip()
        assert_visible_children_within_parent(window.home_page)
        window.document.update_project_name("Brief title")
        QApplication.processEvents()
        assert header.text() == "Brief title"
    finally:
        qapp.setPalette(palette)


def test_canceled_project_read_cannot_replace_a_later_selection(
    qtbot, controller, tmp_path, monkeypatch,
):
    _, previous = _open_created_project(controller, qtbot, tmp_path, "Keep current")
    first = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Slow selection")
    second = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Latest selection")
    entered, release = Event(), Event()
    original = document_module.load_project_file

    def delayed_first(path):
        if path.parent == first.project_root:
            entered.set()
            assert release.wait(5)
        return original(path)

    monkeypatch.setattr(document_module, "load_project_file", delayed_first)
    controller.open_recent_project(str(first.project_root))
    first_job = controller._project_open_job
    try:
        qtbot.waitUntil(entered.is_set)
        controller._project_open_dialog.cancel()
        controller._project_open_dialog.canceled.emit()
        controller.open_recent_project(str(second.project_root))
        qtbot.waitUntil(lambda: controller.main_window is not previous)
        current = controller.main_window
        qtbot.addWidget(current)
        assert current.document.project_root == second.project_root
        release.set()
        qtbot.waitUntil(lambda: not first_job.is_running)
        assert controller.main_window is current
    finally:
        release.set()
        qtbot.waitUntil(lambda: not first_job.is_running)


@pytest.mark.parametrize("decision", ["discard", "cancel"])
def test_project_handoff_uses_one_unsaved_decision(
    qtbot, controller, tmp_path, monkeypatch, decision,
):
    _, previous = _open_created_project(controller, qtbot, tmp_path, "Edited project")
    qtbot.waitUntil(lambda: previous._session_seed_task is None)
    incoming = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Next project")
    previous.document.update_project_name("Keep these unsaved edits")
    prompts = []

    def question(*args, **kwargs):
        prompts.append(args[1])
        assert len(prompts) == 1, "Project switching asked twice about the same draft"
        return (QMessageBox.StandardButton.Discard if decision == "discard"
                else QMessageBox.StandardButton.Cancel)

    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        lambda *a, **kw: str(incoming.project_root))
    previous._request_open_project()
    if decision == "discard":
        qtbot.waitUntil(lambda: controller._project_open_job is None)
        qtbot.waitUntil(lambda: not previous.isVisible())
        current = controller.main_window
        qtbot.addWidget(current)
        assert current.document.project_root == incoming.project_root
        assert current.isVisible()
    else:
        assert controller._project_open_job is None
        assert controller.main_window is previous
        assert previous.isVisible() and previous.document.dirty
    assert prompts == ["Unsaved Changes"]
    # Test cleanup should not be mistaken for a second user handoff.
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **kw: QMessageBox.StandardButton.Discard)


def test_handoff_failure_preserves_draft_and_normal_close_still_prompts(
    qtbot, controller, tmp_path, monkeypatch,
):
    _, previous = _open_created_project(controller, qtbot, tmp_path, "Keep the draft")
    qtbot.waitUntil(lambda: previous._session_seed_task is None)
    previous.document.update_project_name("Unsaved before failed read")
    prompts = []
    errors = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **kw: prompts.append(a[1]) or QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        lambda *a, **kw: str(tmp_path / "missing"))
    monkeypatch.setattr("fpvs_studio.gui.controller._show_error", lambda *a: errors.append(a))
    previous._request_open_project()
    qtbot.waitUntil(lambda: controller._project_open_job is None)
    assert errors and previous.document.dirty
    assert controller.main_window is previous and previous.isVisible()
    assert previous.close()
    assert prompts == ["Unsaved Changes", "Unsaved Changes"]


def test_edit_during_project_read_invalidates_discard_and_cancels_handoff(
    qtbot, qapp, controller, tmp_path, monkeypatch,
):
    _, previous = _open_created_project(controller, qtbot, tmp_path, "Current draft")
    qtbot.waitUntil(lambda: previous._session_seed_task is None)
    incoming = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Incoming draft")
    entered, release = Event(), Event()
    original = document_module.load_project_file
    prompts = []

    def question(*args, **kwargs):
        prompts.append(args[1])
        return (QMessageBox.StandardButton.Discard if len(prompts) == 1
                else QMessageBox.StandardButton.Cancel)

    def delayed_read(path):
        entered.set()
        assert release.wait(5)
        return original(path)

    previous.document.update_project_name("Initially discarded")
    monkeypatch.setattr(QMessageBox, "question", question)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        lambda *a, **kw: str(incoming.project_root))
    monkeypatch.setattr(document_module, "load_project_file", delayed_read)
    try:
        previous._request_open_project()
        qtbot.waitUntil(entered.is_set)
        previous.document.update_project_name("New edits must survive")
        release.set()
        qtbot.waitUntil(lambda: len(prompts) == 2)
        assert controller.main_window is previous
        assert previous.isVisible() and previous.document.dirty
        assert previous.document.project.meta.name == "New edits must survive"
        from fpvs_studio.gui.main_window import StudioMainWindow

        assert [w for w in qapp.topLevelWidgets()
                if isinstance(w, StudioMainWindow) and w.isVisible()] == [previous]
    finally:
        release.set()
        qtbot.waitUntil(lambda: controller._project_open_job is None)
        monkeypatch.setattr(QMessageBox, "question",
                            lambda *a, **kw: QMessageBox.StandardButton.Discard)
