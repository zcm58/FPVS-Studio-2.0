"""Shared two-line rows in the Conditions and Demographics organizers."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from fpvs_studio.gui.design_system import FONT_SIZE_BODY, FONT_SIZE_META, resolve_studio_theme

NAME_ROLE = Qt.ItemDataRole.UserRole + 2
TRAILING_ROLE = Qt.ItemDataRole.UserRole + 3
SUMMARY_ROLE = Qt.ItemDataRole.UserRole + 4
WARNING_ROLE = Qt.ItemDataRole.UserRole + 5


class OutlineDelegate(QStyledItemDelegate):
    """Keep a short trailing value and a second line visible even with a long name."""

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        theme = resolve_studio_theme(option.palette)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        warning = bool(index.data(WARNING_ROLE))
        painter.save()
        try:
            painter.setClipRect(option.rect)
            if selected:
                painter.fillRect(option.rect, QColor(theme.surface_alt))
                painter.fillRect(
                    QRect(option.rect.x(), option.rect.y(), 3, option.rect.height()),
                    QColor(theme.primary),
                )
            elif option.state & QStyle.StateFlag.State_MouseOver:
                painter.fillRect(option.rect, QColor(theme.page_background))

            if option.state & QStyle.StateFlag.State_HasFocus:
                painter.setPen(QColor(theme.focus_ring))
                painter.drawRect(option.rect.adjusted(0, 0, -1, -1))

            body = QFont(option.font)
            body.setPixelSize(FONT_SIZE_BODY)
            body.setWeight(QFont.Weight.DemiBold)
            meta = QFont(option.font)
            meta.setPixelSize(FONT_SIZE_META)
            name_metrics = QFontMetrics(body)
            meta_metrics = QFontMetrics(meta)
            content = option.rect.adjusted(12, 0, -12, 0)
            top = content.center().y() - (name_metrics.height() + meta_metrics.height()) // 2
            line = QRect(content.left(), top, content.width(), name_metrics.height())
            code = index.data(TRAILING_ROLE)
            if code is not None:
                trailing = str(code)
                painter.setFont(meta)
                painter.setPen(QColor(theme.text_secondary if enabled else theme.disabled_text))
                painter.drawText(
                    line, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, trailing,
                )
                line.setWidth(max(0, line.width() - meta_metrics.horizontalAdvance(trailing) - 8))
            painter.setFont(body)
            painter.setPen(QColor(theme.text_primary if enabled else theme.disabled_text))
            painter.drawText(
                line, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                name_metrics.elidedText(str(index.data(NAME_ROLE)), Qt.TextElideMode.ElideRight,
                                        line.width()),
            )
            detail = QRect(
                content.left(), line.bottom() + 3, content.width(), meta_metrics.height(),
            )
            painter.setFont(meta)
            color = theme.warning_text if warning else theme.text_secondary
            painter.setPen(QColor(color if enabled else theme.disabled_text))
            painter.drawText(
                detail, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                meta_metrics.elidedText(str(index.data(SUMMARY_ROLE)), Qt.TextElideMode.ElideRight,
                                        detail.width()),
            )
        finally:
            painter.restore()
