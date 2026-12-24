import sys
from enum import Enum
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from encore.model import Event


# Fora do Windows, os testes usam os tipos do backend dummy.
if sys.platform != "win32":
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PYNPUT_BACKEND", "dummy")
        from encore import inputs
else:
    from encore import inputs

Key = inputs.keyboard.Key
KeyCode = inputs.keyboard.KeyCode
if Key.f8 is Key.alt:
    # No dummy, todos os membros de Key são aliases do mesmo VK zero.
    Key = Enum("Key", {name: KeyCode.from_vk(index)
                       for index, name in enumerate(Key.__members__, start=1)})


@pytest.fixture(autouse=True)
def distinct_dummy_keys(monkeypatch):
    monkeypatch.setattr(inputs.keyboard, "Key", Key)
    monkeypatch.setattr(inputs, "_windows_key_is_down", lambda vk: True)


@pytest.fixture
def hub():
    events, hotkeys = [], []
    return inputs.InputHub(events.append, hotkeys.append), events, hotkeys


def tap(listener, key, injected=False):
    listener._on_press(key, injected)
    listener._on_release(key, injected)


@pytest.mark.parametrize(
    "vk,scan,extended,expected",
    [
        (65, 0x1e, False, ("vk:65", "a")),
        (49, 0x02, False, ("vk:49", "1")),
        (97, 0x4f, False, ("vk:97", "vk:97")),
        (35, 0x4f, False, ("vk:97", "vk:97")),
        (35, 0x4f, True, ("end", "end")),
        (46, 0x53, False, ("vk:110", "vk:110")),
        (46, 0x53, True, ("delete", "delete")),
        (13, 0x1c, False, ("enter", "enter")),
        (13, 0x1c, True, ("vk:57357", "vk:57357")),
        (165, 0x38, True, ("alt_gr", "alt_gr")),
        (17, 0x1d, True, ("ctrl_r", "ctrl_r")),
        (18, 0x38, False, ("alt_l", "alt_l")),
        (16, 0x36, False, ("shift_r", "shift_r")),
    ],
)
def test_windows_key(vk, scan, extended, expected):
    assert inputs._windows_key(vk, scan, extended) == expected


@pytest.mark.parametrize(
    "vk,mapped,expected",
    [
        (65, 0x1E, (0x1E, False)),
        (97, 0x4F, (0x4F, False)),
        (37, 0xE04B, (0x4B, True)),
        (46, 0xE053, (0x53, True)),
        (165, 0xE038, (0x38, True)),
        (57357, 0, (0x1C, True)),
        (19, 0xE11D, (0xE11D, False)),
    ],
)
def test_windows_scan(vk, mapped, expected):
    assert inputs._windows_scan(vk, lambda _: mapped) == expected


def test_windows_filter_uses_vk_even_with_ctrl(hub, monkeypatch):
    listener, events, hotkeys = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    listener.set_hotkeys(["ctrl+a", "f8"])
    listener._on_press(Key.ctrl_r)
    tap(listener, KeyCode.from_char("\x01", vk=65))
    listener._on_release(Key.ctrl_r)

    def feed(vk, scan, flags, message):
        result = listener._win_key_filter(message, SimpleNamespace(vkCode=vk, scanCode=scan, flags=flags))
        assert result is False

    for flags in (0x10, 0x02):
        feed(119, 0x42, flags, 0x100)
        feed(119, 0x42, flags, 0x101)
    feed(13, 0x1c, 1, 0x104)
    feed(13, 0x1c, 1, 0x105)

    assert hotkeys == ["ctrl+a"]
    assert events == [
        Event(0, "key", key=Key.ctrl_r.name, pressed=True),
        Event(0, "key", key=Key.ctrl_r.name),
        Event(0, "key", key="vk:57357", pressed=True),
        Event(0, "key", key="vk:57357"),
    ]


@pytest.mark.parametrize("vk", [0, 255])
def test_windows_filter_ignores_invalid_vk(hub, monkeypatch, vk):
    listener, events, hotkeys = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    listener.set_hotkeys(["f8"])
    for message in (0x100, 0x101, 0x104, 0x105):
        result = listener._win_key_filter(
            message, SimpleNamespace(vkCode=vk, scanCode=0x42, flags=0)
        )
        assert result is False
    assert events == []
    assert hotkeys == []


