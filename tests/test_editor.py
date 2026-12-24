from dataclasses import replace

import pytest
from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDoubleSpinBox

from encore.actions import Action
from encore.model import Event
from encore.ui.controller import State
from encore.ui.editor import _field_rect, _trash_rect
from encore.ui.timeline import describe, key_name
from test_ui import CLICK, app, control, record, settle, window  # noqa: F401 (fixtures)

LEFT = Qt.MouseButton.LeftButton
MACRO = [
    Event(0.0, "key", key="vk:87", pressed=True), Event(0.1, "key", key="vk:87"),
    Event(3.1, "button", x=5, y=5, button="left", pressed=True),
    Event(3.2, "button", x=5, y=5, button="left"),
    Event(5.2, "key", key="vk:69", pressed=True), Event(5.3, "key", key="vk:69"),
]


@pytest.fixture
def editor(window, control):  # noqa: F811
    control.current.events = list(MACRO)
    control.changed.emit()
    window.set_expanded(True)
    QTest.qWait(250)
    QTest.mouseClick(window.edit_button, LEFT)
    return window.editor


def texts(editor):
    model = editor.model
    return [model.data(model.index(i), Qt.ItemDataRole.AccessibleTextRole)
            for i in range(model.rowCount())]


def click_on(editor, row, area, **options):
    rect = area(editor.list.visualRect(editor.model.index(row)))
    QTest.mouseClick(editor.list.viewport(), LEFT, pos=rect.center(), **options)


def open_field(editor):
    return next((f for f in editor.list.viewport().findChildren(QDoubleSpinBox)
                 if not f.isHidden()), None)


def retype(editor, row, text):
    click_on(editor, row, _field_rect)
    field = open_field(editor)
    field.selectAll()
    QTest.keyClicks(field, text)
    return field


def test_opens_in_the_panel_and_goes_back(editor, window):  # noqa: F811
    assert window.pages.currentWidget() is editor and not window.tab_bar.isVisible()
    assert editor.list.hasFocus() and editor.list.selected_rows() == []
    assert texts(editor) == [
        "Tecla W, aos 0:00,0", "Esperar 3,0 s, aos 0:00,1", "Clique esquerdo, em 5, 5, aos 0:03,1",
        "Esperar 2,0 s, aos 0:03,2", "Tecla E, aos 0:05,2"]
    QTest.mouseClick(editor.back_button, LEFT)
    assert window.pages.currentIndex() == 0 and window.tab_bar.isVisible()


def test_button_needs_a_macro_and_an_idle_app(window, control):  # noqa: F811
    assert window.edit_button.isEnabled()
    control.toggle_play()
    assert not window.edit_button.isEnabled()
    control.player.finish()
    settle()
    control.confirm = lambda *question: True
    record(control)
    assert not window.edit_button.isEnabled()
    control.toggle_record()
    control.new_profile()
    assert not window.edit_button.isEnabled()


