"""Measure real Windows Player lateness with and without the input hooks."""

import ctypes
import statistics
import sys
import threading
import time

import pytest

if sys.platform != "win32":
    pytest.skip("requires Windows hooks and SendInput", allow_module_level=True)

from encore.inputs import InputHub, Output
from encore.model import Event, Playback
from encore.player import Player


class _CursorPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def _cursor_position():
    point = _CursorPoint()
    assert ctypes.windll.user32.GetCursorPos(ctypes.byref(point)), "GetCursorPos failed"
    return point.x, point.y


def _screen_size():
    return ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)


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


def _measure_case(rate, hub_enabled, points):
    real_output = Output()
    records = []
    cycle_started = []

    class TimedOutput:
        def send(self, event):
            started_send = time.perf_counter()
            real_output.send(event)
            ended_send = time.perf_counter()
            records.append((event.t, ended_send, (ended_send - started_send) * 1000))

    hub = InputHub(lambda event: None, lambda hotkey: None) if hub_enabled else None
    ui_stop = threading.Event()
    ui_thread = threading.Thread(target=_busy_ui_thread, args=(ui_stop,), daemon=True)
    events = [
        Event(index / rate, "move", x=points[index % len(points)][0],
              y=points[index % len(points)][1])
        for index in range(rate * 4)
    ]
    player = Player(TimedOutput(), on_progress=lambda cycle: cycle_started.append(time.perf_counter()))
    try:
        if hub is not None:
            hub.start()
        ui_thread.start()
        player.play(events, Playback(mode="count", count=1))
        player.wait(8)
        assert not player.active, "Player did not finish the 4 s macro within 8 s"
        assert len(records) == len(events), f"expected {len(events)} sends, got {len(records)}"
        start = cycle_started[0]
        lateness = [(sent_at - (start + event_t)) * 1000 for event_t, sent_at, _ in records]
        ordered = sorted(lateness)
        p99 = ordered[min(len(ordered) - 1, int(0.99 * len(ordered)))]
        return {
            "rate": rate,
            "hub": hub_enabled,
            "median": statistics.median(lateness),
            "p99": p99,
            "maximum": max(lateness),
            "last": lateness[-1],
            "send_ms": statistics.fmean(cost for _, _, cost in records),
        }
    finally:
        player.stop()
        player.wait(1)
        ui_stop.set()
        if ui_thread.is_alive():
            ui_thread.join(1)
        if hub is not None:
            hub.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows hooks and SendInput")
def test_real_windows_player_lateness_with_input_hub():
    original = _cursor_position()
    width, height = _screen_size()
    points = (
        (max(0, min(width - 1, 37)), max(0, min(height - 1, 53))),
        (max(0, min(width - 1, width // 2)), max(0, min(height - 1, height // 2))),
        (max(0, min(width - 1, width - 71)), max(0, min(height - 1, height - 89))),
        (max(0, min(width - 1, width // 3)), max(0, min(height - 1, height * 2 // 3))),
    )
    results = []
    try:
        for hub_enabled in (True, False):
            for rate in (125, 500, 1000):
                result = _measure_case(rate, hub_enabled, points)
                results.append(result)
                print(
                    "LAG "
                    f"hub={'on' if hub_enabled else 'off'} rate={rate}/s "
                    f"median={result['median']:.3f}ms p99={result['p99']:.3f}ms "
                    f"max={result['maximum']:.3f}ms last={result['last']:.3f}ms "
                    f"send_avg={result['send_ms']:.3f}ms",
                    flush=True,
                )
    finally:
        Output().send(Event(0, "move", x=original[0], y=original[1]))

    late = [result for result in results if result["hub"] and result["last"] > 50]
    assert not late, "last-event lateness exceeded 50 ms with InputHub enabled: " + ", ".join(
        f"{item['rate']}/s={item['last']:.3f}ms" for item in late
    )
