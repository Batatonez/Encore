"""Processos auxiliares de test_windows_game.py: o jogo falso, o mouse falso e a carga.

O jogo lê a entrada uma vez por quadro, dos dois jeitos que os jogos usam: a fila de Raw Input e
o estado das teclas. Um clique só vale no botão que já estava sob o cursor no quadro anterior,
WASD anda. CAMERA diz o que gira a câmera:
    direito  o Raw Input, enquanto o botão direito está segurado
    prende   o mesmo, e o jogo prende o cursor enquanto isso (só um jogo pode)
    cursor   trava de shift: o cursor volta ao centro a cada quadro e gira pelo quanto saiu dele
    solta    sempre, e só pelo Raw Input

    fake_game.py game FPS ENGASGA CAMERA SAIDA.json    comandos: quit
    fake_game.py mouse MOVIMENTOS CONTROLES SAIDA.json comandos: go
    fake_game.py replay ROTEIRO.json SAIDA.json        comandos: go
    fake_game.py burn
"""

import ctypes
import json
import math
import queue
import random
import sys
import threading
import time

TAG = 0x454E43  # marca a entrada que, só no teste, conta como física
WINDOW = (600, 20, 410, 600)  # à direita da janela do Encore, numa tela de 1024 x 768
CENTER = (805, 320)
BUTTONS = {"A": (620, 40, 90, 50), "B": (900, 40, 90, 50),
           "C": (620, 550, 90, 50), "D": (900, 550, 90, 50)}
KEYS = {0x57: "W", 0x41: "A", 0x53: "S", 0x44: "D",
        0x31: "1", 0x32: "2", 0x33: "3", 0x20: "espaço", 0x45: "E"}
WALK = "WASD"
MOUSE = {0x01: "esquerdo", 0x02: "direito"}


def button_at(point):
    x, y = point
    return next((name for name, (left, top, width, height) in BUTTONS.items()
                 if left <= x < left + width and top <= y < top + height), None)


def step_label(control, pressed, target):
    if control == "esquerdo":
        return f"clique {target or 'fora'}" if pressed else None
    if control in WALK or control == "direito":
        return control if pressed else f"soltar {control}"
    return control if pressed else None


class Perception:
    """O que o jogo entendeu, em cada jeito de ler."""

    def __init__(self, always_turns=False):
        self._always_turns = always_turns
        self.steps = {"fila": [], "estado": []}  # (instante, rótulo)
        # (instante, teclas de andar apertadas, soma do giro), só quando muda.
        self.rows = {"fila": [], "estado": []}
        self.held = {"fila": set(), "estado": set()}
        self.frames = []
        self._turn = (0, 0)
        self._hover = None

    def frame(self, now, changes, down, cursor):
        """`changes`: o que veio da fila, em ordem. `down`: o que está apertado agora."""
        over = button_at(cursor)
        for control, value in changes:
            if control != "giro":
                self._change("fila", now, control, value, self._hover)
            elif self._always_turns or "direito" in self.held["fila"]:
                self._turn = (self._turn[0] + value[0], self._turn[1] + value[1])
        for control in sorted(down ^ self.held["estado"]):
            self._change("estado", now, control, control in down,
                         self._hover if over == self._hover else None)
        self._hover = over
        self.frames.append(now)
        for reading, rows in self.rows.items():
            state = "".join(sorted(self.held[reading] & set(WALK))), self._turn
            if not rows or rows[-1][1:] != state:
                rows.append((now, *state))

    def _change(self, reading, now, control, pressed, target):
        held = self.held[reading]
        if pressed == (control in held):
            return  # repetição automática
        (held.add if pressed else held.remove)(control)
        label = step_label(control, pressed, target)
        if label:
            self.steps[reading].append((now, label))


def _commands():
    commands = queue.Queue()

    def read():
        for line in sys.stdin:
            commands.put(line.strip())
        commands.put("quit")  # quem abriu este processo acabou

    threading.Thread(target=read, daemon=True).start()
    return commands


def _save(output, data):
    with open(output, "w", encoding="utf-8") as file:
        json.dump(data, file)


def _raise_priority():
    from ctypes import wintypes as w

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.SetPriorityClass.argtypes = (w.HANDLE, w.DWORD)
    kernel32.SetThreadPriority.argtypes = (w.HANDLE, ctypes.c_int)
    kernel32.SetPriorityClass(-1, 0x80)  # HIGH
    kernel32.SetThreadPriority(-2, 15)  # TIME_CRITICAL