def test_delete_key_removes_the_selection_and_undo_restores(editor, control):  # noqa: F811
    QTest.keyClick(editor.list, Qt.Key.Key_Delete)
    assert control.current.events == MACRO  # nada escolhido, nada apagado
    editor.list.setCurrentIndex(editor.model.index(0))
    editor.list.selectionModel().select(
        editor.model.index(2), QItemSelectionModel.SelectionFlag.Select)
    assert editor.caption.text() == "2 ações selecionadas. Delete apaga todas"
    QTest.keyClick(editor.list, Qt.Key.Key_Delete)
    assert control.current.events == MACRO[4:]
    assert texts(editor) == ["Esperar 5,2 s, aos 0:00,0", "Tecla E, aos 0:05,2"]
    QTest.keyClick(editor.list, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert control.current.events == MACRO and not editor.undo_button.isEnabled()
    QTest.qWait(500)
    assert control.store.saved == [control.current.id]


def test_trash_button_removes_its_row_or_the_selection_it_is_in(editor, control):  # noqa: F811
    editor.list.setCurrentIndex(editor.model.index(0))
    click_on(editor, 2, _trash_rect)
    assert [e.t for e in control.current.events] == [0.0, 0.1, 5.2, 5.3]
    QTest.mouseClick(editor.undo_button, LEFT)
    editor.list.selectAll()
    click_on(editor, 2, _trash_rect)
    assert control.current.events == []


def test_deleting_everything_leaves_an_empty_profile(editor, window, control):  # noqa: F811
    editor.list.selectAll()
    QTest.keyClick(editor.list, Qt.Key.Key_Delete)
    assert control.current.events == [] and window.figure.text() == "Sem macro"
    assert window.pages.currentWidget() is editor and "Desfazer" in editor.caption.text()
    QTest.mouseClick(editor.undo_button, LEFT)
    assert control.current.events == MACRO
    editor.list.selectAll()
    QTest.keyClick(editor.list, Qt.Key.Key_Delete)
    QTest.mouseClick(editor.back_button, LEFT)
    assert not window.edit_button.isEnabled()


def test_wait_is_changed_in_the_row(editor, control):  # noqa: F811
    field = retype(editor, 1, "1,5")
    QTest.keyClick(field, Qt.Key.Key_Return)
    settle()
    assert [round(e.t, 6) for e in control.current.events] == [0, 0.1, 1.6, 1.7, 3.7, 3.8]
    assert texts(editor)[1] == "Esperar 1,5 s, aos 0:00,1" and open_field(editor) is None
    assert editor.list.hasFocus() and editor.list.currentIndex().row() == 1
    QTest.keyClick(editor.list, Qt.Key.Key_Return)  # pelo teclado
    QTest.keyClick(open_field(editor), Qt.Key.Key_Escape)
    editor.undo()
    assert control.current.events == MACRO


def test_duration_of_a_hold_is_changed_in_the_row(editor, control):  # noqa: F811
    events = [Event(0, "key", key="vk:87", pressed=True), Event(4.6, "key", key="vk:87"),
              *(replace(e, t=e.t + 5) for e in CLICK),
              Event(8, "key", key="vk:87", pressed=True), Event(8.1, "key", key="vk:87")]
    control.current.events = events
    editor.close_profile()
    editor.open_profile(control.current)

    def field_area(rect):
        return _field_rect(rect, "Segurar W por")

    for typed, end in (("2,5", 2.5), ("30", 8)):  # a segunda para no próximo W
        click_on(editor, 0, field_area)
        field = open_field(editor)
        field.selectAll()
        QTest.keyClicks(field, typed)
        QTest.keyClick(field, Qt.Key.Key_Return)
        settle()
        assert texts(editor)[0] == f"Segurar W por {end:.1f} s, aos 0:00,0".replace(".", ",")
        assert editor.list.selected_rows() == [0]
        assert [e.t for e in control.current.events if e.key != "vk:87"] == [5, 5.1]
    assert "de novo" in control.notices[-1][0]
    editor.undo()
    editor.undo()
    assert control.current.events is events


def test_undo_selects_the_action_that_was_edited(editor, control):  # noqa: F811
    editor.list.setCurrentIndex(editor.model.index(0))
    editor._move(0, 4)
    assert texts(editor)[editor.list.selected_rows()[0]].startswith("Tecla W")
    editor.undo()
    assert editor.list.selected_rows() == [0]
    settle()
    QTest.keyClick(editor.list, Qt.Key.Key_Delete)
    assert control.current.events[:4] == MACRO[2:]


def test_opening_the_field_without_typing_changes_nothing(editor, control):  # noqa: F811
    click_on(editor, 1, _field_rect)
    editor.commit()
    assert control.current.events is editor._events and not editor.undo_button.isEnabled()
    assert control.current.events == MACRO


@pytest.mark.parametrize("leave", ["back", "switch", "play", "close", "collapse"])
def test_time_being_typed_is_not_lost(editor, window, control, leave):  # noqa: F811
    edited, other = control.profiles
    retype(editor, 1, "1")
    if leave == "back":
        QTest.mouseClick(editor.back_button, LEFT)
    elif leave == "switch":
        control.select(other.id)
        assert window.pages.currentIndex() == 0 and other.events == CLICK
    elif leave == "play":
        control.hub.press("f9")
        settle()
        played = control.player.playing
        control.player.finish()
        settle()
        assert window.pages.currentWidget() is editor and editor.undo_button.isEnabled()
        assert played[2].t == pytest.approx(1.1)
    elif leave == "close":
        window.close()
    else:
        window.set_expanded(False)
        QTest.qWait(250)
    assert edited.events[2].t == pytest.approx(1.1)
    QTest.qWait(450)
    assert edited.id in control.store.saved
    assert control._unsaved == {}


@pytest.mark.parametrize("area", [_trash_rect, lambda rect: rect])
def test_click_that_confirms_a_vanishing_wait_does_nothing_else(editor, control, area):  # noqa: F811
    retype(editor, 1, "0,1")
    click_on(editor, 2, area)
    assert [round(e.t, 6) for e in control.current.events] == [0, 0.1, 0.2, 0.3, 2.3, 2.4]
    assert editor.list.selected_rows() == []
    QTest.keyClick(editor.list, Qt.Key.Key_Delete)
    assert len(control.current.events) == 6
    settle()
    click_on(editor, 1, _trash_rect)  # o próximo clique já vale
    assert texts(editor)[0].startswith("Tecla W") and len(control.current.events) == 4


def test_trash_works_at_once_when_the_rows_stay(editor, control):  # noqa: F811
    retype(editor, 1, "1")
    click_on(editor, 2, _trash_rect)
    assert [round(e.t, 6) for e in control.current.events] == [0, 0.1, 3.2, 3.3]


def test_enter_on_a_vanishing_wait_leaves_nothing_selected(editor, control):  # noqa: F811
    QTest.keyClick(retype(editor, 1, "0,1"), Qt.Key.Key_Return)
    settle()
    QTest.keyClick(editor.list, Qt.Key.Key_Delete)
    assert len(control.current.events) == 6


def test_double_click_on_the_trash_deletes_one(editor, control):  # noqa: F811
    rect = _trash_rect(editor.list.visualRect(editor.model.index(0)))
    QTest.mouseClick(editor.list.viewport(), LEFT, pos=rect.center())
    QTest.mouseDClick(editor.list.viewport(), LEFT, pos=rect.center())
    assert control.current.events == MACRO[2:] and open_field(editor) is None


def test_edit_above_the_format_limit_is_refused(editor, control, monkeypatch):  # noqa: F811
    events = [Event(0, "relative", dx=1), *(replace(e, t=e.t + 3) for e in CLICK)]
    control.current.events = events
    editor.close_profile()
    editor.open_profile(control.current)
    monkeypatch.setattr("encore.ui.editor.MAX_EVENTS", 2)
    QTest.keyClick(retype(editor, 1, "0,1"), Qt.Key.Key_Return)
    settle()
    assert control.current.events is events and not editor.undo_button.isEnabled()
    text, error = control.notices[-1]
    assert "tamanho máximo" in text and error


def test_recording_over_the_macro_closes_the_editor(editor, window, control):  # noqa: F811
    control.confirm = lambda *question: True
    record(control)
    control.recorder.events = list(CLICK)
    control.toggle_record()
    assert control.state is State.IDLE and control.current.events == CLICK
    assert window.pages.currentIndex() == 0


def test_new_profile_from_the_bar_leaves_the_editor(editor, window, control):  # noqa: F811
    window._new_profile()
    assert window.pages.currentIndex() == 0 and window.tab_bar.isVisible()
    assert control.current.name == "Macro 1"


def test_long_text_does_not_widen_the_editor(editor):  # noqa: F811
    editor.caption.setText("largura " * 60)
    settle()
    assert editor.timeline.width() <= editor.width()


def test_names():
    assert [key_name(k) for k in ("vk:87", "shift_l", "ctrl_r", "alt_gr", "cmd", "space", "f5")] == [
        "W", "Shift", "Ctrl", "Alt Gr", "Windows", "Espaço", "F5"]

    def text(kind, end, name="", **more):
        return " ".join(part for part in describe(Action(0, kind, 0, end, name, **more))[1:] if part)

    assert text("key", 1.2, "vk:87") == "Segurar W por 1,2 s"
    assert text("button", 1.2, "right", x=3, y=4) == "Segurar botão direito por 1,2 s em 3, 4"
    assert text("button", 0.1, "x1") == "Clique lateral 1 em 0, 0"
    assert text("drag", 1, "left") == "Arrastar"
    assert text("scroll", 1, "down") == "Rolar para baixo"
    assert text("turn", 0.1) == "Girar a câmera"
    held = (("key", "vk:87"), ("button", "right"))
    assert text("wait", 1, held=held) == "Esperar segurando W + botão direito"


def test_large_macro_stays_virtual(editor, control):  # noqa: F811
    events = [Event(i * 0.4, "key", key="vk:69", pressed=i % 2 == 0) for i in range(300_000)]
    control.current.events = events
    editor.close_profile()
    editor.open_profile(control.current)
    assert editor.model.rowCount() == 150_000
    editor.list.scrollToBottom()
    QApplication.processEvents()
    assert editor.list.indexAt(editor.list.viewport().rect().center()).row() > 149_900
    assert len(editor.list.viewport().children()) < 5
