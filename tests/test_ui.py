import gc
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QDeadlineTimer, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMenu, QWidget

from encore.model import Event, Playback, Profile, Settings, Step
from encore.player import Player
from encore.store import Store, forget_profile
from encore.ui import style
from encore.ui import app as ui_app
from encore.ui.app import prepare
from encore.ui.controller import Controller, State, format_hotkey
from encore.ui.widgets import ConfirmDialog, format_time
from encore.ui.window import BAR_HEIGHT, PANEL_HEIGHT, Window

CLICK = [Event(0.0, "button", x=5, y=5, button="left", pressed=True),
         Event(0.1, "button", x=5, y=5, button="left", pressed=False)]


class FakeStore:
    def __init__(self, profiles):
        self.profiles = profiles
        self.settings = Settings()
        self.broken = []
        self.settings_invalid = False
        self.saved = []
        self.deleted = []
        self.fail = False

    def list_profiles(self):
        return list(self.profiles)

    def load_settings(self):
        return self.settings

    def save_settings(self, s):
        pass

    def save_profile(self, p):
        if self.fail:
            raise OSError("disco cheio")
        self.saved.append(p.id)

    def delete_profile(self, id, profiles):
        for profile in profiles:
            forget_profile(profile, id)
        self.deleted.append(id)

    def import_profile(self, path):
        raise ValueError("Formato de perfil inválido")

    def export_profile(self, p, path):
        raise OSError("sem permissão")


class FakeRecorder:
    def __init__(self):
        self.active = False
        self.events = []
        self.fed = []
        self.dropped = None
        self.cut = None

    def start(self):
        self.active = True
        self.cut = None

    def feed(self, event_sem_tempo):
        self.fed.append((event_sem_tempo, threading.current_thread()))
        return len(self.fed)

    def stop(self, drop_last_click=False):
        self.active = False
        self.dropped = drop_last_click
        return self.events


class FakeHub:
    def __init__(self, on_event, on_hotkey):
        self.on_event, self.on_hotkey = on_event, on_hotkey
        self.hotkeys = []
        self.emergency = ""
        self.capture = None
        self.running = False
        self.error = None
        self.calls = []

    def start(self):
        self.calls.append("start")
        if self.error:
            raise self.error
        self.running = True

    def stop(self):
        self.calls.append("stop")
        self.running = False
        self.capture = None

    def start_motion(self):
        self.calls.append("start_motion")

    def stop_motion(self):
        self.calls.append("stop_motion")

    def set_hotkeys(self, hotkeys, emergency=""):
        self.hotkeys, self.emergency = hotkeys, emergency

    def capture_hotkey(self, callback):
        self.capture = callback

    def cancel_capture(self):
        self.capture = None

    def press(self, combo):
        """Aperta em outra thread, como o pynput. A emergência passa por cima da captura."""
        if combo == self.emergency:
            run_in_thread(self.on_hotkey, combo)
        elif self.capture:
            capture, self.capture = self.capture, None
            run_in_thread(capture, combo)
        elif combo in self.hotkeys:
            run_in_thread(self.on_hotkey, combo)


class FakePlayer:
    """stop() só sinaliza; on_finish vem de outra thread."""

    stuck = False  # não termina quando mandam parar

    def __init__(self, on_progress, on_finish):
        self.on_progress, self.on_finish = on_progress, on_finish
        self.playing = None
        self.calls = []

    def play(self, events, playback, start_profile=None, steps=(), keep=None):
        self.calls.append("play")
        self.steps = steps
        self.position = (0, 1)
        self.playing = events
        self.playback = playback
        self.start_profile = start_profile

    @property
    def active(self):
        return self.playing is not None

    def stop(self):
        self.calls.append("stop")
        if self.playing is not None and not self.stuck:
            self.finish()

    def finish(self, error=None):
        self.playing = None
        run_in_thread(self.on_finish, error)

    released = {}

    def let_go(self, holding):
        self.calls.append("let_go")

    def wait(self, timeout=None):
        assert threading.current_thread() is threading.main_thread()
        self.calls.append("wait")


def run_in_thread(target, *args):
    thread = threading.Thread(target=target, args=args)
    thread.start()
    thread.join()


def make_controller(profiles):
    return Controller(FakeStore(profiles), FakeRecorder(), FakeHub, FakePlayer)


def profile(number, name, hotkey="", events=CLICK):
    return Profile(name, f"{number:032x}", hotkey, Playback(), list(events))


@pytest.fixture(scope="module")
def app():
    app = QApplication.instance() or QApplication([])
    prepare(app)
    return app


@pytest.fixture
def control(app):
    controller = make_controller([profile(1, "Login", "f6"), profile(2, "Pedidos", "f7")])
    controller.notices = []
    controller.questions = []
    controller.answer = True
    controller.notice.connect(lambda text, error: controller.notices.append((text, error)))
    controller.confirm = lambda *question: controller.questions.append(question) or controller.answer
    controller.start()
    yield controller
    controller.shutdown()


def settle():
    QTest.qWait(20)


