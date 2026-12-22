"""Detect local displays and edit their Studio roles and new-project defaults."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QDoubleValidator, QGuiApplication, QHideEvent, QScreen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.models import DisplaySettings
from fpvs_studio.core.validation import (
    APPROVED_MONITOR_REFRESH_RATES_HZ,
    nearest_approved_monitor_refresh_rate,
)
from fpvs_studio.gui.components import (
    apply_dialog_theme,
    mark_compact_action,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
)
from fpvs_studio.gui.display_preferences import (
    ProjectDisplayDefaults,
    StudioDisplayPreferences,
    resolve_studio_screen,
    studio_screen_key,
)
from fpvs_studio.gui.monitor_selection_dialog import monitor_display_name, windows_display_label
from fpvs_studio.gui.workers import BackgroundTask
from fpvs_studio.runtime.display_mode import DisplayModeError
from fpvs_studio.runtime.macos_display import query_macos_display_mode, query_macos_monitors
from fpvs_studio.runtime.windows_display import (
    query_windows_monitor_choices,
    windows_60_hz_refresh_label,
)

_DISPLAY_VALUE_WIDTH = 132
_DISPLAY_CHOOSER_WIDTH = 286
_DISPLAY_ACTION_WIDTH = 188
_DISPLAY_ACTION_HEIGHT = 36


@dataclass(frozen=True)
class DetectedDisplay:
    device: str
    label: str
    width: int
    height: int
    hz: float | None
    variable: bool = False
    primary: bool = False
    desktop_origin: tuple[int, int] | None = None

    @property
    def display_name(self) -> str:
        return f"{self.label} (System primary)" if self.primary else self.label


def detect_displays() -> tuple[DetectedDisplay, ...]:
    """Read OS-reported modes without opening a presentation window."""
    displays = []
    if sys.platform == "win32":
        for index, monitor in enumerate(query_windows_monitor_choices()):
            mode = monitor.mode
            hz = (windows_60_hz_refresh_label(mode.hz, mode.signal_refresh_hz) or mode.hz
                  if mode is not None else None)
            displays.append(DetectedDisplay(
                monitor.device_name, monitor_display_name(monitor, index),
                monitor.pixel_width, monitor.pixel_height, hz,
                mode is not None and mode.dynamic_refresh_enabled, monitor.primary,
                desktop_origin=(monitor.x, monitor.y),
            ))
    elif sys.platform == "darwin":
        for index, monitor in enumerate(query_macos_monitors()):
            try:
                mode_mac = query_macos_display_mode(monitor.display_id)
            except DisplayModeError:
                mode_mac = None
            displays.append(DetectedDisplay(
                monitor.device_name, monitor_display_name(monitor, index),
                monitor.pixel_width, monitor.pixel_height,
                mode_mac.hz if mode_mac is not None else None,
                mode_mac is not None and mode_mac.variable_refresh_enabled, monitor.primary,
            ))
    return tuple(displays)


def _heading(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    mark_text_role(label, "sectionTitle")
    return label


class _StudioDisplayPreview(QFrame):
    """A windowed placement cue that leaves input with Settings."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Studio display preview")
        self.setProperty("sectionCard", "true")
        self.setFixedSize(306, 92)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(4)
        layout.addWidget(_heading("Studio display preview", self))
        self.display_name = QLabel(self)
        self.display_name.setTextFormat(Qt.TextFormat.PlainText)
        self.display_name.setWordWrap(True)
        layout.addWidget(self.display_name, 1)
        apply_dialog_theme(self)

    def show_on(self, screen: QScreen, label: str) -> None:
        self.display_name.setText(label)
        area = screen.availableGeometry()
        self.move(QPoint(
            max(area.left(), area.right() - self.width() - 16),
            max(area.top(), area.bottom() - self.height() - 16),
        ))
        self.show()


