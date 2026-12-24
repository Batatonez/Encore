import gc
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
        assert 0 < timeout <= 0.005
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
        assert now == (0.015 if mode == "time" else 0.02)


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
    # Movimentos vencidos se juntam, então cada ciclo pode ter um número diferente deles.
    second = [event for event, _ in output.sent].index(events[0], 1)
    cycle, following = output.sent[:second], output.sent[second:]
    for sent in (cycle, following):
        assert sum(event.dx for event, _ in sent) == 301 and sum(event.dy for event, _ in sent) == -99
    actions = [[item for item in sent if item[0].kind != "relative"] for sent in (cycle, following)]
    assert actions[0] == actions[1]  # o ciclo seguinte volta a posicionar o clique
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


FRAME = player_module._FRAME_SECONDS


class FakeTime:
    """Relógio falso: dormir e enviar avançam o tempo; `stalls` atrasa o envio de número n."""

    def __init__(self, monkeypatch, stalls=(), cost=0.0):
        self.now = 100.0
        self.sent = []
        self.stalls = dict(stalls)
        self.cost = cost
        self.on_sleep = None
        monkeypatch.setattr(player_module, "time", self)
        self.player = Player(self)
        monkeypatch.setattr(self.player._cancel, "wait", self.wait)

    def perf_counter(self):
        return self.now

    def sleep(self, delay):
        self.now += delay
        if self.on_sleep:
            self.on_sleep()

    def wait(self, delay):
        self.sleep(delay)
        return self.player._cancel.is_set()

    def send(self, event, relative=False):
        self.sent.append((self.now - 100, event))
        self.now += self.cost + self.stalls.get(len(self.sent), 0)

    def play(self, events, playback=None, intro=None):
        self.player.play(events, playback or Playback(), intro)
        self.player.wait(5)
        assert not self.player.active
        return self.sent


def taps(count, hold, gap, names="wasd"):
    events = []
    for index in range(count):
        start = index * (hold + gap)
        key = names[index % len(names)]
        events += [Event(start, "key", key=key, pressed=True), Event(start + hold, "key", key=key)]
    return events


def assert_minimum_between_changes(sent):
    last = {}
    for at, event in sent:
        control = event.key or event.button
        if control:
            assert at - last.get(control, -1) >= FRAME - 1e-9, event
            last[control] = at


def test_stall_shifts_the_rest_without_skipping_reordering_or_squeezing(monkeypatch):
    events = taps(6, 0.08, 0.05)
    sent = FakeTime(monkeypatch, stalls={3: 0.7}).play(events)
    assert [event for _, event in sent] == events
    times = [at for at, _ in sent]
    assert times[:3] == pytest.approx([event.t for event in events[:3]])
    # O envio 3 travou 0,7 s; o seguinte sai vencido e os demais guardam o espaço gravado.
    gaps = [b - a for a, b in zip(times[3:], times[4:])]
    assert gaps == pytest.approx([b.t - a.t for a, b in zip(events[3:], events[4:])])


def test_small_delays_do_not_accumulate(monkeypatch):
    events = taps(200, 0.06, 0.06)
    sent = FakeTime(monkeypatch, cost=0.02).play(events)
    assert [at for at, _ in sent] == pytest.approx([event.t for event in events])


@pytest.mark.parametrize("speed", [1, 10])
def test_click_send_cost_does_not_extend_transitions(monkeypatch, speed):
    class ClickClock(FakeTime):
        def send(self, event, relative=False):
            changed = self.now
            super().send(event, relative)
            return changed

    events = [Event(index * 0.04, "button", button="left", pressed=index % 2 == 0)
              for index in range(400)]
    sent = ClickClock(monkeypatch, cost=0.02).play(events, Playback(speed=speed))
    assert [event for _, event in sent] == events
    assert_minimum_between_changes(sent)
    interval = max(0.04 / speed, FRAME)
    assert [at for at, _ in sent] == pytest.approx([i * interval for i in range(len(events))])


