import random
import time

import pytest

from encore.actions import Timeline
from encore.model import Event, Playback
from encore.player import Player


def move(t, x, y=0):
    return Event(t, "move", x=x, y=y)


def turn(t, dx=5):
    return Event(t, "relative", dx=dx)


def key(t, name, pressed=True):
    return Event(t, "key", key=name, pressed=pressed)


def button(t, name="left", pressed=True, x=10, y=10):
    return Event(t, "button", x=x, y=y, button=name, pressed=pressed)


def scroll(t, dy=-1):
    return Event(t, "scroll", x=10, y=10, dy=dy)


def click(t, x=10, name="left"):
    return [button(t, name, x=x), button(t + 0.1, name, False, x=x)]


def tap(t, name="e"):
    return [key(t, name), key(t + 0.1, name, False)]


def rows(events):
    return [(a.kind, a.name, round(a.start, 3), round(a.seconds, 3))
            for a in Timeline(events).actions]


def row(timeline, kind, number=0):
    return [i for i, a in enumerate(timeline.actions) if a.kind == kind][number]


def check(events):
    """Tempos em ordem e nenhum aperto sem soltura, nem soltura sem aperto."""
    assert all(a.t <= b.t for a, b in zip(events, events[1:]))
    held = set()
    for event in events:
        if event.kind in ("key", "button"):
            control = (event.kind, event.key or event.button)
            if event.pressed:
                held.add(control)
            else:
                held.remove(control)
    assert held == set()


def test_taps_holds_and_pauses():
    events = [*tap(0), *click(0.4), key(3, "w"), key(4.2, "w", False), Event(6, "wait")]
    assert rows(events) == [
        ("key", "e", 0, 0.1), ("button", "left", 0.4, 0.1), ("wait", "", 0.5, 2.5),
        ("key", "w", 3, 1.2), ("wait", "", 4.2, 1.8)]


def test_only_noticeable_pauses_are_waits():
    assert [a[0] for a in rows([*tap(0.49), *tap(1.0), *tap(1.6)])] == ["key", "key", "wait", "key"]
    assert rows(tap(2))[0] == ("wait", "", 0, 2)


def test_key_repeat_belongs_to_the_hold():
    events = [key(0, "w"), *(key(0.5 + i * 0.03, "w") for i in range(100)), key(5, "w", False)]
    assert rows(events) == [("key", "w", 0, 5)]
    assert Timeline(events).without([0]).events == []


def test_overlapping_actions_keep_start_order():
    events = [key(0, "w"), key(1, "shift_l"), *click(1.2), key(1.4, "w", False),
              key(1.5, "shift_l", False)]
    timeline = Timeline(events)
    assert rows(events) == [("key", "w", 0, 1.4), ("wait", "", 0, 1),
                            ("key", "shift_l", 1, 0.5), ("button", "left", 1.2, 0.1)]
    assert timeline.actions[1].held == (("key", "w"),)
    left = timeline.without([0])
    assert [e.key for e in left.events if e.kind == "key"] == ["shift_l", "shift_l"]
    assert [e.t for e in left.events] == [1, 1.2, 1.3, 1.5]


def test_mouse_movement_is_grouped():
    events = [move(0, 1), move(0.1, 2), key(0.15, "w"), move(0.2, 3), *click(0.3), move(0.5, 4),
              turn(0.6), turn(0.7), *click(0.8), turn(1.0), key(1.1, "w", False), move(1.2, 9)]
    assert [a[0] for a in rows(events)] == [
        "move", "key", "button", "move", "turn", "button", "move"]


def test_drag_owns_its_movement_and_a_shaky_click_does_not_drag():
    drag = [button(0), move(0.1, 200), move(0.2, 300), button(0.3, pressed=False, x=300)]
    assert rows(drag) == [("drag", "left", 0, 0.3)]
    shaky = [button(0), move(0.05, 12), button(0.1, pressed=False, x=12)]
    assert rows(shaky) == [("button", "left", 0, 0.1)]


def test_right_button_hold_keeps_the_camera_visible():
    events = [button(0, "right"), turn(0.1), turn(0.5), turn(0.9), button(1.2, "right", False)]
    assert rows(events) == [("button", "right", 0, 1.2), ("turn", "", 0.1, 0.8)]


