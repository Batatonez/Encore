"""Tocar de um ponto e regravar um trecho: a conta dos eventos e o caminho inteiro pela tela."""

import random
import time
from dataclasses import replace

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

import encore.ui.controller as controller_module
from encore.actions import Timeline, played_from, played_until, with_section
from encore.model import Event, Playback, Step
from encore.player import Player
from encore.recorder import Recorder
from encore.ui.controller import State
from test_actions import button, check, click, key, move, tap, turn
from test_editor import editor  # noqa: F401 (fixture)
from test_timeline import LEFT, load
from test_ui import app, control, profile, run_in_thread, settle, window  # noqa: F401 (fixtures)

W, SHIFT_KEY = "vk:87", "shift_l"
WALK = [key(1, W), *tap(3), *tap(5, "r"), key(8, W, False), *click(9), Event(10, "wait")]


def end(t):
    return Event(t, "wait")


def presses(events, name):
    return [(round(e.t, 3), e.pressed) for e in events if (e.key or e.button) == name]


# Tocar daqui

def test_playing_from_the_middle_starts_with_what_was_held():
    events = [move(0, 50), key(1, SHIFT_KEY), button(2, "right", x=50, y=0), turn(3), turn(5),
              button(6, "right", False, x=50, y=0), key(7, SHIFT_KEY, False)]
    part = played_from(events, 4)
    assert part[:3] == [key(0, SHIFT_KEY), replace(
        button(0, "right", x=50, y=0), locked=False), turn(1)]
    check(part)
    sent = []

    class Output:
        def send(self, event, relative=False):
            sent.append((event.kind, event.key or event.button, event.pressed))

    player = Player(Output())
    player.play(part, Playback(speed=10))
    player.wait(3)
    assert sent == [("key", SHIFT_KEY, True), ("button", "right", True), ("relative", "", False),
                    ("button", "right", False), ("key", SHIFT_KEY, False)]


def test_playing_from_a_drag_grabs_it_at_the_origin():
    events = [move(0, 10, 10), button(1), move(2, 60), move(4, 90), button(5, pressed=False, x=90)]
    part = played_from(events, 3)
    assert [(e.t, e.kind, e.x) for e in part] == [
        (0, "button", 10), (0, "move", 60), (1, "move", 90), (2, "button", 90)]


def test_cursor_starts_in_place_and_a_key_released_at_the_cut_is_over():
    events = [move(0, 70), key(1, "a"), key(2, "a", False), key(2, "b"), key(3, "b", False)]
    assert played_from(events, 2) == [move(0, 70), key(0, "b"), key(1, "b", False)]


def test_old_locked_click_stays_locked_when_the_turn_is_left_behind():
    events = [turn(1), button(1.02), button(1.1, pressed=False)]
    part = played_from(events, 1.01)
    assert part[0].locked is True and part[1].locked is False  # o mesmo que o player deduzia


# Trocar o trecho

def test_key_across_the_whole_section_follows_who_was_holding_it():
    # A pessoa não segurou W: solta no início e volta a segurar no fim, porque o resto anda com ela.
    new = with_section(WALK, 4, 6, [*tap(0.5, "q"), end(1)])
    assert presses(new, W) == [(1, True), (4, False), (5, True), (7, False)]
    assert not presses(new, "r") and presses(new, "q") == [(4.5, True), (4.6, False)]
    # Segurou o tempo todo: continua sem soltar.
    new = with_section(WALK, 4, 6, [key(0, W), end(1)])
    assert presses(new, W) == [(1, True), (7, False)]
    # Já veio segurando e soltou no meio.
    new = with_section(WALK, 4, 6, [key(0, W), key(0.5, W, False), end(1)])
    assert presses(new, W) == [(1, True), (4.5, False), (5, True), (7, False)]


def test_key_across_one_edge():
    # Atravessa só o início: era solta dentro do trecho, que saiu.
    new = with_section(WALK, 7, 8.5, [*tap(0.5, "q"), end(1)])
    assert presses(new, W) == [(1, True), (7, False)]
    # Atravessa só o fim: era apertada dentro do trecho.
    new = with_section(WALK, 0.5, 2, [*tap(0.5, "q"), end(1)])
    assert presses(new, W) == [(1.5, True), (7.5, False)]
    # O que a pessoa segurava ao parar, e o resto do macro não, é solto na emenda.
    new = with_section(WALK, 8.5, 8.8, [key(0.1, "q"), end(1)])
    assert presses(new, "q") == [(8.6, True), (9.5, False)]


def test_button_released_at_the_join_does_not_pull_a_turning_camera():
    events = [button(1, "right"), turn(2), turn(4), button(5, "right", False), end(6)]
    new = with_section(events, 3, 5.5, [*tap(0.5), end(1)])
    released = next(e for e in new if e.button and not e.pressed)
    assert (released.t, released.locked) == (3, True)


