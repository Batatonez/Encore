"""Tipos e validação dos dados de perfis Encore."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
import re
from typing import Any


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


@dataclass
class Playback:
    speed: float = 1.0
    mode: str = "count"
    count: int = 1
    seconds: float = 60.0


@dataclass
class Profile:
    name: str
    id: str
    hotkey: str = ""
    playback: Playback = field(default_factory=Playback)
    events: list[Event] = field(default_factory=list)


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
    if (not parts[-1] or len(parts) != len(mods) + 1 or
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
    if set(d) != expected:
        _fail("Evento inválido")
    t = _number(d["t"], "Tempo")
    kind = _text(d["kind"], "Tipo de evento")
    x, y, dx, dy = (_int(d[k], k) for k in ("x", "y", "dx", "dy"))
    button, key = _text(d["button"], "Botão"), _text(d["key"], "Tecla")
    if type(d["pressed"]) is not bool:
        _fail("Estado de tecla inválido")
    if t < 0 or kind not in ("move", "button", "scroll", "key"):
        _fail("Evento inválido")
    if button not in ("", "left", "right", "middle", "x1", "x2"):
        _fail("Botão inválido")
    if kind == "button" and button == "" or kind == "key" and not key:
        _fail("Evento incompleto")
    return Event(t, kind, x, y, button, d["pressed"], dx, dy, key)


def to_dict(obj: Event | Playback | Profile | Settings) -> dict:
    if isinstance(obj, Event):
        return asdict(obj)
    if isinstance(obj, Playback):
        return asdict(obj)
    if isinstance(obj, Settings):
        return asdict(obj)
    if isinstance(obj, Profile):
        return {"format": "encore-profile", "version": 1, "name": obj.name.strip(),
                "id": obj.id, "hotkey": obj.hotkey,
                "playback": to_dict(obj.playback),
                "events": [to_dict(e) for e in obj.events]}
    _fail("Tipo de dado inválido")


def profile_from_dict(value: Any) -> Profile:
    d = _mapping(value)
    if d.get("format") != "encore-profile" or type(d.get("version")) is not int or d["version"] != 1:
        _fail("Formato de perfil inválido")
    if set(d) != {"format", "version", "name", "id", "hotkey", "playback", "events"}:
        _fail("Perfil inválido")
    name = _text(d["name"], "Nome").strip()
    ident = _text(d["id"], "Identificador")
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
    return Profile(name, ident, hotkey, _playback(d["playback"]), events)


def settings_from_dict(value: Any) -> Settings:
    d = _mapping(value)
    expected = {"record_hotkey", "play_hotkey", "stop_hotkey", "countdown", "always_on_top", "last_profile"}
    if set(d) != expected:
        _fail("Configurações inválidas")
    countdown = _int(d["countdown"], "Contagem")
    if not 0 <= countdown <= 10:
        _fail("Contagem fora do limite")
    if type(d["always_on_top"]) is not bool:
        _fail("Opção inválida")
    last = _text(d["last_profile"], "Perfil recente")
    return Settings(_hotkey(d["record_hotkey"], "Atalho"), _hotkey(d["play_hotkey"], "Atalho"),
                    _hotkey(d["stop_hotkey"], "Atalho"), countdown, d["always_on_top"], last)
