"""Persistência local dos perfis e das configurações."""

import json
import os
import re
import tempfile
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from .model import Event, Profile, Settings, profile_from_dict, settings_from_dict, to_dict

_EVENTS_PER_BLOCK = 4096
_MAX_IMPORT_BYTES = 200 * 1024 * 1024


def _encode_events(events):
    return [
        json.dumps([to_dict(event) for event in events[offset:offset + _EVENTS_PER_BLOCK]],
                   ensure_ascii=False, allow_nan=False)[1:-1]
        for offset in range(0, len(events), _EVENTS_PER_BLOCK)
    ]


def _write_json(path: Path, data: dict, event_blocks=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    )
    temporary = Path(file.name)
    try:
        with file:
            header = json.dumps(data, ensure_ascii=False, allow_nan=False)
            if event_blocks is None:
                file.write(header)
            else:
                file.write(header[:-1] + ', "events": [')
                for index, block in enumerate(event_blocks):
                    if index:
                        file.write(", ")
                    file.write(block)
                file.write("]}")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_profile(data: bytes) -> Profile:
    try:
        decoded = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise ValueError("JSON do perfil inválido") from error
    try:
        return profile_from_dict(decoded)
    except OverflowError as error:
        raise ValueError("Número do perfil fora do limite") from error


def forget_profile(profile: Profile, id: str) -> bool:
    """Tira de `profile` o que aponta para o perfil `id`. Verdadeiro se algo mudou."""
    before = (profile.start_profile_id, profile.steps)
    if profile.start_profile_id == id:
        profile.start_profile_id = ""
    if profile.steps is not None:
        profile.steps = [step for step in profile.steps if step.profile_id != id]
    return before != (profile.start_profile_id, profile.steps)


class Store:
    def __init__(self, folder: Path | None = None):
        if folder is None:
            folder = (Path(os.environ["APPDATA"]) / "Encore" if os.name == "nt"
                      else Path.home() / ".config" / "encore")
        self.folder = folder
        self.profiles = folder / "profiles"
        self.broken: list[Path] = []
        self.settings_invalid = False
        self._encoded_events: tuple[str, list[Event], list[str]] | None = None

    def _profile_path(self, id: str) -> Path:
        if type(id) is not str or re.fullmatch(r"[0-9a-fA-F]{32}", id) is None:
            raise ValueError("Identificador inválido")
        return self.profiles / f"{id}.json"

    def list_profiles(self) -> list[Profile]:
        self.broken.clear()
        profiles = []
        for path in sorted(self.profiles.glob("*.json")):
            try:
                profile = _read_profile(path.read_bytes())
                if self._profile_path(profile.id).name != path.name:
                    raise ValueError("Identificador do arquivo inválido")
                profiles.append(profile)
            except (OSError, ValueError):
                self.broken.append(path)
        return sorted(profiles, key=lambda profile: profile.name.casefold())

    def save_profile(self, p: Profile) -> None:
        data = to_dict(replace(p, events=[]))
        del data["events"]
        path = self._profile_path(p.id)
        cached = self._encoded_events
        if cached is None or cached[0] != p.id or cached[1] != p.events:
            cached = (p.id, list(p.events), _encode_events(p.events))
        _write_json(path, data, cached[2])
        self._encoded_events = cached

    def delete_profile(self, id: str, profiles) -> None:
        path = self._profile_path(id)
        for profile in profiles:
            if profile.id == id:
                continue
            updated = replace(profile)
            if forget_profile(updated, id):
                self.save_profile(updated)
                # Cada referência confirmada no disco também muda na memória.
                profile.start_profile_id = updated.start_profile_id
                profile.steps = updated.steps
        path.unlink(missing_ok=True)
        if self._encoded_events is not None and self._encoded_events[0] == id:
            self._encoded_events = None

    def load_settings(self) -> Settings:
        self.settings_invalid = False
        path = self.folder / "settings.json"
        try:
            raw = path.read_bytes()
        except OSError:
            return Settings()
        try:
            return settings_from_dict(json.loads(raw.decode("utf-8")))
        except (ValueError, RecursionError):
            self.settings_invalid = True
            try:
                path.with_suffix(".json.bak").write_bytes(raw)
            except OSError:
                pass
            return Settings()

    def save_settings(self, s: Settings) -> None:
        _write_json(self.folder / "settings.json", to_dict(s))

    def export_profile(self, p: Profile, path: Path) -> None:
        data = to_dict(replace(p, events=[]))
        del data["events"]
        del data["start_profile_id"]
        _write_json(path, data, _encode_events(p.events))

    def import_profile(self, path: Path) -> Profile:
        try:
            with path.open("rb") as file:
                size = os.fstat(file.fileno()).st_size
                data = file.read(_MAX_IMPORT_BYTES + 1) if size <= _MAX_IMPORT_BYTES else b""
        except (OSError, ValueError) as error:
            raise ValueError("Não foi possível ler o arquivo de perfil") from error
        if max(size, len(data)) > _MAX_IMPORT_BYTES:
            raise ValueError("Arquivo de perfil maior que 200 MB")
        if data.count(b"{") > 1_000_010 or data.count(b"[") > 100:
            raise ValueError("Estrutura do perfil excede o limite")
        profile = _read_profile(data)
        if profile.steps is not None:
            raise ValueError("uma sequência depende de outros perfis e não pode ser importada")
        profile.id = uuid4().hex
        profile.hotkey = ""
        profile.start_profile_id = ""
        self.save_profile(profile)
        return profile
