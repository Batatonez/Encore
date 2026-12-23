from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from encore.model import Event
from encore.recorder import Recorder


def test_lifecycle_and_timestamps():
    times = iter([10, 10.25, 10.5, 11, 20, 20.125, 21])
    recorder = Recorder(clock=lambda: next(times))
    move = Event(99, "move", x=-2)
    scroll = Event(99, "scroll", dy=-1)
    assert not recorder.active
    recorder.feed(move)
    recorder.start()
    assert recorder.active
    recorder.feed(move)
    recorder.feed(scroll)
    assert recorder.stop() == [replace(move, t=0.25), replace(scroll, t=0.5), Event(1, "move")]
    assert not recorder.active
    assert recorder.stop() == []
    recorder.start()
    recorder.feed(move)
    assert recorder.stop() == [replace(move, t=0.125), replace(move, t=1)]


def test_ignores_unmatched_releases():
    recorder = Recorder(clock=lambda: 0)
    key = Event(0, "key", key="f8", pressed=True)
    button = Event(0, "button", button="left", pressed=True)
    key_up = replace(key, pressed=False)
    button_up = replace(button, pressed=False)
    recorder.start()
    for event in (key_up, button_up, key, key, button, key_up, key, key_up, button_up):
        recorder.feed(event)
    assert recorder.stop() == [key, key, button, key_up, key, key_up, button_up, Event(0, "move")]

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
    assert recorder.stop(drop_last_click=True) == [*first_click, right, key]

    recorder.start()
    recorder.feed(right)
    assert recorder.stop(drop_last_click=True) == [right]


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
    assert recorder.stop() == [shift, key, alt, replace(alt, pressed=False), move, move]
