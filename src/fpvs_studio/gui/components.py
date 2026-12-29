"""Shared FPVS Studio GUI components, roles, and theme styles.

This module is the public starting point for reusable PySide6 presentation
helpers. Keep persistent model logic, runtime flow, and domain validation out of
this layer.
"""

from __future__ import annotations

import ctypes
import logging
import re
import sys
from collections.abc import Callable
from ctypes import wintypes
from html import escape
from importlib import import_module
from math import isfinite
from typing import Any, Literal

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QHideEvent,
    QIcon,
    QPainter,
    QPaintEvent,
    QPalette,
    QPen,
    QPixmap,
    QPolygon,
    QResizeEvent,
    QShowEvent,
    QValidator,
)
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from fpvs_studio.gui.design_system import (
    CARD_CORNER_RADIUS,
    FONT_SIZE_BODY,
    FONT_SIZE_CONTROL,
    FONT_SIZE_DIALOG_TITLE,
    FONT_SIZE_META,
    FONT_SIZE_PAGE_TITLE,
    FONT_SIZE_SECTION_TITLE,
    PAGE_SECTION_GAP,
    PathValueLabel,
    StatusBadgeLabel,
    StudioTheme,
    resolve_studio_theme,
)

NonHomePageShell: Any
PageContainer: Any
SectionCard: Any

__all__ = [
    "ActionFeedbackButton",
    "ColorPickerButton",
    "DialogHeader",
    "LaunchSurfaceFrame",
    "FiniteDoubleSpinBox",
    "MoveFeedbackList",
    "NonHomePageShell",
    "PAGE_SECTION_GAP",
    "PageContainer",
    "PathValueLabel",
    "ResultFeedbackLabel",
    "SectionCard",
    "STUDIO_MOTION_CHANGE",
    "SetupMetricStrip",
    "SetupProgressStepper",
    "SetupSourceCard",
    "StatusBadgeLabel",
    "apply_attentional_blink_stream_theme",
    "apply_designer_theme",
    "apply_dialog_theme",
    "apply_action_palette_theme",
    "apply_experiment_designer_theme",
    "apply_error_text_style",
    "apply_fixation_settings_theme",
    "apply_home_page_theme",
    "apply_image_resizer_theme",
    "apply_image_size_preview_dialog_theme",
    "apply_library_dialog_theme",
    "apply_non_home_shell_theme",
    "apply_section_card_theme",
    "apply_setup_wizard_theme",
    "apply_timing_assessment_style",
    "apply_studio_theme",
    "apply_welcome_window_theme",
    "create_double_spin_box",
    "create_home_project_icon",
    "create_resolution_spin_box",
    "create_setup_project_icon",
    "dialog_stylesheet",
    "error_text_stylesheet",
    "form_controls_stylesheet",
    "fixation_settings_stylesheet",
    "home_page_stylesheet",
    "image_resizer_stylesheet",
    "image_size_preview_dialog_stylesheet",
    "mark_error_text",
    "mark_form_field_action",
    "mark_compact_action",
    "mark_compact_info_action",
    "mark_launch_action",
    "mark_home_launch_action",
    "mark_primary_action",
    "mark_secondary_action",
    "mark_text_role",
    "mark_trial_role",
    "TextRole",
    "mark_destructive_action",
    "mark_welcome_action",
    "set_action_link_text",
    "non_home_shell_stylesheet",
    "refresh_widget_style",
    "section_card_stylesheet",
    "studio_theme_stylesheet",
    "welcome_window_stylesheet",
    "widget_animation_duration",
    "apply_studio_reduce_motion",
]


class ColorPickerButton(QPushButton):
    """A color swatch and hex value that open Qt's visual color editor."""

    color_changed = Signal(str)

    def __init__(self, color: str, *, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._color_hex = ""
        self._dialog_title = title
        self.setAccessibleName(title)
        self.setToolTip("Pick a color or enter a hex code like #FF0000 for red.")
        self.setIconSize(QSize(20, 20))
        self.setAutoDefault(False)
        mark_secondary_action(self)
        self.set_color(color)
        self.clicked.connect(self._choose_color)

    def color_hex(self) -> str:
        return self._color_hex

    def set_color(self, value: str) -> None:
        color = QColor(value)
        if not color.isValid() or color.alpha() != 255:
            raise ValueError("Choose a valid opaque color.")
        color_hex = color.name().upper()
        if color_hex == self._color_hex:
            return
        self._color_hex = color_hex
        self.setText(color_hex)
        self.setAccessibleDescription(f"Current color {color_hex}. {self.toolTip()}")
        ratio = self.devicePixelRatioF()
        swatch = QPixmap(round(20 * ratio), round(20 * ratio))
        swatch.setDevicePixelRatio(ratio)
        swatch.fill(Qt.GlobalColor.transparent)
        painter = QPainter(swatch)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor("#555555" if color.lightness() > 127 else "#AAAAAA"))
        painter.setBrush(color)
        painter.drawRoundedRect(0, 0, 19, 19, 3, 3)
        painter.end()
        self.setIcon(QIcon(swatch))
        self.color_changed.emit(color_hex)

    def _choose_color(self) -> None:
        color = QColorDialog.getColor(
            QColor(self._color_hex), self, self._dialog_title,
            QColorDialog.ColorDialogOption.DontUseNativeDialog,
        )
        if color.isValid():
            self.set_color(color.name())


class DialogHeader(QWidget):
    """Compact shared heading with room for the scope and save behavior."""

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        *,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.title_label = QLabel(title, self)
        mark_text_role(self.title_label, "dialogTitle")
        self.subtitle_label = QLabel(subtitle, self)
        mark_text_role(self.subtitle_label, "supporting")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for label in (self.title_label, self.subtitle_label):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setMinimumWidth(0)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            layout.addWidget(label)
        self.subtitle_label.setVisible(bool(subtitle))


def configure_setup_form(form: QFormLayout, *, stacked: bool = False) -> None:
    """Keep field labels attached to their controls in the frameless Setup pages."""
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(8)
    form.setLabelAlignment(
        Qt.AlignmentFlag.AlignLeft if stacked
        else Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
    )
    if stacked:
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
    for row in range(form.rowCount()):
        item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
        label = item.widget() if item is not None else None
        if isinstance(label, QLabel):
            label.setProperty("setupMetricValue", "true")
            label.setAlignment(form.labelAlignment())
            field = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
            control = field.widget() if field is not None else None
            if control is not None:
                label.setBuddy(control)


def create_double_spin_box(
    *,
    parent: QWidget,
    object_name: str,
    minimum: float,
    maximum: float,
    decimals: int,
    step: float,
    suffix: str,
) -> QDoubleSpinBox:
    """Create a consistently configured decimal settings control."""

    spin_box = QDoubleSpinBox(parent)
    spin_box.setObjectName(object_name)
    spin_box.setRange(minimum, maximum)
    spin_box.setDecimals(decimals)
    spin_box.setSingleStep(step)
    spin_box.setSuffix(suffix)
    return spin_box


def create_resolution_spin_box(*, parent: QWidget, object_name: str) -> QSpinBox:
    """Create the shared pixel-resolution settings control."""

    spin_box = QSpinBox(parent)
    spin_box.setObjectName(object_name)
    spin_box.setRange(1, 20000)
    spin_box.setSingleStep(10)
    spin_box.setSuffix(" px")
    return spin_box


class CompactDecimalSpinBox(QDoubleSpinBox):
    """Omit trailing display zeroes while retaining all configured decimal places."""

    def textFromValue(self, val: float, /) -> str:  # noqa: N802
        text = super().textFromValue(val)
        locale = self.locale()
        if locale.decimalPoint() not in text:
            return text
        return text.rstrip(locale.zeroDigit()).removesuffix(locale.decimalPoint())


class FiniteDoubleSpinBox(QDoubleSpinBox):
    """Compact scientific-notation spin box spanning finite schema floats.

    QDoubleSpinBox's usual small fixed range and decimal count can silently clamp
    otherwise-valid persisted presentation values. This variant retains the full
    finite-double range while keeping a compact round-trip representation.
    """

    _PARTIAL_FLOAT_RE = re.compile(r"^[+-]?(?:(?:\d+(?:\.\d*)?|\.\d+)?(?:[eE][+-]?\d*)?)?$")

    def __init__(
        self,
        *,
        minimum: float = -sys.float_info.max,
        maximum: float = sys.float_info.max,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setDecimals(323)
        self.setRange(minimum, maximum)

    def textFromValue(self, value: float) -> str:  # noqa: N802
        return repr(float(value))

    def valueFromText(self, text: str) -> float:  # noqa: N802
        return float(self._number_text(text))

    def validate(
        self,
        text: str,
        position: int,
    ) -> tuple[QValidator.State, str, int]:
        number_text = self._number_text(text)
        try:
            value = float(number_text)
        except ValueError:
            state = (
                QValidator.State.Intermediate
                if self._PARTIAL_FLOAT_RE.fullmatch(number_text)
                else QValidator.State.Invalid
            )
            return state, text, position
        if not isfinite(value) or value < self.minimum() or value > self.maximum():
            return QValidator.State.Invalid, text, position
        return QValidator.State.Acceptable, text, position

    def sizeHint(self) -> QSize:  # noqa: N802
        hint = super().sizeHint()
        hint.setWidth(min(hint.width(), 180))
        return hint

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        hint = super().minimumSizeHint()
        hint.setWidth(min(hint.width(), 110))
        return hint

    def _number_text(self, text: str) -> str:
        cleaned = text.strip()
        suffix = self.suffix()
        if suffix and cleaned.endswith(suffix.strip()):
            cleaned = cleaned[: -len(suffix.strip())].strip()
        prefix = self.prefix()
        if prefix and cleaned.startswith(prefix.strip()):
            cleaned = cleaned[len(prefix.strip()) :].strip()
        return cleaned


class LaunchSurfaceFrame(QWidget):
    """Shared full-window launch/welcome frame with centered inner content."""

    def __init__(
        self,
        *,
        frame_object_name: str,
        hero_object_name: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(f"{frame_object_name}_surface")
        self.setProperty("launchSurfaceRoot", "true")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.page_layout = QVBoxLayout(self)
        self.page_layout.setContentsMargins(32, 32, 32, 32)
        self.page_layout.setSpacing(16)

        self.content_frame = QFrame(self)
        self.content_frame.setObjectName(frame_object_name)
        self.content_frame.setProperty("launchSurfaceFrame", "true")
        self.content_frame.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        self.page_layout.addWidget(self.content_frame, 1)

        self.content_layout = QVBoxLayout(self.content_frame)
        self.content_layout.setContentsMargins(44, 40, 44, 40)
        self.content_layout.setSpacing(0)
        self.content_layout.addStretch(1)

        self.hero_container = QWidget(self.content_frame)
        self.hero_container.setObjectName(hero_object_name)
        self.hero_container.setMaximumWidth(760)
        self.hero_container.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Maximum,
        )
        self.content_layout.addWidget(
            self.hero_container,
            0,
            Qt.AlignmentFlag.AlignHCenter,
        )

        self.hero_layout = QVBoxLayout(self.hero_container)
        self.hero_layout.setContentsMargins(0, 0, 0, 0)
        self.hero_layout.setSpacing(18)

        self.content_layout.addStretch(1)


def _system_motion_enabled() -> bool:
    if sys.platform == "win32":
        enabled = wintypes.BOOL()
        spi_get_client_area_animation = 0x1042
        system_parameters_info = ctypes.WinDLL("user32", use_last_error=True).SystemParametersInfoW
        if not system_parameters_info(spi_get_client_area_animation, 0, ctypes.byref(enabled), 0):
            logging.getLogger(__name__).warning(
                "animation_preference_read_failed", extra={"error": ctypes.get_last_error()}
            )
            return False
        return bool(enabled.value)
    if sys.platform == "darwin":
        workspace = import_module("AppKit").NSWorkspace.sharedWorkspace()
        return not workspace.accessibilityDisplayShouldReduceMotion()
    return True


def widget_animation_duration(widget: QWidget | None, maximum_ms: int) -> int:
    """Honor Studio and OS motion preferences before starting an animation."""
    app = QApplication.instance()
    if app is not None and app.property("studioReduceMotion"):
        return 0
    style = widget.style() if widget is not None else QApplication.style()
    duration = style.styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration, None, widget)
    return min(duration, maximum_ms) if duration > 0 and _system_motion_enabled() else 0


