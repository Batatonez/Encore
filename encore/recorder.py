"""Gravação thread-safe de eventos de entrada."""

import time
from dataclasses import replace
from threading import Lock

from .model import Event


class Recorder:
    def __init__(self, clock=time.perf_counter):
        self._clock = clock
        self._lock = Lock()
        self._active = False
        self._started = 0.0
        self._events: list[Event] = []
        self._pressed: set[tuple[str, str]] = set()

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    def start(self) -> None:
        with self._lock:
            self._started = self._clock()
            self._events.clear()
            self._pressed.clear()
            self._active = True

    def feed(self, event_sem_tempo: Event) -> None:
        with self._lock:
            if not self._active:
                return
            event = event_sem_tempo
            if event.kind in ("key", "button"):
                control = (event.kind, event.key if event.kind == "key" else event.button)
                if event.pressed:
                    if event.kind == "key" and control in self._pressed:
                        return
                    self._pressed.add(control)
                elif control in self._pressed:
                    self._pressed.remove(control)
                else:
                    return
            self._events.append(replace(event, t=self._clock() - self._started))

    def stop(self, drop_last_click: bool = False) -> list[Event]:
        with self._lock:
            self._active = False
            events, self._events = self._events, []
            self._pressed.clear()
        if drop_last_click:
            for index in range(len(events) - 1, -1, -1):
                event = events[index]
                if event.kind == "button" and event.button == "left" and event.pressed:
                    del events[index:]
                    break
        return events
