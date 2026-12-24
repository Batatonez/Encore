"""Eventos agrupados em ações que uma pessoa reconhece, e as edições de volta para eventos."""

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, fields, replace
from operator import attrgetter

from .model import Event

# Meio segundo parado já se nota; menos que isso é só o ritmo normal entre cliques e teclas.
# O mesmo limite separa apertar de segurar.
PAUSE_SECONDS = 0.5
_REST = attrgetter(*(field.name for field in fields(Event) if field.name != "t"))
SHORTEST_SECONDS = 0.05  # um aperto mais curto que isto o jogo pode nem ver
_DRAG_PIXELS = 8  # menos que isso é a mão tremendo no clique


def _modes(event: Event, gap: float) -> tuple[bool, bool]:
    """Se o player trata o cursor como preso neste clique, a 1x e a 10x. `gap` é o tempo desde o giro."""
    if event.locked is not None:
        return event.locked, event.locked
    return gap < 0.05, gap / 10 < 0.05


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
            Event(end, "key", key=a.name) if a.kind == "key"
            else Event(end, "button", x, y, a.name, locked=self._ends_locked(a))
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

    def _ends_locked(self, action: Action) -> bool:
        """Como o player trata, no fim, a soltura do botão que o macro deixou apertado."""
        last = next((e for e in reversed(self.events) if e.kind in ("move", "relative")), None)
        turned = last.t if last is not None and last.kind == "relative" else float("-inf")
        return _modes(self.events[action.first], action.start - turned)[0]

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
        # Só macro antigo tem clique que não diz se o cursor estava preso. Nele, o que outra edição
        # já escreveu também é suposição e se reavalia: anota como cada clique era tocado.
        guessed = any(e.locked is None for e in events if e.kind in ("button", "scroll"))
        old: dict[int, tuple[tuple[bool, bool], int]] = {}
        turned, placed = float("-inf"), -1  # placed: o último evento que diz onde está o cursor
        for index, event in enumerate(events):
            if event.kind == "relative":
                turned = event.t
            elif event.kind in ("move", "button", "scroll"):
                if event.kind == "move":
                    turned = float("-inf")
                else:
                    old[index] = _modes(event, event.t - turned), placed
                placed = index

        result: list[Event] = []
        turned, placed = float("-inf"), -1
        turns: list[int] = []  # os giros desde placed
        found = -1
        # No empate vale a ordem gravada: solta a tecla antes de apertar de novo.
        for index in sorted((i for i, t in enumerate(times) if t is not None), key=times.__getitem__):
            event, t = events[index], times[index]
            if t != event.t:
                event = Event(t, *_REST(event))
            if event.kind == "relative":
                turned = t
                turns.append(index)
            elif event.kind in ("move", "button", "scroll"):
                if event.kind == "move":
                    turned = float("-inf")
                else:
                    modes, before = old[index]
                    if guessed and (before != placed or not all(before < turn < index for turn in turns)):
                        modes = False, False  # o cursor já não está onde estava: vai ao lugar gravado
                    if _modes(event, t - turned) != modes:
                        event = replace(event, locked=modes[0])
                placed, turns = index, []
            if index == followed:
                found = len(result)
            result.append(event)

        if not result or result[-1].t < end:
            result.append(Event(end, "wait"))  # apagar o final não muda a duração do ciclo
        timeline = Timeline(result)
        return timeline, timeline._owner[found] if found >= 0 else -1


# Cortes no tempo: tocar a partir de um ponto e trocar um trecho por outra gravação.

def _split(events: list[Event], t: float, chosen=()) -> tuple[list[Event], list[Event]]:
    """O que vem antes e depois do corte. No instante exato, cada evento segue a ação dele:
    fica antes a que já tinha começado, ou a escolhida, e depois a que começa ali."""
    timeline = Timeline(events)
    first = bisect_left(events, t, key=attrgetter("t"))
    last = bisect_right(events, t, key=attrgetter("t"))
    parts = events[:first], []
    for event, owner in zip(events[first:last], timeline._owner[first:last]):
        begins = owner >= 0 and owner not in chosen and timeline.actions[owner].start >= t
        parts[begins].append(event)
    return parts[0], parts[1] + events[last:]


def _control(event: Event) -> tuple[str, str]:
    return event.kind, event.key or event.button