STUDIO_MOTION_CHANGE = QEvent.Type(QEvent.registerEventType())


def apply_studio_reduce_motion(app: QApplication, enabled: bool) -> None:
    """Stop ongoing decorative motion and preserve the completed visual state."""
    if app.property("studioReduceMotion") == enabled:
        return
    app.setProperty("studioReduceMotion", enabled)
    for widget in app.allWidgets():
        if enabled:
            animations = widget.findChildren(
                QAbstractAnimation, options=Qt.FindChildOption.FindDirectChildrenOnly,
            )
            for animation in animations:
                if animation.state() == QAbstractAnimation.State.Stopped:
                    continue
                if animation.totalDuration() >= 0:
                    animation.setCurrentTime(animation.totalDuration())
                if animation.state() != QAbstractAnimation.State.Stopped:
                    animation.stop()
                widget.update()
        QApplication.sendEvent(widget, QEvent(STUDIO_MOTION_CHANGE))


def _create_accent_animation(
    widget: QWidget, set_opacity: Callable[[float], None],
) -> QVariantAnimation:
    animation = QVariantAnimation(widget)
    animation.setStartValue(1.0)
    animation.setEndValue(0.0)
    animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    animation.valueChanged.connect(set_opacity)
    return animation


class ActionFeedbackButton(QPushButton):
    """Confirm a completed action in place while retaining the button's layout size."""

    _ACCENT_MS = 120
    _CONFIRMATION_MS = 1200
    _ACCENT_INSET = 3

    def __init__(
        self, text: str, confirmation_text: str, parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self.setProperty("actionFeedbackButton", "true")
        self._action_text = text
        self._confirmation_text = confirmation_text
        self._action_size = QSize()
        self._accent_opacity = 0.0

        self._accent_animation = _create_accent_animation(self, self._set_accent_opacity)
        self._confirmation_timer = QTimer(self)
        self._confirmation_timer.setSingleShot(True)
        self._confirmation_timer.setInterval(self._CONFIRMATION_MS)
        self._confirmation_timer.timeout.connect(self.reset_confirmation)

    def sizeHint(self) -> QSize:  # noqa: N802
        return super().sizeHint().expandedTo(self._action_size)

    def confirm(self) -> None:
        """Show feedback after the caller successfully completes the action."""
        if not self.isVisible() or not self.isEnabled():
            return
        if not self._action_size.isValid():
            self._action_size = self.sizeHint()
        self.setText(self._confirmation_text)
        self._confirmation_timer.start()

        self._accent_animation.stop()
        duration = widget_animation_duration(self, self._ACCENT_MS)
        self._set_accent_opacity(1.0 if duration else 0.0)
        if duration:
            self._accent_animation.setDuration(duration)
            self._accent_animation.start()

    def reset_confirmation(self) -> None:
        if not self._action_size.isValid():
            return
        self._confirmation_timer.stop()
        self._accent_animation.stop()
        self._action_size = QSize()
        self.setText(self._action_text)
        self._set_accent_opacity(0.0)

    def _set_accent_opacity(self, opacity: float) -> None:
        self._accent_opacity = opacity
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._accent_opacity <= 0.0:
            return
        theme = resolve_studio_theme(self.window().palette())
        accent = QColor(theme.success_text)
        accent.setAlphaF(self._accent_opacity)
        inset = self._ACCENT_INSET
        radius = CARD_CORNER_RADIUS - inset
        bounds = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(accent, 1.5))
            painter.drawRoundedRect(bounds, radius, radius)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self.reset_confirmation()
        super().hideEvent(event)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self.reset_confirmation()


class ResultFeedbackLabel(QLabel):
    """Draw attention to a result heading with a brief, fading underline."""

    _ACCENT_MS = 150
    _ACCENT_HEIGHT = 2

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setContentsMargins(0, 0, 0, 2 * self._ACCENT_HEIGHT)
        self._accent_opacity = 0.0
        self._accent_animation = _create_accent_animation(self, self._set_accent_opacity)

    def show_feedback(self) -> None:
        self.reset_feedback()
        if not self.isVisible():
            return
        duration = widget_animation_duration(self, self._ACCENT_MS)
        if duration > 0:
            self._set_accent_opacity(1.0)
            self._accent_animation.setDuration(duration)
            self._accent_animation.start()

    def reset_feedback(self) -> None:
        self._accent_animation.stop()
        if self._accent_opacity > 0.0:
            self._set_accent_opacity(0.0)

    def _set_accent_opacity(self, opacity: float) -> None:
        self._accent_opacity = opacity
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._accent_opacity <= 0.0:
            return
        contents = self.contentsRect()
        width = min(contents.width(), self.fontMetrics().horizontalAdvance(self.text()))
        accent = QColor(resolve_studio_theme(self.window().palette()).focus_ring)
        accent.setAlphaF(self._accent_opacity)
        with QPainter(self) as painter:
            painter.fillRect(
                contents.left(), contents.bottom() + self._ACCENT_HEIGHT,
                width, self._ACCENT_HEIGHT, accent,
            )

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self.reset_feedback()
        super().hideEvent(event)


class MoveFeedbackList(QListWidget):
    """Briefly outline the destination row after the editor accepts a move."""

    _ACCENT_MS = 150
    _ACCENT_INSET = 2

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._accent_opacity = 0.0
        self._accent_animation = _create_accent_animation(self, self._set_accent_opacity)
        self.currentItemChanged.connect(self.reset_move_feedback)
        self.itemSelectionChanged.connect(self.reset_move_feedback)

    def confirm_move(self) -> None:
        """Highlight the current row after its order and selection are updated."""
        self.reset_move_feedback()
        item = self.currentItem()
        if item is None or not item.isSelected() or not self.isVisible() or not self.isEnabled():
            return
        duration = widget_animation_duration(self, self._ACCENT_MS)
        if duration > 0:
            self._set_accent_opacity(1.0)
            self._accent_animation.setDuration(duration)
            self._accent_animation.start()

    def reset_move_feedback(self) -> None:
        self._accent_animation.stop()
        if self._accent_opacity > 0.0:
            self._set_accent_opacity(0.0)

    def _set_accent_opacity(self, opacity: float) -> None:
        self._accent_opacity = opacity
        self.viewport().update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        item = self.currentItem()
        if self._accent_opacity <= 0.0 or item is None or not item.isSelected():
            return
        inset = self._ACCENT_INSET
        bounds = QRectF(self.visualItemRect(item)).adjusted(inset, inset, -inset, -inset)
        if not bounds.intersects(QRectF(self.viewport().rect())):
            return
        accent = QColor(resolve_studio_theme(self.window().palette()).focus_ring)
        accent.setAlphaF(self._accent_opacity)
        with QPainter(self.viewport()) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(accent, 1.5))
            painter.drawRoundedRect(bounds, 3, 3)

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self.reset_move_feedback()
        super().hideEvent(event)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self.reset_move_feedback()


