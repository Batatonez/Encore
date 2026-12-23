"""Captura e reprodução de entradas com pynput."""

import sys
from threading import Lock, current_thread

from pynput import keyboard, mouse
from pynput._util import win32_vks as VK

from .model import Event


_WINDOWS = sys.platform == "win32"
_X11 = keyboard.Listener.__module__.endswith("._xorg")
if _WINDOWS:
    from ctypes import windll

    from pynput._util.win32 import KEYBDINPUT, MapVirtualKey

if _X11:
    from Xlib.ext.record import StartOfData
    from pynput._util.xorg_keysyms import KEYPAD_KEYS, KEYSYMS, SYMBOLS

    _KEYPAD_SYMBOLS = frozenset(KEYPAD_KEYS.values())

_MODIFIERS = {
    name: modifier
    for modifier in ("ctrl", "alt", "shift", "cmd")
    for name in (modifier, f"{modifier}_l", f"{modifier}_r")
}
_MODIFIERS.update(alt_gr="alt")
_BUTTONS = {"left", "right", "middle", "x1", "x2"}
_X_BUTTONS = {"button8": "x1", "button9": "x2"}

_WIN_SPECIAL = {
    VK.MENU: "alt", VK.LMENU: "alt_l", VK.RMENU: "alt_gr",
    VK.CONTROL: "ctrl", VK.LCONTROL: "ctrl_l", VK.RCONTROL: "ctrl_r",
    VK.SHIFT: "shift", VK.LSHIFT: "shift_l", VK.RSHIFT: "shift_r",
    VK.LWIN: "cmd_l", VK.RWIN: "cmd_r", VK.APPS: "menu",
    VK.BACK: "backspace", VK.CAPITAL: "caps_lock", VK.DELETE: "delete",
    VK.DOWN: "down", VK.END: "end", VK.RETURN: "enter", VK.ESCAPE: "esc",
    VK.HOME: "home", VK.LEFT: "left", VK.NEXT: "page_down",
    VK.PRIOR: "page_up", VK.RIGHT: "right", VK.SPACE: "space",
    VK.TAB: "tab", VK.UP: "up", VK.INSERT: "insert", VK.NUMLOCK: "num_lock",
    VK.PAUSE: "pause", VK.SNAPSHOT: "print_screen", VK.SCROLL: "scroll_lock",
    VK.MEDIA_PLAY_PAUSE: "media_play_pause", VK.MEDIA_STOP: "media_stop",
    VK.VOLUME_MUTE: "media_volume_mute", VK.VOLUME_DOWN: "media_volume_down",
    VK.VOLUME_UP: "media_volume_up", VK.MEDIA_PREV_TRACK: "media_previous",
    VK.MEDIA_NEXT_TRACK: "media_next",
    **{VK.F1 + index: f"f{index + 1}" for index in range(24)},
}
_WIN_MODIFIER_VKS = {name: vk for vk, name in _WIN_SPECIAL.items() if name in _MODIFIERS}


def _windows_key_is_down(vk):
    return bool(windll.user32.GetAsyncKeyState(vk) & 0x8000)


# Com Num Lock desligado, o hook informa o VK de navegação.
_NUMPAD_NAV = {
    VK.INSERT: VK.NUMPAD0, VK.END: VK.NUMPAD1, VK.DOWN: VK.NUMPAD2,
    VK.NEXT: VK.NUMPAD3, VK.LEFT: VK.NUMPAD4, VK.CLEAR: VK.NUMPAD5,
    VK.RIGHT: VK.NUMPAD6, VK.HOME: VK.NUMPAD7, VK.UP: VK.NUMPAD8,
    VK.PRIOR: VK.NUMPAD9, VK.DELETE: VK.DECIMAL,
}
# O Enter numérico usa o mesmo VK do Enter principal, com prefixo E0.
_NUMPAD_ENTER = 0xE000 | VK.RETURN
_WIN_EXTENDED_VKS = {
    VK.LEFT, VK.RIGHT, VK.UP, VK.DOWN, VK.INSERT, VK.DELETE,
    VK.HOME, VK.END, VK.PRIOR, VK.NEXT, VK.DIVIDE, VK.NUMLOCK,
    VK.RCONTROL, VK.RMENU, VK.LWIN, VK.RWIN, VK.APPS, VK.SNAPSHOT,
    VK.MEDIA_PLAY_PAUSE, VK.MEDIA_STOP, VK.MEDIA_PREV_TRACK, VK.MEDIA_NEXT_TRACK,
    VK.VOLUME_MUTE, VK.VOLUME_DOWN, VK.VOLUME_UP, VK.LAUNCH_MEDIA_SELECT,
}


