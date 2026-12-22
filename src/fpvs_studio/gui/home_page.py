"""Home launch surface for the FPVS Studio main window."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QColor,
    QIcon,
    QKeyEvent,
    QPainter,
    QPaintEvent,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.core.attentional_blink_presets import (
    RECALL_TASK_ID,
    is_attentional_blink_stream_project,
)
from fpvs_studio.core.session_ordering import session_presentation_count
from fpvs_studio.gui.components import (
    PAGE_SECTION_GAP,
    STUDIO_MOTION_CHANGE,
    LaunchSurfaceFrame,
    StatusBadgeLabel,
    apply_home_page_theme,
    create_home_project_icon,
    mark_home_launch_action,
    mark_primary_action,
    mark_secondary_action,
    mark_text_role,
    set_action_link_text,
    widget_animation_duration,
)
from fpvs_studio.gui.document import DocumentError, ProjectDocument
from fpvs_studio.gui.fixation_settings_page import fixation_name
from fpvs_studio.gui.window_helpers import (
    LauncherReadinessReport,
    _launcher_readiness_report,
)

_HOME_LAUNCH_BUTTON_MIN_HEIGHT = 72
_HOME_LAUNCH_BUTTON_MIN_WIDTH = 280
_HOME_LAUNCH_BUTTON_HORIZONTAL_CHROME = 76
_HOME_LAUNCH_BUTTON_VERTICAL_CHROME = 40
_HOME_LAUNCH_BUTTON_ICON_GAP = 8
_HOME_HERO_MIN_HEIGHT = 328
# Add display names here as new recording backends become supported.
_HOME_RECORDING_DEVICE_NAMES = {
    "serial": "BioSemi ActiveTwo",
    "biosemi_active_three": "BioSemi ActiveThree",
    "brainproducts_triggerbox": "Brain Products / BrainVision (TriggerBox/Plus)",
    "brainproducts_parallel": "Brain Products / BrainVision (Parallel port)",
    "unicorn_udp": "Unicorn Black Mobile Headset",
    "egi_din": "EGI Net Amps 400 (wired DIN)",
    "ant_mylab_ttl": "ANT Neuro eego mylab (8-bit wired TTL)",
}
_SOPHIA_MODE_TICKER_TEXT = (
    "RECORDING REMINDER ENABLED    RECORDING REMINDER ENABLED    RECORDING REMINDER ENABLED"
)
_SOPHIA_MODE_TICKER_HEIGHT = 30
_SOPHIA_MODE_TICKER_INTERVAL_MS = 24
_SOPHIA_MODE_TICKER_STEP_PX = 3


class SophiaModeTicker(QWidget):
    """Scrolling launch-surface indicator shown while the recording reminder is enabled."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("sophia_mode_ticker")
        self.setProperty("sophiaModeTickerActive", "false")
        self.setProperty("sophiaModeTickerText", _SOPHIA_MODE_TICKER_TEXT)
        self.setAccessibleName("Recording reminder enabled")
        self.setToolTip("Recording reminder enabled")
        self.setFixedHeight(_SOPHIA_MODE_TICKER_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        ticker_font = self.font()
        ticker_font.setFamily("Consolas")
        ticker_font.setBold(True)
        ticker_font.setPixelSize(13)
        self.setFont(ticker_font)

        self._offset = 0
        self._timer = QTimer(self)
        self._timer.setObjectName("sophia_mode_ticker_timer")
        self._timer.setInterval(_SOPHIA_MODE_TICKER_INTERVAL_MS)
        self._timer.timeout.connect(self._advance_ticker)
        self.setVisible(False)

    def set_sophia_mode_enabled(self, enabled: bool) -> None:
        if not enabled:
            self._timer.stop()
            self.setProperty("sophiaModeTickerActive", "false")
            self.setVisible(False)
            return

        self.setVisible(True)
        self.setProperty("sophiaModeTickerActive", "true")
        self._sync_scroll_offset()
        self._sync_motion()

    def _sync_motion(self) -> None:
        if self.property("sophiaModeTickerActive") == "true" and widget_animation_duration(self, 1):
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._offset = 0
        self.update()

    def event(self, event: QEvent) -> bool:
        if event.type() == STUDIO_MOTION_CHANGE:
            self._sync_motion()
        return super().event(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self.isVisible():
            return
        painter = QPainter(self)
        painter.setClipRect(self.rect())
        painter.setPen(QColor("#00d46a"))
        painter.setFont(self.font())
        metrics = painter.fontMetrics()
        text = f"{_SOPHIA_MODE_TICKER_TEXT}    "
        text_width = max(1, metrics.horizontalAdvance(text))
        baseline = (self.height() + metrics.ascent() - metrics.descent()) // 2
        x = self._offset
        while x > 0:
            x -= text_width
        while x < self.width():
            painter.drawText(x, baseline, text)
            x += text_width

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_scroll_offset()
        if self.isVisible():
            self.update()

    def _advance_ticker(self) -> None:
        if not self.isVisible() or self.width() <= 0:
            return
        text_width = self._ticker_text_width()
        next_offset = self._offset - _SOPHIA_MODE_TICKER_STEP_PX
        if next_offset <= -text_width:
            next_offset = 0
        self._offset = next_offset
        self.update()

    def _sync_scroll_offset(self) -> None:
        if self._offset <= -self._ticker_text_width():
            self._offset = 0

    def _ticker_text_width(self) -> int:
        return max(
            1,
            self.fontMetrics().horizontalAdvance(f"{_SOPHIA_MODE_TICKER_TEXT}    "),
        )


class HomePage(QWidget):
    """Launcher-oriented overview page for the current project."""

    def __init__(
        self,
        document: ProjectDocument,
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._document = document
        self.export_results_menu: QMenu | None = None
        self._collection_complete = False
        self._created_from = ""
        self._refresh_pending = False
        self._edit_setup_action: Callable[[], None] | None = None
        self._complete_setup_action: Callable[[], None] | None = None
        self.setObjectName("home_page")

        self.new_project_button = QPushButton("Create Project", self)
        self.new_project_button.setObjectName("home_create_project_button")
        self.import_project_button = QPushButton("Import Project Bundle", self)
        self.import_project_button.setObjectName("home_import_project_button")
        self.open_project_button = QPushButton("Open Project", self)
        self.open_project_button.setObjectName("home_open_project_button")
        self.launch_button = QPushButton("Launch Experiment", self)
        self.launch_button.setObjectName("home_launch_experiment_button")
        mark_home_launch_action(self.launch_button)
        self._launch_tooltip_text = "Checks fullscreen display and timing before playback."
        self._launch_status_tip_text = (
            "Launch Experiment with fullscreen display verification and timing checks."
        )
        self.edit_setup_button = QPushButton("Edit Setup", self)
        self.edit_setup_button.setObjectName("home_edit_setup_button")
        mark_secondary_action(self.edit_setup_button)

        for button in (
            self.new_project_button,
            self.import_project_button,
            self.open_project_button,
            self.edit_setup_button,
        ):
            button.setMinimumHeight(38)
            button.setMaximumHeight(38)
            button.setMinimumWidth(160)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.launch_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self.launch_status_label = StatusBadgeLabel("Setup Required", self, inline=True)
        self.launch_status_label.setObjectName("home_launch_status_indicator")
        self.launch_status_label.setMinimumHeight(34)
        self.launch_status_label.setWordWrap(False)
        self.launch_status_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
        )
        self.launch_status_summary = QLabel(self)
        self.launch_status_summary.setObjectName("home_launch_status_summary")
        mark_text_role(self.launch_status_summary, "supporting")
        self.launch_status_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.launch_status_summary.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        )
        self.launch_status_summary.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred,
        )
        self.launch_status_summary.setWordWrap(True)
        self.launch_status_summary.installEventFilter(self)
        self.launch_status_summary.setVisible(False)

        self.launch_surface = LaunchSurfaceFrame(
            frame_object_name="home_launch_panel",
            hero_object_name="home_hero_container",
            parent=self,
        )
        base_margins = self.launch_surface.page_layout.contentsMargins()
        self._launch_surface_base_margins = (
            base_margins.left(),
            base_margins.top(),
            base_margins.right(),
            base_margins.bottom(),
        )
        launch_panel = self.launch_surface.content_frame
        self.sophia_mode_ticker = SophiaModeTicker(launch_panel)
        self.launch_surface.content_layout.insertWidget(0, self.sophia_mode_ticker)
        launch_panel_layout = self.launch_surface.hero_layout
        launch_panel_layout.setSpacing(PAGE_SECTION_GAP)
        self.launch_surface.hero_container.setMinimumHeight(_HOME_HERO_MIN_HEIGHT)

        identity_layout = QGridLayout()
        identity_layout.setContentsMargins(0, 0, 0, 0)
        identity_layout.setHorizontalSpacing(PAGE_SECTION_GAP)
        identity_layout.setVerticalSpacing(6)
        identity_layout.setColumnStretch(1, 1)
        self.project_icon = create_home_project_icon(launch_panel)
        identity_text = QWidget(launch_panel)
        identity_text_layout = QVBoxLayout(identity_text)
        identity_text_layout.setContentsMargins(0, 0, 0, 0)
        identity_text_layout.setSpacing(6)

        self.current_project_header = QLabel(identity_text)
        self.current_project_header.setObjectName("home_current_project_header")
        mark_text_role(self.current_project_header, "pageTitle")
        self.current_project_header.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.current_project_header.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        self.current_project_header.setMinimumWidth(0)
        self.current_project_header.setTextFormat(Qt.TextFormat.PlainText)
        self.current_project_header.installEventFilter(self)

        self.current_project_subtitle = QLabel(identity_text)
        self.current_project_subtitle.setObjectName("home_current_project_subtitle")
        mark_text_role(self.current_project_subtitle, "supporting")
        self.current_project_subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.current_project_subtitle.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.current_project_subtitle.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        self.current_project_subtitle.installEventFilter(self)

        identity_text_layout.addWidget(self.current_project_header)
        identity_text_layout.addWidget(self.current_project_subtitle)
        self.setup_lock_label = QLabel("Setup locked", identity_text)
        self.setup_lock_label.setObjectName("home_setup_locked")
        mark_text_role(self.setup_lock_label, "supporting")
        identity_text_layout.addWidget(self.setup_lock_label)
        self.lock_setup_button = QPushButton("Lock Setup…", identity_text)
        self.lock_setup_button.setObjectName("home_lock_setup")
        mark_secondary_action(self.lock_setup_button)
        identity_text_layout.addWidget(self.lock_setup_button, alignment=Qt.AlignmentFlag.AlignLeft)
        identity_layout.addWidget(
            self.project_icon,
            0,
            0,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
        )
        identity_layout.addWidget(identity_text, 0, 1)
        identity_layout.addWidget(
            self.launch_status_label,
            0,
            2,
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
        )
        identity_layout.addWidget(self.launch_status_summary, 1, 1, 1, 2)
        launch_panel_layout.addLayout(identity_layout)

        self.project_update_notice = QWidget(launch_panel)
        self.project_update_notice.setObjectName("home_project_update_notice")
        update_layout = QHBoxLayout(self.project_update_notice)
        update_layout.setContentsMargins(0, 0, 0, 0)
        update_layout.setSpacing(PAGE_SECTION_GAP)
        self.project_update_label = QLabel(self.project_update_notice)
        self.project_update_label.setObjectName("home_project_update_label")
        self.project_update_label.setTextFormat(Qt.TextFormat.PlainText)
        self.project_update_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred,
        )
        self.project_update_label.setMinimumWidth(0)
        self.project_update_label.installEventFilter(self)
        self.project_update_button = QPushButton("Review update…", self.project_update_notice)
        self.project_update_button.setObjectName("home_project_update_button")
        mark_secondary_action(self.project_update_button)
        update_layout.addWidget(self.project_update_label, 1)
        update_layout.addWidget(self.project_update_button)
        self.project_update_notice.hide()
        launch_panel_layout.addWidget(self.project_update_notice)

        self._quick_action_buttons = (
            self.new_project_button,
            self.import_project_button,
            self.open_project_button,
            self.edit_setup_button,
        )
        action_layout = QGridLayout()
        self._quick_action_layout = action_layout
        self._quick_action_columns = 0
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setHorizontalSpacing(PAGE_SECTION_GAP)
        action_layout.setVerticalSpacing(PAGE_SECTION_GAP)
        for column, button in enumerate(self._quick_action_buttons):
            action_layout.addWidget(button, 0, column)
            action_layout.setColumnStretch(column, 1)
        launch_panel_layout.addLayout(action_layout)

        self.condition_count_value = self._new_value_label(
            "home_condition_count_value",
            role="primary",
        )
        self.block_count_value = self._new_value_label(
            "home_block_count_value",
            role="primary",
        )
        self.fixation_task_value = self._new_value_label("home_fixation_task_value")
        self.accuracy_task_value = self._new_value_label("home_accuracy_task_value")

        metrics_panel = QFrame(launch_panel)
        metrics_panel.setObjectName("home_metrics_panel")
        metrics_layout = QGridLayout(metrics_panel)
        metrics_layout.setContentsMargins(0, 0, 0, 0)
        metrics_layout.setHorizontalSpacing(0)
        metrics_layout.setVerticalSpacing(0)
        self._add_metric(metrics_layout, 0, "Conditions", self.condition_count_value)
        self.block_count_label = self._add_metric(
            metrics_layout, 1, "Blocks", self.block_count_value
        )
        self.fixation_heading = self._add_metric(
            metrics_layout, 2, "Fixation Cross", self.fixation_task_value,
        )
        self._add_metric(metrics_layout, 3, "Accuracy Tracking", self.accuracy_task_value)
        for column in range(4):
            metrics_layout.setColumnStretch(column, 1)
        launch_panel_layout.addWidget(metrics_panel)
        self.recording_summary = QLabel(self)
        self.recording_summary.setObjectName("home_recording_summary")
        self.recording_summary.setWordWrap(True)
        self.recording_summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.recording_summary.setTextInteractionFlags(
            Qt.TextInteractionFlag.LinksAccessibleByMouse
            | Qt.TextInteractionFlag.LinksAccessibleByKeyboard,
        )
        self.recording_summary.setOpenExternalLinks(False)
        self.recording_summary.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.recording_summary.installEventFilter(self)
        self.recording_summary.setStatusTip("Open recording settings")
        launch_panel_layout.addWidget(self.recording_summary)
        self.companion_status = QLabel(self)
        self.companion_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.companion_status.setWordWrap(True)
        self.companion_status.setTextFormat(Qt.TextFormat.PlainText)
        self.companion_status.hide()
        self._document.companion.changed.connect(self._refresh_companion)
        launch_panel_layout.addWidget(self.launch_button, 0, Qt.AlignmentFlag.AlignCenter)
        launch_panel_layout.addWidget(self.companion_status)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.launch_surface)

        apply_home_page_theme(self)
        self._sync_launch_button_geometry()
        self._sync_action_layout()

        self._document.project_changed.connect(self._refresh_after_document_update)
        self._document.session_plan_changed.connect(self._refresh_after_document_update)
        self.refresh()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            if getattr(self, "_theme_refreshing", False):
                return
            self._theme_refreshing = True
            try:
                apply_home_page_theme(self)
                if hasattr(self, "recording_summary"):
                    self._refresh_recording_summary()
                self._sync_launch_button_geometry()
                self._sync_action_layout()
                self._sync_hero_height()
            finally:
                self._theme_refreshing = False

    def _sync_launch_button_geometry(self) -> None:
        """Keep the hero launch action large enough for themed text and icon chrome."""

        metrics = self.launch_button.fontMetrics()
        icon_width = 0
        icon_height = 0
        if not self.launch_button.icon().isNull():
            icon_size = self.launch_button.iconSize()
            icon_width = icon_size.width()
            icon_height = icon_size.height()

        content_width = metrics.horizontalAdvance(self.launch_button.text())
        if icon_width:
            content_width += icon_width + _HOME_LAUNCH_BUTTON_ICON_GAP
        width = max(
            _HOME_LAUNCH_BUTTON_MIN_WIDTH,
            content_width + _HOME_LAUNCH_BUTTON_HORIZONTAL_CHROME,
        )
        height = max(
            _HOME_LAUNCH_BUTTON_MIN_HEIGHT,
            max(metrics.height(), icon_height) + _HOME_LAUNCH_BUTTON_VERTICAL_CHROME,
        )
        self.launch_button.setMinimumSize(width, height)
        self.launch_button.setFixedHeight(height)

    def set_top_chrome_offset(self, offset: int) -> None:
        """Keep the launch surface visually stable when main-window chrome is visible."""

        left, top, right, bottom = self._launch_surface_base_margins
        adjusted_top = max(0, top - max(0, offset))
        self.launch_surface.page_layout.setContentsMargins(left, adjusted_top, right, bottom)
        self.launch_surface.page_layout.activate()
        self.launch_surface.content_layout.activate()

    def bind_quick_actions(
        self,
        *,
        new_project_action: QAction,
        import_project_bundle_action: QAction,
        open_project_action: QAction,
        launch_action: QAction,
        review_results_action: QAction | None = None,
    ) -> None:
        self._bind_button_to_action(
            self.new_project_button,
            new_project_action,
            "Create Project",
        )
        self._bind_button_to_action(
            self.import_project_button,
            import_project_bundle_action,
            "Import Project Bundle",
        )
        self._bind_button_to_action(
            self.open_project_button,
            open_project_action,
            "Open Project",
        )
        self.launch_button.clicked.connect(
            lambda: (review_results_action if self._collection_complete and review_results_action
                     else launch_action).trigger()
        )
        if launch_action.toolTip():
            self._launch_tooltip_text = launch_action.toolTip()
        if launch_action.statusTip():
            self._launch_status_tip_text = launch_action.statusTip()
        self._set_status_indicator(self._status_report())

    def bind_navigation_actions(
        self,
        *,
        edit_setup: Callable[[], None],
        complete_setup: Callable[[], None] | None = None,
    ) -> None:
        self._edit_setup_action = edit_setup
        self._complete_setup_action = complete_setup or edit_setup
        self.edit_setup_button.clicked.connect(self._open_setup_from_home)

    def set_collection_state(self, complete: bool, created_from: str | None) -> None:
        if self._collection_complete != complete:
            if complete:
                self.launch_button.setIcon(QIcon())
            else:
                mark_home_launch_action(self.launch_button)
            self._sync_launch_button_geometry()
        self._collection_complete = complete
        self._created_from = created_from or ""
        self.refresh()

    def set_export_menu(self, menu: QMenu) -> None:
        self.export_results_menu = menu

    def set_project_update_notice(self, message: str) -> None:
        """Show library version news independently of experiment launch readiness."""
        self.project_update_label.setToolTip(message)
        self.project_update_label.setAccessibleDescription(message)
        self._refresh_project_update_notice()
        self.project_update_notice.setVisible(bool(message))

    def _refresh_after_document_update(self) -> None:
        if not self.isVisible():
            self._refresh_pending = True
            return
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        if self._refresh_pending:
            self.refresh()
        super().showEvent(event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "_quick_action_layout"):
            self._sync_action_layout()
            self._sync_hero_height()

    def _sync_action_layout(self) -> None:
        page_margins = self.launch_surface.page_layout.contentsMargins()
        content_margins = self.launch_surface.content_layout.contentsMargins()
        frame_margins = self.launch_surface.content_frame.contentsMargins()
        available_width = max(0, min(
            self.launch_surface.hero_container.maximumWidth(),
            self.width() - page_margins.left() - page_margins.right()
            - content_margins.left() - content_margins.right()
            - frame_margins.left() - frame_margins.right(),
        ))
        self.launch_surface.hero_container.setMinimumWidth(available_width)
        for button in self._quick_action_buttons:
            button.ensurePolished()
        button_width = max(max(button.minimumWidth(), button.sizeHint().width())
                           for button in self._quick_action_buttons)
        row_width = 4 * button_width + 3 * self._quick_action_layout.horizontalSpacing()
        columns = 4 if row_width <= available_width else 2
        if columns == self._quick_action_columns:
            return
        for button in self._quick_action_buttons:
            self._quick_action_layout.removeWidget(button)
        for column in range(4):
            self._quick_action_layout.setColumnStretch(column, 1 if column < columns else 0)
        for index, button in enumerate(self._quick_action_buttons):
            self._quick_action_layout.addWidget(button, index // columns, index % columns)
        self._quick_action_columns = columns
        self.launch_surface.hero_layout.setSpacing(6 if columns == 2 else PAGE_SECTION_GAP)

    def refresh(self) -> None:
        self._refresh_pending = False
        project = self._document.project
        session_settings = project.settings.session
        fixation_settings = project.settings.fixation_task
        ordered_conditions = self._document.ordered_conditions()
        report = self._status_report()

        self._refresh_project_title()
        description = " ".join(project.meta.description.split())
        if self._created_from:
            origin = f"Created from {self._created_from}"
            description = f"{origin} · {description}" if description else origin
        self.current_project_subtitle.setToolTip(description)
        self.current_project_subtitle.setAccessibleName(description)
        self.current_project_subtitle.setVisible(bool(description))
        self._refresh_text_preview(self.current_project_subtitle)

        self.condition_count_value.setText(str(len(ordered_conditions)))
        burst_mode = (
            is_attentional_blink_stream_project(project)
            and session_settings.randomize_across_blocks
        )
        ordinary = not is_attentional_blink_stream_project(project)
        self.block_count_label.setText(
            "Presentations" if ordinary else "Bursts" if burst_mode else "Blocks"
        )
        count = (
            session_presentation_count(project, ordered_conditions)
            if ordinary else session_settings.block_count * (
                len(ordered_conditions) if burst_mode else 1
            )
        )
        self.block_count_value.setText(str(count))
        self.block_count_value.setToolTip(
            f"{session_settings.block_count} bursts per SOA in random order." if burst_mode else
            "Total condition presentations, including repeats." if ordinary else ""
        )
        self.fixation_heading.setText(
            fixation_name(fixation_settings) if fixation_settings.peripheral else "Fixation Cross"
        )
        self.fixation_task_value.setText("Enabled" if fixation_settings.enabled else "Disabled")
        recall_enabled = any(
            binding.task_id == RECALL_TASK_ID
            for condition in ordered_conditions
            for binding in condition.post_task_bindings
        )
        self.accuracy_task_value.setText(
            "T1/T2 recall" if recall_enabled
            else "Enabled" if fixation_settings.accuracy_task_enabled else "Disabled"
        )
        self._refresh_sophia_mode_ticker()
        self._refresh_recording_summary()
        self._set_status_indicator(report)
        self._sync_action_layout()
        self.launch_surface.hero_layout.activate()
        self._sync_hero_height()

    def _refresh_recording_summary(self) -> None:
        summary = self._document.recording_setup_summary()
        try:
            backend = self._document.validate_recording_launch()
        except DocumentError:
            device_name = None
        else:
            if (
                backend == "serial"
                and self._document.recording_configuration.get("recording_backend")
                == "biosemi_active_three"
            ):
                backend = "biosemi_active_three"
            device_name = _HOME_RECORDING_DEVICE_NAMES.get(backend)
        display_text = f"Recording Device: {device_name}" if device_name else summary
        set_action_link_text(self.recording_summary, display_text, target="recording-settings")
        self.recording_summary.setToolTip(summary)
        self.recording_summary.setAccessibleName(display_text)
        self.recording_summary.setAccessibleDescription(f"{summary}\nOpen recording settings.")

    def _sync_hero_height(self) -> None:
        panel = self.launch_surface.hero_container
        layout = self.launch_surface.hero_layout
        panel.setMinimumHeight(max(
            _HOME_HERO_MIN_HEIGHT, layout.minimumSize().height(),
            layout.totalHeightForWidth(panel.width()),
        ))

    def _refresh_project_title(self) -> None:
        label = self.current_project_header
        name = self._document.project.meta.name
        label.setText(label.fontMetrics().elidedText(
            name, Qt.TextElideMode.ElideRight, label.contentsRect().width(),
        ))
        label.setToolTip(name)
        label.setAccessibleDescription(name)

    @staticmethod
    def _refresh_text_preview(label: QLabel) -> None:
        label.setText(label.fontMetrics().elidedText(
            label.toolTip(), Qt.TextElideMode.ElideRight, label.contentsRect().width(),
        ))

    def _refresh_project_update_notice(self) -> None:
        label = self.project_update_label
        label.setText(label.fontMetrics().elidedText(
            label.toolTip(), Qt.TextElideMode.ElideRight, label.contentsRect().width(),
        ))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if (
            event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent)
            and watched is self.recording_summary and self.recording_summary.isEnabled()
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and event.modifiers() in (
                Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier,
            )
        ):
            self.recording_summary.linkActivated.emit("recording-settings")
            return True
        if event.type() in (QEvent.Type.Resize, QEvent.Type.FontChange, QEvent.Type.StyleChange):
            if watched is getattr(self, "current_project_header", None):
                self._refresh_project_title()
            elif watched is getattr(self, "current_project_subtitle", None):
                self._refresh_text_preview(self.current_project_subtitle)
            elif (
                watched is self.launch_status_summary and not self.launch_status_summary.wordWrap()
            ):
                self._refresh_text_preview(self.launch_status_summary)
            elif watched is getattr(self, "project_update_label", None):
                self._refresh_project_update_notice()
        return super().eventFilter(watched, event)

    def _refresh_sophia_mode_ticker(self) -> None:
        self.sophia_mode_ticker.set_sophia_mode_enabled(
            self._document.require_biosemi_recording_confirmation
            and self._document.show_sophia_mode_ticker
        )

    def _status_report(self) -> LauncherReadinessReport:
        return _launcher_readiness_report(
            self._document,
            refresh_hz=self._status_refresh_hz(),
        )

    def _status_refresh_hz(self) -> float:
        preferred_refresh = self._document.project.settings.display.preferred_refresh_hz
        return float(preferred_refresh if preferred_refresh is not None else 60.0)

    def _refresh_companion(self) -> None:
        required = self._document.companion_required and not self._collection_complete
        show_status = required and not self._document.companion.playing
        blocker = self._document.companion_blocker() if required else ""
        if not self._collection_complete and hasattr(self, "_base_launch_badge"):
            state, label = self._base_launch_badge
            if show_status and blocker and self._launch_available:
                state, label = "warning", "Waiting for recording"
            self.launch_status_label.set_state(state, label)
        self.companion_status.setVisible(show_status)
        if show_status:
            emphasized = self._document.companion_family == "biosemi" and bool(blocker)
            mark_text_role(self.companion_status, "sectionTitle" if emphasized else "body",
                           refresh=True)
            self.companion_status.setText(self._document.companion_launch_notice(blocker))
        self.launch_button.setEnabled(getattr(self, "_launch_available", False) and not blocker)

    def _set_status_indicator(self, report: LauncherReadinessReport) -> None:
        locked = self._document.setup_locked
        self.setup_lock_label.setVisible(locked)
        self.lock_setup_button.setVisible(
            not locked and not self._collection_complete and report.badge_state == "ready"
        )
        if self._collection_complete:
            self.launch_button.setText("Review results")
            self.launch_button.setToolTip("See task accuracy and response times.")
            self.launch_button.setStatusTip("Review task accuracy and response times")
            self._launch_available = True
            self._refresh_companion()
            self.launch_status_label.set_state("ready", "Data Collection Complete")
            self.launch_status_summary.hide()
            self._set_setup_action_state(is_ready=True)
            self.edit_setup_button.setText("Export results")
            self._sync_launch_button_geometry()
            return
        self.launch_button.setText("Launch Experiment")
        self._base_launch_badge = report.badge_state, report.status_label
        is_ready = report.badge_state == "ready"
        local_display_check = report.status_label == "Check Local Display"
        self._launch_available = is_ready or local_display_check
        self._refresh_companion()
        self._set_setup_action_state(is_ready=is_ready or local_display_check)
        self.launch_status_summary.setText("")
        self.launch_status_summary.setToolTip("")
        self.launch_status_summary.setAccessibleName("")
        self.launch_status_summary.setVisible(False)
        if is_ready:
            self.launch_button.setToolTip(self._normal_launch_tooltip)
            self.launch_button.setStatusTip(self._normal_launch_status_tip)
            return
        blocker_text = report.first_blocker or report.status_summary
        self.launch_status_summary.setToolTip(blocker_text)
        self.launch_status_summary.setAccessibleName(blocker_text)
        self.launch_status_summary.setWordWrap(report.first_blocker is None)
        if report.first_blocker:
            self._refresh_text_preview(self.launch_status_summary)
        else:
            self.launch_status_summary.setText(blocker_text)
        self.launch_status_summary.setVisible(True)
        self.launch_button.setToolTip(blocker_text)
        self.launch_button.setStatusTip(blocker_text)

    def _set_setup_action_state(self, *, is_ready: bool) -> None:
        if is_ready or self._document.setup_locked:
            label = "View Setup" if self._document.setup_locked else "Edit Setup"
            self.edit_setup_button.setText(label)
            self.edit_setup_button.setProperty("primaryActionRole", "false")
            mark_secondary_action(self.edit_setup_button)
        else:
            self.edit_setup_button.setText("Complete Setup")
            self.edit_setup_button.setProperty("secondaryActionRole", "false")
            mark_primary_action(self.edit_setup_button)

    def _open_setup_from_home(self) -> None:
        if self._collection_complete:
            if self.export_results_menu:
                button = self.edit_setup_button
                self.export_results_menu.popup(button.mapToGlobal(button.rect().bottomLeft()))
            return
        report = self._status_report()
        is_ready = (
            report.badge_state == "ready" or report.status_label == "Check Local Display"
        )
        action = self._edit_setup_action if is_ready else self._complete_setup_action
        if action is not None:
            action()

    def _add_metric(
        self,
        layout: QGridLayout,
        column: int,
        label_text: str,
        value_widget: QLabel,
    ) -> QLabel:
        metric_cell = QFrame(self)
        metric_cell.setObjectName("home_metric_cell")
        cell_layout = QVBoxLayout(metric_cell)
        cell_layout.setContentsMargins(12, 10, 12, 10)
        cell_layout.setSpacing(4)
        row_label = QLabel(label_text, metric_cell)
        row_label.setObjectName("home_metric_label")
        row_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        value_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cell_layout.addWidget(row_label)
        cell_layout.addWidget(value_widget)
        layout.addWidget(metric_cell, 0, column)
        return row_label

    def _new_value_label(
        self,
        object_name: str,
        *,
        role: str = "secondary",
        selectable: bool = False,
    ) -> QLabel:
        label = QLabel(self)
        label.setObjectName(object_name)
        label.setProperty("homeValueRole", role)
        label.setWordWrap(True)
        if selectable:
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    @staticmethod
    def _bind_button_to_action(button: QPushButton, action: QAction, label: str) -> None:
        button.setText(label)
        # QAction falls back to its label when it has no explicit help.
        if action.toolTip() and action.toolTip() != label:
            button.setToolTip(action.toolTip())
        if action.statusTip():
            button.setStatusTip(action.statusTip())
        button.clicked.connect(lambda _checked=False, target=action: target.trigger())

    @property
    def _normal_launch_tooltip(self) -> str:
        return self._launch_tooltip_text

    @property
    def _normal_launch_status_tip(self) -> str:
        return self._launch_status_tip_text