class SetupProgressStepper(QWidget):
    """Connected horizontal progress indicator for Setup Wizard steps."""

    step_requested = Signal(int)

    _CIRCLE_SIZE = 30
    _CIRCLE_TOP = 0
    _CONNECTOR_GAP = 10
    _LABEL_TOP = 34
    _LABEL_HEIGHT = 22
    _STEPPER_HEIGHT = 58
    _SLOT_LABEL_MARGIN = 2
    _TRANSITION_MS = 150

    def __init__(
        self,
        steps: list[str] | tuple[str, ...],
        *,
        object_name: str = "setup_wizard_progress_steps",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setProperty("setupProgressStepper", "true")
        self._steps = tuple(steps)
        self.step_items: list[QWidget] = []
        self.step_circles: list[QLabel] = []
        self.step_labels: list[QLabel] = []
        self._navigation_enabled = False
        self._label_refresh_scheduled = False
        self._active_index = 0
        self._connector_progress = 0.0
        self._connector_animation = QVariantAnimation(self)
        self._connector_animation.setEasingCurve(QEasingCurve.Type.OutExpo)
        self._connector_animation.valueChanged.connect(self._set_connector_progress)

        self.setMinimumHeight(self._STEPPER_HEIGHT)
        self.setMaximumHeight(self._STEPPER_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        for index, title in enumerate(self._steps):
            item = QWidget(self)
            item.setObjectName(f"setup_wizard_step_{index + 1}_{_object_suffix(title)}")
            item.setProperty("setupProgressStep", "true")
            item.setMinimumWidth(0)
            item.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

            circle = QLabel(str(index + 1), item)
            circle.setObjectName(f"{item.objectName()}_circle")
            circle.setAlignment(Qt.AlignmentFlag.AlignCenter)
            circle.setFixedSize(self._CIRCLE_SIZE, self._CIRCLE_SIZE)
            circle.setProperty("setupProgressCircle", "true")

            label = QLabel(title, item)
            label.setObjectName(f"{item.objectName()}_label")
            label.setProperty("setupProgressLabel", "true")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setMinimumWidth(0)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

            for widget in (item, circle, label):
                widget.installEventFilter(self)
            self.step_items.append(item)
            self.step_circles.append(circle)
            self.step_labels.append(label)

        self.set_active_index(0)
        self._position_step_widgets()

    def sizeHint(self) -> QSize:
        return QSize(1040, self._STEPPER_HEIGHT)

    def minimumSizeHint(self) -> QSize:
        return QSize(680, self._STEPPER_HEIGHT)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._position_step_widgets()
        self._schedule_elided_label_refresh()

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._schedule_elided_label_refresh()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        self._connector_animation.stop()
        self._set_connector_progress(float(self._active_index))
        super().hideEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        theme = resolve_studio_theme(self.palette())
        track, completed = QColor(theme.border_soft), QColor(theme.primary)
        radius = self._CIRCLE_SIZE // 2
        inset = radius + self._CONNECTOR_GAP
        y = self._CIRCLE_TOP + radius
        width = self.width()
        step_count = len(self._steps)
        with QPainter(self) as painter:
            for index in range(step_count - 1):
                left = round(width * (index + 0.5) / step_count) + inset
                right = round(width * (index + 1.5) / step_count) - inset
                length = max(0, right - left)
                fraction = max(0.0, min(1.0, self._connector_progress - index))
                painter.fillRect(left, y, length, 1, track)
                painter.fillRect(left, y, round(length * fraction), 2, completed)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if (
            self._navigation_enabled
            and event.type() == QEvent.Type.MouseButtonRelease
            and getattr(event, "button", lambda: None)() == Qt.MouseButton.LeftButton
        ):
            step_index = self._step_index_for_watched_widget(watched)
            if step_index is not None:
                self.step_requested.emit(step_index)
                return True
        return super().eventFilter(watched, event)

    def set_navigation_enabled(self, enabled: bool) -> None:
        self._navigation_enabled = bool(enabled)
        cursor = Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor
        for widget in (*self.step_items, *self.step_circles, *self.step_labels):
            widget.setCursor(cursor)

    def set_active_index(
        self, active_index: int, *, completed_steps: set[int] | None = None,
    ) -> None:
        active_index = max(0, min(active_index, len(self._steps) - 1))
        for index, (item, circle, label) in enumerate(
            zip(self.step_items, self.step_circles, self.step_labels, strict=True)
        ):
            if index < active_index and (completed_steps is None or index in completed_steps):
                state = "complete"
                circle_text = "\u2713"
            elif index == active_index:
                state = "current"
                circle_text = str(index + 1)
            else:
                state = "upcoming"
                circle_text = str(index + 1)
            for widget in (item, circle, label):
                widget.setProperty("setupProgressState", state)
                refresh_widget_style(widget)
            circle.setText(circle_text)
            item.setAccessibleName(f"{index + 1}. {self._steps[index]}: {state}")
            item.setToolTip(f"Step {index + 1}: {self._steps[index]} ({state})")

        self._refresh_elided_labels()
        if active_index != self._active_index:
            self._active_index = active_index
            self._animate_connectors()

    def _animate_connectors(self) -> None:
        start, target = self._connector_progress, float(self._active_index)
        self._connector_animation.stop()
        duration = widget_animation_duration(self, self._TRANSITION_MS) if self.isVisible() else 0
        if start == target or duration <= 0:
            self._set_connector_progress(target)
            return
        self._connector_animation.setDuration(duration)
        self._connector_animation.setStartValue(start)
        self._connector_animation.setEndValue(target)
        self._connector_animation.start()

    def _set_connector_progress(self, progress: float) -> None:
        self._connector_progress = progress
        self.update(0, self._CIRCLE_TOP + self._CIRCLE_SIZE // 2, self.width(), 2)

    def _step_index_for_watched_widget(self, watched: object) -> int | None:
        for index, widgets in enumerate(
            zip(self.step_items, self.step_circles, self.step_labels, strict=True)
        ):
            if watched in widgets:
                return index
        return None

    def _schedule_elided_label_refresh(self) -> None:
        if self._label_refresh_scheduled:
            return
        self._label_refresh_scheduled = True
        QTimer.singleShot(0, self._run_scheduled_label_refresh)

    def _run_scheduled_label_refresh(self) -> None:
        self._label_refresh_scheduled = False
        self._refresh_elided_labels()

    def _position_step_widgets(self) -> None:
        step_count = len(self.step_items)
        if step_count == 0:
            return

        width = max(0, self.width())
        if width <= 0:
            return

        for index, (item, circle, label) in enumerate(
            zip(self.step_items, self.step_circles, self.step_labels, strict=True)
        ):
            slot_left = round(width * index / step_count)
            slot_right = round(width * (index + 1) / step_count)
            slot_width = max(0, slot_right - slot_left)
            item.setGeometry(slot_left, 0, slot_width, self._STEPPER_HEIGHT)
            circle_x = max(0, round((slot_width - self._CIRCLE_SIZE) / 2))
            circle.setGeometry(
                circle_x,
                self._CIRCLE_TOP,
                self._CIRCLE_SIZE,
                self._CIRCLE_SIZE,
            )
            label.setGeometry(
                self._SLOT_LABEL_MARGIN,
                self._LABEL_TOP,
                max(0, slot_width - (self._SLOT_LABEL_MARGIN * 2)),
                self._LABEL_HEIGHT,
            )

    def _refresh_elided_labels(self) -> None:
        for title, label in zip(self._steps, self.step_labels, strict=True):
            available_width = label.width()
            if available_width <= 1:
                label.setText(title)
                label.setToolTip(title)
                continue
            display_text = label.fontMetrics().elidedText(
                title,
                Qt.TextElideMode.ElideRight,
                available_width,
            )
            label.setText(display_text)
            label.setToolTip(title if display_text != title else "")


class SetupMetricStrip(QFrame):
    """Compact label/value metric rows for derived setup values."""

    def __init__(
        self,
        *,
        object_name: str = "setup_metric_strip",
        compact: bool = False,
        center_content: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setProperty("setupMetricStrip", "true")
        self._center_content = center_content
        self._rows: list[tuple[QLabel, QLabel]] = []
        self._layout = QGridLayout(self)
        if compact:
            self._layout.setContentsMargins(8, 6, 8, 6)
        else:
            self._layout.setContentsMargins(12, 10, 12, 10)
        self._layout.setHorizontalSpacing(10 if compact else 14)
        self._layout.setVerticalSpacing(4 if compact else 8)
        if center_content:
            self._layout.setColumnStretch(0, 1)
        self._layout.setColumnStretch(1, 1)

    def set_rows(self, rows: list[tuple[str, str]]) -> None:
        for label, value in self._rows:
            self._layout.removeWidget(label)
            self._layout.removeWidget(value)
            label.setVisible(False)
            value.setVisible(False)
            label.deleteLater()
            value.deleteLater()
        self._rows = []
        for row, (label_text, value_text) in enumerate(rows):
            label = QLabel(label_text, self)
            label.setProperty("setupMetricLabel", "true")
            value = QLabel(value_text, self)
            value.setProperty("setupMetricValue", "true")
            if self._center_content:
                for metric in (label, value):
                    metric.ensurePolished()
                    metric.setSizePolicy(
                        QSizePolicy.Policy.MinimumExpanding,
                        QSizePolicy.Policy.Preferred,
                    )
                    metric.setMinimumWidth(
                        metric.fontMetrics().horizontalAdvance(metric.text())
                    )
                label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                value.setAlignment(Qt.AlignmentFlag.AlignCenter)
            else:
                label.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
                value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                value.setMinimumWidth(0)
                value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._layout.addWidget(label, row, 0)
            self._layout.addWidget(value, row, 1)
            self._rows.append((label, value))


class SetupSourceCard(QFrame):
    """Reusable display-only stimulus source card with choose-folder intent."""

    choose_requested = Signal()

    def __init__(
        self,
        title: str,
        button_text: str,
        *,
        object_name: str = "setup_source_card",
        compact: bool = False,
        show_variants: bool = True,
        show_folder: bool = True,
        show_details: bool = False,
        center_title: bool = False,
        center_content: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setProperty("setupSourceCard", "true")
        self._show_variants = show_variants
        self._show_folder = show_folder
        self._source_details = ""
        self._layout = QVBoxLayout(self)
        if compact:
            self._layout.setContentsMargins(10, 8, 10, 8)
        else:
            self._layout.setContentsMargins(14, 14, 14, 14)
        self._layout.setSpacing(6 if compact else 10)

        header = QWidget(self)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)
        self.title_label = QLabel(title, header)
        self.title_label.setProperty("setupSourceTitle", "true")
        self.status_badge = StatusBadgeLabel("Missing", header)
        if center_title:
            self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            header_layout.addWidget(self.title_label, 1)
            self.status_badge.setVisible(False)
        else:
            header_layout.addWidget(self.title_label)
            header_layout.addStretch(1)
            header_layout.addWidget(self.status_badge)
        self.source_details_button = QPushButton("i", header)
        self.source_details_button.setObjectName(f"{object_name}_source_details_button")
        self.source_details_button.setAccessibleName(f"{title} source details")
        self.source_details_button.setToolTip("View or copy the full source path.")
        mark_compact_info_action(self.source_details_button)
        self.source_details_button.setVisible(show_details)
        self.source_details_button.setEnabled(False)
        self.source_details_button.clicked.connect(self._show_source_details)
        header_layout.addWidget(self.source_details_button)
        self._layout.addWidget(header)

        folder_label = QLabel("Folder", self)
        folder_label.setProperty("setupMetricLabel", "true")
        self.folder_value = PathValueLabel(self)
        self.folder_value.setObjectName(f"{object_name}_folder")
        if center_content:
            folder_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.folder_value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        folder_label.setVisible(show_folder)
        self.folder_value.setVisible(show_folder)
        self._layout.addWidget(folder_label)
        self._layout.addWidget(self.folder_value)

        self.metrics = SetupMetricStrip(
            object_name=f"{object_name}_metrics",
            compact=compact,
            center_content=center_content,
            parent=self,
        )
        self._layout.addWidget(self.metrics)

        self.repeat_summary_label = QLabel("", self)
        self.repeat_summary_label.setObjectName(f"{object_name}_repeat_summary")
        self.repeat_summary_label.setProperty("setupMetricValue", "true")
        self.repeat_summary_label.setWordWrap(True)
        self.repeat_summary_label.setMinimumWidth(0)
        self.repeat_summary_label.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        if compact:
            self.repeat_summary_label.setMinimumHeight(30)
        if center_content:
            self.repeat_summary_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.repeat_summary_label.setVisible(False)
        self._layout.addWidget(self.repeat_summary_label)

        self.choose_button = QPushButton(button_text, self)
        self.choose_button.setObjectName(f"{object_name}_choose_button")
        self.choose_button.clicked.connect(self.choose_requested.emit)
        mark_secondary_action(self.choose_button)
        self._layout.addWidget(self.choose_button)

    def set_source_state(
        self,
        *,
        ready: bool,
        folder: str,
        image_count: str,
        resolution: str,
        variants: str,
        repeat_balance: str | None = None,
    ) -> None:
        self.status_badge.set_state(
            "ready" if ready else "warning",
            "Ready" if ready else "Missing",
        )
        if self._show_folder:
            self.folder_value.set_path_text(folder or "Not configured", max_length=74)
        rows = [
            ("Image Count", image_count),
            ("Resolution", resolution),
        ]
        self.repeat_summary_label.setText(repeat_balance or "")
        self.repeat_summary_label.setVisible(bool(repeat_balance))
        if self._show_variants:
            rows.append(("Variants", variants))
        self.metrics.set_rows(rows)

    def set_source_details(self, path: str) -> None:
        """Keep the full selected source accessible without expanding the card."""

        if path != self._source_details:
            existing = self.findChild(
                QDialog, f"{self.objectName()}_source_details_dialog"
            )
            if existing is not None:
                if path:
                    path_text = existing.findChild(QTextEdit, "source_details_path")
                    if path_text is not None:
                        path_text.setPlainText(path)
                else:
                    existing.setObjectName("")
                    existing.close()
        self._source_details = path
        self.source_details_button.setEnabled(bool(path))

    def _show_source_details(self) -> None:
        if not self._source_details:
            return
        object_name = f"{self.objectName()}_source_details_dialog"
        existing = self.findChild(QDialog, object_name)
        if existing is not None:
            existing.raise_()
            existing.activateWindow()
            return
        dialog = QDialog(self)
        dialog.setObjectName(object_name)
        dialog.setWindowTitle("Source details")
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setMinimumSize(480, 230)
        dialog.resize(540, 230)
        header = DialogHeader(
            self.title_label.text(), "Selected source folder", parent=dialog
        )
        path_text = QTextEdit(dialog)
        path_text.setObjectName("source_details_path")
        path_text.setAccessibleName("Full source folder path")
        path_text.setReadOnly(True)
        path_text.setPlainText(self._source_details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dialog)
        copy_button = buttons.addButton("Copy path", QDialogButtonBox.ButtonRole.ActionRole)
        copy_button.setObjectName("source_details_copy_path")
        mark_secondary_action(copy_button)
        copy_button.clicked.connect(
            lambda: QApplication.clipboard().setText(path_text.toPlainText())
        )
        buttons.rejected.connect(dialog.close)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)
        layout.addWidget(header)
        layout.addWidget(path_text, 1)
        layout.addWidget(buttons)
        apply_dialog_theme(dialog)
        dialog.show()


def _object_suffix(text: str) -> str:
    suffix = "".join(character.lower() if character.isalnum() else "_" for character in text)
    return "_".join(part for part in suffix.split("_") if part) or "item"


def __getattr__(name: str) -> object:
    if name in {"PageContainer", "NonHomePageShell", "SectionCard"}:
        from fpvs_studio.gui import window_layout

        return getattr(window_layout, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def refresh_widget_style(widget: QWidget) -> None:
    """Repolish a widget after changing a dynamic stylesheet property."""

    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def _set_widget_property(widget: QWidget, name: str, value: str | None) -> None:
    widget.setProperty(name, value)
    refresh_widget_style(widget)


def set_action_link_text(label: QLabel, text: str, *, target: str) -> None:
    """Render escaped, theme-colored text for an internal label action."""

    theme = _resolved_theme(label.palette())
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setText(
        f'<a href="{escape(target, quote=True)}" style="color: {theme.primary};">'
        f'{escape(text)}</a>',
    )


def mark_primary_action(button: QPushButton) -> None:
    _set_widget_property(button, "primaryActionRole", "true")


def mark_secondary_action(button: QPushButton) -> None:
    _set_widget_property(button, "secondaryActionRole", "true")


def mark_form_field_action(button: QPushButton) -> None:
    """Style a secondary action placed beside a form field."""
    mark_secondary_action(button)
    _set_widget_property(button, "formFieldAction", "true")


def mark_compact_action(button: QPushButton, *, inline: bool = False, enabled: bool = True) -> None:
    """Use a 36-pixel action or a 32-pixel inline action with the existing button style."""
    density = "inline" if inline else "standard"
    _set_widget_property(button, "compactAction", density if enabled else None)


def mark_compact_info_action(button: QPushButton) -> None:
    """Style a compact, accessible secondary information action."""

    mark_secondary_action(button)
    _set_widget_property(button, "compactInfoAction", "true")
    button.setFixedSize(QSize(30, 30))


def mark_destructive_action(button: QPushButton) -> None:
    _set_widget_property(button, "destructiveActionRole", "true")


def mark_launch_action(button: QPushButton, *, home: bool = False) -> None:
    _set_widget_property(button, "launchActionRole", "primary")
    _set_widget_property(button, "primaryActionRole", "true")
    if home:
        _set_widget_property(button, "homeActionRole", "primary")


def mark_home_launch_action(button: QPushButton) -> None:
    mark_launch_action(button, home=True)
    _set_widget_property(button, "homeLaunchHeroAction", "true")
    button.setIcon(_green_play_icon())
    button.setIconSize(QSize(20, 20))


def create_home_project_icon(parent: QWidget | None = None) -> QLabel:
    label = QLabel(parent)
    label.setObjectName("home_project_icon")
    label.setPixmap(_home_project_pixmap())
    label.setFixedSize(48, 48)
    label.setScaledContents(False)
    return label


def create_setup_project_icon(parent: QWidget | None = None) -> QLabel:
    label = QLabel(parent)
    label.setObjectName("setup_project_icon")
    label.setPixmap(_setup_project_pixmap())
    label.setFixedSize(52, 52)
    label.setScaledContents(False)
    return label


def _green_play_icon() -> QIcon:
    pixmap = QPixmap(24, 24)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(Qt.PenStyle.NoPen))
    painter.setBrush(QBrush(QColor("#22c55e")))
    painter.drawPolygon(QPolygon([QPoint(8, 5), QPoint(8, 19), QPoint(19, 12)]))
    painter.end()
    return QIcon(pixmap)


def _home_project_pixmap() -> QPixmap:
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    painter.setPen(QPen(QColor("#1d4ed8"), 1))
    painter.setBrush(QBrush(QColor("#eff6ff")))
    painter.drawRoundedRect(4, 4, 40, 40, 10, 10)

    painter.setPen(QPen(QColor("#2563eb"), 2))
    painter.drawLine(14, 30, 34, 30)
    painter.drawLine(14, 24, 34, 24)
    painter.drawLine(14, 18, 34, 18)

    painter.setPen(QPen(Qt.PenStyle.NoPen))
    painter.setBrush(QBrush(QColor("#22c55e")))
    painter.drawEllipse(12, 16, 5, 5)
    painter.drawEllipse(31, 22, 5, 5)
    painter.drawEllipse(20, 28, 5, 5)
    painter.end()
    return pixmap


def _setup_project_pixmap() -> QPixmap:
    pixmap = QPixmap(52, 52)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    painter.setPen(QPen(QColor("#2563eb"), 2))
    painter.setBrush(QBrush(QColor("#eff6ff")))
    painter.drawRoundedRect(5, 5, 42, 42, 11, 11)

    painter.setPen(QPen(QColor("#1d4ed8"), 2))
    painter.drawRoundedRect(16, 13, 20, 25, 4, 4)
    painter.drawLine(21, 20, 31, 20)
    painter.drawLine(21, 25, 31, 25)
    painter.drawLine(21, 30, 27, 30)

    painter.setPen(QPen(Qt.PenStyle.NoPen))
    painter.setBrush(QBrush(QColor("#22c55e")))
    painter.drawEllipse(32, 32, 8, 8)
    painter.setPen(QPen(QColor("#ffffff"), 2))
    painter.drawLine(34, 36, 36, 38)
    painter.drawLine(36, 38, 40, 33)
    painter.end()
    return pixmap


def mark_welcome_action(button: QPushButton, role: str) -> None:
    if role not in {"primary", "secondary"}:
        raise ValueError(f"Unsupported welcome action role: {role}")
    _set_widget_property(button, "welcomeRole", role)


def mark_error_text(label: QLabel) -> None:
    _set_widget_property(label, "errorText", "true")
    apply_error_text_style(label)


TextRole = Literal[
    "pageTitle", "dialogTitle", "sectionTitle", "subsectionTitle", "body", "supporting", "metadata",
]


def mark_trial_role(label: QWidget, present: bool | None) -> None:
    """Distinguish target, base-only and unused cells in a trial preview."""

    role = None if present is None else "oddball" if present else "base"
    if label.property("trialRole") != role:
        _set_widget_property(label, "trialRole", role)


def mark_text_role(label: QLabel, role: TextRole, *, refresh: bool = False) -> None:
    """Assign type during construction and inherit the surface's active theme."""
    if label.property("studioTextRole") != role:
        label.setProperty("studioTextRole", role)
        if refresh:
            refresh_widget_style(label)


def _text_role_stylesheet(theme: StudioTheme) -> str:
    return f"""
    QLabel[studioTextRole="pageTitle"] {{
        color: {theme.text_primary};
        font-size: {FONT_SIZE_PAGE_TITLE}px;
        font-weight: 700;
    }}
    QLabel[studioTextRole="dialogTitle"],
    QLabel[dialogHeading="true"] {{
        color: {theme.text_primary};
        font-size: {FONT_SIZE_DIALOG_TITLE}px;
        font-weight: 700;
    }}
    QLabel[studioTextRole="sectionTitle"] {{
        color: {theme.text_primary};
        font-size: {FONT_SIZE_SECTION_TITLE}px;
        font-weight: 700;
    }}
    QLabel[studioTextRole="subsectionTitle"] {{
        color: {theme.text_primary};
        font-size: {FONT_SIZE_BODY + 1}px;
        font-weight: 600;
    }}
    QLabel[studioTextRole="body"] {{
        color: {theme.text_primary};
        font-size: {FONT_SIZE_BODY}px;
    }}
    QLabel[studioTextRole="supporting"],
    QLabel[dialogHelp="true"] {{
        color: {theme.text_secondary};
        font-size: {FONT_SIZE_BODY}px;
    }}
    QLabel[studioTextRole="metadata"] {{
        color: {theme.text_secondary};
        font-size: {FONT_SIZE_META}px;
    }}
    """


def _inline_status_stylesheet(theme: StudioTheme) -> str:
    return f"""
    QLabel[statusBadge="true"][statusPresentation="inline"] {{
        border: none;
        background-color: transparent;
        padding: 0;
        color: {theme.text_secondary};
        font-size: {FONT_SIZE_META}px;
        font-weight: 700;
    }}
    QLabel[statusPresentation="inline"][statusState="ready"] {{ color: {theme.success_text}; }}
    QLabel[statusPresentation="inline"][statusState="warning"] {{ color: {theme.warning_text}; }}
    QLabel[statusPresentation="inline"][statusState="info"] {{ color: {theme.info_text}; }}
    QLabel[statusPresentation="inline"][statusState="pending"] {{ color: {theme.pending_text}; }}
    QLabel[statusPresentation="inline"][statusState="error"] {{ color: {theme.error_text}; }}
    """


def _resolved_theme(theme: StudioTheme | QPalette | None = None) -> StudioTheme:
    if isinstance(theme, StudioTheme):
        return theme
    return resolve_studio_theme(theme)


class _PaletteStylesheetFilter(QObject):
    """Refresh local semantic styles when the effective Windows palette changes."""

    def __init__(
        self,
        widget: QWidget,
        builder: Callable[[QPalette], str],
    ) -> None:
        super().__init__(widget)
        self._widget = widget
        self._builder = builder
        self._applying = False

    def apply(self, palette: QPalette | None = None) -> None:
        if self._applying:
            return
        self._applying = True
        try:
            stylesheet = self._builder(palette if palette is not None else self._widget.palette())
            if self._widget.styleSheet() != stylesheet:
                self._widget.setStyleSheet(stylesheet)
        finally:
            self._applying = False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() in {
            QEvent.Type.ApplicationPaletteChange,
            QEvent.Type.ThemeChange,
        }:
            # A local stylesheet may still supply the old Window brush. Resolve
            # application changes from the fresh application palette instead.
            self.apply(QApplication.palette())
        elif event.type() == QEvent.Type.PaletteChange:
            self.apply()
        return super().eventFilter(watched, event)


def _apply_palette_stylesheet(
    widget: QWidget, builder: Callable[[QPalette], str]
) -> None:
    observer = widget.findChild(
        _PaletteStylesheetFilter,
        "studio_palette_stylesheet_filter",
        Qt.FindChildOption.FindDirectChildrenOnly,
    )
    if observer is None:
        observer = _PaletteStylesheetFilter(widget, builder)
        observer.setObjectName("studio_palette_stylesheet_filter")
        widget.installEventFilter(observer)
    observer.apply()


_FORM_CONTROL_CORNER_RADIUS = 6


def form_controls_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    """Shared compact fields with native dropdowns and buttonless numeric inputs."""

    theme = _resolved_theme(theme)
    return f"""
    QLineEdit, QComboBox, QAbstractSpinBox, QTextEdit, QPlainTextEdit {{
        color: {theme.text_primary};
        background-color: {theme.surface_elevated};
        border: 1px solid {theme.control_border};
        border-radius: {_FORM_CONTROL_CORNER_RADIUS}px;
        padding: 3px 6px;
        font-size: {FONT_SIZE_CONTROL}px;
        selection-background-color: {theme.primary};
        selection-color: {theme.selected_text};
    }}
    QLineEdit, QComboBox, QAbstractSpinBox {{
        min-height: 22px;
    }}
    QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
        width: 0px;
        height: 0px;
        border: none;
    }}
    QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover,
    QTextEdit:hover, QPlainTextEdit:hover {{
        border-color: {theme.text_hint};
    }}
    QPlainTextEdit[featureRequestEditor="true"],
    QPlainTextEdit#project_description_edit,
    QPlainTextEdit#tutorial_introduction, QLineEdit[trialRange="true"] {{
        placeholder-text-color: {theme.text_hint};
    }}
    QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus,
    QTextEdit:focus, QPlainTextEdit:focus {{
        border-color: {theme.focus_ring};
    }}
    QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled,
    QTextEdit:disabled, QPlainTextEdit:disabled {{
        color: {theme.disabled_text};
        background-color: {theme.surface_alt};
        border-color: {theme.border_soft};
    }}
    QAbstractSpinBox QLineEdit, QComboBox QLineEdit {{
        border: none;
        border-radius: 0;
        padding: 0;
        min-height: 0;
        background-color: transparent;
    }}
    QComboBox QAbstractItemView {{
        color: {theme.text_primary};
        background-color: {theme.surface_elevated};
        selection-background-color: {theme.primary};
        selection-color: {theme.selected_text};
        border: 1px solid {theme.control_border};
    }}
    QCheckBox, QRadioButton {{
        color: {theme.text_primary};
        spacing: 8px;
        font-size: {FONT_SIZE_CONTROL}px;
    }}
    QCheckBox:disabled, QRadioButton:disabled {{
        color: {theme.disabled_text};
    }}
    QTabWidget::pane {{
        border: 1px solid {theme.border_soft};
        border-radius: 6px;
        background-color: {theme.surface};
    }}
    QTabBar::tab {{
        color: {theme.text_secondary};
        background-color: {theme.surface_alt};
        border: none;
        border-bottom: 2px solid transparent;
        padding: 7px 12px;
    }}
    QTabBar::tab:selected {{
        color: {theme.text_primary};
        border-bottom-color: {theme.primary};
        background-color: {theme.surface};
    }}
    QTabBar::tab:hover {{
        color: {theme.text_primary};
    }}
    QGroupBox {{
        color: {theme.text_primary};
        border: 1px solid {theme.border_soft};
        border-radius: 8px;
        margin-top: 10px;
        padding-top: 8px;
        font-weight: 600;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 10px;
        padding: 0 4px;
    }}
    """


def dialog_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)
    return studio_theme_stylesheet(theme) + section_card_stylesheet(theme) + f"""
    QDialog[studioDialog="true"] {{
        background-color: {theme.page_background};
        color: {theme.text_primary};
        font-size: {FONT_SIZE_BODY}px;
    }}
    QListWidget#visit_version_rows::item {{
        border: 1px solid transparent;
        border-radius: 4px;
        padding: 2px 7px;
    }}
    QListWidget#visit_version_rows::item:hover {{
        background-color: {theme.surface_alt};
    }}
    QListWidget#visit_version_rows::item:selected {{
        background-color: {theme.info_bg};
        border-color: {theme.info_border};
        color: {theme.text_primary};
    }}
    QListWidget#visit_version_rows::item:focus {{
        border-color: {theme.focus_ring};
    }}
    QTableWidget#version_assigned_visits::item {{
        padding: 2px 8px;
    }}
    QTableWidget#version_assigned_visits QHeaderView::section {{
        padding: 4px 8px;
    }}
    QTabBar#trigger_code_tabs::tab:selected {{
        border-bottom-color: transparent;
    }}
    QTableWidget#trigger_code_table {{
        background-color: {theme.surface};
        alternate-background-color: {theme.page_background};
        color: {theme.text_primary};
        font-size: {FONT_SIZE_BODY}px;
        border: none;
        selection-background-color: {theme.primary};
        selection-color: {theme.selected_text};
    }}
    QTableWidget#trigger_code_table::item {{
        padding: 0 8px;
    }}
    QTableWidget#trigger_code_table QHeaderView::section {{
        background-color: {theme.surface_alt};
        color: {theme.text_secondary};
        border: none;
        border-bottom: 1px solid {theme.border_soft};
        font-weight: 600;
        padding: 4px 8px;
    }}
    QFrame[trialDivider="true"] {{
        background-color: {theme.border_soft};
        border: none;
    }}
    QToolButton[trialCell="true"] {{
        background-color: transparent;
        border: none;
        padding: 0;
        font-size: {FONT_SIZE_BODY}px;
    }}
    QLabel[trialRole="oddball"], QToolButton[trialRole="oddball"] {{
        background-color: {theme.primary};
        color: {theme.selected_text};
        border-radius: 4px;
        padding: 0;
    }}
    QLabel[trialRole="base"], QToolButton[trialRole="base"] {{
        border: 1px solid {theme.border};
        color: {theme.text_primary};
        border-radius: 4px;
        padding: 0;
    }}
    QToolButton[trialCell="true"]:enabled:hover, QToolButton[trialCell="true"]:focus {{
        border: 2px solid {theme.focus_ring};
    }}
    QToolButton[trialCell="true"]:checked {{
        border: 3px solid {theme.focus_ring};
    }}
    QFrame#settings_sidebar {{
        background-color: {theme.surface};
        border: none;
        border-right: 1px solid {theme.border_soft};
    }}
    QListWidget#settings_navigation {{
        background-color: transparent;
        color: {theme.text_primary};
        border: none;
        outline: none;
        font-size: {FONT_SIZE_CONTROL}px;
    }}
    QListWidget#settings_navigation::item {{
        padding: 3px 14px;
        margin: 0;
        border: 1px solid transparent;
        border-radius: 6px;
    }}
    QListWidget#settings_navigation::item:hover {{
        background-color: {theme.surface_elevated};
    }}
    QListWidget#settings_navigation::item:selected {{
        background-color: {theme.surface_alt};
        color: {theme.text_primary};
    }}
    QListWidget#settings_navigation::item:selected:focus {{
        border-color: {theme.focus_ring};
    }}
    QLineEdit[displaySettingsField="true"],
    QComboBox[displaySettingsField="true"],
    QSpinBox[displaySettingsField="true"] {{
        min-height: 24px;
        max-height: 24px;
    }}
    QStackedWidget#settings_pages,
    QScrollArea[settingsPageScroll="true"],
    QWidget#settings_page_viewport {{
        background-color: transparent;
    }}
    QLabel[settingsSectionTitle="true"] {{
        color: {theme.text_primary};
        font-size: {FONT_SIZE_SECTION_TITLE}px;
        font-weight: 600;
    }}
    QFrame#settings_account_divider {{
        background-color: {theme.border};
    }}
    QPushButton[settingsThemeOption="true"] {{
        color: {theme.text_primary};
        background-color: transparent;
        border: 2px solid transparent;
        border-radius: 6px;
        padding: 6px 11px;
        min-height: 20px;
    }}
    QPushButton[settingsThemeOption="true"]:checked {{
        font-weight: 700;
    }}
    QPushButton[settingsThemeOption="true"]:hover {{
        border-color: {theme.border_soft};
    }}
    QPushButton[settingsThemeOption="true"]:focus,
    QPushButton[settingsThemeOption="true"]:pressed {{
        border-color: {theme.focus_ring};
    }}
    """


def _participant_stylesheet(palette: QPalette) -> str:
    from fpvs_studio.gui.workspace_styles import participant_styles

    theme = _resolved_theme(palette)
    return dialog_stylesheet(theme) + participant_styles(theme) + _designer_controls(theme)


def _event_markers_dialog_stylesheet(palette: QPalette) -> str:
    theme = _resolved_theme(palette)
    return dialog_stylesheet(theme) + _event_marker_styles(theme)


def _event_marker_styles(theme: StudioTheme) -> str:
    return f"""
    QTableWidget#event_markers_code_table {{
        background: {theme.surface};
        alternate-background-color: {theme.page_background};
        border: 1px solid {theme.border_soft};
        gridline-color: {theme.border_soft};
        outline: 0;
    }}
    QTableWidget#event_markers_code_table::item:selected {{
        background: {theme.surface_alt};
        color: {theme.text_primary};
    }}
    QTableWidget#event_markers_code_table QHeaderView::section {{
        background: {theme.page_background};
        color: {theme.text_primary};
        padding: 5px 7px;
        border: 0;
        border-bottom: 1px solid {theme.border_soft};
        font-weight: 600;
    }}
    QWidget#event_markers_editor QRadioButton:checked {{
        color: {theme.primary};
        font-weight: 600;
    }}
    QWidget#event_markers_editor QRadioButton:disabled {{ color: {theme.disabled_text}; }}
    QFrame#event_markers_options, QFrame#event_markers_preview {{
        background: {theme.page_background};
        border: 1px solid {theme.border_soft};
        border-radius: 6px;
    }}
    QLabel[eventMarkerCode="true"] {{
        background: {theme.surface};
        color: {theme.primary};
        border: 1px solid {theme.border_soft};
        border-radius: 4px;
        font-weight: 600;
    }}
    QLabel[eventMarkerOddball="true"] {{
        background: {theme.surface_alt};
        border-color: {theme.primary};
    }}
    """


def apply_dialog_theme(widget: QWidget) -> None:
    widget.setProperty("studioDialog", "true")
    participant = widget.objectName() in {
        "pre_condition_questions_dialog",
        "post_condition_questions_dialog",
        "condition_task_dialog",
    }
    parent = widget.parentWidget()
    if (participant and not widget.isWindow() and parent is not None
            and parent.property("conditionModifiersDialog")):
        # The sequence already supplies both the dialog and participant styles.
        return
    builder: Callable[[QPalette], str]
    if participant:
        builder = _participant_stylesheet
    elif widget.objectName() == "event_markers_dialog":
        builder = _event_markers_dialog_stylesheet
    else:
        builder = dialog_stylesheet
    _apply_palette_stylesheet(widget, builder)


def _designer_controls(theme: StudioTheme) -> str:
    return f"""
    QWidget#designer_properties {{background: {theme.surface};}}
    QListWidget#layer_list {{border: none; background: {theme.surface};
        color: {theme.text_primary}; outline: none;}}
    QListWidget#layer_list::item {{padding: 9px 8px; border-radius: 5px;}}
    QListWidget#layer_list::item:hover {{background: {theme.surface_elevated};}}
    QListWidget#layer_list::item:selected {{background: {theme.surface_alt};
        color: {theme.text_primary}; font-weight: 600;}}
    QListWidget#layer_list::item:focus {{border: 1px solid {theme.focus_ring};}}
    QLabel#designer_problem {{color: {theme.error_text};}}
    QWidget#designer_properties QToolButton {{color: {theme.primary};
        background: transparent; border: none; padding: 3px;}}
    QWidget#designer_properties QToolButton:disabled {{color: {theme.text_muted};}}
    QWidget#designer_properties QToolButton:focus {{border: 1px solid {theme.focus_ring};}}
    """


def apply_designer_theme(widget: QWidget) -> None:
    widget.setProperty("studioDialog", "true")
    if widget.isWindow():
        _apply_palette_stylesheet(widget, _participant_stylesheet)


def _library_dialog_stylesheet(palette: QPalette) -> str:
    theme = _resolved_theme(palette)
    return dialog_stylesheet(theme) + f"""
    QFrame#library_workspace {{
        border: 1px solid {theme.border_soft};
        border-radius: {CARD_CORNER_RADIUS}px;
        background: {theme.surface_elevated};
    }}
    QWidget#library_sidebar {{
        background: {theme.surface};
        border-right: 1px solid {theme.border_soft};
    }}
    QFrame#library_group_divider {{ background: {theme.border_soft}; border: none; }}
    QScrollArea#library_catalog_scroll, QWidget#library_catalog_groups {{
        background: {theme.surface};
        border: none;
    }}
    QTextBrowser#library_experiment_details {{
        border: none;
        padding: 12px;
        background: {theme.surface_elevated};
    }}
    QPushButton[libraryProject="true"] {{
        border: 1px solid transparent;
        border-radius: 6px;
        background: transparent;
        text-align: left;
        padding: 7px 10px;
        font-weight: 600;
    }}
    QPushButton[libraryProject="true"]:hover {{ background: {theme.surface_alt}; }}
    QPushButton[libraryProject="true"]:checked {{
        background: {theme.info_bg};
        border-color: {theme.primary};
    }}
    QPushButton[libraryProject="true"]:focus {{ border-color: {theme.focus_ring}; }}
    QPushButton[libraryProject="true"]:checked:focus {{ border: 2px solid {theme.focus_ring}; }}
    QPushButton[libraryProject="true"][libraryInstallation="installed"],
    QPushButton[libraryProject="true"][libraryInstallation="update"] {{
        border-left: 3px solid {theme.success_text};
    }}
    """


def apply_library_dialog_theme(widget: QWidget) -> None:
    widget.setProperty("studioDialog", "true")
    _apply_palette_stylesheet(widget, _library_dialog_stylesheet)


def action_palette_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    """Use the shared dialog and focus treatment for searchable command lists."""

    theme = _resolved_theme(theme)
    return dialog_stylesheet(theme) + f"""
    QTreeWidget#action_palette_results {{
        background-color: {theme.surface};
        color: {theme.text_primary};
        border: 1px solid {theme.control_border};
        border-radius: 6px;
        outline: none;
    }}
    QTreeWidget#action_palette_results::item {{
        padding: 8px 6px;
    }}
    QTreeWidget#action_palette_results::item:selected {{
        background-color: {theme.primary};
        color: {theme.selected_text};
    }}
    QTreeWidget#action_palette_results::item:disabled {{
        color: {theme.disabled_text};
    }}
    QTreeWidget#action_palette_results:focus {{
        border-color: {theme.focus_ring};
    }}
    QTreeWidget#action_palette_results QHeaderView::section {{
        color: {theme.text_secondary};
        background-color: {theme.surface_alt};
        border: none;
        padding: 6px;
    }}
    """


def apply_action_palette_theme(widget: QWidget) -> None:
    widget.setProperty("studioDialog", "true")
    _apply_palette_stylesheet(widget, action_palette_stylesheet)


def condition_modifier_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    """Keep modifier labels and image lists readable across native palette changes."""
    from fpvs_studio.gui.workspace_styles import participant_styles

    theme = _resolved_theme(theme)
    return dialog_stylesheet(theme) + f"""
    QDialog[conditionModifiersDialog="true"] QLabel {{
        color: {theme.text_primary};
    }}
    QDialog[conditionModifiersDialog="true"] QLabel[errorText="true"] {{
        color: {theme.error_text};
    }}
    QDialog[conditionModifiersDialog="true"] QListWidget {{
        color: {theme.text_primary};
        background-color: {theme.surface};
        border: 1px solid {theme.control_border};
        border-radius: 6px;
    }}
    QDialog[conditionModifiersDialog="true"] QListWidget:focus {{
        border-color: {theme.focus_ring};
    }}
    QDialog[conditionModifiersDialog="true"] QListWidget::item:selected {{
        color: {theme.selected_text};
        background-color: {theme.primary};
    }}
    QToolButton#modifier_advanced_toggle {{
        color: {theme.text_primary};
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 4px;
        padding: 3px 5px;
    }}
    QToolButton#modifier_advanced_toggle:hover {{
        background-color: {theme.surface_alt};
    }}
    QToolButton#modifier_advanced_toggle:focus {{
        border-color: {theme.focus_ring};
    }}
    """ + participant_styles(theme) + _designer_controls(theme)


def apply_condition_modifier_theme(widget: QWidget) -> None:
    widget.setProperty("studioDialog", "true")
    widget.setProperty("conditionModifiersDialog", "true")
    _apply_palette_stylesheet(widget, condition_modifier_stylesheet)


def experiment_role_colors(role: str, theme: StudioTheme) -> tuple[str, str, str]:
    """Background, border and text for the designer's target identities."""
    dark = QColor(theme.page_background).lightness() < 128
    if role == "t1":
        return ("#16494c", "#41b8bd", "#83dedf") if dark else ("#e7f7f6", "#208b8c", "#147476")
    if role in ("t2", "target_pair", "oddball"):
        return ("#463a24", "#d5a134", "#ffd16a") if dark else ("#fff4de", "#bb861e", "#825908")
    return theme.surface_alt, theme.border, theme.text_secondary


def experiment_designer_stylesheet(
    theme: StudioTheme | QPalette | None = None, *, compact: bool = False
) -> str:
    """Quiet controls around the visual sequence workspace."""
    resolved = _resolved_theme(theme)
    body_size, meta_size = (13, 12) if compact else (16, 14)
    return dialog_stylesheet(resolved) + f"""
    QWidget#experiment_designer_widget QWidget {{ font-size: {body_size}px; }}
    QWidget#experiment_designer_widget QLabel[designerRole="condition"] {{
        background: transparent; border: none; padding: 0 12px;
    }}
    QWidget#experiment_designer_widget QLabel[designerRole="heading"] {{
        font-size: 20px;
        font-weight: 600;
        color: {resolved.text_primary};
        background: transparent;
        border: none;
    }}
    QWidget#experiment_designer_widget QLabel[designerRole="secondary"] {{
        font-size: {meta_size}px;
        color: {resolved.text_secondary};
        background: transparent;
        border: none;
    }}
    QWidget#experiment_designer_widget QLabel[designerRole="sectionTitle"] {{
        font-size: {15 if compact else 18}px;
        font-weight: 600; background: transparent; border: none;
    }}
    QWidget#experiment_designer_widget QLabel[designerRole="sourceTitle"] {{
        font-weight: 600; background: transparent; border: none;
    }}
    QWidget#experiment_designer_widget QFrame[designerPanel="true"],
    QWidget#experiment_designer_widget QFrame[designerSourceCard="true"],
    QWidget#experiment_designer_widget QFrame[designerControls="true"] {{
        background: transparent;
        border: none;
    }}
    QWidget#experiment_designer_widget QTabBar::tab {{
        background: transparent; padding: 7px 20px; border: none;
        border-bottom: 3px solid transparent; color: {resolved.text_secondary};
    }}
    QWidget#experiment_designer_widget QFrame[stimulusRole="t1"]
    QLabel[designerRole="sourceTitle"] {{ color: {experiment_role_colors('t1', resolved)[2]}; }}
    QWidget#experiment_designer_widget QFrame[stimulusRole="t2"]
    QLabel[designerRole="sourceTitle"] {{ color: {experiment_role_colors('t2', resolved)[2]}; }}
    QWidget#experiment_designer_widget QTabBar::tab:selected {{
        border-bottom-color: #41b8bd; color: {resolved.text_primary}; font-weight: 600;
    }}
    QWidget#experiment_designer_widget QPushButton[primaryActionRole="true"] {{
        background: #237f83; border-color: #329a9d; color: #ffffff;
        min-height: 26px; padding: 6px 20px;
    }}
    QWidget#experiment_designer_widget QPushButton[primaryActionRole="true"]:hover {{
        background: {resolved.primary_hover}; color: {resolved.selected_text};
    }}
    QWidget#experiment_designer_widget QPushButton[primaryActionRole="true"]:disabled {{
        background: {resolved.surface_alt}; color: {resolved.disabled_text};
        border-color: {resolved.border_soft};
    }}
    QWidget#experiment_designer_widget QLabel[designerRole="computed"] {{
        color: {experiment_role_colors('t2', resolved)[2]}; font-size: 20px; font-weight: 600;
        padding: 2px 4px; border: none; background: transparent;
    }}
    QWidget#experiment_designer_widget QLabel[designerRole="blankPreview"] {{
        background: {resolved.surface_alt}; border: 1px solid {resolved.border};
        border-radius: 6px; color: {resolved.text_secondary};
    }}
    QWidget#experiment_designer_widget QPushButton[designerIsiChoice] {{
        min-height: 20px; padding: 2px 6px; border-radius: 0;
        font-weight: 400; background: {resolved.surface_alt};
        border: 1px solid {resolved.border}; color: {resolved.text_primary};
    }}
    QWidget#experiment_designer_widget QPushButton[designerIsiChoice="blank"] {{
        border-top-left-radius: 5px; border-bottom-left-radius: 5px;
    }}
    QWidget#experiment_designer_widget QPushButton[designerIsiChoice="image"] {{
        border-top-right-radius: 5px; border-bottom-right-radius: 5px;
    }}
    QWidget#experiment_designer_widget QPushButton[designerIsiChoice]:checked,
    QWidget#experiment_designer_widget QPushButton[designerIsiChoice]:focus {{
        border: 2px solid {resolved.focus_ring}; padding: 1px 5px;
        background: {resolved.surface_elevated};
    }}
    QWidget#experiment_designer_widget QPushButton[designerIsiChoice]:disabled {{
        color: {resolved.disabled_text};
    }}
    QWidget#experiment_designer_widget QPushButton[quietAction="true"] {{
        background: transparent;
        color: {resolved.text_secondary};
        border: 1px solid transparent;
        border-radius: 4px;
        padding: 2px 7px;
        min-height: 16px;
        font-weight: 400;
    }}
    QWidget#experiment_designer_widget QPushButton[quietAction="true"]:hover,
    QWidget#experiment_designer_widget QPushButton[quietAction="true"]:checked {{
        background: {resolved.surface_alt};
        color: {resolved.text_primary};
    }}
    QWidget#experiment_designer_widget QPushButton[quietAction="true"]:focus {{
        border-color: {resolved.focus_ring};
    }}
    QWidget#experiment_designer_widget QPushButton[quietAction="true"]:disabled {{
        color: {resolved.disabled_text};
    }}
    QWidget#experiment_designer_widget QPushButton[designerFolder="true"] {{
        min-height: 20px; padding: 2px 12px; border-radius: 4px;
        border: 1px solid {resolved.border}; background: {resolved.surface_alt};
        font-weight: 400;
    }}
    QWidget#experiment_designer_widget QPushButton[designerPreview="true"] {{
        min-height: 24px; padding: 4px 12px; font-weight: 400;
    }}
    """


def apply_experiment_designer_theme(widget: QWidget) -> None:
    widget.setProperty("studioDialog", "true")
    _apply_palette_stylesheet(
        widget,
        lambda palette: experiment_designer_stylesheet(
            palette, compact=bool(widget.property("designerCompact"))
        ),
    )


def attentional_blink_stream_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    """Flat source controls and a readable condition table for the AB study."""
    resolved = _resolved_theme(theme)
    return form_controls_stylesheet(resolved) + f"""
    QWidget#ab_stream_designer QLabel[abTextRole="heading"] {{
        font-size: 16px; font-weight: 600; color: {resolved.text_primary};
    }}
    QWidget#ab_stream_designer QLabel[abTextRole="source"] {{
        font-weight: 600; color: {resolved.text_primary};
    }}
    QWidget#ab_stream_designer QLabel[abTextRole="secondary"] {{
        color: {resolved.text_secondary}; font-size: 12px;
    }}
    QWidget#ab_stream_designer QTableWidget {{
        background: {resolved.surface}; alternate-background-color: {resolved.surface_alt};
        color: {resolved.text_primary}; border: 1px solid {resolved.border_soft};
        border-radius: 5px; selection-background-color: {resolved.primary};
        selection-color: {resolved.selected_text};
    }}
    QWidget#ab_stream_designer QTableWidget::item {{ padding: 0 8px; }}
    QWidget#ab_stream_designer QHeaderView::section {{
        background: {resolved.surface_alt}; color: {resolved.text_secondary};
        padding: 7px 8px; border: none; font-weight: 500;
    }}
    QWidget#ab_stream_designer QLineEdit {{ padding: 3px 8px; }}
    QLabel#ab_preview_symbol {{
        background: #22262C; color: #FFFFFF; border-radius: 5px;
        font-size: 28px; font-weight: 600; qproperty-alignment: AlignCenter;
    }}
    """


def apply_attentional_blink_stream_theme(widget: QWidget) -> None:
    _apply_palette_stylesheet(widget, attentional_blink_stream_stylesheet)


def studio_theme_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)
    color_page_background = theme.page_background
    color_surface_alt = theme.surface_alt
    color_surface_elevated = theme.surface_elevated
    color_border_soft = theme.border_soft
    color_text_primary = theme.text_primary
    color_text_secondary = theme.text_secondary
    color_primary = theme.primary
    color_primary_border = theme.primary_border
    color_primary_hover = theme.primary_hover
    color_primary_pressed = theme.primary_pressed
    color_success_bg = theme.success_bg
    color_success_border = theme.success_border
    color_success_text = theme.success_text
    color_warning_bg = theme.warning_bg
    color_warning_border = theme.warning_border
    color_warning_text = theme.warning_text
    color_info_bg = theme.info_bg
    color_info_border = theme.info_border
    color_info_text = theme.info_text
    color_pending_bg = theme.pending_bg
    color_pending_border = theme.pending_border
    color_pending_text = theme.pending_text
    return form_controls_stylesheet(theme) + error_text_stylesheet(theme) + f"""
    QMainWindow#studio_main_window,
    QStackedWidget#main_stack,
    QDialog#update_dialog,
    QDialog#standalone_updater,
    QDialog#updater_install_progress,
    QDialog#bundle_export_options_dialog,
    QDialog#bundle_import_review_dialog,
    QDialog#bundle_import_progress_dialog,
    QDialog#import_display_settings_dialog {{
        background-color: {color_page_background};
        color: {color_text_primary};
        font-size: {FONT_SIZE_BODY}px;
    }}
    QMainWindow#studio_main_window QWidget {{
        font-size: {FONT_SIZE_BODY}px;
    }}
    QWidget[bundleProcessingPage="true"] {{
        background-color: {color_page_background};
        color: {color_text_primary};
    }}
    QWidget[bundleResultPage="true"] {{
        background-color: {color_page_background};
        color: {color_text_primary};
    }}
    QFrame[bundleProcessingCard="true"],
    QFrame[bundleResultCard="true"] {{
        background-color: {color_surface_elevated};
        border: 1px solid {color_border_soft};
        border-radius: {CARD_CORNER_RADIUS + 2}px;
    }}
    QLabel[bundleWorkflowRole="title"],
    QLabel[bundleResultRole="title"] {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_PAGE_TITLE + 2}px;
        font-weight: 700;
    }}
    QLabel[bundleResultRole="lead"] {{
        color: {color_text_secondary};
        font-size: {FONT_SIZE_BODY + 1}px;
    }}
    QLabel[bundleWorkflowRole="sectionTitle"] {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_SECTION_TITLE}px;
        font-weight: 700;
    }}
    QLabel[bundleWorkflowRole="fileName"] {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_BODY + 1}px;
        font-weight: 700;
    }}
    QLabel[bundleWorkflowRole="meta"],
    QLabel[bundleWorkflowRole="note"] {{
        color: {color_text_secondary};
        font-size: {FONT_SIZE_BODY}px;
    }}
    QLabel[bundleProcessingRole="title"] {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_PAGE_TITLE + 2}px;
        font-weight: 700;
    }}
    QLabel[bundleProcessingRole="statusHint"] {{
        color: {color_text_secondary};
        font-size: {FONT_SIZE_BODY + 1}px;
    }}
    QLabel[bundleProcessingRole="contextLabel"] {{
        color: {theme.text_muted};
        font-size: {FONT_SIZE_META}px;
        font-weight: 700;
    }}
    QLabel[bundleProcessingRole="activity"] {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_BODY + 1}px;
        font-weight: 700;
    }}
    QFrame#bundle_import_processing_header {{
        background-color: {color_page_background};
        border: none;
        border-bottom: 1px solid {color_border_soft};
        border-top-left-radius: {CARD_CORNER_RADIUS}px;
        border-top-right-radius: {CARD_CORNER_RADIUS}px;
    }}
    QLabel#bundle_import_processing_title_label {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_DIALOG_TITLE + 4}px;
        font-weight: 700;
    }}
    QLabel#bundle_import_processing_icon {{
        background-color: {theme.info_bg};
        border-radius: 8px;
    }}
    QFrame[importProcessingStep="true"] {{
        border: none;
        border-radius: 8px;
        background: transparent;
    }}
    QFrame[importProcessingStep="true"][processingStepState="active"] {{
        background: {theme.info_bg};
    }}
    QFrame[importProcessingStep="true"][processingStepState="failed"] {{
        background: {theme.error_bg};
    }}
    QLabel[importProcessingStepLabel="true"] {{
        color: {theme.text_muted};
        font-size: {FONT_SIZE_BODY}px;
    }}
    QLabel[importProcessingStepLabel="true"][processingStepState="active"] {{
        color: {theme.info_text};
        font-weight: 700;
    }}
    QLabel[importProcessingStepLabel="true"][processingStepState="complete"] {{
        color: {color_text_primary};
    }}
    QLabel[importProcessingStepLabel="true"][processingStepState="failed"],
    QLabel#bundle_import_processing_outcome[importOutcome="error"] {{
        color: {theme.error_text};
        font-weight: 600;
    }}
    QLabel#bundle_import_processing_outcome {{
        color: {color_text_secondary};
        font-size: {FONT_SIZE_BODY}px;
    }}
    QFrame#bundle_import_processing_footer {{
        border: none;
        border-top: 1px solid {color_border_soft};
    }}
    QToolButton#bundle_import_processing_locations {{
        color: {color_text_secondary};
        background: transparent;
        border: 1px solid transparent;
        border-radius: 6px;
        padding: 5px 8px;
        min-height: 23px;
    }}
    QToolButton#bundle_import_processing_locations:hover {{
        background: {theme.surface_alt};
    }}
    QToolButton#bundle_import_processing_locations:focus {{
        border-color: {theme.focus_ring};
    }}
    QLabel[importDisplayRole="title"] {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_PAGE_TITLE + 2}px;
        font-weight: 700;
    }}
    QLabel[importDisplayRole="lead"],
    QLabel[importDisplayRole="helper"] {{
        color: {color_text_secondary};
        font-size: {FONT_SIZE_BODY}px;
    }}
    QLabel[importDisplayRole="columnHeader"] {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_BODY}px;
        font-weight: 700;
    }}
    QLabel[processingStepNumber="true"] {{
        border: 1px solid {color_border_soft};
        border-radius: 15px;
        background-color: transparent;
        color: {theme.text_muted};
        font-size: {FONT_SIZE_BODY}px;
        font-weight: 700;
    }}
    QLabel[processingStepNumber="true"][processingStepState="active"] {{
        border-color: {color_primary_border};
        background-color: {color_primary};
        color: {theme.selected_text};
    }}
    QLabel[processingStepNumber="true"][processingStepState="active"][processingStepPulse="on"] {{
        border-color: {color_primary_hover};
        background-color: {color_primary_hover};
        color: {theme.selected_text};
    }}
    QLabel[processingStepNumber="true"][processingStepState="complete"] {{
        border-color: {color_success_border};
        background-color: {color_success_bg};
        color: {color_success_text};
    }}
    QLabel[processingStepLabel="true"] {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_BODY + 1}px;
        font-weight: 600;
    }}
    QLabel[processingStepLabel="true"][processingStepState="complete"] {{
        color: {color_success_text};
    }}
    QFrame#update_dialog_facts {{
        background-color: {color_surface_elevated};
        border: 1px solid {color_border_soft};
        border-radius: {CARD_CORNER_RADIUS}px;
    }}
    QPushButton {{
        border: 1px solid {theme.control_border};
        border-radius: {CARD_CORNER_RADIUS}px;
        background-color: {color_surface_elevated};
        padding: 6px 12px;
        color: {color_text_primary};
        font-size: {FONT_SIZE_CONTROL}px;
        min-height: 30px;
    }}
    QPushButton:hover, QPushButton:pressed {{
        border-color: {theme.text_hint};
        background-color: {color_surface_alt};
    }}
    QPushButton#update_dialog_release_notes_button:enabled:!hover:!focus,
    QPushButton#update_dialog_check_button:enabled:!hover:!focus {{
        background-color: transparent;
        border-color: transparent;
    }}
    QPushButton:disabled {{
        border-color: {color_border_soft};
        background-color: {color_surface_alt};
        color: {theme.disabled_text};
    }}
    QPushButton[launchActionRole="primary"],
    QPushButton[primaryActionRole="true"] {{
        border-color: {color_primary_border};
        background-color: {color_primary};
        color: {theme.selected_text};
        font-weight: 700;
        padding-left: 14px;
        padding-right: 14px;
    }}
    QPushButton[launchActionRole="primary"]:hover,
    QPushButton[primaryActionRole="true"]:hover {{
        border-color: {color_primary_hover};
        background-color: {color_primary_pressed};
    }}
    QPushButton[launchActionRole="primary"]:pressed,
    QPushButton[primaryActionRole="true"]:pressed {{
        border-color: {color_primary_border};
        background-color: {color_primary_pressed};
    }}
    QPushButton[launchActionRole="primary"]:disabled,
    QPushButton[primaryActionRole="true"]:disabled {{
        border-color: {theme.primary_disabled_bg};
        background-color: {theme.primary_disabled_bg};
        color: {theme.primary_disabled_text};
    }}
    QPushButton[secondaryActionRole="true"] {{
        font-weight: 600;
    }}
    QPushButton[compactInfoAction="true"] {{
        border-radius: 15px;
        padding: 0;
        min-height: 28px;
        max-height: 28px;
        font-weight: 700;
    }}
    QPushButton[destructiveActionRole="true"] {{
        color: {theme.destructive_text};
        font-weight: 600;
    }}
    QPushButton[destructiveActionRole="true"]:disabled {{
        color: {theme.disabled_text};
    }}
    QPushButton:focus {{
        border: 2px solid {theme.focus_ring};
    }}
    QPushButton[actionFeedbackButton="true"]:focus {{
        padding: 5px 11px;
    }}
    QPushButton[launchActionRole="primary"]:focus,
    QPushButton[primaryActionRole="true"]:focus {{
        border-color: {theme.selected_text};
    }}
    QPushButton[formFieldAction="true"] {{
        padding: 3px 12px;
        min-height: 22px;
    }}
    QPushButton[formFieldAction="true"]:focus {{
        padding: 2px 11px;
    }}
    QPushButton[compactAction="standard"] {{
        min-height: 22px;
        max-height: 22px;
    }}
    QPushButton[compactAction="inline"] {{
        min-height: 18px;
        max-height: 18px;
    }}
    QPushButton[compactAction="inline"][formFieldAction="true"] {{
        min-height: 24px;
        max-height: 24px;
    }}
    QLabel[statusBadge="true"] {{
        border: 1px solid {color_border_soft};
        border-radius: {CARD_CORNER_RADIUS}px;
        background-color: {color_surface_elevated};
        color: {color_text_primary};
        padding: 7px 18px;
        font-size: {FONT_SIZE_META}px;
        font-weight: 700;
    }}
    QLabel[statusBadge="true"][statusState="ready"] {{
        border-color: {color_success_border};
        background-color: {color_success_bg};
        color: {color_success_text};
    }}
    QLabel[statusBadge="true"][statusState="warning"] {{
        border-color: {color_warning_border};
        background-color: {color_warning_bg};
        color: {color_warning_text};
    }}
    QLabel[statusBadge="true"][statusState="info"] {{
        border-color: {color_info_border};
        background-color: {color_info_bg};
        color: {color_info_text};
    }}
    QLabel[statusBadge="true"][statusState="pending"] {{
        border-color: {color_pending_border};
        background-color: {color_pending_bg};
        color: {color_pending_text};
    }}
    QLabel[statusBadge="true"][statusState="error"] {{
        border-color: {theme.error_border};
        background-color: {theme.error_bg};
        color: {theme.error_text};
    }}
    QLabel[pathValue="true"] {{
        border: 1px solid {color_border_soft};
        border-radius: {CARD_CORNER_RADIUS}px;
        background-color: {color_surface_elevated};
        color: {color_text_primary};
        padding: 6px 8px;
    }}
    QListWidget#condition_list,
    QListWidget#setup_wizard_condition_list,
    QListWidget#run_readiness_checklist {{
        border: 1px solid {theme.control_border};
        border-radius: {CARD_CORNER_RADIUS}px;
        background-color: {color_surface_elevated};
        outline: none;
    }}
    QListWidget#condition_list {{
        padding: 4px;
    }}
    QListWidget#setup_wizard_condition_list {{
        padding: 5px;
    }}
    QListWidget#condition_list::item {{
        padding: 7px 10px;
        border-radius: 8px;
    }}
    QListWidget#setup_wizard_condition_list::item {{
        padding: 5px 10px;
        border-radius: 8px;
    }}
    QListWidget#condition_list::item:hover {{
        background-color: {color_surface_alt};
    }}
    QListWidget#setup_wizard_condition_list::item:hover {{
        background-color: {color_surface_alt};
    }}
    QListWidget#condition_list::item:selected {{
        background-color: {color_primary};
        color: {theme.selected_text};
        font-weight: 700;
    }}
    QListWidget#setup_wizard_condition_list::item:selected {{
        background-color: {color_primary};
        color: {theme.selected_text};
        font-weight: 700;
    }}
    QListWidget#run_readiness_checklist::item {{
        padding: 4px 6px;
    }}
    QListWidget#condition_list:focus,
    QListWidget#setup_wizard_condition_list:focus,
    QListWidget#run_readiness_checklist:focus {{
        border-color: {theme.focus_ring};
    }}
    QWidget[setupProgressStepper="true"] {{
        background-color: transparent;
    }}
    QWidget[setupProgressStep="true"] {{
        background-color: transparent;
    }}
    QLabel[setupProgressCircle="true"] {{
        border: 1px solid {color_border_soft};
        border-radius: 15px;
        background-color: {color_surface_elevated};
        color: {color_text_secondary};
        font-size: {FONT_SIZE_CONTROL}px;
        font-weight: 700;
    }}
    QLabel[setupProgressCircle="true"][setupProgressState="complete"] {{
        border-color: {color_success_border};
        background-color: {color_success_bg};
        color: {color_success_text};
    }}
    QLabel[setupProgressCircle="true"][setupProgressState="current"] {{
        border-color: {color_primary_border};
        background-color: {color_primary};
        color: {theme.selected_text};
    }}
    QLabel[setupProgressLabel="true"] {{
        color: {color_text_secondary};
        font-size: {FONT_SIZE_META}px;
        font-weight: 500;
    }}
    QLabel[setupProgressLabel="true"][setupProgressState="current"] {{
        color: {color_primary};
        font-weight: 700;
    }}
        QLabel#setup_wizard_step_3_timing_display_label[setupProgressState="current"] {{
        font-weight: 500;
    }}
    QLabel[setupProgressLabel="true"][setupProgressState="complete"] {{
        color: {color_text_primary};
    }}
    QFrame[setupSourceCard="true"] {{
        border: 1px solid {color_border_soft};
        border-radius: {CARD_CORNER_RADIUS}px;
        background-color: {color_surface_elevated};
    }}
    QFrame[setupMetricStrip="true"] {{
        border: none;
        background-color: transparent;
    }}
    QLabel[setupSourceTitle="true"] {{
        color: {color_text_primary};
        font-size: {FONT_SIZE_SECTION_TITLE}px;
        font-weight: 700;
    }}
    QLabel[setupMetricLabel="true"] {{
        color: {color_text_secondary};
        font-size: {FONT_SIZE_META}px;
    }}
    QLabel[setupMetricValue="true"] {{
        color: {color_text_primary};
        font-weight: 600;
    }}
    QTableWidget#assets_table,
    QTableWidget#fixation_cross_data_table {{
        border: 1px solid {theme.control_border};
        border-radius: {CARD_CORNER_RADIUS}px;
        background-color: {color_surface_elevated};
        gridline-color: {color_border_soft};
        selection-background-color: {theme.surface_alt};
        selection-color: {theme.text_primary};
        outline: none;
    }}
    QTableWidget#assets_table:focus,
    QTableWidget#fixation_cross_data_table:focus {{
        border-color: {theme.focus_ring};
    }}
    QTableWidget#assets_table QHeaderView::section,
    QTableWidget#fixation_cross_data_table QHeaderView::section {{
        background-color: {color_surface_alt};
        border: none;
        border-right: 1px solid {color_border_soft};
        border-bottom: 1px solid {color_border_soft};
        padding: 6px 8px;
        color: {color_text_secondary};
        font-weight: 700;
    }}
    QTableWidget#assets_table::item,
    QTableWidget#fixation_cross_data_table::item {{
        padding: 4px 8px;
    }}
    QTableWidget#assets_table::item:hover,
    QTableWidget#fixation_cross_data_table::item:hover {{
        background-color: {color_surface_alt};
    }}
    QTableWidget#assets_table::item:selected,
    QTableWidget#fixation_cross_data_table::item:selected {{
        background-color: {color_primary};
        color: {theme.selected_text};
    }}
    QPlainTextEdit#assets_status_text,
    QPlainTextEdit#session_summary_text {{
        border: 1px solid {color_border_soft};
        border-radius: {CARD_CORNER_RADIUS}px;
        background-color: {color_surface_elevated};
        color: {color_text_primary};
    }}
    QPlainTextEdit#assets_status_text:focus,
    QPlainTextEdit#session_summary_text:focus {{
        border-color: {theme.focus_ring};
    }}
    """ + _text_role_stylesheet(theme) + _inline_status_stylesheet(theme)


def apply_studio_theme(widget: QWidget) -> None:
    _apply_palette_stylesheet(widget, studio_theme_stylesheet)


def launch_surface_frame_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)

    return f"""
    QWidget[launchSurfaceRoot="true"] {{
        background-color: {theme.page_background};
    }}
    QFrame[launchSurfaceFrame="true"] {{
        border: 1px solid {theme.border_soft};
        border-radius: 16px;
        background-color: {theme.surface};
    }}
    """