def test_scroll_is_grouped_by_direction():
    events = [scroll(0), move(0.05, 3), scroll(0.1), scroll(0.2, 1)]
    assert [a[:2] for a in rows(events) if a[0] == "scroll"] == [("scroll", "down"), ("scroll", "up")]


MIXED = [move(0.1, 5), move(0.2, 6), *click(0.3), key(1.5, "w"), key(2.0, "w"), key(2.05, "w"),
         *tap(3.1), turn(3.3), turn(3.4), key(4.4, "w", False),
         button(4.5, "right"), move(4.6, 80), button(4.7, "right", False, x=80),
         scroll(4.8), scroll(4.9), Event(7, "wait")]


@pytest.mark.parametrize("index", range(len(Timeline(MIXED).actions)))
def test_deleting_any_action(index):
    timeline = Timeline(MIXED)
    action = timeline.actions[index]
    after = timeline.without([index]).events
    check(after)
    if action.kind == "wait":
        assert after[-1].t == pytest.approx(7 - action.seconds)
    else:
        assert set(after) < set(MIXED)  # nada mudou de lugar nem de hora
        assert after[-1] == MIXED[-1]


def test_deleting_a_wait_brings_the_rest_closer():
    timeline = Timeline([*tap(0), *tap(3.1, "q"), *tap(3.4, "r")])
    after = timeline.without([1]).events
    assert [round(e.t, 6) for e in after] == [0, 0.1, 0.1, 0.2, 0.4, 0.5]


def test_deleting_the_last_action_keeps_the_cycle_length():
    after = Timeline([*tap(0), *tap(2)]).without([2])
    assert after.events[-1] == Event(2.1, "wait")
    assert [a.kind for a in after.actions] == ["key", "wait"]


def test_deleting_movement_keeps_the_click_in_place():
    after = Timeline([move(0, 1), move(0.1, 50), *click(0.2, x=50)]).without([0])
    assert after.events == click(0.2, x=50)


@pytest.mark.parametrize("between, row_kind", [
    ([move(0.22, 50)], "move"),  # o movimento que trazia o cursor
    ([], "wait"),  # a pausa que soltava o cursor
])
def test_click_after_a_turn_still_goes_to_its_place(between, row_kind):
    """Logo após um giro, o player clicaria onde o cursor estivesse."""
    start = 0.23 if between else 3
    timeline = Timeline([turn(0.1), turn(0.2), *between, *click(start, x=50)])
    after = timeline.without([row(timeline, row_kind)])
    press = next(e for e in after.events if e.kind == "button")
    before = after.events[after.events.index(press) - 1]
    assert (before.kind, before.x, before.t) == ("move", 50, press.t)
    assert [a.kind for a in after.actions if a.kind != "wait"] == ["turn", "button"]
    sent = []

    class Output:
        def send(self, event, relative=False):
            sent.append((event.kind, event.x, relative))

    player = Player(Output())
    player.play(after.events, Playback(speed=10))
    player.wait(5)
    assert ("move", 50, False) in sent and ("button", 50, False) in sent


@pytest.mark.parametrize("seconds", [0.1, 0.3, 0.49, 0.5])
def test_shorter_wait_after_a_turn_is_safe_at_any_speed(seconds):
    timeline = Timeline([turn(0), *click(3, x=50)])
    after = timeline.with_wait(1, seconds)
    sent = []

    class Output:
        def send(self, event, relative=False):
            sent.append((event.kind, relative))

    player = Player(Output())
    player.play(after.events, Playback(speed=10))
    player.wait(5)
    assert sent == [("relative", False), ("move", False), ("button", False), ("button", False)]


def test_untouched_clicks_near_a_turn_get_nothing_extra():
    timeline = Timeline([turn(0), *click(0.3), *tap(3), turn(3.3), *click(3.6)])
    after = timeline.with_wait(row(timeline, "wait"), 1.3)
    assert [e.kind for e in after.events] == [e.kind for e in timeline.events]