@pytest.mark.parametrize("length", [0.5, 5])
@pytest.mark.parametrize("start, stop", [(0, 2), (4, 6), (8.5, 10), (0, 10)])
def test_the_rest_moves_with_the_new_length(start, stop, length):
    new = with_section(WALK, start, stop, [*tap(0.2, "q"), end(length)])
    check(new)
    assert new[-1].t == pytest.approx(10 - (stop - start) + length)
    assert presses(new, "q") == [(start + 0.2, True), (pytest.approx(start + 0.3), False)]
    if stop < 9:
        assert presses(new, "left")[0] == (pytest.approx(9 - (stop - start) + length), True)


def random_macro(rng, length, events=60, leave_held=True):
    held, result = {}, []
    for t in sorted(rng.choice([rng.uniform(0, length), rng.randrange(int(length) + 1)])
                    for _ in range(events)):
        kind = rng.choice(["key", "key", "button", "move", "relative", "scroll"])
        x, y = rng.randrange(100), rng.randrange(100)
        if kind in ("key", "button"):
            name = rng.choice(["a", "b", SHIFT_KEY] if kind == "key" else ["left", "right"])
            pressed = (kind, name) not in held or kind == "key" and rng.random() < 0.2
            event = (key(t, name, pressed) if kind == "key" else
                     replace(button(t, name, pressed, x, y), locked=rng.choice([None, False, True])))
            held[kind, name] = event
            if not pressed:
                del held[kind, name]
        elif kind == "relative":
            event = turn(t)
        else:
            event = Event(t, kind, x=x, y=y, dy=int(kind == "scroll"))
        result.append(event)
    if not leave_held:
        result += [replace(e, t=length, pressed=False) for e in held.values()]
    return result + [end(length)]


def held_at_end(events):
    held = set()
    for e in events:
        if e.kind in ("key", "button"):
            (held.add if e.pressed else held.discard)((e.kind, e.key or e.button))
    return held


def check_repeats(events):
    """Como check, aceitando a repetição automática da tecla."""
    held, clean = set(), []
    for e in events:
        if e.kind == "key" and e.pressed and e.key in held:
            continue
        if e.kind == "key":
            (held.add if e.pressed else held.discard)(e.key)
        clean.append(e)
    check(clean)


def test_random_sections_never_leave_keys_held_or_time_out_of_order():
    rng = random.Random(36)
    for _ in range(1500):
        events = random_macro(rng, 10, leave_held=rng.random() < 0.5)
        new = random_macro(rng, rng.choice([1, 4, 15]), events=rng.randrange(1, 25))
        start, stop = sorted(rng.choice([rng.uniform(0, 10), rng.randrange(11)]) for _ in range(2))
        if stop - start < 0.05:
            continue
        result = with_section(events, start, stop, new)
        check_repeats(result)
        assert result[-1].t == pytest.approx(10 - (stop - start) + new[-1].t)
        # Antes do trecho nada muda, e o que vem depois começa com o mesmo apertado.
        head = [e for e in events if e.t < start]
        assert result[:len(head)] == head
        if stop < 10:
            join = start + new[-1].t
            assert held_at_end([e for e in result if e.t <= join + 1e-9]) == held_at_end(
                [e for e in events if e.t <= stop])
        for part in (played_from(events, start), played_until(events, start)):
            assert all(a.t <= b.t for a, b in zip(part, part[1:])) and part[0].t >= 0


# O caminho inteiro

@pytest.fixture
def clock(control, monkeypatch):  # noqa: F811
    """Gravador de verdade, num relógio que só anda quando o teste manda."""
    now = [100.0]
    control.recorder = Recorder(clock=lambda: now[0])
    monkeypatch.setattr(controller_module.time, "perf_counter", lambda: now[0])
    return now


def feed(control, now, event):  # noqa: F811
    now[0] = 100.0 + event.t
    run_in_thread(control.hub.on_event, replace(event, t=0))


def skip_countdown(control):  # noqa: F811
    while control.state is State.COUNTDOWN:
        control._tick()


def start_section(editor, start=4, stop=6):  # noqa: F811
    load(editor, list(WALK))
    editor.timeline.set_mark(start, stop)
    QTest.mouseClick(editor.section_button, LEFT)
    control = editor.controller
    assert control.state is State.COUNTDOWN and not control.recorder.active
    skip_countdown(control)
    assert control.state is State.PLAYING


def their_turn(control):  # noqa: F811
    control.player.finish()
    assert control.recorder.active  # antes mesmo de a interface saber
    settle()
    assert control.state is State.RECORDING


