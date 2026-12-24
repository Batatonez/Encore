"""Eventos agrupados em ações que uma pessoa reconhece, e as edições de volta para eventos."""

from dataclasses import dataclass

from .model import Event

# Meio segundo parado já se nota; menos que isso é só o ritmo normal entre cliques e teclas.
# O mesmo limite separa apertar de segurar.
PAUSE_SECONDS = 0.5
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
    last: int = -1  # na espera, índice do evento que a encerra
    held: tuple[tuple[str, str], ...] = ()  # na espera, o que continua apertado

    @property
    def seconds(self) -> float:
        return self.end - self.start


class Timeline:
    """Um macro e as ações dele, em ordem de início. Editar devolve outra Timeline."""

    def __init__(self, events: list[Event]):
        self.events = events
        self.actions: list[Action] = []
        self._owner: list[int] = [-1] * len(events)  # ação dona de cada evento; -1 se nenhuma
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
            if t - now >= PAUSE_SECONDS:
                pause(index, control if not event.pressed else None)
            previous, now = index, t

            if kind == "move" or kind == "relative":
                if kind == "move":
                    if button is not None:
                        owner[index] = button.id  # faz parte do clique ou do arrasto
                        continue
                    following = events[index + 1] if index + 1 < len(events) else event
                    if (following.kind in ("button", "scroll") and following.t == t
                            and following.x == event.x and following.y == event.y):
                        continue  # posiciona o clique seguinte, que fica com ele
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
                action.end = t
                if kind == "button":
                    if max(abs(event.x - action.x), abs(event.y - action.y)) >= _DRAG_PIXELS:
                        action.kind = "drag"
                    button = next((held[c] for c in reversed(held) if c[0] == "button"), None)
            owner[index] = action.id
            if kind != "key" and index and owner[index - 1] == -1 and events[index - 1].kind == "move":
                owner[index - 1] = action.id

        if events:
            end = events[-1].t
            if end - now >= PAUSE_SECONDS:
                pause(len(events) - 1, next(reversed(held), None))
            for action in held.values():  # o player solta no fim
                action.end = end

    def without(self, rows) -> "Timeline":
        """Apaga ações. O resto continua no mesmo tempo; só uma espera apagada encurta o macro."""
        chosen = [self.actions[row] for row in set(rows)]
        if len(chosen) == len(self.actions):
            return Timeline([])
        return self._edited({a.id for a in chosen if a.kind != "wait"},
                            {a.id: 0.0 for a in chosen if a.kind == "wait"})

    def with_wait(self, row: int, seconds: float) -> "Timeline":
        return self._edited(set(), {self.actions[row].id: seconds})

    def _edited(self, removed: set[int], waits: dict[int, float]) -> "Timeline":
        events, owner = self.events, self._owner
        result: list[Event] = []
        shift = last = 0.0
        turned = kept_turned = None  # hora do último giro, antes e depois da edição
        nearest = 0.0  # quanto o giro estava antes do clique; sem giro, qualquer distância é nova

        def copy(start: int, stop: int, limit: float = float("inf")) -> None:
            nonlocal last, turned, kept_turned, nearest
            for index in range(start, stop):
                event = events[index]
                kind, t = event.kind, event.t
                locked = False
                if kind == "relative":
                    turned = t
                elif kind == "move":
                    turned = None
                elif kind == "button" or kind == "scroll":
                    nearest = float("inf") if turned is None else t - turned
                    locked = nearest < _LOCKED_SECONDS
                if owner[index] in removed or t > limit:
                    continue
                if shift or t < last:
                    # max: a conta com frações não pode deixar um tempo antes do anterior.
                    t = max(t + shift, last)
                    event = Event(t, kind, event.x, event.y, event.button, event.pressed,
                                  event.dx, event.dy, event.key)
                last = t
                if kind == "relative":
                    kept_turned = t
                elif kind == "move":
                    kept_turned = None
                elif (kept_turned is not None and not locked and (kind == "button" or kind == "scroll")
                      and t - kept_turned < min(_NEAR_SECONDS, nearest - 1e-6)):
                    # A edição aproximou o giro do clique, e em alguma velocidade o player
                    # deixaria de levar o cursor ao lugar.
                    result.append(Event(t, "move", event.x, event.y))
                    kept_turned = None
                result.append(event)

        done = 0
        for wait in (self.actions[id] for id in sorted(waits)):
            copy(done, wait.first + 1)
            # O que sobra na pausa é repetição de tecla segurada: além do novo fim, não faz falta.
            copy(wait.first + 1, wait.last, wait.start + waits[wait.id])
            shift += waits[wait.id] - wait.seconds
            done = wait.last
        copy(done, len(events))

        end = events[-1].t + shift
        if last < end:
            result.append(Event(end, "wait"))  # apagar o final não muda a duração do ciclo
        return Timeline(result)