def home_page_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)
    return (
        launch_surface_frame_stylesheet(theme)
        + _text_role_stylesheet(theme)
        + _inline_status_stylesheet(theme)
        + f"""
    QWidget#home_page {{
        color: {theme.text_primary};
        font-size: 13px;
    }}
    QWidget#sophia_mode_ticker {{
        background-color: transparent;
    }}
    QLabel[homeValueRole="secondary"] {{
        color: {theme.text_secondary};
        font-size: 13px;
    }}
    QPushButton#home_create_project_button,
    QPushButton#home_import_project_button,
    QPushButton#home_open_project_button,
    QPushButton#home_edit_setup_button {{
        font-size: 14px;
        padding: 7px 12px;
    }}
    QFrame#home_metrics_panel {{
        border-top: 1px solid {theme.border_soft};
        border-bottom: 1px solid {theme.border_soft};
        background-color: transparent;
    }}
    QFrame#home_metric_cell {{
        background-color: transparent;
    }}
    QLabel#home_metric_label {{
        color: {theme.text_muted};
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel[homeValueRole="primary"] {{
        color: {theme.text_primary};
        font-size: {FONT_SIZE_SECTION_TITLE}px;
        font-weight: 700;
    }}
    QLabel#home_recording_summary {{
        color: {theme.text_primary};
        font-size: 14px;
        font-weight: 600;
    }}
    QPushButton#home_launch_experiment_button {{
        font-size: 18px;
        min-height: 50px;
        padding: 10px 24px;
    }}
    QPushButton[launchActionRole="primary"],
    QPushButton[homeActionRole="primary"] {{
        font-weight: 700;
    }}
    """
    )


