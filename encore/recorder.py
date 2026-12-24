"""Gravação thread-safe de eventos de entrada."""

import time
from dataclasses import replace
from threading import Lock

from .model import Event, MODIFIER_KEYS


# Um jogo lento ainda recoloca o cursor preso dentro deste tempo.
_FOLLOW_SECONDS = 0.25
_FRAME_SECONDS = 0.1
_ONSET_SECONDS = 0.01
_GROUP_SECONDS = 0.004


class Recorder:
    def __init__(self, clock=time.perf_counter):
        self._clock = clock
        self._lock = Lock()
        self._active = False
        self._started = 0.0
        self._events: list[Event] = []
        self._pressed: set[tuple[str, str]] = set()
        self._reset_motion()

    def _reset_motion(self) -> None:
        # Trecho ainda sem veredito: guarda o movimento absoluto e o relativo, e
        # cada "move" leva junto a posição do cursor antes dele.
        self._tail: list[tuple[Event, tuple[int, int] | None]] = []
        self._raw = False
        self._last: tuple[int, int] | None = None
        self._anchor: tuple[int, int] | None = None  # onde o jogo prende o cursor
        self._anchored_at = 0.0
        self._held = False  # preso pelo ClipCursor
        self._moved_at = 0.0
        self._turning = False  # o último movimento já fechado foi giro

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    def start(self) -> None:
        with self._lock:
            self._started = self._clock()
            self._events.clear()
            self._pressed.clear()
            self._reset_motion()
            self._active = True

    def feed(self, event_sem_tempo: Event) -> int:
        with self._lock:
            if not self._active:
                return 0
            event = event_sem_tempo
            cursor = None
            if event.kind in ("key", "button"):
                control = (event.kind, event.key if event.kind == "key" else event.button)
                if event.pressed:
                    self._pressed.add(control)
                elif control in self._pressed:
                    self._pressed.remove(control)
                else:
                    return 0
            now = self._clock() - self._started
            if event.kind == "move":
                # dx e dy dizem quanto este movimento tirou o cursor de onde ele estava.
                cursor = (event.x - event.dx, event.y - event.dy)
                self._moved_at = now
                if self._raw:
                    self._track(cursor, now)
                self._last = (event.x, event.y)
                event = Event(now, "move", x=event.x, y=event.y)
            elif event.kind == "relative":
                self._raw = True
                self._moved_at = now
                self._held = event.pressed
                if event.pressed:  # ClipCursor em área mínima
                    self._pin((event.x, event.y), now)
                event = Event(now, "relative", dx=event.dx, dy=event.dy)
            else:
                event = replace(event, t=now)
                if self._anchor is not None and event.kind != "key":
                    self._observe((event.x, event.y), now)
                if now - self._moved_at > 2 * _FOLLOW_SECONDS:
                    self._close()
            self._tail.append((event, cursor))
            return len(self._events) + len(self._tail)

    def _track(self, cursor: tuple[int, int], now: float) -> None:
        """Compara onde o cursor está com onde o último movimento o deixou."""
        jumped = self._last is not None and cursor != self._last
        if self._anchor is not None:
            if jumped:
                self._pin(cursor, now)
            elif cursor == self._anchor:
                self._anchored_at = now  # movimento menor que um pixel: não prova nada
            elif now - self._anchored_at > _FOLLOW_SECONDS:
                self._unpin()
            return
        # Voltar para um ponto por onde acabou de passar é o jogo prendendo o cursor.
        # Um salto isolado, para outro lugar, não é.
        if jumped and any(event.kind == "relative" for event, _ in self._tail) and any(
                seen == cursor for _, seen in self._tail):
            self._pin(cursor, now)
        elif self._tail and self._tail[0][0].t < now - 2 * _FOLLOW_SECONDS:
            old = next((i for i, (event, _) in enumerate(self._tail)
                        if event.t >= now - _FOLLOW_SECONDS), len(self._tail))
            self._settle(old, locked=False)

    def _pin(self, cursor: tuple[int, int], now: float) -> None:
        if self._anchor is None:
            start = next((i for i, (_, seen) in enumerate(self._tail) if seen == cursor),
                         len(self._tail))
            began = self._tail[start][0].t if start < len(self._tail) else now
            self._settle(self._onset(start, began), locked=False)
        self._settle(self._onset(len(self._tail), now), locked=True)
        self._anchor = cursor
        self._anchored_at = now

    def _observe(self, cursor: tuple[int, int], now: float) -> None:
        """Clique e rolagem também mostram onde o cursor está."""
        if cursor == self._anchor:
            self._pin(cursor, now)
        elif cursor != self._last and not self._held:
            # Foi levado para outro lugar sem o mouse andar: o jogo soltou o cursor.
            self._settle(len(self._tail), locked=True)
            self._anchor = None

    def _onset(self, index: int, began: float) -> int:
        """Inclui a amostra bruta que chegou logo antes do hook do mesmo movimento."""
        first = index
        while (first and self._tail[first - 1][0].kind == "relative"
               and began - self._tail[first - 1][0].t < _ONSET_SECONDS):
            first -= 1
        # No meio de um movimento contínuo, ela pertence ao hook anterior.
        if first and self._tail[first - 1][0].kind == "move" and (
                began - self._tail[first - 1][0].t < _ONSET_SECONDS):
            return index
        return first

    def _unpin(self) -> None:
        # Quem solta o cursor é uma tecla ou um botão: o que veio antes ainda é giro.
        cut = 0
        for index, (event, _) in enumerate(self._tail):
            if event.kind == "move" and event.t - self._anchored_at > _FRAME_SECONDS or (
                    event.kind == "button" and event.pressed):
                break  # já estava solto antes de qualquer tecla
            if event.kind in ("key", "button"):
                cut = index + 1
                break
        self._settle(cut, locked=True)
        self._anchor = None

    def _close(self) -> None:
        """Fecha o trecho sem esperar o próximo movimento."""
        # Na dúvida, um clique fora do ponto preso vale como cursor solto.
        if self._anchor is not None and not self._held and any(
                event.kind == "move" and event.t - self._anchored_at > _FRAME_SECONDS
                or event.kind in ("button", "scroll") and (event.x, event.y) != self._anchor
                for event, _ in self._tail):
            self._unpin()
        self._settle(len(self._tail), locked=self._anchor is not None)

    def _settle(self, count: int, locked: bool) -> None:
        """Fecha o começo do trecho, ficando com um só dos dois registros do movimento."""
        dropped = "move" if locked else "relative"
        for event, _ in self._tail[:count]:
            if event.kind == dropped:
                continue
            if event.kind in ("move", "relative"):
                self._turning = event.kind == "relative"
            elif self._turning and not locked and event.kind in ("button", "scroll"):
                # Solto depois do giro: leva o cursor ao lugar gravado do clique.
                self._events.append(Event(event.t, "move", x=event.x, y=event.y))
                self._turning = False
            last = self._events[-1] if self._events else None
            if (event.kind == "relative" and last is not None and last.kind == "relative"
                    and event.t - last.t < _GROUP_SECONDS):
                self._events[-1] = replace(last, dx=last.dx + event.dx, dy=last.dy + event.dy)
            else:
                self._events.append(event)
        del self._tail[:count]

    def stop(self, drop_last_click: bool = False) -> list[Event]:
        with self._lock:
            self._active = False
            self._close()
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
            if event.kind not in ("move", "relative"):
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
            events.append(Event(stopped, "wait"))
        return events
