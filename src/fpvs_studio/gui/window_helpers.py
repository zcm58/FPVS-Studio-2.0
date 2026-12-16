"""Shared helpers for the FPVS Studio main window pages."""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QTextEdit,
    QWidget,
)

from fpvs_studio.core.contrast_modulation import SINUSOIDAL_NEUTRAL_BACKGROUND_COLOR
from fpvs_studio.core.enums import (
    DutyCycleMode,
    InterConditionMode,
    StimulusModality,
    StimulusVariant,
    ValidationSeverity,
)
from fpvs_studio.core.masking import MaskingSettings, condition_masking
from fpvs_studio.core.models import (
    AttentionalBlinkStreamSettings,
    Condition,
    ImageResolution,
    ProjectFile,
)
from fpvs_studio.core.session_ordering import effective_condition_presentation_count
from fpvs_studio.core.special_conditions import DRAFT_NOTICE
from fpvs_studio.gui.design_system import (
    CONTENT_MAX_WIDTHS,
    elide_middle,
)
from fpvs_studio.gui.document import ProjectDocument
from fpvs_studio.gui.error_dialogs import decorate_error_dialog
from fpvs_studio.support.error_explanations import ErrorExplanation

_CYCLE_HELP_TEXT = "Cycle = one turn of base presentations plus one oddball presentation."
_FIXATION_FEASIBILITY_TOOLTIP_TEXT = (
    "Derived from each condition's duration and the current fixation timing settings."
)
_RUNTIME_BACKGROUND_COLOR_PRESETS: tuple[tuple[str, str], ...] = (
    ("Black", "#000000"),
    ("Dark Gray", "#101010"),
    ("Neutral Gray", SINUSOIDAL_NEUTRAL_BACKGROUND_COLOR),
)
_IMAGE_PRESENTATION_MODES = (
    DutyCycleMode.CONTINUOUS,
    DutyCycleMode.BLANK_50,
    DutyCycleMode.SINUSOIDAL,
)
_LAUNCH_INTERSTITIAL_DURATION_MS = 700
_PAGE_WIDTH_PRESETS: dict[str, int] = CONTENT_MAX_WIDTHS


def _color_text(value: str | tuple[int, int, int]) -> str:
    return value if isinstance(value, str) else QColor(*value).name().upper()


def _select_color_combo_value(combo: QComboBox, color: str) -> None:
    with QSignalBlocker(combo):
        index = combo.findData(color)
        if index < 0:
            # Keep a single custom value, including imported colors, before Custom.
            index = int(combo.property("presetCount"))
            if combo.count() == index + 1:
                combo.insertItem(index, color, userData=color)
            else:
                combo.setItemText(index, color)
                combo.setItemData(index, color)
            combo.setItemData(index, QColor(color), Qt.ItemDataRole.DecorationRole)
        combo.setCurrentIndex(index)


def _show_error_dialog(
    parent: QWidget | None, title: str, error: Exception, *, message: str | None = None,
) -> None:
    """Show one user-facing error dialog with expandable details."""

    dialog = QMessageBox(parent)
    dialog.setIcon(QMessageBox.Icon.Critical)
    dialog.setWindowTitle(title)
    dialog.setText(str(error))
    dialog.setDetailedText(
        "".join(traceback.format_exception(type(error), error, error.__traceback__))
    )
    explanation = ErrorExplanation(message, "") if message is not None else None
    decorate_error_dialog(dialog, error, explanation=explanation)
    if not isinstance(error, (ValueError, FileNotFoundError)):
        logging.getLogger(__name__).error("%s", title,
                                         exc_info=(type(error), error, error.__traceback__))
    dialog.exec()


def _coerce_exception(error: object) -> Exception:
    """Normalize arbitrary Qt signal payloads for error-dialog helpers."""

    return error if isinstance(error, Exception) else RuntimeError(str(error))


def _configure_centered_page_header_label(label: QLabel) -> None:
    """Configure a page-header label to span the page band and center its text."""

    label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)