def test_section_is_recorded_replaced_and_undone(editor, window, control, clock):  # noqa: F811
    beeps = []
    control.your_turn.connect(lambda: beeps.append(1))
    start_section(editor)
    original = control.current.events
    assert control.player.playing == [*WALK[:3], end(4)]
    assert control.player.playback == Playback() and control.turn_left == 4
    assert not window.expanded and "Sua vez em 4 s" in window.turn_bar.text()
    assert control.hub.hotkeys == ["f8"] and "start_motion" not in control.hub.calls
    run_in_thread(control.hub.on_event, key(0, "x"))  # apertou e soltou antes da vez: não conta
    run_in_thread(control.hub.on_event, key(0, "x", False))
    run_in_thread(control.hub.on_event, key(0, W))
    their_turn(control)
    assert beeps == [1] and "Sua vez: faça" in window.turn_bar.text()
    assert key(0, W) in control.player.calls  # o jogo continua vendo a tecla que o macro soltou
    for event in (*tap(1, "q"), key(2.5, W, False)):
        feed(control, clock, event)
    clock[0] = 103.0
    control.hub.press("f8")
    settle()
    assert control.state is State.IDLE and window.expanded and window.turn_bar.isHidden()
    events = control.current.events
    check(events)
    assert presses(events, W) == [(1, True), (6.5, False), (7, True), (9, False)]
    assert presses(events, "q") == [(5, True), (5.1, False)] and not presses(events, "r")
    assert events[-1].t == 11 and control.current.id in control.store.saved
    assert editor.timeline.mark == (4, 7)
    editor.undo_button.click()
    assert control.current.events is original


@pytest.mark.parametrize("key_name", ["f8", "f10"])
@pytest.mark.parametrize("phase", ["countdown", "playing", "turn"])
def test_cancelling_in_any_phase_changes_nothing(editor, window, control, clock, phase, key_name):  # noqa: F811
    if (phase, key_name) == ("turn", "f8"):
        return  # é assim que se termina
    load(editor, list(WALK))
    original = control.current.events
    editor.timeline.set_mark(4, 6)
    editor.section_button.click()
    if phase != "countdown":
        skip_countdown(control)
    if phase == "turn":
        their_turn(control)
        feed(control, clock, key(1, "q"))
    control.hub.press(key_name)
    settle()
    assert control.state is State.IDLE and control.current.events is original
    assert not control.recorder.active and not control._listen_later.isActive()
    assert not control.from_editor and window.expanded
    assert set(control.hub.hotkeys) >= {"f8", "f9", "f7"}
    assert not editor.undo_button.isEnabled()


def test_emergency_at_the_very_handover_cancels(editor, control, clock):  # noqa: F811
    start_section(editor)
    original = control.current.events
    control.player.finish()
    assert control.recorder.active
    control.hub.press("f10")
    settle()
    assert control.state is State.IDLE and not control.recorder.active
    assert control.current.events is original


def test_empty_section_changes_nothing(editor, control, clock):  # noqa: F811
    start_section(editor)
    original = control.current.events
    their_turn(control)
    clock[0] = 102.0
    control.hub.press("f8")
    settle()
    assert control.current.events is original
    assert control.notices[-1] == ("Nada foi gravado. O macro não mudou", False)


def test_failures_change_nothing(editor, control, clock, monkeypatch):  # noqa: F811
    start_section(editor)
    original = control.current.events
    control.player.finish(OSError("recusado"))
    settle()
    assert control.state is State.IDLE and "recusado" in control.notices[-1][0]

    def fail():
        raise OSError("ainda encerrando")

    monkeypatch.setattr(control.hub, "start_motion", fail)
    editor.timeline.set_mark(1, 3)  # perto do início: ouve o mouse antes de tocar
    editor.section_button.click()
    skip_countdown(control)
    assert control.state is State.IDLE and control.current.events is original
    assert ("ainda encerrando", True) in control.notices


def test_profile_is_locked_during_the_section(editor, control, clock):  # noqa: F811
    start_section(editor)
    control.confirm = lambda *question: True
    chosen, other = control.current, control.profiles[1]
    control.select(other.id)
    control.delete_profile()
    control.hub.press("f7")
    assert control.current is chosen and chosen in control.profiles
    their_turn(control)
    control.delete_profile()
    feed(control, clock, key(1, "q"))
    control.hub.press("f8")
    settle()
    assert presses(chosen.events, "q") and other.events != chosen.events


