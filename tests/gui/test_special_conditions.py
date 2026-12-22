"""Verify the Specialized Paradigms menu and Explicit detection editor in Setup."""

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QWidget
from tests.gui.helpers import assert_visible_children_within_parent

from fpvs_studio.core.special_conditions import ExplicitDetection, detection_trials
from fpvs_studio.gui.condition_timing_table import ConditionTimingTable
from fpvs_studio.gui.design_system import contrast_ratio, resolve_studio_theme
from fpvs_studio.gui.detection_markers_dialog import DetectionMarkersDialog
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.review_flow_model import build_flow
from fpvs_studio.gui.setup_wizard_page import SetupWizardPage
from fpvs_studio.gui.special_condition_dialog import ExplicitDetectionDialog
from fpvs_studio.gui.window_helpers import _launcher_readiness_report


@pytest.mark.parametrize("size", [(720, 520), (810, 610)])
@pytest.mark.parametrize("color", ["#f3f6f8", "#202124"])
def test_editor_bounds_and_recovery(qtbot, color, size):
    parent = QWidget()
    qtbot.addWidget(parent)
    palette = QPalette(parent.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(color))
    parent.setPalette(palette)
    dialog = ExplicitDetectionDialog(parent)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    QApplication.processEvents()
    assert (dialog.palette().color(QPalette.ColorRole.Window).lightness() < 128) == (
        color == "#202124"
    )
    theme = resolve_studio_theme(dialog.palette())
    for field in dialog.numbers.values():
        hint = field.palette().placeholderText().color()
        assert hint.alpha() == 255
        assert contrast_ratio(hint.name(), field.palette().base().color().name()) >= 4.5
    caption = next(item for item in dialog.findChildren(QLabel) if item.text() == "Total trials")
    assert contrast_ratio(caption.palette().windowText().color().name(), color) >= 4.5
    image = dialog.preview.grab().toImage()
    scale = image.devicePixelRatio()
    assert any(
        image.pixelColor(x, int(26 * scale)).name() == theme.surface_alt.lower()
        for x in range(image.width())
    )
    assert dialog.design == ExplicitDetection(trial_seed=dialog.design.trial_seed)
    assert "340 base" in dialog.summary.text()
    assert dialog.marker_summary.text() == "Start and oddballs"
    assert dialog.preview.isVisible()
    assert dialog.width() == size[0] and dialog.height() == size[1]
    assert_visible_children_within_parent(dialog)
    dialog.numbers["trials"].setText("41")
    assert dialog.design.target_trials == 20
    assert dialog.order_preview.next.isVisible()
    dialog.numbers["trials"].setText("19")
    assert not dialog.apply.isEnabled()
    QApplication.processEvents()
    assert "cannot exceed" in dialog.error.text()
    assert contrast_ratio(dialog.error.palette().windowText().color().name(), color) >= 4.5
    assert dialog.preview.isVisible() and dialog.order_preview.hint.isVisible()
    assert "19" in dialog.order_preview.hint.text()
    dialog.numbers["trials"].setText("20")
    dialog.numbers["images_per_trial"].setText("3")
    assert not dialog.apply.isEnabled()
    assert dialog.position_hint.isVisible()
    assert "3" in dialog.position_hint.text()
    assert len(dialog.order_preview.order) == 20
    dialog.numbers["oddball_position"].setText("2")
    dialog.options["keyboard"].setChecked(False)
    dialog.options["mouse"].setChecked(False)
    assert not dialog.apply.isEnabled()
    dialog.options["gamepad"].setChecked(True)
    before = dialog.order_preview.order
    dialog.question.setText("   ")
    assert not dialog.apply.isEnabled()
    assert dialog.preview.isVisible() and dialog.order_preview.order == before
    assert dialog.design is None and not dialog.order_preview.shuffle.isEnabled()
    dialog.question.setText("Did you see the target?")
    assert dialog.design.gamepad and dialog.apply.isEnabled()
    assert_visible_children_within_parent(dialog)


