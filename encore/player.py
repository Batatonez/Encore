"""Reprodução de macros com agendamento por tempo absoluto."""

import time
from dataclasses import replace
from threading import TIMEOUT_MAX, Event as Signal, Lock, Thread, current_thread

from .model import Event, Playback, Profile


class Player:
    def __init__(self, output, on_progress=None, on_finish=None, ready=None):
        self._output = output
        self._on_progress = on_progress
        self._on_finish = on_finish
        self._ready = ready
        self._lock = Lock()
        self._thread: Thread | None = None
        self._cancel = Signal()

    @property
    def active(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def play(self, events, playback: Playback, start_profile: Profile | None = None) -> None:
        while True:
            with self._lock:
                thread = self._thread
                if thread is None or not thread.is_alive():
                    self._cancel.clear()
                    intro = tuple(start_profile.events) if start_profile else ()
                    intro_speed = start_profile.playback.speed if start_profile else 1.0
                    self._thread = Thread(
                        target=self._run, args=(tuple(events), replace(playback), intro, intro_speed),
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

    def _run(self, events: tuple[Event, ...], playback: Playback,
             intro: tuple[Event, ...], intro_speed: float) -> None:
        error = None
        try:
            if events:
                if self._ready is not None:
                    deadline = time.perf_counter() + 2
                    while not self._cancel.is_set() and time.perf_counter() < deadline:
                        if self._ready() or self._wait_until(min(time.perf_counter() + 0.01, deadline)):
                            break
                if intro and not self._cancel.is_set():
                    self._play_cycle(intro, intro_speed, time.perf_counter(), float("inf"))
                if not self._cancel.is_set():
                    self._repeat(events, playback)
        except Exception as exc:
            error = exc
        finally:
            if self._on_finish is not None:
                self._on_finish(error)

    def _repeat(self, events: tuple[Event, ...], playback: Playback) -> None:
        deadline = (time.perf_counter() + playback.seconds
                    if playback.mode == "time" else float("inf"))
        cycle = 1
        while not self._cancel.is_set() and time.perf_counter() < deadline:
            started = time.perf_counter()
            if self._on_progress is not None:
                self._on_progress(cycle)
            self._play_cycle(events, playback.speed, started, deadline)
            self._wait_until(started + 0.01)
            if playback.mode == "count" and cycle >= playback.count:
                return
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
                self._output.send(event, relative=True)
            else:
                self._output.send(event)

        try:
            for event in events:
                target = min(started + event.t / speed, deadline)
                if self._wait_until(target) or time.perf_counter() >= deadline:
                    break
                if event.kind == "wait":
                    continue
                if event.kind in ("move", "relative"):
                    turned_at = event.t if event.kind == "relative" else None
                # O cursor só fica livre após 0,05 s tanto no tempo gravado quanto no real.
                interval = event.t - turned_at if turned_at is not None else 0
                relative = turned_at is not None and min(interval, interval / speed) < 0.05
                if event.kind in ("move", "button", "scroll"):
                    position = (event.x, event.y)
                if event.kind in ("key", "button"):
                    control = (event.kind, event.key if event.kind == "key" else event.button)
                    if event.pressed:
                        held[control] = event
                    send(event)
                    if not event.pressed:
                        held.pop(control, None)
                else:
                    send(event)
        except Exception as exc:
            error = exc
        finally:
            for event in reversed(held.values()):
                try:
                    if event.kind == "button":
                        event = replace(event, x=position[0], y=position[1])
                    send(replace(event, pressed=False))
                except Exception as exc:
                    if error is None:
                        error = exc
        if error is not None:
            raise error
