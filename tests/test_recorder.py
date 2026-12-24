from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from unittest.mock import Mock

import pytest

from encore.model import Event
from encore.recorder import Recorder


def test_lifecycle_and_timestamps():
    times = iter([10, 10.5, 10.75, 11, 12, 20, 20.125, 21])
    recorder = Recorder(clock=lambda: next(times))
    move = Event(0.25, "move", x=-2)  # chegou 0,25 s depois de acontecer
    scroll = Event(0.25, "scroll", dy=-1)
    assert not recorder.active
    recorder.feed(move)
    recorder.start()
    assert recorder.active
    recorder.feed(move)
    recorder.feed(scroll)
    assert recorder.stop() == [replace(move, t=0.25), replace(scroll, t=0.5), Event(1, "wait")]
    assert not recorder.active
    assert recorder.stop() == []
    recorder.start()
    recorder.feed(replace(move, t=0))
    assert recorder.stop() == [replace(move, t=0.125), Event(1, "wait")]


def test_ignores_unmatched_releases():
    recorder = Recorder(clock=lambda: 0)
    key = Event(0, "key", key="f8", pressed=True)
    button = Event(0, "button", button="left", pressed=True)
    key_up = replace(key, pressed=False)
    button_up = replace(button, pressed=False)
    recorder.start()
    for event in (key_up, button_up, key, key, button, key_up, key, key_up, button_up):
        recorder.feed(event)
    assert recorder.stop() == [key, key, button, key_up, key, key_up, button_up, Event(0, "wait")]

    recorder.start()
    recorder.feed(key)
    recorder.stop()
    recorder.start()
    recorder.feed(key_up)
    assert recorder.stop() == []


def test_drops_last_left_click_and_later_mouse_events():
    recorder = Recorder(clock=lambda: 0)
    left = Event(0, "button", button="left", pressed=True)
    right = replace(left, button="right")
    key = Event(0, "key", key="f8", pressed=True)
    first_click = [left, replace(left, pressed=False)]
    recorder.start()
    for event in [*first_click, right, left, key, Event(0, "move"), replace(left, pressed=False)]:
        recorder.feed(event)
    assert recorder.stop(drop_last_click=True) == [*first_click, right, key, Event(0, "wait")]

    recorder.start()
    recorder.feed(right)
    assert recorder.stop(drop_last_click=True) == [right, Event(0, "wait")]


def test_concurrent_key_repeat_records_all_presses():
    recorder = Recorder(clock=lambda: 0)
    key = Event(0, "key", key="a", pressed=True)
    recorder.start()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(recorder.feed, [key] * 40))
    assert recorder.stop() == [key] * 40 + [Event(0, "wait")]

def test_feed_returns_count_after_insertion():
    recorder = Recorder(clock=lambda: 0)
    key = Event(0, "key", key="f8", pressed=True)
    assert recorder.feed(key) == 0
    recorder.start()
    assert recorder.feed(replace(key, pressed=False)) == 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sorted(pool.map(recorder.feed, [key] * 40)) == list(range(1, 41))


def test_keyboard_only_stop_preserves_pause():
    times = iter([10, 11, 13])
    recorder = Recorder(clock=lambda: next(times))
    recorder.start()
    recorder.feed(Event(0, "key", key="f8", pressed=True))
    assert recorder.stop() == [Event(1, "key", key="f8", pressed=True), Event(3, "wait")]


def test_stop_drops_only_unreleased_modifiers_after_last_action():
    recorder = Recorder(clock=lambda: 0)
    shift = Event(0, "key", key="shift_l", pressed=True)
    alt = Event(0, "key", key="alt_l", pressed=True)
    ctrl = Event(0, "key", key="ctrl_l", pressed=True)
    key = Event(0, "key", key="vk:65", pressed=True)
    move = Event(0, "move")
    recorder.start()
    for event in (shift, key, ctrl, alt, replace(alt, pressed=False), move, ctrl):
        recorder.feed(event)
    recorder.cut = 0, "ctrl+f8"
    assert recorder.stop() == [shift, key, alt, replace(alt, pressed=False), move, Event(0, "wait")]