def _variant_label(variant: StimulusVariant) -> str:
    return {
        StimulusVariant.ORIGINAL: "Original",
        StimulusVariant.GRAYSCALE: "Grayscale",
        StimulusVariant.ROT180: "Orientation-Inverted (180 deg)",
        StimulusVariant.PHASE_SCRAMBLED: "Fourier Phase-Scrambled",
    }[variant]


def _duty_cycle_label(mode: DutyCycleMode) -> str:
    return {
        DutyCycleMode.CONTINUOUS: "Continuous",
        DutyCycleMode.BLANK_50: "50% Blank",
        DutyCycleMode.SINUSOIDAL: "Contrast Modulation",
    }[mode]


def _timing_template_label(mode: DutyCycleMode) -> str:
    return {
        DutyCycleMode.CONTINUOUS: "Continuous Display",
        DutyCycleMode.BLANK_50: "50% Blank",
        DutyCycleMode.SINUSOIDAL: "Sinusoidal Contrast Modulation",
    }[mode]


def _sync_timing_template_combo(
    combo: QComboBox,
    *,
    modality: StimulusModality,
    selected_mode: DutyCycleMode | None,
) -> None:
    """Expose contrast modulation only for image-condition authoring."""

    modes = (
        _IMAGE_PRESENTATION_MODES
        if modality == StimulusModality.IMAGE
        else _IMAGE_PRESENTATION_MODES[:2]
    )
    displayed_modes = tuple(combo.itemData(index) for index in range(combo.count()))
    with QSignalBlocker(combo):
        if displayed_modes != modes:
            combo.clear()
            for mode in modes:
                combo.addItem(_timing_template_label(mode), userData=mode)
        selected_index = combo.findData(selected_mode) if selected_mode is not None else -1
        combo.setCurrentIndex(selected_index)

    if modality == StimulusModality.IMAGE:
        guidance = (
            "Sinusoidal Contrast Modulation fades images to the selected background."
        )
    else:
        guidance = (
            "Word conditions support Continuous Display and 50% Blank. "
            "Switching an image condition to Words resets Sinusoidal Contrast Modulation to "
            "Continuous Display."
        )
    combo.setToolTip(guidance)
    combo.setAccessibleName("Presentation mode")
    combo.setAccessibleDescription(guidance)


def _transition_label(mode: InterConditionMode) -> str:
    return {
        InterConditionMode.FIXED_BREAK: "Fixed Break",
        InterConditionMode.MANUAL_CONTINUE: "Manual Continue",
    }[mode]


def _resolution_text(width_height: ImageResolution | None) -> str:
    if width_height is None:
        return "Not imported"
    return f"{width_height.width_px} x {width_height.height_px}"


def _sync_text_editor_contents(editor: QTextEdit | QPlainTextEdit, text: str) -> None:
    """Update a text editor only when external state actually changed."""

    if editor.toPlainText() == text:
        return

    cursor = editor.textCursor()
    anchor = cursor.anchor()
    position = cursor.position()
    had_focus = editor.hasFocus()

    with QSignalBlocker(editor):
        editor.setPlainText(text)

    if not had_focus:
        return

    restored_cursor = editor.textCursor()
    restored_cursor.setPosition(min(anchor, len(text)))
    move_mode = (
        QTextCursor.MoveMode.KeepAnchor if anchor != position else QTextCursor.MoveMode.MoveAnchor
    )
    restored_cursor.setPosition(min(position, len(text)), move_mode)
    editor.setTextCursor(restored_cursor)


def _set_form_row_visible(layout: QFormLayout, field: QWidget, visible: bool) -> None:
    label = layout.labelForField(field)
    if label is not None:
        label.setVisible(visible)
    field.setVisible(visible)


def _prefixed_object_name(prefix: str, name: str) -> str:
    if not prefix:
        return name
    return f"{prefix}{name}"


