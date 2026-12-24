"""Gravação thread-safe de eventos de entrada."""

import time
from bisect import bisect_left
from dataclasses import replace
from threading import Lock

from .model import Event, MODIFIER_KEYS


# Um jogo lento ainda recoloca o cursor preso dentro deste tempo.
_FOLLOW_SECONDS = 0.25
_PENDING_SECONDS = 1.0  # quanto se espera um jogo travado mostrar que prende o cursor
_FRAME_SECONDS = 0.1
_ONSET_SECONDS = 0.01
_TURN_SECONDS = 0.004  # o giro perde precisão se cada pedaço ficar grande
MOVE_SECONDS = 0.008
_CLICK_SECONDS = 1.0  # entre o clique em parar e a interface tratar


def append_motion(events: list[Event], event: Event, seconds: float) -> None:
    """Acrescenta um movimento, juntando ao anterior o que ficou perto demais do ponto de antes.

    O pedaço junto sai no instante do último, com a soma exata, e uma volta nunca se junta à ida.
    """
    if len(events) > 1:
        kept, last = events[-2:]
        if last.kind == kept.kind == event.kind and event.t - kept.t < seconds:
            if event.kind == "move":
                before = last.x - kept.x, last.y - kept.y
                after = event.x - last.x, event.y - last.y
            else:
                before, after = (last.dx, last.dy), (event.dx, event.dy)
            if before[0] * after[0] >= 0 and before[1] * after[1] >= 0:
                events[-1] = Event(event.t, event.kind, x=event.x, y=event.y,
                                   dx=last.dx + event.dx, dy=last.dy + event.dy)
                return
    events.append(event)