@pytest.mark.parametrize("change", ["select", "delete", "events"])
def test_section_is_dropped_if_the_profile_is_no_longer_the_same(editor, control, clock, change):  # noqa: F811
    start_section(editor)
    chosen, other = control.current, control.profiles[1]
    their_turn(control)
    feed(control, clock, key(1, "q"))
    if change == "select":
        control.current = other
    elif change == "delete":
        control.profiles.remove(chosen)
    else:
        chosen.events = list(WALK)
    before = chosen.events, other.events
    control.hub.press("f8")
    settle()
    assert (chosen.events, other.events) == before and control.state is State.IDLE
    assert "descartada" in control.notices[-1][0]


def test_section_plays_the_start_profile_and_needs_it(editor, control, clock):  # noqa: F811
    control.set_start_profile(control.profiles[1].id)
    start_section(editor)
    assert control.player.start_profile is control.profiles[1]
    control.hub.press("f10")
    settle()
    control.profiles[1].events = []
    editor.section_button.click()
    assert control.state is State.IDLE and "Ao iniciar" in control.notices[-1][0]


def test_playing_from_the_mark_or_the_chosen_action(editor, window, control):  # noqa: F811
    control.set_start_profile(control.profiles[1].id)
    control.set_playback(speed=2.0, mode="forever")
    load(editor, list(WALK))
    assert not editor.play_button.isEnabled() and not editor.section_button.isEnabled()
    editor.timeline.set_mark(4, 4)
    assert editor.play_button.isEnabled() and not editor.section_button.isEnabled()
    editor.play_button.click()
    skip_countdown(control)
    assert control.player.playing == played_from(WALK, 4) and control.player.start_profile is None
    assert control.player.playback == Playback(2.0) and not window.expanded
    control.hub.press("f9")
    settle()
    assert control.state is State.IDLE and window.expanded
    row = next(a.id for a in editor._timeline.actions if a.name == "r")
    editor.list.setCurrentIndex(editor.model.index(row))
    assert editor.timeline.mark is None and editor.section_button.isEnabled()
    editor.play_button.click()
    control.hub.press("f9")  # também desiste na contagem
    settle()
    assert control.state is State.IDLE
    editor.play_button.click()
    skip_countdown(control)
    assert control.player.playing == played_from(WALK, 5)


def test_marking_on_the_ruler(editor):  # noqa: F811
    view = load(editor, list(WALK))

    def drag(start, stop):
        start, stop = (QPoint(round(view._x(t)), 15) for t in (start, stop))
        QTest.mousePress(view, LEFT, pos=start)
        QTest.mouseMove(view, stop)
        QTest.mouseRelease(view, LEFT, pos=stop)

    drag(6, 4)
    assert view.mark == pytest.approx((4, 6), abs=0.03)
    assert editor.section_text.text().startswith("De 0:0") and editor.section_button.isEnabled()
    drag(6, 7)  # a ponta do trecho se ajusta
    assert view.mark == pytest.approx((4, 7), abs=0.03)
    QTest.mouseClick(view, LEFT, pos=QPoint(round(view._x(2)), 15))
    assert view.mark[0] == view.mark[1] == pytest.approx(2, abs=0.03)
    QTest.mouseClick(view, LEFT, pos=QPoint(round(view._x(6)), 130))  # no vazio
    assert view.mark is None


def test_sequence_and_empty_profile_do_not_offer_it(window, control):  # noqa: F811
    control.new_sequence()
    control.set_steps(control.current, [Step(control.profiles[0].id)])
    assert not window.edit_button.isVisibleTo(window)
    for _ in range(2):
        control.play_from(0)
        control.record_section(0, 1, None)
        assert control.state is State.IDLE and control.player.calls == []
        control.new_profile()


def test_section_with_the_real_player(editor, control):  # noqa: F811
    """O macro toca só até o trecho, solta tudo, e nesse instante a gravação já está valendo."""
    sent = []

    class Output:
        def send(self, event, relative=False):
            sent.append((time.perf_counter(), event))

    control.settings.countdown = 0
    control.recorder = Recorder()
    control.player = Player(Output(), control._player_progress, control._player_finished)
    load(editor, [key(0.1, W), key(0.6, W, False), *tap(0.8), end(1)])
    editor.timeline.set_mark(0.3, 0.7)
    editor.section_button.click()
    run_in_thread(control.hub.on_event, key(0, W))
    while control.state is State.PLAYING:
        QTest.qWait(5)
    assert [(e.key, e.pressed) for _, e in sent] == [(W, True), (W, False), (W, True)]
    assert sent[1][0] - sent[0][0] == pytest.approx(0.2, abs=0.03)
    QTest.qWait(200)
    run_in_thread(control.hub.on_event, key(0, W, False))
    control.hub.press("f8")
    settle()
    check(control.current.events)
    assert [pressed for _, pressed in presses(control.current.events, W)] == [True, False]
