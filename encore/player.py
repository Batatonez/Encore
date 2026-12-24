"""Reprodução de macros com agendamento por tempo absoluto."""

import gc
import time
from collections.abc import Sequence
from dataclasses import replace
from threading import TIMEOUT_MAX, Event as Signal, Lock, Thread, current_thread

from .inputs import boost_thread, prioritize
from .model import Event, MODIFIER_KEYS, Playback, Profile
from .recorder import MOVE_SECONDS, append_motion

# Pouco mais que um quadro a 30 FPS. Uma tecla que muda duas vezes no mesmo quadro o jogo
# pode nem ver; um atraso menor que isso ele não percebe e o macro recupera.
_FRAME_SECONDS = 0.035
_GAP_SECONDS = 0.1  # para recuperar atraso, só encurta a espera entre ações que passe disto
_HOVER_SECONDS = 0.017  # um quadro a 60 FPS com o cursor já no lugar do clique
_NUDGE_SECONDS = 0.005
_BEHIND_SECONDS = 0.01  # atraso em que os pontos de um trecho reto vão num envio só


def _prepare(events: tuple[Event, ...], speed: float) -> list[Event]:
    """Ajusta só o caminho do cursor livre: menos pontos, e no lugar um quadro antes do clique."""
    frame = _FRAME_SECONDS * speed
    result: list[Event] = []
    held: set[str] = set()
    cursor = None  # onde o macro deixou o cursor; None se não se sabe
    turned = False
    clicked_at = float("-inf")
    for index, event in enumerate(events):
        kind = event.kind
        if kind == "move":
            if held:
                result.append(event)  # o caminho do arrasto importa
            else:
                append_motion(result, event, MOVE_SECONDS * speed)
            cursor, turned = (event.x, event.y), False
            continue
        if kind == "wait" and index + 1 < len(events):
            continue  # os tempos são absolutos: só a espera final conta
        if kind == "relative":
            cursor, turned = None, True
        elif kind == "button":
            place = (event.x, event.y)
            if event.pressed and not held and not turned and not event.locked:
                start = len(result)
                while start and result[start - 1].kind == "move":
                    start -= 1
                before = result[start - 1] if start else None
                if before is None or before.kind != "relative":
                    ready = max(event.t - frame, clicked_at + frame, before.t if before else 0)
                    arrived = result[-1].t if cursor == place else event.t - _HOVER_SECONDS * speed
                    if start == len(result) and cursor == place:
                        arrived = ready  # já estava parado lá
                    if ready < arrived:
                        while len(result) > start and result[-1].t >= ready:
                            result.pop()
                        result.append(Event(ready, "move", x=event.x, y=event.y))
            (held.add if event.pressed else held.discard)(event.button)
            clicked_at = event.t
            if not turned and not event.locked:
                cursor = place
        result.append(event)
    return result


def _pairs(events: list[Event]) -> dict[int, int | None]:
    """De cada aperto, o índice da soltura dele. A repetição automática da tecla não entra."""
    pairs: dict[int, int | None] = {}
    held: dict[tuple[str, str], int] = {}
    for index, event in enumerate(events):
        if event.kind in ("key", "button"):
            control = event.kind, event.key or event.button
            if not event.pressed and control in held:
                pairs[held.pop(control)] = index
            elif event.pressed and control not in held:
                held[control] = index
                pairs[index] = None
    return pairs