def apply_home_page_theme(widget: QWidget) -> None:
    widget.setStyleSheet(home_page_stylesheet(widget.palette()))


def fixation_settings_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)
    return f"""
    QFrame#fixation_feasibility_card {{
        border: none;
        border-left: 3px solid {theme.primary};
        border-radius: 3px;
        background-color: {theme.surface_elevated};
    }}
    QFrame[fixationSettingsSection="true"],
    QFrame[fixationPreviewPanel="true"] {{
        border: 1px solid {theme.border_soft};
        border-radius: 5px;
        background-color: {theme.surface_elevated};
    }}
    QLabel#fixation_feasibility_label {{
        color: {theme.text_primary};
        font-weight: 600;
    }}
    QLabel[fixationSettingsSectionTitle="true"],
    QFrame[fixationPreviewPanel="true"] QLabel[sectionCardRole="title"] {{
        color: {theme.text_primary};
        font-weight: 700;
    }}
    QFrame[fixationSettingsSection="true"] QLabel:disabled {{
        color: {theme.disabled_text};
    }}
    """


def apply_fixation_settings_theme(widget: QWidget) -> None:
    _apply_palette_stylesheet(widget, fixation_settings_stylesheet)


def non_home_shell_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)
    return _text_role_stylesheet(theme) + f"""
    QFrame#non_home_shell_footer_strip {{
        border: 1px solid {theme.border_soft};
        border-radius: {CARD_CORNER_RADIUS}px;
        background-color: {theme.surface};
    }}
    QLabel#non_home_shell_footer_label {{
        color: {theme.text_secondary};
    }}
    """


