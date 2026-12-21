"""Exercise the protected authoring workflow through real native Qt dialogs."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from PySide6.QtCore import QThread, QTimer
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
)
from tests.gui.helpers import assert_visible_children_within_parent, open_created_project

from fpvs_studio.core.study_lifecycle import get_study
from fpvs_studio.core.study_versions import current_version, list_versions
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.local_test_display_dialog import save_local_test_resolution
from fpvs_studio.gui.study_versions import ProtocolReviewCancelled

_MESSAGE_BOX_EXEC = QMessageBox.exec


@pytest.mark.parametrize("accept", [False, True])
def test_launch_worker_resolution_change_reviews_protected_study_on_gui_thread(
    qtbot, controller, tmp_path, monkeypatch, accept,
):
    document, window = open_created_project(controller, qtbot, tmp_path, "Display review")
    document.save(completed_setup=True)
    root = document.project_root
    original = document.project_file_path.read_bytes()
    records = root / "logs/.participant-results"
    records.mkdir()
    (records / "partial.json").write_text(json.dumps({
        "schema_version": 1, "participant_number": "synthetic", "session_id": "visit",
        "protocol_version_id": current_version(root).version_id, "runs": [{"completed_frames": 2}],
    }))
    selected = document.project.settings.display.model_copy(
        update={"screen_width_px": 2880, "screen_height_px": 1800},
    )
    review = window._study_versions
    work = review._work
    reviewed = []

    def check_work(label, callback):
        # Fail before constructing any native Qt objects on the wrong thread.
        assert QThread.isMainThread()
        return work(label, callback)

    def decide(draft):
        assert QThread.isMainThread()
        reviewed.append(draft.changes)
        if not accept:
            raise ProtocolReviewCancelled("Kept saved resolution")
        return "The study display has changed."

    monkeypatch.setattr(review, "_work", check_work)
    monkeypatch.setattr(review, "review", decide)
    with ThreadPoolExecutor(max_workers=1) as worker:
        save = worker.submit(save_local_test_resolution, document, selected)
        qtbot.waitUntil(save.done)
        if accept:
            save.result()
            saved = ProjectDocument.open_existing(root).project.settings.display
            assert (saved.screen_width_px, saved.screen_height_px) == (2880, 1800)
        else:
            with pytest.raises(ProtocolReviewCancelled, match="Kept saved resolution"):
                save.result()
            assert document.project_file_path.read_bytes() == original
    assert len(reviewed) == 1 and reviewed[0]


def test_completed_config_scans_receipts_in_worker(qtbot, controller, tmp_path, monkeypatch):
    from fpvs_studio.gui import document, main_window

    _, window = open_created_project(controller, qtbot, tmp_path, "Completed export")
    destination = tmp_path / "completed.fpvsconfig"
    calls = []
    errors = []

    def scan(_root):
        calls.append(threading.get_ident())
        raise ValueError("Ambiguous completion")

    monkeypatch.setattr(document, "find_latest_completed_toolbox_config", scan)
    monkeypatch.setattr(
        main_window.QFileDialog, "getSaveFileName", lambda *_: (str(destination), "")
    )
    monkeypatch.setattr(
        main_window, "_show_error_dialog", lambda _w, _title, error: errors.append(str(error))
    )
    assert window.export_completed_project_config()
    qtbot.waitUntil(lambda: window._study_export_task is None)
    assert len(calls) == 1 and calls[0] != threading.get_ident()
    assert errors == ["Ambiguous completion"]
    assert not destination.exists()


def test_stale_editor_cannot_discard_saved_electrodes(qtbot, controller, tmp_path):
    first, _ = open_created_project(controller, qtbot, tmp_path, "Concurrent edits")
    stale = ProjectDocument.open_existing(first.project_root)
    first.update_manual_removed_electrodes("001", ["O2"])
    first.save()
    stale.update_manual_removed_electrodes("002", ["C4"])
    with pytest.raises(ValueError, match="Reopen"):
        stale.save()
    assert stale.dirty
    assert stale.project.manual_removed_electrodes == {"002": ["C4"]}
    saved = ProjectDocument.open_existing(first.project_root)
    assert saved.project.manual_removed_electrodes == {"001": ["O2"]}


def test_only_final_setup_save_captures_stimuli(qtbot, controller, tmp_path, monkeypatch):
    from fpvs_studio.core import study_versions

    capture = study_versions._assets
    calls = []

    def count_capture(*args, **kwargs):
        calls.append("capture")
        return capture(*args, **kwargs)

    monkeypatch.setattr(study_versions, "_assets", count_capture)
    document, window = open_created_project(controller, qtbot, tmp_path, "Manual versions")
    root = document.project_root
    window.show_setup_wizard()
    document.update_protocol_settings(base_hz=8)
    document.save()
    assert not list_versions(root) and not calls

    wizard = window.setup_wizard_page
    wizard.review_save_button.click()
    first, = list_versions(root)
    protocol = study_versions.read_version_protocol(root, first.version_id)
    assert protocol["settings"]["protocol"]["base_hz"] == 8
    assert calls == ["capture"]

    choices = []

    def choose(keep):
        choices.append(keep)
        return keep

    monkeypatch.setattr(window._study_versions, "_choose_checkpoint", lambda: choose(False))
    document.update_protocol_settings(base_hz=10)
    document.save()  # Ctrl+S can persist a draft before the final Setup save.
    document.save(completed_setup=True)
    assert choices == [False] and list_versions(root) == [first]
    assert calls == ["capture"]
    reopened = ProjectDocument.open_existing(root)
    assert reopened.project.settings.protocol.base_hz == 10
    document.save(completed_setup=True)
    document.update_manual_removed_electrodes("1", ["Fz"])
    document.save(completed_setup=True)
    assert choices == [False] and calls == ["capture"]

    monkeypatch.setattr(window._study_versions, "_choose_checkpoint", lambda: choose(True))
    document.update_protocol_settings(base_hz=12)
    document.save(completed_setup=True)
    assert choices == [False, True] and len(list_versions(root)) == 2
    assert calls == ["capture", "capture"]


def test_cancel_or_save_changes_only_in_native_prompt(qtbot, controller, tmp_path, monkeypatch):
    document, window = open_created_project(controller, qtbot, tmp_path, "Working setup")
    document.save(completed_setup=True)
    document.update_protocol_settings(base_hz=8)
    choices = iter(["Cancel", "Save changes only"])
    defaults = []

    def choose(dialog):
        assert dialog.windowTitle() == "Save a project version?"
        defaults.append(dialog.defaultButton().text())
        wanted = next(choices)
        button = next(b for b in dialog.buttons() if b.text().replace("&", "") == wanted)
        QTimer.singleShot(0, button.click)
        return _MESSAGE_BOX_EXEC(dialog)

    monkeypatch.setattr(QMessageBox, "exec", choose)
    with pytest.raises(ProtocolReviewCancelled):
        document.save(completed_setup=True)
    previous = ProjectDocument.open_existing(document.project_root)
    assert previous.project.settings.protocol.base_hz == 6
    document.save(completed_setup=True)
    loaded = ProjectDocument.open_existing(document.project_root)
    assert loaded.project.settings.protocol.base_hz == 8
    assert len(list_versions(document.project_root)) == 1
    assert defaults == ["Save changes only", "Save changes only"]


def test_save_as_new_switches_only_after_copy(qtbot, controller, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    monkeypatch.setattr(QMessageBox, "exec", _MESSAGE_BOX_EXEC)
    document, window = open_created_project(controller, qtbot, tmp_path, "Original study")
    root = document.project_root
    document.save(completed_setup=True)
    before = current_version(root)
    data = root / "logs/.participant-results"
    data.mkdir()
    (data / "partial.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "participant_number": "synthetic",
                "session_id": "visit",
                "protocol_version_id": before.version_id,
                "runs": [{"completed_frames": 2}],
            }
        )
    )
    document.update_protocol_settings(base_hz=8)
    timer = QTimer(window)

    def fork():
        dialog = QApplication.activeModalWidget()
        if (
            isinstance(dialog, QMessageBox)
            and dialog.windowTitle() == "Review changes to this study"
        ):
            next(b for b in dialog.buttons() if b.text().startswith("Save as new")).click()
        elif isinstance(dialog, QInputDialog) and dialog.windowTitle() == "Save as new study":
            dialog.setTextValue("New independent cohort")
            dialog.accept()

    timer.timeout.connect(fork)
    timer.start(20)
    try:
        with pytest.raises(ProtocolReviewCancelled):
            document.save(completed_setup=True)
    finally:
        timer.stop()
    qtbot.waitUntil(lambda: controller.main_window.document.project_root != root)
    copied = controller.main_window.document
    qtbot.addWidget(controller.main_window)
    assert copied.project.settings.protocol.base_hz == 8
    assert get_study(copied.project_root).study_id != get_study(root).study_id
    assert current_version(root) == before
    assert not (copied.project_root / "logs/.participant-results/partial.json").exists()


@pytest.mark.parametrize("decision", ["cancel", "confirm", "changes only"])
def test_partial_visit_requires_two_decisions(qtbot, controller, tmp_path, monkeypatch, decision):
    monkeypatch.setattr(QMessageBox, "exec", _MESSAGE_BOX_EXEC)
    document, window = open_created_project(controller, qtbot, tmp_path, "Version review")
    root = document.project_root
    document.save(completed_setup=True)
    monkeypatch.setattr(window._study_versions, "_choose_checkpoint", lambda: decision == "confirm")
    before = current_version(root)
    original_count = len(list_versions(root))
    evidence = root / "logs/.participant-results"
    evidence.mkdir(parents=True, exist_ok=True)
    (evidence / "partial.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "participant_number": "synthetic",
                "session_id": "visit",
                "protocol_version_id": before.version_id,
                "runs": [{"run_id": "r", "completed_frames": 1}],
            }
        )
    )
    document.update_protocol_settings(base_hz=8)
    seen = []
    timer = QTimer(window)

    def choose():
        dialog = QApplication.activeModalWidget()
        if (
            isinstance(dialog, QMessageBox)
            and dialog.windowTitle() == "Review changes to this study"
        ):
            seen.append(("first", dialog.informativeText()))
            next(b for b in dialog.buttons() if "continue in this study" in b.text()).click()
        elif (
            isinstance(dialog, QDialog)
            and dialog.windowTitle() == "Confirm the risk to earlier data"
        ):
            apply = next(
                b for b in dialog.findChildren(QPushButton) if b.text() == "Apply to future visits"
            )
            enabled_before = apply.isEnabled()
            dialog.findChild(QCheckBox).setChecked(True)
            enabled_without_reason = apply.isEnabled()
            dialog.findChild(QLineEdit).setText("Separate the two acquisition periods")
            seen.append(("second", (enabled_before, enabled_without_reason, apply.isEnabled())))
            if decision == "cancel":
                dialog.reject()
            else:
                apply.click()

    timer.timeout.connect(choose)
    timer.start(20)
    try:
        if decision == "cancel":
            with pytest.raises(ProtocolReviewCancelled):
                document.save(completed_setup=True)
            assert current_version(root) == before
        else:
            document.save(completed_setup=True)
            assert current_version(root).reason == "Separate the two acquisition periods"
            assert current_version(root).version_id != before.version_id
            assert len(list_versions(root)) == original_count + (decision == "confirm")
    finally:
        timer.stop()
    assert [step for step, _ in seen] == ["first", "second"]
    assert "6.0 Hz" in seen[0][1] and "8.0 Hz" in seen[0][1]
    assert seen[1][1] == (False, False, True)


@pytest.mark.parametrize("theme_mode", ["light", "dark"])
def test_version_history_shows_local_dates_and_clear_summaries(
    qtbot, controller, tmp_path, monkeypatch, theme_mode,
):
    from fpvs_studio.core.study_versions import StudyVersion
    from fpvs_studio.gui import study_versions
    from fpvs_studio.gui.components import dialog_stylesheet
    from fpvs_studio.gui.design_system import DARK_STUDIO_THEME, LIGHT_STUDIO_THEME

    _, window = open_created_project(controller, qtbot, tmp_path, "Recognition study")
    theme = LIGHT_STUDIO_THEME if theme_mode == "light" else DARK_STUDIO_THEME
    stamp = datetime(2026, 12, 12, 7, 45).astimezone(timezone.utc).isoformat()
    snapshot_name = "Four distinct recognition choices and corrected stimulus labels"
    reason = "Require four different eligible targets per round and correct <Scissors>."
    initial = StudyVersion("initial-version", stamp, "", "", ("First saved protocol",))
    latest = StudyVersion(
        "latest-version", stamp, snapshot_name, reason,
        (
            'stimulus_sets / recognition / name: "Sizzors" → "Scissors"',
            'task_modules / recognition / steps: [{"step_id": "recognition"}]',
            'task_modules / recall / steps: [{"step_id": "recall"}]',
        ),
    )
    working = StudyVersion(
        "internal-working-version-id", "invalid timestamp", "", "",
        ("settings / protocol / base_hz: 6 → 7.5 Hz",),
    )
    visits = {
        "": {"Participant 3, visit 1"},
        latest.version_id: {"Participant 1, visit 1", "Participant 2, visit 1"},
        working.version_id: {"Participant 4, visit 1"},
    }
    history = window._study_versions
    monkeypatch.setattr(history, "_work", lambda _label, load: load())
    monkeypatch.setattr(study_versions, "list_versions", lambda _root: [initial, latest])
    monkeypatch.setattr(study_versions, "list_working_revisions", lambda _root: [working])
    monkeypatch.setattr(study_versions, "research_visits_by_version", lambda _root: visits)

    def check_dialog(dialog):
        qtbot.addWidget(dialog)
        dialog.show()
        QApplication.processEvents()
        assert dialog.size().toTuple() == (660, 460)
        assert dialog.styleSheet() == dialog_stylesheet(theme)
        rows = dialog.findChild(QListWidget)
        summary = dialog.findChild(QLabel, "study_version_summary")
        assert rows.item(0).text().splitlines() == [
            f"Version 2 — {snapshot_name}", "December 12, 2026 at 7:45am",
        ]
        assert "December 12, 2026 at 7:45am" in rows.item(0).toolTip()

        displayed = QTextDocument()
        displayed.setHtml(summary.text())
        assert reason in displayed.toPlainText()
        assert displayed.toPlainText().count("Participant tasks") == 1
        assert "Stimuli, Participant tasks" in displayed.toPlainText()
        recorded = dialog.findChild(QLabel, "version_recorded_visit_count")
        assert recorded.text() == "2 recorded visits"
        manually_assigned = dialog.findChild(QLabel, "version_manual_visit_count")
        assert manually_assigned.text() == "0 manually assigned"
        assert "stimulus_sets" not in displayed.toPlainText()
        assert "step_id" not in displayed.toPlainText()
        assert "Participant 1, visit 1" in recorded.toolTip()
        assert any(label.text() == "1 research visit has no recorded version"
                   for label in dialog.findChildren(QLabel))
        for size in (dialog.size(), dialog.minimumSize()):
            dialog.resize(size)
            QApplication.processEvents()
            assert dialog.size() == size
            assert rows.visualItemRect(rows.item(0)).height() >= 2 * rows.fontMetrics().height()
            assert_visible_children_within_parent(dialog, allow_scroll_content=True)

        rows.setCurrentRow(1)
        assert "First saved setup" in summary.text()
        assert recorded.text() == "0 recorded visits"
        rows.setCurrentRow(2)
        assert "Setups without a saved version" == rows.item(2).text()
        assert "Save date unavailable" in summary.text()
        assert "Timing" in summary.text()
        assert "1 research visit" in summary.text()
        assert working.version_id not in summary.text()
        assert all(
            not button.isEnabled() for button in dialog.findChildren(QPushButton)
            if button.text() not in {"Close", "Review visits…"}
        )
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", check_dialog)
    controller._apply_theme_mode(theme_mode)
    try:
        history.show_history()
    finally:
        controller._apply_theme_mode(controller.load_theme_mode())


@pytest.mark.parametrize("theme_mode", ["light", "dark"])
def test_review_visits_assign_and_clear_requires_a_reason(
    qtbot, controller, tmp_path, monkeypatch, theme_mode,
):
    from PySide6.QtWidgets import QComboBox

    from fpvs_studio.core.study_versions import StudyVersion
    from fpvs_studio.core.study_visit_versions import VisitVersionDecision
    from fpvs_studio.gui import study_versions
    from fpvs_studio.gui.visit_version_review_dialog import VisitVersionReviewDialog
    from fpvs_studio.runtime.study_handoff import ReviewableVisitVersion

    _, window = open_created_project(controller, qtbot, tmp_path, "Reviewed study")
    version = StudyVersion("saved", "2026-12-12T07:45:00Z", "Recognition " * 20, "", ())
    earlier = StudyVersion("earlier", "2026-12-11T07:45:00Z", "Before the pilot", "", ())
    reviewable = ReviewableVisitVersion("execution", "007", 2, "session", None)
    history = window._study_versions
    monkeypatch.setattr(study_versions, "list_versions", lambda _root: [earlier, version])
    monkeypatch.setattr(study_versions, "list_working_revisions", lambda _root: [])
    monkeypatch.setattr(
        study_versions, "research_visits_by_version", lambda _root: {"": {"007 · 2"}},
    )
    monkeypatch.setattr(study_versions, "reviewable_visit_versions", lambda _root: [reviewable])
    decisions = []

    def save(_root, expected, version_id, why):
        (visit_id, expected_decision_id), = expected.items()
        decisions.append((visit_id, version_id, why, expected_decision_id))
        title = {"saved": "Version 2", "earlier": "Version 1", None: ""}[version_id]
        decision = VisitVersionDecision(len(decisions), version_id, title, why, "2026-12-21")
        return {visit_id: decision}

    def interact(dialog):
        qtbot.addWidget(dialog)
        dialog.show()
        QApplication.processEvents()
        if isinstance(dialog, VisitVersionReviewDialog):
            version_choice = dialog.findChild(QComboBox, "visit_version")
            reason = dialog.findChild(QLineEdit, "visit_version_reason")
            first = dialog.findChild(QListWidget).item(0)
            commit = next(button for button in dialog.findChildren(QPushButton)
                          if button.text() == "Assign version")
            for size in (dialog.size(), dialog.minimumSize()):
                dialog.resize(size)
                QApplication.processEvents()
                assert dialog.size() == size
                assert_visible_children_within_parent(dialog, allow_scroll_content=True)
            assert first.text() == "Participant 007 · Visit 2\nNo version assigned"
            assert not commit.isEnabled()
            version_choice.setCurrentIndex(version_choice.findData("saved"))
            reason.setText(" ")
            assert not commit.isEnabled()
            reason.setText("The lab log confirms this version.")
            assert commit.isEnabled()
            commit.click()
            QApplication.processEvents()
            assert "Manually assigned" in first.text()
            assert dialog.size() == dialog.minimumSize()
            assert_visible_children_within_parent(dialog, allow_scroll_content=True)
            version_choice.setCurrentIndex(version_choice.findData("earlier"))
            assert commit.text() == "Update assignment"
            assert not commit.isEnabled()
            reason.setText("Confirmed the earlier version in the study log.")
            commit.click()
            assert first.text().endswith("Version 1 · Manually assigned")
            version_choice.setCurrentIndex(version_choice.findText("No version assigned"))
            assert commit.text() == "Clear assignment"
            assert not commit.isEnabled()
            reason.setText("Paper log corrected.")
            commit.click()
            assert first.text().endswith("No version assigned")
            assert "Paper log corrected." in first.toolTip()
        else:
            next(button for button in dialog.findChildren(QPushButton)
                 if button.text() == "Review visits…").click()
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(study_versions, "decide_visit_versions", save)
    monkeypatch.setattr(QDialog, "exec", interact)
    controller._apply_theme_mode(theme_mode)
    try:
        history.show_history()
    finally:
        controller._apply_theme_mode(controller.load_theme_mode())
    assert decisions == [
        ("execution", "saved", "The lab log confirms this version.", None),
        ("execution", "earlier", "Confirmed the earlier version in the study log.", 1),
        ("execution", None, "Paper log corrected.", 2),
    ]


@pytest.mark.parametrize("theme_mode", ["light", "dark"])
def test_history_refreshes_assignment_counts_after_review_and_reopen(
    qtbot, controller, tmp_path, monkeypatch, theme_mode,
):
    from PySide6.QtWidgets import QComboBox

    from fpvs_studio.gui.visit_version_review_dialog import VisitVersionReviewDialog

    document, window = open_created_project(controller, qtbot, tmp_path, "Visit count")
    document.save(completed_setup=True)
    version, = list_versions(document.project_root)
    records = document.project_root / "logs" / ".participant-results"
    records.mkdir(parents=True, exist_ok=True)
    for number in range(7, 12):
        visit = {
            "schema_version": 1,
            "project_id": document.project.meta.project_id,
            "execution_id": f"execution-{number}",
            "session_id": f"session-{number}",
            "participant_number": str(number),
            "participant_session_number": 1,
            "runs": [{"completed_frames": 1}],
        }
        (records / f"visit-{number}.json").write_text(json.dumps(visit), encoding="utf-8")

    original = "5 research visits have no recorded version"
    mixed = "4 visits need a version assignment · 1 manually assigned"
    complete = "5 visits manually assigned"
    cleared = "1 visit needs a version assignment · 4 manually assigned"
    expected = [(original, mixed), (mixed, complete), (complete, cleared)]

    def find_button(dialog, caption):
        return next(button for button in dialog.findChildren(QPushButton)
                    if button.text() == caption)

    def fail_on_warning(_parent, title, message):
        pytest.fail(f"{title}: {message}")

    def interact(dialog):
        qtbot.addWidget(dialog)
        dialog.show()
        QApplication.processEvents()
        if isinstance(dialog, VisitVersionReviewDialog):
            choice = dialog.findChild(QComboBox, "visit_version")
            reason = dialog.findChild(QLineEdit, "visit_version_reason")
            caption = ["Assign version", "Assign to 4 visits", "Clear assignment"][stage]
            if stage == 1:
                find_button(dialog, "Select unassigned").click()
            choice.setCurrentIndex(
                choice.findData(version.version_id) if stage < 2
                else choice.findText("No version assigned")
            )
            reason.setText("Checked the session log.")
            find_button(dialog, caption).click()
        else:
            assert before in [label.text() for label in dialog.findChildren(QLabel)]
            find_button(dialog, "Review visits…").click()
            assert after in [label.text() for label in dialog.findChildren(QLabel)]
            manual_count = dialog.findChild(QPushButton, "show_version_manual_visits")
            assert manual_count.text() == f"{(1, 5, 4)[stage]} manually assigned…"
            dialog.resize(dialog.minimumSize())
            QApplication.processEvents()
            assert_visible_children_within_parent(dialog, allow_scroll_content=True)
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", interact)
    monkeypatch.setattr(QMessageBox, "warning", fail_on_warning)
    controller._apply_theme_mode(theme_mode)
    try:
        for index, labels in enumerate(expected):
            stage = index
            before, after = labels
            window._study_versions.show_history()
    finally:
        controller._apply_theme_mode(controller.load_theme_mode())


def test_history_manual_roster_follows_selected_and_archived_version(
    qtbot, controller, tmp_path, monkeypatch,
):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QTableWidget

    from fpvs_studio.core.study_versions import StudyVersion
    from fpvs_studio.core.study_visit_versions import VisitVersionDecision
    from fpvs_studio.gui import study_versions
    from fpvs_studio.runtime.study_handoff import ReviewableVisitVersion

    _, window = open_created_project(controller, qtbot, tmp_path, "Visit roster")
    history = window._study_versions
    previous_title = "Previous recognition choices and matched practice materials"
    previous = StudyVersion("older", "2026-12-11T07:45:00Z", previous_title, "", (), archived=True)
    current = StudyVersion("later", "2026-12-12T07:45:00Z", "Updated instructions", "", ())
    old = VisitVersionDecision(1, "older", "Version 1", "Session log", "2026-12-21")
    new = VisitVersionDecision(2, "later", "Version 2", "Session log", "2026-12-21")
    reviewable = [
        ReviewableVisitVersion("d", "010", None, "Baseline", old),
        ReviewableVisitVersion("c", "007", 2, "Afternoon", old),
        ReviewableVisitVersion("b", "007", 2, "Morning", old),
        ReviewableVisitVersion("a", "006", 1, "First", new),
    ]
    monkeypatch.setattr(history, "_work", lambda _label, load: load())
    monkeypatch.setattr(study_versions, "list_versions", lambda _root: [previous, current])
    monkeypatch.setattr(study_versions, "read_visit_version_decisions", lambda _root: {"b": old})
    monkeypatch.setattr(study_versions, "reviewable_visit_versions", lambda _root: reviewable)
    monkeypatch.setattr(
        study_versions, "research_visits_by_version", lambda _root: {"later": {"004 · 1"}},
    )

    def interact(dialog):
        qtbot.addWidget(dialog)
        dialog.show()
        dialog.activateWindow()
        QApplication.processEvents()
        rows = dialog.findChild(QListWidget)
        recorded = dialog.findChild(QLabel, "version_recorded_visit_count")
        drill_down = dialog.findChild(QPushButton, "show_version_manual_visits")
        assert recorded.text() == "1 recorded visit"
        assert drill_down.text() == "1 manually assigned…"
        qtbot.keyClick(drill_down, Qt.Key.Key_Space)
        table = dialog.findChild(QTableWidget, "version_assigned_visits")
        assert table.isVisible() and not rows.isVisible()
        assert table.rowCount() == 1 and table.item(0, 0).text() == "006"
        qtbot.keyClick(table, Qt.Key.Key_Escape)
        qtbot.waitUntil(rows.isVisible)
        assert rows.currentRow() == 0
        assert drill_down.hasFocus()
        QApplication.sendPostedEvents()

        dialog.findChild(QCheckBox).setChecked(True)
        rows.setCurrentRow(1)
        assert recorded.text() == "0 recorded visits"
        assert drill_down.text() == "3 manually assigned…"
        drill_down.click()
        for size in (dialog.size(), dialog.minimumSize()):
            dialog.resize(size)
            QApplication.processEvents()
            assert dialog.size() == size
            assert_visible_children_within_parent(dialog, allow_scroll_content=True)
        table = next(table for table in dialog.findChildren(QTableWidget) if table.isVisible())
        assert [
            (table.item(row, 0).text(), table.item(row, 1).text())
            for row in range(table.rowCount())
        ] == [
            ("007", "Visit 2 · Afternoon"),
            ("007", "Visit 2 · Morning"),
            ("010", "Visit number unavailable · Baseline"),
        ]
        back_button = next(button for button in dialog.findChildren(QPushButton)
                           if button.text() == "Back to version details" and button.isVisible())
        back_button.click()
        assert rows.currentRow() == 1 and "Archived" in rows.currentItem().text()
        assert recorded.isVisible() and drill_down.hasFocus()
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(QDialog, "exec", interact)
    history.show_history()


def test_history_archives_older_version_and_can_unarchive_it(
    qtbot, controller, tmp_path, monkeypatch,
):
    from dataclasses import replace

    from fpvs_studio.core.study_versions import StudyVersion
    from fpvs_studio.gui import study_versions

    _, window = open_created_project(controller, qtbot, tmp_path, "Review")
    initial = StudyVersion("first", "2026-12-12T07:45:00Z", "Pilot", "", ())
    latest = StudyVersion("current", "2026-12-13T07:45:00Z", "Current", "", ())
    versions = [initial, latest]
    changes = []

    def set_archived(_root, version_id, *, archived):
        changes.append((version_id, archived))
        versions[0] = replace(versions[0], archived=archived)

    def interact(dialog):
        qtbot.addWidget(dialog)
        dialog.show()
        QApplication.processEvents()
        versions_list = dialog.findChild(QListWidget)
        toggle = next(box for box in dialog.findChildren(QCheckBox)
                      if box.text().startswith("Show archived"))
        archive = next(button for button in dialog.findChildren(QPushButton)
                       if button.accessibleName() == "Archive version")
        label = dialog.findChild(QLabel, "version_archive_feedback")
        if not changes:
            assert not archive.isEnabled()
            assert not toggle.isEnabled()
            versions_list.setCurrentRow(1)
            assert archive.isEnabled()
            archive.click()
            assert label.text() == "Version 1 archived"
            assert versions_list.currentRow() == 0 and not archive.isEnabled()
        assert versions_list.item(1).isHidden()
        assert toggle.text() == "Show archived (1)"
        toggle.setChecked(True)
        versions_list.setCurrentRow(1)
        assert "Archived" in versions_list.item(1).text()
        assert versions_list.item(1).text().startswith("Version 1")
        assert archive.text() == "Unarchive"
        assert next(button for button in dialog.findChildren(QPushButton)
                    if button.text() == "Open read-only…").isEnabled()
        assert next(button for button in dialog.findChildren(QPushButton)
                    if button.text() == "Restore…").isEnabled()
        for size in (dialog.size(), dialog.minimumSize()):
            dialog.resize(size)
            QApplication.processEvents()
            assert dialog.size() == size
            assert_visible_children_within_parent(dialog, allow_scroll_content=True)
        if len(changes) == 1 and reopen:
            archive.click()
            assert label.text() == "Version 1 unarchived"
            assert not versions_list.item(1).isHidden()
            assert not toggle.isChecked() and not toggle.isEnabled()
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(study_versions, "list_versions", lambda _root: versions[:])
    monkeypatch.setattr(study_versions, "set_version_archived", set_archived)
    monkeypatch.setattr(QDialog, "exec", interact)
    reopen = False
    window._study_versions.show_history()
    reopen = True
    window._study_versions.show_history()
    assert changes == [("first", True), ("first", False)]


@pytest.mark.parametrize("reduce_motion", [False, True])
def test_review_selects_unassigned_visits_and_updates_only_the_selection(
    qtbot, monkeypatch, reduce_motion,
):
    from PySide6.QtCore import QAbstractAnimation, Qt
    from PySide6.QtWidgets import QComboBox

    from fpvs_studio.core.study_visit_versions import VisitVersionDecision
    from fpvs_studio.gui import components
    from fpvs_studio.gui.visit_version_review_dialog import VisitVersionReviewDialog
    from fpvs_studio.runtime.study_handoff import ReviewableVisitVersion

    app = QApplication.instance()
    original_preference = bool(app.property("studioReduceMotion"))
    components.apply_studio_reduce_motion(app, reduce_motion)
    monkeypatch.setattr(components, "_system_motion_enabled", lambda: True)
    parent = QDialog()
    previous = VisitVersionDecision(4, "before", "Version 1", "Existing log", "2026-12-21")
    visits = [
        ReviewableVisitVersion("1000", "1000", 1, "c", None),
        ReviewableVisitVersion("10-3", "10", 3, "a", None),
        ReviewableVisitVersion("11", "11", 1, "b", previous),
        ReviewableVisitVersion("10-2", "10", 2, "a", None),
    ]
    calls = []

    def save(expected, version_id, reason):
        calls.append((expected, version_id, reason))
        return {
            key: VisitVersionDecision(i, version_id, "Version 2", reason, "2026-12-21")
            for i, key in enumerate(expected, 10)
        }

    try:
        dialog = VisitVersionReviewDialog(parent, visits, [("latest", "Version 2")], save)
        qtbot.addWidget(parent)
        qtbot.addWidget(dialog)
        dialog.show()
        QApplication.processEvents()
        rows = dialog.findChild(QListWidget)
        count = dialog.findChild(QLabel, "visit_version_selection_count")
        choice = dialog.findChild(QComboBox, "visit_version")
        reason = dialog.findChild(QLineEdit, "visit_version_reason")
        buttons = {button.text(): button for button in dialog.findChildren(QPushButton)}
        assert rows.item(2).text().startswith("Participant 11")
        assert rows.item(3).text().startswith("Participant 1000")

        rows.setFocus()
        qtbot.keyClick(rows, Qt.Key.Key_Down, modifier=Qt.KeyboardModifier.ShiftModifier)
        assert count.text() == "2 selected"
        buttons["Clear selection"].click()
        assert count.text() == "0 selected" and not buttons["Assign version"].isEnabled()
        rows.setCurrentRow(2)
        assert count.text() == "1 selected · 1 already assigned"
        buttons["Select unassigned"].click()
        assert rows.currentRow() == 0 and count.text() == "3 selected"
        assert [rows.row(item) for item in rows.selectedItems()] == [0, 1, 3]
        animations = count.findChildren(QAbstractAnimation)
        assert animations
        assert any(animation.state() == QAbstractAnimation.State.Running
                   for animation in animations) is not reduce_motion
        choice.setCurrentIndex(choice.findData("latest"))
        reason.setText("Confirmed against the paper log.")
        action = buttons["Assign version"]
        assert action.text() == "Assign to 3 visits" and action.isEnabled()
        action.click()
        assert "Version 1 · Manually assigned" in rows.item(2).text()
        assert count.text() == "3 selected · 3 already assigned"
        assert calls == [({"10-2": None, "10-3": None, "1000": None}, "latest",
                          "Confirmed against the paper log.")]
    finally:
        components.apply_studio_reduce_motion(app, original_preference)
