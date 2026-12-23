"""Gravação thread-safe de eventos de entrada."""

import time
from dataclasses import replace
from threading import Lock

from .model import Event, MODIFIER_KEYS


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

    def feed(self, event_sem_tempo: Event) -> int:
        with self._lock:
            if not self._active:
                return 0
            event = event_sem_tempo
            if event.kind in ("key", "button"):
                control = (event.kind, event.key if event.kind == "key" else event.button)
                if event.pressed:
                    self._pressed.add(control)
                elif control in self._pressed:
                    self._pressed.remove(control)
                else:
                    return 0
            self._events.append(replace(event, t=self._clock() - self._started))
            return len(self._events)

    def stop(self, drop_last_click: bool = False) -> list[Event]:
        with self._lock:
            self._active = False
            events, self._events = self._events, []
            held, self._pressed = self._pressed, set()
            stopped = self._clock() - self._started if events and not drop_last_click else 0

        if drop_last_click:
            for index in range(len(events) - 1, -1, -1):
                event = events[index]
                if event.kind == "button" and event.button == "left" and event.pressed:
                    events[index:] = [event for event in events[index + 1:] if event.kind == "key"]
                    break

        # Só o trecho final pode conter o modificador do atalho de parada.
        tail = []
        for index in range(len(events) - 1, -1, -1):
            event = events[index]
            if event.kind != "move":
                if event.kind != "key" or event.key not in MODIFIER_KEYS:
                    break
                if not event.pressed:
                    held.discard(("key", event.key))
                elif ("key", event.key) in held:
                    continue
            tail.append(event)
        else:
            index = -1
        events[index + 1:] = reversed(tail)

        if events and not drop_last_click:
            mouse = next((e for e in reversed(events) if e.kind in ("move", "button", "scroll")), None)
            events.append(Event(stopped, "wait") if mouse is None else
                          Event(stopped, "move", x=mouse.x, y=mouse.y))
        return events
