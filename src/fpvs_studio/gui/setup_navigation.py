"""Keyboard-accessible navigation for the experiment workspace."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.gui.components import refresh_widget_style
from fpvs_studio.gui.design_system import (
    WORKSPACE_ACCENT,
    WORKSPACE_FOREGROUND,
    WORKSPACE_MUTED,
)
from fpvs_studio.gui.workspace_icons import workspace_icon

_ICONS = (
    "project",
    "people",
    "layers",
    "timing",
    "display",
    "size",
    "fixation",
    "response",
    "review",
)
_GROUPS = {0: "Experiment", 2: "Design", 4: "Presentation"}


class SetupNavigation(QFrame):
    """Keep step numbers stable when a researcher jumps between settings."""

    step_requested = Signal(int)
    screens_requested = Signal()

    def __init__(self, titles: tuple[str, ...], parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("setup_wizard_progress_steps")
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.setFixedWidth(204)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 14)
        layout.setSpacing(3)
        title = QHBoxLayout()
        title.setContentsMargins(9, 0, 0, 8)
        title.setSpacing(8)
        mark = QLabel(self)
        mark.setPixmap(workspace_icon("wave", WORKSPACE_ACCENT).pixmap(26, 26))
        title.addWidget(mark)
        heading = QLabel("FPVS Studio", self)
        heading.setObjectName("workspace_brand")
        title.addWidget(heading, 1)
        layout.addLayout(title)
        self.step_items: list[QPushButton] = []
        self.step_labels: list[QLabel] = []
        self.step_circles: list[QLabel] = []
        self._icons: list[QLabel] = []
        self._active = -1
        self._jumps: bool | None = None
        for index, (text, icon) in enumerate(zip(titles, _ICONS, strict=True)):
            if index in _GROUPS:
                group = QLabel(_GROUPS[index], self)
                group.setObjectName("workspace_group")
                layout.addWidget(group)
            if icon == "review":
                layout.addStretch(1)
            button, label, image, number = self._row(text, icon)
            suffix = "_".join(text.lower().replace("&", "").split())
            button.setObjectName(f"setup_wizard_step_{index + 1}_{suffix}")
            number.setText(str(index + 1))
            number.setFixedWidth(15)
            button.setAccessibleName(f"Step {index + 1} of {len(titles)}, {text}")
            button.clicked.connect(lambda checked=False, i=index: self.step_requested.emit(i))
            layout.addWidget(button)
            self.step_items.append(button)
            self.step_labels.append(label)
            self.step_circles.append(number)
            self._icons.append(image)
            if icon == "layers":
                self.screens, _, _, _ = self._row("Participant screens", "screens")
                self.screens.setAccessibleName("Participant screens for the selected condition")
                self.screens.clicked.connect(self.screens_requested.emit)
                layout.addWidget(self.screens)

    def _row(self, title: str, icon: str) -> tuple[QPushButton, QLabel, QLabel, QLabel]:
        button = QPushButton(self)
        button.setObjectName("setup_participant_screens")
        button.setProperty("workspaceRoute", "true")
        button.setToolTip(title)
        button.setAutoDefault(False)
        button.setFixedHeight(38)
        row = QHBoxLayout(button)
        row.setContentsMargins(10, 0, 9, 0)
        row.setSpacing(8)
        image = QLabel(button)
        image.setPixmap(workspace_icon(icon, WORKSPACE_MUTED).pixmap(18, 18))
        label = QLabel(title, button)
        number = QLabel(button)
        number.setObjectName("workspace_number")
        number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for child in (image, label, number):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(image)
        row.addWidget(label, 1)
        row.addWidget(number)
        return button, label, image, number

    def set_navigation_enabled(self, enabled: bool) -> None:
        if self._jumps == enabled:
            return
        self._jumps = enabled
        for button, label in zip(self.step_items, self.step_labels, strict=True):
            button.setEnabled(enabled)
            button.setToolTip(label.text() if enabled else f"{label.text()} · Use Back or Next")

    def set_active_index(self, index: int, *, completed_steps: set[int] | None = None) -> None:
        for i, number in enumerate(self.step_circles):
            done = i < index and completed_steps is not None and i in completed_steps
            number.setText("\u2713" if done else str(i + 1))
        if index == self._active:
            return
        for i in (self._active, index):
            if i < 0:
                continue
            active = i == index
            for widget in (self.step_items[i], self.step_labels[i], self.step_circles[i]):
                widget.setProperty("setupProgressState", "current" if active else "inactive")
                refresh_widget_style(widget)
            color = WORKSPACE_ACCENT if active else WORKSPACE_FOREGROUND
            self._icons[i].setPixmap(workspace_icon(_ICONS[i], color).pixmap(18, 18))
        self._active = index