def record(control):
    control.toggle_record()
    while control.state is State.COUNTDOWN:
        control._tick()


def test_record_flow_counts_down_and_saves(control):
    control.toggle_record()
    assert (control.state, control.count_left) == (State.COUNTDOWN, 3)
    control._tick()
    assert control.count_left == 2 and not control.recorder.active
    control._tick()
    control._tick()
    assert control.state is State.RECORDING and control.recorder.active
    control.recorder.events = new = [Event(0.0, "move", x=1)]
    control.toggle_record(by_click=True)
    assert control.state is State.IDLE
    assert control.recorder.dropped is True
    assert control.current.events == new
    assert control.store.saved == [control.current.id]


def test_hotkey_stops_recording_without_dropping_click(control):
    record(control)
    control.recorder.events = CLICK
    control.hub.press("f8")
    settle()
    assert control.state is State.IDLE and control.recorder.dropped is False


def test_events_are_fed_on_the_hub_thread(control):
    record(control)
    run_in_thread(control.hub.on_event, CLICK[0])
    event, thread = control.recorder.fed[0]
    assert event is CLICK[0] and thread is not threading.main_thread()


def test_no_countdown_starts_at_once(control):
    control.settings.countdown = 0
    control.toggle_record()
    assert control.state is State.RECORDING


def test_overwrite_needs_confirmation(control):
    control.answer = False
    control.toggle_record()
    assert len(control.questions) == 1
    assert control.state is State.IDLE and control.current.events == CLICK


def test_overwrite_is_dropped_if_playback_started_during_the_question(control):
    control.confirm = lambda *question: control.toggle_play() or True
    control.toggle_record()
    assert control.state is State.PLAYING


def test_empty_profile_records_without_question(control):
    control.new_profile()
    control.toggle_record()
    assert control.questions == [] and control.state is State.COUNTDOWN


@pytest.mark.parametrize("key", ["f8", "f10"])
def test_cancelled_countdown_keeps_macro(control, key):
    control.toggle_record()
    control.hub.press(key)
    settle()
    assert control.state is State.IDLE and control.current.events == CLICK
    assert not control._countdown.isActive()


def test_empty_recording_keeps_macro(control):
    record(control)
    control.toggle_record()
    assert control.current.events == CLICK and control.store.saved == []
    assert "Nada foi gravado" in control.notices[-1][0]


def test_recording_without_profile_creates_one(app):
    control = make_controller([])
    control.start()
    record(control)
    assert control.profiles == [] and control.shown_name == "Macro 1"
    control.toggle_record()
    assert control.profiles == []
    record(control)
    control.recorder.events = CLICK
    control.toggle_record()
    assert [p.name for p in control.profiles] == ["Macro 1"]
    control.new_profile()
    assert control.current.name == "Macro 2"
    control.shutdown()


def test_play_and_finish(control):
    control.toggle_play()
    assert control.state is State.PLAYING and control.player.playing == CLICK
    run_in_thread(control.player.on_progress, 4)
    settle()
    assert control.cycle == 4
    control.toggle_record()
    assert control.state is State.PLAYING
    control.player.finish()
    settle()
    assert control.state is State.IDLE


def test_playback_error_is_shown(control):
    control.toggle_play()
    control.player.finish(OSError("entrada bloqueada"))
    settle()
    assert control.state is State.IDLE
    text, error = control.notices[-1]
    assert "entrada bloqueada" in text and error


def test_play_without_macro(control):
    control.new_profile()
    control.toggle_play()
    assert control.state is State.IDLE and control.player.playing is None
    assert "ainda não tem macro" in control.notices[-1][0]


def test_play_without_hub_is_refused_but_stopping_is_allowed(control):
    control._hub_ok = False
    control.toggle_play()
    assert control.state is State.IDLE and control.player.playing is None
    assert control.notices[-1] == ("Sem acesso ao mouse e ao teclado. Feche e abra o Encore", True)

    control.state = State.PLAYING
    control.toggle_play()
    assert control.player.calls[-1] == "stop"


def test_play_is_refused_while_recording(control):
    record(control)
    control.hub.press("f9")
    control.hub.press("f7")
    settle()
    assert control.state is State.RECORDING and control.player.playing is None


def test_profile_hotkey_selects_plays_and_stops(control):
    control.hub.press("f7")
    settle()
    assert control.current.name == "Pedidos" and control.state is State.PLAYING
    control.hub.press("f6")
    settle()
    assert control.current.name == "Pedidos" and control.state is State.PLAYING
    control.hub.press("f7")
    settle()
    assert control.state is State.IDLE


def test_emergency_stops_player_without_the_interface(control):
    control.toggle_play()
    control.hub.press("f10")
    assert control.player.calls == ["play", "stop"]  # nenhum evento do Qt rodou até aqui
    settle()
    assert control.state is State.IDLE


def test_emergency_keeps_what_was_recorded(control):
    record(control)
    control.recorder.events = [CLICK[0]]
    control.hub.press("f10")
    settle()
    assert control.state is State.IDLE and control.current.events == [CLICK[0]]


