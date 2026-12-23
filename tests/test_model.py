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
