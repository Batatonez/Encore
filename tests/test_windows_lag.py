"""Measure real Windows Player lateness with the input hooks enabled."""

import gc
import os
import subprocess
import sys
import threading
import time

import pytest

if sys.platform != "win32":
    pytest.skip("requires Windows hooks and SendInput", allow_module_level=True)

from pynput import keyboard

from encore import inputs
from encore.inputs import InputHub, Output
from encore.model import Event, Playback
from encore.player import _FRAME_SECONDS, Player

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
            before = time.perf_counter()
            changed = output.send(event)
            records.append((before, time.perf_counter(), event))
            return changed

    points = ((x, y), (x - 60, y - 40), (x + 60, y + 40), (x + 60, y - 40))
    events = [
        Event(index / 1000, "move", x=points[index % 4][0], y=points[index % 4][1])
        for index in range(2000)
    ]
    for index in range(800, 1200, 80):
        point = events[index - 1]
        events[index] = Event(index / 1000, "button", x=point.x, y=point.y, button="left", pressed=True)
        events[index + 40] = Event((index + 40) / 1000, "button", x=point.x, y=point.y, button="left")

    hub = InputHub(lambda event: None, lambda hotkey, late: None)
    ui_stop = threading.Event()
    ui_thread = threading.Thread(target=_busy_ui_thread, args=(ui_stop,), daemon=True)
    player = Player(TimedOutput(), on_progress=lambda cycle: cycle_started.append(time.perf_counter()))
    def finished():
        for _ in _mouse_window_messages(window):
            pass
        return not player.active

    pauses = []

    def on_gc(phase, info):
        if phase == "start":
            pauses.append(-time.perf_counter())
        elif pauses:
            pauses[-1] += time.perf_counter()

    try:
        gc.callbacks.append(on_gc)
        hub.start()
        ui_thread.start()
        player.play(events, Playback())
        assert _eventually(finished, timeout=4), "Player did not finish the 2 s macro within 4 s"
        # Os movimentos saem em taxa menor; cliques e o ponto final, não.
        assert [event for _, _, event in records if event.kind != "move"] == [
            event for event in events if event.kind != "move"]
        assert records[-1][2] == events[-1]
        last_ms = (records[-1][1] - cycle_started[0] - events[-1].t) * 1000
        stall_ms = sum(after - before for before, after, _ in records
                       if after - before > _FRAME_SECONDS) * 1000
        assert last_ms - stall_ms <= 50, (
            f"last event was {last_ms:.3f} ms late, sends over 35 ms totaled {stall_ms:.3f} ms, "
            f"remaining lateness {last_ms - stall_ms:.3f} ms (limit 50 ms), "
            f"longest GC pause {max(pauses, default=0) * 1000:.3f} ms")
    finally:
        gc.callbacks.remove(on_gc)
        player.stop()
        _eventually(finished)
        player.wait(1)
        ui_stop.set()
        if ui_thread.is_alive():
            ui_thread.join(1)
        hub.stop()
        output.send(Event(0, "move", x=original[0], y=original[1]))


@pytest.fixture
def busy_cores():
    """Um processo em prioridade normal por núcleo; cada um também acaba sozinho."""
    code = "import time\nend = time.monotonic() + 30\nwhile time.monotonic() < end: pass"
    processes = []
    try:
        for _ in range(os.cpu_count() or 1):
            processes.append(subprocess.Popen([sys.executable, "-c", code],
                                              creationflags=subprocess.NORMAL_PRIORITY_CLASS))
        time.sleep(0.5)
        yield processes
    finally:
        for process in processes:
            process.kill()
        for process in processes:
            process.wait(5)


@pytest.mark.parametrize("speed", [1, 10])
def test_busy_cores_do_not_drop_or_shorten_key_presses(busy_cores, speed):
    kernel32 = inputs._kernel32

    def priority():
        return kernel32.GetPriorityClass(inputs.wintypes.HANDLE(-1))

    codes = {0x7C: "f13", 0x7D: "f14"}
    observed, sent, priorities = [], [], set()

    def event_filter(message, data):
        if data.vkCode in codes and message in (0x100, 0x101, 0x104, 0x105):
            observed.append((codes[data.vkCode], message in (0x100, 0x104)))
        return True

    output = Output()

    class TimedOutput:
        def send(self, event):
            before = time.perf_counter()
            changed = output.send(event)
            sent.append((before, changed, event))
            priorities.add(priority())
            return changed

    events = []
    for index in range(20):
        key = ("f13", "f14")[index % 2]
        events += [Event(index * 0.08, "key", key=key, pressed=True),
                   Event(index * 0.08 + 0.01, "key", key=key)]  # mais curto que um quadro
    expected = [(event.key, event.pressed) for event in events]
    listener = keyboard.Listener(win32_event_filter=event_filter)
    player = Player(TimedOutput())
    listener.start()
    listener.wait()
    try:
        assert priority() == 0x20
        player.play(events, Playback(speed=speed))
        player.wait(15)
        assert not player.active
        assert all(process.poll() is None for process in busy_cores), "a carga acabou antes da hora"
        assert [(event.key, event.pressed) for _, _, event in sent] == expected
        _eventually(lambda: len(observed) >= len(expected))
        assert observed == expected
        changed = {}
        for before, after, event in sent:
            if event.key in changed:
                assert before - changed[event.key] >= _FRAME_SECONDS, event
            changed[event.key] = after
        assert priorities == {0x8000}
        assert priority() == 0x20
    finally:
        player.stop()
        player.wait(2)
        for key in codes.values():
            output.send(Event(0, "key", key=key))
        listener.stop()
        listener.join()
