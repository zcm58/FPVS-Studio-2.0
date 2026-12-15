"""Paint participant task drafts in the authoring preview."""

from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFontDatabase,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QWidget,
)

from fpvs_studio.assets import bundled_task_font_path
from fpvs_studio.core.participant_design import ParticipantStyle
from fpvs_studio.gui.condition_task_drafts import (
    TaskOptionDraft,
    TaskStepDraft,
    format_keys,
)
from fpvs_studio.gui.preview_cache import PreviewPixmapCache

if TYPE_CHECKING:
    from fpvs_studio.gui.designer_board import DesignerBoard
    from fpvs_studio.gui.designer_media import PictureCache

_REGISTERED_QT_TASK_FONTS: set[str] = set()


def _register_qt_task_font(font_family: str) -> None:
    """Make a packaged task font available to the authoring preview."""

    font_path = bundled_task_font_path(font_family)
    if font_path is None or font_family in _REGISTERED_QT_TASK_FONTS:
        return
    if font_path.is_file() and QFontDatabase.addApplicationFont(str(font_path)) >= 0:
        _REGISTERED_QT_TASK_FONTS.add(font_family)


class TaskParticipantPreview(QWidget):
    """Small non-runtime rendering of the selected participant task step."""

    def __init__(self, project_root: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("condition_task_participant_preview")
        self._project_root = Path(project_root)
        self._step: TaskStepDraft | None = None
        self._image_cache = PreviewPixmapCache()
        self._active_option_image_paths: dict[int, Path] = {}
        self._source_option_pixmaps: dict[int, QPixmap] = {}
        self._scaled_option_pixmaps: dict[int, QPixmap] = {}
        self._scaled_option_keys: dict[int, tuple[int, int, int]] = {}
        self.setMinimumSize(250, 260)
        self.board: DesignerBoard | None = None
        self._last_page: tuple[str, str] | None = None
        self.project_style: ParticipantStyle | None = None
        self._designed_images: PictureCache = {}
        self._page = "step"
        self._error = ""
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.setInterval(90)
        self._refresh.timeout.connect(self._render_design)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(300, 400)

    def set_step(self, step: TaskStepDraft | None, *, page: str | None = None) -> None:
        self._step = copy.deepcopy(step)
        self._page = page or "step"
        self._error = ""
        self._refresh.stop()
        if step is not None and (self.project_style or self._page in step.screen_designs):
            if self.board is not None and self._last_page != (step.step_id, self._page):
                self.board.hide()
            self._last_page = (step.step_id, self._page)
            self._refresh.start()
            self.update()
            return
        if self.board is not None:
            self.board.hide()
            self.board.pictures.clear()
        self._designed_images.clear()
        self._last_page = None
        if step is not None:
            _register_qt_task_font(step.font_family)
        self._reload_preview_images()
        self.update()

    def _render_design(self) -> None:
        """Render only the authored page. Coalesce control changes while the draft settles."""
        step = self._step
        if step is None or (not self.project_style and self._page not in step.screen_designs):
            return
        try:
            from fpvs_studio.gui.designer_board import DesignerBoard
            from fpvs_studio.gui.designer_layout import default_design, layout, load_pictures

            if self.board is None:
                self.board = DesignerBoard(self)
                self.board.canvas.hide()
                self.board.setGeometry(self.rect())
            if step.kind == "questionnaire":
                step = replace(step, questions=[
                    q for q in step.questions if q.question_id == self._page
                ])
            design = default_design(step, step.screen_designs.get(self._page), self.project_style)
            elements = layout(step, self._page, design)
            self.board.pictures.clear()
            self.board.pictures.update(
                load_pictures(self._project_root, step, cache=self._designed_images)
            )
            self.board.show_page(design, elements, None)
            self.board.show()
        except (ImportError, RuntimeError, OSError, ValueError) as error:
            if self.board is not None:
                self.board.hide()
            self._error = str(error)
            self.update()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self.board is not None:
            self.board.setGeometry(self.rect())
        self._rescale_preview_images()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._step is not None and (
            self.project_style or self._page in self._step.screen_designs
        ):
            painter.fillRect(self.rect(), self.palette().window())
            painter.setPen(self.palette().windowText().color())
            if self._error:
                painter.drawText(
                    self.rect().adjusted(8, 0, -8, 0),
                    Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self._error,
                )
            return
        painter.fillRect(self.rect(), QColor("#111111"))
        painter.setPen(QColor("#f4f4f4"))
        step = self._step
        if step is None:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Select a task step")
            return
        font = painter.font()
        font.setFamily(step.font_family)
        painter.setFont(font)

        title_rect = QRectF(16, 12, self.width() - 32, 34)
        painter.drawText(
            title_rect, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, step.title
        )
        prompt_rect = QRectF(18, 48, self.width() - 36, 64)
        painter.drawText(
            prompt_rect,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            step.prompt,
        )
        content_rect = QRectF(16, 116, self.width() - 32, self.height() - 150)
        if step.kind in {"study", "choice_grid"} or (step.kind == "instruction" and step.options):
            self._paint_options(painter, content_rect, step)
        elif step.kind == "questionnaire":
            self._paint_questions(painter, content_rect, step)
        elif step.kind == "raw_key":
            keys = format_keys(step.advance_keys) or "No keys configured"
            painter.drawText(
                content_rect,
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                f"Accepted keys\n{keys}",
            )
        elif step.kind == "timed_feedback":
            painter.drawText(
                content_rect,
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                f"{step.prompt}\n\nVisible for {(step.duration_seconds or 0):g} s",
            )
        else:
            accepted_keys = list(step.advance_keys)
            if step.continue_key and step.continue_key not in accepted_keys:
                accepted_keys.insert(0, step.continue_key)
            painter.drawText(
                content_rect,
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                "Press " + (format_keys(accepted_keys) or "a configured key"),
            )

        painter.setPen(QColor("#a8a8a8"))
        painter.drawText(
            QRectF(10, self.height() - 28, self.width() - 20, 20),
            Qt.AlignmentFlag.AlignCenter,
            "Preview only · fullscreen at runtime",
        )

    def _paint_options(
        self,
        painter: QPainter,
        bounds: QRectF,
        step: TaskStepDraft,
    ) -> None:
        if not step.options:
            painter.drawText(bounds, Qt.AlignmentFlag.AlignCenter, "Add display items")
            return
        if not self._preview_images_are_current():
            self._reload_preview_images()
        for index, (option, rect) in enumerate(
            zip(step.options, self._option_rects(bounds, step), strict=True)
        ):
            if (not option.image_path and not option.source_path and option.shape is None
                    and (step.kind == "instruction" or option.text_alignment != "center")):
                self._paint_text_item(painter, rect, option)
                continue
            self._paint_option(
                painter,
                rect,
                option,
                self._scaled_option_pixmaps.get(index),
            )

    @staticmethod
    def _paint_text_item(painter: QPainter, rect: QRectF, option: TaskOptionDraft) -> None:
        """Align wrapped lines inside a text rectangle whose anchor remains its center."""
        painter.save()
        font = painter.font()
        font.setPixelSize(max(1, round(rect.height())))
        painter.setFont(font)
        color = option.color_rgb or (1.0, 1.0, 1.0)
        painter.setPen(QColor.fromRgbF(*((value + 1.0) / 2.0 for value in color)))
        alignment = {"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
                     "right": Qt.AlignmentFlag.AlignRight}[option.text_alignment]
        flags = alignment | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap
        text_bounds = painter.boundingRect(
            QRectF(0, 0, rect.width(), 10000), flags, option.label,
        )
        draw_bounds = QRectF(rect.x(), rect.center().y() - text_bounds.height() / 2,
                             rect.width(), text_bounds.height())
        painter.drawText(draw_bounds, flags, option.label)
        painter.restore()

    def _paint_option(
        self,
        painter: QPainter,
        rect: QRectF,
        option: TaskOptionDraft,
        pixmap: QPixmap | None,
    ) -> None:
        if option.shape == "circle":
            fill = option.color_rgb or (1.0, 1.0, 1.0)
            painter.save()
            painter.setBrush(QColor.fromRgbF(*((value + 1.0) / 2.0 for value in fill)))
            if option.line_color_rgb is None:
                painter.setPen(Qt.PenStyle.NoPen)
            else:
                outline = QColor.fromRgbF(
                    *((value + 1.0) / 2.0 for value in option.line_color_rgb)
                )
                painter.setPen(QPen(outline, option.line_width_px))
            painter.drawEllipse(rect)
            painter.restore()
            return
        pen_color = "#f4f4f4" if option.selectable else "#707070"
        painter.setPen(QPen(QColor(pen_color), 1.0))
        painter.drawRect(rect)
        if pixmap is not None and not pixmap.isNull():
            target_x = rect.center().x() - pixmap.width() / 2
            painter.drawPixmap(int(target_x), int(rect.y() + 3), pixmap)
        painter.drawText(
            QRectF(rect.x() + 3, rect.bottom() - 22, rect.width() - 6, 20),
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            option.label or option.option_id,
        )

    @staticmethod
    def _option_rects(bounds: QRectF, step: TaskStepDraft) -> list[QRectF]:
        if step.layout_mode == "exact":
            rects: list[QRectF] = []
            for option in step.options:
                scale = (
                    bounds.height()
                    if option.unit == "window_height_fraction"
                    else min(bounds.width() / 22.0, bounds.height() / 13.0)
                )
                default_size = 0.2 if option.unit == "window_height_fraction" else 3.0
                width = max(12.0, (option.width_degrees or default_size) * scale)
                height = max(12.0, (option.height_degrees or default_size) * scale)
                center_x = bounds.center().x() + option.x_degrees * scale
                center_y = bounds.center().y() - option.y_degrees * scale
                rects.append(
                    QRectF(center_x - width / 2, center_y - height / 2, width, height)
                )
            return rects

        columns = max(1, min(step.columns or len(step.options), len(step.options)))
        rows = (len(step.options) + columns - 1) // columns
        cell_width = bounds.width() / columns
        cell_height = bounds.height() / max(1, rows)
        return [
            QRectF(
                bounds.x() + column * cell_width + 4,
                bounds.y() + row * cell_height + 4,
                cell_width - 8,
                cell_height - 8,
            )
            for row, column in (divmod(index, columns) for index in range(len(step.options)))
        ]

    def _reload_preview_images(self) -> None:
        active_image_paths: dict[int, Path] = {}
        source_pixmaps: dict[int, QPixmap] = {}
        if self._step is not None:
            for index, option in enumerate(self._step.options):
                image_path = self._preview_image_path(option)
                if image_path is None:
                    continue
                active_image_paths[index] = image_path
                pixmap = self._image_cache.load(image_path)
                if not pixmap.isNull():
                    source_pixmaps[index] = pixmap
        self._image_cache.retain(active_image_paths.values())
        self._active_option_image_paths = active_image_paths
        self._source_option_pixmaps = source_pixmaps
        self._rescale_preview_images()

    def _preview_images_are_current(self) -> bool:
        current_paths: dict[int, Path] = {}
        if self._step is not None:
            current_paths = {
                index: image_path
                for index, option in enumerate(self._step.options)
                if (image_path := self._preview_image_path(option)) is not None
            }
        return current_paths == self._active_option_image_paths and all(
            self._image_cache.is_current(path) for path in current_paths.values()
        )

    def _rescale_preview_images(self) -> None:
        step = self._step
        if step is None or not step.options:
            self._scaled_option_pixmaps = {}
            self._scaled_option_keys = {}
            return
        bounds = QRectF(16, 116, self.width() - 32, self.height() - 150)
        scaled_pixmaps: dict[int, QPixmap] = {}
        scaled_keys: dict[int, tuple[int, int, int]] = {}
        for index, rect in enumerate(self._option_rects(bounds, step)):
            source = self._source_option_pixmaps.get(index)
            if source is None:
                continue
            width = max(1, int(rect.width() - 6))
            height = max(1, int(rect.height() - 24))
            key = (source.cacheKey(), width, height)
            scaled = self._scaled_option_pixmaps.get(index)
            if scaled is None or self._scaled_option_keys.get(index) != key:
                scaled = source.scaled(
                    width,
                    height,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            scaled_pixmaps[index] = scaled
            scaled_keys[index] = key
        self._scaled_option_pixmaps = scaled_pixmaps
        self._scaled_option_keys = scaled_keys

    def _preview_image_path(self, option: TaskOptionDraft) -> Path | None:
        if option.source_path is not None and option.source_path.is_file():
            return option.source_path
        if not option.image_path:
            return None
        candidate = self._project_root / Path(option.image_path)
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(self._project_root.resolve(strict=True))
        except (OSError, RuntimeError, ValueError):
            return None
        return resolved if resolved.is_file() else None

    @staticmethod
    def _paint_questions(
        painter: QPainter,
        bounds: QRectF,
        step: TaskStepDraft,
    ) -> None:
        if not step.questions:
            painter.drawText(bounds, Qt.AlignmentFlag.AlignCenter, "Add questionnaire items")
            return
        y = bounds.y()
        row_height = max(54.0, min(84.0, bounds.height() / len(step.questions)))
        for question in step.questions[:5]:
            marker = "*" if question.required else ""
            text = f"{question.prompt}{marker}\n{question.kind.replace('_', ' ').title()}"
            rect = QRectF(bounds.x(), y, bounds.width(), row_height - 6)
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignLeft
                | Qt.AlignmentFlag.AlignVCenter
                | Qt.TextFlag.TextWordWrap,
                text,
            )
            y += row_height