class FakeDesk:
    """Mouse de 1000 Hz com o hook e o Raw Input entregando o mesmo movimento."""

    def __init__(self, raw_first=False):
        self.now = 0.0
        self.recorder = Recorder(clock=lambda: self.now)
        self.recorder.start()
        self.cursor = (500, 500)
        self.anchor = None
        self.raw_first = raw_first
        self.sent = [0, 0]

    def turn(self, samples, dx, dy, frame=16):
        for index in range(samples):
            self.now += 0.001
            raw = Event(0, "relative", x=0, y=0, dx=dx, dy=dy)
            x, y = self.cursor
            move = Event(0, "move", x=x + 2 * dx, y=y + 2 * dy, dx=2 * dx, dy=2 * dy)
            for event in (raw, move) if self.raw_first else (move, raw):
                self.recorder.feed(event)
            self.cursor = (move.x, move.y)
            self.sent[0] += dx
            self.sent[1] += dy
            if self.anchor and index % frame == frame - 1:
                self.cursor = self.anchor
        if self.anchor:
            self.cursor = self.anchor

    def button(self, pressed, name="right"):
        self.recorder.feed(Event(0, "button", *self.cursor, button=name, pressed=pressed))

    def key(self, pressed=True, name="shift_l"):
        self.recorder.feed(Event(0, "key", key=name, pressed=pressed))


def total(events):
    turns = [event for event in events if event.kind == "relative"]
    return [sum(event.dx for event in turns), sum(event.dy for event in turns)]


@pytest.mark.parametrize("raw_first", [False, True])
@pytest.mark.parametrize("frame", [1, 16, 100])
def test_right_drag_turn_is_relative_from_first_to_last_sample(raw_first, frame):
    desk = FakeDesk(raw_first)
    desk.turn(1000, 0, 0)
    desk.turn(700, 1, 1)
    desk.now += 0.5
    free = desk.cursor
    desk.sent = [0, 0]
    desk.anchor = free
    desk.button(True)
    desk.turn(805, 3, -2, frame)
    desk.now += 2
    desk.turn(805, -1, 1, frame)
    sent = list(desk.sent)
    desk.button(False)
    desk.anchor = None
    desk.now += 0.3
    desk.turn(600, 1, 0)
    events = desk.recorder.stop()

    press, release = (i for i, event in enumerate(events) if event.kind == "button")
    assert {event.kind for event in events[:press]} == {"move"}
    assert {event.kind for event in events[press + 1:release]} == {"relative"}
    assert {event.kind for event in events[release + 1:]} == {"move", "wait"}
    assert total(events) == sent
    assert release - press < 1610 / 3
    # Cerca de um movimento a cada 8 ms, sem perder o último ponto.
    assert 600 / 9 < len(events) - release < 600 / 6
    assert (events[-2].x, events[-2].y) == desk.cursor
    assert all(event.dx == event.dy == 0 for event in events if event.kind == "move")
    assert [event.t for event in events] == sorted(event.t for event in events)


def test_lock_that_snaps_to_center_and_ends_while_locked():
    desk = FakeDesk()
    desk.turn(300, 1, 0)
    desk.sent = [0, 0]
    desk.cursor = desk.anchor = (400, 300)
    desk.turn(200, 5, 1)
    events = desk.recorder.stop()
    assert total(events) == desk.sent
    first = next(i for i, event in enumerate(events) if event.kind == "relative")
    assert {event.kind for event in events[:first]} == {"move"}
    assert {event.kind for event in events[first:-1]} == {"relative"}
    assert events[-1] == Event(desk.now, "wait")


def test_free_cursor_with_single_jump_stays_absolute():
    desk = FakeDesk()
    desk.turn(400, 1, 0)
    desk.cursor = (50, 60)
    desk.turn(400, 0, 1)
    assert {event.kind for event in desk.recorder.stop()} == {"move", "wait"}


def test_click_soon_after_unlock_keeps_its_position():
    desk = FakeDesk()
    desk.anchor = desk.cursor
    desk.button(True)
    desk.turn(200, 2, 0)
    desk.button(False)
    desk.anchor = None
    desk.turn(150, 1, 1)
    desk.button(True)
    events = desk.recorder.stop()
    release = next(i for i, event in enumerate(events) if event.kind == "button" and not event.pressed)
    assert {event.kind for event in events[release + 1:]} == {"move", "button", "wait"}
    assert total(events) == [400, 0]


