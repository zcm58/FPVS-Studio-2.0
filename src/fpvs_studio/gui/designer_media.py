"""Resolve designer-only task pictures and rasterize native shapes without writing files."""

from __future__ import annotations

from hashlib import sha256
from math import cos, sin, tau
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen

from fpvs_studio.core.paths import ProjectPathResolver, validate_project_relative_path
from fpvs_studio.gui.condition_task_drafts import (
    TASK_IMAGE_SUFFIXES,
    TaskOptionDraft,
    TaskQuestionDraft,
    TaskStepDraft,
)


def task_pages(step: TaskStepDraft) -> dict[str, TaskQuestionDraft | None]:
    """Keep the same page and option identities for picture lookup and layout."""
    if step.kind != "questionnaire":
        return {"step": None}
    groups: dict[str, TaskQuestionDraft | None] = {}
    for question in step.questions:
        key = question.question_id
        if not key.strip() or key in groups:
            raise ValueError("Give every question a unique ID before opening the designer.")
        groups[key] = question
    if not groups:
        raise ValueError("Add a question before opening the designer.")
    return groups


def picture_key(page: str, option: TaskOptionDraft) -> str | None:
    if option.shape is None and option.source_path is None and option.image_path is None:
        return None
    # Two questions may both have an option-1 but use different images.
    prefix = "circle-" if option.shape == "circle" else "picture-"
    return prefix + sha256(f"{page}\0{option.option_id}".encode()).hexdigest()


def task_color(rgb: tuple[float, float, float]) -> QColor:
    if any(not -1 <= value <= 1 for value in rgb):
        raise ValueError("Task color channels must be between -1 and 1.")
    return QColor.fromRgbF(*((value + 1) / 2 for value in rgb))


def _circle(option: TaskOptionDraft) -> QImage:
    """Use a transparent raster with a top vertex for authored regular polygons."""
    width, height = option.width_degrees or 1.0, option.height_degrees or 1.0
    scale = 384 / max(width, height)
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(task_color(option.color_rgb or (1, 1, 1)))
        stroke = 0.0
        if option.line_color_rgb is None or option.line_width_px == 0:
            painter.setPen(Qt.PenStyle.NoPen)
        else:
            stroke = min(option.line_width_px, min(w, h) / 2)
            painter.setPen(QPen(task_color(option.line_color_rgb), stroke))
        rect = QRectF(stroke / 2, stroke / 2, w - stroke, h - stroke)
        edges = option.circle_edges
        # Above this count, even the longest chord differs from a true ellipse
        # by less than 0.001 pixel at this resolution.
        if edges is None or edges > 1024:
            painter.drawEllipse(rect)
        elif edges < 3:
            raise ValueError("A shape must have at least three edges.")
        else:
            painter.drawPolygon([
                QPointF(w / 2 + rect.width() * sin(i * tau / edges) / 2,
                        h / 2 - rect.height() * cos(i * tau / edges) / 2)
                for i in range(edges)
            ])
    finally:
        painter.end()
    return image


PictureCache = dict[tuple[Path, int, int, int], QImage]


def _load_picture(
    paths: ProjectPathResolver, option: TaskOptionDraft,
    previous: PictureCache | None, current: PictureCache,
) -> QImage:
    if option.shape == "circle":
        return _circle(option)
    # A pending selection is a local file explicitly picked by the author.
    # A saved reference must stay under its task folder, even through links.
    try:
        if option.source_path is not None:
            source = option.source_path.resolve(strict=True)
        else:
            relative = validate_project_relative_path(option.image_path or "")
            parts = PurePosixPath(relative).parts
            if len(parts) < 4 or parts[:2] != ("stimuli", "task-assets"):
                raise ValueError("Choose a file in the project's task media folder.")
            source = paths.resolve(relative)
            if PurePosixPath(paths.relative_posix(source)).parts[:3] != parts[:3]:
                raise ValueError("A linked task picture leaves its task folder.")
        if not source.is_file() or source.suffix.lower() not in TASK_IMAGE_SUFFIXES:
            raise ValueError("Choose an existing PNG or JPEG file.")
        # Validate the current path first, even when reusing a previous decode.
        if previous is not None:
            info = source.stat()
            stamp = (source, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
            if stamp in previous:
                current[stamp] = previous[stamp]
                return current[stamp]
        reader = QImageReader(str(source), b"png" if source.suffix.lower() == ".png" else b"jpeg")
        reader.setAutoDetectImageFormat(False)
        image = reader.read()
        if image.isNull():
            raise ValueError(f"Cannot decode {source.name!r}.")
        if previous is not None:
            current[stamp] = image
        return image
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError(f"Task picture {option.option_id!r}: {exc}") from exc


def load_pictures(
    project_root: Path, step: TaskStepDraft, *, cache: PictureCache | None = None,
) -> dict[str, QImage]:
    """Read only assets used by this draft, with distinct keys across question pages."""
    paths = ProjectPathResolver(project_root)
    pictures: dict[str, QImage] = {}
    current: PictureCache = {}
    for page, question in task_pages(step).items():
        for option in question.options if question else step.options:
            key = picture_key(page, option)
            if key is not None:
                if key in pictures:
                    raise ValueError(f"Duplicate picture option ID {option.option_id!r}.")
                pictures[key] = _load_picture(paths, option, cache, current)
    if cache is not None:
        cache.clear()
        cache.update(current)
    return pictures