def _windows_key(vk, scan, extended):
    """Converte os campos do hook em (tecla gravada, tecla do atalho)."""
    if vk == VK.RETURN and extended:
        vk = _NUMPAD_ENTER
    elif not extended and 0x47 <= scan <= 0x53:
        vk = _NUMPAD_NAV.get(vk, vk)
    elif vk == VK.SHIFT:
        vk = VK.RSHIFT if scan == 0x36 else VK.LSHIFT
    elif vk == VK.CONTROL:
        vk = VK.RCONTROL if extended else VK.LCONTROL
    elif vk == VK.MENU:
        vk = VK.RMENU if extended else VK.LMENU

    name = _WIN_SPECIAL.get(vk, f"vk:{vk}")
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return name, chr(vk).lower()
    return name, name


def _windows_scan(vk, map_scan):
    """Separa o prefixo E0 do scan code esperado por SendInput."""
    if vk == _NUMPAD_ENTER:
        return 0x1C, True
    scan = map_scan(vk)
    if scan >> 8 == 0xE0:
        return scan & 0xFF, True
    return scan, vk in _WIN_EXTENDED_VKS


def _windows_output_key(name):
    if name.startswith("vk:"):
        vk = int(name[3:])
    else:
        # alt_gr e alt_r representam o mesmo VK no Windows.
        vk = keyboard.Key[name].value.vk
    scan, extended = _windows_scan(vk, lambda code: MapVirtualKey(code, 4))
    if not 0 < scan <= 0xFF or vk in (VK.PAUSE, VK.NUMLOCK):
        return keyboard.KeyCode.from_vk(vk, _flags=KEYBDINPUT.EXTENDEDKEY if extended else 0)
    flags = KEYBDINPUT.SCANCODE | (KEYBDINPUT.EXTENDEDKEY if extended else 0)
    return keyboard.KeyCode.from_vk(vk & 0xFF, _scan=scan, _flags=flags)


def _key_names(key):
    if isinstance(key, keyboard.Key):
        return key.name, key.name
    if isinstance(key, keyboard.KeyCode):
        if _WINDOWS and key.vk is not None:
            return _windows_key(key.vk, getattr(key, "_scan", None) or 0, False)
        char = key.char
        vk = key.vk
        if vk is None and char and ord(char) <= 0xFF:
            base = char.lower() if _X11 else char.upper()
            vk = ord(base) if len(base) == 1 else ord(char)
        if vk is not None:
            name = f"vk:{vk}"
            if vk == 0xFE03 and _X11:
                return name, "alt_gr"
            token = char.lower() if char and char.isprintable() and char != "+" else name
            return name, token
    return None, None


if _X11:
    class _X11Listener:
        # O pynput sinaliza prontidão antes de o servidor ativar o XRecord.
        def _mark_ready(self):
            pass

        def _handler(self, reply):
            if reply.category == StartOfData:
                super()._mark_ready()
            super()._handler(reply)

        def _stop_platform(self):
            self._display_stop.record_disable_context(self._context)
            self._display_stop.flush()

    class _X11MouseListener(_X11Listener, mouse.Listener):
        pass

    class _X11KeyboardListener(_X11Listener, keyboard.Listener):
        def _event_to_key(self, display, event):
            # O backend achata o numpad para as teclas comuns. O keysym
            # sem modificadores identifica a mesma tecla no aperto e na soltura.
            symbol = display.keycode_to_keysym(event.detail, 0)
            if symbol in _KEYPAD_SYMBOLS or symbol == 0xFE03:
                return keyboard.KeyCode.from_vk(symbol)
            key = super()._event_to_key(display, event)
            if isinstance(key, keyboard.KeyCode) and symbol:
                _, char = SYMBOLS.get(KEYSYMS.get(symbol), (None, None))
                return keyboard.KeyCode(vk=symbol, char=char)
            return key