def test_tiny_clip_locks_even_if_hook_never_shows_a_jump():
    recorder = Recorder(clock=lambda: 0)
    recorder.start()
    for _ in range(50):
        recorder.feed(Event(0, "move", x=9, y=9))
        recorder.feed(Event(0, "relative", x=9, y=9, dx=2, dy=-1, pressed=True))
    assert recorder.stop() == [
        Event(0, "relative", dx=2, dy=-1), Event(0, "relative", dx=98, dy=-49), Event(0, "wait")]


@pytest.mark.parametrize("raw_first", [False, True])
@pytest.mark.parametrize("samples", [1, 20, 60])
@pytest.mark.parametrize("recentered", [True, False])
def test_short_free_move_after_key_and_quick_click_keep_position(raw_first, samples, recentered):
    desk = FakeDesk(raw_first)
    desk.anchor = desk.cursor
    desk.turn(200, 2, 0)
    if not recentered:
        desk.turn(5, 2, 0)
        desk.cursor = desk.recorder._last  # soltou antes de o jogo recolocar o cursor
    desk.now += 0.02
    desk.key()
    desk.anchor = None
    sent = list(desk.sent)
    desk.now += 0.02
    desk.turn(samples, 1, 1)
    desk.button(True, "left")
    clicked = desk.cursor
    desk.now += 0.01
    events = desk.recorder.stop()
    assert total(events) == sent
    *_, move, click, end = events
    assert (move.kind, move.x, move.y) == ("move", *clicked)
    assert (click.kind, click.x, click.y) == ("button", *clicked)
    assert end.kind == "wait"


def test_click_where_game_dropped_the_cursor_is_positioned_without_a_move():
    desk = FakeDesk()
    desk.anchor = desk.cursor
    desk.turn(100, 2, 0)
    desk.key()
    desk.cursor = (900, 40)
    desk.now += 0.01
    desk.button(True, "left")
    move, click, _ = desk.recorder.stop()[-3:]
    assert (move.kind, move.x, move.y, click.kind) == ("move", 900, 40, "button")


def test_clicks_and_keys_during_continuous_turn_never_add_a_move():
    desk = FakeDesk()
    desk.anchor = desk.cursor
    for index in range(40):
        desk.turn(37, 2, -1)
        for frame_offset in (0, 3):
            # Clique com o cursor no ponto preso e no meio do quadro.
            desk.anchor, anchor = None, desk.anchor
            desk.turn(frame_offset, 2, -1)
            desk.anchor = anchor
            desk.button(True, "left")
            desk.key(index % 2 == 0)
            desk.button(False, "left")
        desk.turn(20, 2, -1)
    events = desk.recorder.stop()
    assert total(events) == desk.sent
    assert "move" not in {event.kind for event in events}


def test_long_keyboard_recording_does_not_pile_up_in_pending_tail():
    for locked in (False, True):
        desk = FakeDesk()
        desk.anchor = desk.cursor if locked else None
        desk.turn(100, 2, 0)
        desk.now += 1
        for index in range(1000):
            desk.now += 0.03
            desk.key(name="vk:87")
            assert len(desk.recorder._tail) <= 1
        desk.turn(100, 2, 0)
        events = desk.recorder.stop()
        assert {event.kind for event in events} == {"key", "wait", "relative" if locked else "move"}
        assert total(events) == (desk.sent if locked else [0, 0])


def test_stop_only_keeps_duration_without_touching_the_cursor():
    desk = FakeDesk()
    desk.turn(10, 1, 0)
    desk.now += 3
    events = desk.recorder.stop()
    assert events[-1] == Event(desk.now, "wait")
    assert (events[-2].x, events[-2].y) == desk.cursor and events[-2].t == pytest.approx(0.01)
    assert {event.kind for event in events[:-1]} == {"move"}


