"""Application preferences and the active project's recording-device controls."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    QRect,
    QRectF,
    QSignalBlocker,
    QSize,
    Qt,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QHideEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio import __version__
from fpvs_studio.core.library_origin import MANAGED_LIBRARY_SERVICE_URL
from fpvs_studio.gui.components import (
    ActionFeedbackButton,
    DialogHeader,
    PathValueLabel,
    apply_dialog_theme,
    mark_compact_action,
    mark_error_text,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
    widget_animation_duration,
)
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.display_preferences import StudioDisplayPreferences
from fpvs_studio.gui.display_settings_page import DisplaySettingsPage
from fpvs_studio.gui.gamepad_panel import GamepadPanel
from fpvs_studio.gui.recording_companion_dialog import ExperimentalRecordingCheckbox
from fpvs_studio.gui.recording_dialog import (
    RECORDING_HARDWARE_CHOICES,
    RecordingSetupEditor,
    recording_preference_summary,
)
from fpvs_studio.gui.run_exports import run_export_checkbox
from fpvs_studio.gui.update_reminders import UpdateReminders, UpdateStatus
from fpvs_studio.gui.window_helpers import _show_error_dialog
from fpvs_studio.recording_companion import recorder_family

_LOGGER = logging.getLogger(__name__)
_RECORDING_ACTION_HEIGHT = 36
_PORT_ACTION_HEIGHT = 32
_SECTION_GAP = 20
_SECTION_ITEM_GAP = 8


def _section_title(text: str, parent: QWidget, *, subsection: bool = False) -> QLabel:
    title = QLabel(text, parent)
    mark_text_role(title, "subsectionTitle" if subsection else "sectionTitle")
    return title


def _section_layout(parent: QWidget, title: str) -> QVBoxLayout:
    layout = QVBoxLayout()
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(_SECTION_ITEM_GAP)
    layout.addWidget(_section_title(title, parent))
    return layout


def _supporting_text(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setWordWrap(True)
    mark_text_role(label, "supporting")
    return label


def _account_action_row(
    parent: QWidget, title: str, description: str, action: QPushButton,
) -> QWidget:
    row = QWidget(parent)
    copy = QVBoxLayout()
    copy.setSpacing(4)
    copy.addWidget(_section_title(title, row))
    copy.addWidget(_supporting_text(description, row))

    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(24)
    layout.addLayout(copy, 1)
    layout.addWidget(action, alignment=Qt.AlignmentFlag.AlignVCenter)
    return row


class _ReportDisclosure(QPushButton):
    """Reveal the report inventory in place, keeping consent and focus stationary."""

    def __init__(self, details: QWidget, parent: QWidget) -> None:
        super().__init__("Show report details", parent)
        self.setCheckable(True)
        self.setAutoDefault(False)
        # Reserve room for both captions including the keyboard focus outline.
        self.setMinimumWidth(160)
        mark_secondary_action(self)
        mark_compact_action(self)
        self._details = details
        details.hide()
        self._fade = QGraphicsOpacityEffect(details)
        self._fade.setOpacity(0.0)
        details.setGraphicsEffect(self._fade)
        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self._fade.setOpacity)
        self._animation.finished.connect(self._settle)
        self.toggled.connect(self._reveal)

    def _reveal(self, expanded: bool) -> None:
        self._animation.stop()
        self.setText("Hide report details" if expanded else "Show report details")
        duration = widget_animation_duration(self, 160) if self.isVisible() else 0
        if not duration or self._fade.opacity() == float(expanded):
            self._settle()
            return
        self._details.show()
        self._animation.setDuration(duration)
        self._animation.setStartValue(self._fade.opacity())
        self._animation.setEndValue(float(expanded))
        self._animation.start()

    def _settle(self) -> None:
        self._animation.stop()
        self._fade.setOpacity(float(self.isChecked()))
        self._details.setVisible(self.isChecked())

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._settle()
        super().hideEvent(event)


class _AccountDelegate(QStyledItemDelegate):
    """Give the last item the spare space without adding a keyboard stop."""

    def __init__(self, view: QListWidget) -> None:
        super().__init__(view)
        self._view = view

    def sizeHint(  # noqa: N802
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex,
    ) -> QSize:
        size = super().sizeHint(option, index)
        remaining = self._view.viewport().height() - index.row() * size.height()
        size.setHeight(max(size.height() + 16, remaining))
        return size

    def paint(  # noqa: N802
        self, painter: QPainter, option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        row = QStyleOptionViewItem(option)
        row.rect = self._view.visualRect(index)
        super().paint(painter, row, index)


class _SettingsNavigation(QListWidget):
    """Animate the category marker while Qt handles selection and keyboard focus."""

    _TRANSITION_MS = 150
    _INDICATOR_WIDTH = 3
    _INDICATOR_HEIGHT = 18
    _INDICATOR_INSET = 6

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self._indicator_row = -1.0
        self._indicator_animation = QVariantAnimation(self)
        self._indicator_animation.setEasingCurve(QEasingCurve.Type.OutExpo)
        self._indicator_animation.valueChanged.connect(self._set_indicator_row)
        self.currentRowChanged.connect(self._animate_indicator)

    def visualRect(self, index: QModelIndex | QPersistentModelIndex) -> QRect:  # noqa: N802
        rect = super().visualRect(index)
        if index.isValid() and index.row() == self.count() - 1 and self.count() > 1:
            rect.setTop(rect.bottom() + 1 - self.sizeHintForRow(0))
        return rect

    def indexAt(self, point: QPoint) -> QModelIndex:  # noqa: N802
        index = super().indexAt(point)
        return index if self.visualRect(index).contains(point) else QModelIndex()

    def _animate_indicator(self, index: int) -> None:
        start, target = self._indicator_row, float(index)
        self._indicator_animation.stop()
        duration = (
            widget_animation_duration(self, self._TRANSITION_MS)
            if self.isVisible() and min(start, target) >= 0 and start != target
            else 0
        )
        if duration == 0:
            self._set_indicator_row(target)
            return
        self._indicator_animation.setDuration(duration)
        self._indicator_animation.setStartValue(start)
        self._indicator_animation.setEndValue(target)
        self._indicator_animation.start()

    def _set_indicator_row(self, row: float) -> None:
        self._indicator_row = row
        self.viewport().update()

    def _indicator_rect(self) -> QRectF:
        row = self._indicator_row
        if not 0 <= row < self.count():
            return QRectF()
        index = int(row)
        item_rect = self.visualItemRect(self.item(index))
        center_y = QRectF(item_rect).center().y()
        if index + 1 < self.count():
            next_rect = self.visualItemRect(self.item(index + 1))
            center_y += (QRectF(next_rect).center().y() - center_y) * (row - index)
        return QRectF(
            item_rect.left() + self._INDICATOR_INSET,
            center_y - self._INDICATOR_HEIGHT / 2,
            self._INDICATOR_WIDTH,
            self._INDICATOR_HEIGHT,
        )

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        indicator = self._indicator_rect()
        if indicator.isEmpty():
            return
        theme = resolve_studio_theme(self.window().palette())
        radius = self._INDICATOR_WIDTH / 2
        with QPainter(self.viewport()) as painter:
            account = self.visualItemRect(self.item(self.count() - 1))
            painter.fillRect(
                account.left(), account.top() - 9, account.width(), 1, QColor(theme.border),
            )
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.primary))
            painter.drawRoundedRect(indicator, radius, radius)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._indicator_animation.stop()
        self._set_indicator_row(float(self.currentRow()))
        super().hideEvent(event)


class _ThemeSelector(QWidget):
    """Paint one selection that travels behind the three native buttons."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._position = 0.0
        self._target = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutExpo)
        self._animation.valueChanged.connect(self._set_position)

    def select(self, index: int) -> None:
        self._animation.stop()
        self._target = float(index)
        duration = widget_animation_duration(self, 180) if self.isVisible() else 0
        if not duration or self._target == self._position:
            self._set_position(self._target)
            return
        self._animation.setStartValue(self._position)
        self._animation.setEndValue(self._target)
        self._animation.setDuration(duration)
        self._animation.start()

    def _set_position(self, value: float) -> None:
        self._position = value
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        theme = resolve_studio_theme(self.window().palette())
        track = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        segment_width = self.width() / 3
        selection = QRectF(
            segment_width * self._position + 2, 2, segment_width - 4, self.height() - 4,
        )
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor(theme.border))
            painter.setBrush(QColor(theme.surface_alt))
            painter.drawRoundedRect(track, 6, 6)
            painter.setPen(QPen(QColor(theme.primary), 1.5))
            painter.setBrush(QColor(theme.surface_elevated))
            painter.drawRoundedRect(selection, 4, 4)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._animation.stop()
        self._set_position(self._target)
        super().hideEvent(event)