def test_hotkey_exact_once_and_keeps_both_modifier_sides(hub):
    listener, events, hotkeys = hub
    listener.set_hotkeys(["f8", "ctrl+f9"])
    listener._on_press(Key.ctrl_l)
    listener._on_press(Key.ctrl_r)
    listener._on_release(Key.ctrl_l)
    tap(listener, Key.f8)
    listener._on_press(Key.f9)
    listener._on_press(Key.f9)
    listener._on_release(Key.ctrl_r)
    listener._on_release(Key.f9)
    tap(listener, Key.f8)
    tap(listener, Key.f8, injected=True)
    listener.set_hotkeys([])
    tap(listener, Key.f9)

    assert hotkeys == ["ctrl+f9", "f8"]
    assert [(event.key, event.pressed) for event in events] == [
        (Key.ctrl_l.name, True), (Key.ctrl_r.name, True), (Key.ctrl_l.name, False),
        ("f8", True), ("f8", False), (Key.ctrl_r.name, False), ("f9", True), ("f9", False),
    ]


@pytest.mark.parametrize("modifier", [Key.ctrl_l, Key.shift_r, Key.cmd_l])
def test_emergency_accepts_extra_modifiers_during_capture(hub, modifier):
    listener, events, hotkeys = hub
    captured = []
    listener.set_hotkeys(["f9", "ctrl+f10", "shift+f10"], emergency="f10")
    listener.capture_hotkey(captured.append)
    listener._on_press(modifier)
    listener._on_press(Key.f10)
    listener._on_press(Key.f10)
    listener._on_release(Key.f10)
    listener._on_release(modifier)
    tap(listener, Key.f9)

    assert hotkeys == ["f10"]
    assert captured == ["f9"]
    assert events == []


def test_emergency_requires_configured_modifiers_and_takes_priority(hub):
    listener, _, hotkeys = hub
    listener.set_hotkeys(["shift+f10", "ctrl+shift+f10"], emergency="ctrl+f10")
    listener._on_press(Key.shift_r)
    tap(listener, Key.f10)
    listener._on_press(Key.ctrl_l)
    tap(listener, Key.f10)
    listener.set_hotkeys(["ctrl+shift+f10"])
    tap(listener, Key.f10)

    assert hotkeys == ["shift+f10", "ctrl+f10", "ctrl+shift+f10"]


def test_windows_uses_only_async_held_modifiers_for_normal_hotkeys(hub, monkeypatch):
    listener, _, hotkeys = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    down = set()
    key_is_down = Mock(side_effect=down.__contains__)
    monkeypatch.setattr(inputs, "_windows_key_is_down", key_is_down)
    listener.set_hotkeys(["f8", "ctrl+f8"])

    def feed(vk, pressed=True):
        listener._win_key_filter(
            0x100 if pressed else 0x101,
            SimpleNamespace(vkCode=vk, scanCode=0, flags=0),
        )

    vk = inputs.VK
    for modifier in (vk.LCONTROL, vk.RCONTROL, vk.RMENU, vk.LWIN):
        feed(modifier)
        down.add(modifier)  # O Windows atualiza o estado depois do hook.

    down.difference_update((vk.LCONTROL, vk.RMENU, vk.LWIN))
    feed(vk.F8)
    feed(vk.F8, pressed=False)
    down.clear()
    feed(vk.F8)
    feed(vk.F8, pressed=False)
    assert hotkeys == ["ctrl+f8", "f8"]


def test_capture_priority_order_and_cancel(hub):
    listener, events, hotkeys = hub
    captured = []
    listener.set_hotkeys(["ctrl+alt+shift+f8", "f9"])
    listener.capture_hotkey(captured.append)
    tap(listener, Key.f9, injected=True)
    for key in (Key.shift_r, Key.alt_gr, Key.ctrl_r):
        listener._on_press(key)
    listener._on_press(Key.f8)
    listener._on_press(Key.f8)
    listener._on_release(Key.f8)
    for key in (Key.ctrl_r, Key.alt_gr, Key.shift_r):
        listener._on_release(key)

    listener.capture_hotkey(captured.append)
    listener.cancel_capture()
    tap(listener, Key.f9)

    assert captured == ["ctrl+alt+shift+f8"]
    assert hotkeys == ["f9"]
    assert events == []


