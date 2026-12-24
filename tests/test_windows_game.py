"""Régua: compara o que o macro pediu com o que um jogo percebeu, no Windows de verdade.

Uma entrada conhecida é injetada por um processo mínimo, o Encore inteiro a grava e a repete, e
quatro jogos falsos, cada um em seu processo, ouvem tudo. Um deles roda a 1000 quadros por segundo
e serve de cronômetro: a diferença entre ele e a entrada é erro do Encore; a diferença entre ele
e os outros jogos é só o quadro do jogo, que nenhum macro evita.
"""

import cmath
import json
import math
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

import pytest

from encore.model import Event, Playback, Profile, Settings
from encore.store import Store

from fake_game import BUTTONS, CENTER, CONTROL_EVERY, CONTROLS, KEYS, WALK, step_label

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="requires Windows hooks and SendInput")

HERE = Path(__file__).parent
CLOCK = "cronômetro"
# Quadros por segundo, engasgos e o que gira a câmera (ver fake_game.py).
GAMES = {"60 fps": (60, 0, "prende"), "30 fps": (30, 0, "direito"),
         "60 fps com engasgos": (60, 1, "direito"), CLOCK: (1000, 0, "direito")}
LOCKED = "pelo cursor, 30 fps"
LOCKED_GAMES = {LOCKED: (30, 0, "cursor"), CLOCK: (1000, 0, "solta")}
# Um quadro a 30 fps com folga. Só um quadro mais longo que isso conta como engasgo do jogo.
HITCH_SECONDS = 0.036

SPEED = 16  # unidades por segundo; não muda os erros em %
RADIANS_PER_COUNT = math.radians(0.25)

# O limite é o que o Windows permite, não o que o app faz hoje. Cada aperto tem duas pontas; o
# temporizador de alta resolução acorda a thread em até 1 ms em cada uma, e o cronômetro lê a cada
# 1 ms. No pior caso soma-se uma espera de 5 ms pelo GIL do Python. PC lotado não muda isso: quem
# tem prioridade acima da carga roda assim que acorda. A régua mostra também o que o processo mínimo
# que injeta a entrada conseguiu, para conferir se a máquina do teste alcança o limite. Ele não muda
# o limite: a injeção espera os ganchos do Encore, e um gancho lento afrouxaria a própria régua.
POSSIBLE_MEAN = 0.003
POSSIBLE_MAX = 0.008

_KEY_NAMES = {name: "space" if name == "espaço" else f"vk:{vk}" for vk, name in KEYS.items()}
_NAMES = {**{key: name for name, key in _KEY_NAMES.items()}, "left": "esquerdo", "right": "direito"}


# O macro conhecido


class Step(NamedTuple):
    label: str
    change: int  # qual das transições de tecla e botão do macro
    # O jogo precisa de um quadro dentro deste tempo para perceber, em cada jeito de ler.
    need: dict


