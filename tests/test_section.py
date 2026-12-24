"""Tocar de um ponto e regravar um trecho: a conta dos eventos e o caminho inteiro pela tela."""

import random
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
    new = with_section(WALK, 4, 6, [key(0, W), end(1)], {("key", W)})
    assert presses(new, W) == [(1, True), (7, False)]
    # Já veio segurando e soltou no meio.
    new = with_section(WALK, 4, 6, [key(0, W), key(0.5, W, False), end(1)], {("key", W)})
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
        inherited = {("key", "a"), ("button", "right")} if rng.random() < 0.5 else set()
        new = [*(replace(button(0, "right") if kind == "button" else key(0, name))
                 for kind, name in sorted(inherited)), *new]
        for n, e in reversed(list(enumerate(new))):  # um botão não é apertado duas vezes
            if e.kind == "button" and e.pressed and ("button", e.button) in held_at_end(new[:n]):
                del new[n]
        result = with_section(events, start, stop, new, inherited)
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
    assert control.state is State.COUNTDOWN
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
    assert control.hub.hotkeys == ["f8"] and control.hub.calls[-1] == "start_motion"
    run_in_thread(control.hub.on_event, key(0, "x"))  # apertou e soltou antes da vez: não conta
    run_in_thread(control.hub.on_event, key(0, "x", False))
    run_in_thread(control.hub.on_event, key(0, W))
    their_turn(control)
    assert beeps == [1] and "Sua vez: faça" in window.turn_bar.text()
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
    assert not control.recorder.active and control.hub.calls[-1] == "stop_motion"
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
    editor.timeline.set_mark(1, 3)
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
    assert editor.caption.text().startswith("Trecho de 0:0") and editor.section_button.isEnabled()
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
        control.record_section(0, 1, (), None)
        assert control.state is State.IDLE and control.player.calls == []
        control.new_profile()


class SlowOutput:
    """Anota o que o macro manda e o que o sistema vê apertado, contando também a pessoa."""

    def __init__(self):
        self.sent, self.down = [], set()

    def send(self, event, relative=False):
        self.sent.append((event, relative))
        self.see(event)

    def see(self, event):
        if event.kind in ("key", "button"):
            (self.down.add if event.pressed else self.down.discard)((event.kind, event.key or event.button))


@pytest.fixture
def real(control):  # noqa: F811
    """Player e gravador de verdade; `person` é a entrada física, que o sistema vê antes do Encore."""
    output = SlowOutput()
    control.settings.countdown = 0
    control.recorder = Recorder()
    control.player = Player(output, control._player_progress, control._player_finished)

    def person(event, late=0.0):
        output.see(event)
        run_in_thread(control.hub.on_event, replace(event, t=late))

    control.output, control.person = output, person
    return control


def wait_turn(control):  # noqa: F811
    while control.state is State.PLAYING:
        QTest.qWait(5)
    assert control.state is State.RECORDING


def begin(editor, events, start, stop):  # noqa: F811
    load(editor, events)
    editor.timeline.set_mark(start, stop)
    editor.section_button.click()


RIGHT = ("button", "right")
HELD = [key(0.05, W), key(0.6, W, False), *tap(0.8), end(1)]


@pytest.mark.parametrize("stop", ["f8", "f10"])
def test_what_both_hold_goes_on_without_a_gap(editor, real, stop):  # noqa: F811
    begin(editor, HELD, 0.3, 0.7)
    real.person(key(0, W))
    real.person(button(0, "right"))
    wait_turn(real)
    assert [(e.key, e.pressed) for e, _ in real.output.sent] == [(W, True)]  # não soltou nem reapertou
    assert real.output.down == {("key", W), RIGHT}
    QTest.qWait(100)
    real.person(key(0, W, False))
    real.hub.press(stop)
    settle()
    assert real.output.down == {RIGHT}  # só o que a pessoa ainda segura
    if stop == "f8":
        events = real.current.events
        check(events)
        assert [pressed for _, pressed in presses(events, W)] == [True, False]
        assert presses(events, "right")[0] == (0.3, True)


def test_held_before_the_countdown_ends_counts(editor, real):  # noqa: F811
    real.settings.countdown = 3
    begin(editor, HELD, 0.3, 0.7)
    assert real.state is State.COUNTDOWN
    real.person(button(0, "right"))
    skip_countdown(real)
    wait_turn(real)
    assert real._inherited == {RIGHT}
    real.hub.press("f8")
    settle()
    assert [t for t, _ in presses(real.current.events, "right")][0] == 0.3


def test_what_the_macro_let_go_later_does_not_count_until_pressed_again(editor, real):  # noqa: F811
    """O jogo vê solta a tecla que o macro soltou por último, mesmo com o dedo da pessoa nela."""
    begin(editor, [key(0.1, W), key(0.2, W, False), *tap(0.8), end(1)], 0.4, 0.7)
    real.person(key(0, W))
    wait_turn(real)
    assert real._inherited == set() and real.output.down == set()
    QTest.qWait(50)
    real.person(key(0, W))  # repetição automática
    real.hub.press("f8")
    settle()
    assert presses(real.current.events, W)[2][0] >= 0.44