@pytest.mark.parametrize("target, combo, owner", [
    ("profile", "f8", "Gravar"),
    ("profile", "f7", "perfil Pedidos"),
    ("profile", "f10", "Parada de emergência"),
    ("record_hotkey", "ctrl+f10", "Parada de emergência"),
    ("play_hotkey", "f6", "perfil Login"),
    ("stop_hotkey", "f9", "Repetir"),
])
def test_hotkey_conflicts_name_the_owner(control, target, combo, owner):
    control.start_capture(target)
    control.hub.press(combo)
    settle()
    text, error = control.notices[-1]
    assert owner in text and error
    assert control.capturing == "" and control.hub.capture is None
    assert control.current.hotkey == "f6" and control.settings == Settings(last_profile="")


def test_emergency_cannot_take_a_key_used_with_modifiers(control):
    control.set_hotkey("profile", "ctrl+f5")
    assert not control.set_hotkey("stop_hotkey", "f5")
    assert control.set_hotkey("stop_hotkey", "alt+f5")
    assert control.hub.emergency == "alt+f5"


def test_capture_changes_clears_and_cancels(control):
    control.start_capture("profile")
    control.hub.press("ctrl+shift+1")
    settle()
    assert control.current.hotkey == "ctrl+shift+1"
    assert control.hub.hotkeys == ["f8", "f9", "ctrl+shift+1", "f7"]
    control.start_capture("profile")
    control.hub.press("esc")
    settle()
    assert control.current.hotkey == "ctrl+shift+1"
    control.set_hotkey("profile", "")
    assert control.current.hotkey == "" and "" not in control.hub.hotkeys


def test_starting_play_cancels_capture(control):
    control.start_capture("profile")
    control.toggle_play()
    assert control.hub.capture is None and control.capturing == ""


def test_profile_actions(control):
    control.set_playback(speed=2.0)
    control.duplicate_profile()
    copy = control.current
    assert (copy.name, copy.hotkey, copy.playback.speed) == ("Login (cópia)", "", 2.0)
    control.set_playback(speed=5.0)
    assert control.profiles[0].playback.speed == 2.0
    control.rename_profile("  Zebra ")
    assert [p.name for p in control.profiles] == ["Login", "Pedidos", "Zebra"]
    control.rename_profile("   ")
    assert copy.name == "Zebra"
    control.delete_profile()
    assert control.store.deleted == [copy.id] and control.current.name == "Pedidos"
    control.answer = False
    control.delete_profile()
    assert control.current.name == "Pedidos"


def test_disk_errors_reach_the_interface(control):
    control.store.fail = True
    control.set_playback(count=9)
    assert control.save_pending() is False
    control.import_profile(Path("x.json"))
    control.export_profile(control.current, Path("x.json"))
    assert [error for _, error in control.notices] == [True] * 3
    control.store.fail = False
    assert control.save_pending() is True


def test_listener_error_is_shown_and_blocks_recording(app):
    control = make_controller([])
    notices = []
    control.notice.connect(lambda text, error: notices.append(text))
    control.hub.error = OSError("negado")
    control.start()
    control.toggle_record()
    assert control.state is State.IDLE and "negado" in notices[0] and len(notices) == 2


def test_garbage_collection_pauses_only_while_recording(control):
    record(control)
    assert not gc.isenabled()
    control.hub.press("f10")
    settle()
    assert gc.isenabled()


@pytest.mark.parametrize("save_fails", [False, True])
def test_recording_stops_at_the_format_limit(control, monkeypatch, save_fails):
    monkeypatch.setattr("encore.ui.controller.MAX_EVENTS", 2)
    record(control)
    control.recorder.events = CLICK + CLICK
    control.store.fail = save_fails
    for event in CLICK:
        run_in_thread(control.hub.on_event, event)
    settle()
    assert control.state is State.IDLE and len(control.current.events) == 2
    message, error = control.notices[-1]
    assert "tamanho máximo" in message
    assert ("O macro foi salvo" in message) is not save_fails
    assert error is save_fails
    control.store.fail = False


@pytest.fixture
def window(control):
    window = Window(control)
    window.show()
    window.activateWindow()
    yield window
    window.close()


