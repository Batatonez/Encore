"""Persistência local dos perfis e das configurações."""

import json
import os
import re
import tempfile
from pathlib import Path
from uuid import uuid4

from .model import Profile, Settings, profile_from_dict, settings_from_dict, to_dict

_MAX_IMPORT_BYTES = 200 * 1024 * 1024


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False
    )
    temporary = Path(file.name)
    try:
        with file:
            json.dump(data, file, ensure_ascii=False, allow_nan=False)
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
        _write_json(self._profile_path(p.id), to_dict(p))

    def delete_profile(self, id: str) -> None:
        self._profile_path(id).unlink(missing_ok=True)

    def load_settings(self) -> Settings:
        try:
            data = json.loads((self.folder / "settings.json").read_text(encoding="utf-8"))
            return settings_from_dict(data)
        except (OSError, ValueError, RecursionError):
            return Settings()

    def save_settings(self, s: Settings) -> None:
        _write_json(self.folder / "settings.json", to_dict(s))

    def export_profile(self, p: Profile, path: Path) -> None:
        _write_json(path, to_dict(p))

    def import_profile(self, path: Path) -> Profile:
        try:
            with path.open("rb") as file:
                size = os.fstat(file.fileno()).st_size
                data = file.read(_MAX_IMPORT_BYTES + 1) if size <= _MAX_IMPORT_BYTES else b""
        except (OSError, ValueError) as error:
            raise ValueError("Não foi possível ler o arquivo de perfil") from error
        if max(size, len(data)) > _MAX_IMPORT_BYTES:
            raise ValueError("Arquivo de perfil maior que 200 MB")
        profile = _read_profile(data)
        profile.id = uuid4().hex
        profile.hotkey = ""
        self.save_profile(profile)
        return profile