def test_emergency_right_after_the_macro_part_leaves_nothing_pressed(editor, real):  # noqa: F811
    original = list(HELD)
    begin(editor, original, 0.3, 0.7)
    real.person(key(0, "shift_l"))
    real.person(key(0, W))
    finished = real.player._on_finish

    def cancel_first(error):
        real.person(key(0, W, False))
        run_in_thread(real._hub_hotkey, "f10")
        finished(error)

    real.player._on_finish = cancel_first
    while real.state is State.PLAYING:
        QTest.qWait(5)
    settle()
    assert real.output.down == {("key", "shift_l")} and real.current.events is original


def test_release_that_arrives_late_is_not_lost():
    now = [100.0]
    recorder = Recorder(clock=lambda: now[0])
    recorder.start()
    recorder.feed(key(0, W))
    now[0] = 101.0
    inherited = recorder.take_over({})
    now[0] = 101.001
    recorder.feed(key(0.003, W, False))
    now[0] = 102.0
    recorder.feed(key(0, "q"))
    now[0] = 103.0
    new = recorder.stop()
    assert not recorder.holding(("key", W))
    assert presses(with_section(WALK, 4, 6, new, inherited), W) == [
        (1, True), (4, False), (6, True), (8, False)]


def test_macro_press_the_person_already_released_is_let_go():
    """A pessoa soltou sem o Encore saber ainda, e o macro apertou de novo depois disso."""
    output = SlowOutput()
    player = Player(output)
    player.play([key(0, W), key(0, SHIFT_KEY), end(0.05)], Playback(), keep=lambda control: True)
    player.wait(2)
    assert output.down == {("key", W), ("key", SHIFT_KEY)} and player.released == {}
    player.let_go(lambda control: control == ("key", SHIFT_KEY))
    assert output.down == {("key", SHIFT_KEY)}


def test_emergency_while_the_recording_is_closing_saves_nothing(editor, real, monkeypatch):  # noqa: F811
    original = list(HELD)
    begin(editor, original, 0.3, 0.7)
    wait_turn(real)
    real.person(key(0, "q"))
    monkeypatch.setattr(real.hub, "stop_motion", lambda: run_in_thread(real._hub_hotkey, "f10"))
    real.hub.press("f8")
    settle()
    assert real.current.events is original and "cancelada" in real.notices[-1][0]


@pytest.mark.parametrize("by_mark", [True, False])
def test_recording_a_turn_again_replaces_its_last_movement(editor, real, by_mark):  # noqa: F811
    events = [turn(0.1, 8), turn(0.2, 75), *tap(1), end(2)]
    load(editor, events)
    if by_mark:
        editor.timeline.set_mark(0.1, 0.2)
    else:
        editor.list.setCurrentIndex(editor.model.index(0))
    editor.section_button.click()
    wait_turn(real)
    real.person(turn(0, 20))
    QTest.qWait(30)
    real.hub.press("f8")
    settle()
    assert [e.dx for e in real.current.events if e.kind == "relative"] == [20]


def test_what_starts_where_the_section_ends_stays():
    events = [*tap(0), turn(2, 8), turn(2.1, 75), Event(3, "scroll", dy=1), end(4)]
    new = [key(0.5, "q"), key(0.6, "q", False), end(1)]
    assert [e.dx for e in with_section(events, 0.1, 2, new) if e.kind == "relative"] == [8, 75]
    scroll = next(a.id for a in Timeline(events).actions if a.kind == "scroll")
    assert any(e.kind == "scroll" for e in with_section(events, 2, 3, new))
    assert not any(e.kind == "scroll" for e in with_section(events, 2, 3, new, chosen=(scroll,)))


def test_macro_part_releases_the_camera_button_without_moving_the_cursor(editor, real):  # noqa: F811
    begin(editor, [replace(button(0.05, "right"), locked=False), turn(0.1), turn(0.4),
                   button(0.5, "right", False), end(1)], 0.3, 0.6)
    wait_turn(real)
    released, relative = real.output.sent[-1]
    assert (released.button, released.pressed, relative) == ("right", False, True)


def test_new_click_soon_after_taking_over_is_a_new_click():
    events = [button(1, "right", x=10), button(5, "right", False, x=10), end(6)]
    new = with_section(events, 2, 3, [button(0.04, "right", x=350), button(0.5, "right", False, x=350), end(1)])
    assert [(e.t, e.x, e.pressed) for e in new if e.button] == [
        (1, 10, True), (2, 10, False), (2.04, 350, True), (2.5, 350, False), (3, 10, True), (5, 10, False)]


def test_failure_to_let_go_cancels_and_warns(editor, real):  # noqa: F811
    original = list(HELD)
    begin(editor, original, 0.3, 0.7)
    real.person(key(0, W))
    wait_turn(real)
    real.person(key(0, W, False))

    def refuse(event, relative=False):
        raise OSError("o Windows recusou a entrada")

    real.output.send = refuse
    real.hub.press("f8")
    settle()
    assert real.current.events is original and "recusou" in real.notices[-1][0]