class DisplaySettingsPage(QWidget):
    def __init__(
        self, preferences: StudioDisplayPreferences,
        on_save: Callable[[StudioDisplayPreferences], None] | None, parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("settings_display_page")
        self._saved = preferences
        self._on_save = on_save
        self._detected: tuple[DetectedDisplay, ...] = ()
        self._task: BackgroundTask | None = None
        self._started = False
        self._preview: _StudioDisplayPreview | None = None
        self._topology_refresh = QTimer(self)
        self._topology_refresh.setSingleShot(True)
        self._topology_refresh.setInterval(150)
        self._topology_refresh.timeout.connect(self._refresh_topology)
        app = QGuiApplication.instance()
        if isinstance(app, QGuiApplication):
            app.screenAdded.connect(self._schedule_topology_refresh)
            app.screenRemoved.connect(self._schedule_topology_refresh)
            app.primaryScreenChanged.connect(self._schedule_topology_refresh)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        inventory = QVBoxLayout()
        inventory.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(_heading("Connected displays", self), 1)
        self.detect_button = self._action("Refresh list", "detect_displays")
        self.detect_button.setToolTip("Read the currently connected displays and their modes.")
        self.detect_button.clicked.connect(self._detect)
        header.addWidget(self.detect_button)
        self.identify_button = self._action("Windows Display settings", "identify_windows_displays")
        self.identify_button.setToolTip("Open System > Display, then select Identify.")
        self.identify_button.clicked.connect(self._open_windows_display_settings)
        self.identify_button.setVisible(sys.platform == "win32")
        header.addWidget(self.identify_button)
        inventory.addLayout(header)
        self.displays = QTableWidget(0, 3, self)
        self.displays.setObjectName("settings_connected_displays")
        self.displays.setAccessibleName("Connected displays and reported modes")
        self.displays.setHorizontalHeaderLabels(["Display", "Resolution", "Reported refresh rate"])
        table_header = self.displays.horizontalHeader()
        table_header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        table_header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.displays.verticalHeader().hide()
        self.displays.verticalHeader().setDefaultSectionSize(26)
        self.displays.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.displays.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.displays.hide()
        inventory.addWidget(self.displays)
        self.detection_status = self._status()
        inventory.addWidget(self.detection_status)
        layout.addLayout(inventory)

        roles = self._section(layout, "Display assignments")
        self.studio_combo = self._combo("studio_display", "Studio display")
        self.experiment_combo = self._combo("experiment_display", "Experiment display")
        self.studio_combo.setToolTip("Where Studio opens its windows.")
        self.experiment_combo.setToolTip("Preselected when you confirm the experiment display.")
        for display_combo in (self.studio_combo, self.experiment_combo):
            display_combo.setFixedWidth(_DISPLAY_CHOOSER_WIDTH)
        self.preview_toggle = QCheckBox("Show preview", self)
        self.preview_toggle.setObjectName("settings_preview_studio_display")
        self.preview_toggle.setAccessibleName("Show Studio display preview")
        self.preview_toggle.setToolTip("Show a small window on the selected Studio display.")
        roles.addRow(
            self._field_label("Studio display", self.studio_combo),
            self._control_row(self.studio_combo, self.preview_toggle),
        )
        roles.addRow(
            self._field_label("Experiment display", self.experiment_combo), self.experiment_combo,
        )
        self._fill_choices(
            self.studio_combo, "System default", self._studio_displays(),
            preferences.studio_display,
        )
        self._fill_choices(
            self.experiment_combo, "Choose at launch", (), preferences.experiment_display,
        )

        defaults = self._section(layout, "New project defaults")
        self.use_defaults = QCheckBox("Apply these settings to new projects", self)
        self.use_defaults.setObjectName("settings_apply_project_display_defaults")
        defaults.addRow(self.use_defaults)
        resolution = QWidget(self)
        resolution_layout = QHBoxLayout(resolution)
        resolution_layout.setContentsMargins(0, 0, 0, 0)
        resolution_layout.setSpacing(6)
        resolution_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.width_spin = self._pixels("project_display_width", "Resolution width")
        self.height_spin = self._pixels("project_display_height", "Resolution height")
        resolution_layout.addWidget(self.width_spin)
        resolution_layout.addWidget(QLabel("×", resolution))
        resolution_layout.addWidget(self.height_spin)
        resolution_layout.addStretch(1)
        defaults.addRow(self._field_label("Resolution", self.width_spin), resolution)
        self.refresh_combo = self._combo("project_display_rate", "Project refresh rate")
        self.refresh_combo.setFixedWidth(_DISPLAY_VALUE_WIDTH)
        self.refresh_combo.addItem("60 Hz (default)")
        for hz in APPROVED_MONITOR_REFRESH_RATES_HZ:
            self.refresh_combo.addItem(f"{hz:g} Hz", hz)
        refresh_row = QWidget(self)
        refresh_layout = QHBoxLayout(refresh_row)
        refresh_layout.setContentsMargins(0, 0, 0, 0)
        refresh_layout.setSpacing(8)
        refresh_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        refresh_layout.addWidget(self.refresh_combo)
        self.use_detected_button = self._action("Use detected mode", "use_detected_display_mode")
        self.use_detected_button.clicked.connect(self._use_detected_mode)
        refresh_layout.addWidget(self.use_detected_button)
        refresh_layout.addStretch(1)
        defaults.addRow(self._field_label("Refresh rate", self.refresh_combo), refresh_row)

        self.screen_width_edit = QLineEdit(self)
        self.screen_width_edit.setObjectName("project_display_width_cm")
        self.screen_width_edit.setAccessibleName("Screen width in centimeters")
        self.screen_width_edit.setPlaceholderText("Optional")
        self.screen_width_edit.setProperty("displaySettingsField", "true")
        self.screen_width_edit.setFixedWidth(_DISPLAY_VALUE_WIDTH)
        self._width_validator = QDoubleValidator(1.0, 500.0, 2, self.screen_width_edit)
        self._width_validator.setNotation(QDoubleValidator.Notation.StandardNotation)
        self.screen_width_edit.setValidator(self._width_validator)
        measure_hint = QLabel("Measure inside the bezel.", self)
        mark_text_role(measure_hint, "supporting")
        self.screen_width_edit.setToolTip(
            "Measure the visible width of the experiment display, excluding the bezel."
        )
        defaults.addRow(
            self._field_label("Screen width", self.screen_width_edit),
            self._control_row(self.screen_width_edit, QLabel("cm", self), measure_hint),
        )
        layout.addStretch(1)

        self.footer = QWidget(self)
        actions = QHBoxLayout(self.footer)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(12)
        self.save_status = self._status()
        actions.addWidget(self.save_status, 1)
        actions.addStretch(1)
        self.save_button = QPushButton("Save display settings", self.footer)
        self.save_button.setObjectName("settings_save_display_preferences")
        self.save_button.setAutoDefault(False)
        mark_compact_action(self.save_button)
        mark_primary_action(self.save_button)
        self.save_button.setFixedSize(_DISPLAY_ACTION_WIDTH, _DISPLAY_ACTION_HEIGHT)
        self.save_button.clicked.connect(self._save)
        actions.addWidget(self.save_button)

        saved = preferences.project_defaults
        initial = saved or DisplaySettings()
        self.width_spin.setValue(initial.screen_width_px)
        self.height_spin.setValue(initial.screen_height_px)
        saved_rate_index = self.refresh_combo.findData(initial.preferred_refresh_hz)
        self.refresh_combo.setCurrentIndex(max(0, saved_rate_index))
        if saved is not None and saved.screen_width_cm is not None:
            text = self._width_validator.locale().toString(saved.screen_width_cm, 'f', 2)
            self.screen_width_edit.setText(text)
        self.use_defaults.setChecked(saved is not None)
        self.studio_combo.currentIndexChanged.connect(self._update_preview)
        self.preview_toggle.toggled.connect(self._update_preview)
        self.use_defaults.toggled.connect(self._sync_controls)
        for combo in (self.studio_combo, self.experiment_combo, self.refresh_combo):
            combo.currentIndexChanged.connect(self._sync_controls)
        self.width_spin.valueChanged.connect(self._sync_controls)
        self.height_spin.valueChanged.connect(self._sync_controls)
        self.screen_width_edit.textChanged.connect(self._sync_controls)
        self._sync_controls()
        self._update_preview()

    def _control_row(self, *widgets: QWidget) -> QWidget:
        row = QWidget(self)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        layout.setSpacing(8)
        for widget in widgets:
            layout.addWidget(widget)
        layout.addStretch(1)
        return row

    def _action(self, title: str, name: str) -> QPushButton:
        action = QPushButton(title, self)
        action.setObjectName(name)
        action.setAutoDefault(False)
        mark_secondary_action(action)
        mark_compact_action(action)
        action.setFixedSize(_DISPLAY_ACTION_WIDTH, _DISPLAY_ACTION_HEIGHT)
        return action

    def _status(self) -> QLabel:
        label = QLabel(self)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        label.hide()
        mark_text_role(label, "supporting")
        return label

    def _section(self, layout: QVBoxLayout, title: str) -> QFormLayout:
        section = QVBoxLayout()
        section.setSpacing(6)
        section.addWidget(_heading(title, self))
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(6)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        section.addLayout(form)
        layout.addLayout(section)
        return form

    def _field_label(self, title: str, field: QWidget) -> QLabel:
        label = QLabel(title, self)
        label.setMinimumWidth(108)
        label.setBuddy(field)
        return label

    def _combo(self, name: str, accessible_name: str) -> QComboBox:
        combo = QComboBox(self)
        combo.setObjectName(name)
        combo.setAccessibleName(accessible_name)
        combo.setProperty("displaySettingsField", "true")
        return combo

    def _pixels(self, name: str, accessible_name: str) -> QSpinBox:
        spin = QSpinBox(self)
        spin.setObjectName(name)
        spin.setAccessibleName(accessible_name)
        spin.setRange(1, 32768)
        spin.setSuffix(" px")
        spin.setProperty("displaySettingsField", "true")
        spin.setFixedWidth(_DISPLAY_VALUE_WIDTH)
        return spin

    def _open_windows_display_settings(self) -> None:
        if not QDesktopServices.openUrl(QUrl("ms-settings:display")):
            self.detection_status.setText(
                "Open Windows Settings > System > Display to identify screens."
            )
            self.detection_status.show()

    def _update_preview(self) -> None:
        key = self.studio_combo.currentData()
        screen = resolve_studio_screen(key)
        self.preview_toggle.setEnabled(screen is not None)
        if not self.isVisible() or screen is None or not self.preview_toggle.isChecked():
            if self._preview is not None:
                self._preview.hide()
            if screen is None:
                with QSignalBlocker(self.preview_toggle):
                    self.preview_toggle.setChecked(False)
            return
        if self._preview is None:
            self._preview = _StudioDisplayPreview(self)
        label = self.studio_combo.currentText() if key is not None else screen.name()
        self._preview.show_on(screen, label or "System primary display")

    def _schedule_topology_refresh(self, _screen: QScreen | None) -> None:
        if self.isVisible():
            self._topology_refresh.start()

    def _refresh_topology(self) -> None:
        self._update_preview()
        self._detect()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._topology_refresh.stop()
        self.preview_toggle.setChecked(False)
        if self._preview is not None:
            self._preview.hide()
        super().hideEvent(event)

    def start_detection(self) -> None:
        if not self._started:
            self._started = True
            self._detect()

    def _detect(self) -> None:
        if self._task is not None:
            return
        self.detection_status.setText("Detecting displays…")
        self.detection_status.show()
        task = BackgroundTask(parent_widget=self, callback=detect_displays)
        self._task = task
        self._sync_controls()
        task.succeeded.connect(self._show_detected)
        task.failed.connect(self._detection_failed)
        task.finished.connect(self._finish_detection)
        task.start()

    def _show_detected(self, displays: tuple[DetectedDisplay, ...]) -> None:
        self._detected = displays
        self._update_display_choices()
        self._update_preview()
        self.displays.setRowCount(len(displays))
        for row, display in enumerate(displays):
            rate = "Unavailable" if display.hz is None else f"{display.hz:.6g} Hz"
            if display.variable:
                rate += " (dynamic)"
            for column, value in enumerate((
                display.display_name, f"{display.width:,} × {display.height:,} px", rate,
            )):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.displays.setItem(row, column, item)
        if displays:
            self.displays.setFixedHeight(
                self.displays.horizontalHeader().sizeHint().height()
                + self.displays.verticalHeader().defaultSectionSize() * min(len(displays), 4)
                + 2 * self.displays.frameWidth(),
            )
        self.displays.setVisible(bool(displays))
        self.detection_status.setText(
            "" if displays else "No experiment displays detected. Check your display connections."
        )
        self.detection_status.setVisible(not displays)

    def _detection_failed(self) -> None:
        self._show_detected(())
        next_step = (
            "Open Windows Display settings or refresh the list."
            if sys.platform == "win32" else "Check the connections and refresh the list."
        )
        self.detection_status.setText(f"Could not detect experiment displays. {next_step}")

    def _finish_detection(self) -> None:
        self._task = None
        self._sync_controls()

    def _studio_displays(self) -> tuple[tuple[str, object], ...]:
        primary = QGuiApplication.primaryScreen()
        choices: list[tuple[str, object]] = []
        screens = QGuiApplication.screens()
        keys = [studio_screen_key(screen) for screen in screens]
        for screen, key in zip(screens, keys, strict=True):
            if keys.count(key) != 1:
                continue
            name = screen.name() or screen.model()
            matching = [
                display for display in self._detected
                if display.desktop_origin is not None
                and screen.geometry().topLeft() == QPoint(*display.desktop_origin)
            ]
            if len(matching) == 1 and name != matching[0].label:
                name = f"{matching[0].label} · {name}" if name else matching[0].label
            if screen == primary:
                name += " (System primary)"
            choices.append((name, key))
        return tuple(choices)

    @staticmethod
    def _fill_choices(
        combo: QComboBox, default: str, choices: tuple[tuple[str, object], ...],
        selected: object,
    ) -> None:
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItem(default)
            for label, value in choices:
                combo.addItem(label, value)
            index = next(
                (i for i in range(combo.count()) if combo.itemData(i) == selected), -1,
            )
            if index < 0 and selected is not None:
                if isinstance(selected, tuple):
                    name = windows_display_label(selected[0]) or selected[0]
                else:
                    name = windows_display_label(str(selected))
                combo.addItem(f"{name or 'Saved display'} (Disconnected)", selected)
                index = combo.count() - 1
            combo.setCurrentIndex(max(index, 0))
            for item_index in range(combo.count()):
                combo.setItemData(
                    item_index, combo.itemText(item_index), Qt.ItemDataRole.ToolTipRole,
                )

    def _update_display_choices(self) -> None:
        self._fill_choices(
            self.studio_combo, "System default", self._studio_displays(),
            self.studio_combo.currentData(),
        )
        self._fill_choices(
            self.experiment_combo, "Choose at launch",
            tuple((display.display_name, display.device) for display in self._detected),
            self.experiment_combo.currentData(),
        )

    def _selected_mode(self) -> DetectedDisplay | None:
        device = self.experiment_combo.currentData()
        return next(
            (display for display in self._detected
             if (display.device == device if device is not None else display.primary)),
            None,
        )

    def _use_detected_mode(self) -> None:
        display = self._selected_mode()
        if display is None:
            return
        self.width_spin.setValue(display.width)
        self.height_spin.setValue(display.height)
        rate = (
            nearest_approved_monitor_refresh_rate(display.hz)
            if display.hz is not None and not display.variable else None
        )
        if rate is None:
            self.save_status.setText("Resolution applied. Choose a supported fixed refresh rate.")
            self.save_status.show()
        else:
            self.refresh_combo.setCurrentIndex(self.refresh_combo.findData(rate))

    def _draft(self) -> StudioDisplayPreferences:
        width, valid_width = self._width_validator.locale().toDouble(self.screen_width_edit.text())
        defaults = ProjectDisplayDefaults(
            screen_width_px=self.width_spin.value(),
            screen_height_px=self.height_spin.value(),
            preferred_refresh_hz=self.refresh_combo.currentData(),
            screen_width_cm=width if valid_width else None,
        ) if self.use_defaults.isChecked() else None
        return StudioDisplayPreferences(
            studio_display=self.studio_combo.currentData(),
            experiment_display=self.experiment_combo.currentData(),
            project_defaults=defaults,
        )

    def _sync_controls(self) -> None:
        ready = self.use_defaults.isChecked()
        self.width_spin.setEnabled(ready)
        self.height_spin.setEnabled(ready)
        self.refresh_combo.setEnabled(ready)
        self.screen_width_edit.setEnabled(ready)
        display = self._selected_mode()
        detecting = self._task is not None
        self.detect_button.setEnabled(not detecting)
        self.use_detected_button.setEnabled(ready and display is not None and not detecting)
        self.use_detected_button.setToolTip(
            f"Copy the reported mode from {display.display_name}." if display is not None else
            "Detect the display or choose a connected experiment display."
        )
        if (ready and self.screen_width_edit.text().strip()
                and not self.screen_width_edit.hasAcceptableInput()):
            self.save_status.setText("Enter a screen width from 1 to 500 cm, or leave it blank.")
            self.save_status.show()
            self.save_button.setEnabled(False)
            return
        self.save_status.hide()
        self.save_button.setEnabled(self._on_save is not None and self._draft() != self._saved)

    def _save(self) -> None:
        if self._on_save is None or not self.save_button.isEnabled():
            return
        draft = self._draft()
        try:
            self._on_save(draft)
        except OSError as error:
            self.save_status.setText(str(error))
            self.save_status.show()
            return
        self._saved = draft
        self._sync_controls()
        self.save_status.setText("Display settings saved.")
        self.save_status.show()