def apply_non_home_shell_theme(widget: QWidget) -> None:
    _apply_palette_stylesheet(widget, non_home_shell_stylesheet)


def image_resizer_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)
    return (
        launch_surface_frame_stylesheet(theme)
        + f"""
    QWidget[imageTool="true"] QPushButton[compactAction="standard"] {{
        min-height: 24px;
        max-height: 24px;
        padding: 5px 12px;
    }}
    QWidget[imageTool="true"] QScrollArea#page_container_scroll_area,
    QWidget[imageTool="true"] QScrollArea#page_container_scroll_area
    QWidget#qt_scrollarea_viewport,
    QWidget[imageTool="true"] QWidget#page_container_scroll_content,
    QWidget[imageTool="true"] QFrame#page_container_content_frame,
    QWidget[imageTool="true"] QFrame#non_home_shell_content_frame {{
        border: none;
        background-color: transparent;
    }}
    QWidget#image_resizer_workbench,
    QWidget#image_resizer_controls_panel,
    QWidget#image_resizer_results_panel {{
        background-color: transparent;
    }}
    QLabel[imageToolHeading="true"],
    QLabel#image_resizer_controls_heading,
    QLabel#image_resizer_results_heading {{
        font-size: {FONT_SIZE_SECTION_TITLE}px;
        font-weight: 700;
        color: {theme.text_primary};
    }}
    QLabel[imageResizerFieldLabel="true"] {{
        color: {theme.text_primary};
        font-weight: 600;
    }}
    QFrame[imageToolDivider="true"], QFrame#image_resizer_column_separator {{
        border: none;
        background-color: {theme.border_soft};
        min-width: 1px;
        max-width: 1px;
    }}
    """
    )


