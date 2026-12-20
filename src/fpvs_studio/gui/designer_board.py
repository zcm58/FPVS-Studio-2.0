"""Fit the shared QML page beneath a non-interactive editing overlay."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QImage, QResizeEvent
from PySide6.QtQuickWidgets import QQuickWidget
from PySide6.QtWidgets import QWidget

from fpvs_studio.core.participant_design import ScreenDesign
from fpvs_studio.core.participant_screen import Box, Element, Screen
from fpvs_studio.gui.designer_canvas import DesignerCanvas
from fpvs_studio.gui.participant_form import LIMIT_ERROR
from fpvs_studio.gui.participant_screen import _Pictures, _register_fonts, _resolve


class DesignerBoard(QWidget):
    """Use reference pixels inside the page. Qt scales the entire sheet to fit."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.reference = QSize(960, 600)
        self.pictures: dict[str, QImage] = {}
        self.view = QQuickWidget(self)
        self.view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.view.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        self.view.engine().addImageProvider("pictures", _Pictures(self.pictures))
        path = Path(__file__).with_name("participant") / "Board.qml"
        self.view.setSource(QUrl.fromLocalFile(str(path)))
        if self.view.status() != QQuickWidget.Status.Ready:
            raise RuntimeError("\n".join(e.toString() for e in self.view.errors()))
        self.view.rootObject().setProperty("limitMessage", LIMIT_ERROR)
        self.canvas = DesignerCanvas(self)
        self.canvas.setObjectName("designer_canvas")
        self.canvas.changing.connect(self._drag)

    def show_page(
        self, design: ScreenDesign, elements: tuple[Element, ...], selected: str | None,
    ) -> None:
        screen = Screen.model_construct(
            width=design.width, height=design.height, style=design.style,
            background=design.background, elements=elements,
        )
        self.reference = QSize(design.width, design.height)
        items = [_resolve(screen, e, self.reference, validate=False) for e in elements]
        # The editor can overwrite an image without changing its option ID.
        # A distinct source URL makes Qt request the new pixels even when the
        # rest of the page (and therefore its model) is identical.
        for item in items:
            key = str(item["picture"])
            if key in self.pictures:
                item["picture"] = f"{key}?{self.pictures[key].cacheKey()}"
        _register_fonts(items)
        root = self.view.rootObject()
        root.setProperty("drag", {})
        root.setProperty("scene", {
            "w": design.width, "h": design.height, "background": design.background, "items": items,
        })
        self.canvas.set_scene(design.width, design.height, elements, selected)
        self._fit()

    def _drag(self, key: str, box: Box) -> None:
        self.view.rootObject().setProperty("drag", {
            "key": key, "x": box.x, "y": box.y, "w": box.width, "h": box.height,
        })

    def _fit(self) -> None:
        size = self.reference.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        x, y = (self.width() - size.width()) // 2, (self.height() - size.height()) // 2
        self.view.setGeometry(x, y, size.width(), size.height())
        self.canvas.setGeometry(self.view.geometry())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()
