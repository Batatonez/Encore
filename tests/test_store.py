import json
import os
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from encore.model import Event, Profile, Settings, Step, profile_from_dict, to_dict
from encore.store import Store


def test_default_folder(monkeypatch, tmp_path):
    if os.name == "nt":
        monkeypatch.setenv("APPDATA", str(tmp_path))
        expected = tmp_path / "Encore"
    else:
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        expected = tmp_path / ".config" / "encore"
    assert Store().folder == expected


def test_profiles_sorted_and_corrupt_files_preserved(tmp_path):
    store = Store(tmp_path)
    zoo = Profile("Zoo", uuid4().hex, events=[Event(0, "move", x=-10)])
    acao = Profile("ação", uuid4().hex, start_profile_id=zoo.id)
    for profile in (zoo, acao):
        store.save_profile(profile)

    bad = tmp_path / "profiles" / f"{uuid4().hex}.json"
    bad.write_bytes(b"{")
    assert store.list_profiles() == [acao, zoo]
    assert store.broken == [bad]
    assert bad.read_bytes() == b"{"

    store.delete_profile(zoo.id, [acao, zoo])
    store.delete_profile(zoo.id, [acao, zoo])
    assert acao.start_profile_id == ""
    assert store.list_profiles() == [acao]
    assert store.broken == [bad]


def test_delete_rejects_path_traversal(tmp_path):
    store = Store(tmp_path)
    (tmp_path / "profiles").mkdir()
    path = tmp_path / "settings.json"
    path.write_text("intacto", encoding="utf-8")
    for id in ("../settings", "..\\settings", str(path.with_suffix(""))):
        with pytest.raises(ValueError, match="Identificador inválido"):
            store.delete_profile(id, [])
    assert path.read_text(encoding="utf-8") == "intacto"


def test_settings_round_trip_and_fallback(tmp_path):
    store = Store(tmp_path)
    assert store.load_settings() == Settings()
    backup = tmp_path / "settings.json.bak"
    assert not backup.exists()
    saved = Settings(countdown=0, always_on_top=False)
    store.save_settings(saved)
    assert store.load_settings() == saved
    path = tmp_path / "settings.json"
    for content in (b"\xff", b'{"countdown": -1}', b"{"):
        path.write_bytes(content)
        assert store.load_settings() == Settings()
        assert backup.read_bytes() == content


def test_settings_fallback_when_backup_write_fails(tmp_path, monkeypatch):
    store = Store(tmp_path)
    (tmp_path / "settings.json").write_bytes(b"{")
    original_write_bytes = Path.write_bytes

    def reject_backup(path, data):
        if path.name == "settings.json.bak":
            raise OSError("Falha simulada")
        return original_write_bytes(path, data)

    monkeypatch.setattr(Path, "write_bytes", reject_backup)
    assert store.load_settings() == Settings()


def test_failed_atomic_replace_preserves_previous_version(tmp_path, monkeypatch):
    store = Store(tmp_path)
    original = Settings(countdown=2)
    store.save_settings(original)

    def reject_replace(source, destination):
        assert Path(source).parent == Path(destination).parent
        assert json.loads(Path(source).read_text(encoding="utf-8"))["countdown"] == 1
        raise OSError("Falha simulada")

    monkeypatch.setattr(os, "replace", reject_replace)
    with pytest.raises(OSError, match="Falha simulada"):
        store.save_settings(Settings(countdown=1))
    assert store.load_settings() == original
    assert list(tmp_path.iterdir()) == [tmp_path / "settings.json"]


def test_export_and_import_create_independent_profile(tmp_path):
    store = Store(tmp_path / "app")
    original = Profile("Olá", uuid4().hex, "ctrl+f6", events=[Event(0, "scroll", dy=1)])
    original.start_profile_id = uuid4().hex
    path = tmp_path / "exportado.json"
    store.save_profile(original)
    store.export_profile(original, path)
    exported = to_dict(original)
    del exported["start_profile_id"]
    assert json.loads(path.read_text(encoding="utf-8")) == exported

    imported = store.import_profile(path)
    assert UUID(imported.id).version == 4
    assert imported.id != original.id
    assert imported.hotkey == ""
    assert imported.start_profile_id == ""
    assert imported.events == original.events
    assert imported.playback == original.playback
    assert imported.name == original.name
    assert sorted(store.list_profiles(), key=lambda profile: profile.id) == sorted(
        [original, imported], key=lambda profile: profile.id
    )


