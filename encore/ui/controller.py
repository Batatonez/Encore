"""Estados do Encore: liga gravador, repetidor, atalhos e disco à janela."""

import gc
import math
import re
import time
from contextlib import suppress
from dataclasses import replace
from enum import Enum, auto
from pathlib import Path
from threading import Lock
from uuid import uuid4

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from encore.actions import played_from, played_until, with_section
from encore.inputs import prioritize
from encore.model import Event, Playback, Profile, Step

MAX_EVENTS = 1_000_000  # limite do formato, ver encore/model.py
_LISTEN_SECONDS = 3.0  # quanto antes da vez da pessoa o mouse dela passa a ser ouvido

GENERAL_HOTKEYS = {
    "stop_hotkey": "Parada de emergência",
    "record_hotkey": "Gravar",
    "play_hotkey": "Repetir",
}

_KEY_NAMES = {
    "tab": "Tab", "esc": "Esc",
    "ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "space": "Espaço", "enter": "Enter",
    "backspace": "Backspace", "delete": "Delete", "insert": "Insert", "home": "Home",
    "end": "End", "page_up": "Page Up", "page_down": "Page Down", "up": "Seta para cima",
    "down": "Seta para baixo", "left": "Seta para a esquerda", "right": "Seta para a direita",
    "print_screen": "Print Screen", "pause": "Pause", "caps_lock": "Caps Lock",
    "num_lock": "Num Lock", "scroll_lock": "Scroll Lock", "menu": "Menu",
    "vk:106": "Num *", "vk:107": "Num +", "vk:109": "Num -", "vk:110": "Num ,",
    "vk:111": "Num /", f"vk:{0xE00D}": "Num Enter",
    **{f"vk:{96 + n}": f"Num {n}" for n in range(10)},
}


class State(Enum):
    IDLE = auto()
    COUNTDOWN = auto()
    RECORDING = auto()
    PLAYING = auto()


def format_hotkey(combo: str) -> str:
    def name(key: str) -> str:
        if key in _KEY_NAMES:
            return _KEY_NAMES[key]
        if key.startswith("vk:"):
            return f"Tecla {key[3:]}"
        return key.upper() if len(key) <= 3 else key.replace("_", " ").capitalize()

    return " + ".join(name(key) for key in combo.split("+")) if combo else ""


def _covers(emergency: str, combo: str) -> bool:
    """A emergência dispara mesmo com modificadores a mais: F10 também toma Ctrl + F10."""
    *required, key = emergency.split("+")
    *mods, other = combo.split("+")
    return bool(key) and key == other and set(required) <= set(mods)


def _names(names: list[str]) -> str:
    rest = f" e mais {len(names) - 3}" if len(names) > 3 else ""
    return ", ".join(names[:3]) + rest


def duration(profile: Profile) -> float:
    return profile.events[-1].t if profile.events else 0.0


