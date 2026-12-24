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
    return inputs.InputHub(events.append, lambda combo, late: hotkeys.append(combo)), events, hotkeys


def raw_key(listener, vk, scan=0, pressed=True, extended=False, device=1):
    listener._on_raw_key(SimpleNamespace(
        vk=vk, scan=scan, flags=2 * extended + (not pressed), late=0, header=SimpleNamespace(device=device)))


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


def test_windows_raw_key_uses_vk_even_with_ctrl(hub, monkeypatch):
    listener, events, hotkeys = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    listener.set_hotkeys(["ctrl+a", "f8"])
    raw_key(listener, 17, 0x1D, extended=True)
    for pressed in (True, False):
        raw_key(listener, 65, 0x1E, pressed)
    raw_key(listener, 17, 0x1D, False, extended=True)
    for pressed in (True, False):
        raw_key(listener, 119, 0x42, pressed, device=None)  # injetada pelo próprio macro
        raw_key(listener, 255, 0x2A, pressed, extended=True)  # Shift falso de tecla estendida
        raw_key(listener, 13, 0x1C, pressed, extended=True)

    assert hotkeys == ["ctrl+a"]
    assert events == [
        Event(0, "key", key="ctrl_r", pressed=True), Event(0, "key", key="ctrl_r"),
        Event(0, "key", key="vk:57357", pressed=True), Event(0, "key", key="vk:57357"),
    ]


def test_held_numpad_hotkey_fires_once_with_num_lock_on(hub, monkeypatch):
    listener, _, hotkeys = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    # O pacote traz End, mas o estado do Windows fica no Num 1.
    monkeypatch.setattr(inputs, "_windows_key_is_down", {97}.__contains__)
    listener.set_hotkeys(["vk:97"])
    for _ in range(3):
        raw_key(listener, 35, 0x4F)
    assert hotkeys == ["vk:97"]


def test_alt_gr_still_counts_as_ctrl_alt(hub, monkeypatch):
    listener, _, hotkeys = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    listener.set_hotkeys(["ctrl+alt+a"], emergency="ctrl+alt+q")
    raw_key(listener, 18, 0x38, extended=True)
    raw_key(listener, 65, 0x1E)
    raw_key(listener, 81, 0x10)
    assert hotkeys == ["ctrl+alt+a", "ctrl+alt+q"]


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
        raw_key(listener, vk, pressed=pressed)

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
    monkeypatch.setattr(inputs, "_WINDOWS", False)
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
    raw_key(listener, 162, 0x1D, False, device=None)
    tap(listener, Key.f8)
    listener.capture_hotkey(lambda _: pytest.fail("A emergência tem prioridade"))
    raw_key(listener, 81, 0x10)
    assert hotkeys == ["f8", "ctrl+q"]


def test_windows_hotkey_recovers_lost_release_but_ignores_repeat(hub, monkeypatch):
    listener, events, hotkeys = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    is_down = Mock(side_effect=[True, False, False])
    monkeypatch.setattr(inputs, "_windows_key_is_down", is_down)
    listener.set_hotkeys(["f10"])
    for _ in range(3):
        raw_key(listener, inputs.VK.F10, 0x44)
    raw_key(listener, inputs.VK.F10, 0x44, False)
    assert hotkeys == ["f10", "f10"]
    assert events == []


def test_windows_repeat_reaches_on_event(hub, monkeypatch):
    listener, events, _ = hub
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    for pressed in (True, True, False):
        raw_key(listener, inputs.VK.BACK, 0x0E, pressed)
    assert [(event.key, event.pressed) for event in events] == [("backspace", True)] * 2 + [("backspace", False)]


def test_fractional_scroll_keeps_independent_remainders_and_discards_injected(hub, monkeypatch):
    listener, events, _ = hub
    listener._raw = Mock()
    monkeypatch.setattr(inputs, "_lateness", lambda tick: 0)
    monkeypatch.setattr(inputs, "_windows_clip", lambda: (0, 0, 1920, 1080))
    assert inputs._scroll_steps(-90, 150) == (1, 30)
    assert inputs._scroll_steps(0, -30) == (0, -30)

    def wheel(message, delta, flags=0):
        data = SimpleNamespace(mouseData=(delta & 0xffff) << 16, flags=flags, time=0,
                               pt=SimpleNamespace(x=3, y=7))
        listener._on_hook(message, data)

    for _ in range(3):
        wheel(0x020A, 30)
        wheel(0x020E, -30)
    wheel(0x020A, 120, flags=1)
    wheel(0x020E, -120, flags=2)
    assert events == []
    wheel(0x020A, -30)
    wheel(0x020E, -30)
    wheel(0x020A, -90)
    assert events == [Event(0, "scroll", x=3, y=7, dx=-1, locked=False),
                      Event(0, "scroll", x=3, y=7, dy=-1, locked=False)]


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
    click = Event(0, "button", x=0, y=-1, button="left", pressed=True)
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
    assert output.send(click) == 10.015
    output.nudge(click)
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
        call.SetThreadDpiAwarenessContext(-1),
        call.SetThreadDpiAwarenessContext(-3),
        call.send(*nudge),
        call.SetThreadDpiAwarenessContext(-1),
        call.SetThreadDpiAwarenessContext(-3),
        call.send((4, 0, 0, 0)),
        call.perf_counter(),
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

    # Só o que foi gravado: nenhum movimento a mais.
    assert [packet for sent in api.send.call_args_list for packet in sent.args] == [
        (0x2001, 700, -3, 0), (2, 0, 0, 0), (4, 0, 0, 0), (0x0800, 0, 0, 120)]
    api.SetCursorPos.assert_not_called()