def _held(events: list[Event]) -> dict[tuple[str, str], Event]:
    """O que fica apertado no fim, e o aperto de cada um dizendo se o cursor estava preso."""
    held: dict[tuple[str, str], Event] = {}
    turned = float("-inf")
    for event in events:
        if event.kind in ("move", "relative"):
            turned = event.t if event.kind == "relative" else float("-inf")
        elif event.kind in ("key", "button"):
            control = _control(event)
            if not event.pressed:
                held.pop(control, None)
            elif control not in held:
                if event.kind == "button" and event.locked is None:
                    event = replace(event, locked=_modes(event, event.t - turned)[0])
                held[control] = event
    return held


def _place(events: list[Event]) -> tuple[int, int] | None:
    """Onde os eventos deixam o cursor; None se não dizem."""
    return next(((e.x, e.y) for e in reversed(events) if e.kind in ("move", "button", "scroll")), None)


def _last_turn(events: list[Event]) -> float:
    """Quando foi o giro, se o último movimento foi um."""
    last = next((e for e in reversed(events) if e.kind in ("move", "relative")), None)
    return last.t if last is not None and last.kind == "relative" else float("-inf")


def _released(press: Event, t: float, before: list[Event]) -> Event:
    if press.kind == "key":
        return replace(press, t=t, pressed=False)
    x, y = _place(before)
    # Depois de um giro, levar o cursor a um lugar para soltar o botão giraria a câmera.
    locked = press.locked or _last_turn(before) >= 0
    return replace(press, t=t, x=x, y=y, pressed=False, locked=locked)


def _settled(before: list[Event], after: list[Event]) -> list[Event]:
    """O que vem depois do corte. Em macro antigo, um clique depende do giro que ficou para trás."""
    result = list(after)
    turned = _last_turn(before)
    for index, event in enumerate(result):
        if event.kind in ("move", "relative"):
            break
        if event.kind in ("button", "scroll") and event.locked is None:
            result[index] = replace(event, locked=_modes(event, event.t - turned)[0])
    return result


def played_from(events: list[Event], t: float) -> list[Event]:
    """O macro de t em diante, começando com o cursor no lugar e com o que já estava apertado."""
    before, after = _split(events, t)
    entry = [replace(press, t=0.0) for press in _held(before).values()]
    place = _place(before)
    if place is not None:
        arrive = Event(0.0, "move", x=place[0], y=place[1])
        grabbed = [e for e in entry if e.kind == "button" and not e.locked]
        if not grabbed:
            entry.insert(0, arrive)
        elif (grabbed[-1].x, grabbed[-1].y) != place:
            entry.append(arrive)  # um arrasto pega no lugar de origem e vai até onde estava
    return entry + [replace(e, t=e.t - t) for e in _settled(before, after)]


def played_until(events: list[Event], t: float) -> list[Event]:
    return _split(events, t)[0] + [Event(t, "wait")]


def with_section(events: list[Event], start: float, end: float, new: list[Event],
                 inherited=frozenset(), chosen=()) -> list[Event]:
    """Troca o trecho pela gravação nova; o resto anda junto.

    Em cada emenda, fica apertado só o que a parte seguinte tinha apertado: no início, o que a
    pessoa segurava ao assumir (`inherited`); no fim, o que o macro segurava naquele ponto.
    `chosen` são as ações que o trecho cobre, se ele veio de uma escolha.
    """
    before, _ = _split(events, start)
    until, rest = _split(events, end, chosen) if end < events[-1].t else (events, [])
    held = _held(before)
    # Soltou antes de assumir e o aviso chegou depois: na prática, nem segurava.
    gone = inherited - _held([e for e in new if e.t == 0]).keys()
    fresh, kept = [], set()
    for event in new:
        control = _control(event)
        if event.kind == "wait" or event.t == 0 and control in gone:
            continue
        if event.pressed and control in held and control in inherited and control not in kept:
            kept.add(control)  # já vinha apertado e continua: não solta nem aperta de novo
        else:
            fresh.append(replace(event, t=start + event.t))
    result = before + [_released(press, start, before)
                       for control, press in held.items() if control not in kept] + fresh

    join = start + new[-1].t
    held = _held(result)
    wanted = _held(until) if rest else {}
    result += [_released(press, join, result)
               for control, press in held.items() if control not in wanted]
    result += [replace(press, t=join) for control, press in wanted.items() if control not in held]
    result += [replace(e, t=max(join, e.t + join - end)) for e in _settled(until, rest)]
    finish = max(join, result[-1].t if result else join)
    result += [_released(press, finish, result) for press in _held(result).values()]
    if not result or result[-1].t < finish:
        result.append(Event(finish, "wait"))
    return result