class InputHub:
    def __init__(self, on_event, on_hotkey):
        self._on_event = on_event
        self._on_hotkey = on_hotkey
        self._lock = Lock()
        self._hotkeys = set()
        self._emergency = ""
        self._down = {}
        self._hidden = set()
        self._capture = None
        self._listeners = ()

    def start(self):
        if self._listeners:
            return
        key_listener = _X11KeyboardListener if _X11 else keyboard.Listener
        mouse_listener = _X11MouseListener if _X11 else mouse.Listener
        options = {"win32_event_filter": self._win_key_filter} if _WINDOWS else {}
        listeners = (
            key_listener(on_press=self._on_press, on_release=self._on_release, **options),
            mouse_listener(on_move=self._on_move, on_click=self._on_click, on_scroll=self._on_scroll),
        )
        self._listeners = listeners
        for item in listeners:
            item.start()
            item.wait()

    def stop(self):
        listeners, self._listeners = self._listeners, ()
        for listener in listeners:
            listener.stop()
        for listener in listeners:
            if listener is not current_thread():
                listener.join()
        with self._lock:
            self._down.clear()
            self._hidden.clear()
            self._capture = None

    def set_hotkeys(self, hotkeys: list[str], emergency: str = ""):
        with self._lock:
            self._hotkeys = set(hotkeys)
            self._emergency = emergency

    def capture_hotkey(self, callback):
        with self._lock:
            self._capture = callback

    def cancel_capture(self):
        with self._lock:
            self._capture = None

    def _win_key_filter(self, message, data):
        # O callback padrão do Windows descarta o scan code e o prefixo E0.
        # False descarta apenas a conversão do pynput, sem bloquear a tecla.
        if message in (0x100, 0x101, 0x104, 0x105) and not data.flags & 0x12:
            name, token = _windows_key(data.vkCode, data.scanCode, bool(data.flags & 1))
            self._handle_key(name, token, message in (0x100, 0x104))
        return False

    def _on_press(self, key, injected=False):
        if not injected:
            self._handle_key(*_key_names(key), True)

    def _on_release(self, key, injected=False):
        if not injected:
            self._handle_key(*_key_names(key), False)

    def _handle_key(self, name, token, pressed):
        if name is None:
            return

        callback = None
        with self._lock:
            if not pressed:
                self._down.pop(name, None)
                if name in self._hidden:
                    self._hidden.remove(name)
                    return
            else:
                if _WINDOWS:
                    # O estado assíncrono da tecla deste evento ainda pode estar atrasado.
                    for held in tuple(self._down):
                        vk = _WIN_MODIFIER_VKS.get(held)
                        if held != name and vk is not None and not _windows_key_is_down(vk):
                            del self._down[held]
                            self._hidden.discard(held)
                already_down = name in self._down
                modifier = _MODIFIERS.get(token)
                self._down[name] = modifier
                if name in self._hidden:
                    return
                if not already_down:
                    mods = self._down.values()
                    prefix = [mod for mod in ("ctrl", "alt", "shift") if mod in mods]
                    combo = "+".join([*prefix, token])
                    *required, emergency_key = self._emergency.split("+")
                    if not modifier and token == emergency_key and all(mod in mods for mod in required):
                        self._hidden.add(name)
                        callback, combo = self._on_hotkey, self._emergency
                    elif self._capture is not None:
                        self._hidden.add(name)
                        if modifier or "cmd" in mods:
                            return
                        callback, self._capture = self._capture, None
                    elif not modifier and "cmd" not in mods and combo in self._hotkeys:
                        self._hidden.add(name)
                        callback = self._on_hotkey

        if callback is not None:
            callback(combo)
        else:
            self._on_event(Event(0, "key", key=name, pressed=pressed))

    def _on_move(self, x, y, injected=False):
        if not injected:
            self._on_event(Event(0, "move", x=x, y=y))

    def _on_click(self, x, y, button, pressed, injected=False):
        name = _X_BUTTONS.get(button.name, button.name)
        if not injected and name in _BUTTONS:
            self._on_event(Event(0, "button", x=x, y=y, button=name, pressed=pressed))

    def _on_scroll(self, x, y, dx, dy, injected=False):
        if not injected:
            self._on_event(Event(0, "scroll", x=x, y=y, dx=dx, dy=dy))


class Output:
    def __init__(self):
        self._keyboard = keyboard.Controller()
        self._mouse = mouse.Controller()

    def send(self, event: Event):
        if event.kind == "key":
            if _WINDOWS:
                key = _windows_output_key(event.key)
            elif event.key.startswith("vk:"):
                key = keyboard.KeyCode.from_vk(int(event.key[3:]))
            else:
                key = keyboard.Key[event.key]
            action = self._keyboard.press if event.pressed else self._keyboard.release
            action(key)
            return

        position = (event.x, event.y)
        if event.kind == "move" or self._mouse.position != position:
            self._mouse.position = position
        if event.kind == "button":
            name = event.button
            if _X11:
                name = {"x1": "button8", "x2": "button9"}.get(name, name)
            action = self._mouse.press if event.pressed else self._mouse.release
            action(mouse.Button[name])
        elif event.kind == "scroll":
            self._mouse.scroll(event.dx, event.dy)
