"""Measure real Windows Player lateness with the input hooks enabled."""

import sys
import threading
import time

import pytest

if sys.platform != "win32":
    pytest.skip("requires Windows hooks and SendInput", allow_module_level=True)

from encore.inputs import InputHub, Output
from encore.model import Event, Playback
from encore.player import Player

from test_windows_smoke import _cursor_position, _eventually, _mouse_window_messages, mouse_window


def _busy_ui_thread(stop):
    """Wake every 16 ms and spend 2 ms doing Python work."""
    deadline = time.perf_counter()
    while not stop.is_set():
        deadline += 0.016
        remaining = deadline - time.perf_counter()
        if remaining > 0:
            stop.wait(remaining)
        work_until = time.perf_counter() + 0.002
        value = 0
        while time.perf_counter() < work_until:
            value = (value + 1) & 0xFFFF


def test_real_windows_player_lateness_with_input_hub(mouse_window):
    window, (x, y) = mouse_window
    original = _cursor_position()
    output = Output()
    records = []
    cycle_started = []

    class TimedOutput:
        def send(self, event):
            output.send(event)
            records.append(time.perf_counter())

    points = ((x, y), (x - 60, y - 40), (x + 60, y + 40), (x + 60, y - 40))
    events = [
        Event(index / 1000, "move", x=points[index % 4][0], y=points[index % 4][1])
        for index in range(2000)
    ]
    for index in range(800, 1200, 80):
        point = events[index - 1]
        events[index] = Event(index / 1000, "button", x=point.x, y=point.y, button="left", pressed=True)
        events[index + 1] = Event((index + 1) / 1000, "button", x=point.x, y=point.y, button="left")

    hub = InputHub(lambda event: None, lambda hotkey: None)
    ui_stop = threading.Event()
    ui_thread = threading.Thread(target=_busy_ui_thread, args=(ui_stop,), daemon=True)
    player = Player(TimedOutput(), on_progress=lambda cycle: cycle_started.append(time.perf_counter()))
    def finished():
        for _ in _mouse_window_messages(window):
            pass
        return not player.active

    try:
        hub.start()
        ui_thread.start()
        player.play(events, Playback())
        assert _eventually(finished, timeout=4), "Player did not finish the 2 s macro within 4 s"
        assert len(records) == len(events), f"expected {len(events)} sends, got {len(records)}"
        last_ms = (records[-1] - cycle_started[0] - events[-1].t) * 1000
        assert last_ms <= 50, f"last event was {last_ms:.3f} ms late (limit 50 ms)"
    finally:
        player.stop()
        _eventually(finished)
        player.wait(1)
        ui_stop.set()
        if ui_thread.is_alive():
            ui_thread.join(1)
        hub.stop()
        output.send(Event(0, "move", x=original[0], y=original[1]))