@pytest.mark.parametrize("speed", [1, 10])
@pytest.mark.parametrize("kind", ["key", "button"])
def test_same_control_changes_at_most_once_per_frame_even_across_cycles(monkeypatch, speed, kind):
    names = {"key": "w"} if kind == "key" else {"button": "left"}
    events = [Event(t, kind, pressed=pressed, **names)
              for t, pressed in ((0, True), (0.01, False), (0.02, True), (0.03, False), (0.04, True))]
    intro = Profile("Início", "1" * 32, events=events[:2])
    sent = FakeTime(monkeypatch).play(events, Playback(speed=speed, count=3), intro)
    assert [event.pressed for _, event in sent] == [True, False] * 10
    assert_minimum_between_changes(sent)


def test_different_controls_and_key_repeat_do_not_wait(monkeypatch):
    events = [Event(0, "key", key="w", pressed=True), Event(0.005, "key", key="d", pressed=True),
              Event(0.01, "key", key="w", pressed=True), Event(0.015, "key", key="w", pressed=True),
              Event(0.05, "key", key="w"), Event(0.055, "key", key="d")]
    sent = FakeTime(monkeypatch).play(events)
    assert [at for at, _ in sent] == pytest.approx([event.t for event in events])


@pytest.mark.parametrize("speed", [1, 10])
def test_overdue_motion_merges_with_exact_sum_and_never_crosses_actions(monkeypatch, speed):
    events = []
    for index in range(600):
        t = index / 1000
        if index % 200 == 100:
            events.append(Event(t, "key", key="e", pressed=True))
        elif index % 200 == 150:
            events.append(Event(t, "key", key="e"))
        elif 300 <= index < 400:
            events.append(Event(t, "move", x=index, y=-index))
        else:
            events.append(Event(t, "relative", dx=index % 7 - 2, dy=-(index % 5)))
    sent = FakeTime(monkeypatch, stalls={20: 0.4}, cost=0.003).play(events, Playback(speed=speed))
    assert len(sent) < len(events)

    def summary(items):
        """Soma do giro e último destino em cada trecho entre ações."""
        parts, total = [], [0, 0]
        previous = None
        for event in items:
            if event.kind == "relative":
                total[0] += event.dx
                total[1] += event.dy
            elif event.kind == "move":
                if previous == "move":
                    parts.pop()
                parts.append((*total, event.x, event.y))
            else:
                # A soltura alongada até um quadro não segura o giro: a ordem entre os dois pode mudar.
                parts.append((*(total if event.pressed else ()), event.key, event.pressed))
            previous = event.kind
        return parts, total

    assert summary([event for _, event in sent]) == summary(events)
    assert_minimum_between_changes(sent)


def test_stop_is_immediate_during_the_minimum_wait(monkeypatch):
    clock = FakeTime(monkeypatch)

    def stop_soon():
        if clock.now >= 100.012:
            clock.player.stop()

    clock.on_sleep = stop_soon
    press = Event(0, "key", key="e", pressed=True)
    sent = clock.play([press, Event(0.001, "key", key="e"), replace(press, t=1)])
    assert [event.pressed for _, event in sent] == [True, False]
    assert sent[-1][0] < FRAME


def test_time_mode_ends_on_the_clock_despite_a_stall(monkeypatch):
    events = taps(50, 0.05, 0.05)
    clock = FakeTime(monkeypatch, stalls={3: 0.5})
    sent = clock.play(events, Playback(mode="time", seconds=1.03))
    assert [event for _, event in sent[:-1]] == events[:len(sent) - 1]
    assert 1.03 <= clock.now - 100 <= 1.03 + FRAME
    assert not sent[-1][1].pressed and len(sent) % 2 == 0
    assert_minimum_between_changes(sent)


@pytest.mark.parametrize("failure", [None, KEY])
def test_priority_is_raised_only_while_playing(monkeypatch, failure):
    calls = []
    monkeypatch.setattr(player_module, "prioritize", calls.append)
    finished = []
    player = Player(Output(fail_on=failure), on_finish=lambda error: finished.append(calls.copy()))
    player.play([KEY], Playback())
    player.wait(1)
    assert finished == [[True, False]]


def test_existing_objects_stay_out_of_garbage_collection_while_playing():
    frozen = []

    class Output:
        def send(self, event):
            frozen.append(gc.get_freeze_count())

    player = Player(Output())
    player.play([Event(0, "move")], Playback())
    player.wait(5)
    assert frozen[0] > 0 and gc.get_freeze_count() == 0


def tap(key, hold=0.1):
    return [Event(0, "key", key=key, pressed=True), Event(hold, "key", key=key)]


