"""Studio's detailed export preference and launch notices."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QCheckBox, QWidget

from fpvs_studio.core.execution import SessionExecutionSummary
from fpvs_studio.gui.window_helpers import _show_error_dialog
from fpvs_studio.runtime.image_order_exports import (
    IMAGE_ORDER_PENDING,
    IMAGE_ORDER_RETRY,
    IMAGE_ORDER_UNSAVED,
)


def playback_progress(summary: SessionExecutionSummary) -> str:
    """Playback can finish before a required task is interrupted."""
    total = summary.total_condition_count
    unit = "run" if total == 1 else "runs"
    text = f"Playback finished for {summary.completed_condition_count}/{total} {unit}."
    if summary.run_results and summary.run_results[-1].task_abort_stage == "post_condition":
        text += " The last run has an unfinished post-condition task."
    return text


def launch_notice(warnings: list[str]) -> str:
    from fpvs_studio.runtime.gamepad import CONTINUE_WARNING, RESPONSE_WARNING

    notice = image_order_notice(warnings)
    if CONTINUE_WARNING in warnings:
        notice += f"\n\n{CONTINUE_WARNING}"
    if RESPONSE_WARNING in warnings:
        notice += f"\n\n{RESPONSE_WARNING}"
    return notice


def image_order_notice(warnings: Iterable[str]) -> str:
    """Append actionable image order warnings to either launch surface."""
    for message in warnings:
        if message in (IMAGE_ORDER_PENDING, IMAGE_ORDER_RETRY, IMAGE_ORDER_UNSAVED):
            return f"\n\n{message}"
    return ""


def run_export_checkbox(
    parent: QWidget, enabled: bool, on_changed: Callable[[bool], None] | None,
) -> QCheckBox:
    """Extra run folders are independent of the project-wide image order report."""
    checkbox = QCheckBox("Save detailed timing, event and trigger CSVs", parent)
    checkbox.setObjectName("detailed_run_exports_checkbox")
    checkbox.setToolTip(
        "Results are always saved in logs/participant_summary.xlsx.\n"
        "FPVS image sessions also update logs/image_order.xlsx in either mode.\n"
        "Compare runs in Diagnostics > Open Image Order Workbook."
    )
    checkbox.setChecked(enabled)

    def save(checked: bool) -> None:
        if on_changed is None:
            return
        try:
            on_changed(checked)
        except OSError as error:
            with QSignalBlocker(checkbox):
                checkbox.setChecked(not checked)
            _show_error_dialog(parent, "Save Run Exports", error)

    checkbox.toggled.connect(save)
    return checkbox
