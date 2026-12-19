"""Resolve the same source crop and pixel grid for Review, budgeting and playback."""

from __future__ import annotations

from dataclasses import dataclass
from math import exp, hypot

from fpvs_studio.core.display_geometry import visual_angle_width_px
from fpvs_studio.core.enums import ImageGeometryMode
from fpvs_studio.core.models import (
    ConditionPresentationSettings,
    DisplaySettings,
    ImageAperture,
    ImageGeometrySettings,
    ProjectSettings,
    SoftEdgeAperture,
    StimulusSet,
)
from fpvs_studio.core.presentation import PresentationRole, resolve_role_presentation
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


def aperture_radii(value: ImageAperture, size: tuple[int, int]) -> tuple[float, float]:
    """Return the full-contrast radius and Gaussian sigma in final-grid pixels."""
    scale = min(size) / 100.0
    inner = value.inner_radius_percent * scale if isinstance(value, SoftEdgeAperture) else 0.0
    return inner, value.sigma_percent * scale


def aperture_peak_alpha(value: ImageAperture, size: tuple[int, int]) -> int:
    """Evaluate the closest sample without allocating pixels or reading assets."""
    w, h = size
    # An even axis puts the image center halfway between the two closest pixels.
    distance = hypot(0.5 if w % 2 == 0 else 0, 0.5 if h % 2 == 0 else 0)
    inner, sigma = aperture_radii(value, size)
    return round(255 * exp(-0.5 * (max(0.0, distance - inner) / sigma) ** 2))


def aperture_grid_issue(
    settings: ProjectSettings,
    presentation: ConditionPresentationSettings,
    base: StimulusSet | None,
    oddball: StimulusSet | None,
    *,
    screen_width_px: int | None = None,
) -> str | None:
    """Check known role grids. An unresolved display must wait for actual preload."""
    display = settings.display
    value = presentation.aperture
    if value is None or (display.use_current_screen_resolution and screen_width_px is None):
        return None
    roles: tuple[tuple[PresentationRole, StimulusSet | None], ...] = (
        ("base", base), ("oddball", oddball),
    )
    for role, source in roles:
        if source is None or source.resolution is None:
            continue
        resolved = resolve_role_presentation(settings.presentation, presentation, role)
        size = image_layout(
            display, resolved.image_geometry, source.resolution.as_tuple(),
            screen_width_px or display.screen_width_px,
        ).size
        if aperture_peak_alpha(value, size) == 0:
            return (
                f"The aperture hides the entire {role} image at {size[0]} × {size[1]} px. "
                "Widen the aperture or increase the image size."
            )
    return None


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