def part(events, speed=1.0, count=1):
    return Profile("Passo", "1" * 32, playback=Playback(speed=speed, count=7), events=events), count


def pressed_keys(sent):
    return "".join(event.key for _, event in sent if event.pressed)


def test_sequence_plays_steps_in_order_with_their_speeds(monkeypatch):
    clock = FakeTime(monkeypatch)
    progress = []
    clock.player._on_progress = lambda cycle: progress.append((cycle, *clock.player.position))
    rest = [Event(0.2, "wait")]
    intro, _ = part(tap("i") + rest)
    clock.player.play([], Playback(count=2), intro,
                      [part(tap("f") + rest, count=10), part(tap("v") + rest, 2)])
    clock.player.wait(5)
    assert pressed_keys(clock.sent) == "i" + ("f" * 10 + "v") * 2
    one = [(0, n) for n in range(1, 11)] + [(1, 1)]
    assert progress == [(cycle, *position) for cycle in (1, 2) for position in one]
    holds = {(down[1].key, round(up[0] - down[0], 2))
             for down, up in zip(clock.sent[::2], clock.sent[1::2])}
    assert holds == {("i", 0.1), ("f", 0.1), ("v", 0.05)}


@pytest.mark.parametrize("released", [True, False])
def test_sequence_keeps_the_minimum_between_steps(monkeypatch, released):
    clock = FakeTime(monkeypatch)
    events = tap("f", 0.001)[:2 if released else 1]
    clock.player.play([], Playback(count=3), None,
                      [part(events, 10, 2), part(events), part(events, 5)])
    clock.player.wait(5)
    assert pressed_keys(clock.sent) == "f" * 12
    assert_minimum_between_changes(clock.sent)


def test_sequence_time_mode_stops_in_the_middle_of_a_step(monkeypatch):
    clock = FakeTime(monkeypatch)
    clock.player.play([], Playback(mode="time", seconds=0.55), None,
                      [part(tap("f") + [Event(0.2, "wait")], count=2),
                       part(tap("v", 10))])
    clock.player.wait(5)
    assert pressed_keys(clock.sent) == "ffv"
    assert not clock.sent[-1][1].pressed
    assert clock.sent[-1][0] == pytest.approx(0.55, abs=0.002)


def test_sequence_stop_inside_a_step_releases_keys_and_skips_the_rest():
    output = Output()
    finished = []
    player = Player(output, on_finish=finished.append)
    player.play([], Playback(mode="forever"), None,
                [part([KEY], count=2), part([KEY, BUTTON, Event(60, "wait")], count=5),
                 part(tap("v"))])
    assert output.pressed.wait(2)
    assert player.position == (1, 1)
    player.stop()
    player.wait(1)
    assert not player.active
    assert not output.held
    assert finished == [None]
    assert not any(event.key == "v" for event in output.events)


def test_sequence_forever_repeats_until_stopped(monkeypatch):
    clock = FakeTime(monkeypatch)
    clock.player._on_progress = lambda cycle: cycle == 4 and clock.player.stop()
    clock.player.play([], Playback(mode="forever"), None, [part(tap("f"), count=2), part(tap("v"))])
    clock.player.wait(5)
    assert pressed_keys(clock.sent) == "ffv" * 3


def test_sequence_copies_each_profile_once(monkeypatch):
    clock = FakeTime(monkeypatch)
    seen = []
    monkeypatch.setattr(clock.player, "_play_cycle",
                        lambda events, *_: seen.append(events) or clock.now)
    farm, sell = part(tap("f")), part(tap("v"))
    clock.player.play([], Playback(), None, [farm, sell, farm])
    clock.player.wait(5)
    assert [events[0].key for events in seen] == ["f", "v", "f"]
    assert seen[0] is seen[2]


def turn_while_walking(stop=2.0):
    """Anda por `stop` segundos girando, com um clique no meio."""
    events = [Event(0.1, "key", key="w", pressed=True)]
    for index in range(1, round(stop / 0.008)):
        t = 0.1 + index * 0.008
        events.append(Event(t, "relative", dx=3))
        if index == 60:
            events.append(Event(t, "button", button="left", pressed=True, locked=True))
        elif index == 70:
            events.append(Event(t, "button", button="left", locked=True))
    return [*events, Event(0.1 + stop, "key", key="w")]