@dataclass(frozen=True)
class LauncherReadinessReport:
    status_label: str
    badge_state: str
    status_summary: str
    readiness_items: tuple[str, ...]
    first_blocker: str | None = None


def _truncate_line(value: str, max_length: int) -> str:
    return elide_middle(value, max_length)


def _configure_read_only_list(widget: QListWidget) -> None:
    widget.setSelectionMode(QListWidget.SelectionMode.NoSelection)
    widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    widget.setWordWrap(True)
    widget.setSpacing(2)
    widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    widget.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)


def _set_list_items(widget: QListWidget, lines: list[str] | tuple[str, ...]) -> None:
    widget.clear()
    for index, line in enumerate(lines):
        widget.addItem(line)
        item = widget.item(index)
        if item is not None:
            item.setToolTip(line)


def _mixed_presentation_order(project: ProjectFile, total: int) -> str:
    """Mirror the ordinary pool first, including all catches in the masking total."""
    ordinary = sum(
        effective_condition_presentation_count(project, condition)
        for condition in project.conditions
        if condition_masking(project, condition) is None
    )
    if not ordinary or ordinary == total:
        return ""
    return f"{ordinary} FPVS then {total - ordinary} masking"


def _masking_sources_ready(masking: MaskingSettings) -> bool:
    return bool(masking.base_visuals and masking.target_visuals and masking.mask_visuals != [])


def _first_missing_sources(
    document: ProjectDocument, ordered_conditions: list[Condition],
) -> Condition | None:
    stimulus_sets_by_id = {
        stimulus_set.set_id: stimulus_set for stimulus_set in document.project.stimulus_sets
    }

    def has_ready_stimuli(set_id: str) -> bool:
        stimulus_set = stimulus_sets_by_id.get(set_id)
        if stimulus_set is None:
            return False
        if stimulus_set.modality == StimulusModality.IMAGE:
            return stimulus_set.image_count > 0
        if stimulus_set.modality == StimulusModality.WORD:
            return stimulus_set.word_count > 0
        return False

    for condition in ordered_conditions:
        masking = condition_masking(document.project, condition)
        if masking is not None:
            if not _masking_sources_ready(masking):
                return condition
            continue
        if not (
            has_ready_stimuli(condition.base_stimulus_set_id)
            and has_ready_stimuli(condition.oddball_stimulus_set_id)
            and (
                condition.attentional_blink is None
                or condition.t2_stimulus_set_id is not None
                and has_ready_stimuli(condition.t2_stimulus_set_id)
            )
            and (
                condition.attentional_blink is None
                or isinstance(condition.attentional_blink, AttentionalBlinkStreamSettings)
                or condition.attentional_blink.isi_mode == "blank"
                or condition.isi_stimulus_set_id is not None
                and has_ready_stimuli(condition.isi_stimulus_set_id)
            )
        ):
            return condition
    return None


def _conditions_have_assigned_assets(
    document: ProjectDocument, ordered_conditions: list[Condition],
) -> bool:
    return bool(ordered_conditions) and _first_missing_sources(document, ordered_conditions) is None


def _source_guidance(document: ProjectDocument, condition: Condition, *, default: str) -> str:
    if condition_masking(document.project, condition) is not None:
        return f"Choose masking sources for {condition.name} in Participant screens."
    if any(condition_masking(document.project, item) for item in document.project.conditions):
        return f"Choose stimulus sources for {condition.name} in Setup → Conditions."
    return default


