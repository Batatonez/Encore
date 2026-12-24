import time
from dataclasses import replace
from threading import Event as Signal, Thread, current_thread
from types import SimpleNamespace

import pytest

import encore.player as player_module
from encore.model import Event, Playback, Profile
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


def test_short_cycles_last_at_least_10ms_in_every_mode(monkeypatch):
    for mode in ("count", "time", "forever"):
        now = 0.0
        starts = []

        def sleep(delay):
            nonlocal now
            now += delay

        def progress(cycle):
            starts.append(now)
            if mode == "forever" and cycle == 3:
                player.stop()

        monkeypatch.setattr(player_module, "time", SimpleNamespace(perf_counter=lambda: now, sleep=sleep))
        player = Player(Output(), on_progress=progress)
        player.play([Event(0.001, "move")], Playback(mode=mode, count=2, seconds=0.015))
        player.wait(1)
        assert starts == ([0, 0.01, 0.02] if mode == "forever" else [0, 0.01])
        assert now == 0.02


def test_cleanup_releases_buttons_at_last_mouse_position():
    output = Output()
    scroll = Event(0, "scroll", x=-11, y=92, dy=1)
    player = Player(output)
    player.play([BUTTON, scroll, KEY], Playback())
    player.wait(1)
    assert output.events[-1] == replace(BUTTON, x=scroll.x, y=scroll.y, pressed=False)


def test_ready_waits_once_and_is_bounded_and_cancelable(monkeypatch):
    for outcome in ("ready", "timeout", "canceled"):
        now = 0.0
        sent = []
        checks = []

        def sleep(delay):
            nonlocal now
            now += delay

        def ready():
            checks.append(now)
            if outcome == "canceled":
                player.stop()
            return outcome == "ready" and now >= 0.03

        monkeypatch.setattr(player_module, "time", SimpleNamespace(perf_counter=lambda: now, sleep=sleep))
        player = Player(SimpleNamespace(send=lambda event: sent.append(now)), ready=ready)
        player.play([Event(0, "move")], Playback(count=2))
        player.wait(1)
        assert not player.active
        if outcome == "canceled":
            assert sent == []
        else:
            start = 0.03 if outcome == "ready" else 2
            assert sent == pytest.approx([start, start + 0.01])
            assert checks[-1] <= sent[0]


def test_start_profile_runs_once_at_its_own_speed_before_three_cycles(monkeypatch):

    now = 100.0
    sent = []
    cycles = []

    def wait_until(deadline):
        nonlocal now
        now = max(now, deadline)
        return False

    monkeypatch.setattr(player_module, "time", SimpleNamespace(perf_counter=lambda: now))
    player = Player(SimpleNamespace(send=lambda event: sent.append((now, event))), cycles.append)
    monkeypatch.setattr(player, "_wait_until", wait_until)
    intro = Profile("Início", "1" * 32, playback=Playback(mode="forever", speed=2),
                    events=[KEY, Event(2, "wait")], start_profile_id="2" * 32)
    move = Event(1, "move")
    player.play([move], Playback(count=3), intro)
    player.wait(1)
    assert sent == [(100, KEY), (101, replace(KEY, pressed=False)),
                    (102, move), (103, move), (104, move)]
    assert cycles == [1, 2, 3]


def test_time_limit_starts_after_start_profile(monkeypatch):

    now = 100.0
    sent = []

    def wait_until(deadline):
        nonlocal now
        now = max(now, deadline)
        return False

    monkeypatch.setattr(player_module, "time", SimpleNamespace(perf_counter=lambda: now))
    player = Player(SimpleNamespace(send=lambda event: sent.append((now, event))))
    monkeypatch.setattr(player, "_wait_until", wait_until)
    intro = Profile("Início", "1" * 32, playback=Playback(mode="time", seconds=1),
                    events=[Event(5, "wait")])
    move = Event(1, "move")
    player.play([move, Event(3, "move")], Playback(mode="time", seconds=2), intro)
    player.wait(1)
    assert sent == [(106, move)]
    assert now == 107


@pytest.mark.parametrize("failure", [None, BUTTON])
def test_start_profile_stop_or_error_releases_controls_and_skips_main(failure):

    output = Output(fail_on=failure)
    cycles, finished = [], []
    player = Player(output, cycles.append, finished.append)
    intro = Profile("Início", "1" * 32, events=[KEY, BUTTON, Event(3600, "wait")])
    player.play([Event(0, "move")], Playback(), intro)
    try:
        assert output.pressed.wait(1)
    finally:
        player.stop()
        player.wait(1)
    assert output.events == [KEY, BUTTON, replace(BUTTON, pressed=False),
                             replace(KEY, pressed=False)]
    assert not output.held
    assert not cycles
    assert len(finished) == 1
    if failure:
        assert isinstance(finished[0], OSError)
    else:
        assert finished[0] is None


@pytest.mark.parametrize("speed", [0.5, 10])
def test_relative_turn_is_exact_and_marks_clicks_until_cursor_is_free(speed):
    class RelativeOutput:
        def __init__(self):
            self.sent = []

        def send(self, event, relative=False):
            self.sent.append((event, relative))

    press = Event(0.01, "button", x=5, y=5, button="left", pressed=True)
    events = [
        replace(press, t=0), Event(0, "button", x=5, y=5, button="left"),
        *(Event(0.0001 * i, "relative", dx=3, dy=-1) for i in range(100)),
        press, Event(0.011, "scroll", dy=1), Event(0.011, "key", key="shift_l", pressed=True),
        Event(0.012, "button", x=5, y=5, button="left"),
        Event(0.012, "move", x=8, y=8), Event(0.013, "button", x=8, y=8, button="right", pressed=True),
        Event(0.013, "relative", dx=1),
    ]
    output = RelativeOutput()
    player = Player(output)
    player.play(events, Playback(speed=speed, count=2))
    player.wait(5)
    cycle = output.sent[:len(output.sent) // 2]
    assert output.sent[len(cycle):] == cycle  # o ciclo seguinte volta a posicionar o clique
    assert sum(event.dx for event, _ in cycle) == 301 and sum(event.dy for event, _ in cycle) == -99
    marks = [relative for event, relative in cycle if event.kind in ("button", "scroll")]
    assert marks == [False, False, True, True, True, False, True]
    assert not any(relative for event, relative in cycle if event.kind in ("move", "relative", "key"))


def test_click_after_turn_has_settled_goes_to_recorded_position():
    marks = []

    class RelativeOutput:
        def send(self, event, relative=False):
            marks.append(relative)

    player = Player(RelativeOutput())
    player.play([Event(0, "relative", dx=1), Event(0.02, "button", x=5, button="left", pressed=True),
                 Event(0.08, "button", x=5, button="left")], Playback())
    player.wait(5)
    assert marks == [False, True, False]


@pytest.mark.parametrize(
    ("interval", "speed", "relative"),
    [(0.03, 0.5, True), (0.03, 1, True), (0.03, 10, True),
     (0.2, 1, False), (0.2, 10, True)],
)
def test_click_reposition_threshold_uses_recorded_and_real_time(interval, speed, relative):
    marks = []

    class RelativeOutput:
        def send(self, event, relative=False):
            if event.kind == "button" and event.pressed:
                marks.append(relative)

    player = Player(RelativeOutput())
    player.play(
        [Event(0, "relative", dx=1), Event(interval, "button", x=5, button="left", pressed=True)],
        Playback(speed=speed, count=1),
    )
    player.wait(5)
    assert marks == [relative]
