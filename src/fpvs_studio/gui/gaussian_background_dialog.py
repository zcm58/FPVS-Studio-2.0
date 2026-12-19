"""Image effect labels and read-only previews for saved Gaussian fields."""

from __future__ import annotations

from PySide6.QtGui import QColor, QImage, QPixmap

from fpvs_studio.core.gaussian_background import gray_schedule
from fpvs_studio.core.models import (
    GaussianBackground,
    GaussianGradient,
    GaussianGray,
    GaussianNoise,
    ImageAperture,
    SoftEdgeAperture,
)
from fpvs_studio.preprocessing.gaussian_background import background_image

_NAMES = {
    "inherit": "Display color",
    "noise": "Gaussian noise",
    "gradient": "Gaussian gradient",
    "varying_gray": "Varying gray",
}


def background_name(value: GaussianBackground | None) -> str:
    return _NAMES[value.kind if value else "inherit"]


def background_summary(value: GaussianBackground) -> str:
    name = background_name(value)
    if isinstance(value, GaussianGradient):
        return f"{name} · σ {value.sigma_percent}% of the short side"
    detail = f"{value.grain_px} px grain" if isinstance(value, GaussianNoise) else "per image"
    return (
        f"{name} · {detail} · mean {value.mean} · SD {value.standard_deviation} · seed {value.seed}"
    )


def aperture_name(value: ImageAperture | None) -> str:
    if value is None:
        return "None"
    return "Soft edge" if isinstance(value, SoftEdgeAperture) else "Gaussian"


def aperture_summary(value: ImageAperture) -> str:
    radius = (
        f"radius {value.inner_radius_percent}% · " if isinstance(value, SoftEdgeAperture) else ""
    )
    return f"{aperture_name(value)} aperture · {radius}σ {value.sigma_percent}% of the short side"


def background_preview(value: GaussianBackground, width: int, height: int) -> QPixmap:
    """Sample a previously saved field, using the first level for varying gray."""
    if isinstance(value, GaussianGray):
        level = gray_schedule(value, 1)[0]
        sample = QPixmap(width, height)
        sample.fill(QColor(level, level, level))
        return sample
    raw = background_image(value, (width, height)).tobytes()
    return QPixmap.fromImage(QImage(raw, width, height, width * 3, QImage.Format.Format_RGB888))