def ordered_after(sent, index):
    return [(at, event) for at, event in sent[index:] if event.kind != "button"]


# O giro 40 sai com W apertado; o envio 1 é o próprio W, que só então chega ao jogo.
@pytest.mark.parametrize("stalls", [{}, {1: 0.2}, {40: 0.3}, {10: 0.05, 55: 0.2, 150: 0.1}])
def test_walk_lasts_as_recorded_and_turns_stay_with_it_after_any_stall(monkeypatch, stalls):
    events = turn_while_walking()
    sent = FakeTime(monkeypatch, stalls=stalls).play(events)

    def ordered(items):
        return [event for event in items if event.kind != "button" or event.pressed]
    # Nada juntado, pulado ou fora de ordem; só a soltura de um clique atrasado sai mais tarde.
    assert ordered(event for _, event in sent) == ordered(events) and len(sent) == len(events)
    press, up = (at for at, event in sent if event.kind == "button")
    assert up - press == pytest.approx(0.08, abs=0.001)
    start = sent[0][0]
    assert sent[-1][0] - start == pytest.approx(2.0, abs=0.001)
    # Passado o engasgo, cada giro volta ao mesmo ponto da caminhada.
    settled = max([*stalls, 0]) + 45
    for at, event in ordered_after(sent, settled):
        assert at - start == pytest.approx(event.t - 0.1, abs=0.001)


def test_walk_that_starts_late_keeps_its_length_and_its_turns(monkeypatch):
    events = [Event(0, "relative", dx=1),
              *turn_while_walking()]
    sent = FakeTime(monkeypatch, stalls={1: 0.13}).play(events)
    start = sent[1][0]
    assert start == pytest.approx(0.13)
    assert [at - start for at, _ in sent[1:]] == pytest.approx([event.t - 0.1 for event in events[1:]])


@pytest.mark.parametrize("late", [0.004, 0.031, 0.2])
def test_quick_presses_keep_the_recorded_space_after_a_delay(monkeypatch, late):
    events = [Event(0, "relative", dx=1)]
    for index, key in enumerate("123"):
        events += [Event(0.01 + index * 0.01, "key", key=key, pressed=True),
                   Event(0.06 + index * 0.01, "key", key=key)]
    events.sort(key=lambda event: event.t)
    sent = FakeTime(monkeypatch, stalls={1: 0.01 + late}).play(events)
    presses = [at for at, event in sent if event.pressed]
    assert [b - a for a, b in zip(presses, presses[1:])] == pytest.approx([0.01, 0.01])


def test_tap_stretched_to_a_frame_does_not_push_the_next_ones(monkeypatch):
    events = taps(20, 0.02, 0.05)
    sent = FakeTime(monkeypatch).play(events)
    assert [at for at, event in sent if event.pressed] == pytest.approx(
        [event.t for event in events if event.pressed])
    assert_minimum_between_changes(sent)


@pytest.mark.parametrize("locked", [True, False])
def test_click_follows_what_was_recorded_about_the_cursor(monkeypatch, locked):
    marks = []

    class Clock(FakeTime):
        def send(self, event, relative=False):
            if event.kind in ("button", "scroll"):
                marks.append(relative)
            return super().send(event, relative)

    at = 0.2 if locked else 0.01  # o tempo desde o giro diria o contrário
    click = Event(at, "button", button="left", pressed=True, locked=locked)
    Clock(monkeypatch).play([Event(0, "relative", dx=5), click,
                             replace(click, t=at + 0.05, pressed=False),
                             Event(at + 0.1, "scroll", dy=1, locked=locked)])
    assert marks == [locked] * 3


def test_cursor_arrives_one_frame_before_a_free_click(monkeypatch):
    def played(*events):
        with monkeypatch.context() as patch:
            return FakeTime(patch).play(list(events))

    move = Event(0.1, "move", x=5, y=5)
    click = Event(0.103, "button", x=5, y=5, button="left", pressed=True, locked=False)
    release = replace(click, t=0.2, pressed=False)
    sent = played(move, click, release)
    arrived = next(at for at, event in sent if (event.x, event.y) == (5, 5))
    pressed = next(at for at, event in sent if event.pressed)
    assert pressed == pytest.approx(0.103) and pressed - arrived >= 0.017
    # Parado no lugar, ou com o cursor preso: nada muda.
    still = [move, replace(click, t=1), replace(release, t=1.1)]
    assert [event for _, event in played(*still)] == still
    held = [Event(0, "relative", dx=1), replace(click, locked=True), replace(release, locked=True)]
    assert [event for _, event in played(*held)] == held


