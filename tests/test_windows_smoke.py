"""Smoke tests for real Windows input injection and playback timing."""

import ctypes
import statistics
import sys
import time

import pytest

if sys.platform != "win32":
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PYNPUT_BACKEND", "dummy")
        from encore import inputs
else:
    from encore import inputs

InputHub, Output = inputs.InputHub, inputs.Output
from encore.model import Event, Playback
from encore.player import Player


requires_windows = pytest.mark.skipif(sys.platform != "win32", reason="requires Windows hooks and SendInput")


def _eventually(predicate, timeout=1.0):
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        time.sleep(0.001)
    return predicate()


def _observe_until(predicate, timeout=0.1):
    """Give asynchronous hooks a bounded window to expose an unexpected event."""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        time.sleep(0.001)
    return predicate()


def _cursor_position():
    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    point = POINT()
    assert ctypes.windll.user32.GetCursorPos(ctypes.byref(point)), "GetCursorPos failed; desktop session may be unavailable"
    return point.x, point.y


@requires_windows
def test_output_moves_cursor_to_exact_points():
    output = Output()
    original = _cursor_position()
    points = ((original[0] + 31, original[1] + 23), (original[0] + 57, original[1] + 41))
    try:
        for point in points:
            output.send(Event(0, "move", x=point[0], y=point[1]))
            assert _eventually(lambda: _cursor_position() == point), (
                f"cursor did not reach exact point {point}; observed {_cursor_position()} "
                "(check interactive desktop/DPI context)"
            )
    finally:
        output.send(Event(0, "move", x=original[0], y=original[1]))


@requires_windows
def test_output_keys_have_expected_real_hook_metadata():
    from pynput import keyboard

    observed = []
    warming_up = True

    def event_filter(message, data):
        if message in (0x100, 0x101, 0x104, 0x105):
            if warming_up or data.vkCode != 135:
                observed.append((data.vkCode, data.scanCode, data.flags, message))
        return True

    listener = keyboard.Listener(win32_event_filter=event_filter)
    output = Output()
    keys = (
        ("vk:65", (65,), False), ("left", (37,), True), ("delete", (46,), True),
        ("up", (38,), True), ("insert", (45,), True), ("home", (36,), True),
        ("page_down", (34,), True), ("vk:111", (111,), True),
        ("ctrl_r", (163,), True), ("shift_l", (160,), False), ("vk:97", (97, 35), False),
    )
    listener.start()
    listener.wait()
    try:
        def warm_up():
            if any(vk == 135 and message in (0x101, 0x105) for vk, _, _, message in observed):
                return True
            output.send(Event(0, "key", key="f24", pressed=True))
            output.send(Event(0, "key", key="f24", pressed=False))
            return False

        assert _eventually(warm_up, timeout=2), f"hook did not see F24 release: {observed!r}"
        warming_up = False
        observed.clear()
        for name, _, _ in keys:
            output.send(Event(0, "key", key=name, pressed=True))
            output.send(Event(0, "key", key=name, pressed=False))
        expected = [(name, vks, extended, released)
                    for name, vks, extended in keys for released in (False, True)]
        _eventually(lambda: len(observed) >= len(expected), timeout=2)
        assert len(observed) == len(expected), f"expected {len(expected)} transitions, got {observed!r}"
        for (name, vks, extended, released), entry in zip(expected, observed):
            vk, scan, flags, message = entry
            assert vk in vks, f"{name}: expected VK in {vks}, got {entry!r}"
            assert message in ((0x101, 0x105) if released else (0x100, 0x104)), (
                f"{name}: unexpected transition {entry!r}"
            )
            assert scan != 0, f"{name}: zero scan code, got {entry!r}"
            assert flags & 0x10, f"{name}: missing LLKHF_INJECTED, got {entry!r}"
            assert bool(flags & 0x01) is extended, f"{name}: expected extended={extended}, got {entry!r}"
    finally:
        for name, _, _ in keys:
            output.send(Event(0, "key", key=name, pressed=False))
        listener.stop()
        listener.join()


@requires_windows
def test_input_hub_ignores_output_injected_key_and_motion():
    events, hotkeys = [], []
    hub = InputHub(events.append, hotkeys.append)
    output = Output()
    hub.set_hotkeys(["f8"])
    hub.start()
    try:
        output.send(Event(0, "key", key="f8", pressed=True))
        output.send(Event(0, "key", key="f8", pressed=False))
        output.send(Event(0, "move", x=321, y=231))
        assert not _observe_until(lambda: bool(events or hotkeys)), (
            f"injected input reached InputHub during observation window: events={events!r}, hotkeys={hotkeys!r}"
        )
        assert events == [], f"injected input leaked to InputHub.on_event: {events!r}"
        assert hotkeys == [], f"injected F8 triggered InputHub.on_hotkey: {hotkeys!r}"
    finally:
        output.send(Event(0, "key", key="f8", pressed=False))
        hub.stop()


@requires_windows
def test_player_stop_releases_real_shift_promptly():
    output = Output()
    player = Player(output)
    player.play([Event(0, "key", key="shift_l", pressed=True), Event(5, "move", x=300, y=200)], Playback())
    try:
        assert _eventually(lambda: bool(ctypes.windll.user32.GetAsyncKeyState(0xA0) & 0x8000)), (
            "Player did not leave left Shift down; SendInput or interactive desktop is unavailable"
        )
        start = time.perf_counter()
        player.stop()
        player.wait(0.1)
        elapsed = time.perf_counter() - start
        assert not player.active, f"Player still active {elapsed * 1000:.1f} ms after stop/wait(100 ms)"
        assert elapsed < 0.1, f"stop cleanup took {elapsed * 1000:.1f} ms (limit 100 ms)"
        assert _eventually(lambda: not (ctypes.windll.user32.GetAsyncKeyState(0xA0) & 0x8000)), (
            "left Shift remains logically down after Player.wait(); release cleanup failed"
        )
    finally:
        player.stop()
        player.wait(1)
        output.send(Event(0, "key", key="shift_l", pressed=False))


@requires_windows
def test_player_5ms_schedule_has_low_median_lateness():
    sent = []

    class FakeOutput:
        def send(self, event):
            sent.append((event.t, time.perf_counter()))

    player = Player(FakeOutput())
    events = [Event(index * 0.005, "move", x=index, y=1) for index in range(100)]
    started = time.perf_counter()
    player.play(events, Playback())
    player.wait(2)
    assert len(sent) == 100, f"expected 100 scheduled events, got {len(sent)}; Player may have stalled"
    lateness_ms = [(actual - (started + target)) * 1000 for target, actual in sent]
    median_ms = statistics.median(lateness_ms)
    assert median_ms < 3, f"median Player scheduling lateness was {median_ms:.3f} ms (limit 3 ms)"

def test_print_screen_uses_fixed_extended_scan():
    def unexpected_mapping(vk):
        pytest.fail(f"MapVirtualKey foi chamado para o VK {vk}")

    assert inputs._windows_scan(inputs.VK.SNAPSHOT, unexpected_mapping) == (0x37, True)
