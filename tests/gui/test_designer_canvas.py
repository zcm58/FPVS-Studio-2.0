"""Edit a scaled synthetic screen through its visible interaction overlay."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QVBoxLayout

from fpvs_studio.core.participant_screen import Box, Element
from fpvs_studio.gui.designer_canvas import DesignerCanvas

_LEFT = Qt.MouseButton.LeftButton
_NONE = Qt.KeyboardModifier.NoModifier
_SHIFT = Qt.KeyboardModifier.ShiftModifier
_ALT = Qt.KeyboardModifier.AltModifier


def _element(key, x, y, *, layer=0, panel=False):
    return Element(
        id=key, kind="panel" if panel else "heading", text="" if panel else "Title",
        box=Box(x=x, y=y, width=240, height=120), layer=layer,
    )


def _open(qtbot, width=960):
    dialog = QDialog()
    qtbot.addWidget(dialog)
    layout = QVBoxLayout(dialog)
    canvas = DesignerCanvas(dialog)
    canvas.setFixedSize(width, width * 5 // 8)
    layout.addWidget(canvas)
    apply = QPushButton("Apply", dialog)
    apply.setDefault(True)
    apply.clicked.connect(dialog.accept)
    layout.addWidget(apply)
    canvas.set_scene(960, 600, (_element("a", 120, 120),), "a")
    dialog.show()
    dialog.activateWindow()
    canvas.setFocus()
    qtbot.waitUntil(canvas.hasFocus)
    return dialog, canvas, apply


def _moves(canvas):
    changes, commits = [], []
    canvas.changing.connect(lambda key, box: changes.append((key, box)))
    canvas.moved.connect(lambda key, box: commits.append((key, box)))
    return changes, commits


def _move(canvas, point, modifiers=_NONE):
    # QTest.mouseMove cannot carry Alt and can coalesce native move events.
    event = QMouseEvent(
        QEvent.Type.MouseMove, point.toPointF(), canvas.mapToGlobal(point).toPointF(),
        Qt.MouseButton.NoButton, _LEFT, modifiers,
    )
    QApplication.sendEvent(canvas, event)


def _drag(canvas, start, end, modifiers=_NONE):
    QTest.mousePress(canvas, _LEFT, modifiers, start)
    _move(canvas, end, modifiers)
    QTest.mouseRelease(canvas, _LEFT, modifiers, end)


@pytest.mark.parametrize("width", [800, 960], ids=["minimum", "default"])
def test_scaled_move_is_live_then_commits_once(qtbot, width):
    dialog, canvas, _ = _open(qtbot, width)
    canvas.show_grid = True
    canvas.snap = False
    changes, commits = _moves(canvas)
    start = QPoint(width // 4, width * 3 // 16)
    end = start + QPoint(width // 8, width // 16)
    QTest.mousePress(canvas, _LEFT, _NONE, start)
    _move(canvas, end)
    expected = [("a", Box(x=240, y=180, width=240, height=120))]
    assert changes == expected and not commits
    QTest.mouseRelease(canvas, _LEFT, _NONE, end)
    assert commits == changes == expected
    _drag(canvas, end, end + QPoint(1, 1))
    assert commits == changes == expected


@pytest.mark.parametrize("x, y", [
    (120, 120), (240, 120), (360, 120), (120, 180),
    (360, 180), (120, 240), (240, 240), (360, 240),
])
def test_handles_keep_opposite_edges_fixed(qtbot, x, y):
    dialog, canvas, _ = _open(qtbot)
    _, commits = _moves(canvas)
    _drag(canvas, QPoint(x, y), QPoint(x + 30, y + 15), _ALT)
    assert commits == [("a", Box(
        x=150 if x == 120 else 120, y=135 if y == 120 else 120,
        width={120: 210, 240: 240, 360: 270}[x],
        height={120: 105, 180: 120, 240: 135}[y],
    ))]


def test_resize_cannot_invert_or_pass_board_edges(qtbot):
    dialog, canvas, _ = _open(qtbot)
    _, commits = _moves(canvas)
    _drag(canvas, QPoint(360, 240), QPoint(42, 35))
    assert commits[-1][1] == Box(x=120, y=120, width=24, height=24)
    _drag(canvas, QPoint(120, 120), QPoint(-30, -20))
    assert commits[-1][1] == Box(x=0, y=0, width=144, height=144)


@pytest.mark.parametrize("x, expected", [
    (29, 32), (197, 200), (357, 360), (411, 413), (716, 720),
])
def test_snap_to_margin_grid_center_neighbor_and_edge(qtbot, x, expected):
    dialog, canvas, _ = _open(qtbot)
    canvas.set_scene(960, 600, (_element("a", 120, 120), _element("b", 413, 400)), "a")
    _, commits = _moves(canvas)
    _drag(canvas, QPoint(240, 180), QPoint(x + 120, 180))
    assert commits[-1][1].x == expected
    _drag(canvas, QPoint(expected + 120, 180), QPoint(269, 180), _ALT)
    assert commits[-1][1].x == 149


def test_escape_restores_preview_and_does_not_close_dialog(qtbot):
    dialog, canvas, _ = _open(qtbot)
    changes, commits = _moves(canvas)
    QTest.mousePress(canvas, _LEFT, _NONE, QPoint(240, 180))
    _move(canvas, QPoint(510, 330))
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    QTest.mouseRelease(canvas, _LEFT, _NONE, QPoint(510, 330))
    assert len(changes) == 2 and changes[0] != changes[1]
    assert changes[-1] == ("a", Box(x=120, y=120, width=240, height=120))
    assert not commits and dialog.isVisible()


def test_layer_selection_keyboard_edits_and_focus_exit(qtbot):
    dialog, canvas, apply = _open(qtbot)
    selected, deleted = [], []
    canvas.selected.connect(selected.append)
    canvas.deleted.connect(deleted.append)
    _, commits = _moves(canvas)
    canvas.set_scene(960, 600, (
        _element("first", 120, 120, layer=2), _element("second", 120, 120, layer=2),
        _element("under", 120, 120), _element("panel", 120, 120, layer=3, panel=True),
    ), None)
    assert not selected and not commits
    QTest.mouseClick(canvas, _LEFT, _NONE, QPoint(240, 180))
    assert selected == ["second"]
    QTest.keyClick(canvas, Qt.Key.Key_Delete)
    assert not deleted
    QTest.keyClick(canvas, Qt.Key.Key_Right)
    QTest.keyClick(canvas, Qt.Key.Key_Up, _SHIFT)
    assert commits[-1] == ("second", Box(x=121, y=110, width=240, height=120))
    QTest.keyClick(canvas, Qt.Key.Key_Tab)
    QTest.keyClick(canvas, Qt.Key.Key_Delete)
    assert deleted == ["panel"]
    QTest.keyClick(canvas, Qt.Key.Key_Tab, _SHIFT)
    assert selected[-2:] == ["panel", "second"]
    QTest.mouseClick(canvas, _LEFT, _NONE, QPoint(870, 440))
    assert selected[-1] == ""
    QTest.keyClick(canvas, Qt.Key.Key_Return)
    assert dialog.isVisible()
    QTest.keyClick(canvas, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
    assert apply.hasFocus()