def test_application_and_window_have_icon(app, window):
    sizes = [QSize(size, size) for size in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
    for icon in (app.windowIcon(), window.windowIcon()):
        assert not icon.isNull()
        for size in sizes:
            assert size in icon.availableSizes()
            assert icon.pixmap(size, 1.0).size() == size


@pytest.mark.skipif(sys.platform != "win32", reason="Ícones nativos do Windows")
def test_windows_native_icons_survive_always_on_top():
    subprocess.run(
        [sys.executable, "-c",
         "import runpy, sys; runpy.run_path(sys.argv[1])['_check_windows_native_icons']()",
         str(Path(__file__).resolve())],
        env={**os.environ, "QT_QPA_PLATFORM": "windows"},
        check=True, timeout=30,
    )


def _check_windows_native_icons():
    from ctypes import c_ssize_t, windll, wintypes

    app = QApplication([])
    assert app.platformName() == "windows"
    prepare(app)
    controller = make_controller([profile(1, "Login")])
    window = Window(controller)
    send = windll.user32.SendMessageW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    send.restype = c_ssize_t

    def check_icons():
        app.processEvents()
        hwnd = int(window.winId())
        assert send(hwnd, 0x007F, 1, 0), "ICON_BIG"
        assert send(hwnd, 0x007F, 0, 0) or send(hwnd, 0x007F, 2, 0), "ICON_SMALL/ICON_SMALL2"
        return hwnd

    window.show()
    hwnd = check_icons()
    # Exige a reaplicação mesmo se a troca de flags reutilizar o HWND.
    for kind in (0, 1):
        send(hwnd, 0x0080, kind, 0)
    checked = window.on_top.isChecked()
    window.on_top.click()
    assert controller.settings.always_on_top == (not checked)
    check_icons()
    window.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows AppUserModelID")
def test_windows_app_id():
    from ctypes import POINTER, byref, c_long, c_void_p, c_wchar_p, windll

    ui_app._set_windows_app_id()
    getter = windll.shell32.GetCurrentProcessExplicitAppUserModelID
    getter.argtypes = [POINTER(c_wchar_p)]
    getter.restype = c_long
    free = windll.ole32.CoTaskMemFree
    free.argtypes = [c_void_p]
    free.restype = None
    app_id = c_wchar_p()
    result = getter(byref(app_id))
    assert result == 0
    try:
        assert app_id.value == ui_app.APP_USER_MODEL_ID
    finally:
        free(app_id)


def test_prepare_rejects_unreadable_icon(app, monkeypatch, tmp_path):
    icon = tmp_path / "encore.ico"
    icon.write_bytes(b"invalid icon")
    monkeypatch.setattr(ui_app, "ICON_PATH", icon)
    with pytest.raises(RuntimeError, match="encore.ico"):
        prepare(app)


def test_stop_by_mouse_drops_the_click_but_not_by_keyboard(window, control):
    control.confirm = lambda *question: True
    control.settings.countdown = 0
    control.recorder.events = CLICK
    button = window.record_button
    for stop, dropped in [(lambda: QTest.mouseClick(button, Qt.MouseButton.LeftButton), True),
                          (lambda: QTest.keyClick(button, Qt.Key.Key_Space), False)]:
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert control.state is State.RECORDING
        stop()
        assert control.state is State.IDLE and control.recorder.dropped is dropped


def test_busy_window_locks_edits_and_takes_focus_from_buttons(window, control):
    window.play_button.setFocus()
    window.play_button.click()
    assert not window.record_button.isEnabled() and not window.pages.isEnabled()
    assert window.start_name.palette().color(window.start_name.foregroundRole()) == style.DISABLED
    assert abs(window.start_arrow.pixmap().toImage().pixelColor(8, 8).red()
               - int(style.DISABLED[1:3], 16)) < 3
    assert not window.play_button.hasFocus()
    assert window.status.text() == "Repetindo" and window.figure.text() == "1 de 1"
    control.player.finish()
    settle()
    assert window.start_selector.isEnabled()
    assert window.start_name.palette().color(window.start_name.foregroundRole()) == style.SECONDARY
    assert abs(window.start_arrow.pixmap().toImage().pixelColor(8, 8).red()
               - int(style.MUTED[1:3], 16)) < 3


def test_emergency_works_with_a_dialog_open(window, control):
    seen = []

    def during():
        control.toggle_play()
        seen.append(control.state)
        control.hub.press("f10")

    QTimer.singleShot(0, during)
    control.toggle_record()
    settle()
    assert seen == [State.PLAYING] and control.state is State.IDLE
    assert control.current.events == CLICK


def test_window_stays_on_screen(window):
    area = window.screen().availableGeometry()
    window.move(area.bottomRight() - QPoint(40, 40))
    window.keep_visible()
    assert area.contains(window.frameGeometry())
    window.set_expanded(True)
    QTest.qWait(250)
    assert window.height() > 400 and area.contains(window.frameGeometry())


def test_controls_change_the_profile(window, control):
    window.minutes.spin.setValue(2)
    window.seconds.spin.setValue(5)
    assert control.current.playback.seconds == 125
    window.minutes.spin.setValue(0)
    window.seconds.spin.setValue(0)
    assert control.current.playback.seconds == 1
    window.mode.chosen.emit("forever")
    window.speed.spin.setValue(2.5)
    assert (control.current.playback.mode, control.current.playback.speed) == ("forever", 2.5)
    window.set_expanded(True)
    window._edit_name()
    QTest.keyClicks(window.name_edit, "Entrar no sistema")
    QTest.keyClick(window.name_edit, Qt.Key.Key_Return)
    assert control.current.name == "Entrar no sistema"
    window.list.setCurrentRow(1)
    settle()
    assert control.current is control.profiles[1]


def test_long_name_is_shortened_only_while_not_editing(window, control):
    name = "Coletar recompensa diária do evento de fim de ano"
    control.rename_profile(name)
    window.set_expanded(True)
    QTest.qWait(250)
    edit = window.name_edit
    assert edit.text().endswith("\u2026")
    edit.setFocus()
    assert edit.text() == name
    QTest.keyClick(edit, Qt.Key.Key_Return)
    assert control.current.name == name and edit.text().endswith("\u2026")


def test_closing_stops_everything_and_saves(window, control):
    control.set_playback(count=3)
    control.toggle_play()
    window.close()
    assert not window.isVisible()
    assert control.player.calls[-1] == "stop" and not control.hub.running
    assert control.store.saved == [control.current.id]


def test_emergency_while_saving_does_not_let_the_macro_start(control):
    save = control.store.save_profile
    control.set_playback(count=2)
    control.store.save_profile = lambda p: (save(p), control.hub.press("f10"))
    control.toggle_play()
    assert "play" not in control.player.calls and control.state is State.IDLE
    settle()
    control.toggle_play()  # tratada a emergência, volta a repetir
    assert control.state is State.PLAYING


def test_emergency_during_play_call_sends_no_action(app):
    sent = []
    output = type("Output", (), {"send": sent.append})()
    control = Controller(FakeStore([profile(1, "Login")]), FakeRecorder(), FakeHub,
                         lambda progress, finish: Player(output, progress, finish))
    control.start()
    play = control.player.play

    def emergency_then_play(*args):
        control.hub.press("f10")
        play(*args)
        control.player.wait(1)

    control.player.play = emergency_then_play
    control.toggle_play()
    assert sent == []
    settle()
    assert control.state is State.IDLE
    control.player.play = play
    control.toggle_play()
    control.player.wait(1)
    assert sent
    control.shutdown()


@pytest.mark.parametrize("action", ["toggle_record", "delete_profile"])
def test_emergency_cancels_any_question(window, control, action):
    QTimer.singleShot(30, lambda: control.hub.press("f10"))
    getattr(control, action)()  # só volta quando o diálogo fecha
    assert open_dialogs() == []
    assert control.state is State.IDLE and control.store.deleted == []
    assert control.current.events == CLICK


def open_dialogs():
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, QDialog) and w.isVisible()]