@pytest.mark.parametrize("raw_first", [False, True])
@pytest.mark.parametrize("offset", [(0, 0), (1, 0), (-1, -1), (7, 0), (400, 90)])
@pytest.mark.parametrize("from_anchor", [True, False])
def test_real_click_mid_frame_never_loses_turn(raw_first, offset, from_anchor):
    desk = FakeDesk(raw_first)
    anchor = desk.anchor = desk.cursor
    desk.turn(100, 9, -4)
    for _ in range(5):
        desk.anchor = None
        desk.turn(4, 30, 12)
        x, y = anchor if from_anchor else desk.cursor
        for pressed in (True, False):
            desk.recorder.feed(Event(0, "button", x=x + offset[0], y=y + offset[1],
                                     button="left", pressed=pressed))
        desk.turn(4, -3, 5)  # o jogo ainda não recolocou o cursor
        desk.anchor = desk.cursor = anchor
        desk.turn(40, 1, 1)
    events = desk.recorder.stop()
    assert total(events) == desk.sent
    assert {event.kind for event in events} == {"relative", "button", "wait"}


def test_click_records_whether_the_game_held_the_cursor():
    desk = FakeDesk()
    desk.turn(100, 1, 0)
    desk.button(True, "left")
    desk.button(False, "left")
    desk.now += 0.3
    desk.anchor = desk.cursor
    desk.turn(200, 2, 0)
    desk.now += 0.2  # parado, mirando: o tempo não diz se o cursor está preso
    desk.button(True, "left")
    desk.button(False, "left")
    desk.recorder.feed(Event(0, "scroll", *desk.cursor, dy=1))
    events = desk.recorder.stop()
    assert [event.locked for event in events if event.kind in ("button", "scroll")] == [
        False, False, True, True, True]


def test_turn_without_any_absolute_motion_is_kept():
    desk = FakeDesk()
    desk.turn(100, 1, 0)
    desk.now += 0.5
    for _ in range(300):  # o hook morreu, ou o jogo nem deixa o cursor andar
        desk.now += 0.001
        desk.recorder.feed(Event(0, "relative", dx=2, dy=-1))
    assert total(desk.recorder.stop()) == [600, -300]


def test_turn_keeps_direction_changes_and_the_time_of_the_last_piece():
    desk = FakeDesk()
    desk.anchor = desk.cursor
    desk.turn(100, 0, 1)
    for _ in range(5):
        desk.turn(20, 3, 1)
        desk.turn(20, -3, 1)
    desk.key()
    turns = [event for event in desk.recorder.stop() if event.kind == "relative"]
    assert sum(abs(event.dx) for event in turns) == 600
    assert turns[-1].t == pytest.approx(desk.now, abs=0.002)
    assert len(turns) < 150


def test_drag_path_is_kept_whole():
    desk = FakeDesk()
    desk.button(True, "left")
    desk.turn(50, 1, 0)
    desk.button(False, "left")
    assert [event.kind for event in desk.recorder.stop()].count("move") == 50


def test_shift_held_until_the_end_stays_when_the_hotkey_does_not_use_it():
    now = [0]
    recorder = Recorder(clock=lambda: now[0])
    shift = Event(0, "key", key="shift_l", pressed=True)
    recorder.start()
    recorder.feed(shift)
    now[0] = 2
    recorder.cut = 2, "f8"
    now[0] = 3  # a interface demorou a tratar o atalho
    assert recorder.feed(Event(0, "key", key="vk:65", pressed=True)) == 0
    assert recorder.stop() == [shift, Event(2, "wait")]


def test_stop_by_mouse_keeps_the_final_pause_and_a_click_that_was_not_the_stop():
    now = [0]
    recorder = Recorder(clock=lambda: now[0])
    press = Event(0, "button", button="left", pressed=True)
    click = [press, replace(press, pressed=False)]

    def record(*events):
        now[0] = 0
        recorder.start()
        for at, event in events:
            now[0] = at
            recorder.feed(event)
        now[0] += 0.1
        return recorder.stop(drop_last_click=True)

    key = Event(0, "key", key="vk:87", pressed=True)
    assert record((1, key), (6, click[0]), (6.05, click[1])) == [replace(key, t=1), Event(6, "wait")]
    scrolled = record((1, click[0]), (1, click[1]), (1, Event(0, "scroll", dy=1)))
    assert [event.kind for event in scrolled] == ["button", "button", "scroll", "wait"]
    old = record((1, click[0]), (1, click[1]), (5, key))
    assert [event.kind for event in old] == ["button", "button", "key", "wait"]