class Controller(QObject):
    changed = Signal()
    cycle_changed = Signal()
    notice = Signal(str, bool)  # texto, é erro
    about_to_play = Signal()  # o editor aplica o tempo que está sendo digitado
    your_turn = Signal()  # ao regravar um trecho, acabou a parte do macro
    emergency = Signal()  # a janela fecha a pergunta que estiver aberta
    ready_to_close = Signal()

    # Trazem para a thread da interface o que chega das threads do hub e do player.
    _hotkey_pressed = Signal(str)
    _hotkey_captured = Signal(str, str)
    _limit_reached = Signal()
    _cycle_started = Signal()
    _play_finished = Signal(object)

    def __init__(self, store, recorder, make_hub, make_player, confirm=None):
        super().__init__()
        self.store = store
        self.recorder = recorder
        self.confirm = confirm or (lambda title, text, action: False)
        self.state = State.IDLE
        self.count_left = 0
        self.cycle = 0
        self.starting_name = ""
        self.playing_steps: list[tuple[Profile, int]] = []
        self.capturing = ""
        self._cycle_queued = False
        self._asking = False
        self._target: Profile | None = None
        self._recording_undo: tuple[Profile, list[Event]] | None = None
        self._recording_since = 0.0
        self.playback = Playback()  # o que está tocando agora
        self.from_editor = False  # tocando de um ponto ou regravando um trecho
        # Trecho sendo regravado: início, fim, o macro inteiro e quem recebe o resultado.
        self._section: tuple[float, float, list[Event], object] | None = None
        self._turn_due = False  # falso assim que alguém cancela
        self._turn_at = 0.0
        self._down: dict[tuple[str, str], Event] = {}  # o que a pessoa segura enquanto espera
        self._handover = Lock()
        self._hub_ok = False
        # Emergências apertadas (só a thread do hub soma) e tratadas (só a da interface).
        self._stops_pressed = 0
        self._stops_handled = 0
        self._closing = False
        self._closed = False
        self._closing_since = 0.0
        self._unsaved: dict[str, Profile] = {}

        self.settings = store.load_settings()
        self.profiles: list[Profile] = store.list_profiles()
        self.current = next(
            (p for p in self.profiles if p.id == self.settings.last_profile),
            self.profiles[0] if self.profiles else None)

        self._countdown = QTimer(self, interval=1000)
        self._countdown.timeout.connect(self._tick)
        self._listen_later = QTimer(self, singleShot=True)
        self._listen_later.timeout.connect(self._listen)
        self._save_later = QTimer(self, interval=400, singleShot=True)
        self._save_later.timeout.connect(self.save_pending)
        self._close_check = QTimer(self, interval=50)
        self._close_check.timeout.connect(self._check_close)

        queued = Qt.ConnectionType.QueuedConnection
        self._hotkey_pressed.connect(self._on_hotkey, queued)
        self._hotkey_captured.connect(self._on_captured, queued)
        self._limit_reached.connect(self._on_limit, queued)
        self._cycle_started.connect(self._on_cycle, queued)
        self._play_finished.connect(self._on_finished, queued)

        self.hub = make_hub(self._hub_event, self._hub_hotkey)
        self.player = make_player(self._player_progress, self._player_finished)
        self.player._stop_pending = lambda: self._stop_pending

    # Início e fim

    def start(self) -> None:
        problems = self._fix_hotkeys()
        if self.store.settings_invalid:
            problems.append("As configurações eram inválidas. Os atalhos e as opções voltaram ao padrão")
        broken = [path.name for path in self.store.broken]
        if broken:
            count = "1 perfil não pôde ser lido" if len(broken) == 1 else (
                f"{len(broken)} perfis não puderam ser lidos")
            problems.append(f"{count}. Os arquivos continuam na pasta: {_names(broken)}")
        problems += self._start_hub()
        if problems:
            self.notice.emit("\n".join(problems), True)
        self.changed.emit()

    def _start_hub(self) -> list[str]:
        self._register_hotkeys()
        try:
            self.hub.start()
        except Exception as error:  # o pynput levanta tipos diferentes em cada sistema
            self._hub_ok = False
            return ["Não foi possível ouvir o mouse e o teclado, então os atalhos não funcionam. "
                    f"Feche e abra o Encore. Detalhe: {error}"]
        self._hub_ok = True
        return []

    def _fix_hotkeys(self) -> list[str]:
        """Desfaz conflitos que vieram do disco, onde a tela não pôde recusar."""
        settings = self.settings
        stop = settings.stop_hotkey
        general = [settings.record_hotkey, settings.play_hotkey]
        problems = []
        if (general[0] and general[0] == general[1]) or any(_covers(stop, key) for key in general):
            # F10 fica livre justamente quando a emergência ocupa F8 ou F9.
            general = ["f10" if _covers(stop, key) else key for key in ("f8", "f9")]
            settings.record_hotkey, settings.play_hotkey = general
            self._save_settings()
            problems.append("Os atalhos gerais estavam em conflito. Agora Gravar é "
                            f"{format_hotkey(general[0])} e Repetir é {format_hotkey(general[1])}")
        taken = set(general)
        cleared = []
        for profile in self.profiles:
            if profile.hotkey in taken or _covers(stop, profile.hotkey):
                if profile.hotkey:
                    profile.hotkey = ""
                    self._save_soon(profile)
                    cleared.append(profile.name)
            else:
                taken.add(profile.hotkey)
        if cleared:
            problems.append(f"Atalho em conflito removido de: {_names(cleared)}")
        return problems

    def close(self) -> bool:
        """Verdadeiro se já pode fechar. Se não, `ready_to_close` avisa quando puder."""
        if self._closed or self._closing:
            return self._closed
        self._closing = True
        self.stop_all()
        if not self.save_pending() and not self.confirm(
                "Fechar sem salvar?",
                "A última mudança não pôde ser salva em disco e será perdida.",
                "Fechar mesmo assim"):
            self._closing = False
            return False
        self.player.stop()
        if not self.player.active:
            self._finish_close()
        else:
            self._closing_since = time.monotonic()
            self._close_check.start()
        return self._closed

    def _check_close(self) -> None:
        if not self.player.active:
            self._finish_close()
            self.ready_to_close.emit()
        elif self._closing_since and time.monotonic() - self._closing_since > 2:
            self._closing_since = 0.0  # avisa uma vez só
            self.notice.emit("Soltando as teclas do macro antes de fechar", False)

    def _finish_close(self) -> None:
        self._close_check.stop()
        self.hub.stop()
        self.save_pending()
        self._recording_undo = None
        self._closed = True

    def shutdown(self) -> None:
        """Fim do processo sem passar pela janela: aqui só resta esperar."""
        if self._closed:
            return
        self._closing = True
        self.stop_all()
        self.player.stop()
        self.player.wait()
        self._finish_close()

    # Chamados nas threads do hub e do player: nada aqui pode demorar

    def _hub_event(self, event: Event) -> None:
        with self._handover:
            if self._turn_due and event.kind in ("key", "button"):
                control = event.kind, event.key or event.button
                if event.pressed:
                    self._down.setdefault(control, event)
                else:
                    self._down.pop(control, None)
            full = self.recorder.active and self.recorder.feed(event) == MAX_EVENTS
        if full:
            self._limit_reached.emit()

    def _hub_hotkey(self, combo: str, late: float = 0) -> None:
        if combo == self.settings.stop_hotkey:
            self._stops_pressed += 1
            self._turn_due = False
            self.player.stop()  # só sinaliza; não espera a interface
        if (self.recorder.active and self.recorder.cut is None  # vale a primeira parada
                and combo in (self.settings.stop_hotkey, self.settings.record_hotkey)):
            self.recorder.cut = time.perf_counter() - late, combo
        self._hotkey_pressed.emit(combo)

    def _player_progress(self, cycle: int) -> None:
        self.cycle = cycle
        if self._section is not None:
            self._turn_at = time.monotonic() + self._section[0]
        # Macro muito curto gera milhares de ciclos: um aviso por vez na fila basta.
        if not self._cycle_queued:
            self._cycle_queued = True
            self._cycle_started.emit()

    def _player_finished(self, error: Exception | None) -> None:
        if self._turn_due and error is None:
            # A gravação começa aqui, sem esperar a interface, com o que a pessoa já segura.
            with self._handover:
                self.recorder.start()
                down = list(self._down.items())
                for _, event in down:
                    self.recorder.feed(replace(event, t=0))
            # O macro pode ter soltado a mesma tecla: sem isto, o jogo a veria solta.
            with suppress(OSError):
                for control, event in down:
                    self.player.press(event)
                    if control not in self._down:  # a pessoa soltou bem agora
                        self.player.press(replace(event, pressed=False))
        self._play_finished.emit(error)

    # Atalhos

    @property
    def _stop_pending(self) -> bool:
        """A emergência foi apertada e a interface, ocupada, ainda não tratou."""
        return self._stops_pressed != self._stops_handled

    def _on_hotkey(self, combo: str) -> None:
        settings = self.settings
        if combo == settings.stop_hotkey:
            self._stops_handled += 1
            self.emergency.emit()
            self.stop_all()
            if self.capturing:  # a emergência passa por cima da captura
                self.hub.cancel_capture()
                self._on_captured(self.capturing, combo)
        elif self._closing:
            return
        elif combo == settings.record_hotkey:
            self.toggle_record()
        elif combo == settings.play_hotkey:
            self.toggle_play()
        else:
            profile = next((p for p in self.profiles if p.hotkey == combo), None)
            if profile is None:
                return
            if self.state is State.IDLE:
                self.select(profile.id)
                self.toggle_play()
            elif self.state is State.PLAYING and profile is self.current:
                self.toggle_play()
            else:
                self.notice.emit("Pare o que está em andamento antes de repetir outro perfil", False)

    def _register_hotkeys(self) -> None:
        combos = [self.settings.record_hotkey, self.settings.play_hotkey]
        combos += [p.hotkey for p in self.profiles]
        self.hub.set_hotkeys([combo for combo in combos if combo],
                             emergency=self.settings.stop_hotkey)

    def start_capture(self, target: str) -> None:
        """`target` é um campo de GENERAL_HOTKEYS ou "profile"."""
        if self.state is not State.IDLE:
            return
        self.capturing = target
        self.hub.capture_hotkey(lambda combo: self._hotkey_captured.emit(target, combo))
        self.changed.emit()

    def cancel_capture(self) -> None:
        if self.capturing:
            self.capturing = ""
            self.hub.cancel_capture()
            self.changed.emit()

    def _on_captured(self, target: str, combo: str) -> None:
        if target != self.capturing:
            return
        self.capturing = ""
        if combo != "esc":
            self.set_hotkey(target, combo)
        self.changed.emit()

    def set_hotkey(self, target: str, combo: str) -> bool:
        owner = self._hotkey_owner(target, combo) if combo else ""
        if owner:
            self.notice.emit(f"{format_hotkey(combo)} já está em uso: {owner}", True)
            return False
        if target == "profile":
            self.current.hotkey = combo
            self._save_soon(self.current)
        else:
            setattr(self.settings, target, combo)
            self._save_settings()
        self._register_hotkeys()
        self.changed.emit()
        return True

    def _hotkey_owner(self, target: str, combo: str) -> str:
        def clashes(other: str) -> bool:
            if target == "stop_hotkey":
                return _covers(combo, other)
            return combo == other

        if target != "stop_hotkey" and _covers(self.settings.stop_hotkey, combo):
            return GENERAL_HOTKEYS["stop_hotkey"]
        for field in ("record_hotkey", "play_hotkey"):
            if field != target and clashes(getattr(self.settings, field)):
                return GENERAL_HOTKEYS[field]
        for profile in self.profiles:
            if clashes(profile.hotkey) and not (target == "profile" and profile is self.current):
                return f"perfil {profile.name}"
        return ""

    # Gravar

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._recording_since

    @property
    def shown_name(self) -> str:
        profile = self._target or self.current
        return profile.name if profile else ""

    def _ask(self, title: str, text: str, action: str) -> bool:
        self._asking = True
        try:
            accepted = self.confirm(title, text, action)
        finally:
            self._asking = False
        return accepted and not self._stop_pending and not self._closing

    def toggle_record(self, by_click: bool = False) -> None:
        if self._closing:
            return
        if self._section is not None and self.state is State.RECORDING:
            self._end_section(keep=True, drop_last_click=by_click)
        elif self._section is not None and self.state is State.PLAYING:
            self._stop_player()
        elif self.state is State.RECORDING:
            self._finish_recording(drop_last_click=by_click)
        elif self.state is State.COUNTDOWN:
            self._cancel_countdown()
        elif self.state is State.PLAYING:
            self.notice.emit("Pare a repetição antes de gravar", False)
        elif not self._hub_ok:
            self.notice.emit("Sem acesso ao mouse e ao teclado. Feche e abra o Encore", True)
        elif not self._asking:
            profile = self.current
            if profile and profile.events and not self._ask(
                    "Gravar por cima?",
                    f"O macro atual de {profile.name} será substituído. "
                    "Você pode desfazer em Perfis até começar outra gravação ou fechar o Encore.",
                    "Gravar por cima"):
                return
            # A pergunta deixa os atalhos vivos: algo pode ter mudado enquanto isso.
            if self.state is not State.IDLE or self.current is not profile:
                return
            self.cancel_capture()
            self.save_pending()
            if self._stop_pending:
                return
            # Uma sequência não guarda macro: a gravação vai para um perfil novo.
            self._target = (profile if profile and profile.steps is None
                            else self._blank_profile("Macro"))
            self._count_down(self._begin_recording)

    def _count_down(self, then) -> None:
        self._then = then
        self.count_left = self.settings.countdown
        if self.count_left:
            self.state = State.COUNTDOWN
            self._countdown.start()
            self.changed.emit()
        else:
            then()

    def _tick(self) -> None:
        self.count_left -= 1
        if self.count_left > 0:
            self.changed.emit()
        else:
            self._countdown.stop()
            self._then()

    def _cancel_countdown(self) -> None:
        self._countdown.stop()
        self._target = self._section = None
        self.from_editor = False
        self.state = State.IDLE
        self.changed.emit()

    def _begin_recording(self) -> None:
        try:
            problem = self.hub.start_motion()
        except OSError as error:
            self._cancel_countdown()
            self.notice.emit(str(error), True)
            return
        self._recording_undo = None
        # Cada coleta completa percorreria tudo que já foi gravado e atrasaria o hook.
        gc.disable()
        # O resto pode ser do jogo: um atalho engolido sumiria do macro.
        self.hub.set_hotkeys([combo for combo in [self.settings.record_hotkey] if combo],
                             emergency=self.settings.stop_hotkey)
        self._recording_since = time.monotonic()
        self.recorder.start()
        self.state = State.RECORDING
        self.changed.emit()
        if problem:
            self.notice.emit(problem, True)

    def _on_limit(self) -> None:
        if self._section is not None and self.state is State.RECORDING:
            self._end_section(keep=True)
        elif self.state is State.RECORDING:
            target = self._target
            previous = target.events
            self._finish_recording(drop_last_click=False)
            saved = target.events is not previous and target.id not in self._unsaved
            message = "A gravação chegou ao tamanho máximo e parou."
            if saved:
                self.notice.emit(f"{message} O macro foi salvo", False)
            elif target.id in self._unsaved:
                self.notice.emit(f"{message} Não foi possível salvar o macro. "
                                 "Verifique o espaço em disco", True)
            else:
                self.notice.emit(message, False)

    def _stop_capture(self, drop_last_click: bool) -> tuple[list[Event], str]:
        try:
            problem = self.hub.stop_motion()
        except OSError as error:
            problem, self._hub_ok = str(error), False
        self._register_hotkeys()
        gc.enable()
        return self.recorder.stop(drop_last_click=drop_last_click)[:MAX_EVENTS], problem

    def _finish_recording(self, drop_last_click: bool) -> None:
        events, problem = self._stop_capture(drop_last_click)
        target, self._target = self._target, None
        self.state = State.IDLE
        if events:
            if target.events:
                self._recording_undo = (target, target.events)
            target.events = events
            sequence = self.current if self.current and self.current.steps is not None else None
            if target in self.profiles:
                self.select(target.id)
            else:
                self._add(target)
            if sequence:
                self.notice.emit(f"A gravação virou o perfil {target.name}. "
                                 f"{sequence.name} não mudou", False)
            self._save_soon(target)
            self.save_pending()
        else:
            kept = ". O macro anterior continua salvo" if target.events else ""
            self.notice.emit(f"Nada foi gravado{kept}", False)
        if problem:
            self.notice.emit(problem, True)
        self.changed.emit()

    @property
    def can_undo_recording(self) -> bool:
        return (self.state is State.IDLE and self._recording_undo is not None
                and self._recording_undo[0] is self.current)

    def undo_recording(self) -> None:
        if not self.can_undo_recording:
            return
        profile, events = self._recording_undo
        try:
            self.store.save_profile(replace(profile, events=events))
        except (OSError, ValueError):
            self.notice.emit("Não foi possível desfazer a gravação. Verifique o espaço em disco", True)
            return
        profile.events = events
        self._unsaved.pop(profile.id, None)
        self._recording_undo = None
        self.notice.emit("O macro anterior foi restaurado", False)
        self.changed.emit()

    # Tocar de um ponto e regravar um trecho

    def _can_start_from_editor(self) -> bool:
        profile = self.current
        if (self._closing or self._asking or self.state is not State.IDLE
                or profile is None or profile.steps is not None or not profile.events):
            return False
        if not self._hub_ok:
            self.notice.emit("Sem acesso ao mouse e ao teclado. Feche e abra o Encore", True)
            return False
        self.cancel_capture()
        self.save_pending()
        return not self._stop_pending

    def play_from(self, t: float) -> None:
        """Toca uma vez, do instante t até o fim, sem o "Ao iniciar"."""
        if self._can_start_from_editor():
            events = played_from(self.current.events, t)
            playback = Playback(self.current.playback.speed)
            self.from_editor = True
            self._count_down(lambda: self._play(events, playback))

    def record_section(self, start: float, end: float, done) -> None:
        """Toca até o início do trecho e grava dali. `done` recebe o macro novo e o novo fim do trecho."""
        if not self._can_start_from_editor():
            return
        found, intro = self._find_intro()
        if found:
            self._target = self.current
            self._section = start, end, self.current.events, done
            self.from_editor = True
            self._count_down(lambda: self._play_to_section(intro))

    def _play_to_section(self, intro: Profile | None) -> None:
        start, _, events, _ = self._section
        self._down.clear()
        self._turn_due = True
        # O resto pode ser da pessoa, já se preparando para a vez dela.
        self.hub.set_hotkeys([combo for combo in [self.settings.record_hotkey] if combo],
                             emergency=self.settings.stop_hotkey)
        # A 1x, para o jogo estar no mesmo ponto em que o trecho foi gravado.
        lead = start + (duration(intro) / intro.playback.speed if intro else 0)
        self._turn_at = time.monotonic() + lead
        if lead > _LISTEN_SECONDS:
            # Ouvir o mouse pesa na repetição: só no fim, a tempo de ver o que a pessoa já segura.
            self._listen_later.start(int(min((lead - _LISTEN_SECONDS) * 1000, 2**31 - 1)))
        else:
            self._listen()
        if self._stop_pending or not self._turn_due:
            self._end_section()
            return
        self._play(played_until(events, start), Playback(), intro)

    def _listen(self) -> None:
        try:
            problem = self.hub.start_motion()
        except OSError as error:
            problem = str(error)
            self._stop_player()
        if problem:
            self.notice.emit(problem, True)

    def _stop_player(self) -> None:
        self._turn_due = False
        self.player.stop()

    @property
    def turn_left(self) -> int | None:
        """Segundos até a vez da pessoa, enquanto o macro toca até o trecho."""
        if self._section is None or self.state is not State.PLAYING:
            return None
        return max(1, math.ceil(self._turn_at - time.monotonic()))

    @property
    def recording_section(self) -> bool:
        return self._section is not None and self.state is State.RECORDING

    def _begin_turn(self) -> None:
        if self._listen_later.isActive():  # a interface estava ocupada
            self._listen_later.stop()
            self._listen()
            if not self._turn_due:
                self._end_section()
                return
        prioritize(True)  # o player acabou de tirar a prioridade
        gc.disable()
        self._recording_since = time.monotonic()
        self.state = State.RECORDING
        self.changed.emit()
        self.your_turn.emit()

    def _end_section(self, keep: bool = False, drop_last_click: bool = False,
                     error: Exception | None = None) -> None:
        self._turn_due = False
        self._listen_later.stop()
        new, problem = self._stop_capture(drop_last_click)
        if self.state is State.RECORDING:
            prioritize(False)
        start, end, events, done = self._section
        target, self._target, self._section = self._target, None, None
        self.from_editor = False
        self.state = State.IDLE
        self.changed.emit()
        if error is not None:
            self.notice.emit(f"A regravação parou por causa de um erro: {error}. O macro não mudou", True)
        elif not keep:
            self.notice.emit("Regravação cancelada. O macro não mudou", False)
        elif not new:
            self.notice.emit("Nada foi gravado. O macro não mudou", False)
        elif (target is not self.current or target.events is not events
              or not any(profile is target for profile in self.profiles)):
            self.notice.emit("O perfil mudou durante a regravação, então ela foi descartada", True)
        else:
            done(with_section(events, start, end, new), start + new[-1].t)
            self.save_pending()
        if problem:
            self.notice.emit(problem, True)

    # Repetir

    def _find_intro(self) -> tuple[bool, Profile | None]:
        """O perfil de "Ao iniciar", se houver. Falso se ele foi escolhido e não pode tocar."""
        intro = next((p for p in self.macros if p.id == self.current.start_profile_id
                      and p is not self.current and p.events), None)
        if self.current.start_profile_id and intro is None:
            self.notice.emit("O perfil de “Ao iniciar” está indisponível ou vazio. "
                             "Grave esse perfil ou escolha outro em “Ao iniciar”, incluindo “Nada”.",
                             True)
            return False, None
        return True, intro

    def toggle_play(self) -> None:
        if self._closing:
            return
        if self.state is State.PLAYING:
            self._stop_player()
        elif self.state is State.COUNTDOWN and self._target is None:
            self._cancel_countdown()  # ia tocar de um ponto
        elif self.state is not State.IDLE:
            self.notice.emit("Pare a gravação antes de repetir", False)
        elif not self._hub_ok:
            self.notice.emit("Sem acesso ao mouse e ao teclado. Feche e abra o Encore", True)
        elif self.current is None:
            self.notice.emit("Grave um macro primeiro", False)
        elif self.current.steps == []:
            self.notice.emit("Esta sequência ainda não tem passos. Adicione um perfil", False)
        elif self.current.steps and not self.playable_steps(self.current):
            self.notice.emit("Nenhum perfil desta sequência tem macro. Grave um deles primeiro", False)
        elif self.current.steps is None and not self.current.events:
            self.notice.emit("Este perfil ainda não tem macro. Grave um primeiro", False)
        else:
            found, intro = self._find_intro()
            if not found:
                return
            self.cancel_capture()
            self.about_to_play.emit()
            self.save_pending()
            if self._stop_pending:
                return
            self._play(self.current.events, self.current.playback, intro,
                       self.playable_steps(self.current))

    def _play(self, events: list[Event], playback: Playback, intro: Profile | None = None,
              steps: list[tuple[Profile, int]] = ()) -> None:
        self.starting_name = intro.name if intro else ""
        self.cycle = 0 if intro else 1
        self.playback, self.playing_steps = playback, steps
        self.state = State.PLAYING
        try:
            self.player.play(events, playback, intro, steps)
        except Exception as error:
            self._on_finished(error)
            return
        self.changed.emit()

    def _on_cycle(self) -> None:
        self._cycle_queued = False
        self.cycle_changed.emit()

    def _on_finished(self, error: Exception | None) -> None:
        self.player.wait(1)  # on_finish roda um instante antes de a thread acabar
        if self._section is not None:
            if self._turn_due and error is None:
                self._begin_turn()
            else:
                self._end_section(error=error)
            return
        self.from_editor = False
        self.state = State.IDLE
        if error is not None:
            self.notice.emit(f"A repetição parou por causa de um erro: {error}", True)
        self.changed.emit()

    def stop_all(self) -> None:
        """Parada de emergência."""
        if self.state is State.COUNTDOWN:
            self._cancel_countdown()
        elif self.recording_section:
            self._end_section()
        elif self.state is State.RECORDING:
            self._finish_recording(drop_last_click=False)
        elif self.state is State.PLAYING:
            self._stop_player()

    # Perfis

    def _blank_profile(self, word: str) -> Profile:
        names = {p.name for p in self.profiles}
        number = 1
        while f"{word} {number}" in names:
            number += 1
        return Profile(f"{word} {number}", uuid4().hex)

    def _add(self, profile: Profile) -> None:
        self.profiles.append(profile)
        self._sort()
        self.select(profile.id)

    def _sort(self) -> None:
        self.profiles.sort(key=lambda p: p.name.casefold())

    def select(self, profile_id: str) -> None:
        if self.state is not State.IDLE:
            return
        self.cancel_capture()
        self.current = next((p for p in self.profiles if p.id == profile_id), None)
        last = self.current.id if self.current else ""
        if self.settings.last_profile != last:
            self.settings.last_profile = last
            self._save_settings()
        self.changed.emit()

    def new_profile(self) -> None:
        profile = self._blank_profile("Macro")
        self._add(profile)
        self._save_soon(profile)

    def new_sequence(self) -> None:
        profile = self._blank_profile("Sequência")
        profile.steps = []
        self._add(profile)
        self._save_soon(profile)

    @property
    def macros(self) -> list[Profile]:
        """Os perfis comuns, que podem entrar numa sequência ou em "Ao iniciar"."""
        return [p for p in self.profiles if p.steps is None]

    def playable_steps(self, sequence: Profile) -> list[tuple[Profile, int]]:
        """Os passos que tocam: ficam de fora os perfis vazios e os que não abriram."""
        macros = {p.id: p for p in self.macros if p.events}
        return [(macros[step.profile_id], step.count) for step in sequence.steps or []
                if step.profile_id in macros]

    def set_steps(self, sequence: Profile, steps: list[Step]) -> None:
        if self.state is not State.IDLE:
            return  # um atalho pode ter começado algo com o menu aberto
        sequence.steps = steps
        self._save_soon(sequence)
        self.changed.emit()

    def duplicate_profile(self) -> None:
        source = self.current
        name = f"{source.name[:52].rstrip()} (cópia)"
        profile = replace(source, name=name, id=uuid4().hex, hotkey="",
                          playback=replace(source.playback), events=list(source.events),
                          steps=None if source.steps is None else list(source.steps))
        self._add(profile)
        self._save_soon(profile)

    def rename_profile(self, name: str) -> None:
        name = name.strip()[:60].rstrip()
        if self.current and name and name != self.current.name:
            self.current.name = name
            self._sort()
            self._save_soon(self.current)
        self.changed.emit()

    def delete_profile(self) -> None:
        profile = self.current
        if profile.steps is None:
            title = "Excluir perfil?"
            text = f"{profile.name} e o macro dele serão apagados. Não dá para desfazer."
            users = [p.name for p in self.profiles
                     if any(step.profile_id == profile.id for step in p.steps or [])]
            if users:
                text += f"\n\nEle também sai de: {_names(users)}."
        else:
            title = "Excluir sequência?"
            text = f"{profile.name} será apagada. Os perfis dela continuam. Não dá para desfazer."
        if not self._ask(title, text, "Excluir"):
            return
        if self.state is not State.IDLE or profile is not self.current:
            self.notice.emit("O perfil não foi excluído porque estava em uso", False)
            return
        try:
            self.store.delete_profile(profile.id, self.profiles)
        except (OSError, ValueError):
            self.notice.emit("Não foi possível concluir a exclusão. Verifique o espaço em disco "
                             "e a permissão da pasta", True)
            self.changed.emit()
            return
        self._unsaved.pop(profile.id, None)
        if self._recording_undo and self._recording_undo[0] is profile:
            self._recording_undo = None
        index = self.profiles.index(profile)
        self.profiles.remove(profile)
        near = self.profiles[min(index, len(self.profiles) - 1)].id if self.profiles else ""
        self.select(near)
        self._register_hotkeys()

    def import_profile(self, path: Path) -> None:
        if self.state is not State.IDLE:
            self.notice.emit("Pare o que está em andamento antes de importar", False)
            return
        self.cancel_capture()
        # Ler um arquivo grande prende o Python. Sem captura durante a leitura, um atalho
        # apertado nesse meio não fica na fila para disparar depois.
        listening = self._hub_ok
        if listening:
            self.hub.stop()
        error = True
        try:
            profile = self.store.import_profile(path)
        except ValueError as problem:
            messages = [f"Não foi possível importar: {problem}"]
        except OSError:
            messages = ["Não foi possível salvar o perfil importado. Verifique o espaço em disco"]
        else:
            error = False
            self._add(profile)
            messages = [f"{profile.name} foi importado"]
        if listening:
            problems = self._start_hub()
            messages += problems
            error = error or bool(problems)
        self.notice.emit("\n".join(messages), error)

    def export_profile(self, profile: Profile, path: Path) -> None:
        try:
            self.store.export_profile(profile, path)
        except (OSError, ValueError):
            self.notice.emit("Não foi possível exportar. Verifique a pasta escolhida", True)
        else:
            self.notice.emit(f"{profile.name} foi exportado", False)

    def export_filename(self) -> str:
        return re.sub(r'[<>:"/\\|?*]', "_", self.current.name) + ".json"

    def set_start_profile(self, profile_id: str) -> None:
        if self.state is not State.IDLE or self.current is None:
            return
        if profile_id and not any(p.id == profile_id and p is not self.current for p in self.macros):
            return
        self.current.start_profile_id = profile_id
        self._save_soon(self.current)
        self.changed.emit()

    def set_events(self, profile: Profile, events: list[Event]) -> None:
        profile.events = events
        self._save_soon(profile)
        self.changed.emit()

    def set_playback(self, **values) -> None:
        playback: Playback = self.current.playback
        self.current.playback = replace(playback, **values)
        self._save_soon(self.current)
        self.changed.emit()

    # Salvar

    def set_setting(self, field: str, value) -> None:
        setattr(self.settings, field, value)
        self._save_settings()
        self.changed.emit()

    def _save_settings(self) -> None:
        try:
            self.store.save_settings(self.settings)
        except OSError:
            self.notice.emit("Não foi possível salvar as configurações. Verifique o espaço em disco", True)

    def _save_soon(self, profile: Profile) -> None:
        # Espera um pouco: segurar o botão de um ajuste não regrava o macro a cada passo.
        self._unsaved[profile.id] = profile
        self._save_later.start()

    def save_pending(self) -> bool:
        self._save_later.stop()
        for profile in list(self._unsaved.values()):
            try:
                self.store.save_profile(profile)
                del self._unsaved[profile.id]
            except (OSError, ValueError):
                self.notice.emit(
                    f"Não foi possível salvar {profile.name}. Verifique o espaço em disco", True)
        return not self._unsaved