def test_nothing_starts_while_asking_to_close(window, control):
    states = []

    def press_everything():
        for combo in ("f8", "f9", "f7"):
            control.hub.press(combo)
        QTimer.singleShot(50, check)

    def check():
        states.append((control.state, control.current.name, len(open_dialogs())))
        open_dialogs()[0].reject()

    control.store.fail = True
    control.set_playback(count=5)
    QTimer.singleShot(0, press_everything)
    window.close()
    assert states == [(State.IDLE, "Login", 1)]
    assert window.isVisible() and control.hub.running
    control.store.fail = False
    control.hub.press("f9")  # desistiu de fechar: tudo volta a funcionar
    settle()
    assert control.state is State.PLAYING


def test_closing_waits_for_a_slow_player_without_blocking(window, control):
    def wait_for(predicate):
        if hasattr(QTest, "qWaitFor"):
            return QTest.qWaitFor(predicate, 1000)
        deadline = QDeadlineTimer(1000)
        while not predicate() and not deadline.hasExpired():
            QTest.qWait(min(10, deadline.remainingTime()))
        return predicate()

    control.player.stuck = True
    control.toggle_play()
    window.close()
    window.close()
    control._closing_since -= 3
    assert wait_for(lambda: bool(control.notices) and "Soltando as teclas" in control.notices[-1][0])
    assert window.isVisible() and control.hub.running
    control.player.finish()
    assert wait_for(lambda: not window.isVisible())
    assert control.hub.calls.count("stop") == 1
    control.shutdown()
    assert control.hub.calls.count("stop") == 1


def test_shutdown_without_the_window_waits_for_the_player(control):
    control.toggle_play()
    control.shutdown()
    control.shutdown()
    assert control.player.calls == ["play", "stop", "stop", "wait"]
    assert control.hub.calls == ["start", "stop"]


def test_conflicting_hotkeys_from_disk_are_cleared(app):
    control = make_controller([profile(1, "A", "f6"), profile(2, "B", "f6"),
                               profile(3, "C", "ctrl+f10"), profile(4, "D", "f8"), profile(5, "E")])
    notices = []
    control.notice.connect(lambda text, error: notices.append((text, error)))
    control.start()
    assert [p.hotkey for p in control.profiles] == ["f6", "", "", "", ""]
    assert notices == [("Atalho em conflito removido de: B, C, D", True)]
    control.save_pending()
    assert len(control.store.saved) == 3
    control.shutdown()


@pytest.mark.parametrize("record, play, stop, fixed", [
    ("f6", "f6", "f10", ("f8", "f9")),
    ("f6", "f6", "f8", ("f10", "f9")),
    ("f8", "ctrl+f9", "f9", ("f8", "f10")),
    ("f1", "f2", "f3", ("f1", "f2")),
])
def test_conflicting_general_hotkeys_return_to_default(app, record, play, stop, fixed):
    control = make_controller([])
    control.settings = Settings(record_hotkey=record, play_hotkey=play, stop_hotkey=stop)
    control.start()
    assert (control.settings.record_hotkey, control.settings.play_hotkey) == fixed
    control.shutdown()


