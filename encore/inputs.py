"""Captura e reprodução de entradas com pynput."""

import sys
from contextlib import suppress
from ctypes import c_short
from threading import Event as Signal, Lock, Thread, current_thread
from time import perf_counter, sleep

from pynput import keyboard, mouse
from pynput._util import win32_vks as VK

from .model import Event, MODIFIER_KEYS


_WINDOWS = sys.platform == "win32"
if _WINDOWS:
    from ctypes import (POINTER, WINFUNCTYPE, Structure, WinDLL, byref, c_int, c_size_t, c_void_p,
                        sizeof, windll, wintypes)

    from pynput._util.win32 import INPUT, INPUT_union, KEYBDINPUT, MOUSEINPUT, MapVirtualKey, SendInput

    _user32 = windll.user32
    _user32.GetCursorPos.argtypes = (POINTER(wintypes.POINT),)
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.SetCursorPos.argtypes = (c_int, c_int)
    _user32.SetCursorPos.restype = wintypes.BOOL
    _user32.GetSystemMetrics.argtypes = (c_int,)
    _user32.GetSystemMetrics.restype = c_int
    _user32.SetThreadDpiAwarenessContext.argtypes = (c_void_p,)
    _user32.SetThreadDpiAwarenessContext.restype = c_void_p
    _user32.GetAsyncKeyState.argtypes = (c_int,)
    _user32.GetAsyncKeyState.restype = c_short
    MapVirtualKey.restype = wintypes.UINT
    SendInput.restype = wintypes.UINT

    class _RawDevice(Structure):
        _fields_ = [("page", wintypes.USHORT), ("usage", wintypes.USHORT),
                    ("flags", wintypes.DWORD), ("target", wintypes.HWND)]

    class _RawHeader(Structure):
        _fields_ = [("type", wintypes.DWORD), ("size", wintypes.DWORD),
                    ("device", wintypes.HANDLE), ("param", wintypes.WPARAM)]

    class _RawPacket(Structure):
        _fields_ = [("header", _RawHeader), ("flags", wintypes.USHORT),
                    ("buttons", wintypes.ULONG), ("raw_buttons", wintypes.ULONG),
                    ("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("extra_info", wintypes.ULONG)]

    class _RawKey(Structure):
        _fields_ = [("header", _RawHeader), ("scan", wintypes.USHORT), ("flags", wintypes.USHORT),
                    ("reserved", wintypes.USHORT), ("vk", wintypes.USHORT),
                    ("message", wintypes.UINT), ("extra_info", wintypes.ULONG)]

    class _HookMouse(Structure):
        _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", c_size_t)]

    _HookProc = WINFUNCTYPE(wintypes.LPARAM, c_int, wintypes.WPARAM, POINTER(_HookMouse))

    # Instância própria: os argtypes de windll.user32 são compartilhados com o pynput.
    _raw32 = WinDLL("user32")
    _raw32.CreateWindowExW.argtypes = (
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        c_int, c_int, c_int, c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, c_void_p)
    _raw32.CreateWindowExW.restype = wintypes.HWND
    _raw32.DestroyWindow.argtypes = (wintypes.HWND,)
    _raw32.RegisterRawInputDevices.argtypes = (POINTER(_RawDevice), wintypes.UINT, wintypes.UINT)
    _raw32.RegisterRawInputDevices.restype = wintypes.BOOL
    _raw32.GetRawInputData.argtypes = (
        wintypes.HANDLE, wintypes.UINT, c_void_p, POINTER(wintypes.UINT), wintypes.UINT)
    _raw32.GetRawInputData.restype = wintypes.UINT
    _raw32.GetMessageW.argtypes = (POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
    _raw32.PeekMessageW.argtypes = (*_raw32.GetMessageW.argtypes, wintypes.UINT)
    _raw32.DispatchMessageW.argtypes = (POINTER(wintypes.MSG),)
    _raw32.DispatchMessageW.restype = wintypes.LPARAM
    _raw32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    _raw32.SetWindowsHookExW.argtypes = (c_int, _HookProc, wintypes.HINSTANCE, wintypes.DWORD)
    _raw32.SetWindowsHookExW.restype = wintypes.HHOOK
    _raw32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
    _raw32.CallNextHookEx.argtypes = (wintypes.HHOOK, c_int, wintypes.WPARAM, POINTER(_HookMouse))
    _raw32.CallNextHookEx.restype = wintypes.LPARAM
    _raw32.GetClipCursor.argtypes = (POINTER(wintypes.RECT),)
    _raw32.GetClipCursor.restype = wintypes.BOOL
    _raw32.MonitorFromPoint.argtypes = (wintypes.POINT, wintypes.DWORD)
    _raw32.MonitorFromPoint.restype = wintypes.HMONITOR

    class _PowerThrottling(Structure):
        _fields_ = [("version", wintypes.ULONG), ("control", wintypes.ULONG), ("state", wintypes.ULONG)]

    _kernel32 = WinDLL("kernel32")
    _kernel32.GetTickCount.restype = wintypes.DWORD
    _kernel32.GetCurrentThread.restype = wintypes.HANDLE
    _kernel32.SetThreadPriority.argtypes = (wintypes.HANDLE, c_int)
    _kernel32.SetProcessInformation.argtypes = (wintypes.HANDLE, c_int, c_void_p, wintypes.DWORD)
    _kernel32.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _winmm = WinDLL("winmm")

_BUTTONS = {"left", "right", "middle", "x1", "x2"}

# Mensagens do hook de mouse; os botões laterais dependem do mouseData.
_WM_MOUSEMOVE, _WM_MOUSEWHEEL, _WM_MOUSEHWHEEL = 0x0200, 0x020A, 0x020E
_WM_BUTTONS = {
    0x0201: ("left", True), 0x0202: ("left", False), 0x0204: ("right", True), 0x0205: ("right", False),
    0x0207: ("middle", True), 0x0208: ("middle", False), 0x020B: ("x", True), 0x020C: ("x", False),
}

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
_WIN_VKS = {name: vk for vk, name in _WIN_SPECIAL.items()}
_WIN_VKS.update(cmd=VK.LWIN, alt_r=VK.RMENU)
_WIN_MODIFIER_VKS = {vk for name, vk in _WIN_VKS.items() if name in MODIFIER_KEYS}


def prioritize(active):
    """Enquanto grava ou repete, passa na frente dos programas comuns e sai do modo de economia."""
    # Quem espera o GIL só o recebe depois deste prazo. Com o relógio do Windows no padrão,
    # de 15,6 ms, os 5 ms do Python viram até 15.
    sys.setswitchinterval(0.001 if active else 0.005)
    if not _WINDOWS:
        return
    (_winmm.timeBeginPeriod if active else _winmm.timeEndPeriod)(1)
    process = -1  # o próprio processo
    # ProcessPowerThrottling: EXECUTION_SPEED desligado e, no Windows 11, o relógio de 1 ms
    # mantido mesmo com a janela coberta pelo jogo. O Windows 10 só aceita o primeiro.
    for control in (5, 1):
        throttling = _PowerThrottling(1, control if active else 0, 0)
        if _kernel32.SetProcessInformation(process, 4, byref(throttling), sizeof(throttling)):
            break
    _kernel32.SetPriorityClass(process, 0x8000 if active else 0x20)  # ABOVE_NORMAL ou NORMAL


def boost_thread():
    """A captura e a repetição quase só esperam, mas quando acordam têm hora marcada."""
    if _WINDOWS:
        _kernel32.SetThreadPriority(_kernel32.GetCurrentThread(), 2)  # HIGHEST


def _lateness(tick):
    """Há quantos segundos, no mínimo, o Windows carimbou a entrada com `tick`."""
    late = (_kernel32.GetTickCount() - tick) & 0xFFFFFFFF
    # O carimbo anda de 16 em 16 ms: abaixo disso não diz nada.
    return max(0, late - 16) / 1000 if late < 0x80000000 else 0


def _windows_key_is_down(vk):
    return bool(windll.user32.GetAsyncKeyState(vk) & 0x8000)


def _absolute_axis(pixel, origin, size):
    # Arredonda para cima para cair dentro do pixel após a divisão do Windows.
    return max(0, min(65535, ((pixel - origin) * 65536 + size - 1) // size))


def _windows_cursor_position():
    point = wintypes.POINT()
    if _user32.GetCursorPos(byref(point)):
        return point.x, point.y


def _send_inputs(*inputs):
    if SendInput(len(inputs), (INPUT * len(inputs))(*inputs), sizeof(INPUT)) != len(inputs):
        raise OSError("o Windows recusou a entrada. Se o jogo estiver aberto como administrador, "
                      "abra o Encore como administrador também")


def _send_mouse(*packets):
    _send_inputs(*(
        INPUT(type=INPUT.MOUSE, value=INPUT_union(
            mi=MOUSEINPUT(dwFlags=flags, dx=dx, dy=dy, mouseData=data)))
        for flags, dx, dy, data in packets
    ))


def _send_key(key, pressed):
    _send_inputs(INPUT(type=INPUT.KEYBOARD, value=INPUT_union(ki=KEYBDINPUT(**key._parameters(pressed)))))


def _ensure_cursor_pixel(position):
    if _windows_cursor_position() != position:
        _user32.SetCursorPos(*position)


def _windows_move(position):
    x, y = position
    left, top, width, height = (_user32.GetSystemMetrics(metric) for metric in (76, 77, 78, 79))
    # MOVE | ABSOLUTE | VIRTUALDESK
    _send_mouse((0xC001, _absolute_axis(x, left, width), _absolute_axis(y, top, height), 0))
    _ensure_cursor_pixel(position)


def _windows_clip():
    rect = wintypes.RECT()
    if _raw32.GetClipCursor(byref(rect)):
        return rect.left, rect.top, rect.right, rect.bottom


def _windows_off_screen(position):
    return not _raw32.MonitorFromPoint(wintypes.POINT(*position), 0)


def _tiny(clip):
    return clip is not None and clip[2] - clip[0] <= 8 and clip[3] - clip[1] <= 8


def _stopped_by_border(target, cursor):
    """O cursor não chegou ao destino por causa da borda da tela ou da área do ClipCursor."""
    clip = _windows_clip()
    if clip is not None and not _tiny(clip):
        left, top, right, bottom = clip
        if cursor == (max(left, min(right - 1, target[0])), max(top, min(bottom - 1, target[1]))):
            return True
    return _windows_off_screen(target)


class _RawInput:
    """Entrega entradas físicas (WM_INPUT) em uma thread com janela só de mensagens.

    O Windows não espera por ela, então não atrasa ninguém nem pode ser desligada por demora.
    """

    def __init__(self, usage, handlers):
        self._usage = usage  # 2 é o mouse e 6 o teclado
        self._handlers = handlers  # o que fazer com o pacote de cada um
        self._ready = Signal()
        self._window = None
        self._registered = False
        self._thread = Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()
        self._ready.wait()
        return self._registered

    def stop(self):
        """Espera a fila acabar. Devolve False se a thread não terminou a tempo."""
        _raw32.PostThreadMessageW(self._thread.native_id, 0x0012, 0, 0)  # WM_QUIT
        self._thread.join(2)
        return not self.alive

    @property
    def alive(self):
        return self._thread.is_alive()

    def register(self):
        """Cada dispositivo tem um destino só no processo: registrar aqui tira de onde estava."""
        # RIDEV_INPUTSINK recebe mesmo com o jogo em primeiro plano.
        devices = (_RawDevice * len(self._handlers))(
            *(_RawDevice(1, usage, 0x100, self._window) for usage in self._handlers))
        return bool(_raw32.RegisterRawInputDevices(devices, len(devices), sizeof(_RawDevice)))

    def _run(self):
        try:
            _user32.SetThreadDpiAwarenessContext(-3)  # PER_MONITOR_AWARE
            boost_thread()
            self._registered = self._open()
            self._ready.set()
            if self._registered:
                message = wintypes.MSG()
                while _raw32.GetMessageW(byref(message), None, 0, 0) > 0:
                    self._handle(message)
                # O WM_QUIT passa na frente do que ainda estava na fila. Sem o registro,
                # nada novo chega e a drenagem tem fim.
                self._unregister()
                self.drain()
        finally:
            self._close()
            self._ready.set()

    def _open(self):
        self._window = _raw32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, -3, None, None, None)
        return bool(self._window) and self.register()

    def _close(self):
        if self._registered:
            self._unregister()
        if self._window:
            _raw32.DestroyWindow(self._window)

    def _unregister(self):
        self._registered = False
        _raw32.RegisterRawInputDevices(byref(_RawDevice(1, self._usage, 1, None)), 1, sizeof(_RawDevice))

    def drain(self):
        message = wintypes.MSG()
        while _raw32.PeekMessageW(byref(message), self._window, 0x00FF, 0x00FF, 1):
            self._handle(message)

    def _handle(self, message):
        if message.message == 0x00FF:  # WM_INPUT
            packet = _RawPacket()
            size = wintypes.UINT(sizeof(packet))
            read = _raw32.GetRawInputData(
                message.lParam, 0x10000003, byref(packet), byref(size), sizeof(_RawHeader))
            if read <= sizeof(packet):  # o erro é 0xFFFFFFFF
                usage = 2
                if packet.header.type == 1:
                    usage, packet = 6, _RawKey.from_buffer(packet)
                packet.late = _lateness(message.time)
                self._handlers[usage](packet)
        _raw32.DispatchMessageW(byref(message))


class _RawMouse(_RawInput):
    """O movimento físico e, para gravar, também o hook de mouse e o teclado na mesma thread.

    Só o hook informa onde o cursor estava. Uma thread só para tudo mantém a ordem real.
    """

    def __init__(self, on_packet, on_key=None, on_hook=None):
        super().__init__(2, {2: on_packet} if on_key is None else {2: on_packet, 6: on_key})
        self._on_hook = on_hook
        self.hook = None

    def _open(self):
        if self._on_hook is not None:
            self._proc = _HookProc(self._hooked)
            self.hook_again()
        return super()._open()

    def _close(self):
        super()._close()
        if self.hook:
            _raw32.UnhookWindowsHookEx(self.hook)

    def hook_again(self):
        """Instala o hook; se o Windows desligou o anterior por demora, põe outro no lugar."""
        previous, self.hook = self.hook, _raw32.SetWindowsHookExW(14, self._proc, None, 0)
        if previous:
            _raw32.UnhookWindowsHookEx(previous)

    def _hooked(self, code, message, data):
        if code == 0:
            self._on_hook(message, data.contents)
        return _raw32.CallNextHookEx(None, code, message, data)


# MOVE | MOVE_NOCOALESCE preserva os dois movimentos consecutivos.
_MOUSE_NUDGE = ((0x2001, 1, 0, 0), (0x2001, -1, 0, 0))


def _name_is_down(name, vk):
    # No teclado numérico, o código físico pode ser o de navegação e o estado estar no do número.
    named = _WIN_VKS.get(name) or int(name[3:]) & 0xFF
    return _windows_key_is_down(vk) or _windows_key_is_down(named)


def modifiers_released():
    return not _WINDOWS or not any(_windows_key_is_down(vk) for vk in _WIN_MODIFIER_VKS)


def _scroll_steps(remainder, delta):
    if remainder * delta < 0:
        remainder = 0
    total = remainder + delta
    steps = abs(total) // 120 * (-1 if total < 0 else 1)
    return steps, total - steps * 120


# Com Num Lock desligado, o Windows informa o VK de navegação.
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
    VK.RCONTROL, VK.RMENU, VK.LWIN, VK.RWIN, VK.APPS,
    VK.MEDIA_PLAY_PAUSE, VK.MEDIA_STOP, VK.MEDIA_PREV_TRACK, VK.MEDIA_NEXT_TRACK,
    VK.VOLUME_MUTE, VK.VOLUME_DOWN, VK.VOLUME_UP, VK.LAUNCH_MEDIA_SELECT,
}


def _windows_key(vk, scan, extended):
    """Converte os campos da tecla física em (tecla gravada, tecla do atalho)."""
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
    if vk == VK.SNAPSHOT:
        return 0x37, True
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
            base = char.upper()
            vk = ord(base) if len(base) == 1 else ord(char)
        if vk is not None:
            name = f"vk:{vk}"
            token = char.lower() if char and char.isprintable() and char != "+" else name
            return name, token
    return None, None


class InputHub:
    """Ouve os atalhos sempre e o mouse só enquanto grava.

    Em `on_event`, o `t` do evento é o atraso já percebido na entrega, quase sempre zero.
    `on_hotkey` recebe a combinação e esse mesmo atraso. No clique e na rolagem, `locked`
    diz se a área do cursor estava mínima.
    """

    def __init__(self, on_event, on_hotkey):
        self._on_event = on_event
        self._on_hotkey = on_hotkey
        self._lock = Lock()
        self._hotkeys = set()
        self._emergency = ""
        self._down = {}
        self._hidden = set()
        self._capture = None
        self._scroll_remainder = [0, 0]
        self._listeners = ()
        self._keys = None
        self._raw = None
        self._ending = None  # captura do mouse que não acabou no prazo
        self._reset_motion()

    def _reset_motion(self):
        self._last_move = None
        self._injected_move = False
        self._clicks = 0  # cliques vistos pelo hook menos os que o mouse mandou
        self._unhooked = 0  # pacotes do mouse desde a última chamada do hook
        self._unhooked_since = 0.0
        self._hook_failed = False

    def start(self):
        if self._listeners or self._keys is not None:
            return
        if _WINDOWS:
            keys = _RawInput(6, {6: self._on_raw_key})
            if not keys.start():
                raise OSError("o Windows recusou a captura do teclado")
            self._keys = keys
            return
        listeners = (
            keyboard.Listener(on_press=self._on_press, on_release=self._on_release),
            mouse.Listener(on_move=self._on_move, on_click=self._on_click, on_scroll=self._on_scroll),
        )
        self._listeners = listeners
        for item in listeners:
            item.start()
            item.wait()

    def start_motion(self) -> str:
        """Passa a ouvir também o mouse, para gravar. Devolve o problema, se houver.

        Falha com OSError se a captura da gravação anterior ainda não acabou.
        """
        if not _WINDOWS or self._raw is not None:
            return ""
        if self._ending is not None and self._ending.alive:
            raise OSError("O Windows ainda está encerrando a gravação anterior. Tente de novo em instantes")
        self._reset_motion()
        prioritize(True)
        self._raw = _RawMouse(self._on_raw, self._on_raw_key, self._on_hook)
        if self._raw.start() and self._raw.hook:
            return ""
        return "O Windows não liberou o mouse para o Encore. A gravação pode sair sem cliques ou sem giro"

    def stop_motion(self) -> str:
        """Devolve o problema que houve na captura do mouse, se houver.

        Falha com OSError se o teclado não voltou: sem ele não há atalhos nem parada de emergência.
        """
        if self._raw is None:
            return ""
        returned = self._keys is None or self._keys.register()  # antes, para nenhuma tecla ficar sem dono
        # A thread ainda usa self._raw enquanto esvazia a fila.
        finished = self._raw.stop()
        self._ending = None if finished else self._raw
        self._raw = None
        prioritize(False)
        if not returned and not self._keys.register():
            self._keys.stop()
            self._keys = None
            try:
                self.start()
            except OSError:
                raise OSError("O Windows não devolveu o teclado ao Encore. "
                              "Os atalhos pararam: feche e abra o app") from None
        if self._hook_failed or self._clicks < 0 or not finished:
            return "O Windows deixou de entregar parte do mouse nesta gravação. Confira o macro ou grave de novo"
        return ""

    def stop(self):
        with suppress(OSError):  # o teclado vai parar de qualquer jeito
            self.stop_motion()
        keys, self._keys = self._keys, None
        if keys is not None:
            keys.stop()
        listeners, self._listeners = self._listeners, ()
        for listener in listeners:
            listener.stop()
        for listener in listeners:
            if listener is not current_thread():
                listener.join()
        with self._lock:
            self._down.clear()
            self._scroll_remainder = [0, 0]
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

    def _on_raw_key(self, packet):
        # Sem dispositivo é entrada injetada, quase sempre a do próprio Encore.
        # 0 e 255 são os códigos falsos que acompanham algumas teclas.
        if packet.header.device and packet.vk not in (0, 255):
            name, token = _windows_key(packet.vk, packet.scan, bool(packet.flags & 2))
            self._handle_key(name, token, not packet.flags & 1, packet.vk, packet.late)

    def _on_raw(self, packet):
        self._watch_hook()
        # Cada bit é uma transição de um dos cinco botões.
        self._clicks -= (packet.buttons & 0x3FF).bit_count()
        # O Raw Input não passa pela velocidade nem pela aceleração do ponteiro.
        if packet.flags & 1 or not (packet.dx or packet.dy):
            return
        # Movimento injetado vem sem dispositivo, mas touchpad de precisão também pode vir.
        if not packet.header.device and self._injected_move:
            return
        clip = _windows_clip()
        x, y = clip[:2] if clip else (0, 0)
        self._on_event(Event(packet.late, "relative", x=x, y=y, dx=packet.dx, dy=packet.dy,
                             pressed=_tiny(clip)))

    def _watch_hook(self):
        """O Windows desliga em silêncio o hook que demora: o mouse segue chegando só por aqui."""
        now = perf_counter()
        self._unhooked += 1
        if self._unhooked == 1:
            self._unhooked_since = now
        elif self._unhooked >= 10 and now - self._unhooked_since > 0.5:
            self._hook_failed = True
            self._unhooked = 0
            if raw := self._raw:  # None se a thread só terminou depois do prazo
                raw.hook_again()

    def _track_move(self, data):
        self._injected_move = bool(data.flags & 0x03)
        if self._injected_move:
            return
        # O hook roda antes de o cursor andar: aqui ele ainda está na posição anterior.
        target = (data.pt.x, data.pt.y)
        cursor = _windows_cursor_position() or target
        last = self._last_move
        if last is not None and cursor != last and _stopped_by_border(last, cursor):
            cursor = last
        self._last_move = target
        self._on_event(Event(_lateness(data.time), "move", x=target[0], y=target[1],
                             dx=target[0] - cursor[0], dy=target[1] - cursor[1]))

    def _on_hook(self, message, data):
        self._unhooked = 0
        if message == _WM_MOUSEMOVE:
            self._track_move(data)
            return
        button = _WM_BUTTONS.get(message)
        if button is not None:
            self._clicks += 1
        # O hook passa na frente das teclas que já estavam na fila.
        if raw := self._raw:
            raw.drain()
        if data.flags & 0x03:
            return
        x, y, late = data.pt.x, data.pt.y, _lateness(data.time)
        locked = _tiny(_windows_clip())  # o jogo pode ter soltado o cursor sem o mouse andar
        if button is not None:
            name, pressed = button
            if name == "x":
                name = f"x{data.mouseData >> 16}"
            self._on_event(Event(late, "button", x=x, y=y, button=name, pressed=pressed,
                                 locked=locked))
        elif message in (_WM_MOUSEWHEEL, _WM_MOUSEHWHEEL):
            axis = int(message == _WM_MOUSEWHEEL)
            delta = c_short(data.mouseData >> 16).value
            steps, self._scroll_remainder[axis] = _scroll_steps(self._scroll_remainder[axis], delta)
            if steps:
                self._on_event(Event(late, "scroll", x=x, y=y, dx=0 if axis else steps,
                                     dy=steps if axis else 0, locked=locked))

    def _on_press(self, key, injected=False):
        if not injected:
            self._handle_key(*_key_names(key), True)

    def _on_release(self, key, injected=False):
        if not injected:
            self._handle_key(*_key_names(key), False)

    def _handle_key(self, name, token, pressed, vk=None, late=0):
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
                already_down = name in self._down
                # Se o Windows diz que estava solta, a soltura se perdeu e isto não é repetição.
                if already_down and _WINDOWS and vk is not None and not _name_is_down(name, vk):
                    already_down = False
                    self._hidden.discard(name)
                modifier = MODIFIER_KEYS.get(token)
                self._down[name] = modifier
                if name in self._hidden:
                    return
                if not already_down:
                    # O AltGr vale por Ctrl + Alt nos teclados que têm terceiro nível.
                    alt_gr = {"ctrl"} if _WINDOWS and "alt_gr" in self._down and (
                        _windows_key_is_down(VK.LCONTROL)) else set()
                    *required, emergency_key = self._emergency.split("+")
                    # A emergência usa as transições físicas, não o que o macro aperta ou solta.
                    if not modifier and token == emergency_key and (
                            alt_gr.union(self._down.values()).issuperset(required)):
                        self._hidden.add(name)
                        callback, combo = self._on_hotkey, self._emergency
                    else:
                        mods = alt_gr | {
                            mod for held, mod in self._down.items()
                            if mod and (not _WINDOWS or held == name
                                        or _windows_key_is_down(_WIN_VKS[held]))
                        }
                        prefix = [mod for mod in ("ctrl", "alt", "shift") if mod in mods]
                        combo = "+".join([*prefix, token])
                        if self._capture is not None:
                            self._hidden.add(name)
                            if modifier or "cmd" in mods:
                                return
                            callback, self._capture = self._capture, None
                        elif not modifier and "cmd" not in mods and combo in self._hotkeys:
                            self._hidden.add(name)
                            callback = self._on_hotkey

        if callback is self._on_hotkey:
            callback(combo, late)
        elif callback is not None:
            callback(combo)
        else:
            self._on_event(Event(late, "key", key=name, pressed=pressed))

    def _on_move(self, x, y, injected=False):
        if not injected:
            self._on_event(Event(0, "move", x=x, y=y))

    def _on_click(self, x, y, button, pressed, injected=False):
        name = button.name
        if not injected and name in _BUTTONS:
            self._on_event(Event(0, "button", x=x, y=y, button=name, pressed=pressed))

    def _on_scroll(self, x, y, dx, dy, injected=False):
        if not injected:
            self._on_event(Event(0, "scroll", x=x, y=y, dx=dx, dy=dy))


class Output:
    def __init__(self):
        self._keyboard = keyboard.Controller()
        self._mouse = mouse.Controller()

    def send(self, event: Event, relative=False) -> float | None:
        """Retorna o instante da tecla ou botão. Com `relative`, preserva a posição do cursor.

        Falha com OSError se o Windows recusar a entrada.
        """
        if event.kind == "wait":
            return None
        if _WINDOWS:
            if event.kind == "key":
                _send_key(_windows_output_key(event.key), event.pressed)
                return perf_counter()
            return self._in_pixels(self._send_windows_mouse, event, relative)
        if event.kind == "key":
            key = (keyboard.KeyCode.from_vk(int(event.key[3:])) if event.key.startswith("vk:")
                   else keyboard.Key[event.key])
            action = self._keyboard.press if event.pressed else self._keyboard.release
            action(key)
            return perf_counter()
        if event.kind == "relative":
            self._mouse.move(event.dx, event.dy)
            return None
        position = (event.x, event.y)
        if event.kind == "move" or not relative and self._mouse.position != position:
            self._mouse.position = position
        if event.kind == "button":
            action = self._mouse.press if event.pressed else self._mouse.release
            action(mouse.Button[event.button])
            return perf_counter()
        if event.kind == "scroll":
            self._mouse.scroll(event.dx, event.dy)

    def nudge(self, event: Event) -> None:
        """Mexe 1 px e volta logo após um clique: há jogo que só o processa quando o mouse anda."""
        if _WINDOWS:
            self._in_pixels(self._nudge, (event.x, event.y))

    def _in_pixels(self, action, *args):
        # Mantém as métricas e o cursor em pixels físicos nesta thread,
        # inclusive quando o processo não foi inicializado pelo Qt.
        previous = _user32.SetThreadDpiAwarenessContext(-3)  # PER_MONITOR_AWARE
        try:
            return action(*args)
        finally:
            if previous:
                _user32.SetThreadDpiAwarenessContext(previous)

    def _nudge(self, position):
        _send_mouse(*_MOUSE_NUDGE)
        _ensure_cursor_pixel(position)

    def _send_windows_mouse(self, event, relative):
        if event.kind == "relative":
            _send_mouse((0x2001, event.dx, event.dy, 0))  # MOVE | MOVE_NOCOALESCE
            return None
        position = (event.x, event.y)
        if event.kind == "move":
            _windows_move(position)
            return None
        if not relative and _windows_cursor_position() != position:
            # O player já deixa o cursor no lugar; aqui algo o tirou de lá.
            _windows_move(position)
            sleep(0.015)
        if event.kind == "scroll":
            wheels = ((0x0800, event.dy), (0x1000, event.dx))
            _send_mouse(*((flag, 0, 0, steps * 120) for flag, steps in wheels if steps))
            return None
        if event.pressed and not relative:
            self._nudge(position)
        released, pressed, data = mouse.Button[event.button].value
        _send_mouse((pressed if event.pressed else released, 0, 0, data))
        return perf_counter()