@pytest.mark.parametrize("kind", ["button", "scroll"])
def test_click_after_the_menu_frees_the_cursor_is_not_locked(kind):
    now = [0.0]
    recorder = Recorder(clock=lambda: now[0])
    recorder.start()
    for _ in range(50):
        now[0] += 0.008
        recorder.feed(Event(0, "relative", x=400, y=300, dx=3, pressed=True))
    now[0] += 0.1
    recorder.feed(Event(0, "key", key="esc", pressed=True))
    recorder.feed(Event(0, "key", key="esc"))
    now[0] += 0.1
    # O menu recolocou o cursor sozinho: nenhum movimento físico veio antes.
    event = Event(0, kind, x=700, y=200, locked=False, **(
        {"button": "left", "pressed": True} if kind == "button" else {"dy": 1}))
    recorder.feed(event)
    events = recorder.stop()
    assert [e.locked for e in events if e.kind == kind] == [False]
    assert total(events) == [150, 0]


def test_turns_8ms_apart_are_never_grouped():
    """O tamanho de cada pacote decide a aceleração do ponteiro no jogo que gira pelo cursor."""
    now = [0.0]
    recorder = Recorder(clock=lambda: now[0])
    recorder.start()
    turns = [(-4 if index // 25 % 2 else 7, 1) for index in range(100)]
    for index, (dx, dy) in enumerate(turns):
        now[0] = index * 0.008 + (0.004 if index % 3 == 1 else 0)  # com 4 ms de tremida
        recorder.feed(Event(0, "relative", dx=dx, dy=dy, pressed=True))
    assert [(event.dx, event.dy) for event in recorder.stop() if event.kind == "relative"] == turns


def test_stop_hotkey_cuts_when_it_was_pressed_not_when_it_was_handled(monkeypatch):
    from encore.ui import controller
    now = [10.0]
    recorder = Recorder(clock=lambda: now[0])
    recorder.start()
    recorder.feed(Event(0, "key", key="vk:87", pressed=True))
    now[0] = 12.3
    monkeypatch.setattr(controller.time, "perf_counter", lambda: now[0])
    app = Mock(recorder=recorder)
    app.settings.stop_hotkey, app.settings.record_hotkey = "f9", "f8"
    controller.Controller._hub_hotkey(app, "f8", 0.3)
    now[0] = 12.5
    assert recorder.stop()[-1] == Event(pytest.approx(2.0), "wait")


def test_capture_problem_is_shown_even_when_nothing_was_recorded():
    from encore.ui.controller import Controller
    app = Mock()
    app.hub.stop_motion.return_value = "Os atalhos pararam"
    app.recorder.stop.return_value = []
    app._target.events = []
    app._stop_capture = lambda drop: Controller._stop_capture(app, drop)
    Controller._finish_recording(app, False)
    assert app.notice.emit.call_args.args == ("Os atalhos pararam", True)


def test_first_of_two_stops_is_the_one_that_counts(monkeypatch):
    from encore.ui import controller
    now = [100.0]
    recorder = Recorder(clock=lambda: now[0])
    recorder.start()
    recorder.feed(Event(0, "key", key="vk:87", pressed=True))
    monkeypatch.setattr(controller.time, "perf_counter", lambda: now[0])
    app = Mock(recorder=recorder, _stops_pressed=0)
    app.settings.stop_hotkey, app.settings.record_hotkey = "f9", "f8"
    for now[0], late, combo in ((101.3, 0.3, "f8"), (101.4, 0.1, "f9")):
        controller.Controller._hub_hotkey(app, combo, late)
    assert recorder.stop()[-1] == Event(pytest.approx(1.0), "wait")


def test_click_before_the_first_movement_still_says_it_was_free():
    recorder = Recorder(clock=lambda: 0)
    recorder.start()
    recorder.feed(Event(0, "button", button="left", pressed=True, locked=False))
    assert recorder.stop()[0].locked is False