def test_html_in_a_name_is_shown_as_text(window, control):
    name = "<img src=x><b>oi</b>" + "x" * 40
    control.rename_profile(name)
    window.set_expanded(True)
    QTest.qWait(250)
    tips = [w.toolTip() for w in window.findChildren(QWidget)]
    tips += [window.list.item(i).toolTip() for i in range(window.list.count())]
    named = [text for text in tips if "oi" in text]
    assert len(named) == 3
    assert all("<b>" not in text and "&lt;b&gt;" in text for text in named)
    dialog = ConfirmDialog(window, name, name, "Excluir")
    labels = [w for w in [*window.findChildren(QLabel), *dialog.findChildren(QLabel)] if w.text()]
    assert labels and all(w.textFormat() is Qt.TextFormat.PlainText for w in labels)


def test_panel_fits_a_short_screen(window, monkeypatch):
    area = QRect(0, 0, 853, 432)
    monkeypatch.setattr(window, "_screen_area", lambda: area)
    window.set_expanded(True)
    QTest.qWait(250)
    assert window.height() == 432 and area.contains(window.frameGeometry())
    window.show_notice("Um erro qualquer", True)
    settle()
    assert window.height() <= 432 and area.contains(window.frameGeometry())
    window.dismiss_notice()
    monkeypatch.undo()
    window._settle()
    settle()
    assert window.height() == BAR_HEIGHT + PANEL_HEIGHT


def test_import_runs_without_the_hook_and_restores_it(control):
    running = []

    def import_profile(path):
        running.append(control.hub.running)
        return profile(9, "Novo")

    control.store.import_profile = import_profile
    control.import_profile(Path("x.json"))
    assert running == [False] and control.hub.running
    assert control.hub.hotkeys == ["f8", "f9", "f6", "f7"] and control.hub.emergency == "f10"
    assert control.current.name == "Novo" and control.notices == [("Novo foi importado", False)]
    control.hub.error = OSError("negado")
    control.import_profile(Path("x.json"))
    text, error = control.notices[-1]
    assert "foi importado" in text and "negado" in text and error
    control.toggle_record()
    assert control.state is State.IDLE


def test_import_is_refused_while_playing(control):
    control.toggle_play()
    control.import_profile(Path("x.json"))
    assert control.hub.running and "antes de importar" in control.notices[-1][0]


def test_palette_is_neutral_and_readable():
    def luminance(color):
        parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    def contrast(a, b):
        low, high = sorted((luminance(a), luminance(b)))
        return (high + 0.05) / (low + 0.05)

    colors = {k: v for k, v in vars(style).items() if isinstance(v, str) and v.startswith("#")}
    for name, color in colors.items():
        assert name.startswith("RED") or color[1:3] == color[3:5] == color[5:7], name
    for text in (style.TEXT, style.SECONDARY, style.MUTED):
        for surface in (style.BG, style.RAISED, style.HOVER):
            assert contrast(text, surface) >= 4.5
    assert contrast(style.RED_TEXT, style.BG) >= 4.5
    assert contrast(style.ACCENT, style.RED_FILL) >= 4.5
    assert set(re.findall("#[0-9a-f]{6}", style.QSS)) <= set(colors.values())


def test_formatting():
    assert format_hotkey("ctrl+shift+f6") == "Ctrl + Shift + F6"
    assert format_hotkey("vk:97") == "Num 1"
    assert format_time(14.37, tenths=True) == "0:14,3"
    assert format_time(3725) == "1:02:05"


def test_start_selector_keyboard_on_short_screen(window, control, monkeypatch):
    monkeypatch.setattr(window, "_screen_area", lambda: QRect(0, 0, 853, 350))
    window.set_expanded(True)
    QTest.qWait(250)
    window.name_edit.setFocus()
    for _ in range(24):
        if window.start_selector.hasFocus():
            break
        QTest.keyClick(window.focusWidget(), Qt.Key.Key_Tab)
    assert window.start_selector.hasFocus()
    scroll = window.detail_stack.widget(0)
    position = window.start_selector.mapTo(scroll.viewport(), QPoint())
    selector_rect = QRect(position, window.start_selector.size())
    visible_rect = scroll.viewport().rect()
    # Offscreen Windows fonts can widen text, so only check that Tab scrolled vertically.
    assert selector_rect.top() >= visible_rect.top()
    assert selector_rect.bottom() <= visible_rect.bottom()

    def pick_profile():
        menu = window.findChild(QMenu)
        assert [action.text() for action in menu.actions()] == ["Nada", "Pedidos"]
        QTest.keyClick(menu, Qt.Key.Key_Down)
        QTest.keyClick(menu, Qt.Key.Key_Down)
        QTest.keyClick(menu, Qt.Key.Key_Return)

    QTimer.singleShot(25, pick_profile)
    QTest.keyClick(window.start_selector, Qt.Key.Key_Space)
    assert control.current.start_profile_id == control.profiles[1].id