def test_click_locked_during_a_turn_is_left_alone():
    timeline = Timeline([*tap(0), turn(1.0), *click(1.01), turn(1.12)])
    after = timeline.without([0])
    assert [e.kind for e in after.events] == ["relative", "button", "button", "relative"]


def test_position_before_a_click_goes_with_the_click():
    # É como o gravador devolve o cursor ao lugar do clique depois de um giro.
    timeline = Timeline([turn(0.1), move(0.3, 10, 10), *click(0.3)])
    assert [a.kind for a in timeline.actions] == ["turn", "button"]
    assert [e.kind for e in timeline.without([1]).events] == ["relative", "wait"]


def test_changing_a_wait_keeps_what_is_held():
    repeats = [key(1 + i * 0.5, "w") for i in range(4)]
    timeline = Timeline([key(0, "w"), *tap(0.2), *repeats, *click(3.3), key(4, "w", False)])
    wait = row(timeline, "wait")
    for seconds, repeated in [(10, 4), (1, 1)]:
        after = timeline.with_wait(wait, seconds)
        check([e for e in after.events if e not in repeats])
        assert after.actions[wait].seconds == pytest.approx(seconds)
        assert after.actions[0].seconds == pytest.approx(4 + seconds - 3)
        assert sum(e in repeats for e in after.events) == repeated
        assert all(a.t <= b.t for a, b in zip(after.events, after.events[1:]))


def test_first_and_last_waits_can_change():
    timeline = Timeline([*tap(2), Event(5, "wait")])
    assert timeline.with_wait(0, 1).events[0].t == 1
    after = timeline.with_wait(2, 7).events
    assert after[-1] == Event(pytest.approx(9.1), "wait") and after[:2] == tap(2)


def test_empty():
    assert Timeline([]).actions == [] == Timeline([]).events
    timeline = Timeline([key(0, "w"), key(9, "w", False), *tap(9.2)])
    assert timeline.without(range(len(timeline.actions))).events == []
    assert Timeline(tap(0)).without([0]).events == []  # sobrou só um instante vazio


def test_unfinished_press_lasts_until_the_end():
    timeline = Timeline([*tap(0), key(0.2, "w"), Event(5, "wait")])
    assert rows(timeline.events)[1:] == [("key", "w", 0.2, 4.8)]
    assert [e for e in timeline.without([1]).events if e.key == "w"] == []


def test_random_edits_never_leave_keys_held_or_time_out_of_order():
    choose = random.Random(7)
    for _ in range(150):
        events, held, now = [], {}, 0.0
        for _ in range(60):
            now += choose.choice([0.001, 0.05, 0.3, 1.7])
            kind = choose.choice(["move", "turn", "scroll", "key", "button", "key"])
            if kind in ("key", "button"):
                name = choose.choice(["w", "e"] if kind == "key" else ["left", "right"])
                pressed = (kind, name) not in held or kind == "key" and choose.random() < 0.3
                held[kind, name] = None
                if not pressed:
                    del held[kind, name]
                events.append(key(now, name, pressed) if kind == "key" else
                              button(now, name, pressed, x=choose.randrange(40)))
            else:
                events.append({"move": move, "turn": turn}[kind](now, 3) if kind != "scroll"
                              else scroll(now))
        events += [(key if kind == "key" else button)(now, name, False) for kind, name in held]
        timeline = Timeline(events)
        while timeline.actions:
            check(timeline.events)
            starts = [a.start for a in timeline.actions]
            assert starts == sorted(starts)
            waits = [i for i, a in enumerate(timeline.actions) if a.kind == "wait"]
            if waits and choose.random() < 0.3:
                timeline = timeline.with_wait(choose.choice(waits), choose.choice([0.1, 0.7, 4]))
            else:
                count = min(len(timeline.actions), choose.randint(1, 4))
                timeline = timeline.without(choose.sample(range(len(timeline.actions)), count))
        assert timeline.events == []


def test_large_macro_opens_fast():
    events = [e for i in range(75_000) for e in (*tap(i * 0.8), turn(i * 0.8 + 0.2), turn(i * 0.8 + 0.25))]
    started = time.perf_counter()
    timeline = Timeline(events)
    assert len(events) == 300_000 and len(timeline.actions) > 200_000
    assert time.perf_counter() - started < 1
