"""Resolve the same source crop and pixel grid for Review, budgeting and playback."""

from __future__ import annotations

from dataclasses import dataclass

from fpvs_studio.core.display_geometry import visual_angle_width_px
from fpvs_studio.core.enums import ImageGeometryMode
from fpvs_studio.core.models import DisplaySettings, ImageGeometrySettings
from fpvs_studio.core.run_spec import DisplayRunSpec, ImageGeometrySpec


@dataclass(frozen=True)
class ImageLayout:
    size: tuple[int, int]
    crop: tuple[int, int, int, int] | None = None

    def effective_source(self, source: tuple[int, int]) -> tuple[int, int]:
        if self.crop is None:
            return source
        x, y, right, bottom = self.crop
        return right - x, bottom - y


def image_layout(
    display: DisplaySettings | DisplayRunSpec,
    geometry: ImageGeometrySettings | ImageGeometrySpec | None,
    source: tuple[int, int],
    screen_width_px: int,
) -> ImageLayout:
    """Round calibrated dimensions once, preserving authored fit and centering."""
    def pixels(angle: float) -> int:
        return visual_angle_width_px(
            degrees=angle, viewing_distance_cm=display.viewing_distance_cm,
            screen_width_cm=display.screen_width_cm, screen_width_px=screen_width_px,
        )

    w, h = source
    if geometry is None:
        width = pixels(display.stimulus_width_degrees)
        return ImageLayout((width, max(1, round(width * (h / w)))))
    if geometry.mode == ImageGeometryMode.NATURAL_ASPECT:
        if geometry.width_degrees is not None:
            width = pixels(geometry.width_degrees)
            return ImageLayout((width, max(1, round(width * h / w))))
        if geometry.height_degrees is None:
            raise ValueError("Natural Aspect geometry requires width or height.")
        height = pixels(geometry.height_degrees)
        return ImageLayout((max(1, round(height * w / h)), height))

    if geometry.width_degrees is None or geometry.height_degrees is None:
        raise ValueError(f"{geometry.mode.value} image geometry requires width and height.")
    width, height = pixels(geometry.width_degrees), pixels(geometry.height_degrees)
    if geometry.mode == ImageGeometryMode.CONTAIN:
        scale = min(width / w, height / h)
        return ImageLayout((max(1, round(w * scale)), max(1, round(h * scale))))
    if geometry.mode == ImageGeometryMode.EXACT_BOX:
        return ImageLayout((width, height))
    if geometry.mode == ImageGeometryMode.COVER:
        return ImageLayout((width, height), cover_box(source, (width, height)))
    raise ValueError(f"Unsupported image geometry mode '{geometry.mode.value}'.")


def cover_box(
    source: tuple[int, int], target: tuple[int, int],
) -> tuple[int, int, int, int]:
    """Central source-pixel crop, including the legacy rounding convention."""
    w, h = source
    ratio = target[0] / target[1]
    if w / h > ratio:
        crop_width = max(1, round(h * ratio))
        left = (w - crop_width) // 2
        return left, 0, left + crop_width, h
    crop_height = max(1, round(w / ratio))
    top = (h - crop_height) // 2
    return 0, top, w, top + crop_height