def test_start_selector_updates_and_duplicate_keeps_reference(window, control):
    main, intro = control.profiles
    control.set_start_profile(main.id)
    assert main.start_profile_id == ""
    control.set_start_profile(intro.id)
    assert window.start_selector.accessibleName() == f"Ao iniciar: {intro.name}"
    control.select(intro.id)
    assert window.start_name.text() == "Nada"
    control.select(main.id)
    assert window.start_name.text() == intro.name
    control.duplicate_profile()
    assert control.current.start_profile_id == intro.id
    assert window.start_name.text() == intro.name
    control.select(intro.id)
    control.confirm = lambda *_: True
    control.delete_profile()
    assert all(not p.start_profile_id for p in control.profiles)
    assert window.start_name.text() == "Nada"


@pytest.mark.parametrize("shortcut", ["", "f9", "f6"])
def test_start_profile_uses_all_play_entry_points(window, control, shortcut):
    main, intro = control.profiles
    control.set_start_profile(intro.id)
    if shortcut:
        control.hub.press(shortcut)
        settle()
    else:
        window.play_button.click()
    assert control.player.start_profile is intro
    assert window.status.text() == "Iniciando"
    assert window.figure.text() == intro.name
    assert not window.start_selector.isEnabled()
    run_in_thread(control.player.on_progress, 1)
    settle()
    assert window.status.text() == "Repetindo"


@pytest.mark.parametrize("missing", [False, True])
def test_start_profile_blocks_empty_or_missing_reference(control, missing):
    intro = control.profiles[1]
    control.current.start_profile_id = "9" * 32 if missing else intro.id
    intro.events.clear()
    control.toggle_play()
    assert control.player.calls == []
    assert control.state is State.IDLE
    assert "Ao iniciar" in control.notices[-1][0] and "Nada" in control.notices[-1][0]


@pytest.fixture
def sequence(control):
    """Login 10 vezes, depois Pedidos 1 vez."""
    login, orders = control.profiles
    control.new_sequence()
    control.set_steps(control.current, [Step(login.id, 10), Step(orders.id)])
    return control.current


def pick(window, button, position):
    """Abre a lista pelo teclado e escolhe a opção de número `position`."""
    texts = []

    def choose():
        menu = window.findChild(QMenu)
        texts.extend(action.text() for action in menu.actions())
        for _ in range(position):
            QTest.keyClick(menu, Qt.Key.Key_Down)
        QTest.keyClick(menu, Qt.Key.Key_Return)

    QTimer.singleShot(25, choose)
    QTest.keyClick(button, Qt.Key.Key_Space)
    settle()
    return texts


def test_sequence_is_built_with_the_keyboard(window, control):
    login, orders = control.profiles
    window._new_sequence()
    sequence = control.current
    assert (sequence.name, sequence.steps) == ("Sequência 1", [])
    assert window.focusWidget() is window.add_step
    assert pick(window, window.add_step, 1) == ["Login", "Pedidos"]  # sem a própria sequência
    pick(window, window.add_step, 1)
    pick(window, window.step_rows[1].picker, 2)
    window.step_rows[0].count.spin.setValue(10)
    assert sequence.steps == [Step(login.id, 10), Step(orders.id)]

    window.step_rows[0].down.setFocus()
    QTest.keyClick(window.step_rows[0].down, Qt.Key.Key_Space)
    assert sequence.steps == [Step(orders.id), Step(login.id, 10)]
    assert window.focusWidget() is window.step_rows[1].up  # no fim, só dá para subir
    window.step_rows[1].trash.setFocus()
    QTest.keyClick(window.step_rows[1].trash, Qt.Key.Key_Space)
    assert sequence.steps == [Step(orders.id)]
    assert window.focusWidget() is window.step_rows[0].trash
    control.save_pending()
    assert sequence.id in control.store.saved


def test_sequence_panel_hides_what_belongs_to_a_macro(window, control, sequence):
    macro_only = (window.edit_button, window.speed, window.export_button)
    assert all(not widget.isVisibleTo(window.panel_content) for widget in macro_only)
    assert window.add_step.isVisibleTo(window.panel_content)
    assert window.figure.text() == "0:01"
    control.select(control.profiles[0].id)
    assert all(widget.isVisibleTo(window.panel_content) for widget in macro_only)
    assert not window.add_step.isVisibleTo(window.panel_content)
    control.set_start_profile(sequence.id)
    assert control.current.start_profile_id == ""


