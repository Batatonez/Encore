import copy
import json

import pytest

from encore.model import Event, Playback, Profile, Settings, profile_from_dict, settings_from_dict, to_dict


def sample():
    return Profile("  Macro  ", "0123456789abcdef0123456789abcdef", "ctrl+alt+f8",
                   Playback(2.0, "time", 3, 120.0),
                   [Event(0.0, "move", x=-4, y=8), Event(1.25, "key", key="vk:65", pressed=True)])


def test_profile_round_trip_through_json():
    original = sample()
    data = json.loads(json.dumps(to_dict(original)))
    restored = profile_from_dict(data)
    assert restored == Profile("Macro", original.id, original.hotkey, original.playback, original.events)
    assert to_dict(restored) == data


def test_settings_round_trip():
    settings = Settings("f8", "ctrl+shift+1", "f10", 0, False, "abc")
    assert settings_from_dict(json.loads(json.dumps(to_dict(settings)))) == settings


def test_defaults_are_independent():
    a, b = Profile("A", "0" * 32), Profile("B", "1" * 32)
    a.events.append(Event(0, "move"))
    assert b.events == [] and a.playback is not b.playback


def test_profile_validation_rules():
    base = to_dict(sample())
    cases = []
    for key, value in [("format", "bad"), ("version", True), ("id", "x"),
                       ("name", "  "), ("name", "n" * 61), ("hotkey", "alt+ctrl+a"),
                       ("hotkey", "ctrl++a"), ("events", "bad"), ("events", [to_dict(Event(-1, "move"))]),
                       ("events", [to_dict(Event(float("nan"), "move"))]),
                       ("events", [to_dict(Event(2, "move")), to_dict(Event(1, "move"))])]:
        altered = copy.deepcopy(base)
        altered[key] = value
        cases.append(altered)
    for key, value in [("speed", 0.49), ("speed", float("inf")), ("mode", "bad"),
                       ("count", True), ("count", 1_000_000), ("seconds", 0), ("seconds", 604801)]:
        altered = copy.deepcopy(base)
        altered["playback"][key] = value
        cases.append(altered)
    altered = copy.deepcopy(base)
    altered["events"] = [dict(to_dict(Event(0, "move")), x=True)]
    cases.append(altered)
    for data in cases:
        with pytest.raises(ValueError):
            profile_from_dict(data)


def test_settings_validation_rules():
    base = to_dict(Settings())
    cases = []
    for key, value in [("countdown", True), ("countdown", -1), ("countdown", 11),
                       ("always_on_top", 1), ("play_hotkey", "shift+ctrl+x"),
                       ("last_profile", 4)]:
        altered = copy.deepcopy(base)
        altered[key] = value
        cases.append(altered)
    for data in cases:
        with pytest.raises(ValueError):
            settings_from_dict(data)


def test_import_validates_event_coordinates_scroll_and_key():
    profile = sample()
    event = Event(0, "key", x=-(2**31), y=2**31 - 1, dx=-1000, dy=1000, key="vk:57357")
    profile.events = [event]
    data = to_dict(profile)
    assert profile_from_dict(data).events == [event]
    for field, value in (("x", -(2**31) - 1), ("y", 2**31), ("dx", -1001), ("dy", 1001),
                         ("key", "unknown"), ("key", "vk:0"), ("key", "vk:255"), ("key", "vk:57358")):
        data["events"] = [dict(to_dict(event), **{field: value})]
        with pytest.raises(ValueError):
            profile_from_dict(data)
    for key in ("print_screen", "f24", "vk:1", "vk:254"):
        data["events"] = [dict(to_dict(event), key=key)]
        assert profile_from_dict(data).events[0].key == key


def test_settings_accept_extra_fields_and_default_missing_fields_and_empty_stop():
    assert settings_from_dict({"stop_hotkey": "", "countdown": 1, "new": True}) == Settings(countdown=1)


def test_event_serialization_does_not_use_asdict(monkeypatch):
    def unexpected_asdict(event):
        pytest.fail("Evento serializado com asdict")

    monkeypatch.setattr("encore.model.asdict", unexpected_asdict)
    assert to_dict(Event(1, "move", x=2, y=3)) == {
        "t": 1, "kind": "move", "x": 2, "y": 3, "button": "",
        "pressed": False, "dx": 0, "dy": 0, "key": "",
    }


def test_start_profile_reference_validation():
    profile = Profile("Macro", "1" * 32)
    data = to_dict(profile)
    del data["start_profile_id"]
    assert profile_from_dict(data) == profile
    for invalid in (None, 123, "../perfil", profile.id):
        with pytest.raises(ValueError):
            profile_from_dict(dict(data, start_profile_id=invalid))


def test_relative_event_accepts_large_turns_and_rejects_overflow():
    profile = sample()
    event = Event(0, "relative", dx=-(2**31), dy=5000)
    profile.events = [event]
    data = to_dict(profile)
    assert profile_from_dict(data).events == [event]
    for value in (2**31, 1.5, True):
        data["events"] = [dict(to_dict(event), dx=value)]
        with pytest.raises(ValueError):
            profile_from_dict(data)


@pytest.mark.parametrize("field", ["record_hotkey", "play_hotkey", "stop_hotkey"])
@pytest.mark.parametrize("key", ["ctrl+tecla_inexistente", "ctrl+shift", "vk:255", "vk:001"])
def test_impossible_hotkeys_are_rejected(field, key):
    with pytest.raises(ValueError, match="Atalho inválido"):
        settings_from_dict({field: key})


@pytest.mark.parametrize("key", ["ctrl+f10", "alt+a", "shift+vk:107", "vk:57357", "ç"])
def test_captured_hotkey_formats_remain_valid(key):
    assert settings_from_dict({"stop_hotkey": key}).stop_hotkey == key


def test_locked_click_survives_disk_and_old_files_still_open():
    profile = sample()
    profile.events = [Event(0, "button", button="left", pressed=True, locked=True),
                      Event(1, "button", button="left", locked=False), Event(2, "scroll", dy=1)]
    data = json.loads(json.dumps(to_dict(profile)))
    assert profile_from_dict(data).events == profile.events
    assert "locked" not in data["events"][2]  # como nos arquivos antigos
    data["events"][0]["locked"] = 1
    with pytest.raises(ValueError):
        profile_from_dict(data)
