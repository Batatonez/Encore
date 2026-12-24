"""Tipos e validação dos dados de perfis Encore."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
import re
from typing import Any


MODIFIER_KEYS = {
    name: modifier
    for modifier in ("ctrl", "alt", "shift", "cmd")
    for name in (modifier, f"{modifier}_l", f"{modifier}_r")
}
MODIFIER_KEYS["alt_gr"] = "alt"
_KEY_NAMES = MODIFIER_KEYS.keys() | {
    "backspace", "caps_lock", "delete", "down", "end", "enter", "esc", "home",
    "left", "page_down", "page_up", "right", "space", "tab", "up", "insert",
    "menu", "num_lock", "pause", "print_screen", "scroll_lock", "media_play_pause",
    "media_stop", "media_volume_mute", "media_volume_down", "media_volume_up",
    "media_previous", "media_next", *(f"f{i}" for i in range(1, 25)),
}

MAX_STEP_COUNT = 9_999


@dataclass(frozen=True)
class Event:
    t: float
    kind: str
    x: int = 0
    y: int = 0
    button: str = ""
    pressed: bool = False
    dx: int = 0
    dy: int = 0
    key: str = ""
    locked: bool | None = None  # no clique e na rolagem: o jogo prendia o cursor? None se não se sabe


@dataclass
class Playback:
    speed: float = 1.0
    mode: str = "count"
    count: int = 1
    seconds: float = 60.0


@dataclass(frozen=True)
class Step:
    profile_id: str
    count: int = 1


@dataclass
class Profile:
    name: str
    id: str
    hotkey: str = ""
    playback: Playback = field(default_factory=Playback)
    events: list[Event] = field(default_factory=list)
    start_profile_id: str = ""
    steps: list[Step] | None = None  # só a sequência tem: outros perfis no lugar do macro


@dataclass
class Settings:
    record_hotkey: str = "f8"
    play_hotkey: str = "f9"
    stop_hotkey: str = "f10"
    countdown: int = 3
    always_on_top: bool = True
    last_profile: str = ""


def _fail(message: str) -> None:
    raise ValueError(message)


def _mapping(value: Any) -> dict:
    if type(value) is not dict:
        _fail("Formato inválido")
    return value


def _int(value: Any, label: str) -> int:
    if type(value) is not int:
        _fail(f"{label} inválido")
    return value


def _number(value: Any, label: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        _fail(f"{label} inválido")
    return float(value)


def _text(value: Any, label: str) -> str:
    if type(value) is not str:
        _fail(f"{label} inválido")
    return value


def _hotkey(value: Any, label: str) -> str:
    value = _text(value, label)
    if value == "":
        return value
    parts = value.split("+")
    mods = [part for part in parts[:-1] if part in ("ctrl", "alt", "shift")]
    key = parts[-1]
    vk = key[3:] if key.startswith("vk:") else ""
    valid_key = (key in _KEY_NAMES - MODIFIER_KEYS.keys()
                 or (len(key) == 1 and key.isprintable() and ord(key) <= 255 and key == key.lower())
                 or (re.fullmatch(r"[1-9][0-9]{0,2}|57357", vk)
                     and (int(vk) <= 254 or vk == "57357")))
    if (not valid_key or len(parts) != len(mods) + 1 or
            mods != [m for m in ("ctrl", "alt", "shift") if m in mods] or
            len(set(mods)) != len(mods) or any(not p for p in parts)):
        _fail(f"{label} inválido")
    return value


def _playback(value: Any) -> Playback:
    d = _mapping(value)
    if set(d) != {"speed", "mode", "count", "seconds"}:
        _fail("Repetição inválida")
    speed = _number(d["speed"], "Velocidade")
    count = _int(d["count"], "Repetições")
    seconds = _number(d["seconds"], "Duração")
    mode = _text(d["mode"], "Modo")
    if not 0.5 <= speed <= 10:
        _fail("Velocidade fora do limite")
    if mode not in ("count", "time", "forever"):
        _fail("Modo inválido")
    if not 1 <= count <= 999999:
        _fail("Repetições fora do limite")
    if not 0 < seconds <= 604800:
        _fail("Duração fora do limite")
    return Playback(speed, mode, count, seconds)


def _event(value: Any) -> Event:
    d = _mapping(value)
    expected = {"t", "kind", "x", "y", "button", "pressed", "dx", "dy", "key"}
    if d.keys() - {"locked"} != expected:
        _fail("Evento inválido")
    t = _number(d["t"], "Tempo")
    kind = _text(d["kind"], "Tipo de evento")
    x, y, dx, dy = (_int(d[k], k) for k in ("x", "y", "dx", "dy"))
    button, key = _text(d["button"], "Botão"), _text(d["key"], "Tecla")
    if type(d["pressed"]) is not bool:
        _fail("Estado de tecla inválido")
    if type(d.get("locked")) not in (bool, type(None)):
        _fail("Estado do cursor inválido")
    if t < 0 or kind not in ("move", "button", "relative", "scroll", "key", "wait"):
        _fail("Evento inválido")
    if not (-2**31 <= x < 2**31 and -2**31 <= y < 2**31):
        _fail("Posição fora do limite")
    if kind == "relative":
        if not (-2**31 <= dx < 2**31 and -2**31 <= dy < 2**31):
            _fail("Movimento fora do limite")
    elif not (-1000 <= dx <= 1000 and -1000 <= dy <= 1000):
        _fail("Rolagem fora do limite")
    if key and key not in _KEY_NAMES:
        if not re.fullmatch(r"vk:(?:[0-9]{1,3}|57357)", key) or not (
            1 <= int(key[3:]) <= 254 or key == "vk:57357"
        ):
            _fail("Tecla inválida")
    if button not in ("", "left", "right", "middle", "x1", "x2"):
        _fail("Botão inválido")
    if kind == "button" and button == "" or kind == "key" and not key:
        _fail("Evento incompleto")
    return Event(t, kind, x, y, button, d["pressed"], dx, dy, key, d.get("locked"))


def _step(value: Any) -> Step:
    d = _mapping(value)
    if set(d) != {"profile_id", "count"}:
        _fail("Passo inválido")
    ident = _text(d["profile_id"], "Perfil do passo")
    count = _int(d["count"], "Repetições do passo")
    if re.fullmatch(r"[0-9a-fA-F]{32}", ident) is None:
        _fail("Perfil do passo inválido")
    if not 1 <= count <= MAX_STEP_COUNT:
        _fail("Repetições do passo fora do limite")
    return Step(ident, count)


def to_dict(obj: Event | Playback | Profile | Settings) -> dict:
    if isinstance(obj, Event):
        data = {"t": obj.t, "kind": obj.kind, "x": obj.x, "y": obj.y,
                "button": obj.button, "pressed": obj.pressed, "dx": obj.dx,
                "dy": obj.dy, "key": obj.key}
        if obj.locked is not None:
            data["locked"] = obj.locked
        return data
    if isinstance(obj, Playback):
        return asdict(obj)
    if isinstance(obj, Settings):
        return asdict(obj)
    if isinstance(obj, Profile):
        data = {"format": "encore-profile", "version": 1, "name": obj.name.strip(),
                "id": obj.id, "hotkey": obj.hotkey, "start_profile_id": obj.start_profile_id,
                "playback": to_dict(obj.playback),
                "events": [to_dict(e) for e in obj.events]}
        if obj.steps is not None:  # sem isto no perfil comum, versões anteriores ainda o abrem
            data["steps"] = [asdict(step) for step in obj.steps]
        return data
    _fail("Tipo de dado inválido")


def profile_from_dict(value: Any) -> Profile:
    d = _mapping(value)
    if d.get("format") != "encore-profile" or type(d.get("version")) is not int or d["version"] != 1:
        _fail("Formato de perfil inválido")
    if d.keys() - {"start_profile_id", "steps"} != {"format", "version", "name", "id", "hotkey", "playback", "events"}:
        _fail("Perfil inválido")
    name = _text(d["name"], "Nome").strip()
    ident = _text(d["id"], "Identificador")
    start_id = _text(d.get("start_profile_id", ""), "Perfil de início")
    if start_id and (start_id == ident or re.fullmatch(r"[0-9a-fA-F]{32}", start_id) is None):
        _fail("Perfil de início inválido")
    hotkey = _hotkey(d["hotkey"], "Atalho")
    evs = d["events"]
    if not 1 <= len(name) <= 60:
        _fail("Nome deve ter de 1 a 60 caracteres")
    if re.fullmatch(r"[0-9a-fA-F]{32}", ident) is None:
        _fail("Identificador inválido")
    if type(evs) is not list or len(evs) > 1_000_000:
        _fail("Lista de eventos inválida")
    events = [_event(e) for e in evs]
    if any(events[i].t < events[i - 1].t for i in range(1, len(events))):
        _fail("Tempos fora de ordem")
    steps = None
    if "steps" in d:
        if type(d["steps"]) is not list or events:
            _fail("Lista de passos inválida")
        steps = [_step(step) for step in d["steps"]]
    return Profile(name, ident, hotkey, _playback(d["playback"]), events, start_id, steps)


def settings_from_dict(value: Any) -> Settings:
    data = _mapping(value)
    defaults = to_dict(Settings())
    d = {key: data.get(key, default) for key, default in defaults.items()}
    countdown = _int(d["countdown"], "Contagem")
    if not 0 <= countdown <= 10:
        _fail("Contagem fora do limite")
    if type(d["always_on_top"]) is not bool:
        _fail("Opção inválida")
    last = _text(d["last_profile"], "Perfil recente")
    stop = _hotkey(d["stop_hotkey"], "Atalho") or defaults["stop_hotkey"]
    return Settings(_hotkey(d["record_hotkey"], "Atalho"), _hotkey(d["play_hotkey"], "Atalho"),
                    stop, countdown, d["always_on_top"], last)