class AppSettingsDialog(QDialog):
    """Expose computer defaults and project recording overrides."""

    maintenance_requested = Signal(str)

    def __init__(
        self,
        *,
        fpvs_root_dir: Path,
        initial_category: str = "General",
        theme_mode: str = "auto",
        on_theme_mode_changed: Callable[[str], None] | None = None,
        reduce_motion: bool = False,
        on_reduce_motion_changed: Callable[[bool], None] | None = None,
        display_preferences: StudioDisplayPreferences | None = None,
        on_save_display_preferences: Callable[[StudioDisplayPreferences], None] | None = None,
        default_recording_configuration: dict[str, object] | None = None,
        on_default_recording_configuration_changed: Callable[[dict[str, object]], None]
        | None = None,
        recording_configuration: dict[str, object] | None = None,
        biosemi_serial_port: str | None = "COM3",
        biosemi_serial_baudrate: int = 115200,
        on_recording_configuration_changed: Callable[[dict[str, object]], None] | None = None,
        recording_uses_default: bool = False,
        on_use_default_recording_configuration: Callable[[], None] | None = None,
        on_show_root_folder_setup: Callable[[QWidget], Path | None] | None = None,
        on_show_library: Callable[[], None] | None = None,
        detailed_run_exports_enabled: bool = False,
        on_detailed_run_exports_changed: Callable[[bool], None] | None = None,
        companion_settings: tuple[bool, str, str] = (True, "", ""),
        on_companion_changed: Callable[[bool, str, str], None] | None = None,
        biosemi_recording_confirmation_required: bool = True,
        on_biosemi_recording_confirmation_required_changed: Callable[[bool], None]
        | None = None,
        sophia_mode_ticker_enabled: bool = False,
        on_sophia_mode_ticker_enabled_changed: Callable[[bool], None] | None = None,
        experiment_test_mode_available: bool = False,
        experiment_test_mode_enabled: bool = False,
        on_experiment_test_mode_changed: Callable[[bool], None] | None = None,
        attentional_blink_pilot_mode_available: bool = False,
        attentional_blink_pilot_mode_enabled: bool = False,
        on_attentional_blink_pilot_mode_changed: Callable[[bool], None] | None = None,
        developer_mode_active: bool = False,
        developer_mode_requested: bool = False,
        on_developer_mode_changed: Callable[[bool, str], bool] | None = None,
        update_reminders: UpdateReminders | None = None,
        automatic_crash_reports_enabled: bool = True,
        automatic_crash_reports_status: str = "",
        on_automatic_crash_reports_changed: Callable[[bool], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("fpvs_root_settings_dialog")
        self.setWindowTitle("Settings")
        self.setModal(True)
        self.setMinimumSize(860, 560)
        self.resize(1000, 680)

        self._developer_mode_active = developer_mode_active
        self._on_theme_mode_changed = on_theme_mode_changed
        self._on_reduce_motion_changed = on_reduce_motion_changed
        self._theme_mode = theme_mode if theme_mode in ("light", "dark", "auto") else "auto"
        self._on_automatic_crash_reports_changed = on_automatic_crash_reports_changed
        self._default_recording_configuration = dict(default_recording_configuration or {
            "recording_backend": "serial", "unicorn_udp_port": 1000,
        })
        self._on_default_recording_configuration_changed = (
            on_default_recording_configuration_changed
        )
        self._recording_uses_default = recording_uses_default
        self._on_use_default_recording_configuration = on_use_default_recording_configuration
        self._recording_configuration = dict(recording_configuration or {
            "recording_backend": None, "unicorn_udp_port": 1000,
        })
        self._biosemi_serial_port = biosemi_serial_port
        self._biosemi_serial_baudrate = biosemi_serial_baudrate
        self._on_recording_configuration_changed = on_recording_configuration_changed
        self._developer_mode_requested = developer_mode_requested
        self._on_developer_mode_changed = on_developer_mode_changed
        self._on_show_root_folder_setup = on_show_root_folder_setup
        self._on_show_library = on_show_library
        self._on_biosemi_recording_confirmation_required_changed = (
            on_biosemi_recording_confirmation_required_changed
        )
        self._on_sophia_mode_ticker_enabled_changed = (
            on_sophia_mode_ticker_enabled_changed
        )
        self._on_experiment_test_mode_changed = on_experiment_test_mode_changed
        self._on_attentional_blink_pilot_mode_changed = on_attentional_blink_pilot_mode_changed

        sidebar = QFrame(self)
        sidebar.setObjectName("settings_sidebar")
        sidebar.setFixedWidth(200)
        self.header = DialogHeader("Settings", "", parent=sidebar)
        self.header.subtitle_label.hide()
        self.navigation = _SettingsNavigation(sidebar)
        self.navigation.setObjectName("settings_navigation")
        self.navigation.setAccessibleName("Settings categories")
        self.navigation.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.pages = QStackedWidget(self)
        self.pages.setObjectName("settings_pages")
        self.page_title = QLabel(self)
        self.page_title.setObjectName("settings_page_title")
        mark_text_role(self.page_title, "pageTitle")
        appearance = QWidget(self)
        appearance.setObjectName("settings_appearance_section")
        appearance_layout = QVBoxLayout(appearance)
        appearance_layout.setContentsMargins(0, 0, 0, 0)
        appearance_layout.setSpacing(_SECTION_GAP)
        color_theme = _section_layout(appearance, "Color theme")
        appearance_layout.addLayout(color_theme)
        theme_toggle = _ThemeSelector(appearance)
        self.theme_selector = theme_toggle
        theme_toggle.setAccessibleName("Color theme")
        theme_toggle_layout = QHBoxLayout(theme_toggle)
        theme_toggle_layout.setContentsMargins(0, 0, 0, 0)
        theme_toggle_layout.setSpacing(0)
        self.theme_button_group = QButtonGroup(self)
        self.theme_button_group.setExclusive(True)
        self.theme_buttons: dict[str, QPushButton] = {}
        for mode, title in (
            ("light", "Light"),
            ("dark", "Dark"),
            ("auto", "Auto"),
        ):
            button = QPushButton(title, theme_toggle)
            button.setObjectName(f"settings_theme_{mode}")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setProperty("settingsThemeOption", "true")
            button.setMinimumWidth(78)
            button.setToolTip("Follow the system theme." if mode == "auto" else "")
            self.theme_button_group.addButton(button)
            self.theme_buttons[mode] = button
            theme_toggle_layout.addWidget(button, 1)
            button.clicked.connect(lambda _checked=False, value=mode: self._set_theme_mode(value))
        self.theme_buttons[self._theme_mode].setChecked(True)
        theme_toggle.select(tuple(self.theme_buttons).index(self._theme_mode))
        color_theme.addWidget(theme_toggle, alignment=Qt.AlignmentFlag.AlignLeft)
        self.theme_status = QLabel(appearance)
        self.theme_status.setObjectName("settings_theme_status")
        self.theme_status.setWordWrap(True)
        mark_error_text(self.theme_status)
        self.theme_status.hide()
        color_theme.addWidget(self.theme_status)
        accessibility = _section_layout(appearance, "Accessibility")
        appearance_layout.addLayout(accessibility)
        self.reduce_motion_checkbox = QCheckBox("Reduce motion", appearance)
        self.reduce_motion_checkbox.setObjectName("settings_reduce_motion")
        self.reduce_motion_checkbox.setChecked(reduce_motion)
        self.reduce_motion_checkbox.setEnabled(on_reduce_motion_changed is not None)
        self.reduce_motion_checkbox.toggled.connect(self._set_reduce_motion)
        accessibility.addWidget(self.reduce_motion_checkbox)
        motion_help = "Turn off interface animations throughout Studio."
        self.reduce_motion_checkbox.setAccessibleDescription(motion_help)
        self.reduce_motion_checkbox.setToolTip(motion_help)
        self.motion_status = _supporting_text("", appearance)
        self.motion_status.setObjectName("settings_motion_status")
        mark_error_text(self.motion_status)
        self.motion_status.hide()
        accessibility.addWidget(self.motion_status)

        workspace = QWidget(self)
        workspace.setObjectName("settings_workspace_section")
        workspace.setProperty("settingsSection", "true")
        workspace_layout = QVBoxLayout(workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(_SECTION_GAP)
        root_folder = _section_layout(workspace, "Studio root folder")
        workspace_layout.addLayout(root_folder)
        self.root_folder_value = PathValueLabel(workspace)
        self.root_folder_value.setObjectName("settings_root_folder_value")
        self._set_workspace_root(fpvs_root_dir)
        root_folder.addWidget(self.root_folder_value)
        self.root_folder_setup_button = QPushButton("Change folder…", workspace)
        self.root_folder_setup_button.setObjectName("root_folder_setup_button")
        mark_secondary_action(self.root_folder_setup_button)
        self.root_folder_setup_button.setEnabled(self._on_show_root_folder_setup is not None)
        self.root_folder_setup_button.clicked.connect(self._show_root_folder_setup)
        root_folder.addWidget(self.root_folder_setup_button, alignment=Qt.AlignmentFlag.AlignLeft)

        self.library_button = QPushButton("Manage Library Access…", workspace)
        self.library_button.setObjectName("settings_experiment_library")
        self.library_button.setToolTip("Connect this computer to a lab or disconnect it.")
        mark_secondary_action(self.library_button)
        self.library_button.setVisible(on_show_library is not None)
        self.library_button.clicked.connect(self._show_library)
        if on_show_library is not None:
            library_access = _section_layout(workspace, "Experiment Library")
            library_access.addWidget(self.library_button, alignment=Qt.AlignmentFlag.AlignLeft)
            workspace_layout.addLayout(library_access)

        participant = QWidget(self)
        participant.setObjectName("settings_participant_section")
        participant.setProperty("settingsSection", "true")
        participant_layout = QVBoxLayout(participant)
        participant_layout.setContentsMargins(0, 0, 0, 0)
        participant_layout.setSpacing(_SECTION_GAP)
        run_exports = _section_layout(participant, "Run exports")
        participant_layout.addLayout(run_exports)
        self.detailed_run_exports_checkbox = run_export_checkbox(
            self, detailed_run_exports_enabled, on_detailed_run_exports_changed,
        )
        run_exports.addWidget(self.detailed_run_exports_checkbox)
        reminders = _section_layout(participant, "Recording reminders")
        participant_layout.addLayout(reminders)
        self.sophia_mode_checkbox = QCheckBox(
            "Require recording confirmation before launch",
            self,
        )
        self.sophia_mode_checkbox.setObjectName("sophia_mode_checkbox")
        self.sophia_mode_checkbox.setToolTip(
            "Start EEG recording, then type “Confirmed” to continue."
        )
        self.sophia_mode_checkbox.setChecked(
            biosemi_recording_confirmation_required
        )
        self.sophia_mode_checkbox.toggled.connect(
            self._set_biosemi_recording_confirmation_required
        )
        self.biosemi_recording_confirmation_checkbox = self.sophia_mode_checkbox
        reminders.addWidget(self.sophia_mode_checkbox)
        self.sophia_mode_ticker_checkbox = QCheckBox(
            "Show the reminder on Home",
            self,
        )
        self.sophia_mode_ticker_checkbox.setObjectName("sophia_mode_ticker_checkbox")
        self.sophia_mode_ticker_checkbox.setToolTip(
            "Hiding the ticker keeps the recording reminder at launch."
        )
        self.sophia_mode_ticker_checkbox.setChecked(sophia_mode_ticker_enabled)
        self.sophia_mode_ticker_checkbox.setEnabled(
            biosemi_recording_confirmation_required
        )
        self.sophia_mode_ticker_checkbox.toggled.connect(
            self._set_sophia_mode_ticker_enabled
        )
        ticker_row = QHBoxLayout()
        ticker_row.setContentsMargins(24, 0, 0, 0)
        ticker_row.addWidget(self.sophia_mode_ticker_checkbox)
        ticker_row.addStretch(1)
        reminders.addLayout(ticker_row)

        self.experiment_test_mode_checkbox: QCheckBox | None = None
        self.attentional_blink_pilot_mode_checkbox: QCheckBox | None = None
        developer: QWidget | None = None
        if experiment_test_mode_available:
            developer = QWidget(self)
            developer.setObjectName("settings_developer_section")
            developer.setProperty("settingsSection", "true")
            developer_layout = _section_layout(developer, "Local testing")
            developer.setLayout(developer_layout)
            self.experiment_test_mode_checkbox = QCheckBox(
                "Experiment test mode",
                self,
            )
            self.experiment_test_mode_checkbox.setObjectName("experiment_test_mode_checkbox")
            refresh_policy = (
                "verifies the local display" if sys.platform == "darwin"
                else "skips the display refresh check"
            )
            self.experiment_test_mode_checkbox.setToolTip(
                "Resets when Studio closes. Studio logs triggers without sending them\n"
                f"and {refresh_policy}. It skips the recording reminder.\n\n"
                "Confirm a test launch instead of entering participant details.\n"
                "To try the questionnaire, use Setup > Demographics.\n"
                "Fullscreen playback and timing checks before and during the run stay on."
            )
            self.experiment_test_mode_checkbox.setChecked(experiment_test_mode_enabled)
            self.experiment_test_mode_checkbox.toggled.connect(
                self._set_experiment_test_mode_enabled
            )
            developer_layout.addWidget(self.experiment_test_mode_checkbox)
            if attentional_blink_pilot_mode_available:
                self.attentional_blink_pilot_mode_checkbox = QCheckBox(
                    "Pilot mode for Attentional Blink", self,
                )
                pilot = self.attentional_blink_pilot_mode_checkbox
                pilot.setObjectName("attentional_blink_pilot_mode_checkbox")
                pilot.setToolTip(
                    "Studio skips the recording reminder and graphics memory check.\n"
                    f"It {refresh_policy}. Playback stays fullscreen.\n"
                    "Studio still records timing."
                )
                pilot.setChecked(attentional_blink_pilot_mode_enabled)
                pilot.toggled.connect(self._set_attentional_blink_pilot_mode_enabled)
                developer_layout.addWidget(pilot)
                pilot_help = QLabel(
                    "Pilot mode overrides test mode and saves demographics and task accuracy "
                    "without EEG.", developer,
                )
                pilot_help.setWordWrap(True)
                pilot_help.setProperty("dialogHelp", "true")
                developer_layout.addWidget(pilot_help)

        self.version_value = QLabel(f"FPVS Studio version {__version__}", sidebar)
        self.version_value.setObjectName("app_version_value")
        self.version_value.setProperty("dialogHelp", "true")
        self.version_value.setWordWrap(True)
        self.version_value.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        general = QWidget(self)
        general.setObjectName("settings_general_page")
        general_layout = QVBoxLayout(general)
        general_layout.setContentsMargins(0, 0, 0, 0)
        general_layout.setSpacing(_SECTION_GAP)
        general_layout.addWidget(participant)
        if developer is not None:
            general_layout.addWidget(developer)
        general_layout.addStretch(1)
        recording = QWidget(self)
        recording.setObjectName("settings_recording_page")
        recording_layout = QVBoxLayout(recording)
        recording_layout.setContentsMargins(0, 0, 0, 0)
        recording_layout.setSpacing(_SECTION_GAP)
        saved_recording = _section_layout(recording, "Saved setup")
        self.recording_summary = QLabel(recording)
        self.recording_summary.setObjectName("settings_recording_summary")
        self.recording_summary.setWordWrap(True)
        mark_text_role(self.recording_summary, "supporting")
        saved_recording.addWidget(self.recording_summary)
        self.default_recording_summary = QLabel(recording)
        self.default_recording_summary.setWordWrap(True)
        self.default_recording_summary.setObjectName("settings_default_recording_summary")
        mark_text_role(self.default_recording_summary, "supporting")
        saved_recording.addWidget(self.default_recording_summary)
        recording_layout.addLayout(saved_recording)
        self._recording_editor_host = QWidget(recording)
        self._recording_editor_layout = _section_layout(self._recording_editor_host, "Hardware")
        self._recording_editor_host.setLayout(self._recording_editor_layout)
        self.recording_editor = self._create_recording_editor()
        self._recording_editor_layout.addWidget(self.recording_editor)
        recording_layout.addWidget(self._recording_editor_host)
        self.apply_recording_button = QPushButton("Apply to Project", recording)
        self.apply_recording_button.setObjectName("settings_apply_recording")
        self.apply_recording_button.setAutoDefault(False)
        mark_primary_action(self.apply_recording_button)
        self.apply_recording_button.setVisible(on_recording_configuration_changed is not None)
        self.apply_recording_button.clicked.connect(self._apply_recording_setup)
        self.save_default_recording_button = ActionFeedbackButton(
            "Save Default Settings", "Saved", recording,
        )
        self.save_default_recording_button.setObjectName("settings_save_default_recording")
        self.save_default_recording_button.setAutoDefault(False)
        mark_secondary_action(self.save_default_recording_button)
        self.save_default_recording_button.setEnabled(
            on_default_recording_configuration_changed is not None,
        )
        self.save_default_recording_button.setToolTip(
            "Save these settings for this computer. Existing project overrides\n"
            "stay in place. Each project keeps its BioSemi port."
        )
        self.save_default_recording_button.clicked.connect(self._save_default_recording_setup)
        self.recording_editor.draft_changed.connect(
            self.save_default_recording_button.reset_confirmation,
        )
        self.use_default_recording_button = QPushButton("Use Computer Default", recording)
        self.use_default_recording_button.setObjectName("settings_use_default_recording")
        self.use_default_recording_button.setAutoDefault(False)
        mark_secondary_action(self.use_default_recording_button)
        self.use_default_recording_button.setVisible(on_recording_configuration_changed is not None)
        self.use_default_recording_button.setToolTip(
            "Replace this project’s recording settings and unsaved edits with\n"
            "the computer defaults. Keep its BioSemi port."
        )
        self.use_default_recording_button.clicked.connect(self._use_default_recording_setup)
        self._recording_save_buttons = (
            self.apply_recording_button,
            self.save_default_recording_button,
            self.use_default_recording_button,
        )
        save_recording_row = QHBoxLayout()
        save_recording_row.setSpacing(8)
        for button in self._recording_save_buttons:
            save_recording_row.addWidget(button)
        save_recording_row.addStretch(1)
        self._recording_editor_layout.addLayout(save_recording_row)
        self.finished.connect(lambda _result: self.recording_editor.cancel())
        experimental = QWidget(self)
        experimental.setObjectName("settings_experimental_page")
        companion_layout = QVBoxLayout(experimental)
        companion_layout.setContentsMargins(0, 0, 0, 0)
        companion_layout.setSpacing(_SECTION_GAP)
        companion = _section_layout(experimental, "BioSemi ActiveTwo Recording Companion")
        companion_layout.addLayout(companion)
        companion_enabled = ExperimentalRecordingCheckbox(experimental)
        companion_enabled.setText("Verify recording before launch")
        companion_enabled.setObjectName("recording_companion_enabled")
        companion_enabled.setChecked(companion_settings[0])
        companion.addWidget(companion_enabled)
        requirement = _supporting_text(
            "Select BioSemi ActiveTwo in Recording to use this feature.", experimental,
        )
        companion.addWidget(requirement)
        connection = QWidget(experimental)
        connection_layout = _section_layout(connection, "Recorder connection")
        connection.setLayout(connection_layout)
        connection.setMaximumWidth(440)
        companion_layout.addWidget(connection, alignment=Qt.AlignmentFlag.AlignLeft)

        def show_connection(enabled: bool) -> None:
            connection.setEnabled(enabled)
            connection.setVisible(enabled)

        companion_enabled.toggled.connect(show_connection)
        address = QLineEdit(companion_settings[1], connection)
        key = QLineEdit(companion_settings[2], connection)
        address.setObjectName("recording_companion_address")
        key.setObjectName("recording_companion_key")
        key.setEchoMode(QLineEdit.EchoMode.Password)
        for label, field in (("Shared folder or recording PC IPv4 address", address),
                             ("Pairing key", key)):
            caption = QLabel(label, connection)
            mark_text_role(caption, "body")
            caption.setBuddy(field)
            pair = QVBoxLayout()
            pair.setSpacing(4)
            pair.addWidget(caption)
            pair.addWidget(field)
            connection_layout.addLayout(pair)

        def save_companion() -> None:
            nonlocal companion_settings
            if not companion_enabled.isEnabled():
                return
            values = companion_enabled.isChecked(), address.text().strip(), key.text().strip()
            if values != companion_settings and on_companion_changed is not None:
                on_companion_changed(*values)
                companion_settings = values

        def refresh_companion() -> None:
            backend = self._recording_configuration.get("recording_backend")
            supported = recorder_family(backend) is not None
            companion_enabled.setEnabled(supported)
            requirement.setVisible(not supported)
            with QSignalBlocker(companion_enabled):
                companion_enabled.setChecked(supported and companion_settings[0])
            show_connection(companion_enabled.isChecked())

        self._refresh_companion = refresh_companion
        self.finished.connect(save_companion)
        companion_enabled.toggled.connect(save_companion)
        address.editingFinished.connect(save_companion)
        key.editingFinished.connect(save_companion)
        self._refresh_recording_summaries()
        companion_layout.addStretch(1)
        recording_layout.addStretch(1)
        advanced = QWidget(self)
        advanced.setObjectName("settings_advanced_page")
        advanced_layout = QVBoxLayout(advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        advanced_layout.setSpacing(_SECTION_GAP)
        developer_tools = _section_layout(advanced, "Developer tools")
        advanced_layout.addLayout(developer_tools)
        self.developer_mode_checkbox = QCheckBox("Enable developer mode", advanced)
        self.developer_mode_checkbox.setObjectName("developer_mode_checkbox")
        self.developer_mode_checkbox.setToolTip(
            "Restart Studio to apply this change. Publishing to the Experiment Library "
            "also requires GitHub write access."
        )
        self.developer_mode_checkbox.setChecked(developer_mode_requested)
        self.developer_mode_checkbox.setEnabled(on_developer_mode_changed is not None)
        self.developer_mode_checkbox.toggled.connect(self._toggle_developer_mode)
        developer_tools.addWidget(self.developer_mode_checkbox)
        self.developer_password_row = QWidget(advanced)
        password_layout = QHBoxLayout(self.developer_password_row)
        password_layout.setContentsMargins(0, 0, 0, 0)
        self.developer_password = QLineEdit(self.developer_password_row)
        self.developer_password.setObjectName("developer_password")
        self.developer_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.developer_password.setPlaceholderText("Developer password")
        self.developer_password.setAccessibleName("Developer password")
        password_layout.addWidget(self.developer_password, 1)
        self.developer_enable_button = QPushButton("Enable", self.developer_password_row)
        self.developer_enable_button.setAutoDefault(False)
        mark_secondary_action(self.developer_enable_button)
        self.developer_enable_button.clicked.connect(self._enable_developer_mode)
        password_layout.addWidget(self.developer_enable_button)
        self.developer_cancel_button = QPushButton("Cancel", self.developer_password_row)
        self.developer_cancel_button.setAutoDefault(False)
        mark_secondary_action(self.developer_cancel_button)
        self.developer_cancel_button.clicked.connect(self._cancel_developer_unlock)
        password_layout.addWidget(self.developer_cancel_button)
        self.developer_password_row.hide()
        developer_tools.addWidget(self.developer_password_row)
        self.developer_status = QLabel(advanced)
        self.developer_status.setObjectName("developer_mode_status")
        self.developer_status.setWordWrap(True)
        mark_text_role(self.developer_status, "supporting")
        developer_tools.addWidget(self.developer_status)
        self.maintenance_busy = False
        if sys.platform == "win32" and getattr(sys, "frozen", False):
            maintenance = _section_layout(advanced, "Maintenance")
            advanced_layout.addLayout(maintenance)
            review = QLabel("Studio closes before you review and confirm the changes.", advanced)
            mark_text_role(review, "supporting")
            review.setWordWrap(True)
            maintenance.addWidget(review)
            controls = QGridLayout()
            for column, (action, text) in enumerate((
                ("repair", "Repair…"), ("uninstall", "Uninstall…"),
                ("reset", "Uninstall and reset…"),
            )):
                button = QPushButton(text, advanced)
                button.setObjectName(f"settings_maintenance_{action}")
                button.setAutoDefault(False)
                mark_secondary_action(button)
                button.clicked.connect(
                    lambda checked=False, key=action: self.maintenance_requested.emit(key)
                )
                controls.addWidget(button, 0, column)
            controls.setColumnStretch(3, 1)
            maintenance.addLayout(controls)
        advanced_layout.addStretch(1)
        diagnostics = QWidget(self)
        diagnostics.setObjectName("settings_diagnostics_page")
        diagnostics_layout = QVBoxLayout(diagnostics)
        diagnostics_layout.setContentsMargins(0, 0, 0, 0)
        diagnostics_layout.setSpacing(_SECTION_GAP)
        if update_reminders is not None:
            updates = _section_layout(diagnostics, "Updates")
            status = UpdateStatus(update_reminders, diagnostics)
            mark_text_role(status.details, "supporting")
            updates.addWidget(status)
            diagnostics_layout.addLayout(updates)
        reports = _section_layout(diagnostics, "Crash reporting")
        diagnostics_layout.addLayout(reports)
        self.crash_reports_checkbox = QCheckBox(
            "Send error and crash reports automatically", diagnostics,
        )
        self.crash_reports_checkbox.setObjectName("automatic_crash_reports_checkbox")
        reports.addWidget(self.crash_reports_checkbox)
        privacy = _supporting_text(
            "Studio’s maintainer receives technical details only. Reports exclude project data, "
            "stimuli, participant records, raw error messages and full logs.",
            diagnostics,
        )
        privacy.setObjectName("automatic_crash_reports_details")
        reports.addWidget(privacy)
        self.crash_reports_status = _supporting_text("", diagnostics)
        self.crash_reports_status.setTextFormat(Qt.TextFormat.PlainText)
        reports.addWidget(self.crash_reports_status)
        self.set_crash_reporting_state(
            automatic_crash_reports_enabled, automatic_crash_reports_status, False,
        )
        self.crash_reports_checkbox.toggled.connect(self._configure_crash_reports)
        inventory = QWidget(diagnostics)
        inventory.setObjectName("automatic_crash_reports_inventory")
        fields = QGridLayout(inventory)
        fields.setContentsMargins(0, 6, 0, 0)
        fields.setHorizontalSpacing(20)
        fields.setVerticalSpacing(12)
        fields.setColumnStretch(1, 1)
        for row, (category, description) in enumerate((
            ("System", "Hardware model, CPU, GPU, memory and versions of Studio, the operating "
             "system and selected software."),
            ("Error", "The operation that failed and sanitized locations in the code."),
            ("Windows crash", "A matching Windows Application Error may add the faulting module "
             "name and version, exception code, fault offset and time of the incident."),
        )):
            fields.addWidget(
                _section_title(category, inventory, subsection=True), row, 0,
                Qt.AlignmentFlag.AlignTop,
            )
            fields.addWidget(_supporting_text(description, inventory), row, 1)
        self.report_disclosure = _ReportDisclosure(inventory, diagnostics)
        reports.addWidget(self.report_disclosure, alignment=Qt.AlignmentFlag.AlignLeft)
        reports.addWidget(inventory)
        diagnostics_layout.addStretch(1)
        self._refresh_developer_status()

        account = QWidget(self)
        account_layout = QVBoxLayout(account)
        account_layout.setContentsMargins(0, 0, 0, 0)
        account_layout.setSpacing(16)
        self.manage_account_button = QPushButton("Manage Account", account)
        self.manage_account_button.setObjectName("settings_manage_account")
        self.manage_account_button.setAutoDefault(False)
        mark_primary_action(self.manage_account_button)
        self.manage_account_button.clicked.connect(self._open_account)
        account_layout.addWidget(_account_action_row(
            account,
            "OpenFPVS account",
            "Manage your profile, password, labs, and experiments in your browser.",
            self.manage_account_button,
        ))
        self.account_status = QLabel(account)
        self.account_status.setWordWrap(True)
        self.account_status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.account_status.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        mark_error_text(self.account_status)
        self.account_status.hide()
        account_layout.addWidget(self.account_status)

        connection_divider = QFrame(account)
        connection_divider.setObjectName("settings_account_divider")
        connection_divider.setFixedHeight(1)
        connection_divider.setVisible(on_show_library is not None)
        account_layout.addWidget(connection_divider)
        self.account_connection_button = QPushButton("Manage Studio Connection", account)
        self.account_connection_button.setObjectName("settings_account_connection")
        self.account_connection_button.setAutoDefault(False)
        mark_secondary_action(self.account_connection_button)
        self.account_connection_button.clicked.connect(self._show_library)
        connection_row = _account_action_row(
            account,
            "Experiment Library",
            "Connect to download your labs’ experiments. Local projects work offline.",
            self.account_connection_button,
        )
        connection_row.setObjectName("settings_account_library")
        connection_row.setVisible(on_show_library is not None)
        account_layout.addWidget(connection_row)
        account_layout.addStretch(1)

        self.display_page = DisplaySettingsPage(
            display_preferences or StudioDisplayPreferences(), on_save_display_preferences, self,
        )
        categories: list[tuple[str, QWidget, QWidget]] = [
            ("General", general, self.detailed_run_exports_checkbox),
            ("Recording", recording, self.recording_editor.backend_combo),
            ("Display", self.display_page, self.display_page.detect_button),
            ("Appearance", appearance, self.theme_buttons["light"]),
            ("Workspace", workspace, self.root_folder_setup_button),
        ]
        if sys.platform == "win32":
            self.gamepad_panel = GamepadPanel(self)
            categories.append(
                ("Gamepad & Input", self.gamepad_panel, self.gamepad_panel.selector.source),
            )
        categories.extend([
            ("Diagnostics", diagnostics, self.crash_reports_checkbox),
            ("Advanced", advanced, self.developer_mode_checkbox),
            ("Experimental", experimental, companion_enabled),
            ("Account", account, self.manage_account_button),
        ])
        self._category_focus_controls = [control for _, _, control in categories]
        for name, page, _ in categories:
            # A page keeps its controls and scroll position when categories change.
            scroll = QScrollArea(self.pages)
            scroll.setObjectName(f"settings_{name.lower()}_scroll")
            scroll.setProperty("settingsPageScroll", "true")
            scroll.viewport().setObjectName("settings_page_viewport")
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            page.setAutoFillBackground(False)
            scroll.viewport().setAutoFillBackground(False)
            scroll.setAlignment(Qt.AlignmentFlag.AlignTop)
            self.pages.addWidget(scroll)
            self.navigation.addItem(name)
        self.navigation.item(self.navigation.count() - 1).setTextAlignment(
            Qt.AlignmentFlag.AlignCenter,
        )
        self.navigation.setItemDelegateForRow(
            self.navigation.count() - 1, _AccountDelegate(self.navigation),
        )
        # These compact sections remain anchored below their page heading.
        appearance_layout.addStretch(1)
        workspace_layout.addStretch(1)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(16, 24, 16, 20)
        sidebar_layout.setSpacing(20)
        sidebar_layout.addWidget(self.header)
        sidebar_layout.addWidget(self.navigation, 1)
        sidebar_layout.addWidget(self.version_value)
        content = QWidget(self)
        content.setObjectName("settings_content")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(28, 24, 28, 20)
        content_layout.setSpacing(20)
        content_layout.addWidget(self.page_title)
        content_layout.addWidget(self.pages, 1)
        # Create the footer after the pages so Tab reaches it last.
        self.button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=self)
        self.button_box.setObjectName("settings_button_box")
        self._close_button = self.button_box.button(QDialogButtonBox.StandardButton.Close)
        mark_secondary_action(self._close_button)
        self._close_button_size_limits = (
            self._close_button.minimumSize(), self._close_button.maximumSize(),
        )
        self.button_box.rejected.connect(self.reject)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.setSpacing(12)
        footer.addWidget(self.display_page.footer, 1)
        footer.addWidget(self.button_box)
        content_layout.addLayout(footer)
        QWidget.setTabOrder(
            self.display_page.use_detected_button, self.display_page.screen_width_edit,
        )
        QWidget.setTabOrder(self.display_page.screen_width_edit, self.display_page.save_button)
        QWidget.setTabOrder(self.display_page.save_button, self._close_button)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(sidebar)
        layout.addWidget(content, 1)
        for checkbox in self.findChildren(QCheckBox):
            checkbox.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        apply_dialog_theme(self)
        self._size_recording_actions()
        self.manage_account_button.ensurePolished()
        self.account_connection_button.ensurePolished()
        account_action_size = self.manage_account_button.sizeHint().expandedTo(
            self.account_connection_button.sizeHint(),
        )
        self.manage_account_button.setFixedSize(account_action_size)
        self.account_connection_button.setFixedSize(account_action_size)
        self.navigation.currentRowChanged.connect(self._select_category)
        matches = self.navigation.findItems(initial_category, Qt.MatchFlag.MatchExactly)
        if not matches:
            raise ValueError(f"Unknown Settings category: {initial_category!r}")
        self.navigation.setCurrentItem(matches[0])

    def _select_category(self, index: int) -> None:
        if index < 0:
            return
        self.pages.setCurrentIndex(index)
        category = self.navigation.item(index).text()
        self.page_title.setText(category)
        first_control = self._category_focus_controls[index]
        QWidget.setTabOrder(self.navigation, first_control)
        is_display = category == "Display"
        self.display_page.footer.setVisible(is_display)
        mark_compact_action(self._close_button, enabled=is_display)
        if is_display:
            size = self.display_page.save_button.minimumSize()
            self.button_box.setMinimumWidth(size.width())
            self._close_button.setFixedSize(size)
            self.display_page.start_detection()
        else:
            self.button_box.setMinimumWidth(0)
            minimum, maximum = self._close_button_size_limits
            self._close_button.setMaximumSize(maximum)
            self._close_button.setMinimumSize(minimum)
        if category == "Diagnostics":
            QWidget.setTabOrder(self.crash_reports_checkbox, self.report_disclosure)
        if category == "Gamepad & Input":
            self.gamepad_panel.order_controls()
        if first_control is self.manage_account_button:
            QWidget.setTabOrder(self.manage_account_button, self.account_status)
            QWidget.setTabOrder(self.account_status, self.account_connection_button)

    def _set_theme_mode(self, mode: str) -> None:
        if mode == self._theme_mode:
            return
        try:
            if self._on_theme_mode_changed is not None:
                self._on_theme_mode_changed(mode)
        except (ValueError, OSError):
            _LOGGER.exception("Could not save color theme preference")
            self.theme_buttons[self._theme_mode].setChecked(True)
            self.theme_status.setText("Theme could not be saved. Try again.")
            self.theme_status.show()
            return
        self._theme_mode = mode
        self.theme_selector.select(tuple(self.theme_buttons).index(mode))
        self.theme_status.hide()

    def _set_reduce_motion(self, enabled: bool) -> None:
        try:
            if self._on_reduce_motion_changed is not None:
                self._on_reduce_motion_changed(enabled)
        except OSError:
            _LOGGER.exception("Could not save Reduce motion preference")
            with QSignalBlocker(self.reduce_motion_checkbox):
                self.reduce_motion_checkbox.setChecked(not enabled)
            self.motion_status.setText("Reduce motion could not be saved. Try again.")
            self.motion_status.show()
            return
        self.motion_status.hide()

    def _configure_crash_reports(self, enabled: bool) -> None:
        if self._on_automatic_crash_reports_changed is not None:
            self._on_automatic_crash_reports_changed(enabled)

    def _open_account(self) -> None:
        account_url = f"{MANAGED_LIBRARY_SERVICE_URL}/account"
        opened = QDesktopServices.openUrl(QUrl(account_url))
        if not opened:
            self.account_status.setText(f"Could not open your browser. Visit {account_url}.")
        self.account_status.setVisible(not opened)

    def set_crash_reporting_state(self, enabled: bool, status: str, busy: bool) -> None:
        self.crash_reports_checkbox.blockSignals(True)
        self.crash_reports_checkbox.setChecked(enabled)
        self.crash_reports_checkbox.blockSignals(False)
        self.crash_reports_checkbox.setEnabled(
            self._on_automatic_crash_reports_changed is not None,
        )
        self.crash_reports_checkbox.setToolTip(status)
        self.crash_reports_checkbox.setAccessibleDescription(status)
        self.crash_reports_status.setText(status)
        self.crash_reports_status.setVisible(bool(status))

    def _create_recording_editor(self) -> RecordingSetupEditor:
        project_open = self._on_recording_configuration_changed is not None
        return RecordingSetupEditor(
            (self._recording_configuration if project_open
             else self._default_recording_configuration),
            self._recording_editor_host,
            computer_default=not project_open,
            biosemi_serial_port=self._biosemi_serial_port,
            biosemi_serial_baudrate=self._biosemi_serial_baudrate,
            in_settings=True,
        )

    def _size_recording_actions(self) -> None:
        editor = self.recording_editor
        parallel_selectors = (
            editor.parallel_port_selector,
            *(fields.address for fields in editor.wired_fields.values()),
        )
        port_buttons = (
            editor.biosemi_port_selector.refresh_button,
            editor.biosemi_port_selector.check_button,
            *(selector.detect_button for selector in parallel_selectors),
        )
        for button in (*port_buttons, editor.detect_ports_button):
            mark_compact_action(button, inline=True)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.setFixedHeight(_PORT_ACTION_HEIGHT)
        for port_row in (
            editor.biosemi_port_selector, editor.brainproducts_port_row, *parallel_selectors,
        ):
            port_row.setMinimumHeight(_PORT_ACTION_HEIGHT)

        for button in self._recording_save_buttons:
            mark_compact_action(button)
            button.ensurePolished()
        width = max(button.sizeHint().width() for button in self._recording_save_buttons)
        for button in self._recording_save_buttons:
            button.setFixedSize(width, _RECORDING_ACTION_HEIGHT)

    def _reload_recording_editor(self) -> None:
        self.save_default_recording_button.reset_confirmation()
        previous = self.recording_editor
        previous.cancel()
        self._recording_editor_layout.removeWidget(previous)
        previous.hide()
        previous.deleteLater()
        self.recording_editor = self._create_recording_editor()
        self.recording_editor.draft_changed.connect(
            self.save_default_recording_button.reset_confirmation,
        )
        self._recording_editor_layout.insertWidget(1, self.recording_editor)
        self._size_recording_actions()
        # Qt appends the replacement editor to the focus chain. Move the actions
        # behind its fields again, including fields hidden for the current device.
        last = self.previousInFocusChain()
        while last is not None and last is not self:
            if last.focusPolicy() & Qt.FocusPolicy.TabFocus:
                for action in (*self._recording_save_buttons, self._close_button):
                    QWidget.setTabOrder(last, action)
                    last = action
                break
            last = last.previousInFocusChain()
        self._category_focus_controls[1] = self.recording_editor.backend_combo
        if self.navigation.currentRow() == 1:
            QWidget.setTabOrder(self.navigation, self.recording_editor.backend_combo)

    def reject(self) -> None:
        if not self.maintenance_busy:
            super().reject()

    def _apply_recording_setup(self) -> None:
        if self._on_recording_configuration_changed is None:
            return
        try:
            configuration = self.recording_editor.validated_configuration()
        except ValueError as exc:
            _show_error_dialog(self, "Recording Setup Error", exc)
            return
        port = self._biosemi_serial_port
        payload = dict(configuration)
        if configuration.get("recording_backend") in ("serial", "biosemi_active_three"):
            port = self.recording_editor.biosemi_serial_port
            payload["serial_port"] = port
        try:
            self._on_recording_configuration_changed(payload)
        except (ValueError, OSError) as exc:
            _LOGGER.exception("Could not save project recording settings")
            _show_error_dialog(self, "Save Recording Setup Error", exc)
            return
        self._recording_configuration = configuration
        self._biosemi_serial_port = port
        self._recording_uses_default = False
        self.recording_editor.retain_reviewed_selection()
        self._refresh_recording_summaries()

    def _refresh_recording_summaries(self) -> None:
        self._refresh_companion()
        self.recording_summary.setToolTip("")
        self.default_recording_summary.setToolTip("")
        backend = self._default_recording_configuration.get("recording_backend")
        label = next(
            (label for label, value in RECORDING_HARDWARE_CHOICES if value == backend),
            "Choose EEG hardware",
        )
        self.default_recording_summary.setText(f"Computer default: {label}")
        self.recording_summary.setVisible(self._on_recording_configuration_changed is not None)
        if self._on_recording_configuration_changed is None:
            text = "Settings for this computer"
        else:
            summary = recording_preference_summary({
                **self._recording_configuration, "serial_port": self._biosemi_serial_port,
            })
            scope = "Using computer default" if self._recording_uses_default else "Project override"
            text = f"{scope}: {summary}"
        self.recording_summary.setText(text)
        self.use_default_recording_button.setEnabled(
            self._on_use_default_recording_configuration is not None
            and not self._recording_uses_default,
        )

    def _save_default_recording_setup(self) -> None:
        self.save_default_recording_button.reset_confirmation()
        if self._on_default_recording_configuration_changed is None:
            return
        try:
            configuration = self.recording_editor.validated_configuration(computer_default=True)
        except ValueError as exc:
            _show_error_dialog(self, "Recording Setup Error", exc)
            return
        try:
            self._on_default_recording_configuration_changed(configuration)
        except (ValueError, OSError) as exc:
            _LOGGER.exception("Could not save computer recording default")
            _show_error_dialog(self, "Save Default Recording Setup Error", exc)
            return
        self._default_recording_configuration = configuration
        if self._recording_uses_default or self._on_recording_configuration_changed is None:
            self._recording_configuration = dict(configuration)
        self.recording_editor.retain_reviewed_selection()
        self._refresh_recording_summaries()
        self.save_default_recording_button.confirm()

    def _use_default_recording_setup(self) -> None:
        if self._on_use_default_recording_configuration is None:
            return
        try:
            self._on_use_default_recording_configuration()
        except (ValueError, OSError) as exc:
            _LOGGER.exception("Could not reset project recording choice")
            _show_error_dialog(self, "Reset Recording Setup Error", exc)
            return
        self._recording_uses_default = True
        self._recording_configuration = dict(self._default_recording_configuration)
        self._reload_recording_editor()
        self._refresh_recording_summaries()

    def _refresh_developer_status(self) -> None:
        pending = self._developer_mode_requested != self._developer_mode_active
        self.developer_status.setText("Restart required to apply this change." if pending else "")
        self.developer_status.setVisible(pending)

    def _toggle_developer_mode(self, enabled: bool) -> None:
        self.developer_password.clear()
        self.developer_password_row.setVisible(enabled and not self._developer_mode_requested)
        self.developer_enable_button.setDefault(enabled and not self._developer_mode_requested)
        if enabled and not self._developer_mode_requested:
            self.developer_status.hide()
            self.developer_password.setFocus()
        elif not enabled:
            if self._on_developer_mode_changed is not None:
                self._on_developer_mode_changed(False, "")
            self._developer_mode_requested = False
            self._refresh_developer_status()

    def _enable_developer_mode(self) -> None:
        if not self.developer_password_row.isVisible():
            return
        password = self.developer_password.text()
        self.developer_password.clear()
        if self._on_developer_mode_changed is None or not self._on_developer_mode_changed(
            True, password
        ):
            self.developer_status.setText("Incorrect password. Try again or cancel.")
            self.developer_status.show()
            self.developer_password.setFocus()
            return
        self._developer_mode_requested = True
        self.developer_enable_button.setDefault(False)
        self.developer_password_row.hide()
        self._refresh_developer_status()

    def _cancel_developer_unlock(self) -> None:
        self.developer_mode_checkbox.setChecked(False)

    def _show_root_folder_setup(self) -> None:
        if self._on_show_root_folder_setup is None:
            return
        updated_root = self._on_show_root_folder_setup(self)
        if updated_root is not None:
            self._set_workspace_root(updated_root)

    def _set_workspace_root(self, root: Path) -> None:
        full_path = str(root)
        self.root_folder_value.set_path_text(full_path)
        self.root_folder_value.setAccessibleName(f"FPVS Studio Root Folder: {full_path}")

    def _show_library(self) -> None:
        if self._on_show_library is not None:
            self.accept()
            self._on_show_library()

    def _set_biosemi_recording_confirmation_required(self, checked: bool) -> None:
        self.sophia_mode_ticker_checkbox.setEnabled(bool(checked))
        if self._on_biosemi_recording_confirmation_required_changed is None:
            return
        self._on_biosemi_recording_confirmation_required_changed(bool(checked))

    def _set_sophia_mode_ticker_enabled(self, checked: bool) -> None:
        if self._on_sophia_mode_ticker_enabled_changed is None:
            return
        self._on_sophia_mode_ticker_enabled_changed(bool(checked))

    def _set_attentional_blink_pilot_mode_enabled(self, checked: bool) -> None:
        if self._on_attentional_blink_pilot_mode_changed is not None:
            self._on_attentional_blink_pilot_mode_changed(bool(checked))

    def _set_experiment_test_mode_enabled(self, checked: bool) -> None:
        if self._on_experiment_test_mode_changed is None:
            return
        self._on_experiment_test_mode_changed(bool(checked))
