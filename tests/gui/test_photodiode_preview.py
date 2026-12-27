"""Detector placement and explicit, short visible smoke coverage. No acquisition."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from fpvs_studio.core.optical_marker import OpticalSettings
from fpvs_studio.gui.photodiode_preview import (
    DetectorPreview,
    _paint_patch,
    patch_rect,
    scaled_patch_rect,
    screen_size_px,
)


@pytest.mark.parametrize("edge, xy", [
    ("left", (12, 500)), ("right", (1828, 500)), ("top", (920, 12)), ("bottom", (920, 988)),
])
def test_placement_and_diagram(edge, xy):
    screen = SimpleNamespace(size=lambda: QSize(1280, 720), devicePixelRatio=lambda: 1.5)
    size = screen_size_px(screen)
    settings = OpticalSettings(edge=edge, offset_px=12)
    assert size == QSize(1920, 1080)
    assert patch_rect(size, settings) == QRect(*xy, 80, 80)
    diagram = scaled_patch_rect(QRectF(17, 31, 480, 270), size, settings)
    assert diagram == QRectF(17 + xy[0] / 4, 31 + xy[1] / 4, 20, 20)


@pytest.mark.parametrize("ratio", [1.0, 1.25, 1.5, 2.0, 2.75])
@pytest.mark.parametrize("level", [13, 240])
def test_exact_device_pixels(ratio, level):
    surface = QImage(1600, 900, QImage.Format.Format_RGB32)
    surface.setDevicePixelRatio(ratio)
    surround = QColor(128, 128, 128)
    surface.fill(surround)
    settings = OpticalSettings(height_px=83, width_px=77, offset_px=13)
    patch = patch_rect(surface.size(), settings)
    with QPainter(surface) as painter:
        _paint_patch(painter, patch, level)
    assert patch == QRect(1510, 408, 77, 83)
    for point in (patch.topLeft(), patch.topRight(), patch.bottomLeft(), patch.bottomRight()):
        assert surface.pixelColor(point) == QColor(level, level, level)
    for x, y in [(1509, 408), (1510, 407), (1587, 490), (1586, 491)]:
        assert surface.pixelColor(x, y) == surround


def test_patch_rejects_clipping_instead_of_rescaling():
    assert patch_rect(QSize(80, 80), OpticalSettings()) == QRect(0, 0, 80, 80)
    with pytest.raises(ValueError, match="clips"):
        patch_rect(QSize(80, 80), OpticalSettings(offset_px=1))
    with pytest.raises(ValueError, match="clips"):
        scaled_patch_rect(QRectF(0, 0, 100, 50), QSize(1920, 79), OpticalSettings())


@pytest.mark.parametrize("mode, action", [
    ("auto", "timeout"), ("black", "escape"), ("white", "click"),
    ("slow", "timeout"), ("slow", "disconnect"),
])
def test_fullscreen_stops_and_cleans_up(qapp, qtbot, mode, action):
    screen = qapp.primaryScreen()
    preview = DetectorPreview(None, screen, OpticalSettings(black=13, white=240), mode)
    # Keep the object inspectable until qtbot disposes it after timer assertions.
    assert preview.testAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    preview.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
    qtbot.addWidget(preview)
    finished = []
    preview.finished.connect(finished.append)
    preview.open()
    qtbot.waitUntil(lambda: preview._started, timeout=4000)
    assert preview.isFullScreen() and preview.screen() is screen
    assert preview.size() == screen.size()
    assert preview._deadline.interval() == 10_000
    assert preview._steps[preview._step][0] == (mode == "white")
    assert preview._toggle.isActive() == (mode in ("auto", "slow"))
    if mode in ("auto", "slow"):
        assert preview._toggle.interval() == (2000 if mode == "auto" else 1000)
    if action == "escape":
        qtbot.keyClick(preview, Qt.Key.Key_Escape)
    elif action == "click":
        qtbot.mouseClick(preview, Qt.MouseButton.LeftButton)
    elif action == "disconnect":
        preview._removed(screen)
    else:
        qtbot.waitUntil(lambda: preview._steps[preview._step][0], timeout=3000)
        preview._deadline.timeout.emit()
    assert finished == [int(action == "timeout")]
    assert not preview._deadline.isActive() and not preview._toggle.isActive()