class Recorder:
    def __init__(self, clock=time.perf_counter):
        # Quem ouve o atalho de parada anota aqui o instante e a combinação: o que vier
        # depois já não faz parte da gravação, mesmo que a interface demore a parar.
        self.cut: tuple[float, str] | None = None
        self._clock = clock
        self._lock = Lock()
        self._active = False
        self._started = 0.0
        self._events: list[Event] = []
        # O último aperto do que está apertado, com `t` no relógio.
        self._pressed: dict[tuple[str, str], Event] = {}
        self._taken_over = False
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
        self._moved_free_at = -1.0  # último movimento absoluto já fechado
        self._dragging: set[str] = set()  # botões apertados nos eventos já fechados
        self._now = 0.0

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    def start(self) -> None:
        with self._lock:
            self._started = self._clock()
            self.cut = None
            self._events.clear()
            self._pressed.clear()
            self._reset_motion()
            self._taken_over = False
            self._active = True

    def holding(self, control: tuple[str, str]) -> bool:
        with self._lock:
            return control in self._pressed

    def take_over(self, released: dict[tuple[str, str], float]) -> set[tuple[str, str]]:
        """Recomeça a gravação agora, com o que a pessoa já segura apertado desde o instante zero.

        `released` diz quando o macro soltou cada controle: o que foi solto depois do último
        aperto dela o jogo vê solto, e não conta. Devolve os controles que contaram.
        """
        with self._lock:
            self._started = self._clock()
            self.cut = None
            self._events.clear()
            self._reset_motion()
            self._taken_over = True
            self._pressed = {control: event for control, event in self._pressed.items()
                             if event.t > released.get(control, float("-inf"))}
            self._tail = [(replace(event, t=0.0), None) for event in self._pressed.values()]
            return set(self._pressed)

    def feed(self, event_sem_tempo: Event) -> int:
        """O `t` recebido é há quanto tempo a entrada aconteceu, quando ela chega atrasada."""
        with self._lock:
            if not self._active:
                return 0
            event = event_sem_tempo
            at = self._clock() - event.t
            now = at - self._started
            # Depois de assumir, uma tecla de antes que chega atrasada ainda diz o que está apertado.
            if now < 0 and not (self._taken_over and event.kind in ("key", "button")) or (
                    self.cut is not None and at > self.cut[0]):
                return 0
            now = self._now = max(now, self._now)
            cursor = None
            if event.kind in ("key", "button"):
                control = (event.kind, event.key if event.kind == "key" else event.button)
                if event.pressed:
                    self._pressed[control] = replace(event, t=at)
                elif control in self._pressed:
                    del self._pressed[control]
                else:
                    return 0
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
                # Nunca fica sem dizer: é o que separa este macro dos antigos na hora de editar.
                event = replace(event, t=now, locked=None if event.locked is None else False)
                if event_sem_tempo.locked is False:
                    self._held = False
                if self._anchor is not None and event.kind != "key":
                    # Clique e rolagem também mostram onde o cursor está. Fora do ponto
                    # preso não provam nada: o veredito fica para o próximo movimento.
                    if (event.x, event.y) == self._anchor:
                        self._pin(self._anchor, now)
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
        elif self._tail and self._tail[0][0].t < now - _PENDING_SECONDS:
            old = next((i for i, (event, _) in enumerate(self._tail)
                        if event.t >= now - _PENDING_SECONDS / 2), len(self._tail))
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
        segment = self._tail[:count]
        moved = [self._moved_free_at]
        if not locked:
            moved += [event.t for event, _ in self._tail if event.kind == "move"]
        for event, _ in segment:
            if event.kind == "move":
                if locked:
                    continue
                self._turning = False
                self._moved_free_at = event.t
                if self._dragging:
                    self._events.append(event)  # o caminho do arrasto importa
                else:
                    append_motion(self._events, event, MOVE_SECONDS)
            elif event.kind == "relative":
                if not locked:
                    # Com o cursor solto, o movimento absoluto já conta tudo. Se não veio
                    # nenhum por perto, este é o único registro.
                    near = bisect_left(moved, event.t - _FRAME_SECONDS)
                    if near < len(moved) and moved[near] <= event.t + _FRAME_SECONDS:
                        continue
                self._turning = True
                append_motion(self._events, event, _TURN_SECONDS)
            else:
                if event.kind in ("button", "scroll"):
                    if self._raw:
                        event = replace(event, locked=locked)
                    if self._turning and not locked:
                        # Solto depois do giro: leva o cursor ao lugar gravado do clique.
                        self._events.append(Event(event.t, "move", x=event.x, y=event.y))
                        self._turning = False
                if event.kind == "button":
                    (self._dragging.add if event.pressed else self._dragging.discard)(event.button)
                self._events.append(event)
        del self._tail[:count]

    def stop(self, drop_last_click: bool = False) -> list[Event]:
        with self._lock:
            end = self._clock()
            combo = ""
            if self.cut is not None:
                end, combo = min(end, self.cut[0]), self.cut[1]
            end = max(end - self._started, self._now)
            self._active = False
            self._close()
            events, self._events = self._events, []
            held = set(self._pressed)  # `holding` ainda responde depois de parar

        if drop_last_click:
            end = self._drop_stop_click(events, end)
        modifiers = combo.split("+")[:-1]

        # Só o trecho final pode conter o modificador do atalho de parada.
        tail = []
        for index in range(len(events) - 1, -1, -1):
            event = events[index]
            if event.kind not in ("move", "relative"):
                if event.kind != "key" or event.key not in MODIFIER_KEYS:
                    break
                if not event.pressed:
                    held.discard(("key", event.key))
                elif ("key", event.key) in held and MODIFIER_KEYS[event.key] in modifiers:
                    continue
            tail.append(event)
        else:
            index = -1
        events[index + 1:] = reversed(tail)

        if events:
            events.append(Event(max(end, events[-1].t), "wait"))
        return events

    @staticmethod
    def _drop_stop_click(events: list[Event], end: float) -> float:
        """Tira o clique no botão de parar e devolve o instante dele, onde a gravação acaba."""
        last = None
        for index in range(len(events) - 1, -1, -1):
            event = events[index]
            if event.kind == "scroll" or event.kind == "button" and event.button != "left":
                break  # houve mais coisa depois do último clique: não foi ele que parou
            if event.kind == "button":
                last = last or event
                if end - last.t > _CLICK_SECONDS:
                    break
                if event.pressed:
                    events[index:] = [event for event in events[index + 1:] if event.kind == "key"]
                    return event.t
        return end
