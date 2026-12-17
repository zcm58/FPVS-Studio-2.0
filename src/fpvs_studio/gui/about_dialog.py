"""Studio version, EEG trigger reference and developer credits."""

from html import escape

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTabBar,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio import __version__
from fpvs_studio.core.masking import condition_masking
from fpvs_studio.core.models import AttentionalBlinkStreamSettings, ProjectFile
from fpvs_studio.core.trigger_codes import (
    RESERVED_TRIGGER_CODES,
    is_reserved_assignment,
    start_code_conflicts,
)
from fpvs_studio.gui.components import DialogHeader, apply_dialog_theme, mark_text_role
from fpvs_studio.gui.design_system import resolve_studio_theme
from fpvs_studio.gui.detection_motion import PreviewValue


class _CodeTabs(QTabBar):
    """Track the choice between reserved and project codes without delaying the table."""

    def __init__(self, parent: QTabWidget) -> None:
        super().__init__(parent)
        self.setObjectName("trigger_code_tabs")
        self.indicator = PreviewValue(self, duration_ms=150)
        self.currentChanged.connect(self._choose)

    def _choose(self, index: int) -> None:
        self.indicator.move_to(index, animate=True)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if self.count() != 2:
            return
        first, second = self.tabRect(0), self.tabRect(1)
        t = self.indicator.value
        left = first.x() + (second.x() - first.x()) * t
        width = first.width() + (second.width() - first.width()) * t
        color = resolve_studio_theme(self.window().palette()).primary
        with QPainter(self) as painter:
            painter.fillRect(QRectF(left, self.height() - 2, width, 2), QColor(color))


def _assignment(code: int, event: str, *, oddball: bool = False) -> tuple[int, str]:
    if is_reserved_assignment(code, oddball=oddball):
        event = f"Reserved — change {event}"
    return code, event


def _project_codes(project: ProjectFile) -> list[tuple[str, str]]:
    """List configured assignments without compiling, accessing files or opening a port."""
    oddball = _assignment(
        project.settings.triggers.oddball_trigger_code, "Oddball onset", oddball=True,
    )
    markers: set[tuple[int, str]] = set()
    starts: list[tuple[int, str]] = []
    for condition in project.conditions:
        name = condition.name
        starts.append(_assignment(condition.trigger_code, f"Start — {name}"))
        masking = condition_masking(project, condition)
        if masking:
            if masking.catch_trial:
                markers.add(_assignment(
                    masking.catch_trial.trigger_code, f"Catch start — {masking.variant}",
                ))
            if events := masking.event_triggers:
                if not condition.masking_catch:
                    markers.add(oddball)
                if condition.masking_catch or masking.catch_trial:
                    markers.add(_assignment(
                        events.catch_slot_onset_code, f"Catch slot onset — {name}",
                    ))
                markers.add(_assignment(events.mask_onset_code, f"Mask onset — {name}"))
        elif blink := condition.attentional_blink:
            markers.add(oddball)
            if not (isinstance(blink, AttentionalBlinkStreamSettings)
                    and blink.omit_first_t2 and blink.target_count == 1):
                markers.add(_assignment(blink.t2_trigger_code, f"Additional target — {name}"))
            if isinstance(blink, AttentionalBlinkStreamSettings) and blink.distractor_trigger_code:
                markers.add(_assignment(blink.distractor_trigger_code, f"Distractor — {name}"))
        else:
            markers.add(oddball)
    if not starts:
        return [("—", "No conditions in this project")]
    shared = start_code_conflicts(project).keys() - RESERVED_TRIGGER_CODES.keys()
    return [
        (str(code), f"Code conflict — {event}" if code in shared else event)
        for code, event in sorted([*starts, *markers])
    ]


def _table(rows: list[tuple[str, str]], name: str) -> QTableWidget:
    table = QTableWidget(len(rows), 2)
    table.setObjectName("trigger_code_table")
    table.setAccessibleName(name)
    table.setHorizontalHeaderLabels(["Code", "Event"])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setWordWrap(False)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.verticalHeader().setMinimumSectionSize(22)
    table.verticalHeader().setDefaultSectionSize(max(24, table.fontMetrics().height() + 7))
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
    table.setColumnWidth(0, max(88, table.fontMetrics().horizontalAdvance("Code") + 24))
    header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setToolTip(f"<qt>{escape(value)}</qt>")
            table.setItem(row, column, item)
    return table


class AboutDialog(QDialog):
    def __init__(self, project: ProjectFile, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("About FPVS Studio")
        self.setMinimumSize(640, 480)
        self.resize(740, 540)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        self.header = DialogHeader(f"FPVS Studio version {__version__}", parent=self)
        layout.addWidget(self.header)
        title = QLabel("EEG trigger codes", self)
        mark_text_role(title, "sectionTitle")
        layout.addWidget(title)
        self.tabs = QTabWidget(self)
        self.tabs.setTabBar(_CodeTabs(self.tabs))
        reserved = [(str(code), event) for code, event in RESERVED_TRIGGER_CODES.items()]
        self.reserved = _table(reserved, "Reserved trigger codes")
        self.reserved.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.assignments = _table(_project_codes(project), "Project trigger codes")
        self.tabs.addTab(self.reserved, "Reserved codes")
        self.tabs.addTab(self.assignments, "This project")
        layout.addWidget(self.tabs, 1)
        self.recovery = QLabel(
            "Choose an unreserved code for each condition start.\n"
            "Standalone reruns send no restart marker.", self,
        )
        self.recovery.setWordWrap(True)
        mark_text_role(self.recovery, "supporting")
        footer = QHBoxLayout()
        footer.setSpacing(16)
        footer.addWidget(self.recovery, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        layout.addLayout(footer)
        apply_dialog_theme(self)


class CreditsDialog(QDialog):
    """Standalone developer attribution available from Help."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("FPVS Studio Credits")
        self.setMinimumSize(320, 160)
        self.resize(380, 176)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        self.header = DialogHeader(
            "Developed by Zack Murphy",
            "Neural Engineering Research Division\nMississippi State University",
            parent=self,
        )
        for label in (self.header.title_label, self.header.subtitle_label):
            label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
                | Qt.TextInteractionFlag.TextSelectableByKeyboard
            )
        layout.addWidget(self.header)
        layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        buttons.setFocus()
        apply_dialog_theme(self)
