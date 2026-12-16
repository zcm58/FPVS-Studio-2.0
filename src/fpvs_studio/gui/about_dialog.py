"""Read-only EEG marker reference for the open project."""

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio import __version__
from fpvs_studio.core.masking import MaskingEventTriggers, condition_masking
from fpvs_studio.core.models import AttentionalBlinkStreamSettings, ProjectFile
from fpvs_studio.core.trigger_codes import (
    EARLY_STOP_CODE,
    LINKED_RESTART_CODE,
    LOCKED_ODDBALL_TRIGGER_CODE,
    SESSION_MARKERS,
)
from fpvs_studio.gui.components import DialogHeader, apply_dialog_theme, mark_text_role


def _defaults() -> list[tuple[str, str]]:
    masking = MaskingEventTriggers()
    blink = AttentionalBlinkStreamSettings()
    return [
        ("Assigned", "Condition start (usually 1 for the first condition)"),
        (
            str(LOCKED_ODDBALL_TRIGGER_CODE),
            "Oddball, first target (T1) or optional masking target onset",
        ),
        (str(blink.t2_trigger_code), "Second target (T2) in attentional blink"),
        (str(masking.mask_onset_code), "Mask onset when masking markers are enabled"),
        (str(masking.catch_slot_onset_code), "Catch slot onset when masking markers are enabled"),
        (str(EARLY_STOP_CODE), "Early stop (reserved by FPVS Studio)"),
        (str(LINKED_RESTART_CODE), "Linked session restart (reserved by FPVS Studio)"),
        ("Off", "Distractor onset in attentional blink (optional)"),
        ("0", "Idle or reset only"),
    ]


def _project_codes(project: ProjectFile) -> list[tuple[str, str]]:
    """List configured assignments without compiling, accessing files or opening a port."""
    oddball = project.settings.triggers.oddball_trigger_code
    markers: set[tuple[int, str]] = set()
    starts: list[tuple[int, str]] = []
    for condition in project.conditions:
        starts.append((condition.trigger_code, f"Start — {condition.name}"))
        masking = condition_masking(project, condition)
        if masking:
            if masking.catch_trial:
                markers.add((masking.catch_trial.trigger_code, f"Catch start — {masking.variant}"))
            if events := masking.event_triggers:
                if not condition.masking_catch:
                    markers.add((oddball, "Masking target onset"))
                if condition.masking_catch or masking.catch_trial:
                    markers.add((events.catch_slot_onset_code, "Catch slot onset"))
                markers.add((events.mask_onset_code, "Mask onset"))
        elif blink := condition.attentional_blink:
            markers.add((oddball, "First target (T1)"))
            if not (isinstance(blink, AttentionalBlinkStreamSettings)
                    and blink.omit_first_t2 and blink.target_count == 1):
                markers.add((blink.t2_trigger_code, f"Second target (T2) — {condition.name}"))
            if isinstance(blink, AttentionalBlinkStreamSettings) and blink.distractor_trigger_code:
                markers.add((blink.distractor_trigger_code, f"Distractor — {condition.name}"))
        else:
            markers.add((oddball, "Oddball onset"))
    if not starts:
        return [("—", "No conditions in this project")]
    return [
        (str(code), f"Reserved — change {event}" if code in SESSION_MARKERS else event)
        for code, event in sorted([*starts, *markers])
    ]


def _table(rows: list[tuple[str, str]], name: str) -> QTableWidget:
    table = QTableWidget(len(rows), 2)
    table.setAccessibleName(name)
    table.setHorizontalHeaderLabels(["Code", "Event"])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setWordWrap(False)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(max(34, table.fontMetrics().height() + 14))
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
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
        layout.setSpacing(12)
        self.header = DialogHeader(
            f"FPVS Studio version {__version__}",
            "Developed by Zack Murphy, Neural Engineering Research Division, "
            "Mississippi State University",
            parent=self,
        )
        layout.addWidget(self.header)
        title = QLabel("EEG trigger codes", self)
        mark_text_role(title, "sectionTitle")
        layout.addWidget(title)
        self.tabs = QTabWidget(self)
        self.defaults = _table(_defaults(), "Default trigger codes")
        self.assignments = _table(_project_codes(project), "Project trigger codes")
        self.tabs.addTab(self.defaults, "Studio defaults")
        self.tabs.addTab(self.assignments, "This project")
        layout.addWidget(self.tabs, 1)
        self.recovery = QLabel(
            "Codes 58 and 59 are reserved for FPVS Studio. A standalone rerun does not "
            "send a restart marker.", self,
        )
        self.recovery.setWordWrap(True)
        layout.addWidget(self.recovery)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        apply_dialog_theme(self)