@pytest.mark.parametrize("size", [(420, 300), (460, 340)])
@pytest.mark.parametrize("color", ["#f3f6f8", "#202124"])
def test_detection_marker_editor_layout_and_collision(qtbot, color, size):
    parent = QWidget()
    qtbot.addWidget(parent)
    palette = QPalette(parent.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(color))
    parent.setPalette(palette)
    dialog = DetectionMarkersDialog(
        parent, None, occupied_codes={100, 101},
        condition_code=3, target_code=100, target_position=5,
    )
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    assert dialog.codes is None and not dialog.fields["trial_start_code"].isEnabled()
    assert any("Oddball image 100" in label.text() for label in dialog.findChildren(QLabel))
    qtbot.mouseClick(dialog.every_image, Qt.MouseButton.LeftButton)
    assert dialog.codes.codes == (102, 103, 104)
    assert "image 5" in dialog.hint.text()

    start = dialog.fields["trial_start_code"]
    start.setValue(101)
    assert not dialog.apply_button.isEnabled()
    assert "already assigned" in dialog.error.text()
    QApplication.processEvents()
    captions = [
        item for item in dialog.findChildren(QLabel) if item.buddy() in dialog.fields.values()
    ]
    assert len(captions) == 3
    for label in (*captions, dialog.error):
        assert contrast_ratio(label.palette().windowText().color().name(), color) >= 4.5
    assert (dialog.width(), dialog.height()) == size
    assert_visible_children_within_parent(dialog)
    start.setValue(99)
    assert dialog.apply_button.isEnabled()
    qtbot.mouseClick(dialog.apply_button, Qt.MouseButton.LeftButton)
    assert dialog.codes.codes == (99, 103, 104)