def test_mouse_events_and_injected_filter(hub):
    listener, events, hotkeys = hub
    for injected in (False, True):
        listener._on_move(-420, 80, injected)
        listener._on_scroll(-420, 80, -1, 2, injected)
        for name in ("left", "right", "middle", "x1", "x2"):
            button = SimpleNamespace(name=name)
            listener._on_click(-420, 80, button, True, injected)
            listener._on_click(-420, 80, button, False, injected)
        listener._on_click(-420, 80, SimpleNamespace(name="unknown"), True, injected)

    assert hotkeys == []
    assert events == [
        Event(0, "move", x=-420, y=80),
        Event(0, "scroll", x=-420, y=80, dx=-1, dy=2),
        *[
            Event(0, "button", x=-420, y=80, button=name, pressed=pressed)
            for name in ("left", "right", "middle", "x1", "x2")
            for pressed in (True, False)
        ],
    ]


def test_listener_lifecycle(hub, monkeypatch):
    listener, events, _ = hub
    keyboards = [Mock(), Mock()]
    mice = [Mock(), Mock()]
    keyboard_listener = Mock(side_effect=keyboards)
    monkeypatch.setattr(inputs.keyboard, "Listener", keyboard_listener)
    monkeypatch.setattr(inputs.mouse, "Listener", Mock(side_effect=mice))

    listener.start()
    listener.start()
    assert keyboard_listener.call_count == 1
    listener.set_hotkeys(["f8"])
    listener._on_press(Key.f8)
    listener.stop()
    listener.stop()
    listener.start()
    tap(listener, Key.f7)
    listener.stop()

    assert events == [Event(0, "key", key="f7", pressed=True), Event(0, "key", key="f7")]
    for backend in keyboards + mice:
        assert backend.mock_calls == [call.start(), call.wait(), call.stop(), call.join()]


def test_output_dispatch_and_position(monkeypatch):
    buttons = Enum("Buttons", "left right middle x1 x2")
    keyboard_controller, mouse_controller = Mock(), Mock(position=(0, 0))
    monkeypatch.setattr(inputs, "_WINDOWS", False)
    monkeypatch.setattr(inputs.mouse, "Button", buttons)
    monkeypatch.setattr(inputs.keyboard, "Controller", lambda: keyboard_controller)
    monkeypatch.setattr(inputs.mouse, "Controller", lambda: mouse_controller)

    output = inputs.Output()
    output.send(Event(0, "key", key="vk:65", pressed=True))
    output.send(Event(0, "key", key="f8"))
    output.send(Event(0, "move", x=-515, y=123))
    assert mouse_controller.position == (-515, 123)

    mouse_controller.press.side_effect = lambda _: assert_position(-500, 120)
    mouse_controller.scroll.side_effect = lambda *_: assert_position(-40, 25)

    def assert_position(x, y):
        assert mouse_controller.position == (x, y)

    output.send(Event(0, "button", x=-500, y=120, button="x1", pressed=True))
    output.send(Event(0, "button", x=-500, y=120, button="x2"))
    output.send(Event(0, "scroll", x=-40, y=25, dx=1, dy=-2))

    assert keyboard_controller.mock_calls == [call.press(KeyCode.from_vk(65)), call.release(Key.f8)]
    assert mouse_controller.mock_calls == [call.press(buttons.x1), call.release(buttons.x2), call.scroll(1, -2)]