def test_sequence_plays_its_steps_and_shows_where_it_is(window, control, sequence):
    login, orders = control.profiles[:2]
    control.set_start_profile(orders.id)
    control.toggle_play()
    assert control.player.steps == [(login, 10), (orders, 1)]
    assert control.player.start_profile is orders
    assert window.status.text() == "Iniciando"
    control.player.position = (0, 3)
    run_in_thread(control.player.on_progress, 2)
    settle()
    # Sem fonte, como no Windows offscreen, a barra corta o texto e a dica traz ele inteiro.
    assert "Ciclo 2: Login" in (window.status.text(), window.status.toolTip()[4:-5])
    assert window.figure.text() == "3 de 10"
    login.name = "Farm da mina de diamante " * 2 + "completo"
    window.refresh()
    assert window.status.text() != f"Ciclo 2: {login.name}"
    assert window.status.toolTip() == f"<qt>Ciclo 2: {login.name}</qt>"
    control.set_steps(sequence, [])
    assert len(sequence.steps) == 2  # nada muda enquanto toca


def test_sequence_skips_empty_steps_and_refuses_to_play_nothing(window, control, sequence):
    login, orders = control.profiles[:2]
    login.events = []
    control.changed.emit()
    assert window.summary.text().endswith("1 sem macro")
    control.toggle_play()
    assert control.player.steps == [(orders, 1)]
    control.toggle_play()
    settle()
    orders.events = []
    control.toggle_play()
    assert control.state is State.IDLE
    assert "Nenhum perfil desta sequência tem macro" in control.notices[-1][0]
    control.set_steps(sequence, [])
    control.toggle_play()
    assert control.state is State.IDLE
    assert "não tem passos" in control.notices[-1][0]


def test_deleting_a_used_profile_warns_and_removes_the_step(window, control, sequence):
    login, orders = control.profiles[:2]
    control.confirm = lambda *question: control.questions.append(question) or True
    control.duplicate_profile()
    copy = control.current
    assert copy.steps == sequence.steps and copy.steps is not sequence.steps
    control.delete_profile()
    assert "Os perfis dela continuam" in control.questions[-1][1]
    control.select(login.id)
    control.delete_profile()
    assert "Ele também sai de: Sequência 1." in control.questions[-1][1]
    assert sequence.steps == [Step(orders.id)]
    control.select(orders.id)
    control.delete_profile()
    assert control.current is sequence and sequence.steps == []
    assert not window.add_step.isEnabled()


def test_recording_with_a_sequence_selected_creates_a_profile(control, sequence):
    control.recorder.events = CLICK
    record(control)
    assert control.shown_name == "Macro 1"
    control.toggle_record()
    assert not control.questions
    assert (control.current.name, control.current.steps) == ("Macro 1", None)
    assert len(sequence.steps) == 2 and not sequence.events
    assert "Macro 1" in control.notices[-1][0]


def test_invalid_emergency_hotkey_loads_default_and_warns(app, tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"stop_hotkey": "ctrl+tecla_inexistente"}', encoding="utf-8")
    control = Controller(Store(tmp_path), FakeRecorder(), FakeHub, FakePlayer)
    notices = []
    control.notice.connect(lambda text, error: notices.append((text, error)))
    control.start()
    assert control.hub.emergency == Settings().stop_hotkey
    assert notices and "voltaram ao padrão" in notices[-1][0] and notices[-1][1]
    assert path.with_suffix(".json.bak").exists()
    control.shutdown()


def test_undo_recording_button_restores_previous_macro(window, control):
    control.confirm = lambda *_: True
    window.set_expanded(True)
    original = control.current.events
    assert window.undo_recording_button.isHidden()
    record(control)
    control.recorder.events = CLICK
    control.toggle_record()
    assert control.current.events == CLICK
    assert not window.undo_recording_button.isHidden()
    control.store.fail = True
    window.undo_recording_button.click()
    assert control.current.events == CLICK
    assert not window.undo_recording_button.isHidden()
    control.store.fail = False
    window.undo_recording_button.click()
    assert control.current.events is original
    assert control.store.saved[-1] == control.current.id
    assert window.undo_recording_button.isHidden()


def test_undo_recording_expires_when_another_recording_starts(control):
    record(control)
    control.recorder.events = CLICK
    control.toggle_record()
    assert control.can_undo_recording
    control.select(control.profiles[1].id)
    record(control)
    control.recorder.events = []
    control.toggle_record()
    control.select(control.profiles[0].id)
    assert not control.can_undo_recording


def test_lost_keyboard_blocks_playing_and_recording(control, monkeypatch):
    def lost():
        raise OSError("Os atalhos pararam")

    monkeypatch.setattr(control.hub, "stop_motion", lost)
    control.recorder.events = macro = [Event(0, "key", key="vk:87", pressed=True)]
    control._target = control.current
    control._begin_recording()
    control.toggle_record()
    assert control.current.events == macro and "atalhos pararam" in control.notices[-1][0]
    for action in (control.toggle_play, control.toggle_record):
        control.notices.clear()
        action()
        assert control.state is State.IDLE and control.notices[-1][1]


def test_recording_does_not_start_while_the_last_one_is_ending(control, monkeypatch):
    def busy():
        raise OSError("ainda está encerrando")

    monkeypatch.setattr(control.hub, "start_motion", busy)
    control._target = control.current
    control._begin_recording()
    assert control.state is State.IDLE and not control.recorder.active and gc.isenabled()
    assert "encerrando" in control.notices[-1][0]