def test_tracked_move_reports_jump_but_not_screen_border(hub, monkeypatch):
    listener, events, _ = hub
    cursor = Mock(side_effect=[(0, 0), (50, 50), (99, 60)])
    monkeypatch.setattr(inputs, "_lateness", lambda tick: 0)
    monkeypatch.setattr(inputs, "_windows_cursor_position", cursor)
    monkeypatch.setattr(inputs, "_windows_clip", lambda: (0, 0, 100, 100))
    monkeypatch.setattr(inputs, "_windows_off_screen", lambda position: False)
    listener._raw = Mock()

    def move(x, y, flags=0):
        data = SimpleNamespace(pt=SimpleNamespace(x=x, y=y), flags=flags, time=0)
        listener._on_hook(0x0200, data)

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
    listener._raw = Mock()
    clip = [(0, 0, 1920, 1080)]
    monkeypatch.setattr(inputs, "_windows_clip", lambda: clip[0])

    def raw(dx, dy, flags=0, device=1):
        listener._on_raw(SimpleNamespace(
            dx=dx, dy=dy, flags=flags, buttons=0, late=0, header=SimpleNamespace(device=device)))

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
    api, clock = Mock(), Mock()
    states = []

    def set_information(process, kind, data, size):
        states.append((kind, data))
        return data[1] != 5  # o Windows 10 não conhece a opção do relógio

    api.SetProcessInformation.side_effect = set_information
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    monkeypatch.setattr(inputs, "_kernel32", api, raising=False)
    monkeypatch.setattr(inputs, "_winmm", clock, raising=False)
    monkeypatch.setattr(inputs, "_PowerThrottling", lambda *values: values, raising=False)
    monkeypatch.setattr(inputs, "byref", lambda value: value, raising=False)
    monkeypatch.setattr(inputs, "sizeof", len, raising=False)
    monkeypatch.setattr(inputs, "_RawMouse", Mock())
    before = sys.getswitchinterval()
    listener = inputs.InputHub(Mock(), Mock())
    assert listener.start_motion() == ""
    assert states == [(4, (1, 5, 0)), (4, (1, 1, 0))]
    assert sys.getswitchinterval() < before
    api.SetPriorityClass.assert_called_once_with(-1, 0x8000)
    assert listener.stop_motion() == ""
    assert states[2:] == [(4, (1, 0, 0))]
    assert api.SetPriorityClass.call_args == call(-1, 0x20)
    assert sys.getswitchinterval() == before
    assert clock.mock_calls == [call.timeBeginPeriod(1), call.timeEndPeriod(1)]


@pytest.fixture
def recording_hub(hub, monkeypatch):
    listener, events, _ = hub
    now = [0.0]
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    monkeypatch.setattr(inputs, "prioritize", Mock())
    monkeypatch.setattr(inputs, "_RawMouse", Mock())
    monkeypatch.setattr(inputs, "_lateness", lambda tick: 0)
    monkeypatch.setattr(inputs, "_windows_clip", lambda: None)
    monkeypatch.setattr(inputs, "_windows_cursor_position", lambda: (0, 0))
    monkeypatch.setattr(inputs, "_stopped_by_border", lambda *_: False)
    monkeypatch.setattr(inputs, "perf_counter", lambda: now[0])
    listener.start_motion()

    def raw(dx=1, buttons=0):
        listener._on_raw(SimpleNamespace(dx=dx, dy=0, flags=0, buttons=buttons, late=0,
                                         header=SimpleNamespace(device=1)))

    def hook(message, flags=0, data=0):
        listener._on_hook(message, SimpleNamespace(
            pt=SimpleNamespace(x=4, y=5), flags=flags, time=0, mouseData=data))

    return listener, events, now, raw, hook


def test_hook_buttons_keep_position_and_drain_keys_first(recording_hub):
    listener, events, _, raw, hook = recording_hub
    listener._raw.drain.side_effect = lambda: listener._handle_key("vk:65", "a", True)
    for message, data in ((0x0204, 0), (0x020C, 2 << 16)):
        hook(message, data=data)
    raw(0, 0x04)
    raw(0, 0x200)
    hook(0x0201, flags=1)  # injetado
    assert [event for event in events if event.kind == "button"] == [
        Event(0, "button", x=4, y=5, button="right", pressed=True, locked=False),
        Event(0, "button", x=4, y=5, button="x2", locked=False)]
    assert [event.kind for event in events] == ["key", "button", "key", "button", "key"]
    assert listener.stop_motion() == ""


