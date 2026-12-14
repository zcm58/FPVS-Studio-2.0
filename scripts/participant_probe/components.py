"""Try the shared participant components with synthetic data and no acquisition."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QSize, QTimer, QUrl
from PySide6.QtGui import QGuiApplication, QImage

from fpvs_studio.core.participant_screen import Box, Element, Screen, Style
from fpvs_studio.gui.participant_screen import ScreenView

from .fixture import make_cards

_NAMES = ("Sun", "Mountains", "Mug", "Leaf", "Balloon", "Sailboat", "Moon", "Flower")
_STUDY = (5, 0, 7, 2)


def _item(key, kind, x, y, w, h, text="", **kwargs):
    return Element(id=key, kind=kind, box=Box(x=x, y=y, width=w, height=h), text=text, **kwargs)


def _footer(action, *, light=False):
    return (
        _item("exit", "instructions", 80, 493, 205, 56, "Esc to exit",
              style=Style(size=16, color="#486071" if light else "#b9cdd9")),
        _item("next", "submit", 660, 490, 220, 60, action,
              style=Style(color="#ffffff", fill="#00646c") if light else Style()),
    )


def _pictures(indices, study):
    for pos, index in enumerate(indices):
        name = _NAMES[index]
        yield _item(
            name.lower(), "image" if study else "choice",
            80 + 204 * (pos % 4), 208 if study else 135 + 161 * (pos // 4),
            188, 188 if study else 145, image_key=name.lower(), alt=name,
            style=Style(fill="#faf7ef", padding=10, radius=12, color="#17354a",
                        accent="#00a585"),
        )


def examples():
    """Ordered examples shared by both modes. No scores or task sequencing."""
    return (
        Screen(elements=(
            _item("title", "heading", 80, 60, 800, 70, "Remember these four pictures"),
            _item("prompt", "instructions", 80, 134, 800, 42,
                  "On the next screen, choose the same four pictures."),
            *_pictures(_STUDY, True),
            *_footer("Continue"),
        )),
        Screen(min_choices=4, max_choices=4, elements=(
            _item("title", "heading", 80, 30, 800, 58, "Which pictures did you see?"),
            _item("prompt", "instructions", 80, 88, 800, 35,
                  "Choose four pictures. Select one again to remove it."),
            *_pictures(range(8), False),
            _item("notice", "feedback", 314, 489, 330, 62,
                  style=Style(size=17, align="right")),
            *_footer("Submit"),
        )),
        Screen(background="#f3f6f8", style=Style(color="#1d2a34", accent="#00646c"), elements=(
            _item("title", "heading", 80, 40, 800, 72, "How certain are you?"),
            _item("prompt", "instructions", 80, 117, 800, 38,
                  "Choose a rating from 1 (guessing) to 5 (very certain)."),
            *(_item(f"score{i + 1}", "rating", 80 + i * 164, 181, 144, 78, str(i + 1),
                    required=True, style=Style(fill="#ffffff", size=26, bold=True))
              for i in range(5)),
            _item("strategy", "input", 80, 296, 800, 155, "How did you decide? (optional)",
                  multiline=True, style=Style(fill="#ffffff", padding=16)),
            *_footer("Finish", light=True),
        )),
    )


def pictures(folder: Path) -> dict[str, QImage]:
    return {name.lower(): QImage(QUrl(url).toLocalFile())
            for name, url in zip(_NAMES, make_cards(folder), strict=True)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--small", action="store_true")
    parser.add_argument("--participant", action="store_true")
    args = parser.parse_args()
    os.environ["QT_QUICK_BACKEND"] = "software"
    app = QGuiApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    size = QSize(800, 500) if args.small else QSize(960, 600)
    mode = "participant" if args.participant else "preview"
    with TemporaryDirectory(prefix="studio-components-") as folder:
        images = pictures(Path(folder))
        # Validate every page at the target viewport before accepting any input.
        views = [ScreenView(page, mode=mode, images=images, size=size) for page in examples()]

        def move(index):
            if index == len(views):
                app.quit()
                return
            view = views[index]
            if index:
                view.setPosition(views[index - 1].position())
            view.cancelled.connect(app.quit)
            view.submitted.connect(lambda _: QTimer.singleShot(0, lambda: move(index + 1)))
            view.show()
            view.requestActivate()
            if index:
                views[index - 1].close()

        move(0)
        return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