def test_windows_output_uses_scan_code_flags(monkeypatch):
    flags = SimpleNamespace(SCANCODE=8, EXTENDEDKEY=1)
    extended = {
        33: 0x49, 34: 0x51, 35: 0x4F, 36: 0x47,
        37: 0x4B, 38: 0x48, 39: 0x4D, 40: 0x50,
        45: 0x52, 46: 0x53,
        91: 0x5B, 92: 0x5C, 93: 0x5D, 111: 0x35, 163: 0x1D, 165: 0x38,
        173: 0x20, 174: 0x2E, 175: 0x30, 176: 0x19, 177: 0x10,
        178: 0x24, 179: 0x22, 181: 0x6D,
    }
    regular = {
        13: 0x1C, 65: 0x1E, 96: 0x52, 97: 0x4F, 98: 0x50, 99: 0x51,
        100: 0x4B, 101: 0x4C, 102: 0x4D, 103: 0x47, 104: 0x48, 105: 0x49,
        106: 0x37, 107: 0x4E, 109: 0x4A, 110: 0x53, 162: 0x1D, 164: 0x38,
    }
    mapping = {**extended, **regular, 108: 0, 144: 0x45}
    monkeypatch.setattr(inputs, "KEYBDINPUT", flags, raising=False)
    monkeypatch.setattr(inputs, "MapVirtualKey", lambda vk, mode: mapping[vk], raising=False)
    monkeypatch.setattr(inputs.keyboard, "KeyCode", SimpleNamespace(from_vk=lambda vk, **fields: (vk, fields)))

    for key, vk, fields in [
        *((vk, vk, {"_scan": scan, "_flags": 9}) for vk, scan in extended.items()),
        *((vk, vk, {"_scan": scan, "_flags": 8}) for vk, scan in regular.items()),
        (108, 108, {"_flags": 0}),
        (144, 144, {"_flags": 1}),
        (57357, 13, {"_scan": 0x1C, "_flags": 9}),
    ]:
        assert inputs._windows_output_key(f"vk:{key}") == (vk, fields)

def test_windows_emergency_uses_physical_ctrl_after_injected_release(hub, monkeypatch):
    listener, _, hotkeys = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    monkeypatch.setattr(inputs, "_windows_key_is_down", lambda vk: False)
    listener.set_hotkeys(["f8"], emergency="ctrl+q")
    listener._on_press(Key.ctrl_l)
    listener._win_key_filter(0x101, SimpleNamespace(vkCode=162, scanCode=0x1D, flags=0x10))
    tap(listener, Key.f8)
    listener.capture_hotkey(lambda _: pytest.fail("A emergência tem prioridade"))
    listener._win_key_filter(0x100, SimpleNamespace(vkCode=81, scanCode=0x10, flags=0))
    assert hotkeys == ["f8", "ctrl+q"]


def test_windows_hotkey_recovers_lost_release_but_ignores_repeat(hub, monkeypatch):
    listener, events, hotkeys = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    is_down = Mock(side_effect=[True, False])
    monkeypatch.setattr(inputs, "_windows_key_is_down", is_down)
    listener.set_hotkeys(["f10"])
    data = SimpleNamespace(vkCode=inputs.VK.F10, scanCode=0x44, flags=0)
    for _ in range(3):
        listener._win_key_filter(0x100, data)
    listener._win_key_filter(0x101, data)
    assert hotkeys == ["f10", "f10"]
    assert events == []


def test_windows_repeat_reaches_on_event(hub, monkeypatch):
    listener, events, _ = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    data = SimpleNamespace(vkCode=inputs.VK.BACK, scanCode=0x0E, flags=0)
    for message in (0x100, 0x100, 0x101):
        listener._win_key_filter(message, data)
    assert [(event.key, event.pressed) for event in events] == [("backspace", True)] * 2 + [("backspace", False)]


def test_fractional_scroll_keeps_independent_remainders_and_discards_injected(hub):
    listener, events, _ = hub
    assert inputs._scroll_steps(-90, 150) == (1, 30)
    assert inputs._scroll_steps(0, -30) == (0, -30)

    def wheel(message, delta, flags=0):
        data = SimpleNamespace(mouseData=(delta & 0xffff) << 16, flags=flags, pt=SimpleNamespace(x=3, y=7))
        assert listener._win_mouse_filter(message, data) is False

    for _ in range(3):
        wheel(0x020A, 30)
        wheel(0x020E, -30)
    wheel(0x020A, 120, flags=1)
    wheel(0x020E, -120, flags=2)
    assert events == []
    wheel(0x020A, -30)
    wheel(0x020E, -30)
    wheel(0x020A, -90)
    assert events == [Event(0, "scroll", x=3, y=7, dx=-1), Event(0, "scroll", x=3, y=7, dy=-1)]


