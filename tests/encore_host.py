"""O Encore de verdade (Controller, janela, hub e player) em processo próprio, para test_windows_game.py.

    encore_host.py PASTA SAIDA.json [contador | ocupada]
contador: janela aberta e o número de voltas redesenhado 10 vezes por segundo, como num macro curto.
ocupada: janela aberta e inteira refeita 30 vezes por segundo, com 20 perfis. O app não faz isso
sozinho durante a repetição; é o pior caso, para a interface nunca atrasar o macro.
Comandos: play, record (começa e para), cpu, quit. Os três primeiros respondem uma linha.
"""

import ctypes
import json
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication

from encore.inputs import InputHub, Output, modifiers_released
from encore.model import to_dict
from encore.player import Player
from encore.recorder import Recorder
from encore.store import Store
from encore.ui.app import prepare
from encore.ui.controller import Controller, State
from encore.ui.window import Window

from fake_game import TAG


def accept_tagged_input():
    """Tira a marca de "injetado" só da entrada do teste, antes de o app a ler.

    O resto do caminho (captura do Windows, filtro do hub, gravador) é o do app, sem mudança.
    """
    if hasattr(InputHub, "_on_raw_key"):  # captura própria: hook de mouse e Raw Input
        on_hook, on_raw_key = InputHub._on_hook, InputHub._on_raw_key

        def hooked(self, message, data):
            if data.dwExtraInfo == TAG:
                data.flags &= ~0x03
            on_hook(self, message, data)

        def raw_key(self, packet):
            if packet.extra_info == TAG:
                packet.header.device = 1
            on_raw_key(self, packet)

        InputHub._on_hook, InputHub._on_raw_key = hooked, raw_key
        return
    from pynput import keyboard, mouse
    from pynput._util.win32 import ListenerMixin

    original = ListenerMixin._handler

    def handler(self, code, message, address):
        if code == 0:
            pointer, mark = ((keyboard.Listener._LPKBDLLHOOKSTRUCT, 0x12)
                             if isinstance(self, keyboard.Listener)
                             else (mouse.Listener._LPMSLLHOOKSTRUCT, 0x03))
            data = ctypes.cast(address, pointer).contents
            if data.dwExtraInfo == TAG:
                data.flags &= ~mark
        return original(self, code, message, address)

    ListenerMixin._handler = handler


class TimedOutput(Output):
    def __init__(self, sent):
        super().__init__()
        self._sent = sent

    def send(self, event, *args, **options):
        self._sent.append((time.perf_counter(), event.t, event.kind))
        return super().send(event, *args, **options)


class Commands(QObject):
    received = Signal(str)


def main():
    folder, output, *options = sys.argv[1:]
    if sys.platform == "win32":
        accept_tagged_input()
    sent, cycles, problems, playing = [], [], [], []

    def make_player(on_progress, on_finish):
        def progress(cycle):
            cycles.append(time.perf_counter())
            on_progress(cycle)

        def finish(error):
            cycles.append(time.perf_counter())
            on_finish(error)

        return Player(TimedOutput(sent), progress, finish, ready=modifiers_released)

    app = QApplication(sys.argv[:1])
    prepare(app)
    controller = Controller(Store(Path(folder)), Recorder(), InputHub, make_player)
    window = Window(controller)
    controller.notice.connect(lambda text, error: problems.append(text))
    window.show()
    window.move(0, 0)
    controller.start()

    busy = options == ["ocupada"]
    refresh = QTimer(interval=33 if busy else 100)
    refresh.timeout.connect(controller.changed if busy else controller.cycle_changed)
    if options:
        window.set_expanded(True)
        refresh.start()

    def answer(value):
        print(json.dumps(value), flush=True)

    def clocks():
        return time.process_time(), time.perf_counter()

    def finished():
        if playing and controller.state is State.IDLE:
            before, after = playing.pop(), clocks()
            answer((after[0] - before[0]) / (after[1] - before[1]))

    controller.changed.connect(finished)

    def handle(command):
        if command == "play":
            playing.append(clocks())
            controller.toggle_play()
            finished()  # se não começou, responde já
        elif command == "record":
            controller.toggle_record()
            answer(controller.state.name)
        elif command == "cpu":
            answer(clocks())
        else:
            events = controller.current.events if controller.current else []
            window.close()
            with open(output, "w", encoding="utf-8") as file:
                json.dump({"sent": sent, "cycles": cycles, "problems": problems,
                           "events": [to_dict(event) for event in events]}, file)
            app.quit()

    commands = Commands()
    commands.received.connect(handle, Qt.ConnectionType.QueuedConnection)

    def read():
        for line in sys.stdin:
            commands.received.emit(line.strip())
        commands.received.emit("quit")

    threading.Thread(target=read, daemon=True).start()
    QTimer.singleShot(500, lambda: print("ready", flush=True))  # janela já desenhada
    app.exec()


if __name__ == "__main__":
    main()