class MacroBuilder:
    def __init__(self):
        self.t = 0.0
        self.script = []  # (t, controle, valor), o que fake_game.py replay injeta
        self.steps = []
        self._changes = 0
        self._at = CENTER
        self._changed = {}  # quando cada controle mudou
        self._released = {}  # o `need` da última soltura de cada um

    def wait(self, seconds):
        self.t += seconds

    def move(self, target, seconds=0.12):
        count = round(seconds / 0.008)
        x, y = self._at
        for index in range(1, count + 1):
            self.t += 0.008
            self.script.append((self.t, "mover", (round(x + (target[0] - x) * index / count),
                                                  round(y + (target[1] - y) * index / count))))
        self._at = target

    def _change(self, name, pressed, target, need):
        self.script.append((self.t, name, pressed))
        label = step_label(name, pressed, target)
        if label:
            self.steps.append(Step(label, self._changes, need))
        self._changes += 1
        self._changed[name] = self.t

    def press(self, name, hold, target=None, dwell=math.inf):
        """`hold` é por quanto tempo vai ficar apertado; `dwell`, há quanto o cursor está no botão."""
        pause = self.t - self._changed.get(name, -math.inf)
        if name in self._released:  # para ver a soltura, o jogo tem só até este novo aperto
            need = self._released[name]
            need["estado"] = min(need["estado"], pause)
        self._change(name, True, target, {"fila": dwell, "estado": min(hold, pause, dwell)})

    def release(self, name):
        held = self.t - self._changed[name]
        need = self._released[name] = {"fila": math.inf, "estado": held}
        self._change(name, False, None, need)

    def tap(self, name, hold, pause):
        self.press(name, hold)
        self.wait(hold)
        self.release(name)
        self.wait(pause)

    def click(self, target, dwell, hold, pause):
        left, top, width, height = BUTTONS[target]
        self.move((left + width // 2, top + height // 2))
        self.wait(dwell)
        self.press("esquerdo", hold, target, dwell)
        self.wait(hold)
        self.release("esquerdo")
        self.wait(pause)

    def turn(self, dx):
        """Gira a câmera com o botão direito: 60 movimentos em 0,48 s."""
        self.move(CENTER)
        self.wait(0.05)
        self.press("direito", 0.54)
        self.wait(0.05)
        for index in range(60):
            self.wait(0.008)
            self.script.append((self.t, "giro", (dx, index % 2)))
        self.wait(0.03)
        self.release("direito")
        self.wait(0.05)


def build_macro():
    m = MacroBuilder()
    m.wait(0.1)
    m.click("A", 0.06, 0.06, 0.08)
    for key in "123112":
        m.tap(key, 0.02, 0.045)

    # W segurado com cliques no meio. O Windows repete a tecla segurada até outra ser apertada.
    start = m.t
    m.press("W", 1.2)
    walking = len(m.script)
    m.click("B", 0.07, 0.06, 0.06)
    m.click("D", 0.05, 0.025, 0.04)
    m.click("C", 0.06, 0.05, 0.05)
    repeats = [(start + 0.5 + index * 0.033, "W", True)
               for index in range(int((m.t - start - 0.5) / 0.033))]
    m.script[walking:] = sorted(m.script[walking:] + repeats, key=lambda entry: entry[0])
    m.tap("espaço", 0.05, 0.1)
    m.tap("espaço", 0.03, 0.1)
    m.release("W")
    m.wait(0.08)

    # Giro durante o W, com clique no fim.
    m.press("W", 1.3)
    m.wait(0.1)
    m.turn(6)
    m.click("A", 0.05, 0.05, 0.05)
    m.release("W")
    m.wait(0.07)

    m.tap("D", 0.35, 0.07)
    m.press("W", 0.45)
    m.wait(0.1)
    m.tap("A", 0.2, 0.15)
    m.release("W")
    m.wait(0.07)
    m.tap("S", 0.25, 0.07)
    m.tap("W", 0.12, 0.06)
    for _ in range(6):
        m.tap("E", 0.03, 0.035)
    for target in "DC":
        m.click(target, 0.055, 0.045, 0.05)
    m.tap("W", 0.3, 0.1)
    return m.script, m.steps


def build_locked_macro():
    """Cursor preso: gira, fica parado de 70 a 300 ms e clica, com W segurado."""
    m = MacroBuilder()
    m.wait(0.1)
    m.press("W", 3)
    m.wait(0.1)
    for index, still in enumerate((0.07, 0.12, 0.2, 0.3)):
        for _ in range(25):
            m.wait(0.008)
            m.script.append((m.t, "giro", (-4 if index % 2 else 7, 1)))
        m.wait(still)
        m.tap("esquerdo", 0.05, 0.12)
    m.release("W")
    m.wait(0.1)
    return m.script


# Contas, sem nada do Windows


class Journey(NamedTuple):
    position: complex
    heading: float
    distance: float
    holds: list  # (tecla, segundos), na ordem em que foram apertadas
    turn: tuple
    walked: float  # segundos andando
    walked_turn: float  # radianos girados enquanto andava


def journey(rows, began=-math.inf, finished=math.inf):
    """Anda conforme as linhas (instante, teclas, giro) a partir da origem, olhando para a frente."""
    directions = {"W": 1, "S": -1, "D": 1j, "A": -1j}
    before = [row for row in rows if row[0] <= began]
    rows = [row for row in rows if began < row[0] <= finished]
    last, keys, zero = before[-1] if before else (0, "", (0, 0))
    position = walked = walked_turn = distance = 0
    turn, pressed, holds = zero, {}, []
    for now, held, total in rows:
        push = sum(directions[key] for key in keys)
        if push:
            step = SPEED * (now - last)
            heading = (turn[0] - zero[0]) * RADIANS_PER_COUNT
            position += step * push / abs(push) * cmath.exp(1j * heading)
            distance += step
            walked += now - last
            walked_turn += abs(total[0] - turn[0]) * RADIANS_PER_COUNT
        for key in held:
            pressed.setdefault(key, now)
        for key in set(pressed) - set(held):
            start = pressed.pop(key)
            holds.append((start, key, now - start))
        last, keys, turn = now, held, total
    moved = turn[0] - zero[0], turn[1] - zero[1]
    return Journey(position, moved[0] * RADIANS_PER_COUNT, distance,
                   [(key, seconds) for _, key, seconds in sorted(holds)], moved, walked, walked_turn)


def path_rows(script, always_turns=False):
    """As linhas de `journey` para uma lista (t, controle, valor)."""
    held, turn, rows = set(), (0, 0), []
    for t, control, value in script:
        if control == "giro":
            if always_turns or "direito" in held:
                turn = turn[0] + value[0], turn[1] + value[1]
        elif control != "mover":
            (held.add if value else held.discard)(control)
        rows.append((t, "".join(sorted(held & set(WALK))), turn))
    return rows


def events_script(events):
    script = []
    for event in events:
        if event["kind"] == "relative":
            script.append((event["t"], "giro", (event["dx"], event["dy"])))
        elif event["kind"] in ("key", "button"):
            script.append((event["t"], _NAMES.get(event["key"] or event["button"], event["key"]),
                           event["pressed"]))
    return script


def transitions(script):
    """Só as mudanças de tecla e botão, sem a repetição automática."""
    held, changes = set(), []
    for t, control, value in script:
        if control not in ("giro", "mover") and value != (control in held):
            (held.add if value else held.remove)(control)
            changes.append((t, control, value))
    return changes


def chained(journeys):
    """Posição final sem voltar ao ponto inicial entre as repetições."""
    position, heading = 0, 0.0
    for one in journeys:
        position += one.position * cmath.exp(1j * heading)
        heading += one.heading
    return position


class Error(NamedTuple):
    holds: list  # segundos a mais em cada tecla segurada; None se o número de apertos mudou
    turn: tuple
    position: float  # fração da distância percorrida

    @property
    def mean(self):
        return sum(map(abs, self.holds)) / len(self.holds) if self.holds else math.inf

    @property
    def worst(self):
        return max(map(abs, self.holds)) if self.holds else math.inf


def error_of(actual, ideal):
    same = [key for key, _ in actual.holds] == [key for key, _ in ideal.holds]
    return Error([a - b for (_, a), (_, b) in zip(actual.holds, ideal.holds)] if same else None,
                 (actual.turn[0] - ideal.turn[0], actual.turn[1] - ideal.turn[1]),
                 abs(actual.position - ideal.position) / ideal.distance)


def turn_around(rows, clicks):
    """Giro que apareceu em volta de cada clique, quando ninguém mexia no mouse: (saldo, pico).

    `clicks`: (instante do aperto, instante da soltura).
    """
    result = []
    for down, up in clicks:
        before = [row[2] for row in rows if row[0] <= down - 0.02]
        start = before[-1] if before else (0, 0)
        turns = [(row[2][0] - start[0], row[2][1] - start[1])
                 for row in rows if down - 0.02 < row[0] <= up + 0.07] or [(0, 0)]
        result.append((turns[-1], max(max(abs(dx), abs(dy)) for dx, dy in turns)))
    return result


def position_bound(ideal, seconds):
    """Maior erro de posição se cada aperto e cada pedaço do giro errar no máximo `seconds`.

    Um aperto errado em s desloca velocidade * s; um giro de r radianos atrasado em s, velocidade * s * r.
    """
    return seconds * (len(ideal.holds) + ideal.walked_turn) / ideal.walked


def compare(expected, seen, frames):
    """Devolve (percebidas, puladas, culpa do jogo, a mais).

    `expected`: (rótulo, instante do envio ou None, tempo de que o jogo precisa).
    `seen`: (instante, rótulo). Cada percebida vale para o último envio anterior a ela.
    """
    waiting = {}
    for label, sent, need in expected:
        if sent is not None:
            waiting.setdefault(label, []).append((sent, need))
    hitches = [(a, b) for a, b in zip(frames, frames[1:]) if b - a > HITCH_SECONDS]
    skipped = [label for label, sent, _ in expected if sent is None]
    excused, extra, lost = [], [], []
    for now, label in reversed(seen):
        sent = waiting.get(label, [])
        index = next((i for i in reversed(range(len(sent))) if sent[i][0] <= now), None)
        if index is None:
            extra.append(label)
        else:
            lost += [(label, *step) for step in sent[index + 1:]]
            del sent[index:]
    lost += [(label, *step) for label, sent in waiting.items() for step in sent]
    for label, sent, need in sorted(lost, key=lambda step: step[1]):
        own_fault = any(b - a > need and a < sent + need and b > sent - need for a, b in hitches)
        (excused if own_fault else skipped).append(label)
    return len(seen) - len(extra), skipped, excused, extra


def _names(labels):
    return ", ".join(f"{label} {count}x" for label, count in Counter(labels).items()) or "nenhuma"


def _percents(values):
    return " / ".join(f"{value:.2%}" for value in values)


# Processos


class Process:
    """Filho que responde uma linha por comando. Depois de `limit` segundos é encerrado."""

    def __init__(self, script, *args, limit=70):
        self.process = subprocess.Popen(
            [sys.executable, str(HERE / script), *map(str, args)], text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            env={**os.environ, "QT_QPA_PLATFORM": "windows",  # test_ui.py pede offscreen
                 "PYTHONUTF8": "1"})
        self._watchdog = threading.Timer(limit, self.process.kill)
        self._watchdog.daemon = True
        self._watchdog.start()

    def answer(self):
        line = self.process.stdout.readline().strip()
        assert line, f"o processo {self.process.args[1:]} acabou ou travou antes de responder"
        return line

    def tell(self, command):
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()

    def ask(self, command):
        self.tell(command)
        return json.loads(self.answer())

    def finish(self):
        self.process.communicate("quit\n", timeout=15)
        assert self.process.returncode == 0

    def kill(self):
        self._watchdog.cancel()
        self.process.kill()
        self.process.communicate()


@contextmanager
def processes():
    """Encerra todos os filhos e solta o que tiver ficado apertado."""
    children = []

    def start(*args):
        children.append(Process(*args))
        return children[-1]

    try:
        yield start
    finally:
        for child in children:
            child.kill()
        from encore.inputs import _windows_key_is_down, Output
        output = Output()
        for vk, name in KEYS.items():
            if _windows_key_is_down(vk):
                output.send(Event(0, "key", key=_KEY_NAMES[name]))
        for vk, button in ((1, "left"), (2, "right")):
            if _windows_key_is_down(vk):
                output.send(Event(0, "button", x=CENTER[0], y=CENTER[1], button=button))


@pytest.fixture
def show(capsys):
    with capsys.disabled():
        sys.stdout.reconfigure(encoding="utf-8")  # no log do Windows, o padrão estraga os acentos

    def write(scenario, text):
        with capsys.disabled():
            print(f"\nREGUA: [{scenario}] {text}", end="", flush=True)
    return write


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _run(scenario, repetitions, script, folder, rates):
    """Grava e repete o macro com o Encore de verdade. Devolve os registros de todos os processos."""
    store = Store(folder)
    macro = Profile("Macro", "f" * 32, playback=Playback(count=repetitions))
    store.save_profile(macro)
    store.save_settings(Settings(last_profile=macro.id, countdown=0))
    if scenario == "interface ocupada":
        events = [Event(index / 100, "move", x=index % 500, y=9) for index in range(1000)]
        for index in range(1, 20):
            store.save_profile(Profile(f"Outro {index}", f"{index:032x}", events=events))
    (folder / "roteiro.json").write_text(json.dumps(script), encoding="utf-8")

    with processes() as start:
        games = [start("fake_game.py", "game", *rate, folder / f"jogo{index}.json")
                 for index, rate in enumerate(rates.values())]
        interface = {"PC livre": ["contador"], "interface ocupada": ["ocupada"]}.get(scenario, [])
        host = start("encore_host.py", folder, folder / "encore.json", *interface)
        player = start("fake_game.py", "replay", folder / "roteiro.json", folder / "entrada.json")
        # No jogo que gira pelo cursor, a mesma entrada de novo, sem o Encore, mostra quanto ele varia sozinho.
        again = [start("fake_game.py", "replay", folder / "roteiro.json", folder / f"de novo{index}.json")
                 for index in range(2 if scenario == "cursor preso" else 0)]
        for child in (*games, host, player, *again):
            assert child.answer() == "ready"
        load = []
        if scenario == "PC lotado":
            load = [start("fake_game.py", "burn") for _ in range(os.cpu_count() or 1)]
            for child in load:
                assert child.answer() == "ready"

        assert host.ask("record") == "RECORDING"
        assert player.ask("go") == "done"
        time.sleep(0.3)  # mais que o maior engasgo: os jogos leem tudo antes da próxima volta
        assert host.ask("record") == "IDLE"
        for child in again:
            assert child.ask("go") == "done"
            time.sleep(0.3)
        cpu = host.ask("play")
        assert all(child.process.poll() is None for child in load), "a carga acabou antes da hora"
        for child in load:
            child.kill()
        time.sleep(0.3)
        for child in (*games, host):
            child.finish()
    return (_read(folder / "encore.json"), _read(folder / "entrada.json"), cpu,
            {name: _read(folder / f"jogo{index}.json") for index, name in enumerate(rates)})


class Checks:
    """Junta as falhas, para a régua sair inteira antes de reprovar."""

    def __init__(self):
        self.failures = []

    def __call__(self, ok, text):
        if not ok:
            self.failures.append(text)

    def finish(self):
        assert not self.failures, "o macro não levou o personagem ao mesmo lugar:\n" + "\n".join(self.failures)


class Result(NamedTuple):
    seen: dict  # o registro de cada jogo falso
    changes: list  # as teclas e os botões do macro gravado
    sent_at: dict  # (volta, t do evento) de cada tecla e botão -> instante do envio
    cycles: list  # (começo, fim) de cada volta
    recording: tuple  # (começo, fim) da entrada original
    ideal: Journey
    original: Journey
    played: list
    turns: int  # pacotes de giro enviados pelo Encore


def _measure(scenario, script, folder, rates, show, check, always_turns=False):
    """Roda o cenário e julga o caminho do personagem pelo cronômetro."""
    repetitions = 1 if scenario == "interface ocupada" else 2  # nela as voltas erram igual
    log, source, cpu, seen = _run(scenario, repetitions, script, folder, rates)

    # A gravação
    recorded = events_script(log["events"])
    changes, wanted = transitions(recorded), transitions(script)
    assert changes, ("nada foi gravado: se a captura mudou, ajuste accept_tagged_input "
                     f"em encore_host.py; avisos do app: {log['problems']}")
    missing = Counter(change[1:] for change in wanted) - Counter(change[1:] for change in changes)
    lost = [f"{'apertar' if pressed else 'soltar'} {name}" for name, pressed in missing.elements()]
    show(scenario, f"gravação: esperadas {len(wanted)}, percebidas {len(changes)}, "
                   f"puladas {len(lost)} ({_names(lost)})")
    assert [change[1:] for change in changes] == [change[1:] for change in wanted], (
        f"a gravação perdeu, inventou ou trocou de ordem: {_names(lost)}")

    # A repetição
    *cycles, finished = log["cycles"] or [0]
    assert len(cycles) == repetitions, f"a repetição não terminou; avisos do app: {log['problems']}"
    assert log["sent"], "nenhum envio passou por Output.send: ajuste TimedOutput em encore_host.py"
    length = log["events"][-1]["t"]
    sent_at, late = {}, []
    for now, t, kind in log["sent"]:
        cycle = max((index for index, began in enumerate(cycles) if began <= now), default=0)
        late.append(now - cycles[cycle] - t)
        if kind in ("key", "button"):
            sent_at.setdefault((cycle, t), now)
    drift = [(after - before - length) * 1000 for before, after in zip(cycles, [*cycles[1:], finished])]
    show(scenario, f"atraso máximo por evento {max(late) * 1000:.0f} ms, desvio no fim de cada repetição "
                   f"{' / '.join(f'{value:.0f}' for value in drift)} ms, CPU repetindo {cpu:.1%} de um núcleo")

    # O caminho do personagem
    clock = seen[CLOCK]["rows"]["fila"]
    cycles = list(zip(cycles, [*cycles[1:], math.inf]))
    recording = source["started"], source["finished"] + 0.2
    ideal = journey(path_rows(script, always_turns))
    # O que chegou ao Windows na hora de gravar: é com isto que tudo o mais é comparado.
    original = journey(clock, *recording)
    kept = journey(path_rows(recorded, always_turns))
    played = [journey(clock, *cycle) for cycle in cycles]

    reference = error_of(original, ideal)
    assert reference.holds and reference.turn == (0, 0), (
        f"a entrada do teste não chegou inteira ao Windows, a medida não vale: {reference}")
    limit = position_bound(ideal, POSSIBLE_MEAN)
    show(scenario, f"limite: duração {POSSIBLE_MEAN * 1000:.0f} ms na média e "
                   f"{POSSIBLE_MAX * 1000:.0f} ms no pior aperto, "
                   f"giro exato, posição {limit:.2%}; o processo mínimo fez {reference.mean * 1000:.1f} ms, "
                   f"{reference.worst * 1000:.1f} ms e {reference.position:.2%}")

    def stage(name, errors, limit):
        holds = [abs(value) for error in errors for value in error.holds or [math.inf]]
        show(scenario, f"{name}: duração {sum(holds) / len(holds) * 1000:.1f} ms na média e "
                       f"{max(holds) * 1000:.1f} ms no pior aperto, giro {[error.turn for error in errors]}, "
                       f"posição {_percents(error.position for error in errors)}")
        for index, error in enumerate(errors, 1):
            where = f"{name}, volta {index}"
            check(error.holds is not None, f"{where}: número de apertos de WASD diferente do pedido")
            if error.holds and limit is not None:
                check(error.mean <= POSSIBLE_MEAN, f"{where}: duração errou {error.mean * 1000:.1f} ms na média")
                check(error.worst <= POSSIBLE_MAX, f"{where}: um aperto errou {error.worst * 1000:.1f} ms")
                check(error.position <= limit, f"{where}: posição errou {error.position:.2%}, limite {limit:.2%}")
            check(error.turn == (0, 0), f"{where}: giro errou {error.turn}")

    stage("erro de gravar", [error_of(kept, original)], limit)
    stage("erro de repetir", [error_of(one, kept) for one in played], limit)
    whole = [error_of(one, original) for one in played]
    stage("gravar e repetir", whole, None)
    for index, error in enumerate(whole, 1):  # são duas etapas
        check(error.position <= 2 * limit,
              f"gravar e repetir, volta {index}: posição errou {error.position:.2%}, limite {2 * limit:.2%}")
    apart = max(abs(a.position - b.position) for a in played for b in played) / original.distance
    errors = [error.position for error in whole]
    drifted = abs(chained(played) - chained([original] * repetitions)) / (repetitions * original.distance)
    show(scenario, f"entre repetições: melhor {min(errors):.2%}, pior {max(errors):.2%}, diferença "
                   f"{max(errors) - min(errors):.2%}, maior distância entre duas voltas {apart:.2%}; "
                   f"sem voltar ao início, {drifted:.2%} no fim")
    return Result(seen, changes, sent_at, cycles, recording, ideal, original, played,
                  sum(kind == "relative" for _, _, kind in log["sent"]))


@pytest.mark.parametrize("scenario", ["PC livre", "PC lotado", "interface ocupada"])
def test_character_ends_where_the_macro_took_it(scenario, tmp_path, show):
    check = Checks()
    script, steps = build_macro()
    run = _measure(scenario, script, tmp_path, GAMES, show, check)
    for name, (fps, *_) in GAMES.items():
        if name == CLOCK:
            continue
        game = run.seen[name]
        for reading in ("fila", "estado"):
            expected = [(step.label, run.sent_at.get((cycle, run.changes[step.change][0])), step.need[reading])
                        for cycle in range(len(run.cycles)) for step in steps]
            perceived, skipped, excused, extra = compare(
                expected, [step for step in game["steps"][reading] if step[0] >= run.cycles[0][0]], game["frames"])
            show(scenario, f"{name}, {reading}: esperadas {len(expected)}, percebidas {perceived}, "
                           f"puladas {len(skipped)} ({_names(skipped)}), "
                           f"culpa do jogo {len(excused)} ({_names(excused)}), a mais {_names(extra)}")
            # Clique em lugar errado já aparece como o clique certo pulado.
            phantom = [label for label in extra if not label.startswith("clique")]
            check(not skipped and not phantom and not game["held"][reading],
                  f"{name}, {reading}: pulou {_names(skipped)}; repetiu {_names(phantom)}; "
                  f"ficou apertado: {game['held'][reading]}")
            walks = [journey(game["rows"][reading], *cycle) for cycle in run.cycles]
            total = [error_of(walk, run.original).position for walk in walks]
            frame = [error_of(walk, one).position for walk, one in zip(walks, run.played)]
            show(scenario, f"{name}, {reading}: posição final {_percents(total)}, só do quadro do jogo "
                           f"{_percents(frame)} (até {position_bound(run.ideal, 1 / fps):.2%} sem engasgo)")
    check.finish()


def test_clicks_do_not_turn_a_locked_camera(tmp_path, show):
    """Com a trava de shift, o clique depois do giro não pode puxar nem empurrar o cursor."""
    scenario = "cursor preso"
    check = Checks()
    script = build_locked_macro()
    run = _measure(scenario, script, tmp_path, LOCKED_GAMES, show, check, always_turns=True)
    begun = run.recording[0]
    windows = {"entrada original": [begun + t for t, name, _ in script if name == "esquerdo"]}
    for cycle in range(len(run.cycles)):
        windows[f"volta {cycle + 1}"] = [run.sent_at.get((cycle, t)) for t, name, _ in run.changes
                                         if name == "esquerdo"]
        assert None not in windows[f"volta {cycle + 1}"], "a repetição não enviou todos os cliques"
    for name, reader in ((LOCKED, "gira pelo cursor"), (CLOCK, "gira pelo Raw Input")):
        rows = run.seen[name]["rows"]["fila"]
        for moment, times in windows.items():
            around = turn_around(rows, list(zip(times[::2], times[1::2])))
            nets, peaks = [net for net, _ in around], [peak for _, peak in around]
            show(scenario, f"{reader}, {moment}: giro que sobrou em cada clique {nets}, pico {peaks}")
            if moment == "entrada original":
                assert not any(peaks), f"a entrada do teste já girava nos cliques: {around}"
            check(all(net == (0, 0) for net in nets), f"{reader}, {moment}: o clique girou a câmera {nets}")
            # O macro não mexia no mouse: o possível é zero, mesmo que o empurrão volte depois.
            check(not any(peaks) or any(net != (0, 0) for net in nets),
                  f"{reader}, {moment}: o clique mexeu a câmera até {max(peaks)} e voltou")
    walks = [journey(run.seen[LOCKED]["rows"]["fila"], *moment) for moment in (run.recording, *run.cycles)]
    errors = [error_of(walk, walks[0]) for walk in walks[1:]]
    sources = [_read(tmp_path / f"de novo{index}.json") for index in range(2)]
    alone = [error_of(journey(run.seen[LOCKED]["rows"]["fila"], source["started"], source["finished"] + 0.2),
                      walks[0]) for source in sources]
    show(scenario, f"gira pelo cursor, a mesma entrada de novo sem o Encore: giro {[error.turn for error in alone]}, "
                   f"posição final {_percents(error.position for error in alone)}")
    # Pacotes juntados passariam pela aceleração do ponteiro com outro tamanho.
    show(scenario, f"pacotes de giro enviados pelo Encore: {run.turns} em {len(run.cycles)} voltas, de "
                   f"{sum(name == 'giro' for _, name, _ in script)} na entrada")
    show(scenario, f"gira pelo cursor: giro {[error.turn for error in errors]}, posição final "
                   f"{_percents(error.position for error in errors)}, contra a gravação no mesmo jogo")
    check.finish()


def test_idle_cost_and_recording_with_1000hz_mouse(tmp_path, show):
    Store(tmp_path).save_settings(Settings(countdown=0))
    moves = CONTROL_EVERY * len(CONTROLS) * 4
    with processes() as start:
        backdrop = start("fake_game.py", "game", 60, 0, "direito", tmp_path / "jogo.json")  # recebe os cliques
        host = start("encore_host.py", tmp_path, tmp_path / "encore.json")
        idle = start("fake_game.py", "mouse", 1500, 0, tmp_path / "parado.json")
        busy = start("fake_game.py", "mouse", moves, 1, tmp_path / "gravando.json")
        for child in (backdrop, host, idle, busy):
            assert child.answer() == "ready"

        def inject(child):
            before = host.ask("cpu")
            assert child.ask("go") == "done"
            after = host.ask("cpu")
            return (after[0] - before[0]) / (after[1] - before[1])

        idle_cpu = inject(idle)
        assert host.ask("record") == "RECORDING"
        recording_cpu = inject(busy)
        time.sleep(0.2)
        assert host.ask("record") == "IDLE"
        for child in (backdrop, host):
            child.finish()
    still, sent = _read(tmp_path / "parado.json"), _read(tmp_path / "gravando.json")
    log = _read(tmp_path / "encore.json")
    recorded = [entry for entry in events_script(log["events"]) if entry[1] != "giro"]
    motion = [event for event in log["events"] if event["kind"] in ("move", "relative")]
    show("parado", f"mouse a {1500 / still['seconds']:.0f} Hz: CPU {idle_cpu:.1%} de um núcleo")
    show("mouse rápido", f"gravando a {moves / sent['seconds']:.0f} Hz: CPU {recording_cpu:.1%} de um núcleo, "
                         f"movimentos gravados {len(motion)} de {moves}")
    assert recorded and motion, ("nada foi gravado: se a captura mudou, ajuste accept_tagged_input "
                                 f"em encore_host.py; avisos do app: {log['problems']}")

    expected = [(name, pressed) for _, name, pressed in sent["sent"]]
    got = [(name, pressed) for _, name, pressed in recorded]
    missing = Counter(expected) - Counter(got)
    lost = [f"{'apertar' if pressed else 'soltar'} {name}" for name, pressed in missing.elements()]
    show("mouse rápido", f"esperadas {len(expected)}, percebidas {len(got)}, puladas {len(lost)} ({_names(lost)})")
    assert got == expected, f"a gravação perdeu ou trocou de ordem: {_names(lost)}"
    offsets = [t - now for (t, _, _), (now, _, _) in zip(recorded, sent["sent"])]
    show("mouse rápido", f"atraso máximo por evento {(max(offsets) - min(offsets)) * 1000:.0f} ms "
                         "acima do mais rápido")
