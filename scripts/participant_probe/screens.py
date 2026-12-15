"""The same visible Qt Quick surface drives live pages and prepared PsychoPy textures."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from time import perf_counter, sleep

from PIL import Image
from PySide6.QtCore import QPointF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QFontDatabase, QGuiApplication, QImage
from PySide6.QtQuick import QQuickItem, QQuickView

STUDY = (6, 1, 8, 3)
EXPECTED = sum(1 << (i - 1) for i in STUDY)


def update_mask(bits: int, index: int) -> int:
    candidate = bits ^ (1 << index)
    return candidate if candidate.bit_count() <= 4 else bits


def wait_until(ready, failure="Qt Quick did not finish rendering in four seconds."):
    deadline = perf_counter() + 4
    while not ready():
        QGuiApplication.processEvents()
        if perf_counter() >= deadline:
            raise RuntimeError(failure)
        sleep(0.001)


def visual_items(parent):
    for item in parent.childItems():
        yield item
        yield from visual_items(item)


class Pages:
    def __init__(self, cards, size, *, fullscreen=False):
        repo = Path(__file__).resolve().parents[2]
        font = repo / "src/fpvs_studio/assets/fonts/OpenSans-Regular.ttf"
        if QFontDatabase.addApplicationFont(str(font)) < 0:
            raise RuntimeError("Cannot load Studio's Open Sans font.")
        self.view = view = QQuickView()
        self.fullscreen = fullscreen
        view.setTitle("Studio probe | Qt Quick")
        if fullscreen:
            view.setFlags(
                Qt.WindowType.Window
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
            )
            view.setScreen(QGuiApplication.primaryScreen())
            view.setColor(QColor("#303c46"))
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        view.setSource(QUrl.fromLocalFile(str(Path(__file__).with_name("Screen.qml").absolute())))
        if view.status() != QQuickView.Status.Ready:
            raise RuntimeError(str([e.toString() for e in view.errors()]))
        self.actions = deque()
        self.sheet = view.rootObject().findChild(QQuickItem, "sheet")
        self.root = view.rootObject()
        self.root.action.connect(self.actions.append)
        self.root.setProperty("cards", cards)
        self.root.setProperty("study", [cards[i - 1] for i in STUDY])
        self.frames = 0
        view.frameSwapped.connect(self._swapped)
        view.setMinimumSize(QSize(*size))
        view.setMaximumSize(QSize(*size))
        view.resize(*size)
        if fullscreen:
            view.showFullScreen()
        else:
            view.show()
        wait_until(lambda: view.isExposed() and self.frames > 0)
        self.size = (view.width(), view.height())
        self.rects = {}

    def _swapped(self):
        self.frames += 1

    def layout(self, page, bits=0):
        self.root.setProperty("page", page)
        self.root.setProperty("bits", bits)
        self.root.setProperty("count", bits.bit_count())
        if "error" in self.actions:
            raise RuntimeError("A memory picture failed to load.")

    def show(self, page, bits=0):
        changed = self.root.property("page") != page or self.root.property("preparing")
        self.layout(page, bits)
        self.root.setProperty("preparing", False)
        self.root.setProperty("covered", False)
        self.present()
        if changed:
            # Native events may be dispatched while waiting for the first swap.
            self.discard_previous()

    def theme(self, matched):
        self.root.setProperty("night", QColor("#303c46" if matched else "#122333"))

    def cover(self):
        self.root.setProperty("covered", True)
        self.present()

    def present(self):
        before = self.frames
        if not self.view.isVisible():
            if self.fullscreen:
                self.view.showFullScreen()
            else:
                self.view.show()
        if self.fullscreen or not self.view.isActive():
            self.view.raise_()
            self.view.requestActivate()
        self.view.update()
        wait_until(lambda: self.view.isExposed() and self.frames > before)

    def discard_previous(self):
        # Never drop cancellation or asset failures along with stale answers.
        kept = [k for k in self.actions if k in ("abort", "error")]
        self.actions.clear()
        self.actions.extend(kept)

    def bounds(self, name):
        item = next(i for i in visual_items(self.sheet) if i.objectName() == name)
        p = item.mapToItem(self.sheet, QPointF(0, 0))
        return tuple(round(n) for n in (p.x(), p.y(), p.x() + item.width(), p.y() + item.height()))

    def snapshot(self, page, bits=0):
        # Render only the sheet subtree. A separate cover stays in front throughout
        # preparation so participants do not see answers or foils before the trial.
        self.layout(page, bits)
        result = self.sheet.grabToImage(QSize(*self.size))
        if result is None:
            raise RuntimeError("Could not request the Qt Quick page.")
        wait_until(lambda: not result.image().isNull())
        img = result.image().convertToFormat(QImage.Format.Format_RGBA8888)
        if img.size() != QSize(*self.size):
            raise RuntimeError("The captured layout has unexpected dimensions.")
        return Image.frombytes("RGBA", self.size, bytes(img.constBits())).convert("RGB")

    def prepare(self, *, close=True):
        # One selected tile per picture, not a full screen for every selection set.
        images = {page: self.snapshot(page) for page in (0, 1, 2, 4, 3)}
        self.rects = {"score" + str(i): self.bounds("score" + str(i)) for i in range(5)}
        for bits in (15, 240):
            marked = self.snapshot(2, bits)
            for i in range(8):
                if bits & (1 << i):
                    name = "card" + str(i)
                    self.rects[name] = self.bounds(name)
                    images[name] = marked.crop(self.rects[name])
            self.rects["next"] = self.bounds("next")
            images["next"] = marked.crop(self.rects["next"])
        self.snapshot(0)
        self.rects["center"] = self.bounds("next")
        if close:
            self.view.close()
            QGuiApplication.processEvents()
        return images

    def hit(self, page, x, y):
        for name, (left, top, right, bottom) in self.rects.items():
            if left <= x < right and top <= y < bottom:
                if page == 2 and name.startswith("card") or page == 3 and name.startswith("score"):
                    return str(int(name[-1]) + 1)
                if page in (0, 4) and name == "center":
                    return "space" if page == 0 else "return"
                if page in (1, 2) and name == "next":
                    return "space" if page == 1 else "return"
        return None
