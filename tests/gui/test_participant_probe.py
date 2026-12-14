"""Exercise both probe page renderings in a visible window, without starting PsychoPy."""

from __future__ import annotations

import pytest
from PIL import ImageChops
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from scripts.participant_probe.fixture import make_cards
from scripts.participant_probe.screens import EXPECTED, STUDY, Pages, update_mask, visual_items


@pytest.fixture(params=[(800, 500), (960, 600)], ids=["minimum", "default"])
def pages(request, tmp_path, qapp):
    probe = Pages(make_cards(tmp_path), request.param)
    try:
        assert probe.size == request.param
        yield probe
    finally:
        # QQuickView is a QWindow, not a QWidget managed by qtbot.addWidget.
        probe.view.close()
        probe.view.deleteLater()
        qapp.processEvents()


def _check_layout(pages, page, mask=0):
    pages.show(page, mask)
    assert pages.view.isExposed()
    named = {}
    for item in visual_items(pages.sheet):
        if not item.isVisible():
            continue
        parent = item.parentItem()
        label = item.property("text")
        context = (page, item.objectName(), label)
        assert -1 <= item.x() <= parent.width() - item.width() + 1, context
        assert -1 <= item.y() <= parent.height() - item.height() + 1, context
        if label:
            # Use the actual QML text layout, including line height and wrapping.
            assert 0 < item.property("contentWidth") <= item.width() + 1, context
            assert 0 < item.property("contentHeight") <= item.height() + 1, context
            assert not item.property("truncated"), context
        if item.objectName():
            named[item.objectName()] = item
    assert "error" not in pages.actions
    return named


def _center(rect):
    left, top, right, bottom = rect
    return (left + right) // 2, (top + bottom) // 2


def _click(pages, name):
    point = QPoint(*_center(pages.bounds(name)))
    QTest.mouseClick(pages.view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)


def test_live_pages_fit_and_accept_revised_answers(pages):
    _check_layout(pages, 0)
    QTest.keyClick(pages.view, Qt.Key.Key_Space)
    assert list(pages.actions) == ["space"]
    study = _check_layout(pages, 1)
    targets = [study[f"card{i}"].property("modelData") for i in range(4)]
    _click(pages, "card0")
    _click(pages, "next")
    assert list(pages.actions) == ["space"]

    choices = _check_layout(pages, 2)
    assert targets == [choices[f"card{i - 1}"].property("modelData") for i in STUDY]
    assert not choices["next"].isEnabled()
    _click(pages, "next")
    assert not pages.actions
    mask = 0
    for index in (1, 1, 0, 2, 5, 7, 4):  # Deselect a foil, select four, try a fifth.
        _click(pages, f"card{index}")
        assert pages.actions.popleft() == str(index + 1)
        mask = update_mask(mask, index)
        choices = _check_layout(pages, 2, mask)
        assert choices["next"].isEnabled() == (mask.bit_count() == 4)
        for i in range(8):
            assert choices[f"card{i}"].property("picked") == bool(mask & (1 << i))
    assert mask == EXPECTED
    _click(pages, "next")
    assert list(pages.actions) == ["return"]

    _check_layout(pages, 3)
    for i in range(5):
        _click(pages, f"score{i}")
    assert list(pages.actions) == list("12345")
    _check_layout(pages, 4)
    _click(pages, "next")
    QTest.keyClick(pages.view, Qt.Key.Key_Escape)
    assert list(pages.actions) == ["return", "abort"]


def test_prepared_pages_match_live_positions_and_hit_regions(pages):
    images = pages.prepare()
    assert not pages.view.isVisible()
    assert all(images[page].size == pages.size for page in range(5))
    for page, name, token in (
        (0, "center", "space"), (1, "next", "space"), (2, "next", "return"),
        (4, "center", "return"),
    ):
        assert pages.hit(page, *_center(pages.rects[name])) == token
    for page, prefix, count in ((2, "card", 8), (3, "score", 5)):
        for i in range(count):
            name = f"{prefix}{i}"
            rect = pages.rects[name]
            assert pages.hit(page, *_center(rect)) == str(i + 1)
            left, top, right, bottom = rect
            assert pages.hit(page, right, top) is None
            assert pages.hit(page, left, bottom) is None
            if page == 2:
                assert pages.hit(1, *_center(rect)) is None
                tile = images[name]
                assert tile.size == (right - left, bottom - top)
                original = images[2].crop(rect)
                assert ImageChops.difference(original, tile).getbbox() is not None
                # Selection changes the border and number, leaving the picture intact.
                inner = (40, 40, tile.width - 10, tile.height - 10)
                assert original.crop(inner).tobytes() == tile.crop(inner).tobytes()


def test_refresh_preserves_fast_choices_and_transition_preserves_escape(pages):
    pages.show(2)
    QTest.keyClick(pages.view, Qt.Key.Key_1)
    QTest.keyClick(pages.view, Qt.Key.Key_3)
    assert pages.actions.popleft() == "1"
    pages.show(2, 1)
    assert pages.actions.popleft() == "3"
    QTest.keyClick(pages.view, Qt.Key.Key_4)
    QTest.keyClick(pages.view, Qt.Key.Key_Escape)
    pages.show(3)
    assert list(pages.actions) == ["abort"]