def test_detection_marker_draft_apply_cancel_and_reopen(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = ExplicitDetectionDialog(parent, condition_code=3)
    qtbot.addWidget(dialog)
    dialog.show()

    def edit(accept: bool):
        sub = dialog.findChild(DetectionMarkersDialog)
        assert sub is not None
        sub.every_image.setChecked(True)
        if accept:
            sub.apply_button.click()
        else:
            sub.reject()

    QTimer.singleShot(0, lambda: edit(False))
    dialog.event_markers.click()
    assert dialog.design.event_markers is None
    QApplication.processEvents()
    QTimer.singleShot(0, lambda: edit(True))
    dialog.event_markers.click()
    assert dialog.design.event_markers.codes == (101, 102, 103)
    assert dialog.marker_summary.text() == "Every image"
    reopened = ExplicitDetectionDialog(parent, dialog.design, condition_code=3)
    qtbot.addWidget(reopened)
    assert reopened.design.event_markers == dialog.design.event_markers


def test_design_fields_accept_only_typed_or_pasted_digits(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = ExplicitDetectionDialog(parent)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    initial = dialog.design
    action_rect = dialog.apply.geometry()
    for key, field in dialog.numbers.items():
        assert isinstance(field, QLineEdit)
        field.setFocus()
        field.selectAll()
        qtbot.keyClicks(field, "word+-.")
        assert field.text() == field.selectedText() and dialog.design == initial
        qtbot.keyClick(field, Qt.Key.Key_Up)
        assert dialog.design == initial
        field.clear()
        QApplication.processEvents()
        assert dialog.apply.geometry() == action_rect
        assert not dialog.apply.isEnabled() and dialog.design is None
        assert dialog.preview.isVisible() == (key in ("trials", "target_trials"))
        assert dialog.order_preview.hint.isVisible() == dialog.preview.isVisible()
        qtbot.keyClicks(field, str(getattr(initial, key)))
        assert dialog.design == initial

    trials = dialog.numbers["trials"]
    # Exercise a paste as one edit without disturbing the workstation clipboard.
    trials.selectAll()
    trials.insert("200 trials")
    assert trials.text() == "40" and dialog.design == initial
    trials.selectAll()
    trials.insert("10000")
    assert dialog.design is None and not dialog.apply.isEnabled()
    assert "1000" in dialog.order_preview.hint.text()
    trials.selectAll()
    trials.insert("1000")
    assert dialog.design.trials == 1000

    dialog.numbers["target_trials"].setText("0")
    assert dialog.design.target_trials == 0
    dialog.numbers["oddball_position"].setText("0")
    assert dialog.design is None and dialog.position_hint.isVisible()
    assert len(dialog.order_preview.order) == 1000
    dialog.numbers["oddball_position"].setText("9")
    assert dialog.apply.isEnabled() and dialog.design.oddball_position == 9


def test_numbered_order_matches_planner_and_retains_shuffle(qtbot, monkeypatch):
    parent = QWidget()
    qtbot.addWidget(parent)
    initial = ExplicitDetection(trials=43, target_trials=11, trial_seed=389)
    dialog = ExplicitDetectionDialog(parent, initial)
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    preview = dialog.order_preview
    assert preview.order == initial.trial_order()
    assert preview.next.isEnabled() and not preview.previous.isEnabled()
    plan = list(detection_trials(initial, ["base"], ["fear"], image_seed=8))
    for start in (0, 40):
        for cell, trial in zip(preview.cells, plan[start:], strict=False):
            assert int(cell.text()) == trial.number
            role = "With oddball" if trial.oddball_position else "All base"
            assert cell.property("trialRole") == ("oddball" if trial.oddball_position else "base")
            assert cell.accessibleName() == f"Trial {trial.number} · {role}"
        if not start:
            preview.next.click()
    assert not preview.next.isEnabled()
    assert preview.cells[3].property("trialRole") is None
    assert not preview.cells[3].text() and not preview.cells[3].toolTip()
    preview.previous.click()
    assert preview.cells[0].text() == "1"

    monkeypatch.setattr("fpvs_studio.gui.special_condition_dialog.randbelow", lambda _: 389)
    preview.shuffle.click()
    changed = preview.order
    assert changed != initial.trial_order() and sum(changed) == 11
    dialog.image_order.setCurrentIndex(dialog.image_order.findData("sequential"))
    dialog.question.setText("Was there a fearful face?")
    assert preview.order == changed
    dialog.trial_order.setCurrentIndex(dialog.trial_order.findData("manual"))
    assert not preview.shuffle.isEnabled()
    assert preview.order == changed
    dialog.trial_order.setCurrentIndex(dialog.trial_order.findData("fixed"))
    assert preview.order == changed
    restored = ExplicitDetection.model_validate_json(dialog.design.model_dump_json())
    assert restored.trial_order() == changed
    dialog.cancel.click()
    assert initial.trial_seed == 389


def test_trial_order_extremes_and_last_page(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = ExplicitDetectionDialog(parent, ExplicitDetection(trials=1000, target_trials=0))
    qtbot.addWidget(dialog)
    dialog.resize(720, 520)
    dialog.show()
    QApplication.processEvents()
    preview = dialog.order_preview
    assert not any(preview.order) and not preview.shuffle.isEnabled()
    for _ in range(24):
        preview.next.click()
    QApplication.processEvents()
    assert preview.cells[-1].text() == "1000"
    assert preview.range_label.text() == "961–1000"
    for widget in (preview.range_label, preview.shuffle, dialog.trial_order):
        assert widget.width() >= widget.sizeHint().width(), widget.text()
    assert preview.cells[-1].width() >= preview.cells[-1].fontMetrics().horizontalAdvance("1000")
    dialog.numbers["target_trials"].setText("1000")
    assert all(preview.order) and not preview.shuffle.isEnabled()
    assert preview.cells[-1].accessibleName() == "Trial 1000 · With oddball"
    assert_visible_children_within_parent(dialog)
    dialog.numbers["target_trials"].setText("7")
    dialog.numbers["trials"].setText("31")
    assert sum(preview.order) == 7 and len(preview.order) == 31
    assert not preview.next.isVisible() and preview.cells[0].text() == "1"
    assert preview.shuffle.isEnabled()


def test_tab_order_and_reshuffle_in_long_study(qtbot):
    parent = QWidget()
    qtbot.addWidget(parent)
    initial = ExplicitDetection(trials=83, question="Was the target present? " * 16)
    dialog = ExplicitDetectionDialog(parent, initial)
    qtbot.addWidget(dialog)
    dialog.resize(720, 520)
    dialog.show()
    QApplication.processEvents()
    preview = dialog.order_preview
    preview.next.click()
    assert dialog.question.toolTip() == initial.question
    assert dialog.question.cursorPosition() == 0
    controls = [
        *dialog.numbers.values(), dialog.options["show_fixation"], dialog.image_order,
        dialog.trial_order, preview.shuffle, preview.previous, preview.next, dialog.question,
        dialog.options["keyboard"], dialog.options["mouse"], dialog.options["gamepad"],
        dialog.gamepad_setup, dialog.cancel, dialog.apply,
    ]
    controls[0].setFocus()
    for current, following in zip(controls, controls[1:], strict=False):
        qtbot.keyClick(current, Qt.Key.Key_Tab)
        assert dialog.focusWidget() is following
    before = preview.order
    qtbot.keyClick(preview.shuffle, Qt.Key.Key_Space)
    assert preview.order != before and preview.start == 40
    assert dialog.design.question == initial.question
    assert_visible_children_within_parent(dialog)


@pytest.mark.parametrize("mixed", [False, True])
def test_add_edit_cancel_and_reopen(qtbot, tmp_path, monkeypatch, mixed):
    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Detection")
    document.update_display_settings(preferred_refresh_hz=60)
    document.update_fixation_settings(show_cross=True)
    if mixed:
        ordinary = document.create_condition(name="Ordinary images")
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="conditions", allow_step_jumps=True)
    step = wizard.condition_setup_step
    QApplication.processEvents()
    button = step.add_special_button
    assert button.isVisible() and button.isEnabled()
    assert button.text() == "Specialized Paradigms"
    assert button.width() >= button.sizeHint().width()
    assert step.add_detection_action in button.menu().actions()
    monkeypatch.setattr(ExplicitDetectionDialog, "exec", lambda self: 0)
    step.add_detection_action.trigger()
    assert len(document.project.conditions) == int(mixed)
    monkeypatch.setattr(ExplicitDetectionDialog, "exec", lambda self: 1)
    step.add_detection_action.trigger()
    QApplication.processEvents()
    key = step.selected_condition_id()
    assert key
    recipe = document.get_condition(key).special_condition
    assert recipe == ExplicitDetection(trial_seed=recipe.trial_seed)
    assert not step.modality_combo.isVisible()
    assert step.edit_detection_button.isVisible()
    assert_visible_children_within_parent(step)
    assert document.project.settings.fixation_task.show_cross
    edited = ExplicitDetection(trials=20, target_trials=5, images_per_trial=7, trial_seed=23,
                               oddball_position=4, show_fixation=True, gamepad=True,
                               question="Was a face smiling?", shuffle_images=False)

    def apply_edit(dialog):
        dialog.design = edited
        return 1

    monkeypatch.setattr(ExplicitDetectionDialog, "exec", apply_edit)
    step.edit_detection_button.click()
    assert document.get_condition(key).special_condition == edited
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    assert reopened.get_condition(key).special_condition == edited
    assert reopened.project.schema_version.value == "1.18.0"
    report = _launcher_readiness_report(reopened, refresh_hz=60)
    assert report.status_label == "Missing Required Assets"
    table = ConditionTimingTable(reopened)
    qtbot.addWidget(table)
    assert table.cycle_spins[key].text() == "20 trials"
    assert not table.cycle_spins[key].isEnabled()
    assert table.duration_labels[key].text() == "23.333333 s"
    if mixed:
        assert reopened.get_condition(ordinary).special_condition is None
        assert table.cycle_spins[ordinary].isEnabled()
    flow = build_flow(reopened.project)
    rows = [row for group in flow.groups for row in group.rows if row.condition_id == key]
    assert len(rows) == 1
    assert "20 × 7" in rows[0].stream.detail
    assert edited.question in rows[0].stream.tooltip
    clone = reopened.duplicate_condition(key)
    assert reopened.get_condition(clone).special_condition == edited


def test_timing_rate_edit_preserves_detection_trials_beside_editable_cycles(qtbot, tmp_path):
    from fpvs_studio.core.condition_timing import resolve_condition_stream_timing

    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Mixed timing")
    document.update_display_settings(preferred_refresh_hz=60)
    recipe = ExplicitDetection(trial_seed=311)
    detection = document.create_condition(special=recipe)
    ordinary = document.create_condition(name="Ordinary")
    wizard = SetupWizardPage(document)
    qtbot.addWidget(wizard)
    wizard.resize(1120, 820)
    wizard.show()
    wizard.open_wizard(step_key="timing", allow_step_jumps=True)
    QApplication.processEvents()
    table = wizard.condition_timing_table
    assert table.duration_labels[detection].text() == "60 s"
    assert table.cycle_spins[detection].text() == "40 trials"
    assert not table.cycle_spins[detection].isEnabled()
    assert table.cycle_spins[ordinary].isEnabled()
    table.shared_frequency_spin.setValue(5)
    table.cycle_spins[ordinary].setValue(30)
    assert table.duration_labels[detection].text() == "72 s"
    assert table.duration_labels[ordinary].text() == "30 s"
    assert table.apply_pending_edits(), table.error_label.text()
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    target = reopened.get_condition(detection)
    assert target.special_condition == recipe
    timing = resolve_condition_stream_timing(reopened.project, target, 60)
    assert (timing.total_stimuli, timing.total_frames) == (360, 4320)
    other = resolve_condition_stream_timing(reopened.project, reopened.get_condition(ordinary), 60)
    assert other.total_oddball_cycles == 30


def test_gamepad_setup_verifies_both_buttons_before_saving(qtbot, monkeypatch):
    from fpvs_studio.gui import gamepad_dialog as gui

    parent = QWidget()
    qtbot.addWidget(parent)
    device = gui.Gamepad(0, "Logitech", "test", 10)
    devices = []
    monkeypatch.setattr(gui, "xinput_gamepads", lambda: [])
    monkeypatch.setattr(gui, "connected_gamepads", lambda: devices.copy())
    monkeypatch.setattr(gui.GamepadDialog, "isActiveWindow", lambda _: True)
    saved = []
    monkeypatch.setattr(gui, "save_mapping", saved.append)
    dialog = gui.GamepadDialog(parent)
    qtbot.addWidget(dialog)
    assert not dialog.picker.isEnabled() and not dialog.reset.isEnabled()
    devices.append(device)
    dialog._refresh()
    assert dialog.picker.isEnabled() and dialog.reset.isEnabled()
    dialog.timer.stop()
    dialog.show()
    for mask in (1, 0, 1, 1, 0, 1, 0, 4, 0, 4, 0, 1, 0, 4):
        assert not dialog.save.isEnabled()
        monkeypatch.setattr(gui.Gamepad, "read", lambda _, value=mask: value)
        dialog._poll()
    assert dialog.save.isEnabled()
    dialog.save.click()
    assert len(saved) == 1 and (saved[0].yes, saved[0].no) == (1, 3)


@pytest.mark.parametrize("mixed", [False, True])
def test_saved_detection_project_reaches_session_launcher(qtbot, tmp_path, monkeypatch, mixed):
    from PIL import Image

    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Pilot")
    document.update_display_settings(preferred_refresh_hz=60)
    special = document.create_condition(special=ExplicitDetection())
    conditions = [special]
    if mixed:
        conditions.append(document.create_condition(name="Ordinary"))
    for role in ("base", "oddball"):
        source = tmp_path / role
        source.mkdir()
        for index in range(4):
            Image.new("RGB", (64, 64), (index, 1, int(role == "base"))).save(
                source / f"{role}-{index}.png",
            )
        for key in conditions:
            document.import_condition_stimulus_folder(key, role=role, source_dir=source)
    document.save()
    reopened = ProjectDocument.open_existing(document.project_root)
    reopened.set_experiment_test_mode_enabled(True)
    assert _launcher_readiness_report(reopened, refresh_hz=60).status_label.startswith("Ready")
    plan = reopened.compile_session(refresh_hz=60)
    launches = []

    def capture(root, session, **kwargs):
        launches.append((root, session, kwargs["launch_settings"]))
        return object()

    monkeypatch.setattr("fpvs_studio.gui.document.launch_session", capture)
    monkeypatch.setattr(
        "fpvs_studio.runtime.macos_session_process.launch_macos_test_session", capture,
    )
    reopened.launch_compiled_session(plan, participant_number="0", display_index=None)
    (root, session, settings), = launches
    assert root == document.project_root and session is plan
    assert settings.experiment_test_mode and settings.toolbox_handoff_config is None
    assert any(e.run_spec.detection is not None for e in session.ordered_entries())


def test_motion_retargets_and_clears_only_changed_roles(qtbot, monkeypatch):
    from fpvs_studio.gui import detection_motion, special_condition_dialog

    monkeypatch.setattr(detection_motion, "widget_animation_duration", lambda _, ms: ms)
    monkeypatch.setattr(special_condition_dialog, "widget_animation_duration", lambda _, ms: ms)
    monkeypatch.setattr(special_condition_dialog, "randbelow", lambda _: 29)
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = ExplicitDetectionDialog(parent, ExplicitDetection(trials=49, trial_seed=17))
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    marker = dialog.preview.marker
    field = dialog.numbers["oddball_position"]
    assert marker.value == 5
    field.setText("8")
    marker.setCurrentTime(50)
    in_flight = marker.value
    assert 5 < in_flight < 8 and dialog.design.oddball_position == 8
    field.setText("2")
    assert marker.value == pytest.approx(in_flight) and dialog.design.oddball_position == 2
    marker.setCurrentTime(marker.duration())
    assert marker.value == 2
    field.setText("9")
    dialog.numbers["images_per_trial"].setText("99")
    assert marker.value == 9
    field.setText("44")
    assert marker.value == 44  # The compact renderer groups the intervening slots.

    grid = dialog.order_preview
    before = grid.order
    rects = [cell.geometry() for cell in grid.cells]
    qtbot.keyClick(grid.shuffle, Qt.Key.Key_Space)
    grid._highlight.setCurrentTime(150)
    assert grid.order == dialog.design.trial_order()
    for i, cell in enumerate(grid.cells):
        assert cell.geometry() == rects[i]
        assert bool(cell.emphasis) == (before[i] != grid.order[i])
    grid.next.click()
    assert not any(cell.emphasis for cell in grid.cells)
    grid.shuffle.click()
    assert all(cell.emphasis == 0 for cell in grid.cells[9:])
    dialog.reject()
    assert not any(cell.emphasis for cell in grid.cells)


def test_reduce_motion_keeps_comparison_and_settles_mapping(qtbot, monkeypatch):
    from fpvs_studio.gui import components, gamepad_dialog, special_condition_dialog

    app = QApplication.instance()
    original = app.property("studioReduceMotion")
    monkeypatch.setattr(components, "_system_motion_enabled", lambda: True)
    monkeypatch.setattr(special_condition_dialog, "randbelow", lambda _: 29)
    parent = QWidget()
    qtbot.addWidget(parent)
    dialog = ExplicitDetectionDialog(parent, ExplicitDetection(trial_seed=17))
    qtbot.addWidget(dialog)
    dialog.show()
    QApplication.processEvents()
    try:
        components.apply_studio_reduce_motion(app, False)
        duration = components.widget_animation_duration(dialog, 180)
        label = gamepad_dialog._BindingLabel("No", parent)
        label.setWindowFlag(Qt.WindowType.Window)
        label.show()
        label.show_button(3)
        if duration:
            label.progress.setCurrentTime(duration // 2)
            assert 0 < label.progress.value < 0.5
            label.progress.setCurrentTime(duration)
        assert label.progress.value == 0.5
        label.show_button(3, verified=True)
        dialog.numbers["oddball_position"].setText("6")
        components.apply_studio_reduce_motion(app, True)
        assert dialog.preview.marker.value == 6 and label.progress.value == 1
        label.show_button()
        assert label.progress.value == 0
        label.close()
        dialog.numbers["oddball_position"].setText("7")
        assert dialog.preview.marker.value == 7
        grid = dialog.order_preview
        before = grid.order
        grid.shuffle.click()
        assert grid._clear.isActive() and before != grid.order
        assert [bool(cell.emphasis) for cell in grid.cells] == [
            a != b for a, b in zip(before, grid.order, strict=True)
        ]
        grid._clear.timeout.emit()
        assert not any(cell.emphasis for cell in grid.cells)
    finally:
        app.setProperty("studioReduceMotion", original)


def test_manual_trial_swap_across_pages_and_example_isolation(qtbot, monkeypatch):
    parent = QWidget()
    qtbot.addWidget(parent)
    initial = ExplicitDetection(trials=63, target_trials=25, trial_seed=888)
    dialog = ExplicitDetectionDialog(parent, initial)
    qtbot.addWidget(dialog)
    dialog.resize(720, 520)
    dialog.show()
    QApplication.processEvents()
    order = dialog.order_preview
    combo = dialog.trial_order
    assert dialog.image_order.currentText() == "Pseudorandom — same for every participant"
    assert combo.currentText() == dialog.image_order.currentText()
    before = order.order
    combo.setCurrentIndex(combo.findData("manual"))
    assert order.order == before and not order.shuffle.isVisible()
    qtbot.mouseClick(order.cells[0], Qt.MouseButton.LeftButton)
    assert order.cells[0].isChecked() and "trial 1 " in order.guide.text()
    order.next.click()
    other = next(i for i in range(40, 63) if before[i] != before[0])
    qtbot.keyClick(order.cells[other - 40], Qt.Key.Key_Space)
    after = order.order
    assert [i for i in range(63) if before[i] != after[i]] == [0, other]
    assert sum(after) == 25
    assert not order.cells[other - 40].isChecked()
    assert_visible_children_within_parent(dialog)
    saved = ExplicitDetection.model_validate_json(dialog.design.model_dump_json())
    assert saved.trial_order() == after
    combo.setCurrentIndex(combo.findData("new"))
    assert "Example" in order.guide.text()
    monkeypatch.setattr("fpvs_studio.gui.special_condition_dialog.randbelow", lambda _: 33)
    order.shuffle.click()
    assert order.order != before and dialog.design.trial_seed == initial.trial_seed
    combo.setCurrentIndex(combo.findData("fixed"))
    assert order.order == before
    combo.setCurrentIndex(combo.findData("manual"))
    assert order.order == after
    dialog.numbers["trials"].setText("25")
    assert all(order.order)
    dialog.numbers["trials"].setText("63")
    assert order.order == after
    dialog.numbers["target_trials"].setText("0")
    assert not any(order.order) and not any(c.isEnabled() for c in order.cells)
    dialog.numbers["target_trials"].setText("25")
    assert order.order == after
    dialog.cancel.click()
    assert initial.trial_order() == before


def test_order_scope_and_legacy_defaults(qtbot, tmp_path):
    from fpvs_studio.gui.randomization_editor import RandomizationEditor

    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Orders")
    editor = RandomizationEditor(document)
    qtbot.addWidget(editor)
    editor.show()
    combo = editor.mode_combos["stimulus"]
    assert combo.isVisible()
    document.create_condition(special=ExplicitDetection())
    assert combo.isHidden() and "Trial design" in editor.heading_labels["stimulus"].text()
    document.create_condition(name="Ordinary")
    assert combo.isVisible() and "ordinary" in editor.heading_labels["stimulus"].text()
    legacy = ExplicitDetection.model_validate({"shuffle_trials": False, "shuffle_images": True})
    dialog = ExplicitDetectionDialog(editor, legacy, project_image_mode="new")
    qtbot.addWidget(dialog)
    assert [combo.itemText(i) for i in range(combo.count())] == [
        dialog.image_order.itemText(i) for i in range(dialog.image_order.count())
    ]
    assert dialog.image_order.currentData() == "new"
    assert dialog.trial_order.currentData() == "manual"
    assert dialog.order_preview.order == (False, True) * 20
    dialog.trial_order.setCurrentIndex(dialog.trial_order.findData("fixed"))
    dialog.trial_order.setCurrentIndex(dialog.trial_order.findData("manual"))
    assert dialog.order_preview.order == (False, True) * 20


def test_new_detection_draw_reuses_pending_launch_with_fixed_session(qtbot, tmp_path, monkeypatch):
    from fpvs_studio.core.models import RandomizationSeeds

    document = ProjectDocument.create_new(parent_dir=tmp_path, project_name="Order")
    key = document.create_condition(special=ExplicitDetection(image_order="new"))
    document.update_randomization_settings(mode="fixed")
    roots = iter([23, 47])
    monkeypatch.setattr(
        "fpvs_studio.gui.document.generate_randomization_seeds",
        lambda: RandomizationSeeds(condition_order_seed=1, fixation_seed=2,
                                   stimulus_seed=next(roots)),
    )
    one = document.prepare_participant_randomization("0", 1)
    assert one.detection_seed == 23
    assert document.prepare_participant_randomization("0", 1) == one
    document.finish_participant_randomization()
    two = document.prepare_participant_randomization("0", 2)
    assert two.detection_seed == 47 and two.stimulus_seed == one.stimulus_seed
    document.update_condition(key, special_condition=ExplicitDetection())
    assert document.prepare_participant_randomization("0", 2).detection_seed is None


@pytest.mark.parametrize("background", ["#ffffff", "#222222"])
def test_continue_setup_separate_verification(qtbot, monkeypatch, background):
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication, QWidget

    from fpvs_studio.gui import gamepad_dialog as gui

    parent = QWidget()
    qtbot.addWidget(parent)
    palette = QPalette(parent.palette())
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    parent.setPalette(palette)
    device = gui.Gamepad(0, "Logitech Gamepad F310", "sample", 12)
    saved = []
    monkeypatch.setattr(gui, "xinput_gamepads", lambda: [])
    monkeypatch.setattr(gui, "connected_gamepads", lambda: [device])
    monkeypatch.setattr(gui, "save_continue", saved.append)
    monkeypatch.setattr(gui.GamepadDialog, "isActiveWindow", lambda _: True)
    dialog = gui.GamepadDialog(parent, navigation=True)
    qtbot.addWidget(dialog)
    dialog.timer.stop()
    dialog.show()
    for width in (460, 540):
        dialog.resize(width, dialog.sizeHint().height())
        QApplication.processEvents()
        assert_visible_children_within_parent(dialog)
        assert dialog.prompt.height() >= dialog.prompt.heightForWidth(dialog.prompt.width())
    for mask in (4, 0, 4, 4, 0, 1, 0, 4):
        assert not dialog.save.isEnabled()
        monkeypatch.setattr(gui.Gamepad, "read", lambda _, value=mask: value)
        dialog._poll()
    assert dialog.save.isEnabled()
    dialog.save.click()
    assert saved == [gui.ContinueMapping(slot=0, device="sample", button=3)]


@pytest.mark.parametrize("background", ["#ffffff", "#222222"])
def test_continue_setup_only_in_gamepad_settings(qtbot, monkeypatch, tmp_path, background):
    import sys

    from fpvs_studio.gui import settings_dialog
    from fpvs_studio.gui.components import apply_dialog_theme
    from fpvs_studio.runtime import gamepad

    if sys.platform != "win32":
        pytest.skip("Windows gamepad settings")
    monkeypatch.setattr(gamepad, "_path", lambda: tmp_path / "gamepad.json")
    dialog = settings_dialog.AppSettingsDialog(
        fpvs_root_dir=tmp_path, experiment_test_mode_available=True,
    )
    qtbot.addWidget(dialog)
    palette = dialog.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor(background))
    dialog.setPalette(palette)
    apply_dialog_theme(dialog)
    dialog.show()
    assert not hasattr(dialog, "continue_setup")
    assert not dialog.gamepad_panel.isVisible()
    from tests.gui.helpers import select_settings_category

    monkeypatch.setattr("fpvs_studio.gui.gamepad_dialog.connected_gamepads", lambda: [])
    monkeypatch.setattr("fpvs_studio.gui.gamepad_dialog.xinput_gamepads", lambda: [])
    gamepad.save_continue(gamepad.ContinueMapping(slot=15, device="sample", button=32))
    select_settings_category(dialog, "Gamepad & Input")
    for size in [(860, 560), (1000, 680)]:
        dialog.resize(*size)
        QApplication.processEvents()
        panel = dialog.gamepad_panel
        assert panel.isVisible() and panel.roles == ["Continue", "Fixation response"]
        assert "32" in panel.values[0].text() and not panel.change[0].isEnabled()
        assert not panel.test_controller.isEnabled()
        assert_visible_children_within_parent(dialog)
