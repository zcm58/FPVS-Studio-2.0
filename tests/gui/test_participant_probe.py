"""Exercise both probe page renderings in a visible window, without starting PsychoPy."""

from __future__ import annotations

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import ImageChops
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from scripts.participant_probe.check_frames import validate_counts
from scripts.participant_probe.diagnostics import Cancelled
from scripts.participant_probe.display import Display
from scripts.participant_probe.fixture import build_stream, make_cards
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


def test_neutral_cover_blocks_answers_but_preserves_escape(pages):
    for matched in (True, False):
        pages.theme(matched)
        pages.show(1)
        assert pages.sheet.property("color").name() == ("#303c46" if matched else "#122333")
        pages.cover()
        frame = pages.view.grabWindow()
        center = (frame.width() // 2, frame.height() // 2)
        for x, y in ((0, 0), center, _center(pages.bounds("next"))):
            assert frame.pixelColor(x, y).name() == "#303c46"
        _click(pages, "next")
        QTest.keyClick(pages.view, Qt.Key.Key_Space)
        QTest.keyClick(pages.view, Qt.Key.Key_Escape)
        pages.show(2)
        assert list(pages.actions) == ["abort"]
        pages.actions.clear()
        _click(pages, "card7")
        assert pages.actions.popleft() == "8"


def test_fullscreen_fixture_preserves_stream_and_bounds_duration(tmp_path):
    windowed = build_stream(tmp_path / "windowed")
    full = build_stream(tmp_path / "full", fullscreen=True)
    assert full.stimulus_sequence == windowed.stimulus_sequence
    assert full.trigger_events == windowed.trigger_events
    assert full.fixation.show_cross and not windowed.fixation.show_cross
    assert full.pre_stream_fixation_frames == 120
    assert full.display.total_frames == 100
    assert (max(240, full.pre_stream_fixation_frames) + full.display.total_frames + 1) / 60 < 10


def test_early_response_during_first_swap_is_discarded(pages, monkeypatch):
    pages.show(1)
    present = pages.present

    def early_input():
        QTest.keyClick(pages.view, Qt.Key.Key_2)
        QTest.keyClick(pages.view, Qt.Key.Key_Escape)
        present()

    monkeypatch.setattr(pages, "present", early_input)
    pages.show(2)
    assert list(pages.actions) == ["abort"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows foreground handle")
def test_playback_escape_survives_engine_queue_clears(pages):
    # A fake event keyboard and a fake handle keep PsychoPy out of visible Qt tests.
    engine = Mock()
    engine._require_keyboard.return_value.getBackend.return_value = "event"
    engine._require_window.return_value = SimpleNamespace(
        winHandle=Mock(), fullscr=False, frameBufferSize=pages.size
    )
    engine._require_window.return_value.winHandle.get_location.return_value = (100, 100)
    display = Display(pages, engine, {})
    assert display.playback_key(32, 0) is None
    engine.abort.assert_not_called()
    assert display.playback_key(65307, 0)
    engine.abort.assert_called_once_with()
    with pytest.raises(Cancelled):
        display.check_exit()


def test_draw_check_rejects_missing_stimulus_and_stale_terminal_image():
    frames = [0] * 120 + [80] * 120 + [11000] * 100 + [80]
    assert validate_counts(frames)["draws"] == 341
    for index, incorrect in ((0, 80), (120, 0), (240, 80), (339, 0), (340, 11000)):
        bad = frames.copy()
        bad[index] = incorrect
        with pytest.raises(RuntimeError, match="pixel counts"):
            validate_counts(bad)
    with pytest.raises(RuntimeError, match="number of swaps"):
        validate_counts(frames[:-1])


@pytest.mark.skipif(sys.platform != "win32", reason="Windows foreground handle")
def test_instructions_are_ready_before_psychopy_window(pages, monkeypatch):
    # Exercise fullscreen ownership with a normal test-sized visible Qt surface.
    pages.fullscreen = True
    engine = Mock()
    display = Display(pages, engine, {})
    monkeypatch.setattr(display, "focus", Mock())
    pages.theme(True)
    for page in (0, 1):
        display.show(page)
        engine.open_session.assert_not_called()
        engine._require_window.assert_not_called()
        assert display.handle is None and pages.view.isExposed()
        frame = pages.view.grabWindow()
        left, top, _, bottom = pages.bounds("next")
        assert frame.pixelColor(left + 18, (top + bottom) // 2).name() == "#80e1c6"
        QTest.keyClick(pages.view, Qt.Key.Key_Space)
        assert display.receive(None) == "space"
    display.close()
    engine._require_window.assert_not_called()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows foreground handle")
def test_return_retires_playback_before_accepting_answers(pages, monkeypatch):
    pages.fullscreen = True
    pages.show(1)
    display = Display(pages, Mock(), {})
    monkeypatch.setattr(display, "focus", Mock())
    display.win = Mock()
    handle = display.handle = Mock(_hwnd=371)
    seen = []

    def close_session():
        assert pages.view.isExposed() and pages.root.property("covered")
        seen.append(pages.frames)
        pages.actions.append("2")

    def check_closed(hwnd):
        assert hwnd == 371 and display.handle is None and display.win is None
        assert pages.root.property("covered")
        assert seen

    display.engine.close_session.side_effect = close_session
    monkeypatch.setattr("scripts.participant_probe.display.check_closed", check_closed)
    display.finish_playback()
    display.engine.close_session.assert_called_once_with()
    handle.push_handlers.assert_not_called()
    assert pages.frames > seen[0] and not pages.root.property("covered")
    assert not pages.actions
    assert _check_layout(pages, 2)["exitHint"].property("text") == "Esc to exit"
    _click(pages, "card7")
    assert display.receive(None) == "8"
