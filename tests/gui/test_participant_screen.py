"""Visible Qt Quick participant screens with isolated, synthetic content."""

from __future__ import annotations

from contextlib import contextmanager

import pytest
from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from scripts.participant_probe.components import examples, pictures

from fpvs_studio.core.participant_screen import Box, Element, Screen, Style
from fpvs_studio.gui.participant_screen import ScreenFitError, ScreenView


def _item(name, kind, rect, text="", **kwargs):
    x, y, width, height = rect
    return Element(
        id=name, kind=kind, box=Box(x=x, y=y, width=width, height=height), text=text, **kwargs,
    )


def _screen(*items, **kwargs):
    submit = _item("done", "submit", (630, 498, 280, 76), "Continue")
    return Screen(
        width=960, height=600, background="#122333", elements=(*items, submit), **kwargs,
    )


@contextmanager
def _shown(qtbot, screen, *, mode="participant", size=None, images=None):
    size = size or QSize(960, 600)
    view = ScreenView(screen, mode=mode, size=size, images=images or {})
    try:
        view.show()
        view.requestActivate()
        qtbot.waitUntil(lambda: view.isExposed() and view.isActive())
        assert view.size() == size
        yield view
    finally:
        # QQuickView is a QWindow, outside qtbot's QWidget cleanup.
        view.close()
        view.deleteLater()


def _children(parent):
    for item in parent.childItems():
        yield item
        yield from _children(item)


def _named(view):
    return {i.objectName(): i for i in _children(view.rootObject()) if i.objectName()}


def _center(item):
    return item.mapToScene(QPointF(item.width() / 2, item.height() / 2))


def _click(view, item):
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     _center(item).toPoint())


@pytest.mark.parametrize("size", [QSize(800, 500), QSize(960, 600)], ids=["minimum", "default"])
def test_preview_and_participant_fit_the_same_content(qtbot, size):
    prompt = (
        "Sélectionnez les images que vous avez vues. Puede cambiar su respuesta antes de "
        "continuar. Überprüfen Sie Ihre Auswahl, bevor Sie fortfahren."
    )
    screen = _screen(
        _item("title", "heading", (44, 24, 872, 90), "Which pictures do you remember?"),
        _item("guide", "instructions", (44, 126, 570, 248), prompt, style=Style(size=22)),
        _item("sample", "image", (630, 126, 280, 248), image_key="square"),
    )
    image = QImage(80, 80, QImage.Format.Format_RGB32)
    image.fill(QColor("#a03d61"))
    for mode in ("preview", "participant"):
        with _shown(qtbot, screen, mode=mode, size=size, images={"square": image}) as view:
            frame = view.grabWindow()
            items = _named(view)
            scale = size.width() / screen.width
            for element in screen.elements:
                item, box = items[element.id], element.box
                assert item.isVisible()
                start = item.mapToScene(QPointF())
                end = item.mapToScene(QPointF(item.width(), item.height()))
                expected = (box.x, box.y, box.x + box.width, box.y + box.height)
                assert (start.x(), start.y(), end.x(), end.y()) == pytest.approx(
                    [v * scale for v in expected], abs=1,
                )
            texts = set()
            for item in _children(view.rootObject()):
                if not item.isVisible() or not item.property("text"):
                    continue
                if item.property("contentHeight") is None:
                    continue
                texts.add(item.property("text"))
                assert not item.property("truncated")
                assert 0 < item.property("contentWidth") <= item.width() + 1
                assert 0 < item.property("contentHeight") <= item.height() + 1
            assert prompt in texts
            center = _center(items["sample"]) * (frame.width() / size.width())
            assert frame.pixelColor(center.toPoint()).name() == "#a03d61"


@pytest.mark.parametrize("mode", ["preview", "participant"])
def test_revise_choices_rate_and_submit_once(qtbot, mode):
    screen = _screen(
        _item("tree", "choice", (40, 40, 240, 100), "Tree"),
        _item("river", "choice", (320, 40, 240, 100), "River"),
        _item("sun", "choice", (600, 40, 240, 100), "Sun"),
        _item("low", "rating", (40, 200, 240, 100), "Unsure", required=True),
        _item("high", "rating", (320, 200, 240, 100), "Certain", required=True),
        _item("notice", "feedback", (40, 340, 860, 100)),
        min_choices=2, max_choices=2,
    )
    with _shown(qtbot, screen, mode=mode, size=QSize(800, 500)) as view:
        answers = []
        view.submitted.connect(answers.append)
        items = _named(view)
        for name in ("done", "sun", "river", "tree"):
            _click(view, items[name])
        assert not items["tree"].property("picked")
        assert any(i.isVisible() and i.property("text") == "Deselect a choice first."
                   for i in _children(view.rootObject()))
        for name in ("river", "tree", "done"):
            _click(view, items[name])
        assert not answers and not items["done"].isEnabled()
        assert items["sun"].property("picked") and not items["river"].property("picked")
        _click(view, items["low"])
        _click(view, items["high"])
        assert not items["low"].property("picked") and items["high"].property("picked")
        assert items["done"].isEnabled()
        _click(view, items["done"])
        QTest.keyClick(view, Qt.Key.Key_Return)
        assert answers == [{"choices": ("tree", "sun"), "rating": "high", "text": {}}]