def test_old_macro_is_thinned_but_keeps_turns_drags_and_last_points(monkeypatch):
    moves = [Event(index / 1000, "move", x=index, y=0) for index in range(200)]
    press = Event(0.4, "button", x=199, y=0, button="left", pressed=True)
    drag = [Event(0.41 + index / 1000, "move", x=199 + index % 9, y=index) for index in range(100)]
    release = Event(0.6, "button", x=drag[-1].x, y=99, button="left")
    turns = [Event(0.7 + index / 1000, "relative", dx=index % 5 - 2, dy=1) for index in range(100)]
    sent = [event for _, event in FakeTime(monkeypatch).play([*moves, press, *drag, release, *turns])]
    assert len(sent[:sent.index(press)]) < 40 and sent[sent.index(press) - 1].x == 199
    assert sent[sent.index(press):] == [press, *drag, release, *turns]


def test_cycles_start_on_the_recorded_beat(monkeypatch):
    events = [*taps(2, 0.1, 0.1), Event(0.5, "wait")]
    sent = FakeTime(monkeypatch, cost=0.004).play(events, Playback(count=20))
    starts = [at for at, _ in sent[::4]]
    assert starts == pytest.approx([index * 0.5 for index in range(20)], abs=0.001)


def test_failed_release_is_tried_again_and_reported(monkeypatch):
    finished = []

    class Refusing(FakeTime):
        def send(self, event, relative=False):
            super().send(event, relative)
            if len(self.sent) == 2:
                raise OSError("recusado")

    clock = Refusing(monkeypatch)
    clock.player._on_finish = finished.append
    clock.play([KEY, replace(KEY, t=0.1, pressed=False), Event(1, "scroll", dy=1)])
    assert [event.pressed for _, event in clock.sent] == [True, False, False]
    assert str(finished[0]) == "recusado"


def test_click_nudge_waits_apart_and_never_holds_a_key(monkeypatch):
    nudges = []

    class Nudging(FakeTime):
        def nudge(self, event):
            nudges.append((self.now - 100, event))

    click = Event(0.1, "button", button="left", pressed=True, locked=False)
    events = [Event(0, "key", key="w", pressed=True), click, Event(0.102, "key", key="w"),
              Event(0.2, "button", button="left", locked=False)]
    sent = Nudging(monkeypatch).play(events)
    times = {(event.kind, event.pressed): at for at, event in sent}
    assert times["key", False] == pytest.approx(0.102)
    assert [event.pressed for _, event in nudges] == [True, False]
    assert nudges[0][0] == pytest.approx(0.102) and nudges[1][0] == pytest.approx(0.205)


@pytest.mark.parametrize("kind, names", [("key", {"key": "e"}), ("button", {"button": "left", "locked": True})])
def test_late_press_keeps_its_length_without_holding_the_walk(monkeypatch, kind, names):
    events = [Event(0, "key", key="w", pressed=True), Event(0.1, "relative", dx=1),
              Event(0.14, kind, pressed=True, **names), Event(0.24, kind, **names),
              Event(0.25, "key", key="w")]
    sent = FakeTime(monkeypatch, stalls={2: 0.07}).play(events)
    at = {(event.kind, event.key, event.pressed): at for at, event in sent}
    name = names.get("key", "")
    assert at[kind, name, True] == pytest.approx(0.17)
    assert at[kind, name, False] == pytest.approx(0.27)
    assert at["key", "w", False] == pytest.approx(0.25)


def test_shortest_tap_does_not_hold_another_release(monkeypatch):
    events = [Event(0, "key", key="w", pressed=True), Event(0.97, "key", key="a", pressed=True),
              Event(0.98, "key", key="a"), Event(0.99, "key", key="w")]
    sent = FakeTime(monkeypatch).play(events)
    assert [(event.key, event.pressed) for _, event in sent] == [
        ("w", True), ("a", True), ("w", False), ("a", False)]
    assert [at for at, _ in sent] == pytest.approx([0, 0.97, 0.99, 0.97 + FRAME])