def test_modifiers_released(monkeypatch):
    down = {inputs.VK.RMENU}
    monkeypatch.setattr(inputs, "_windows_key_is_down", down.__contains__)
    monkeypatch.setattr(inputs, "_WINDOWS", False)
    assert inputs.modifiers_released()
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    assert not inputs.modifiers_released()
    down.clear()
    assert inputs.modifiers_released()


@pytest.mark.parametrize(
    "pixel,origin,size,expected",
    [
        (0, 0, 1920, 0),
        (960, 0, 1920, 32768),
        (1919, 0, 1920, 65502),
        (-1280, -1280, 3200, 0),
        (0, -1280, 3200, 26215),
        (-1, -1080, 2160, 32738),
        (1920, -1280, 3200, 65535),
    ],
)
def test_windows_absolute_axis(pixel, origin, size, expected):
    assert inputs._absolute_axis(pixel, origin, size) == expected


@pytest.mark.parametrize("needs_correction", [False, True])
def test_windows_mouse_click_sequence(monkeypatch, needs_correction):
    api = Mock()
    api.GetSystemMetrics.side_effect = {76: -1280, 77: -1080, 78: 3200, 79: 2160}.__getitem__
    api.SetThreadDpiAwarenessContext.return_value = -1
    position = (0, -1)
    cursor = Mock(side_effect=[
        (-5, -5), (-1, -1) if needs_correction else position,
        position, position, position, position,
    ])
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    monkeypatch.setattr(inputs, "_user32", api, raising=False)
    monkeypatch.setattr(inputs, "_windows_cursor_position", cursor)
    monkeypatch.setattr(inputs, "_send_mouse", api.send)
    monkeypatch.setattr(inputs, "sleep", api.sleep)
    monkeypatch.setattr(inputs, "perf_counter", api.perf_counter)
    api.perf_counter.side_effect = [10.015, 10.020]
    monkeypatch.setattr(inputs.keyboard, "Controller", Mock())
    monkeypatch.setattr(inputs.mouse, "Controller", Mock())
    monkeypatch.setattr(inputs.mouse, "Button", Enum("Button", {"left": (4, 2, 0)}))

    output = inputs.Output()
    assert output.send(Event(0, "button", x=0, y=-1, button="left", pressed=True)) == 10.015
    assert output.send(Event(0, "button", x=0, y=-1, button="left")) == 10.020

    nudge = ((0x2001, 1, 0, 0), (0x2001, -1, 0, 0))
    assert api.mock_calls == [
        call.SetThreadDpiAwarenessContext(-3),
        *(call.GetSystemMetrics(metric) for metric in (76, 77, 78, 79)),
        call.send((0xC001, 26215, 32738, 0)),
        *([call.SetCursorPos(*position)] if needs_correction else []),
        call.sleep(0.015),
        call.send(*nudge),
        call.send((2, 0, 0, 0)),
        call.perf_counter(),
        call.sleep(0.005),
        call.send(*nudge),
        call.SetThreadDpiAwarenessContext(-1),
        call.SetThreadDpiAwarenessContext(-3),
        call.send((4, 0, 0, 0)),
        call.perf_counter(),
        call.sleep(0.005),
        call.send(*nudge),
        call.SetThreadDpiAwarenessContext(-1),
    ]


