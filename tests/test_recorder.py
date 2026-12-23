from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from encore.model import Event
from encore.recorder import Recorder


def test_lifecycle_and_timestamps():
    times = iter([10, 10.25, 10.5, 20, 20.125])
    recorder = Recorder(clock=lambda: next(times))
    move = Event(99, "move", x=-2)
    scroll = Event(99, "scroll", dy=-1)
    assert not recorder.active
    recorder.feed(move)
    recorder.start()
    assert recorder.active
    recorder.feed(move)
    recorder.feed(scroll)
    assert recorder.stop() == [replace(move, t=0.25), replace(scroll, t=0.5)]
    assert not recorder.active
    assert recorder.stop() == []
    recorder.start()
    recorder.feed(move)
    assert recorder.stop() == [replace(move, t=0.125)]


def test_ignores_unmatched_releases_and_key_repeat():
    recorder = Recorder(clock=lambda: 0)
    key = Event(0, "key", key="f8", pressed=True)
    button = Event(0, "button", button="left", pressed=True)
    key_up = replace(key, pressed=False)
    button_up = replace(button, pressed=False)
    recorder.start()
    for event in (key_up, button_up, key, key, button, key_up, key, key_up, button_up):
        recorder.feed(event)
    assert recorder.stop() == [key, button, key_up, key, key_up, button_up]

    recorder.start()
    recorder.feed(key)
    recorder.stop()
    recorder.start()
    recorder.feed(key_up)
    assert recorder.stop() == []


def test_drops_last_left_click_and_everything_after_it():
    recorder = Recorder(clock=lambda: 0)
    left = Event(0, "button", button="left", pressed=True)
    right = replace(left, button="right")
    first_click = [left, replace(left, pressed=False)]
    recorder.start()
    for event in [*first_click, right, left, Event(0, "move"), replace(left, pressed=False)]:
        recorder.feed(event)
    assert recorder.stop(drop_last_click=True) == [*first_click, right]

    recorder.start()
    recorder.feed(right)
    assert recorder.stop(drop_last_click=True) == [right]


def test_concurrent_key_repeat_records_one_press():
    recorder = Recorder(clock=lambda: 0)
    key = Event(0, "key", key="a", pressed=True)
    recorder.start()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(recorder.feed, [key] * 40))
    assert recorder.stop() == [key]