class Player:
    def __init__(self, output, on_progress=None, on_finish=None, ready=None):
        self._output = output
        self._on_progress = on_progress
        self._on_finish = on_finish
        self._ready = ready
        self._nudge = getattr(output, "nudge", lambda event: None)
        self._lock = Lock()
        self._thread: Thread | None = None
        self._cancel = Signal()
        self._stop_pending = lambda: False
        self.position = (0, 1)  # passo da sequência e repetição dele
        self._changed: dict[tuple[str, str], float] = {}  # quando cada tecla ou botão mudou
        self._keep = None
        self._kept: dict[tuple[str, str], Event] = {}  # o que o macro apertou e a pessoa continua
        self._prepared: dict[tuple[int, float], tuple[list[Event], dict[int, int | None]]] = {}

    @property
    def active(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def play(self, events, playback: Playback, start_profile: Profile | None = None,
             steps: Sequence[tuple[Profile, int]] = (), keep=None) -> None:
        """`steps` são os perfis de uma sequência e quantas vezes tocar cada um, no lugar de `events`.

        Com `keep`, a pessoa assume quando o macro acaba: o que ela segura, segundo `keep`, não é solto.
        """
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
                    self._keep = keep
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

    @property
    def released(self) -> dict[tuple[str, str], float]:
        """Quando o macro soltou pela última vez cada tecla ou botão que usou e não deixou apertado."""
        return {control: at for control, at in self._changed.items() if control not in self._kept}

    def let_go(self, holding) -> None:
        """Solta o que o macro deixou apertado para a pessoa continuar, se ela já não segura."""
        while self._kept:
            control, event = self._kept.popitem()
            if not holding(control):
                self._output.send(replace(event, pressed=False), relative=True)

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
                time.sleep(min(delay, 0.005))
            delay = deadline - time.perf_counter()
        return self._cancel.is_set()

    def _run(self, parts: list[tuple[tuple[Event, ...], float, int]], playback: Playback,
             intro: tuple[Event, ...], intro_speed: float) -> None:
        error = None
        self._changed.clear()
        self._kept.clear()
        self._prepared.clear()
        try:
            prioritize(True)
            boost_thread()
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
        started = time.perf_counter()
        while playback.mode != "count" or cycle <= playback.count:
            for index, (events, speed, count) in enumerate(parts):
                for repetition in range(1, count + 1):
                    if self._cancel.is_set() or time.perf_counter() >= deadline:
                        return
                    self.position = (index, repetition)
                    if self._on_progress is not None:
                        self._on_progress(cycle)
                    started = self._play_cycle(events, speed, started, deadline, self._keep)
                    self._wait_until(min(started, deadline))
            cycle += 1

    def _play_cycle(
        self, events: tuple[Event, ...], speed: float, started: float, deadline: float, keep=None
    ) -> float:
        """Toca uma vez e devolve a hora marcada para o ciclo seguinte."""
        source = id(events), speed
        if source not in self._prepared:
            began = time.perf_counter()
            prepared = _prepare(events, speed)
            self._prepared[source] = prepared, _pairs(prepared)
            started += time.perf_counter() - began
        events, pairs = self._prepared[source]
        paired = set(pairs.values())
        begun = schedule = started
        # Com algo apertado, o relógio é o de quando a primeira tecla de fato desceu: o giro e
        # as solturas acontecem no mesmo ponto do caminho que na gravação.
        clock = started
        held: dict[tuple[str, str], Event] = {}
        acted = acted_at = None  # última mudança de tecla ou botão: hora gravada e hora real
        cursor = None
        arrived_at = float("-inf")
        position = (0, 0)
        turned_at = None
        nudge = None  # clique que ainda precisa do movimento de 1 px, e quando
        releases: dict[tuple[str, str], tuple[float, int]] = {}  # a hora e o índice das solturas marcadas
        error = None

        def locked(event):
            """O jogo prendia o cursor neste clique? Reposicioná-lo giraria a câmera."""
            if event.locked is not None:
                return event.locked
            # Macros antigos não dizem. O cursor só fica livre após 0,05 s, no tempo gravado e no real.
            interval = event.t - turned_at if turned_at is not None else float("inf")
            return min(interval, interval / speed) < 0.05

        def send(event):
            nonlocal nudge
            if event.kind in ("button", "scroll") and locked(event):
                return self._output.send(event, relative=True)
            sent_at = self._output.send(event)
            if event.kind == "button":
                nudge = (time.perf_counter() if sent_at is None else sent_at) + _NUDGE_SECONDS, event
            return sent_at

        def finish_click(limit=float("inf")):
            nonlocal nudge
            if nudge is not None:
                (at, event), nudge = nudge, None
                self._wait_until(min(at, limit))
                self._nudge(event)

        def ready(due) -> bool:
            """Espera a hora; False se a reprodução acabou antes."""
            finish_click(min(due, deadline))
            return not self._wait_until(min(due, deadline)) and time.perf_counter() < deadline

        def schedule_release(control, end):
            # Segurar mais ou menos que o gravado faz o personagem parar em outro lugar.
            hold = max((events[end].t - held[control].t) / speed, _FRAME_SECONDS)
            releases[control] = self._changed[control] + hold, end

        def change(control, event):
            nonlocal acted, acted_at, clock, position
            if event.kind == "button":
                position = event.x, event.y
            if event.pressed:
                held[control] = event
            now = time.perf_counter()
            sent_at = send(event)
            self._changed[control] = acted_at = now if sent_at is None else sent_at
            acted = event.t
            if not event.pressed:
                # O toque alongado até um quadro não empurra a ação seguinte.
                acted_at -= max(0, _FRAME_SECONDS - (event.t - held[control].t) / speed)
                del held[control]  # só depois de a soltura dar certo
                if not held:
                    clock = schedule
            elif len(held) == 1:
                clock = max(schedule, acted_at - event.t / speed)

        def release(until) -> bool:
            """Solta o que vence até essa hora; False se a reprodução acabou antes."""
            while releases:
                control = min(releases, key=lambda control: releases[control][0])
                due, end = releases[control]
                if due > until:
                    break
                if not ready(due):
                    return False
                change(control, events[end])
                del releases[control]
            return True

        def attempt(action, *args, **options) -> bool:
            nonlocal error
            try:
                action(*args, **options)
            except Exception as exc:
                error = error or exc
                return False
            return True

        try:
            ahead = 0
            while ahead < len(events):
                index = ahead
                event = events[index]
                ahead += 1
                control, pressing = None, index in pairs
                if event.kind in ("key", "button"):
                    control = (event.kind, event.key if event.kind == "key" else event.button)
                    if index in paired:
                        if control in held and control not in releases:
                            schedule_release(control, index)
                        continue
                    if event.pressed and not pressing and control not in held:
                        continue  # repetição automática de uma tecla que já soltou
                # Cliques, teclas e o cursor livre esperam as solturas gravadas antes deles.
                waits = pressing or event.kind in ("move", "scroll")
                before = [due for (kind, _), (due, end) in releases.items() if end < index and (
                    waits or event.kind == "relative" and kind == "button" and not locked(events[end]))]
                if before and not release(max(before)):
                    break
                due = target = clock + event.t / speed
                if pressing:
                    due = max(due, self._changed.get(control, float("-inf")) + _FRAME_SECONDS)
                    if acted is not None:
                        due = max(due, acted_at + min((event.t - acted) / speed, _GAP_SECONDS))
                    if event.kind == "button" and cursor == (event.x, event.y) and not locked(event):
                        due = max(due, arrived_at + _HOVER_SECONDS)
                if not release(due) or not ready(due):
                    break
                now = time.perf_counter()
                if not held and now - target > _FRAME_SECONDS:
                    # Correr atrás espremeria as próximas ações: o resto do ciclo anda junto.
                    schedule += now - target
                    clock = schedule
                if event.kind == "wait":
                    continue
                # Muito atrás, só os pontos no meio de um trecho reto se perdem. Giro nunca é juntado.
                while (event.kind == "move" and ahead < len(events) and events[ahead].kind == "move"
                       and clock + events[ahead].t / speed <= now - _BEHIND_SECONDS
                       and (event.x - position[0]) * (events[ahead].x - event.x) >= 0
                       and (event.y - position[1]) * (events[ahead].y - event.y) >= 0):
                    event = events[ahead]
                    ahead += 1
                if event.kind in ("move", "relative"):
                    turned_at = event.t if event.kind == "relative" else None
                if event.kind in ("move", "scroll"):
                    position = (event.x, event.y)
                if pressing:
                    change(control, event)
                    # A tecla solta na hora mesmo com a fila esperando. O botão e o modificador
                    # valem para o que foi gravado antes da soltura deles, então seguem a fila.
                    if pairs[index] is not None and event.kind == "key" and event.key not in MODIFIER_KEYS:
                        schedule_release(control, pairs[index])
                    continue
                send(event)
                if event.kind == "relative":
                    cursor = None
                elif event.kind == "move" and cursor != position:
                    cursor, arrived_at = position, time.perf_counter()
            else:
                release(float("inf"))
        except Exception as exc:
            error = exc
        finally:
            for control, event in reversed(held.items()):
                if error is None and control in self._changed:  # não espera se parou ou se o tempo acabou
                    self._wait_until(min(self._changed[control] + _FRAME_SECONDS, deadline))
                if keep is not None:
                    if error is None and not self._cancel.is_set() and keep(control):
                        self._kept[control] = event
                        continue
                    if turned_at is not None:  # reposicionar o cursor giraria a câmera
                        event = replace(event, locked=True)
                event = replace(event, pressed=False)
                if event.kind == "button":
                    event = replace(event, x=position[0], y=position[1])
                # O movimento que leva o cursor ao lugar pode falhar; a soltura, não.
                if attempt(send, event) or event.kind == "button" and attempt(
                        self._output.send, event, relative=True):
                    self._changed[control] = time.perf_counter()
            attempt(finish_click)
        if error is not None:
            raise error
        # Um ciclo que acaba no prazo não empurra o seguinte.
        following = max(schedule + (events[-1].t if events else 0) / speed, begun + 0.01)
        now = time.perf_counter()
        return following if now - following <= _FRAME_SECONDS else now