@pytest.mark.parametrize(
    ("content", "message"),
    [(b"{", "JSON do perfil inválido"), (b"\xff", "JSON do perfil inválido"),
     (b"{}", "Formato de perfil inválido")],
)
def test_import_rejects_corrupt_files(tmp_path, content, message):
    path = tmp_path / "arquivo.json"
    path.write_bytes(content)
    store = Store(tmp_path)
    with pytest.raises(ValueError, match=message):
        store.import_profile(path)
    assert store.list_profiles() == []


def test_import_rejects_unreadable_and_oversized_files(tmp_path, monkeypatch):
    store = Store(tmp_path)
    path = tmp_path / "arquivo.json"
    with pytest.raises(ValueError, match="Não foi possível ler"):
        store.import_profile(path)
    monkeypatch.setattr("encore.store._MAX_IMPORT_BYTES", 8)
    path.write_bytes(b" " * 9)
    with pytest.raises(ValueError, match="maior que 200 MB"):
        store.import_profile(path)


def test_import_rejects_malicious_id(tmp_path):
    path = tmp_path / "arquivo.json"
    path.write_text(json.dumps(to_dict(Profile("Perfil", "../settings"))), encoding="utf-8")
    store = Store(tmp_path)
    with pytest.raises(ValueError, match="Identificador inválido"):
        store.import_profile(path)
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(("digits", "message"), [
    (400, "Número do perfil fora do limite"),
    (5000, "JSON do perfil inválido"),
])
def test_giant_integer_on_import_and_listing(tmp_path, digits, message):
    store = Store(tmp_path)
    profile = Profile("Perfil", uuid4().hex, events=[Event(0, "move")])
    path = tmp_path / "profiles" / f"{profile.id}.json"
    store.save_profile(profile)
    content = path.read_text(encoding="utf-8").replace('"t": 0', '"t": ' + "9" * digits)
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        store.import_profile(path)
    assert store.list_profiles() == []
    assert store.broken == [path]


def test_profile_batches_json_and_syncs_before_replace(tmp_path, monkeypatch):
    store = Store(tmp_path)
    profile = Profile("Perfil", uuid4().hex, events=[Event(i, "move") for i in range(5)])
    blocks, calls = [], []
    dumps, fsync, replace = json.dumps, os.fsync, os.replace

    def track_dumps(value, **kwargs):
        if isinstance(value, list):
            blocks.append(len(value))
        return dumps(value, **kwargs)

    def track_fsync(fd):
        assert b'"events"' in Path(next(store.profiles.glob("*.tmp"))).read_bytes()
        calls.append("fsync")
        fsync(fd)

    def track_replace(source, dest):
        calls.append("replace")
        replace(source, dest)

    monkeypatch.setattr("encore.store._EVENTS_PER_BLOCK", 2)
    monkeypatch.setattr(json, "dumps", track_dumps)
    monkeypatch.setattr(os, "fsync", track_fsync)
    monkeypatch.setattr(os, "replace", track_replace)
    store.save_profile(profile)
    assert blocks == [2, 2, 1]
    assert calls == ["fsync", "replace"]
    assert store.list_profiles() == [profile]


def test_import_checks_structure_before_json_loads(tmp_path, monkeypatch):
    store = Store(tmp_path)
    path = tmp_path / "arquivo.json"
    monkeypatch.setattr(json, "loads", lambda *args: pytest.fail("JSON analisado antes da contagem"))
    for content in (b"{" * 1_000_011, b"[" * 101):
        path.write_bytes(content)
        with pytest.raises(ValueError, match="Estrutura do perfil excede o limite"):
            store.import_profile(path)


def test_import_discards_start_reference_from_local_profile_file(tmp_path):
    store = Store(tmp_path)
    original = Profile("Com início", uuid4().hex, start_profile_id=uuid4().hex)
    store.save_profile(original)
    path = store.profiles / f"{original.id}.json"
    assert json.loads(path.read_bytes())["start_profile_id"] == original.start_profile_id
    imported = store.import_profile(path)
    assert imported.start_profile_id == ""