def _launcher_readiness_report(
    document: ProjectDocument, *, refresh_hz: float
) -> LauncherReadinessReport:
    ordered_conditions = document.ordered_conditions()
    if any(condition.special_condition is not None for condition in ordered_conditions):
        return LauncherReadinessReport(
            status_label="Setup only", badge_state="warning", status_summary=DRAFT_NOTICE,
            readiness_items=(), first_blocker=DRAFT_NOTICE,
        )
    validation = document.validation_report(refresh_hz=refresh_hz)
    blocking_issues = [
        issue for issue in validation.issues if issue.severity == ValidationSeverity.ERROR
    ]
    timing_warnings = [
        issue
        for issue in validation.issues
        if issue.severity == ValidationSeverity.WARNING
        and issue.location == "settings.protocol.base_hz"
    ]
    blocking_issue_count = len(blocking_issues)

    conditions_ready = bool(ordered_conditions)
    missing_sources = _first_missing_sources(document, ordered_conditions)
    assets_ready = conditions_ready and missing_sources is None
    local_display_check = (
        conditions_ready and assets_ready and bool(blocking_issues or timing_warnings)
        and document.local_display_can_resolve_validation()
    )

    if not conditions_ready:
        status_label = "Setup Required"
        badge_state = "error"
    elif not assets_ready:
        status_label = "Missing Required Assets"
        badge_state = "warning"
    elif local_display_check:
        status_label = "Check Local Display"
        badge_state = "warning"
    elif blocking_issue_count > 0:
        status_label = "Validation Issues"
        badge_state = "warning"
    elif timing_warnings:
        status_label = "Ready with Timing Warning"
        badge_state = "warning"
    else:
        status_label = "Ready to Launch"
        badge_state = "ready"

    if not conditions_ready:
        status_summary = "Add at least one condition."
    elif missing_sources is not None:
        status_summary = _source_guidance(
            document, missing_sources, default="Add stimulus sources in Setup → Conditions.",
        )
    elif local_display_check:
        status_summary = "Launch to confirm the local display and validate its refresh rate."
    elif blocking_issue_count > 0:
        issue_label = "issue" if blocking_issue_count == 1 else "issues"
        status_summary = f"{blocking_issue_count} blocking {issue_label} at {refresh_hz:.2f} Hz."
    elif timing_warnings:
        status_summary = (
            "Launch is allowed with approximate whole-frame timing. "
            f"{_truncate_line(timing_warnings[0].message, 180)}"
        )
    else:
        status_summary = f"Launch requirements are satisfied at {refresh_hz:.2f} Hz."

    first_blocker = (
        blocking_issues[0].message if assets_ready and blocking_issues and not local_display_check
        else None
    )
    readiness_items: list[str] = []
    if conditions_ready:
        readiness_items.append(f"Conditions configured: {len(ordered_conditions)}")
    if assets_ready:
        readiness_items.append("Stimulus sources assigned for all conditions.")
        if first_blocker:
            readiness_items.append(f"First blocker: {first_blocker}")
        elif badge_state == "ready":
            readiness_items.append(f"Validation passed at {refresh_hz:.2f} Hz.")
    return LauncherReadinessReport(
        status_label=status_label,
        badge_state=badge_state,
        status_summary=status_summary,
        readiness_items=tuple(readiness_items),
        first_blocker=first_blocker,
    )


class LeftToRightPlainTextEdit(QPlainTextEdit):
    """Plain-text editor with left-to-right document defaults."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        text_option = self.document().defaultTextOption()
        text_option.setTextDirection(Qt.LayoutDirection.LeftToRight)
        self.document().setDefaultTextOption(text_option)


class DebouncedTextCommitter(QObject):
    """Coalesce text-editor commits while preserving focus-loss flushing."""

    def __init__(
        self,
        editor: QTextEdit | QPlainTextEdit,
        commit: Callable[[], None],
        *,
        delay_ms: int = 250,
    ) -> None:
        super().__init__(editor)
        self._editor = editor
        self._commit = commit
        self._pending = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self.flush)
        self._editor.installEventFilter(self)

    @property
    def pending(self) -> bool:
        return self._pending

    def schedule(self) -> None:
        self._pending = True
        self._timer.start()

    def flush(self) -> None:
        if not self._pending:
            return
        self._timer.stop()
        self._pending = False
        self._commit()

    def cancel(self) -> None:
        self._timer.stop()
        self._pending = False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._editor and event.type() == QEvent.Type.FocusOut:
            self.flush()
        return super().eventFilter(watched, event)