def test_keyboard_skips_disabled_and_preserves_multiline_text(qtbot):
    screen = _screen(
        _item("locked", "choice", (40, 24, 300, 80), "Unavailable", enabled=False),
        _item("word", "choice", (380, 24, 300, 80), "Tree"),
        _item("note", "input", (40, 126, 860, 340), "Why?", multiline=True, required=True),
        min_choices=1,
    )
    with _shown(qtbot, screen) as view:
        answers = []
        view.submitted.connect(answers.append)
        items = _named(view)
        assert items["word"].hasActiveFocus()
        QTest.keyClick(view, Qt.Key.Key_Space)
        assert items["word"].property("picked") and not items["done"].isEnabled()
        QTest.keyClick(view, Qt.Key.Key_Tab)
        assert items["input_note"].hasActiveFocus()
        for key in (Qt.Key.Key_A, Qt.Key.Key_Return, Qt.Key.Key_B):
            QTest.keyClick(view, key)
        assert items["input_note"].property("text") == "a\nb"
        QTest.keyClick(view, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
        assert items["word"].hasActiveFocus()
        QTest.keyClick(view, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
        assert items["done"].hasActiveFocus()
        QTest.keyClick(view, Qt.Key.Key_Return)
        assert answers == [{"choices": ("word",), "rating": None, "text": {"note": "a\nb"}}]


def test_escape_cancels_from_an_editor(qtbot):
    screen = _screen(_item("word", "input", (40, 100, 820, 146), "Which word?"))
    with _shown(qtbot, screen) as view:
        assert _named(view)["input_word"].hasActiveFocus()
        with qtbot.assertNotEmitted(view.submitted), qtbot.waitSignal(view.cancelled):
            QTest.keyClick(view, Qt.Key.Key_Escape)


@pytest.mark.parametrize("item", [
    _item("image", "image", (40, 40, 300, 200), image_key="unavailable"),
    _item("tiny", "choice", (40, 40, 36, 36), "1"),
    _item("bad", "instructions", (40, 40, 360, 80), "Hidden", style=Style(color="#122333")),
    _item("note", "input", (40, 40, 300, 54), "This leaves no room for input."),
    _item("prompt", "instructions", (40, 40, 180, 80), "A lengthy instruction. " * 20),
    _item("label", "heading", (40, 40, 600, 100), "Hello", style=Style(family="MissingFPVSFont")),
])
def test_reject_unusable_content_before_showing(qapp, item):
    with pytest.raises(ScreenFitError):
        ScreenView(_screen(item), mode="participant", size=QSize(800, 500), images={})


def test_letterboxed_pointer_and_custom_plain_text(qtbot):
    prompt = "<b>École</b> · 森 · بيت"
    style = Style(align="right", bold=False, color="#fcf1bd", size=24, line_height=1.25)
    screen = _screen(
        _item("prompt", "instructions", (40, 36, 580, 120), prompt, style=style),
        _item("first", "choice", (40, 216, 180, 88), "First"),
        _item("second", "choice", (256, 216, 180, 88), "Second"),
        min_choices=1, style=Style(family="Arial"),
    )
    with _shown(qtbot, screen, size=QSize(960, 500)) as view:
        items = _named(view)
        label = next(i for i in _children(items["prompt"]) if i.property("text"))
        assert label.property("text") == prompt
        assert label.property("font").family() == "Arial"
        assert label.property("font").pixelSize() == 20
        assert label.property("color").name() == "#fcf1bd"
        assert items["first"].x() == pytest.approx(80 + 40 * 5 / 6, abs=1)
        _click(view, items["first"])
        _click(view, items["second"])
        assert not items["first"].property("picked") and items["second"].property("picked")


def test_input_method_commits_raw_unicode_and_preserves_spaces(qtbot):
    screen = _screen(_item("name", "input", (40, 40, 800, 130), "Name", required=True))
    with _shown(qtbot, screen) as view:
        answers = []
        view.submitted.connect(answers.append)
        items = _named(view)
        for value in ("  ", "Ana 李"):
            assert not items["done"].isEnabled()
            event = QInputMethodEvent()
            event.setCommitString(value)
            QApplication.sendEvent(items["input_name"], event)
        assert items["done"].isEnabled()
        _click(view, items["done"])
        assert answers[0]["text"] == {"name": "  Ana 李"}


@pytest.mark.parametrize("size", [QSize(800, 500), QSize(960, 600)])
def test_component_demo_assets_layout_and_initial_pixels_match(qtbot, tmp_path, size):
    images = pictures(tmp_path)
    for page in examples():
        frames = []
        for mode in ("preview", "participant"):
            with _shown(qtbot, page, mode=mode, size=size, images=images) as view:
                frames.append(view.grabWindow())
                assert not frames[-1].isNull()
        assert frames[0] == frames[1]


@pytest.mark.parametrize("multiline", [True, False])
def test_editor_preserves_bold_and_visible_selection(qtbot, multiline):
    style = Style(fill="#ffffff", accent="#ffffff", color="#122333", bold=True)
    screen = _screen(_item("note", "input", (40, 100, 820, 170), "Why?",
                           multiline=multiline, style=style))
    with _shown(qtbot, screen) as view:
        field = _named(view)["input_note"]
        assert field.property("font").bold()
        selected = field.property("selectionColor")
        assert selected != QColor(style.fill)
        assert selected != field.property("selectedTextColor")
        QTest.keyClick(view, Qt.Key.Key_A)
        QTest.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        assert field.property("selectedText") == "a"


def test_hover_does_not_tint_the_picture(qtbot):
    color = QColor("#d13267")
    image = QImage(80, 80, QImage.Format.Format_RGB32)
    image.fill(color)
    page = _screen(_item("photo", "choice", (80, 80, 300, 250), image_key="photo"))
    with _shown(qtbot, page, images={"photo": image}) as view:
        item = _named(view)["photo"]
        point = _center(item)
        QTest.mouseMove(view, point.toPoint())
        _click(view, item)
        assert item.property("picked")
        frame = view.grabWindow()
        pixel = (point * (frame.width() / view.width())).toPoint()
        assert frame.pixelColor(pixel) == color
