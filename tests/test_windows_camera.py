"""Giro de câmera com o mouse preso, contra uma janela que imita o jogo."""

import ctypes
import json
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("requires Windows hooks and SendInput", allow_module_level=True)

from encore import inputs
from encore.model import Event, Playback
from encore.player import Player
from encore.recorder import Recorder

from test_windows_smoke import _cursor_position

CENTER = (250, 250)
TAG = 0x454E43


class Game:
    def __init__(self):
        script = Path(__file__).with_name("lock_game.py")
        self.process = subprocess.Popen([sys.executable, str(script)], text=True,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        assert self.process.stdout.readline().strip() == "ready"

    def ask(self, command):
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def settled_total(self):
        """Espera o jogo consumir o que ainda está na fila."""
        previous = None
        while previous != (previous := self.ask("total")):
            time.sleep(0.05)
        return previous

    def close(self):
        if self.process.poll() is None:
            try:
                self.process.communicate("quit\n", timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.communicate()


@pytest.fixture
def game():
    previous = inputs._user32.SetThreadDpiAwarenessContext(-3)
    original = _cursor_position()
    game = Game()
    try:
        yield game
    finally:
        game.close()
        inputs.Output().send(Event(0, "move", x=original[0], y=original[1]))
        inputs._user32.SetThreadDpiAwarenessContext(previous)


@pytest.fixture
def recording():
    """Gravador real em que só o movimento injetado por `inject` conta como físico."""
    recorder = Recorder()
    hub = inputs.InputHub(recorder.feed, lambda combo: None)
    mouse_filter, on_raw = hub._win_mouse_filter, hub._on_raw

    def physical_filter(message, data):
        flags = 0 if data.dwExtraInfo == TAG else data.flags
        if data.dwExtraInfo == TAG and message in (0x0201, 0x0202):  # botão esquerdo
            hub._on_click(data.pt.x, data.pt.y, inputs.mouse.Button.left, message == 0x0201)
            return False
        return mouse_filter(message, SimpleNamespace(pt=data.pt, mouseData=data.mouseData, flags=flags))

    def physical_raw(packet):
        on_raw(SimpleNamespace(dx=packet.dx, dy=packet.dy, flags=packet.flags,
                               header=SimpleNamespace(device=1)))

    hub._win_mouse_filter, hub._on_raw = physical_filter, physical_raw
    hub.start()
    try:
        yield hub, recorder
    finally:
        hub.stop()


def inject(steps, flags=0x2001, interval=0.004):
    for dx, dy in steps:
        packet = inputs.INPUT(type=inputs.INPUT.MOUSE, value=inputs.INPUT_union(
            mi=inputs.MOUSEINPUT(dwFlags=flags, dx=dx, dy=dy, dwExtraInfo=TAG)))
        assert inputs.SendInput(1, ctypes.byref(packet), ctypes.sizeof(packet)) == 1
        time.sleep(interval)


def finish(hub, recorder):
    hub.stop_motion()
    return recorder.stop()


def test_locked_turn_is_recorded_and_replayed_exactly(game, recording, monkeypatch):
    hub, recorder = recording
    output = inputs.Output()
    output.send(Event(0, "move", x=CENTER[0], y=CENTER[1]))
    game.ask("lock")
    hub.start_motion()
    assert hub._raw is not None, "Raw Input não registrou"
    recorder.start()
    # Passos grandes passam dos limites de aceleração do ponteiro; pequenos, não.
    steps = [(9, -4), (1, 0), (30, 12), (-3, 5)] * 25
    inject(steps[:50])
    for flags in (0x0002, 0x0004):  # LEFTDOWN, LEFTUP
        inject([(0, 0)], flags)
    inject(steps[50:])
    expected = [sum(dx for dx, _ in steps), sum(dy for _, dy in steps)]
    assert game.settled_total() == expected
    game.ask("free")
    recorder.feed(Event(0, "key", key="shift_l", pressed=True))  # a tecla que solta
    recorder.feed(Event(0, "key", key="shift_l", pressed=False))
    free_steps = [(1, 0), (0, 1), (2, 1)] * 40
    inject(free_steps)
    events = finish(hub, recorder)

    turns = [event for event in events if event.kind == "relative"]
    assert [sum(e.dx for e in turns), sum(e.dy for e in turns)] == expected
    last = events.index(turns[-1])
    assert {e.kind for e in events[:last + 1]} == {"relative", "button"}
    assert len(events) - last - 1 >= 100 and {e.kind for e in events[last + 1:]} == {"key", "move", "wait"}

    assert [e.pressed for e in events[:last + 1] if e.kind == "button"] == [True, False]
    # Fora do lugar de propósito: reposicionar o cursor no clique apareceria aqui.
    locked = [replace(e, x=e.x + 7) if e.kind == "button" else e for e in events[:last + 1]]
    for speed in (0.5, 1, 10):
        output.send(Event(0, "move", x=CENTER[0], y=CENTER[1]))
        game.ask("lock")
        player = Player(output)
        repositioned = []
        with monkeypatch.context() as patch:
            patch.setattr(inputs, "_windows_move", repositioned.append)
            player.play(locked, Playback(speed=speed))
            player.wait(5)
        assert not player.active
        assert repositioned == [], "o clique reposicionou o cursor preso"
        assert game.settled_total() == expected, f"velocidade {speed}"


def test_free_cursor_and_screen_border_stay_absolute(recording):
    hub, recorder = recording
    output = inputs.Output()
    original = _cursor_position()
    try:
        output.send(Event(0, "move", x=300, y=300))
        hub.start_motion()
        assert hub._raw is not None, "Raw Input não registrou"
        recorder.start()
        inject([(1, 0), (0, 1), (1, 1)] * 30)
        inject([(-40, 0)] * 60)  # empurra contra a borda esquerda
        inject([(3, 1)] * 20)
        events = finish(hub, recorder)
        assert {event.kind for event in events} == {"move", "wait"}
        assert len(events) >= 150
    finally:
        output.send(Event(0, "move", x=original[0], y=original[1]))


def test_stop_motion_releases_thread_and_registration(recording):
    hub, _ = recording
    registered = inputs._raw32.GetRegisteredRawInputDevices

    def count():
        size = inputs.wintypes.UINT()
        registered(None, ctypes.byref(size), ctypes.sizeof(inputs._RawDevice))
        return size.value

    before = count()
    for _ in range(3):
        hub.start_motion()
        thread = hub._raw._thread
        assert count() == before + 1
        hub.stop_motion()
        assert not thread.is_alive()
        assert count() == before
