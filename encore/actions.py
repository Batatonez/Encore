"""Eventos agrupados em ações que uma pessoa reconhece, e as edições de volta para eventos."""

from dataclasses import dataclass, fields
from operator import attrgetter

from .model import Event

# Meio segundo parado já se nota; menos que isso é só o ritmo normal entre cliques e teclas.
# O mesmo limite separa apertar de segurar.
PAUSE_SECONDS = 0.5
_REST = attrgetter(*(field.name for field in fields(Event) if field.name != "t"))
SHORTEST_SECONDS = 0.05  # um aperto mais curto que isto o jogo pode nem ver
_DRAG_PIXELS = 8  # menos que isso é a mão tremendo no clique
_LOCKED_SECONDS = 0.05  # até aqui após um giro, o player clica sem reposicionar o cursor
_NEAR_SECONDS = 0.51  # o mesmo a 10x, a maior velocidade, com folga para a conta com frações


@dataclass(slots=True)
class Action:
    id: int
    kind: str  # key, button, drag, scroll, move, turn ou wait
    start: float
    end: float
    name: str = ""  # tecla, botão ou "up"/"down" na rolagem
    x: int = 0
    y: int = 0
    first: int = -1  # índice do evento que abre a ação; na espera, do último antes dela
    last: int = -1  # índice do evento que encerra a espera ou o aperto
    held: tuple[tuple[str, str], ...] = ()  # na espera, o que continua apertado

    @property
    def seconds(self) -> float:
        return self.end - self.start

    @property
    def control(self) -> tuple[str, str]:
        """O que a ação ocupa: duas com o mesmo controle nunca acontecem juntas."""
        if self.kind in ("key", "button", "drag"):
            return "button" if self.kind == "drag" else self.kind, self.name
        return self.kind, ""