def apply_image_resizer_theme(widget: QWidget) -> None:
    _apply_palette_stylesheet(widget, image_resizer_stylesheet)


def section_card_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)
    return f"""
    QFrame[sectionCard="true"] {{
        border: 1px solid {theme.border};
        border-radius: {CARD_CORNER_RADIUS}px;
        background-color: {theme.surface};
    }}
    QWidget#setup_wizard_page QFrame[sectionCard="true"] {{
        background-color: {theme.surface}; border: 1px solid {theme.border_soft};
        border-radius: 5px;
    }}
    QFrame[sectionCard="false"] {{
        border: none;
        background-color: transparent;
    }}
    QFrame[reviewSummarySection="true"] {{
        border: none;
        border-top: 1px solid {theme.border_soft};
        background-color: transparent;
    }}
    QFrame[reviewChecklistRow="true"] {{
        border: none;
        background-color: transparent;
    }}
    QLabel[sectionCardRole="title"] {{
        font-size: {FONT_SIZE_SECTION_TITLE}px;
        font-weight: 700;
        color: {theme.text_primary};
    }}
    QLabel[sectionCardRole="subtitle"] {{
        color: {theme.text_secondary};
    }}
    QLabel[reviewCheckIcon="true"] {{
        border: 1px solid {theme.success_border};
        border-radius: 10px;
        background-color: {theme.success_bg};
        color: {theme.success_text};
        font-size: {FONT_SIZE_META}px;
        font-weight: 700;
        min-width: 20px;
        max-width: 20px;
        min-height: 20px;
        max-height: 20px;
    }}
    QLabel#section_card_tooltip_badge {{
        border: 1px solid {theme.border_soft};
        border-radius: 8px;
        background-color: {theme.surface_alt};
        color: {theme.text_primary};
        font-size: {FONT_SIZE_META}px;
        font-weight: 700;
    }}
    """