def game(fps, hitches, camera, output):
    from ctypes import wintypes as w

    class Device(ctypes.Structure):
        _fields_ = [("page", w.USHORT), ("usage", w.USHORT), ("flags", w.DWORD), ("target", w.HWND)]

    class Header(ctypes.Structure):
        _fields_ = [("type", w.DWORD), ("size", w.DWORD), ("device", w.HANDLE), ("param", w.WPARAM)]

    class Mouse(ctypes.Structure):
        _fields_ = [("flags", w.USHORT), ("buttons", w.ULONG), ("raw_buttons", w.ULONG),
                    ("dx", w.LONG), ("dy", w.LONG), ("extra", w.ULONG)]

    class Keyboard(ctypes.Structure):
        _fields_ = [("scan", w.USHORT), ("flags", w.USHORT), ("reserved", w.USHORT),
                    ("vk", w.USHORT), ("message", w.UINT), ("extra", w.ULONG)]

    class Data(ctypes.Union):
        _fields_ = [("mouse", Mouse), ("keyboard", Keyboard)]

    class Packet(ctypes.Structure):
        _fields_ = [("header", Header), ("data", Data)]

    user32 = ctypes.WinDLL("user32")
    user32.SetThreadDpiAwarenessContext.argtypes = (ctypes.c_void_p,)
    user32.CreateWindowExW.argtypes = (w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4,
                                       w.HWND, w.HMENU, w.HINSTANCE, ctypes.c_void_p)
    user32.CreateWindowExW.restype = w.HWND
    user32.DestroyWindow.argtypes = (w.HWND,)
    user32.RegisterRawInputDevices.argtypes = (ctypes.POINTER(Device), w.UINT, w.UINT)
    user32.GetRawInputData.argtypes = (w.HANDLE, w.UINT, ctypes.c_void_p,
                                       ctypes.POINTER(w.UINT), w.UINT)
    user32.GetRawInputData.restype = w.UINT
    user32.PeekMessageW.argtypes = (ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
    user32.DispatchMessageW.argtypes = (ctypes.POINTER(w.MSG),)
    user32.DispatchMessageW.restype = w.LPARAM
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.GetCursorPos.argtypes = (ctypes.POINTER(w.POINT),)

    # O quadro do jogo tem de ficar firme com o PC lotado: o atraso medido é o do Encore.
    _raise_priority()
    user32.SetThreadDpiAwarenessContext(-3)
    assert user32.GetSystemMetrics(0) >= WINDOW[0] + WINDOW[2], "a tela é menor que o jogo falso"
    # WS_EX_TOPMOST | WS_EX_TOOLWINDOW, WS_POPUP | WS_VISIBLE | SS_NOTIFY
    window = user32.CreateWindowExW(0x88, "STATIC", "Jogo falso", 0x90000100, *WINDOW,
                                    None, None, None, None)
    assert window, "não foi possível criar a janela do jogo falso"
    # RIDEV_INPUTSINK: todos os jogos falsos recebem tudo, em foco ou não.
    devices = (Device * 2)(Device(1, 2, 0x100, window), Device(1, 6, 0x100, window))
    assert user32.RegisterRawInputDevices(devices, 2, ctypes.sizeof(Device)), "sem Raw Input"

    seen = Perception(always_turns=camera in ("cursor", "solta"))
    commands = _commands()
    chance = random.Random(30)
    message, cursor = w.MSG(), w.POINT()
    controls = {**KEYS, **MOUSE}
    anchor = None
    print("ready", flush=True)
    following = time.perf_counter()
    while commands.empty():
        changes = []
        while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            if message.message == 0x00FF:  # WM_INPUT
                packet = Packet()
                size = w.UINT(ctypes.sizeof(packet))
                read = user32.GetRawInputData(message.lParam, 0x10000003, ctypes.byref(packet),
                                              ctypes.byref(size), ctypes.sizeof(Header))
                if read in (0, 0xFFFFFFFF):
                    pass
                elif packet.header.type == 0:
                    mouse = packet.data.mouse
                    if camera != "cursor" and not mouse.flags & 1 and (mouse.dx or mouse.dy):
                        changes.append(("giro", (mouse.dx, mouse.dy)))
                    for bit, change in ((1, ("esquerdo", True)), (2, ("esquerdo", False)),
                                        (4, ("direito", True)), (8, ("direito", False))):
                        if mouse.buttons & bit:
                            changes.append(change)
                elif packet.header.type == 1 and packet.data.keyboard.vk in KEYS:
                    key = packet.data.keyboard
                    changes.append((KEYS[key.vk], not key.flags & 1))
            user32.DispatchMessageW(ctypes.byref(message))
        down = {name for vk, name in controls.items() if user32.GetAsyncKeyState(vk) & 0x8000}
        user32.GetCursorPos(ctypes.byref(cursor))
        if camera == "cursor" and (cursor.x, cursor.y) != CENTER:
            if seen.frames:  # antes do primeiro quadro, o cursor estava em qualquer lugar
                changes.append(("giro", (cursor.x - CENTER[0], cursor.y - CENTER[1])))
            user32.SetCursorPos(*CENTER)
        seen.frame(time.perf_counter(), changes, down, (cursor.x, cursor.y))
        if camera == "prende":
            if "direito" not in seen.held["fila"]:
                anchor = None
            elif anchor is None:
                anchor = cursor.x, cursor.y
            elif (cursor.x, cursor.y) != anchor:
                user32.SetCursorPos(*anchor)

        following += 1 / fps
        if hitches and chance.random() < 0.012:
            following += chance.uniform(0.1, 0.25)
        delay = following - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        else:
            following -= delay  # quadro perdido não é recuperado
    user32.DestroyWindow(window)
    _save(output, {"steps": seen.steps, "rows": seen.rows, "frames": seen.frames,
                   "held": {reading: sorted(held) for reading, held in seen.held.items()}})


def _sender():
    """Devolve send(controle, valor), que injeta uma entrada com a marca do teste."""
    from pynput._util.win32 import INPUT, INPUT_union, KEYBDINPUT, MOUSEINPUT, SendInput

    user32 = ctypes.WinDLL("user32")
    user32.SetProcessDPIAware()
    screen = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    codes = {name: vk for vk, name in KEYS.items()}
    buttons = {("esquerdo", True): 2, ("esquerdo", False): 4, ("direito", True): 8, ("direito", False): 16}

    def send(control, value):
        if control in codes:
            packet = INPUT(type=INPUT.KEYBOARD, value=INPUT_union(ki=KEYBDINPUT(
                wVk=codes[control], dwFlags=0 if value else 2, dwExtraInfo=TAG)))
        else:
            dx = dy = 0
            if control == "giro":
                flags, (dx, dy) = 0x2001, value  # MOVE | MOVE_NOCOALESCE
            elif control == "mover":
                flags = 0x8001  # MOVE | ABSOLUTE
                dx, dy = ((pixel * 65536 + size - 1) // size for pixel, size in zip(value, screen))
            else:
                flags = buttons[control, value]
            packet = INPUT(type=INPUT.MOUSE, value=INPUT_union(
                mi=MOUSEINPUT(dwFlags=flags, dx=dx, dy=dy, dwExtraInfo=TAG)))
        assert SendInput(1, ctypes.byref(packet), ctypes.sizeof(packet)) == 1

    return send


def _wait_for_go():
    commands = _commands()
    print("ready", flush=True)
    if commands.get() != "go":
        sys.exit()


CONTROL_EVERY = 35  # movimentos entre uma tecla ou clique e o próximo
CONTROLS = [("W", True), ("1", True), ("1", False), ("esquerdo", True), ("esquerdo", False),
            ("W", False), ("espaço", True), ("espaço", False), ("E", True), ("esquerdo", True),
            ("E", False), ("esquerdo", False)]


def mouse(moves, with_controls, output):
    """Mouse de 1000 Hz: movimentos relativos e, se pedido, teclas e cliques no meio."""
    send = _sender()
    circle = [(round(4 * math.cos(i * math.pi / 50)), round(4 * math.sin(i * math.pi / 50)))
              for i in range(100)]
    _wait_for_go()
    send("mover", CENTER)
    sent = []
    started = following = time.perf_counter()
    for index in range(moves):
        send("giro", circle[index % len(circle)])
        if with_controls and index % CONTROL_EVERY == 0:
            name, pressed = CONTROLS[index // CONTROL_EVERY % len(CONTROLS)]
            sent.append((time.perf_counter(), name, pressed))
            send(name, pressed)
        following += 0.001
        delay = following - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
    _save(output, {"sent": sent, "seconds": time.perf_counter() - started})
    print('"done"', flush=True)


def replay(script, output):
    """Joga um roteiro [(t, controle, valor)] com a maior precisão que o Windows permite."""
    send = _sender()
    with open(script, encoding="utf-8") as file:
        entries = json.load(file)
    _raise_priority()
    _wait_for_go()
    started = time.perf_counter()
    for t, control, value in entries:
        delay = started + t - time.perf_counter()
        if delay > 0.003:
            time.sleep(delay - 0.002)
        while time.perf_counter() < started + t:
            pass
        send(control, value)
    _save(output, {"started": started, "finished": time.perf_counter()})
    print('"done"', flush=True)


def burn():
    print("ready", flush=True)
    end = time.monotonic() + 80  # acaba sozinho mesmo se ninguém o encerrar
    while time.monotonic() < end:
        pass


if __name__ == "__main__":
    mode, *args = sys.argv[1:]
    {"game": game, "mouse": mouse, "replay": replay, "burn": burn}[mode](
        *(int(arg) if arg.isdigit() else arg for arg in args))