class Timeline:
    """Um macro e as ações dele, em ordem de início. Editar devolve outra Timeline."""

    def __init__(self, events: list[Event]):
        self.events = events
        self.actions: list[Action] = []
        self._owner: list[int] = [-1] * len(events)  # ação dona de cada evento; -1 se nenhuma
        self._open: list[Action] = []  # apertos que o macro não solta, na ordem em que o player solta
        self._group()
        if not self.actions:
            self.events = []

    def _group(self) -> None:
        events, actions, owner = self.events, self.actions, self._owner
        held: dict[tuple[str, str], Action] = {}
        motion = scroll = button = None  # button: o último apertado e ainda não solto
        previous, now = -1, 0.0  # último evento que conta para as pausas

        def add(kind, index, start, name="", x=0, y=0) -> Action:
            action = Action(len(actions), kind, start, start, name, x, y, index)
            actions.append(action)
            return action

        def pause(index, control=None) -> None:
            # Segurar uma tecla sem fazer mais nada já é a própria ação, não uma espera.
            if control is not None and control in held and held[control].first == previous:
                return
            wait = add("wait", previous, now)
            wait.end, wait.last, wait.held = events[index].t, index, tuple(held)

        for index, event in enumerate(events):
            kind = event.kind
            if kind == "wait":
                continue
            control = None
            if kind == "key" or kind == "button":
                control = (kind, event.key if kind == "key" else event.button)
                if event.pressed == (control in held):
                    # Repetição automática da tecla, ou soltura do que não foi apertado.
                    if event.pressed:
                        owner[index] = held[control].id
                    continue
            t = event.t
            following = events[index + 1] if index + 1 < len(events) else event
            if (kind == "relative" and not event.dx and not event.dy and following.t == t
                    and following.kind in ("button", "scroll")):
                continue  # só marca que o clique seguinte tem o cursor preso, e fica com ele
            if t - now >= PAUSE_SECONDS:
                pause(index, control if not event.pressed else None)
            previous, now = index, t

            if kind == "move" or kind == "relative":
                if kind == "move":
                    if (following.kind in ("button", "scroll") and following.t == t
                            and following.x == event.x and following.y == event.y):
                        continue  # posiciona o clique seguinte, que fica com ele
                    if button is not None:
                        owner[index] = button.id  # faz parte do clique ou do arrasto
                        continue
                wanted = "move" if kind == "move" else "turn"
                if motion is None or motion.kind != wanted or t - motion.end >= PAUSE_SECONDS:
                    motion = add(wanted, index, t)
                motion.end = t
                owner[index] = motion.id
                continue

            if kind == "scroll":
                way = "up" if event.dy > 0 else "down" if event.dy else "side"
                if scroll is None or scroll.name != way or t - scroll.end >= PAUSE_SECONDS:
                    scroll = add("scroll", index, t, way, event.x, event.y)
                scroll.end = t
                action = scroll
            elif event.pressed:
                action = held[control] = add(kind, index, t, control[1], event.x, event.y)
                if kind == "button":
                    button = action
                    scroll = None
                    # Um clique não interrompe o giro da câmera; o botão direito começa outro.
                    if motion is not None and (motion.kind == "move" or control[1] == "right"):
                        motion = None
            else:
                action = held.pop(control)
                action.end, action.last = t, index
                if kind == "button":
                    if max(abs(event.x - action.x), abs(event.y - action.y)) >= _DRAG_PIXELS:
                        action.kind = "drag"
                    button = next((held[c] for c in reversed(held) if c[0] == "button"), None)
            owner[index] = action.id
            if kind != "key" and index and owner[index - 1] == -1 and events[index - 1].kind in ("move", "relative"):
                owner[index - 1] = action.id

        if events:
            end = events[-1].t
            if end - now >= PAUSE_SECONDS:
                pause(len(events) - 1, next(reversed(held), None))
            self._open = list(reversed(held.values()))
            for number, action in enumerate(self._open):  # o player solta no fim
                action.end, action.last = end, len(events) + number

    def without(self, rows) -> "Timeline":
        """Apaga ações. O resto continua no mesmo tempo; só uma espera apagada encurta o macro."""
        chosen = [self.actions[row] for row in set(rows)]
        if len(chosen) == len(self.actions):
            return Timeline([])
        return self._edited({a.id for a in chosen if a.kind != "wait"},
                            {a.id: 0.0 for a in chosen if a.kind == "wait"})

    def with_wait(self, row: int, seconds: float) -> "Timeline":
        return self._edited(set(), {self.actions[row].id: seconds})

    def limits(self, row: int) -> tuple[float, float]:
        """Até onde a ação pode ir sem passar por cima da vizinha que usa o mesmo controle."""
        actions, control = self.actions, self.actions[row].control
        before = next((actions[i].end for i in range(row - 1, -1, -1)
                       if actions[i].control == control), 0.0)
        after = next((actions[i].start for i in range(row + 1, len(actions))
                      if actions[i].control == control), float("inf"))
        return before, after

    def moved(self, row: int, start: float) -> tuple["Timeline", int]:
        """Muda o momento de uma ação, e só dela. Devolve também a linha nova da ação."""
        low, high = self.limits(row)
        action = self.actions[row]
        start = max(low, min(start, high - action.seconds))
        # Os limites valem por evento porque a conta com frações pode passar deles.
        return self._placed(row, lambda index, t: max(low, min(start + (t - action.start), high)))

    def resized(self, row: int, seconds: float) -> tuple["Timeline", int]:
        """Muda quanto tempo uma tecla ou um botão fica apertado."""
        action = self.actions[row]
        start, last = action.start, action.last
        end = min(start + max(seconds, min(SHORTEST_SECONDS, action.seconds)), self.limits(row)[1])
        ratio = (end - start) / action.seconds if action.seconds else 0.0

        def place(index: int, t: float) -> float | None:
            if index == last:
                return end
            if action.kind == "key":
                return t if t <= end else None  # repetição automática não faz falta
            return min(start + (t - start) * ratio, end)  # o caminho do arrasto continua inteiro

        return self._placed(row, place)

    def _placed(self, row: int, place) -> tuple["Timeline", int]:
        """Põe cada evento da ação no tempo dado por place; None tira o evento."""
        x, y = next(((e.x, e.y) for e in reversed(self.events)
                     if e.kind in ("move", "button", "scroll")), (0, 0)) if self._open else (0, 0)
        end = self.events[-1].t
        # Sem uma soltura escrita, esticar o macro esticaria também o que ficou apertado.
        events = self.events + [
            Event(end, "key", key=a.name) if a.kind == "key" else Event(end, "button", x, y, a.name)
            for a in self._open]
        owner = self._owner + [action.id for action in self._open]
        times: list[float | None] = []
        for index, event in enumerate(events):
            t = event.t
            if owner[index] == row:
                t = place(index, t)
            elif event.kind == "wait" or owner[index] == -1 and event.kind in ("key", "button"):
                t = None  # soltura sem aperto: poderia soltar a tecla que passou para antes dela
            times.append(t)
        return self._rebuilt(events, owner, times, end, self.actions[row].first)

    def _edited(self, removed: set[int], waits: dict[int, float]) -> "Timeline":
        events, owner = self.events, self._owner
        times: list[float | None] = [None] * len(events)
        shift = last = 0.0

        def copy(start: int, stop: int, limit: float = float("inf")) -> None:
            nonlocal last
            for index in range(start, stop):
                t = events[index].t
                if owner[index] not in removed and t <= limit:
                    # max: a conta com frações não pode deixar um tempo antes do anterior.
                    times[index] = last = max(t + shift, last)

        done = 0
        for wait in (self.actions[id] for id in sorted(waits)):
            copy(done, wait.first + 1)
            # O que sobra na pausa é repetição de tecla segurada: além do novo fim, não faz falta.
            copy(wait.first + 1, wait.last, wait.start + waits[wait.id])
            shift += waits[wait.id] - wait.seconds
            done = wait.last
        copy(done, len(events))
        return self._rebuilt(events, owner, times, events[-1].t + shift)[0]

    def _rebuilt(self, events: list[Event], owner: list[int], times: list[float | None],
                 end: float, followed: int = -1) -> tuple["Timeline", int]:
        """Monta o macro com os tempos novos (None tira o evento). O clique não muda de lugar."""
        # Logo após um giro o player clica onde o cursor estiver. Guarda os cliques que já
        # eram assim: quanto tempo depois do giro e qual a última posição conhecida.
        near: dict[int, tuple[float, tuple[int, int] | None]] = {}
        turned = position = None
        for index, event in enumerate(events):
            kind = event.kind
            if kind == "relative":
                turned = event.t
            elif kind == "move":
                turned, position = None, (event.x, event.y)
            elif kind == "button" or kind == "scroll":
                if turned is not None and event.t - turned < _NEAR_SECONDS:
                    near[index] = event.t - turned, position
                position = (event.x, event.y)

        result: list[Event] = []
        turned = position = None
        found = -1
        # No empate vale a ordem gravada: solta a tecla antes de apertar de novo.
        for index in sorted((i for i, t in enumerate(times) if t is not None), key=times.__getitem__):
            event, t = events[index], times[index]
            kind = event.kind
            if t != event.t:
                event = Event(t, *_REST(event))
            if kind == "relative":
                turned = t
            elif kind == "move":
                turned, position = None, (event.x, event.y)
            elif kind == "button" or kind == "scroll":
                gap, before = near.get(index, (float("inf"), None))
                now = t - turned if turned is not None else float("inf")
                if getattr(event, "locked", None) is not None:
                    pass  # o próprio clique diz se o cursor estava preso
                elif gap < _LOCKED_SECONDS and before == position:
                    if now >= _LOCKED_SECONDS:
                        # O giro se afastou: um giro vazio mantém o clique onde o cursor está.
                        result.append(Event(t, "relative"))
                        turned = t
                elif now < _NEAR_SECONDS and (
                        before != position or now < max(gap - 1e-6, _LOCKED_SECONDS)):
                    # Em alguma velocidade o player deixaria de levar o cursor ao lugar.
                    if result and result[-1] == Event(t, "relative"):
                        result.pop()
                    result.append(Event(t, "move", event.x, event.y))
                    turned = None
                position = (event.x, event.y)
            if index == followed:
                found = len(result)
            result.append(event)

        if not result or result[-1].t < end:
            result.append(Event(end, "wait"))  # apagar o final não muda a duração do ciclo
        timeline = Timeline(result)
        return timeline, timeline._owner[found] if found >= 0 else -1
