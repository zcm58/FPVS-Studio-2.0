"""One Qt Quick view for a participant page or an isolated interactive preview."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from PySide6.QtCore import QSize, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QFontDatabase, QImage
from PySide6.QtQml import QQmlImageProviderBase
from PySide6.QtQuick import QQuickImageProvider, QQuickItem, QQuickView

from fpvs_studio.assets import bundled_task_font_path
from fpvs_studio.core.participant_screen import Element, Screen
from fpvs_studio.gui.participant_form import LIMIT_ERROR, ParticipantForm

_SURFACE = Path(__file__).with_name("participant") / "Screen.qml"
_BUTTONS = {"choice", "rating", "submit"}


class ScreenFitError(ValueError):
    """The requested screen cannot be displayed safely at this viewport."""


class _Pictures(QQuickImageProvider):
    """Only caller-supplied decoded pixels are accessible to the QML page."""

    def __init__(self, images: dict[str, QImage]) -> None:
        super().__init__(QQmlImageProviderBase.ImageType.Image)
        self._images = images

    def requestImage(self, id: str, size: QSize, requestedSize: QSize) -> QImage:  # noqa: N802
        image = self._images.get(id, QImage())
        size.setWidth(image.width())
        size.setHeight(image.height())
        return image


def _luminance(color: str) -> float:
    def linear(start: int) -> float:
        channel = int(color[start:start + 2], 16) / 255
        if channel <= 0.04045:
            return channel / 12.92
        return float(((channel + 0.055) / 1.055) ** 2.4)

    return 0.2126 * linear(1) + 0.7152 * linear(3) + 0.0722 * linear(5)


def _contrast(first: str, second: str) -> float:
    dark, light = sorted((_luminance(first), _luminance(second)))
    return (light + 0.05) / (dark + 0.05)


def _resolve(
    screen: Screen, element: Element, size: QSize, *, validate: bool = True,
) -> dict[str, object]:
    """Fit design coordinates uniformly, preserving the authored aspect ratio."""
    box = element.box
    scale = min(size.width() / screen.width, size.height() / screen.height)
    dx = (size.width() - screen.width * scale) / 2
    dy = (size.height() - screen.height * scale) / 2
    x = round(dx + box.x * scale)
    y = round(dy + box.y * scale)
    width = round(dx + (box.x + box.width) * scale) - x
    height = round(dy + (box.y + box.height) * scale) - y
    kind = element.kind
    button = kind in _BUTTONS
    framed = button or kind == "input"
    defaults = {
        "size": 36 if kind == "heading" else 20,
        "bold": kind in ("heading", "submit"),
        "color": {"submit": "#122333", "feedback": "#ffb5aa"}.get(kind, "#f1f7f8"),
        "accent": "#80e1c6",
        "padding": 10 if framed else 0,
        "radius": 10 if framed else 0,
        "align": "center" if button else "left",
        "line_height": 1.1,
        "family": "Open Sans",
    }
    values = {
        **defaults,
        **screen.style.model_dump(exclude_none=True),
        **element.style.model_dump(exclude_none=True),
    }
    fill = values.get("fill")
    if fill is None:
        fill = values["accent"] if kind == "submit" else "#213e51" if framed else "transparent"
    px = round(values["size"] * scale)
    pad = round(values["padding"] * scale)
    if kind == "panel":
        pad = 0
        if fill == "transparent":
            fill = "#213e51"
    if validate and (element.text or kind == "feedback"):
        background = screen.background if fill == "transparent" else fill
        if _contrast(values["color"], background) < 3:
            raise ScreenFitError(f"{element.id}: increase text contrast against the background.")
        if fill == "transparent":
            for panel in screen.elements:
                if panel.kind == "panel" and panel.box.overlaps(box):
                    surface = panel.style.fill or screen.style.fill or "#213e51"
                    if _contrast(values["color"], surface) < 3:
                        raise ScreenFitError(f"{element.id}: increase contrast over {panel.id}.")
    if validate and (
        min(width, height) <= 2 * pad or (framed and min(width, height) < 32)
        or (kind not in {"image", "panel"} and px < 12)
    ):
        raise ScreenFitError(f"{element.id}: enlarge the control or use a larger display.")
    # Invert the validated text/background pair when an authored accent
    # would make an edit selection indistinguishable from the input field.
    if kind == "input" and _contrast(values["accent"], fill) < 3:
        values["accent"] = values["color"]
    return {
        **values, "fill": fill, "size": px, "padding": pad,
        "radius": min(round(values["radius"] * scale), width / 2, height / 2),
        "x": x, "y": y, "w": width, "h": height,
        "z": element.layer + (256 if kind == "panel" else 800),
        "key": element.id, "kind": kind, "label": element.text, "alt": element.alt,
        "picture": element.image_key or "", "button": button, "enabled": element.enabled,
        "mark": "#ffffff" if _luminance(values["accent"]) < 0.18 else "#101820",
        "multiline": element.multiline, "required": element.required,
    }


def _check_items(root: QQuickItem, screen: Screen) -> None:
    # Repeater delegates are visual children, not QObject children. Consult actual
    # QML shaped text metrics (including fallback glyphs) before exposing the view.
    items = {item.objectName(): item for item in root.childItems()}
    for element in screen.elements:
        item = items.get(element.id)
        if item is None:
            raise ScreenFitError(f"{element.id}: the screen component failed to load.")
        reason = item.property("fitError")
        if reason:
            raise ScreenFitError(f"{element.id}: {reason}")


def _register_fonts(elements: list[dict[str, object]]) -> None:
    families = set(QFontDatabase.families())
    for family in {str(item["family"]) for item in elements} - families:
        font = bundled_task_font_path(family)
        if font is None or QFontDatabase.addApplicationFont(str(font)) < 0:
            raise ScreenFitError(f"Font {family!r} is unavailable on this computer.")


class ScreenView(QQuickView):
    """A single, fixed-size page. Connect signals before showing the window."""

    submitted = Signal(object)
    cancelled = Signal()

    def __init__(
        self, screen: Screen, *, mode: Literal["preview", "participant"] = "preview",
        size: QSize | None = None, images: Mapping[str, QImage] | None = None,
    ) -> None:
        screen = Screen.model_validate(screen)
        super().__init__()
        if mode not in ("preview", "participant"):
            raise ValueError("Expected preview or participant mode.")
        self.setTitle("Participant preview" if mode == "preview" else "Participant")
        viewport = size if size is not None else QSize(screen.width, screen.height)
        self.form = ParticipantForm(screen, self)
        self.form.submitted.connect(self.submitted)
        self.form.cancelled.connect(self.cancelled)
        elements = [_resolve(screen, item, viewport) for item in screen.elements]
        _register_fonts(elements)
        pictures = {}
        for element in screen.elements:
            name = element.image_key
            if name is not None and name not in pictures:
                picture = images.get(name) if images is not None else None
                if picture is None or picture.isNull():
                    raise ScreenFitError(f"{element.id}: supply an image for {name!r}.")
                pictures[name] = QImage(picture)
        self.engine().addImageProvider("pictures", _Pictures(pictures))
        self.setInitialProperties({
            "width": viewport.width(), "height": viewport.height(), "color": screen.background,
            "elements": elements, "form": self.form, "limitMessage": LIMIT_ERROR,
        })
        self.setSource(QUrl.fromLocalFile(str(_SURFACE)))
        root = self.rootObject()
        if self.status() != QQuickView.Status.Ready or root is None:
            raise ScreenFitError("\n".join(error.toString() for error in self.errors()))
        _check_items(root, screen)
        self.setMinimumSize(viewport)
        self.setMaximumSize(viewport)
        self.resize(viewport)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.form.cancel()
        super().closeEvent(event)