def test_next_press_and_free_cursor_wait_for_the_release_before_them(monkeypatch):
    tap = [Event(0, "key", key="shift_l", pressed=True), Event(0.01, "key", key="shift_l")]
    click = [Event(0.1, "button", x=5, button="left", pressed=True), Event(0.11, "button", x=5, button="left")]
    events = [*tap, Event(0.012, "key", key="e", pressed=True), Event(0.06, "key", key="e"),
              *click, Event(0.112, "move", x=90), Event(0.2, "scroll", x=90, dy=1)]
    sent = [event for _, event in FakeTime(monkeypatch).play(events) if event.t != 0.065]
    assert [event for event in sent if event in events] == events


@pytest.mark.parametrize("broken", ["nudge", "place"])
def test_button_is_released_even_if_the_helper_movement_fails(monkeypatch, broken):
    finished, ups = [], []

    class Broken(FakeTime):
        def nudge(self, event):
            if broken == "nudge":
                raise OSError("recusado")

        def send(self, event, relative=False):
            if broken == "place" and event.kind == "button" and not event.pressed and not relative:
                raise OSError("recusado")
            super().send(event, relative)
            ups.append(event.pressed)

    clock = Broken(monkeypatch)
    clock.player._on_finish = finished.append
    clock.play([Event(0, "button", button="left", pressed=True)])
    assert ups == [True, False]
    assert str(finished[0]) == "recusado"


def test_unreleased_button_goes_up_where_the_last_drag_ended(monkeypatch):
    drag = [Event(0, "button", x=5, button="left", pressed=True), Event(0.1, "button", x=300, button="left")]
    held = Event(0, "button", x=5, button="right", pressed=True)
    sent = FakeTime(monkeypatch).play([held, *drag])
    assert (sent[-1][1].button, sent[-1][1].x) == ("right", 300)


@pytest.mark.parametrize("between", [
    Event(0.985, "move", x=5), Event(0.985, "scroll", dy=1), Event(0.985, "key", key="a", pressed=True),
    Event(0.985, "button", button="left", pressed=True, locked=False)])
def test_nothing_that_waits_holds_the_walk(monkeypatch, between):
    events = [Event(0, "key", key="w", pressed=True), Event(0.97, "key", key="a", pressed=True),
              Event(0.98, "key", key="a"), between, Event(0.99, "key", key="w"),
              Event(1.2, "key", key="a"), Event(1.2, "button", button="left", locked=False)]
    sent = FakeTime(monkeypatch).play(events)
    at = next(at for at, event in sent if event.key == "w" and not event.pressed)
    assert at == pytest.approx(0.99)
    assert_minimum_between_changes(sent)


def test_key_repeat_left_over_does_not_press_again(monkeypatch):
    events = [Event(0, "key", key="w", pressed=True), Event(0.5, "key", key="a", pressed=True),
              Event(0.51, "key", key="a"), Event(0.512, "move", x=5),
              Event(0.513, "key", key="w", pressed=True), Event(0.52, "key", key="w")]
    sent = FakeTime(monkeypatch).play(events)
    assert [event.pressed for _, event in sent if event.key == "w"] == [True, False]


def test_modifier_and_button_wait_for_what_was_done_with_them(monkeypatch):
    events = [Event(0, "relative", dx=1), Event(0.01, "key", key="shift_l", pressed=True),
              Event(0.02, "key", key="1", pressed=True), Event(0.03, "key", key="1"),
              Event(0.04, "key", key="2", pressed=True), Event(0.05, "key", key="shift_l"),
              Event(0.06, "key", key="2")]
    names = [(event.key, event.pressed) for _, event in FakeTime(monkeypatch).play(events)]
    assert names.index(("2", True)) < names.index(("shift_l", False))


def test_time_limit_releases_everything_at_once(monkeypatch):
    nudges = []

    class Nudging(FakeTime):
        def nudge(self, event):
            nudges.append(self.now - 100)

    events = [Event(0, "key", key="w", pressed=True), Event(0.99, "key", key="a", pressed=True),
              Event(0.998, "button", button="left", pressed=True, locked=False), Event(3, "wait")]
    sent = Nudging(monkeypatch).play(events, Playback(mode="time", seconds=1))
    ups = [at for at, event in sent if not event.pressed]
    assert len(ups) == 3 and ups == pytest.approx([1] * 3)
    assert all(at >= 1 for at in nudges)
