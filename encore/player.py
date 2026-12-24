"""Reprodução de macros com agendamento por tempo absoluto."""

import gc
import time
from collections.abc import Sequence
from dataclasses import replace
from threading import TIMEOUT_MAX, Event as Signal, Lock, Thread, current_thread

from .inputs import prioritize
from .model import Event, Playback, Profile

# Pouco mais que um quadro a 30 FPS. Uma tecla que muda duas vezes no mesmo quadro o jogo
# pode nem ver; um atraso menor que isso ele não percebe e o macro recupera.
_FRAME_SECONDS = 0.035


class Player:
    def __init__(self, output, on_progress=None, on_finish=None, ready=None):
        self._output = output
        self._on_progress = on_progress
        self._on_finish = on_finish
        self._ready = ready
        self._lock = Lock()
        self._thread: Thread | None = None
        self._cancel = Signal()
        self._stop_pending = lambda: False
        self.position = (0, 1)  # passo da sequência e repetição dele
        self._changed: dict[tuple[str, str], float] = {}  # quando cada tecla ou botão mudou

    @property
    def active(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def play(self, events, playback: Playback, start_profile: Profile | None = None,
             steps: Sequence[tuple[Profile, int]] = ()) -> None:
        """`steps` são os perfis de uma sequência e quantas vezes tocar cada um, no lugar de `events`."""
        profiles = {id(profile): profile for profile, _ in steps}
        copies = {key: tuple(profile.events) for key, profile in profiles.items()}  # uma por perfil
        parts = ([(copies[id(profile)], profile.playback.speed, count) for profile, count in steps]
                 or [(tuple(events), playback.speed, 1)])
        while True:
            with self._lock:
                thread = self._thread
                if thread is None or not thread.is_alive():
                    self._cancel.clear()
                    # Uma emergência já recebida pelo controller sobrevive ao reset.
                    if self._stop_pending():
                        self._cancel.set()
                    self.position = (0, 1)
                    intro = tuple(start_profile.events) if start_profile else ()
                    intro_speed = start_profile.playback.speed if start_profile else 1.0
                    self._thread = Thread(
                        target=self._run, args=(parts, replace(playback), intro, intro_speed),
                        daemon=True,
                    )
                    self._thread.start()
                    return
                if not self._cancel.is_set() or thread is current_thread():
                    raise RuntimeError("Reprodução já está ativa")
            thread.join()

    def stop(self) -> None:
        self._cancel.set()

    def wait(self, timeout=None) -> None:
        with self._lock:
            thread = self._thread
        if thread is not None and thread is not current_thread():
            thread.join(timeout)

    def _wait_until(self, deadline: float) -> bool:
        delay = deadline - time.perf_counter()
        while delay > 0 and not self._cancel.is_set():
            if delay > 0.02:
                if self._cancel.wait(min(delay - 0.02, TIMEOUT_MAX)):
                    return True
            else:
                time.sleep(min(delay, 0.001))
            delay = deadline - time.perf_counter()
        return self._cancel.is_set()

    def _run(self, parts: list[tuple[tuple[Event, ...], float, int]], playback: Playback,
             intro: tuple[Event, ...], intro_speed: float) -> None:
        error = None
        self._changed.clear()
        try:
            prioritize(True)
            # Uma coleta completa percorre todos os eventos de todos os perfis e para as
            # threads por dezenas de ms. Congelado, o que já existe fica fora dela.
            gc.freeze()
            if any(events for events, _, _ in parts):
                if self._ready is not None:
                    deadline = time.perf_counter() + 2
                    while not self._cancel.is_set() and time.perf_counter() < deadline:
                        if self._ready() or self._wait_until(min(time.perf_counter() + 0.01, deadline)):
                            break
                if intro and not self._cancel.is_set():
                    self._play_cycle(intro, intro_speed, time.perf_counter(), float("inf"))
                if not self._cancel.is_set():
                    self._repeat(parts, playback)
        except Exception as exc:
            error = exc
        finally:
            gc.unfreeze()
            prioritize(False)
            if self._on_finish is not None:
                self._on_finish(error)

    def _repeat(self, parts: list[tuple[tuple[Event, ...], float, int]], playback: Playback) -> None:
        deadline = (time.perf_counter() + playback.seconds
                    if playback.mode == "time" else float("inf"))
        cycle = 1
        while playback.mode != "count" or cycle <= playback.count:
            for index, (events, speed, count) in enumerate(parts):
                for repetition in range(1, count + 1):
                    started = time.perf_counter()
                    if self._cancel.is_set() or started >= deadline:
                        return
                    self.position = (index, repetition)
                    if self._on_progress is not None:
                        self._on_progress(cycle)
                    self._play_cycle(events, speed, started, deadline)
                    self._wait_until(started + 0.01)
            cycle += 1

    def _play_cycle(
        self, events: tuple[Event, ...], speed: float, started: float, deadline: float
    ) -> None:
        held: dict[tuple[str, str], Event] = {}
        position = (0, 0)
        relative = False  # no meio de um giro com o cursor preso
        turned_at = None
        error = None

        def send(event):
            if relative and event.kind in ("button", "scroll"):
                return self._output.send(event, relative=True)
            return self._output.send(event)

        try:
            index = 0
            while index < len(events):
                event = events[index]
                index += 1
                control = changes = None
                target = earliest = started + event.t / speed
                if event.kind in ("key", "button"):
                    control = (event.kind, event.key if event.kind == "key" else event.button)
                    changes = event.pressed != (control in held)  # falso na repetição automática
                    if changes and control in self._changed:
                        earliest = max(target, self._changed[control] + _FRAME_SECONDS)
                if self._wait_until(min(earliest, deadline)):
                    break
                now = time.perf_counter()
                if now >= deadline:
                    break
                if now - target > _FRAME_SECONDS:
                    # Correr atrás espremeria as próximas ações: o resto do ciclo anda junto.
                    started += now - target
                if event.kind == "wait":
                    continue
                # Junta os movimentos seguidos que já venceram, sem passar por cima de outra ação.
                while (event.kind in ("move", "relative") and index < len(events)
                       and events[index].kind == event.kind
                       and started + events[index].t / speed <= now):
                    following = events[index]
                    index += 1
                    event = replace(following, dx=event.dx + following.dx, dy=event.dy + following.dy)
                if event.kind in ("move", "relative"):
                    turned_at = event.t if event.kind == "relative" else None
                # O cursor só fica livre após 0,05 s tanto no tempo gravado quanto no real.
                interval = event.t - turned_at if turned_at is not None else 0
                relative = turned_at is not None and min(interval, interval / speed) < 0.05
                if event.kind in ("move", "button", "scroll"):
                    position = (event.x, event.y)
                if control is not None:
                    if event.pressed:
                        held[control] = event
                    changed = send(event)
                    if changes:
                        self._changed[control] = time.perf_counter() if changed is None else changed
                    if not event.pressed:
                        held.pop(control, None)
                else:
                    send(event)
        except Exception as exc:
            error = exc
        finally:
            for control, event in reversed(held.items()):
                if error is None and control in self._changed:
                    self._wait_until(self._changed[control] + _FRAME_SECONDS)  # não espera se parou
                try:
                    if event.kind == "button":
                        event = replace(event, x=position[0], y=position[1])
                    changed = send(replace(event, pressed=False))
                    self._changed[control] = time.perf_counter() if changed is None else changed
                except Exception as exc:
                    if error is None:
                        error = exc
        if error is not None:
            raise error