def apply_section_card_theme(widget: QWidget) -> None:
    _apply_palette_stylesheet(widget, section_card_stylesheet)


def setup_wizard_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    from fpvs_studio.gui.demographics_styles import demographics_styles
    from fpvs_studio.gui.workspace_styles import condition_styles, workspace_styles

    theme = _resolved_theme(theme)
    return (
        section_card_stylesheet(theme)
        + _text_role_stylesheet(theme)
        + launch_surface_frame_stylesheet(theme)
        + f"""
    QWidget#setup_wizard_page QScrollArea#page_container_scroll_area,
    QWidget#setup_wizard_page QWidget#page_container_scroll_content,
    QWidget#setup_wizard_page QFrame#page_container_content_frame,
    QWidget#setup_wizard_page QFrame#non_home_shell_content_frame {{
        border: none;
        background: transparent;
    }}
    QWidget#setup_wizard_page {{
        color: {theme.text_primary};
        font-size: {FONT_SIZE_BODY}px;
    }}
    QWidget#setup_wizard_page QPushButton[formFieldAction="true"],
    QTableWidget#condition_frequency_table QPushButton {{
        border-radius: {_FORM_CONTROL_CORNER_RADIUS}px;
    }}
    QPushButton#setup_wizard_condition_presentation_button,
    QPushButton#setup_wizard_condition_task_button,
    QPushButton#image_size_full_screen_preview_button,
    QPushButton#configure_project_presentation_button {{
        min-height: 24px;
        max-height: 24px;
        padding-top: 3px;
        padding-bottom: 3px;
    }}
    """ + workspace_styles(theme) + condition_styles(theme) + demographics_styles(theme)
        + _event_marker_styles(theme)
    )


def apply_setup_wizard_theme(widget: QWidget) -> None:
    stylesheet = setup_wizard_stylesheet(widget.palette())
    # Parenting/palette events can repeat during construction. Reapplying identical
    # rules repolishes every child even though the effective theme has not changed.
    if widget.styleSheet() != stylesheet:
        widget.setStyleSheet(stylesheet)


def apply_timing_assessment_style(label: QLabel, color: str) -> None:
    """Use the timing report's assessment color in the photodiode guide."""
    label.setStyleSheet(
        f"background-color:{color};color:white; padding:8px 12px; border-radius:5px;"
    )


def welcome_window_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)
    return (
        launch_surface_frame_stylesheet(theme)
        + _text_role_stylesheet(theme)
        + f"""
    QLabel#welcome_headline_label {{
        color: {theme.primary};
        background: transparent;
        padding: 4px;
    }}
    QWidget#welcome_hero_container {{
        background: transparent;
    }}
    QPushButton {{
        border: 1px solid {theme.control_border};
        border-radius: 10px;
        padding: 12px 10px;
        background-color: {theme.surface_elevated};
        color: {theme.text_primary};
        font-size: 16px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background-color: {theme.surface_alt};
    }}
    QPushButton:pressed {{
        background-color: {theme.surface};
    }}
    QPushButton[welcomeRole="primary"] {{
        border-color: {theme.primary_border};
        background-color: {theme.primary};
        color: {theme.selected_text};
        font-weight: 600;
    }}
    QWidget#welcome_action_container[compactActions="true"] QPushButton {{
        padding: 6px 10px;
    }}
    QPushButton#welcome_diagnostics_button {{
        padding: 4px 18px 4px 10px;
    }}
    QPushButton[welcomeRole="primary"]:hover {{
        background-color: {theme.primary_hover};
    }}
    QPushButton[welcomeRole="primary"]:pressed {{
        background-color: {theme.primary_pressed};
    }}
    QPushButton:focus {{
        border: 2px solid {theme.focus_ring};
    }}
    QPushButton[welcomeRole="primary"]:focus {{
        border-color: {theme.selected_text};
    }}
    QPushButton:disabled, QPushButton[welcomeRole="primary"]:disabled {{
        border-color: {theme.border_soft};
        background-color: {theme.surface_alt};
        color: {theme.disabled_text};
    }}
    """
    )


def apply_welcome_window_theme(widget: QWidget) -> None:
    widget.setStyleSheet(welcome_window_stylesheet(widget.palette()))


def image_size_preview_dialog_stylesheet() -> str:
    return (
        "QDialog#image_size_preview_dialog { background: #101010; }"
        "QLabel#image_size_preview_value_label { color: #f8fafc; }"
        "QWidget#image_size_preview_control_panel { background: #f8fafc; border-radius: 8px; }"
    )


def apply_image_size_preview_dialog_theme(widget: QWidget) -> None:
    widget.setStyleSheet(image_size_preview_dialog_stylesheet())


def error_text_stylesheet(theme: StudioTheme | QPalette | None = None) -> str:
    theme = _resolved_theme(theme)
    return f"""
    QLabel[errorText="true"] {{
        color: {theme.error_text};
    }}
    """


def apply_error_text_style(label: QLabel) -> None:
    _apply_palette_stylesheet(label, error_text_stylesheet)