def test_windows_locked_cursor_is_never_repositioned(monkeypatch):
    api = Mock()
    api.SetThreadDpiAwarenessContext.return_value = 0
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    monkeypatch.setattr(inputs, "_user32", api, raising=False)
    monkeypatch.setattr(inputs, "_windows_cursor_position", lambda: (90, 90))
    monkeypatch.setattr(inputs, "_send_mouse", api.send)
    monkeypatch.setattr(inputs, "sleep", Mock())
    monkeypatch.setattr(inputs.keyboard, "Controller", Mock())
    monkeypatch.setattr(inputs.mouse, "Controller", Mock())
    monkeypatch.setattr(inputs.mouse, "Button", Enum("Button", {"left": (4, 2, 0)}))
    output = inputs.Output()
    output.send(Event(0, "relative", dx=700, dy=-3))
    output.send(Event(0, "button", x=5, y=5, button="left", pressed=True), relative=True)
    output.send(Event(0, "button", x=5, y=5, button="left"), relative=True)
    output.send(Event(0, "scroll", x=5, y=5, dy=1), relative=True)

    packets = [packet for sent in api.send.call_args_list for packet in sent.args]
    assert packets[0] == (0x2001, 700, -3, 0)
    assert not any(flags & 0x8000 for flags, *_ in packets)
    assert sum(dx for _, dx, _, _ in packets[1:]) == 0
    api.SetCursorPos.assert_not_called()


def test_tracked_move_reports_jump_but_not_screen_border(hub, monkeypatch):
    listener, events, _ = hub
    api = Mock()
    api.SetThreadDpiAwarenessContext.return_value = 0
    cursor = Mock(side_effect=[(0, 0), (50, 50), (99, 60)])
    monkeypatch.setattr(inputs, "_user32", api, raising=False)
    monkeypatch.setattr(inputs, "_windows_cursor_position", cursor)
    monkeypatch.setattr(inputs, "_windows_clip", lambda: (0, 0, 100, 100))
    monkeypatch.setattr(inputs, "_windows_off_screen", lambda position: False)
    listener._raw = Mock()

    def move(x, y, flags=0):
        data = SimpleNamespace(pt=SimpleNamespace(x=x, y=y), flags=flags)
        assert listener._win_mouse_filter(0x0200, data) is False

    move(3, 4)
    move(1, 1, flags=1)
    move(120, 60)
    move(130, 61)
    assert events == [
        Event(0, "move", x=3, y=4, dx=3, dy=4),
        Event(0, "move", x=120, y=60, dx=70, dy=10),
        Event(0, "move", x=130, y=61, dx=10, dy=1),
    ]


def test_raw_packets_filter_absolute_empty_and_injected(hub, monkeypatch):
    listener, events, _ = hub
    clip = [(0, 0, 1920, 1080)]
    monkeypatch.setattr(inputs, "_windows_clip", lambda: clip[0])

    def raw(dx, dy, flags=0, device=1):
        listener._on_raw(SimpleNamespace(
            dx=dx, dy=dy, flags=flags, header=SimpleNamespace(device=device)))

    raw(5, 5, flags=1)
    raw(0, 0)
    raw(1, 2, device=None)  # touchpad de precisão
    listener._injected_move = True
    raw(7, 7, device=None)
    clip[0] = (10, 20, 11, 21)
    raw(3, -4, flags=8)
    assert events == [Event(0, "relative", dx=1, dy=2),
                      Event(0, "relative", x=10, y=20, dx=3, dy=-4, pressed=True)]


def test_priority_follows_recording_and_leaves_power_saving(monkeypatch):
    api = Mock()
    states = []
    api.SetProcessInformation.side_effect = lambda process, kind, data, size: states.append((kind, data))
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    monkeypatch.setattr(inputs, "_kernel32", api, raising=False)
    monkeypatch.setattr(inputs, "_PowerThrottling", lambda *values: values, raising=False)
    monkeypatch.setattr(inputs, "byref", lambda value: value, raising=False)
    monkeypatch.setattr(inputs, "sizeof", len, raising=False)
    monkeypatch.setattr(inputs, "_RawMouse", Mock())
    listener = inputs.InputHub(Mock(), Mock())
    listener.start_motion()
    assert states == [(4, (1, 1, 0))]
    api.SetPriorityClass.assert_called_once_with(-1, 0x8000)
    listener.stop_motion()
    assert states[1:] == [(4, (1, 0, 0))]
    assert api.SetPriorityClass.call_args == call(-1, 0x20)
