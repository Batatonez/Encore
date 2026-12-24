import random
import time

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from encore.ui import style
from test_actions import check, click, key, tap, turn
from test_editor import MACRO, editor, retype  # noqa: F401 (fixture)
from test_ui import app, control, window  # noqa: F401 (fixtures)

LEFT = Qt.MouseButton.LeftButton
SHIFT = Qt.KeyboardModifier.ShiftModifier
HOLD = [key(1, "vk:87"), key(2, "shift_l"), key(3, "shift_l", False), key(5, "vk:87", False),
        *click(6), turn(7), turn(8), key(9, "vk:87"), key(10, "vk:87", False)]


def load(editor, events):  # noqa: F811
    editor.controller.current.events = events
    editor.close_profile()
    editor.window()._open_editor()
    QTest.qWait(1)
    return editor.timeline


def ids(editor, kind):  # noqa: F811
    return [a.id for a in editor._timeline.actions if a.kind == kind]


def spot(view, id, edge=False):
    block = view._block(view._actions[id])
    return QPoint(round(block.right() - 2 if edge else block.center().x()), round(block.center().y()))


def drag(view, start, pixels):
    QTest.qWait(1)  # um clique no mesmo instante de uma edição só a confirma
    QTest.mousePress(view, LEFT, pos=start)
    QTest.mouseMove(view, start + QPoint(pixels // 2, 0))
    QTest.mouseMove(view, start + QPoint(pixels, 0))
    QTest.mouseRelease(view, LEFT, pos=start + QPoint(pixels, 0))


def wheel(view, delta, modifiers=Qt.KeyboardModifier.NoModifier):
    position = QPointF(300, 80)
    QApplication.sendEvent(view, QWheelEvent(
        position, view.mapToGlobal(position), QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
        modifiers, Qt.ScrollPhase.NoScrollPhase, False))


def test_blocks_follow_time_and_held_keys_do_not_overlap(editor):  # noqa: F811
    view = load(editor, HOLD)
    first, shift, second = (view._block(view._actions[id]) for id in ids(editor, "key"))
    assert first.width() == pytest.approx(4 * view._zoom) and first.left() < shift.left()
    assert not first.intersects(shift) and first.top() == second.top()
    assert [name for name, _, _ in view._tracks] == ["Teclas", "Mouse", "Câmera"]
    assert view._x(10) <= view.width() - 20  # abriu com o macro inteiro


def test_selection_goes_both_ways(editor):  # noqa: F811
    view = load(editor, [e for i in range(40) for e in tap(i * 2)])
    keys = ids(editor, "key")
    QTest.mouseClick(view, LEFT, pos=spot(view, keys[8]))
    assert editor.list.selected_rows() == [keys[8]]
    row = editor.list.visualRect(editor.model.index(keys[8]))
    assert editor.list.viewport().rect().contains(row)
    editor.list.setCurrentIndex(editor.model.index(keys[35]))
    assert view._selected == {keys[35]} and view._left < 70 < view._left + view._span()
    block = view._block(view._actions[keys[35]])
    assert view.grab().toImage().pixelColor(block.center().toPoint() + QPoint(1, 0)) == QColor(style.ACCENT)
    wait = ids(editor, "wait")[34]
    QTest.mouseClick(view, LEFT, pos=QPoint(round(view._x(69)), spot(view, keys[35]).y()))
    assert editor.list.selected_rows() == [wait]


def test_a_click_or_a_shaky_click_edits_nothing(editor, control):  # noqa: F811
    view = load(editor, HOLD)
    for pixels in (0, 3):
        drag(view, spot(view, ids(editor, "key")[0]), pixels)
    assert control.current.events is HOLD and not editor.undo_button.isEnabled()


def test_dragging_a_block_changes_only_its_moment(editor, control):  # noqa: F811
    view = load(editor, HOLD)
    clicked = ids(editor, "button")[0]
    drag(view, spot(view, clicked), round(2.5 * view._zoom))
    presses = [e.t for e in control.current.events if e.kind == "button"]
    assert presses == pytest.approx([8.5, 8.6], abs=0.03)
    assert [e for e in control.current.events if e.kind == "key"] == [e for e in HOLD if e.kind == "key"]
    assert editor._timeline.actions[editor.list.selected_rows()[0]].kind == "button"
    QTest.keyClick(view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert control.current.events is HOLD


def test_dragging_the_edge_changes_the_duration_up_to_the_next_press(editor, control):  # noqa: F811
    view = load(editor, HOLD)
    held = ids(editor, "key")[0]
    drag(view, spot(view, held, edge=True), round(1.5 * view._zoom))
    assert editor._timeline.actions[held].seconds == pytest.approx(5.5, abs=0.03)
    drag(view, spot(view, held, edge=True), 5000)
    assert editor._timeline.actions[held].end == 9
    check(control.current.events)


def test_new_time_is_shown_while_dragging_and_escape_gives_up(editor, control):  # noqa: F811
    view = load(editor, HOLD)
    start = spot(view, ids(editor, "turn")[0])
    before = view.grab().toImage()
    QTest.mousePress(view, LEFT, pos=start)
    QTest.mouseMove(view, start + QPoint(40, 0))
    assert view._preview[0] == pytest.approx(7 + 40 / view._zoom, abs=0.01)
    assert view.grab().toImage() != before and control.current.events is HOLD
    QTest.keyClick(view, Qt.Key.Key_Escape)
    QTest.mouseRelease(view, LEFT, pos=start + QPoint(40, 0))
    assert control.current.events is HOLD


def test_drag_past_the_edge_scrolls(editor, control):  # noqa: F811
    view = load(editor, HOLD)
    start = spot(view, ids(editor, "key")[2])
    QTest.mousePress(view, LEFT, pos=start)
    QTest.mouseMove(view, QPoint(view.width() + 30, start.y()))
    QTest.qWait(200)
    assert view._left > 0
    QTest.mouseRelease(view, LEFT, pos=QPoint(view.width() + 30, start.y()))
    assert control.current.events[-1].t > 11 and not view._edge_timer.isActive()


def test_playing_applies_the_drag_in_progress(editor, control):  # noqa: F811
    view = load(editor, HOLD)
    start = spot(view, ids(editor, "button")[0])
    QTest.mousePress(view, LEFT, pos=start)
    QTest.mouseMove(view, start + QPoint(20, 0))
    control.toggle_play()
    assert control.player.playing is control.current.events is not HOLD
    assert view._drag is None


def test_click_that_confirms_the_typed_time_does_not_drag(editor, control):  # noqa: F811
    view = load(editor, [*tap(0, "a"), *tap(3.1, "b"), *tap(6.2, "c")])
    start = spot(view, ids(editor, "key")[1])
    retype(editor, 1, "0,1")
    QTest.mousePress(view, LEFT, pos=start)
    QTest.mouseMove(view, start + QPoint(60, 0))
    QTest.mouseRelease(view, LEFT, pos=start + QPoint(60, 0))
    assert [e.t for e in control.current.events] == pytest.approx([0, 0.1, 0.2, 0.3, 3.3, 3.4])
    assert len(editor._undo) == 1


@pytest.mark.parametrize("where", ["timeline", "list"])
def test_click_with_an_arrow_held_only_confirms(editor, control, where):  # noqa: F811
    view = load(editor, [*tap(0, "a"), *tap(0.15, "b"), *tap(0.3, "c")])
    editor.list.setCurrentIndex(editor.model.index(0))
    view.setFocus()
    for _ in range(5):
        QTest.keyPress(view, Qt.Key.Key_Right)
    if where == "timeline":
        QTest.mouseClick(view, LEFT, pos=spot(view, 1))
    else:
        editor.list.setFocus()
        QTest.mouseClick(editor.list.viewport(), LEFT, pos=editor.list.visualRect(
            editor.model.index(0)).center())
    assert [e.key for e in control.current.events] == ["b", "b", "c", "c", "a", "a"]
    assert [editor._timeline.actions[i].name for i in editor.list.selected_rows()] == ["a"]
    QTest.qWait(20)
    QTest.mouseClick(view, LEFT, pos=spot(view, 0))  # o próximo já vale
    assert editor.list.selected_rows() == [0]


def test_deleting_the_profile_during_a_drag_does_not_save_it_again(editor, control):  # noqa: F811
    view = load(editor, HOLD)
    deleted = control.current
    start = spot(view, ids(editor, "button")[0])
    QTest.mousePress(view, LEFT, pos=start)
    QTest.mouseMove(view, start + QPoint(40, 0))
    control.confirm = lambda *question: True
    control.delete_profile()
    QTest.mouseRelease(view, LEFT, pos=start + QPoint(40, 0))
    QTest.qWait(500)
    assert deleted.id in control.store.deleted and deleted.id not in control.store.saved
    assert deleted.events is HOLD and control._unsaved == {}


def test_removed_profile_refuses_an_edit(editor, control):  # noqa: F811
    load(editor, HOLD)
    control.profiles.remove(control.current)
    editor._move(ids(editor, "button")[0], 8)
    assert editor._profile.events is HOLD and control._unsaved == {}


@pytest.mark.parametrize("lost", [QEvent.Type.UngrabMouse, QEvent.Type.Hide, "focus", "released"])
def test_losing_the_mouse_gives_up_the_drag(editor, control, lost):  # noqa: F811
    view = load(editor, HOLD)
    start = spot(view, ids(editor, "button")[0])
    QTest.mousePress(view, LEFT, pos=start)
    QTest.mouseMove(view, QPoint(view.width() + 30, start.y()))
    assert view._edge_timer.isActive()
    if lost == "focus":
        editor.list.setFocus()
    elif lost == "released":
        position = QPointF(start)
        QApplication.sendEvent(view, QMouseEvent(
            QEvent.Type.MouseMove, position, view.mapToGlobal(position), Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    else:
        QApplication.sendEvent(view, QEvent(lost))
    assert view._drag is None and view._preview is None and not view._edge_timer.isActive()
    assert view.cursor().shape() == Qt.CursorShape.ArrowCursor
    assert control.current.events is HOLD


def test_keyboard_edits_in_one_undo_step(editor, control):  # noqa: F811
    view = load(editor, HOLD)
    view.setFocus()
    QTest.keyClick(view, Qt.Key.Key_Down)
    QTest.keyClick(view, Qt.Key.Key_Down)
    held = ids(editor, "key")[0]
    assert editor.list.selected_rows() == [held]
    for _ in range(3):  # tecla mantida apertada
        QTest.keyPress(view, Qt.Key.Key_Right)
    QTest.keyRelease(view, Qt.Key.Key_Right)
    assert control.current.events[0].t == 1.3 and len(editor._undo) == 1
    QTest.keyClick(view, Qt.Key.Key_Left, SHIFT)
    assert editor._timeline.actions[held].seconds == pytest.approx(3.9)
    editor.undo()
    editor.undo()
    assert control.current.events is HOLD
    QTest.keyClick(view, Qt.Key.Key_Delete)
    assert sum(e.key == "vk:87" for e in control.current.events) == 2


def test_zoom_and_scroll(editor):  # noqa: F811
    view = load(editor, HOLD)
    assert not view.zoom_out.isEnabled() and not view.bar.isVisible()
    under = view._time(300)
    zoom = view._zoom
    wheel(view, 360, Qt.KeyboardModifier.ControlModifier)
    assert view._zoom > zoom and view._time(300) == pytest.approx(under)
    assert view.bar.isVisible()
    left = view._left
    wheel(view, -120)
    assert view._left > left
    view.bar.setValue(0)
    assert view._left == 0
    for _ in range(20):
        QTest.mouseClick(view.zoom_out, LEFT)
    assert view._zoom == zoom
    for _ in range(20):
        QTest.mouseClick(view.zoom_in, LEFT)
    assert not view.zoom_in.isEnabled()


def test_low_screen_scrolls_and_keeps_the_list(editor, window, monkeypatch):  # noqa: F811
    monkeypatch.setattr(window, "_screen_area", lambda: QRect(0, 0, 853, 350))
    window._settle()
    QTest.qWait(50)
    assert window.height() <= 350 and editor.list.height() >= 120
    monkeypatch.setattr(window, "_screen_area", lambda: QRect(0, 0, 1920, 1040))
    window._settle()
    QTest.qWait(50)
    assert editor.list.height() >= 240  # seis linhas


def test_random_drags_with_the_mouse_and_undo(editor, control):  # noqa: F811
    choose = random.Random(3)
    view = load(editor, HOLD)
    for _ in range(60):
        view._zoom_by(choose.choice([0.5, 1, 2]))
        shown = [a for a in view._actions if a.kind != "wait"
                 and view._left <= a.start and a.end <= view._left + view._span()]
        if shown:
            drag(view, spot(view, choose.choice(shown).id, choose.random() < 0.5),
                 choose.randint(-250, 250))
        events = control.current.events
        check(events)
        assert events[0].t >= 0 and sum(e.dx for e in events) == 10
        assert [e.key for e in events if e.key == "vk:87"] == ["vk:87"] * 4
    assert len(editor._undo) > 30
    while editor.undo_button.isEnabled():
        editor.undo()
    assert control.current.events is HOLD


def test_empty_macro(editor, control):  # noqa: F811
    view = load(editor, list(MACRO))
    editor.list.selectAll()
    QTest.keyClick(view, Qt.Key.Key_Delete)
    assert control.current.events == []
    view.grab()
    QTest.keyClick(view, Qt.Key.Key_Down)
    QTest.keyClick(view, Qt.Key.Key_Right)
    QTest.mouseClick(view, LEFT, pos=QPoint(200, 60))
    editor.undo()
    assert control.current.events == MACRO


def test_large_macro_draws_and_edits_fast(editor, control):  # noqa: F811
    events = [e for i in range(75_000) for e in (
        *tap(i * 0.8, "vk:69"), turn(i * 0.8 + 0.2), turn(i * 0.8 + 0.25))]
    view = load(editor, events)
    for zoom in (0, 0.5, 10, 100):  # do macro inteiro num quadro até poucos segundos
        view._set_view(1000, zoom)
        view.grab()
        started = time.perf_counter()
        for _ in range(5):
            view.grab()
        assert (time.perf_counter() - started) / 5 < 0.05
    start = spot(view, next(a.id for a in view._actions if a.kind == "key" and a.start > view._left + 1))
    QTest.mousePress(view, LEFT, pos=start)
    QTest.mouseMove(view, start + QPoint(30, 0))
    started = time.perf_counter()
    QTest.mouseRelease(view, LEFT, pos=start + QPoint(30, 0))
    took = time.perf_counter() - started
    assert control.current.events is not events
    assert took < 1.5  # folga para a máquina de testes; aqui leva cerca de 0,7 s
