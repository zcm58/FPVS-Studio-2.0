"""Stroke icons for the authoring workspaces, painted at native Qt resolutions."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# One 24-unit grid, rounded line caps. Only static application data enters the SVG.
_PATHS = {
    "folder": "M3 19V5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v11H3ZM3 10h18",
    "project": "M5 3h10l4 4v14H5zM14 3v5h5M9 12h6M9 16h4",
    "people": "M14 20v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2M12 7a4 4 0 1 1-8 0 "
              "4 4 0 0 1 8 0M16 4a3.5 3.5 0 0 1 0 7M18 14q4 1 4 6",
    "layers": "m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5",
    "screens": "M8 4h13v12H8zM4 8H2v12h14v-1M11 8h7M11 12h4",
    "timing": "M3 12a9 9 0 1 0 18 0 9 9 0 1 0-18 0M12 7v5l4 2",
    "display": "M3 4h18v12H3zM12 16v4M8 20h8",
    "size": "M4 10V4h6M14 4h6v6M20 14v6h-6M10 20H4v-6M8 16l8-8M12 8h4v4",
    "fixation": "M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0M12 2v5M12 17v5M2 12h5M17 12h5"
                "M12 10v4M10 12h4",
    "response": "M2 6h20v13H2zM6 10h.5M10 10h.5M14 10h.5M18 10h.5M7.5 15h9",
    "review": "M9 5H5v16h14V5h-4M9 3h6v4H9zM8.5 14l2.5 2.5 5-6",
    "search": "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0M15 15l6 6",
    "home": "M3 11l9-8 9 8M5 10v11h5v-7h4v7h5V10",
    "right": "M4 12h16m-7-7 7 7-7 7",
    "left": "M20 12H4m7-7-7 7 7 7",
    "check": "m4 12 5 5L20 6",
    "plus": "M5 12h14M12 5v14",
    "edit": "m5 15 11-11 4 4-11 11-6 2zM14 6l4 4M13 21h8",
    "copy": "M9 9h12v12H9zM5 15H3V3h12v2",
    "play": "M6 3l14 9-14 9z",
    "undo": "M9 4 3 10l6 6M3 10h12a6 6 0 0 1 6 6v3",
    "redo": "M15 4l6 6-6 6M21 10H9a6 6 0 0 0-6 6v3",
    "up": "M12 20V4m-7 7 7-7 7 7",
    "down": "M12 4v16m-7-7 7 7 7-7",
    "image": "M3 4h18v16H3zM3 17l6-6 8 9M13 15l3-3 5 5M16 8h.3",
    "panel": "M3 4h18v16H3zM3 9h18M9 9v11",
    "shuffle": "M3 6H5C11 6 13 18 19 18H21M18 15L21 18L18 21M3 18H5Q7 18 10 14"
               "M14 9Q17 5 19 6H21M18 3L21 6L18 9",
    "tutorial": "M2 9 12 4 22 9 12 14ZM6 12V17Q12 21 18 17V12M22 9V16",
    "timer": "M20 14A8 8 0 1 1 4 14A8 8 0 1 1 20 14M10 2H14M12 2V6M18 8L20 6M12 14L15 11",
    "start": "M6 21V4Q10 1 14 4T21 4V14Q18 17 14 14T6 14",
    "finish": "M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12M8 12l3 3 5-6",
    "grid": "M3 3H10V10H3ZM14 3H21V10H14ZM3 14H10V21H3ZM14 14H21V21H14Z",
    "number": "M10 3L6 21M18 3L14 21M3 9H21M3 15H21",
    "input": "M3 6H21V18H3ZM8 9V15M11 15H15",
    "color": "M12 16A6 6 0 1 1 12 8A6 6 0 1 1 12 16M12 8V16",
    "choice": "M9 6H21M9 12H21M9 18H21M3 6H4M3 12H4M3 18H4",
    "pause": "M8 5H10V19H8ZM15 5H17V19H15Z",
    "fix": "M12 2V22M2 12H22",
    "lock": "M5 11H19V21H5ZM8 11V7A4 4 0 0 1 16 7V11M12 15V17",
    "rating": "M3 18H21M5 8V12M12 4V12M19 8V12",
    "wave": "M2 12h4l3-9 5 18 3-9h5",
}
_PATHS.update(text=_PATHS["project"], images=_PATHS["image"])


@lru_cache(maxsize=128)
def workspace_icon(name: str, color: str) -> QIcon:
    """Create the small, high-DPI and menu pixmaps once per ink color."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{QColor(color).name()}" stroke-width="1.75" stroke-linecap="round" '
        f'stroke-linejoin="round"><path d="{_PATHS[name]}"/></svg>'
    )
    renderer = QSvgRenderer(svg.encode("ascii"))
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as painter:
            renderer.render(painter)
        icon.addPixmap(pixmap)
    return icon


@lru_cache(maxsize=24)
def color_swatch(color: str) -> QIcon:
    """Pair each color name with its actual value against a neutral keyline."""
    icon = QIcon()
    for size in (16, 24, 32):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setBrush(QColor(color))
            painter.setPen(QColor("#8194A2"))
            painter.drawRoundedRect(1, 1, size - 3, size - 3, 3, 3)
        icon.addPixmap(pixmap)
    return icon