def test_sequence_survives_reopening_and_loses_deleted_steps(tmp_path):
    store = Store(tmp_path)
    farm, sell = (Profile(name, uuid4().hex) for name in ("Farm", "Vender"))
    sequence = Profile("Tudo", uuid4().hex, steps=[Step(farm.id, 10), Step(sell.id)])
    empty = Profile("Vazia", uuid4().hex, steps=[])
    for profile in (farm, sell, sequence, empty):
        store.save_profile(profile)
    assert Store(tmp_path).list_profiles() == [farm, sequence, empty, sell]
    # Versões anteriores recusam campos novos: o perfil comum não pode ganhar nenhum.
    assert "steps" not in json.loads((store.profiles / f"{farm.id}.json").read_bytes())

    store.delete_profile(farm.id, [farm, sell, sequence, empty])
    assert sequence.steps == [Step(sell.id)]
    assert Store(tmp_path).list_profiles() == [sequence, empty, sell]


def test_sequence_file_cannot_be_imported(tmp_path):
    store = Store(tmp_path)
    sequence = Profile("Tudo", uuid4().hex, steps=[Step(uuid4().hex, 2)])
    store.save_profile(sequence)
    with pytest.raises(ValueError, match="sequência"):
        store.import_profile(store.profiles / f"{sequence.id}.json")
    assert store.list_profiles() == [sequence]


@pytest.mark.parametrize("steps", [
    None, {}, [1], [{"profile_id": "x", "count": 1}], [{"profile_id": "1" * 32}],
    *([{"profile_id": "1" * 32, "count": count}] for count in (0, 10_000, True, 1.5))])
def test_invalid_steps_are_rejected(steps):
    data = to_dict(Profile("Tudo", uuid4().hex, steps=[]))
    with pytest.raises(ValueError):
        profile_from_dict({**data, "steps": steps})


def test_delete_keeps_memory_in_sync_if_a_reference_write_fails(tmp_path, monkeypatch):
    store = Store(tmp_path)
    target = Profile("Alvo", uuid4().hex)
    intro = Profile("Início", uuid4().hex, start_profile_id=target.id)
    sequence = Profile("Sequência", uuid4().hex, steps=[Step(target.id)])
    profiles = [target, intro, sequence]
    for profile in profiles:
        store.save_profile(profile)

    write = store.save_profile

    def save(profile):
        if profile.id == sequence.id:
            raise OSError("disco cheio")
        write(profile)

    def forbid_read(*args):
        pytest.fail("A exclusão releu perfis do disco")

    with monkeypatch.context() as patch:
        patch.setattr("encore.store._read_profile", forbid_read)
        patch.setattr(store, "save_profile", save)
        with pytest.raises(OSError, match="disco cheio"):
            store.delete_profile(target.id, profiles)

    assert intro.start_profile_id == ""
    assert sequence.steps == [Step(target.id)]
    assert store.list_profiles() == profiles
    store.delete_profile(target.id, profiles)
    assert store.list_profiles() == [intro, sequence]
    assert sequence.steps == []


def test_save_caches_only_last_saved_profiles_events(tmp_path, monkeypatch):
    store = Store(tmp_path)
    profile = Profile("A", uuid4().hex, events=[Event(0, "move")])
    other = Profile("B", uuid4().hex, events=[Event(0, "move")])
    store.save_profile(profile)
    store.save_profile(other)
    store = Store(tmp_path)

    from encore.store import _encode_events

    encoded = []

    def track_encoding(events):
        encoded.append(list(events))
        return _encode_events(events)

    monkeypatch.setattr("encore.store._encode_events", track_encoding)
    profile, other = store.list_profiles()
    assert encoded == []
    profile.playback.count = 4
    store.save_profile(profile)
    assert encoded == [profile.events]
    store.list_profiles()
    profile.playback.count = 5
    store.save_profile(profile)
    assert encoded == [profile.events]
    store.save_profile(other)
    store.save_profile(profile)
    assert encoded == [profile.events, other.events, profile.events]
    profile.events[0] = Event(0, "move", x=5)
    store.save_profile(profile)
    assert len(encoded) == 4
    assert Store(tmp_path).list_profiles() == [profile, other]
