"""Smoke tests for real Windows input injection and playback timing."""

import ctypes
from ctypes import wintypes
import statistics
import sys
import time

import pytest

if sys.platform != "win32":
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PYNPUT_BACKEND", "dummy")
        from encore import inputs
else:
    from encore import inputs

InputHub, Output = inputs.InputHub, inputs.Output
from encore.model import Event, Playback
from encore.player import Player
from encore.recorder import Recorder
from encore.ui.controller import Controller, State
from test_ui import FakeStore, app, profile  # noqa: F401 (fixture)


requires_windows = pytest.mark.skipif(sys.platform != "win32", reason="requires Windows hooks and SendInput")


def _eventually(predicate, timeout=1.0):
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        time.sleep(0.001)
    return predicate()


def _observe_until(predicate, timeout=0.1):
    """Give asynchronous hooks a bounded window to expose an unexpected event."""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        time.sleep(0.001)
    return predicate()


def _cursor_position():
    position = inputs._windows_cursor_position()
    assert position is not None, "GetCursorPos failed; desktop session may be unavailable"
    return position


@pytest.fixture
def mouse_window():
    user32 = inputs._user32
    user32.CreateWindowExW.argtypes = (
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p,
    )
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = (wintypes.HWND,)
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.WindowFromPoint.argtypes = (wintypes.POINT,)
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.PeekMessageW.argtypes = (
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
    )
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
    user32.DispatchMessageW.restype = wintypes.LPARAM
    previous = user32.SetThreadDpiAwarenessContext(-3)
    assert previous
    try:
        # WS_EX_NOACTIVATE | WS_EX_TOPMOST, WS_POPUP | WS_VISIBLE | SS_NOTIFY
        window = user32.CreateWindowExW(
            0x08000008, "STATIC", "Encore input test", 0x90000100,
            20, 20, 160, 120, None, None, None, None,
        )
        assert window, "Could not create a window on the interactive desktop"
        try:
            assert user32.WindowFromPoint(wintypes.POINT(100, 80)) == window
            yield window, (100, 80)
        finally:
            user32.DestroyWindow(window)
    finally:
        user32.SetThreadDpiAwarenessContext(previous)


def _mouse_window_messages(window):
    user32 = inputs._user32
    message = wintypes.MSG()
    while user32.PeekMessageW(ctypes.byref(message), window, 0, 0, 1):
        yield message
        user32.DispatchMessageW(ctypes.byref(message))