def test_removed_hook_is_replaced_and_reported(recording_hub):
    listener, _, now, raw, hook = recording_hub
    hook(0x0200)
    raw()
    now[0] = 60  # mouse parado não é hook morto
    raw()
    hook(0x0200)
    listener._raw.hook_again.assert_not_called()
    for _ in range(20):
        now[0] += 0.05
        raw()
    listener._raw.hook_again.assert_called_once_with()
    assert "Confira o macro" in listener.stop_motion()


def test_click_the_hook_never_saw_is_reported(recording_hub):
    listener, _, _, raw, hook = recording_hub
    raw(0, 0x01)
    hook(0x0201)
    raw(0, 0x02)
    assert "Confira o macro" in listener.stop_motion()


def test_missing_mouse_capture_is_reported(recording_hub, monkeypatch):
    listener = recording_hub[0]
    listener.stop_motion()
    for hook, registered in ((None, True), (1, False)):
        raw = Mock(hook=hook)
        raw.start.return_value = registered
        monkeypatch.setattr(inputs, "_RawMouse", Mock(return_value=raw))
        assert "não liberou o mouse" in listener.start_motion()
        listener.stop_motion()


def test_refused_input_raises(monkeypatch):
    class Entry(type):
        def __mul__(cls, count):
            return lambda *items: items

    monkeypatch.setattr(inputs, "SendInput", lambda count, *_: count - 1, raising=False)
    monkeypatch.setattr(inputs, "INPUT", Entry("INPUT", (), {}), raising=False)
    monkeypatch.setattr(inputs, "sizeof", lambda _: 1, raising=False)
    with pytest.raises(OSError, match="administrador"):
        inputs._send_inputs(1, 2)


def test_click_tells_whether_the_cursor_is_still_clipped(recording_hub, monkeypatch):
    _, events, _, _, hook = recording_hub
    monkeypatch.setattr(inputs, "_windows_clip", lambda: (4, 5, 5, 6))
    hook(0x0201)
    monkeypatch.setattr(inputs, "_windows_clip", lambda: (0, 0, 1920, 1080))
    hook(0x0202)
    hook(0x020A, data=120 << 16)
    assert [event.locked for event in events] == [True, False, False]


def test_capture_stays_usable_until_its_thread_ends(recording_hub):
    listener, events, now, raw, hook = recording_hub
    capture = listener._raw

    def last_events():
        hook(0x0201)
        raw(0, 0x01)
        for _ in range(20):
            now[0] += 0.05
            raw()
        return True

    capture.stop.side_effect = last_events
    listener.stop_motion()
    capture.drain.assert_called_once_with()
    capture.hook_again.assert_called_once_with()
    assert events[0].kind == "button"
    hook(0x0201)  # uma thread que passou do prazo não quebra
    assert events[-1].kind == "button"


def test_capture_thread_that_does_not_end_is_reported(recording_hub):
    listener = recording_hub[0]
    listener._raw.stop.return_value = False
    assert "Confira o macro" in listener.stop_motion()


def test_hotkey_carries_how_late_it_arrived(monkeypatch):
    monkeypatch.setattr(inputs, "_WINDOWS", True)
    pressed = []
    listener = inputs.InputHub(Mock(), lambda *args: pressed.append(args))
    listener.set_hotkeys(["f8"], emergency="f9")
    for vk in (119, 120):
        listener._on_raw_key(SimpleNamespace(vk=vk, scan=0, flags=0, late=0.3, header=SimpleNamespace(device=1)))
    assert pressed == [("f8", 0.3), ("f9", 0.3)]


@pytest.mark.parametrize("retry, restart", [(True, None), (False, True), (False, False)])
def test_keyboard_that_does_not_come_back_is_restarted_or_reported(recording_hub, monkeypatch, retry, restart):
    listener = recording_hub[0]
    keys, fresh = Mock(), Mock()
    keys.register.side_effect = [False, retry]
    fresh.start.return_value = restart
    monkeypatch.setattr(inputs, "_RawInput", Mock(return_value=fresh))
    listener._keys = keys
    if retry or restart:
        assert listener.stop_motion() == ""
    else:
        with pytest.raises(OSError, match="atalhos pararam"):
            listener.stop_motion()
    assert listener._keys is (keys if retry else fresh if restart else None)
    assert keys.stop.called is not retry


def test_no_new_recording_while_the_old_capture_is_alive(recording_hub):
    listener = recording_hub[0]
    old = listener._raw
    old.stop.return_value = False
    listener.stop_motion()
    with pytest.raises(OSError, match="Tente de novo"):
        listener.start_motion()
    assert listener._raw is None
    old.alive = False
    assert listener.start_motion() == ""
