"""Persistência local dos perfis e das configurações."""

import json
import os
import re
import tempfile
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from .model import Profile, Settings, profile_from_dict, settings_from_dict, to_dict

_EVENTS_PER_BLOCK = 4096
_MAX_IMPORT_BYTES = 200 * 1024 * 1024


def _write_json(path: Path, data: dict, events=None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    )
    temporary = Path(file.name)
    try:
        with file:
            header = json.dumps(data, ensure_ascii=False, allow_nan=False)
            if events is None:
                file.write(header)
            else:
                file.write(header[:-1] + ', "events": [')
                for offset in range(0, len(events), _EVENTS_PER_BLOCK):
                    block = [to_dict(event) for event in events[offset:offset + _EVENTS_PER_BLOCK]]
                    encoded = json.dumps(block, ensure_ascii=False, allow_nan=False)
                    if offset:
                        file.write(", ")
                    file.write(encoded[1:-1])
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
        _write_json(self._profile_path(p.id), data, p.events)

    def delete_profile(self, id: str) -> None:
        path = self._profile_path(id)
        for profile in self.list_profiles():
            if forget_profile(profile, id):
                self.save_profile(profile)
        path.unlink(missing_ok=True)

    def load_settings(self) -> Settings:
        path = self.folder / "settings.json"
        try:
            raw = path.read_bytes()
        except OSError:
            return Settings()
        try:
            return settings_from_dict(json.loads(raw.decode("utf-8")))
        except (ValueError, RecursionError):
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
        _write_json(path, data, p.events)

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
