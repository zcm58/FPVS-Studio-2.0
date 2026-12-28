"""Welcome screen shown before a project document is opened. It presents entry actions for
creating or loading work without taking ownership of project scaffolding, compilation,
or runtime launch logic. The module owns introductory UI only; controller and document
layers handle application state transitions."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QKeyEvent, QResizeEvent
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QLabel,
    QMenu,
    QPushButton,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio import APP_NAME, __version__
from fpvs_studio.core.project_bundle import PROJECT_BUNDLE_SUFFIX
from fpvs_studio.gui.components import (
    LaunchSurfaceFrame,
    apply_welcome_window_theme,
    mark_text_role,
    mark_welcome_action,
    refresh_widget_style,
)
from fpvs_studio.gui.update_lifecycle import wait_for_website_export
from fpvs_studio.gui.welcome_bench import WelcomeBenchHost


class WelcomeWindow(WelcomeBenchHost):
    """Responsive start page for creating/opening FPVS projects."""

    create_requested = Signal()
    import_project_bundle_requested = Signal()
    project_bundle_dropped = Signal(object)
    manage_projects_requested = Signal()
    root_folder_setup_requested = Signal()
    settings_requested = Signal()
    update_requested = Signal()
    photodiode_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(760, 520)
        self.resize(1120, 720)
        self.setAcceptDrops(True)
        self._import_busy = False
        self._adopt_app_icon()

        self.launch_surface = LaunchSurfaceFrame(
            frame_object_name="welcome_content_frame",
            hero_object_name="welcome_hero_container",
            parent=self,
        )
        self.content_frame = self.launch_surface.content_frame
        self.hero_container = self.launch_surface.hero_container
        hero_layout = self.launch_surface.hero_layout
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # Keep the five central actions in place and use the frame's top inset.
        self.diagnostics_button = QPushButton("Diagnostics", self.content_frame)
        self.diagnostics_button.setObjectName("welcome_diagnostics_button")
        mark_welcome_action(self.diagnostics_button, "secondary")
        self.diagnostics_button.setStyleSheet("padding: 4px 18px 4px 10px;")
        self.diagnostics_menu = QMenu("Diagnostics", self.diagnostics_button)
        self.diagnostics_button.setMenu(self.diagnostics_menu)
        self.photodiode_test_action = self.diagnostics_menu.addAction("Photodiode Test")
        self.photodiode_test_action.setObjectName("photodiode_test_action")
        self.photodiode_test_action.triggered.connect(self.photodiode_requested.emit)
        self.launch_action = self.photodiode_test_action
        self.launch_surface.content_layout.setContentsMargins(44, 10, 44, 40)
        self.launch_surface.content_layout.insertWidget(
            0, self.diagnostics_button, 0, Qt.AlignmentFlag.AlignRight,
        )
        layout.addWidget(self.launch_surface)

        self.headline_label = QLabel(f"{APP_NAME} Version {__version__}", self.hero_container)
        self.headline_label.setObjectName("welcome_headline_label")
        self.headline_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark_text_role(self.headline_label, "pageTitle")
        hero_layout.addWidget(self.headline_label)
        self.update_button = QPushButton(self.hero_container)
        self.update_button.setObjectName("welcome_update_button")
        self.update_button.setToolTip("Check for updates and review the release before installing.")
        mark_welcome_action(self.update_button, "secondary")
        self.update_button.clicked.connect(self.update_requested.emit)
        self.update_button.hide()
        hero_layout.addWidget(self.update_button, 0, Qt.AlignmentFlag.AlignHCenter)

        self.bundle_drop_hint_label = QLabel("", self.hero_container)
        self.bundle_drop_hint_label.setObjectName("welcome_bundle_drop_hint")
        mark_text_role(self.bundle_drop_hint_label, "supporting")
        self.bundle_drop_hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.bundle_drop_hint_label.hide()

        self.action_container = QWidget(self.hero_container)
        self.action_container.setObjectName("welcome_action_container")
        self.action_layout = QGridLayout(self.action_container)
        self.action_layout.setHorizontalSpacing(12)
        self.action_layout.setVerticalSpacing(12)
        self.action_layout.setContentsMargins(0, 0, 0, 0)

        self.create_button = QPushButton("Create Project", self.hero_container)
        self.create_button.setObjectName("create_project_button")
        mark_welcome_action(self.create_button, "secondary")
        self.create_button.setMinimumHeight(52)
        self.create_button.clicked.connect(self.create_requested.emit)
        self.action_layout.addWidget(self.create_button, 0, 0)

        self.import_project_button = QPushButton("Import Project Bundle", self.hero_container)
        self.import_project_button.setObjectName("import_project_bundle_button")
        self.import_project_button.setToolTip(
            f"Drop a {PROJECT_BUNDLE_SUFFIX} file anywhere in this window."
        )
        mark_welcome_action(self.import_project_button, "secondary")
        self.import_project_button.setMinimumHeight(52)
        self.import_project_button.clicked.connect(
            self.import_project_bundle_requested.emit
        )
        self.action_layout.addWidget(self.import_project_button, 0, 1)

        self.manage_projects_button = QPushButton("Open Project", self.hero_container)
        self.manage_projects_button.setObjectName("open_projects_button")
        mark_welcome_action(self.manage_projects_button, "primary")
        self.manage_projects_button.setDefault(True)
        self.manage_projects_button.setMinimumHeight(52)
        self.manage_projects_button.clicked.connect(self.manage_projects_requested.emit)
        self.action_layout.addWidget(self.manage_projects_button, 1, 0)

        self.root_folder_setup_button = QPushButton(
            "Change Root Folder…",
            self.hero_container,
        )
        self.root_folder_setup_button.setObjectName("welcome_root_folder_setup_button")
        mark_welcome_action(self.root_folder_setup_button, "secondary")
        self.root_folder_setup_button.setMinimumHeight(52)
        self.root_folder_setup_button.clicked.connect(
            self.root_folder_setup_requested.emit
        )
        self.action_layout.addWidget(self.root_folder_setup_button, 1, 1)
        self.settings_button = QPushButton("Settings…", self.hero_container)
        self.settings_button.setObjectName("welcome_settings_button")
        mark_welcome_action(self.settings_button, "secondary")
        self.settings_button.setMinimumHeight(38)
        self.settings_button.clicked.connect(self.settings_requested.emit)
        self.action_layout.addWidget(self.settings_button, 2, 0, 1, 2)
        hero_layout.addWidget(
            self.action_container,
            0,
            Qt.AlignmentFlag.AlignHCenter,
        )
        hero_layout.addWidget(self.bundle_drop_hint_label)

        self._apply_theme_styles()
        self.setTabOrder(self.manage_projects_button, self.create_button)
        self.setTabOrder(self.create_button, self.import_project_button)
        self.setTabOrder(self.import_project_button, self.root_folder_setup_button)
        self.setTabOrder(self.root_folder_setup_button, self.settings_button)
        self.setTabOrder(self.settings_button, self.diagnostics_button)
        self.manage_projects_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if self._import_busy or self.is_launch_busy() or wait_for_website_export(self):
            event.ignore()
            return
        bundle_path = self._bundle_path_from_mime_data(event.mimeData())
        if bundle_path is None:
            event.ignore()
            return
        event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        if self._import_busy or self.is_launch_busy():
            event.ignore()
            return
        bundle_path = self._bundle_path_from_mime_data(event.mimeData())
        if bundle_path is None:
            event.ignore()
            return
        event.acceptProposedAction()
        self.project_bundle_dropped.emit(bundle_path)

    def set_import_busy(self, busy: bool) -> None:
        """Prevent conflicting Welcome actions while a bundle import is active."""

        self._import_busy = bool(busy)
        self.launch_action.setEnabled(not self._import_busy and not self.is_launch_busy())
        for button in (
            self.create_button,
            self.import_project_button,
            self.manage_projects_button,
            self.root_folder_setup_button,
            self.settings_button,
            self.diagnostics_button,
            self.update_button,
        ):
            button.setEnabled(not self._import_busy)
        self.bundle_drop_hint_label.setText("Importing project…" if self._import_busy else "")
        self.bundle_drop_hint_label.setVisible(self._import_busy)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and event.modifiers() == Qt.KeyboardModifier.NoModifier
        ):
            button = self.focusWidget()
            if not isinstance(button, QPushButton):
                button = self.manage_projects_button
            if button.isEnabled() and not event.isAutoRepeat():
                button.click()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._import_busy or self.is_launch_busy():
            event.ignore()
            return
        super().closeEvent(event)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            if getattr(self, "_theme_refreshing", False):
                return
            self._theme_refreshing = True
            try:
                self._apply_theme_styles()
            finally:
                self._theme_refreshing = False

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        if hasattr(self, "action_container"):
            self._sync_action_layout()

    def _apply_theme_styles(self) -> None:
        apply_welcome_window_theme(self)
        action_buttons = (
            self.create_button,
            self.import_project_button,
            self.manage_projects_button,
            self.root_folder_setup_button,
            self.settings_button,
        )
        for button in action_buttons:
            refresh_widget_style(button)
        # The Welcome stylesheet contributes ten pixels of padding and one pixel
        # of border on each side of the text.
        horizontal_chrome = 22
        button_width = max(
            220,
            *(
                button.fontMetrics().horizontalAdvance(button.text()) + horizontal_chrome
                for button in action_buttons
            ),
        )
        for button in action_buttons:
            button.setFixedWidth(button_width)
        self._welcome_button_width = button_width
        self._sync_action_layout()

    def _sync_action_layout(self) -> None:
        if not hasattr(self, "_welcome_button_width"):
            return
        page_margins = self.launch_surface.page_layout.contentsMargins()
        content_margins = self.launch_surface.content_layout.contentsMargins()
        available_width = max(
            0,
            min(
                self.hero_container.maximumWidth(),
                self.width()
                - page_margins.left()
                - page_margins.right()
                - content_margins.left()
                - content_margins.right(),
            ),
        )
        two_column_width = (self._welcome_button_width * 2) + 12
        columns = 2 if two_column_width <= available_width else 1
        if getattr(self, "_action_columns", None) != columns:
            buttons = (
                self.manage_projects_button,
                self.create_button,
                self.import_project_button,
                self.root_folder_setup_button,
            )
            for button in buttons:
                self.action_layout.removeWidget(button)
            self.action_layout.removeWidget(self.settings_button)
            self.action_container.setProperty("compactActions", columns == 1)
            self.launch_surface.hero_layout.setSpacing(10 if columns == 1 else 18)
            for button in (*buttons, self.settings_button):
                button.setMinimumHeight(
                    38 if columns == 1 or button is self.settings_button else 52,
                )
                refresh_widget_style(button)
            if columns == 2:
                positions = ((0, 0), (0, 1), (1, 0), (1, 1))
                self.action_layout.setVerticalSpacing(12)
            else:
                positions = ((0, 0), (1, 0), (2, 0), (3, 0))
                self.action_layout.setVerticalSpacing(4)
            for button, (row, column) in zip(buttons, positions, strict=True):
                self.action_layout.addWidget(button, row, column)
            self.action_layout.addWidget(
                self.settings_button, 2 if columns == 2 else 4, 0, 1, columns,
                Qt.AlignmentFlag.AlignHCenter,
            )
            self._action_columns = columns

        margins = self.action_layout.contentsMargins()
        self.action_container.setFixedWidth(
            (self._welcome_button_width * columns)
            + (self.action_layout.horizontalSpacing() if columns == 2 else 0)
            + margins.left()
            + margins.right()
        )
        self.action_layout.invalidate()
        self.action_container.setFixedHeight(self.action_layout.sizeHint().height())
        self.action_container.updateGeometry()
        self.hero_container.setMinimumWidth(self.action_container.width())
        self.hero_container.updateGeometry()

    def _adopt_app_icon(self) -> None:
        app = QApplication.instance()
        if isinstance(app, QApplication) and not app.windowIcon().isNull():
            self.setWindowIcon(app.windowIcon())
            return
        if self.windowIcon().isNull():
            fallback_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
            if not fallback_icon.isNull():
                self.setWindowIcon(fallback_icon)

    @staticmethod
    def _bundle_path_from_mime_data(mime_data: object) -> Path | None:
        if not hasattr(mime_data, "urls"):
            return None
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.suffix.lower() == PROJECT_BUNDLE_SUFFIX:
                return path
        return None
