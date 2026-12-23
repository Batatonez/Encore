import time
from dataclasses import replace
from threading import Event as Signal, Thread, current_thread
from types import SimpleNamespace

import pytest

import encore.player as player_module
from encore.model import Event, Playback
from encore.player import Player


KEY = Event(0, "key", key="a", pressed=True)
BUTTON = Event(0, "button", button="left", pressed=True)


class Output:
    def __init__(self, fail_on=None):
        self.events = []
        self.held = set()
        self.pressed = Signal()
        self.fail_on = fail_on

    def send(self, event):
        self.events.append(event)
        if event.kind in ("key", "button"):
            control = (event.kind, event.key or event.button)
            if event.pressed:
                self.held.add(control)
                if len(self.held) == 2:
                    self.pressed.set()
            else:
                self.held.discard(control)
        if event == self.fail_on:
            raise OSError("Falha no envio")


def test_count_cleans_up_each_cycle_and_callbacks_run_in_daemon():
    output = Output()
    progress = []
    finished = []

    def on_progress(cycle):
        progress.append((cycle, current_thread(), output.held.copy()))

    def on_finish(error):
        finished.append((error, current_thread()))

    player = Player(output, on_progress, on_finish)
    player.play([KEY, BUTTON], Playback(count=3))
    player.wait(1)
    assert not player.active
    assert output.events == [KEY, BUTTON, replace(BUTTON, pressed=False),
                             replace(KEY, pressed=False)] * 3
    assert not output.held
    assert len(finished) == 1
    error, worker = finished[0]
    assert error is None
    assert worker.daemon and worker is not current_thread()
    assert progress == [(cycle, worker, set()) for cycle in (1, 2, 3)]


def test_stop_interrupts_long_wait(monkeypatch):
    output = Output()
    finished = []
    waiting = Signal()
    player = Player(output, on_finish=finished.append)
    original_wait = player._cancel.wait

    def signal_long_wait(timeout):
        if timeout > 1:
            waiting.set()
        return original_wait(timeout)

    monkeypatch.setattr(player._cancel, "wait", signal_long_wait)
    player.play([KEY, BUTTON, Event(3600, "move")], Playback())
    try:
        assert waiting.wait(1)
        assert player.active
        player.wait(0)
        assert player.active
        with pytest.raises(RuntimeError, match="Reprodução já está ativa"):
            player.play([], Playback())
        start = time.perf_counter()
        player.stop()
        assert time.perf_counter() - start < 0.05
        player.wait(1)
        assert not player.active
        assert not output.held
        assert finished == [None]
    finally:
        player.stop()
        player.wait(1)


def test_stop_returns_during_send_and_restart_waits_for_cleanup(monkeypatch):
    output = Output()
    sending = Signal()
    release_send = Signal()
    joining = Signal()
    scroll = Event(0, "scroll", dy=1)

    def send(event):
        output.send(event)
        if event == KEY:
            sending.set()
            assert release_send.wait(2)

    player = Player(SimpleNamespace(send=send))
    player.play([KEY, BUTTON], Playback())
    restart = Thread(target=player.play, args=([scroll], Playback()), daemon=True)
    original_join = player._thread.join

    def signal_join(timeout=None):
        joining.set()
        original_join(timeout)

    monkeypatch.setattr(player._thread, "join", signal_join)
    try:
        assert sending.wait(1)
        start = time.perf_counter()
        player.stop()
        assert time.perf_counter() - start < 0.05
        assert output.held == {("key", "a")}
        restart.start()
        assert joining.wait(1)
        assert restart.is_alive()
        start = time.perf_counter()
        player.stop()
        assert time.perf_counter() - start < 0.05
    finally:
        release_send.set()
        if restart.ident is not None:
            restart.join(1)
        player.wait(1)

    assert not restart.is_alive()
    assert not player.active
    assert not output.held
    assert output.events == [KEY, replace(KEY, pressed=False), scroll]


@pytest.mark.parametrize("failure", [BUTTON, Event(0, "move"), replace(BUTTON, pressed=False)])
def test_send_failure_releases_every_control(failure):
    output = Output(fail_on=failure)
    finished = []
    player = Player(output, on_finish=finished.append)
    player.play([KEY, BUTTON, Event(0, "move"), replace(BUTTON, pressed=False)], Playback())
    player.wait(1)
    assert not player.active
    assert not output.held
    assert len(finished) == 1
    assert isinstance(finished[0], OSError)


def test_normal_releases_are_not_duplicated():
    output = Output()
    events = [KEY, BUTTON, replace(KEY, pressed=False), replace(BUTTON, pressed=False)]
    player = Player(output)
    player.play(events, Playback())
    player.wait(1)
    assert output.events == events
    assert not output.held


def test_speed_and_absolute_schedule_ignore_send_latency(monkeypatch):
    now = 100.0
    observed = []

    def send(event):
        nonlocal now
        observed.append(now)
        now += 0.125

    def sleep(delay):
        nonlocal now
        now += delay

    def wait(delay):
        sleep(delay + 0.005)
        return False

    monkeypatch.setattr(
        player_module, "time", SimpleNamespace(perf_counter=lambda: now, sleep=sleep)
    )
    player = Player(SimpleNamespace(send=send))
    monkeypatch.setattr(player._cancel, "wait", wait)
    player.play([Event(t, "move") for t in (0, 0.5, 1)], Playback(speed=2))
    player.wait(1)
    assert observed == [100, 100.25, 100.5]


def test_time_limit_interrupts_cycle_and_releases_controls():
    output = Output()
    finished = []
    player = Player(output, on_finish=finished.append)
    player.play([KEY, BUTTON, Event(60, "move")], Playback(mode="time", seconds=0.03))
    player.wait(1)
    assert output.events == [KEY, BUTTON, replace(BUTTON, pressed=False),
                             replace(KEY, pressed=False)]
    assert not output.held
    assert finished == [None]


def test_empty_forever_finishes_without_progress():
    output = Output()
    progress = []
    finished = []
    player = Player(output, progress.append, finished.append)
    player.play([], Playback(mode="forever"))
    player.wait(1)
    assert not player.active
    assert progress == output.events == []
    assert finished == [None]


def test_zero_duration_forever_yields_and_stops(monkeypatch):
    output = Output()
    finished = []
    waiting = Signal()
    player = Player(output, on_finish=finished.append)
    original_sleep = time.sleep

    def signal_pause(timeout):
        assert 0 < timeout <= 0.001
        waiting.set()
        original_sleep(timeout)

    monkeypatch.setattr(
        player_module, "time", SimpleNamespace(perf_counter=time.perf_counter, sleep=signal_pause)
    )
    player.play([KEY, BUTTON], Playback(mode="forever"))
    try:
        assert waiting.wait(1)
    finally:
        player.stop()
        player.wait(1)
    assert not output.held
    assert finished == [None]