@requires_windows
def test_output_sends_raw_motion_after_each_button_transition(mouse_window):
    window, (x, y) = mouse_window
    user32 = inputs._user32

    class RawDevice(ctypes.Structure):
        _fields_ = [("page", wintypes.USHORT), ("usage", wintypes.USHORT),
                    ("flags", wintypes.DWORD), ("target", wintypes.HWND)]

    class RawHeader(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("size", wintypes.DWORD),
                    ("device", wintypes.HANDLE), ("param", wintypes.WPARAM)]

    class RawMouse(ctypes.Structure):
        _fields_ = [("header", RawHeader), ("flags", wintypes.USHORT),
                    ("buttons", wintypes.ULONG), ("raw_buttons", wintypes.ULONG),
                    ("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("extra_info", wintypes.ULONG)]

    user32.RegisterRawInputDevices.argtypes = (ctypes.POINTER(RawDevice), wintypes.UINT, wintypes.UINT)
    user32.RegisterRawInputDevices.restype = wintypes.BOOL
    user32.GetRawInputData.argtypes = (
        wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT), wintypes.UINT,
    )
    user32.GetRawInputData.restype = wintypes.UINT

    observed = []

    def pump():
        received_message = False
        for message in _mouse_window_messages(window):
            received_message = True
            if message.message == 0x00FF:  # WM_INPUT
                packet = RawMouse()
                size = wintypes.UINT(ctypes.sizeof(packet))
                read = user32.GetRawInputData(
                    message.lParam, 0x10000003, ctypes.byref(packet),
                    ctypes.byref(size), ctypes.sizeof(RawHeader),
                )
                if read == ctypes.sizeof(packet) and packet.header.type == 0 and not packet.header.device:
                    observed.append((time.perf_counter(), packet.buttons & 0xffff,
                                     packet.flags, packet.dx, packet.dy))
        return received_message

    def send_and_check(event, matches):
        quiet_since = time.perf_counter()
        while True:
            if pump():
                quiet_since = time.perf_counter()
            if time.perf_counter() - quiet_since >= 0.02:
                break
            time.sleep(0.001)
        observed.clear()
        start = time.perf_counter()
        output.send(event)
        if event.kind == "button":
            output.nudge(event)

        def received():
            pump()
            return matches()

        assert _eventually(received, timeout=max(0, start + 0.05 - time.perf_counter())), observed
        assert time.perf_counter() - start < 0.05, observed
        assert _cursor_position() == (event.x, event.y)

    def after_button(button):
        transition_seen = False
        for _, buttons, flags, dx, dy in observed:
            if transition_seen and not buttons and not flags & 1 and (dx, dy) in ((1, 0), (-1, 0)):
                return True
            transition_seen |= bool(buttons & button)
        return False

    output = Output()
    original = _cursor_position()
    down = False
    registered = False
    try:
        output.send(Event(0, "move", x=x - 10, y=y))
        registered = user32.RegisterRawInputDevices(
            ctypes.byref(RawDevice(1, 2, 0x100, window)), 1, ctypes.sizeof(RawDevice)
        )
        assert registered
        send_and_check(Event(0, "move", x=x, y=y),
                       lambda: any(not buttons and flags & 1 for _, buttons, flags, _, _ in observed))
        assert user32.WindowFromPoint(wintypes.POINT(x, y)) == window
        down = True
        send_and_check(Event(0, "button", x=x, y=y, button="left", pressed=True),
                       lambda: after_button(0x01))
        send_and_check(Event(0, "button", x=x, y=y, button="left"),
                       lambda: after_button(0x02))
        down = False
    finally:
        if down:
            output.send(Event(0, "button", x=x, y=y, button="left"))
        if registered:
            assert user32.RegisterRawInputDevices(
                ctypes.byref(RawDevice(1, 2, 1, None)), 1, ctypes.sizeof(RawDevice)
            )
        output.send(Event(0, "move", x=original[0], y=original[1]))


@requires_windows
def test_output_moves_cursor_to_exact_points(mouse_window):
    output = Output()
    original = _cursor_position()
    _, (x, y) = mouse_window
    points = ((x - 31, y - 23), (x + 57, y + 41))
    try:
        for point in points:
            output.send(Event(0, "move", x=point[0], y=point[1]))
            assert _eventually(lambda: _cursor_position() == point), (
                f"cursor did not reach exact point {point}; observed {_cursor_position()} "
                "(check interactive desktop/DPI context)"
            )
    finally:
        output.send(Event(0, "move", x=original[0], y=original[1]))


@requires_windows
def test_output_keys_have_expected_real_hook_metadata():
    from pynput import keyboard

    observed = []
    warming_up = True

    def event_filter(message, data):
        if message in (0x100, 0x101, 0x104, 0x105):
            if warming_up or data.vkCode != 135:
                observed.append((data.vkCode, data.scanCode, data.flags, message))
        return True

    listener = keyboard.Listener(win32_event_filter=event_filter)
    output = Output()
    keys = (
        ("vk:65", (65,), False), ("left", (37,), True), ("delete", (46,), True),
        ("up", (38,), True), ("insert", (45,), True), ("home", (36,), True),
        ("page_down", (34,), True), ("vk:111", (111,), True),
        ("ctrl_r", (163,), True), ("shift_l", (160,), False), ("vk:97", (97, 35), False),
    )
    listener.start()
    listener.wait()
    try:
        def warm_up():
            if any(vk == 135 and message in (0x101, 0x105) for vk, _, _, message in observed):
                return True
            output.send(Event(0, "key", key="f24", pressed=True))
            output.send(Event(0, "key", key="f24", pressed=False))
            return False

        assert _eventually(warm_up, timeout=2), f"hook did not see F24 release: {observed!r}"
        warming_up = False
        observed.clear()
        for name, _, _ in keys:
            output.send(Event(0, "key", key=name, pressed=True))
            output.send(Event(0, "key", key=name, pressed=False))
        expected = [(name, vks, extended, released)
                    for name, vks, extended in keys for released in (False, True)]
        _eventually(lambda: len(observed) >= len(expected), timeout=2)
        assert len(observed) == len(expected), f"expected {len(expected)} transitions, got {observed!r}"
        for (name, vks, extended, released), entry in zip(expected, observed):
            vk, scan, flags, message = entry
            assert vk in vks, f"{name}: expected VK in {vks}, got {entry!r}"
            assert message in ((0x101, 0x105) if released else (0x100, 0x104)), (
                f"{name}: unexpected transition {entry!r}"
            )
            assert scan != 0, f"{name}: zero scan code, got {entry!r}"
            assert flags & 0x10, f"{name}: missing LLKHF_INJECTED, got {entry!r}"
            assert bool(flags & 0x01) is extended, f"{name}: expected extended={extended}, got {entry!r}"
    finally:
        for name, _, _ in keys:
            output.send(Event(0, "key", key=name, pressed=False))
        listener.stop()
        listener.join()


@requires_windows
def test_input_hub_ignores_output_injected_key_and_motion():
    events, hotkeys = [], []
    hub = InputHub(events.append, lambda combo, late: hotkeys.append(combo))
    output = Output()
    hub.set_hotkeys(["f8"])
    hub.start()
    try:
        output.send(Event(0, "key", key="f8", pressed=True))
        output.send(Event(0, "key", key="f8", pressed=False))
        output.send(Event(0, "move", x=321, y=231))
        assert not _observe_until(lambda: bool(events or hotkeys)), (
            f"injected input reached InputHub during observation window: events={events!r}, hotkeys={hotkeys!r}"
        )
        assert events == [], f"injected input leaked to InputHub.on_event: {events!r}"
        assert hotkeys == [], f"injected F8 triggered InputHub.on_hotkey: {hotkeys!r}"
    finally:
        output.send(Event(0, "key", key="f8", pressed=False))
        hub.stop()


@requires_windows
def test_player_stop_releases_real_shift_promptly():
    output = Output()
    player = Player(output)
    player.play([Event(0, "key", key="shift_l", pressed=True), Event(5, "move", x=300, y=200)], Playback())
    try:
        assert _eventually(lambda: bool(ctypes.windll.user32.GetAsyncKeyState(0xA0) & 0x8000)), (
            "Player did not leave left Shift down; SendInput or interactive desktop is unavailable"
        )
        start = time.perf_counter()
        player.stop()
        player.wait(0.1)
        elapsed = time.perf_counter() - start
        assert not player.active, f"Player still active {elapsed * 1000:.1f} ms after stop/wait(100 ms)"
        assert elapsed < 0.1, f"stop cleanup took {elapsed * 1000:.1f} ms (limit 100 ms)"
        assert _eventually(lambda: not (ctypes.windll.user32.GetAsyncKeyState(0xA0) & 0x8000)), (
            "left Shift remains logically down after Player.wait(); release cleanup failed"
        )
    finally:
        player.stop()
        player.wait(1)
        output.send(Event(0, "key", key="shift_l", pressed=False))


@requires_windows
def test_player_5ms_schedule_has_low_median_lateness():
    sent = []

    class FakeOutput:
        def send(self, event):
            sent.append((event.t, time.perf_counter()))

    player = Player(FakeOutput())
    events = [Event(index * 0.005, "relative", dx=1) for index in range(100)]
    started = time.perf_counter()
    player.play(events, Playback())
    player.wait(2)
    assert len(sent) == 100, f"expected 100 scheduled events, got {len(sent)}; Player may have stalled"
    lateness_ms = [(actual - (started + target)) * 1000 for target, actual in sent]
    median_ms = statistics.median(lateness_ms)
    assert median_ms < 3, f"median Player scheduling lateness was {median_ms:.3f} ms (limit 3 ms)"

def test_print_screen_uses_fixed_extended_scan():
    def unexpected_mapping(vk):
        pytest.fail(f"MapVirtualKey foi chamado para o VK {vk}")

    assert inputs._windows_scan(inputs.VK.SNAPSHOT, unexpected_mapping) == (0x37, True)


TAG = 0x454E43  # marca a entrada do teste que conta como física
_PHYSICAL = {"w": 0x57, "f8": 0x77, "f10": 0x79, "right": 0x02}  # VK


def _physical(name, pressed):
    """Entrada real do Windows que o hub marcado abaixo aceita como sendo da pessoa."""
    if name == "right":
        packet = inputs.INPUT(type=inputs.INPUT.MOUSE, value=inputs.INPUT_union(
            mi=inputs.MOUSEINPUT(dwFlags=0x0008 if pressed else 0x0010, dwExtraInfo=TAG)))
    else:
        packet = inputs.INPUT(type=inputs.INPUT.KEYBOARD, value=inputs.INPUT_union(
            ki=inputs.KEYBDINPUT(wVk=_PHYSICAL[name], dwFlags=0 if pressed else 2, dwExtraInfo=TAG)))
    assert inputs.SendInput(1, ctypes.byref(packet), ctypes.sizeof(packet)) == 1


def _is_down(name):
    return inputs._windows_key_is_down(_PHYSICAL[name])


def _tagged_hub(on_event, on_hotkey):
    hub = InputHub(on_event, on_hotkey)
    on_hook, on_raw_key = hub._on_hook, hub._on_raw_key

    def hooked(message, data):
        if data.dwExtraInfo == TAG:
            data.flags &= ~0x03
        on_hook(message, data)

    def raw_key(packet):
        if packet.extra_info == TAG:
            packet.header.device = 1
        on_raw_key(packet)

    hub._on_hook, hub._on_raw_key = hooked, raw_key
    return hub


@requires_windows
@pytest.mark.parametrize("stop, phase, holding", [
    ("f8", State.RECORDING, True), ("f10", State.RECORDING, True), ("f10", State.PLAYING, True),
    ("f8", State.RECORDING, False), ("f10", State.RECORDING, False)])
def test_taking_over_from_the_macro_leaves_nothing_pressed(app, mouse_window, stop, phase, holding):  # noqa: F811
    """O macro segura W; a pessoa já segura W e o botão direito quando chega a vez dela, ou nada."""
    _, (x, y) = mouse_window
    original = _cursor_position()
    macro = [Event(0.1, "key", key="vk:87", pressed=True), Event(1.5, "key", key="vk:87"),
             Event(2, "wait")]
    store = FakeStore([profile(1, "Farm", events=macro)])
    store.settings.countdown = 0
    results, notices = [], []
    control = Controller(store, Recorder(), _tagged_hub, lambda on_progress, on_finish: Player(
        Output(), on_progress, on_finish, ready=inputs.modifiers_released))
    control.notice.connect(lambda text, error: notices.append(text))

    def reaches(predicate, timeout=3):
        def check():
            app.processEvents()
            return predicate()

        assert _eventually(check, timeout), (control.state, notices)

    try:
        Output().send(Event(0, "move", x=x, y=y))
        control.start()
        control.record_section(1, 1.2, (), lambda events, end: results.append(events))
        assert control.state is State.PLAYING, notices
        reaches(lambda: _is_down("w"))  # o macro apertou
        if holding:
            _physical("w", True)
            _physical("right", True)
            reaches(lambda: control.recorder.holding(("key", "vk:87"))
                    and control.recorder.holding(("button", "right")))
        reaches(lambda: control.state is phase)
        if phase is State.RECORDING:
            assert (_is_down("w"), _is_down("right")) == (holding, holding)
        if not holding:
            _physical("w", True)
            reaches(lambda: control.recorder.holding(("key", "vk:87")))
        if stop == "f8":
            _physical("w", False)
            reaches(lambda: not control.recorder.holding(("key", "vk:87")))
        _physical(stop, True)
        _physical(stop, False)
        reaches(lambda: control.state is State.IDLE)
        if stop == "f8":
            assert not _is_down("w") and _is_down("right") is holding
            events, = results
            assert [e.pressed for e in events if e.key] == [True, False] * (2 if holding else 3)
            assert [e.t for e in events if e.button and e.pressed] == ([1] if holding else [])
        else:
            assert results == [] and control.current.events == macro
        _physical("w", False)
        _physical("right", False)
        assert _eventually(lambda: not _is_down("w") and not _is_down("right"))
    finally:
        for name in _PHYSICAL:
            if _is_down(name):
                _physical(name, False)
        control.shutdown()
        Output().send(Event(0, "move", x=original[0], y=original[1]))
