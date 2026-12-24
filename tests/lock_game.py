"""Janela que imita um jogo com o mouse preso, para test_windows_camera.py.

Recoloca o cursor no centro a cada quadro e soma o movimento relativo do WM_INPUT.
Roda em outro processo porque o registro de Raw Input é único por processo.
Lê comandos em stdin (lock, free, total, quit) e responde uma linha a cada um.
"""

import ctypes
import json
import queue
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from encore import inputs

CENTER = (250, 250)


def main():
    total = [0, 0]

    def on_packet(packet):
        if not packet.flags & 1:
            total[0] += packet.dx
            total[1] += packet.dy

    user32, raw32 = inputs._user32, inputs._raw32
    user32.SetThreadDpiAwarenessContext(-3)
    # WS_EX_NOACTIVATE | WS_EX_TOPMOST, WS_POPUP | WS_VISIBLE | SS_NOTIFY
    window = raw32.CreateWindowExW(0x08000008, "STATIC", "Encore lock test", 0x90000100,
                                   100, 100, 300, 300, None, None, None, None)
    raw = inputs._RawMouse(on_packet)
    assert window and raw.start()

    commands = queue.Queue()
    threading.Thread(target=lambda: [commands.put(line.strip()) for line in sys.stdin], daemon=True).start()
    print("ready", flush=True)
    locked = False
    message = wintypes.MSG()
    while True:
        while raw32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
            raw32.DispatchMessageW(ctypes.byref(message))
        if locked and inputs._windows_cursor_position() != CENTER:
            user32.SetCursorPos(*CENTER)
        while not commands.empty():
            command = commands.get()
            if command == "quit":
                raw.stop()
                raw32.DestroyWindow(window)
                return
            if command == "lock":
                total[:] = 0, 0
            if command in ("lock", "free"):
                locked = command == "lock"
            print(json.dumps(total), flush=True)
        time.sleep(1 / 60)


if __name__ == "__main__":
    main()
