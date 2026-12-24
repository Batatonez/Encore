"""Linha do tempo do editor: cada ação é um bloco que se arrasta e se estica."""

import os
from bisect import bisect_left, bisect_right

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QScrollBar, QToolTip, QWidget

from encore.actions import PAUSE_SECONDS, SHORTEST_SECONDS, Action, Timeline
from encore.ui import style
from encore.ui.controller import format_hotkey
from encore.ui.widgets import IconButton, format_time, tip

_BUTTONS = {"left": "esquerdo", "right": "direito", "middle": "do meio",
            "x1": "lateral 1", "x2": "lateral 2"}
_SCROLLS = {"up": "para cima", "down": "para baixo", "side": "para o lado"}

_TRACKS = ("Teclas", "Mouse", "Câmera")
_LEFT, _RIGHT = 84, 20  # margens da área do tempo; a esquerda leva os nomes das trilhas
_RULER, _LANES, _BAR = 30, 112, 14  # alturas
_OPEN_SECONDS = 20.0  # um macro maior que isto abre mostrando só o começo
_MOST_ZOOM = 500.0  # pixels por segundo
_LAST_SECOND = 604800.0
_NUDGE = 0.1
_HOLDS = ("key", "button", "drag")  # o que tem duração para esticar
_STEPS = (0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600, 7200, 21600, 86400)


def format_seconds(value: float) -> str:
    return f"{value:.1f}".replace(".", ",") + " s"


def key_name(key: str) -> str:
    """Nome da tecla gravada: ao contrário dos atalhos, letras chegam como código."""
    if key.startswith("vk:"):
        code = int(key[3:])
        if 0x30 <= code <= 0x39 or 0x41 <= code <= 0x5A:
            return chr(code)
        if os.name == "nt" and 0xBA <= code <= 0xE2:  # pontuação e Ç mudam com o teclado
            from ctypes import windll
            char = windll.user32.MapVirtualKeyW(code, 2) & 0xFFFF
            if char:
                return chr(char).upper()
    if key == "alt_gr":
        return "Alt Gr"
    key = key.removesuffix("_l").removesuffix("_r")
    return "Windows" if key == "cmd" else format_hotkey(key)


def describe(action: Action) -> tuple[str, str, str]:
    """Ícone, texto e detalhe de uma linha."""
    long = action.seconds >= PAUSE_SECONDS
    lasting = f"por {format_seconds(action.seconds)}" if long else ""
    if action.kind == "wait":
        names = [key_name(name) if kind == "key" else f"botão {_BUTTONS[name]}"
                 for kind, name in action.held]
        return "clock", "Esperar", f"segurando {' + '.join(names)}" if names else ""
    if action.kind == "key":
        name = key_name(action.name)
        return "key", f"Segurar {name} {lasting}" if long else (
            name if name.startswith("Tecla ") else f"Tecla {name}"), ""
    if action.kind == "scroll":
        icon = "wheel_down" if action.name == "down" else "wheel_up"
        return (icon if action.name != "side" else "mouse_middle",
                f"Rolar {_SCROLLS[action.name]}", "")
    if action.kind == "move":
        return "move", "Mover o mouse", lasting
    if action.kind == "turn":
        return "turn", "Girar a câmera", lasting
    icon = f"mouse_{action.name}" if action.name in ("left", "right") else "mouse_middle"
    button = _BUTTONS[action.name]
    if action.kind == "drag":
        return "drag", "Arrastar" + ("" if action.name == "left" else f" com o botão {button}"), ""
    place = f"em {action.x}, {action.y}"
    if long:
        return icon, f"Segurar botão {button} {lasting}", place
    return icon, f"Clique {button}", place


class TimelineView(QWidget):
    """Só desenha e recebe o mouse e o teclado: quem edita o macro é o editor."""

    picked = Signal(int)  # -1: nada
    moved = Signal(int, float)
    resized = Signal(int, float)
    erased = Signal()
    marked = Signal()

    def __init__(self):
        super().__init__()
        self._actions: list[Action] = []
        self._timeline = Timeline([])
        # Uma fileira por (inícios, ações): nela nada se cobre, e a busca por tempo é direta.
        self._rows: list[tuple[list[float], list[Action]]] = []
        self._row_of: dict[int, int] = {}
        self._tracks: list[tuple[str, int, int]] = []
        self._waits: tuple[list[float], list[Action]] = ([], [])
        self._selected: set[int] = set()
        self._left = 0.0  # segundo na borda esquerda
        self._zoom = 1.0  # pixels por segundo
        self._length = 1.0
        self._drag: tuple[Action, bool, float, float] | None = None  # ação, borda, limites
        self._grabbed: float | None = None  # x onde o mouse pegou; None pelo teclado
        self._mouse_x = 0.0
        self._preview: tuple[float, float] | None = None  # início e duração enquanto arrasta
        self._hot: tuple[Action, bool] | None = None
        # Ponto (início igual ao fim) ou trecho marcado na régua, e a ponta parada enquanto se marca.
        self.mark: tuple[float, float] | None = None
        self._anchor: float | None = None
        self._ring = False
        self._replaced = False  # os blocos mudaram durante o clique que está chegando
        self._pixmaps = {}

        self.setFixedHeight(_RULER + _LANES + _BAR)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Linha do tempo")
        self.setAccessibleDescription(
            "Setas para cima e para baixo escolhem a ação. Setas para os lados mudam o momento; "
            "com Shift, mudam a duração. Delete apaga")
        self.zoom_out = IconButton("zoom_out", "Afastar (Ctrl + roda do mouse)")
        self.zoom_in = IconButton("zoom_in", "Aproximar (Ctrl + roda do mouse)")
        for button, x, factor in ((self.zoom_out, 15, 1 / 1.6), (self.zoom_in, 45, 1.6)):
            button.setParent(self)
            button.move(x, 0)
            button.setAutoRepeat(True)
            button.clicked.connect(lambda _=False, factor=factor: self._zoom_by(factor))
        self.bar = QScrollBar(Qt.Orientation.Horizontal, self)
        self.bar.setStyleSheet(
            "QScrollBar:horizontal { background: transparent; height: 8px; }"
            f"QScrollBar::handle:horizontal {{ background: {style.BORDER}; border-radius: 3px;"
            " min-width: 24px; margin: 1px 0; }"
            "QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page,"
            "QScrollBar::sub-page { background: transparent; width: 0; }")
        self.bar.valueChanged.connect(self._scrolled)
        self._edge_timer = QTimer(self, interval=30)
        self._edge_timer.timeout.connect(self._drag_past_the_edge)

    # Conteúdo

    def show_timeline(self, timeline: Timeline, fresh: bool = False) -> None:
        self.cancel()
        self._replaced = True
        QTimer.singleShot(0, self, lambda: setattr(self, "_replaced", False))
        self._timeline, self._actions = timeline, timeline.actions
        self._hot = self.mark = None
        self._selected = set()
        lanes: list[list[list]] = [[] for _ in _TRACKS]  # em cada fileira: fim, inícios, ações
        waits: list[Action] = []
        for action in self._actions:
            if action.kind == "wait":
                waits.append(action)
                continue
            track = lanes[0 if action.kind == "key" else 2 if action.kind == "turn" else 1]
            for lane in track:
                if lane[0] <= action.start:
                    break
            else:
                lane = [0.0, [], []]
                track.append(lane)
            lane[0] = action.end
            lane[1].append(action.start)
            lane[2].append(action)
        self._waits = [wait.start for wait in waits], waits
        self._rows, self._tracks = [], []
        for name, track in zip(_TRACKS, lanes):
            self._tracks.append((name, len(self._rows), max(1, len(track))))
            self._rows += [(starts, actions) for _, starts, actions in track] or [([], [])]
        self._row_of = {action.id: row for row, (_, actions) in enumerate(self._rows)
                        for action in actions}
        end = timeline.events[-1].t if timeline.events else 0.0
        self._length = max(1.0, end * 1.04)  # sobra um pouco para arrastar além do fim
        if fresh:
            self._show_start()
        else:
            self._set_view(self._left, self._zoom)

    def select(self, rows: list[int]) -> None:
        self._selected = set(rows)
        if rows:
            self.mark = None
        if self._drag is None and len(rows) == 1:
            action = self._actions[rows[0]]
            if action.end < self._left or action.start > self._left + self._span():
                self._set_view(action.start - self._span() / 4, self._zoom)
        self.update()

    def set_mark(self, start: float, end: float) -> None:
        self.mark = start, end
        self.marked.emit()
        if end < self._left or start > self._left + self._span():
            self._set_view(start - self._span() / 4, self._zoom)
        self.update()

    def commit(self) -> None:
        """Termina o arrasto, ou o ajuste pelas setas, que ainda está em andamento."""
        drag, preview = self._drag, self._preview
        self.cancel()
        if drag is not None and preview is not None:
            action, edge = drag[:2]
            if edge and preview[1] != action.seconds:
                self.resized.emit(action.id, preview[1])
            elif not edge and preview[0] != action.start:
                self.moved.emit(action.id, preview[0])

    def cancel(self) -> None:
        if self._grabbed is not None:
            self.unsetCursor()
        self._drag = self._preview = self._grabbed = self._anchor = None
        self._edge_timer.stop()
        self.update()

    # Tempo e pixels

    def _width(self) -> float:
        return max(1.0, self.width() - _LEFT - _RIGHT)

    def _span(self) -> float:
        return self._width() / self._zoom

    def _x(self, t: float) -> float:
        return _LEFT + (t - self._left) * self._zoom

    def _time(self, x: float) -> float:
        return self._left + (x - _LEFT) / self._zoom

    def _show_start(self) -> None:
        self._set_view(0.0, self._width() / min(self._length, _OPEN_SECONDS))

    def _set_view(self, left: float, zoom: float) -> None:
        whole = min(self._width() / self._length, _MOST_ZOOM)
        self._zoom = max(whole, min(zoom, _MOST_ZOOM))
        hidden = max(0.0, self._length - self._span())
        self._left = max(0.0, min(left, hidden))
        self.zoom_out.setEnabled(self._zoom > whole)
        self.zoom_in.setEnabled(self._zoom < _MOST_ZOOM)
        self.bar.blockSignals(True)
        self.bar.setRange(0, int(min(hidden * self._zoom, 2e9)))
        self.bar.setPageStep(int(self._width()))
        self.bar.setSingleStep(40)
        self.bar.setValue(int(min(self._left * self._zoom, 2e9)))
        self.bar.setVisible(hidden * self._zoom >= 1)
        self.bar.blockSignals(False)
        self.update()

    def _scrolled(self, value: int) -> None:
        self._left = value / self._zoom
        self.update()

    def _zoom_by(self, factor: float, x: float | None = None) -> None:
        """O que está em x não sai do lugar; sem x, vale a ação escolhida ou o meio."""
        if x is None:
            x = _LEFT + self._width() / 2
            if len(self._selected) == 1:
                chosen = self._x(self._actions[next(iter(self._selected))].start)
                if _LEFT <= chosen <= _LEFT + self._width():
                    x = chosen
        t = self._time(x)
        zoom = max(min(self._width() / self._length, _MOST_ZOOM),
                   min(self._zoom * factor, _MOST_ZOOM))
        self._set_view(t - (x - _LEFT) / zoom, zoom)

    def _row_rect(self, row: int) -> QRectF:
        """Faixa que uma fileira ocupa; o bloco fica centrado nela."""
        pitch = _LANES / len(self._rows)
        return QRectF(_LEFT, _RULER + row * pitch, self._width(), pitch)

    def _block(self, action: Action) -> QRectF:
        start, seconds = action.start, action.seconds
        if self._drag is not None and self._drag[0] is action and self._preview is not None:
            start, seconds = self._preview
        row = self._row_rect(self._row_of[action.id])
        height = min(26.0, row.height() - min(4.0, row.height() / 4))
        return QRectF(self._x(start), row.center().y() - height / 2,
                      seconds * self._zoom, height)

    # Desenho

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        right = _LEFT + self._width()
        bottom = _RULER + _LANES
        painter.setFont(style.font(12))
        painter.setPen(QColor(style.SECONDARY if enabled else style.DISABLED))
        for name, first, count in self._tracks:
            area = self._row_rect(first)
            area.setHeight(area.height() * count)
            painter.drawText(QRectF(20, area.top(), _LEFT - 24, area.height()),
                             Qt.AlignmentFlag.AlignVCenter, name)
        painter.save()
        painter.setClipRect(QRectF(_LEFT, 0, self._width(), bottom))
        for wait in (self._actions[id] for id in self._selected if len(self._selected) == 1):
            if wait.kind == "wait":
                painter.fillRect(QRectF(self._x(wait.start), _RULER, wait.seconds * self._zoom,
                                        _LANES), QColor(style.BORDER))
        self._paint_ruler(painter, bottom)
        if self.mark is not None:
            start, end = map(self._x, self.mark)
            fill = QColor(style.ACCENT)
            fill.setAlpha(36)
            painter.fillRect(QRectF(QPointF(start, 0), QPointF(end, bottom)), fill)
        chosen = []
        for row in range(len(self._rows)):
            chosen += self._paint_row(painter, row, right)
        if len(self._selected) == 1:  # aparece mesmo quando divide o pixel com outras
            chosen = [self._actions[id] for id in self._selected if id in self._row_of]
        for action in chosen:
            self._paint_block(painter, action, True)
        for t in set(self.mark or ()):
            painter.fillRect(QRectF(self._x(t) - 1, 0, 2, bottom), QColor(style.ACCENT))
            painter.fillRect(QRectF(self._x(t) - 4, 0, 8, 8), QColor(style.ACCENT))  # alça na régua
        painter.restore()
        painter.setPen(QColor(style.LINE))
        for _, first, _ in self._tracks[1:]:
            y = round(self._row_rect(first).top()) + .5
            painter.drawLine(QPointF(20, y), QPointF(right, y))
        if self._ring and self.hasFocus():
            painter.setPen(QColor(style.ACCENT))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(_LEFT - 2.5, _RULER + .5, self._width() + 5, _LANES - 1), 4, 4)
        if self._preview is not None:
            self._paint_preview(painter, right, bottom)

    def _paint_ruler(self, painter, bottom: float) -> None:
        wanted = 72 / self._zoom
        step = next((step for step in _STEPS if step >= wanted), None)
        if step is None:
            step = _STEPS[-1] * (wanted // _STEPS[-1] + 1)
        number = int(self._left / step)
        for number in range(number, number + int(self._span() / step) + 2):
            x = round(self._x(number * step)) + .5
            painter.setPen(QColor(style.LINE))
            painter.drawLine(QPointF(x, 12), QPointF(x, bottom))
            painter.setPen(QColor(style.MUTED if self.isEnabled() else style.DISABLED))
            painter.drawText(QPointF(x + 5, 21),
                             format_time(number * step + 1e-6, tenths=step < 1))

    def _paint_row(self, painter, row: int, right: float) -> list[Action]:
        """Desenha o que está à vista e devolve os escolhidos, que ficam por cima."""
        starts, actions = self._rows[row]
        chosen = []
        until = self._time(right)
        index = max(0, bisect_right(starts, self._left) - 1)
        while index < len(actions) and starts[index] <= until:
            action = actions[index]
            block = self._block(action)
            if block.width() >= 3:
                index += 1
            else:
                # Pula para a primeira do pixel seguinte. A última das que dividem este pixel
                # é a única que pode ir além dele, porque na fileira nada se cobre.
                following = max(index + 1, bisect_left(starts, self._time(block.left() + 3), index))
                action = actions[following - 1]
                block.setRight(max(block.left() + 2, self._x(action.end)))
                index = following
            if action.id in self._selected:
                chosen.append(action)
            elif block.right() >= _LEFT:
                self._paint_block(painter, action, False, block)
        return chosen

    def _paint_block(self, painter, action: Action, chosen: bool, block: QRectF | None = None) -> None:
        enabled = self.isEnabled()
        block = block or self._block(action)
        if chosen:
            block.setWidth(max(block.width(), 4))
        hot = enabled and self._hot is not None and self._hot[0] is action
        if self._preview is not None and self._drag[0] is action:
            before = QRectF(block)
            before.setLeft(self._x(action.start))
            before.setWidth(max(4, action.seconds * self._zoom))
            painter.setPen(QPen(QColor(style.MUTED), 1, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(before.adjusted(.5, .5, -.5, -.5), 4, 4)
        # Longe das bordas da tela o Qt perde precisão, e o texto tem de ficar à vista.
        block.setLeft(max(block.left(), _LEFT - 8))
        block.setRight(min(block.right(), _LEFT + self._width() + 8))
        wide = block.width() >= 8
        ink = style.BG if chosen else style.TEXT
        if not enabled:
            fill, edge, ink = style.HOVER, style.BORDER, style.DISABLED
        elif chosen:
            fill = edge = style.ACCENT
        elif wide:
            fill, edge = (style.BORDER, style.SECONDARY) if hot else ("#333333", "#6b6b6b")
        else:
            fill = edge = style.TEXT if hot else style.MUTED
        if not wide:
            painter.fillRect(block, QColor(fill))
            return
        painter.setBrush(QColor(fill))
        painter.setPen(QColor(edge))
        painter.drawRoundedRect(block.adjusted(.5, .5, -.5, -.5), 4, 4)
        if block.height() < 14:
            return
        content = QRectF(max(block.left(), _LEFT) + 6, block.top(), 0, block.height())
        content.setRight(min(block.right(), _LEFT + self._width()) - 6)
        if action.kind in _HOLDS and content.width() >= 24 and (chosen or hot) and enabled:  # alça da borda direita
            x = block.right() - 4.5
            painter.setPen(QPen(QColor(ink), 1.5))
            painter.drawLine(QPointF(x, block.center().y() - 4), QPointF(x, block.center().y() + 4))
            content.setRight(content.right() - 4)
        painter.setPen(QColor(ink))
        metrics = painter.fontMetrics()
        if action.kind == "key":
            name = key_name(action.name)
            taken = metrics.horizontalAdvance(name)
            if taken > content.width():
                if taken + 4 <= block.width():
                    painter.drawText(block, Qt.AlignmentFlag.AlignCenter, name)
                return
            painter.drawText(content, Qt.AlignmentFlag.AlignVCenter, name)
        else:
            taken = 16
            if taken + 2 > block.width():
                return
            painter.drawPixmap(QPointF(min(content.left(), block.center().x() - 8), block.center().y() - 8),
                               self._pixmap(describe(action)[0], ink))
        content.setLeft(content.left() + taken + 6)
        seconds = action.seconds
        if self._preview is not None and self._drag[0] is action:
            seconds = self._preview[1]
        text = format_seconds(seconds)
        if seconds >= PAUSE_SECONDS and metrics.horizontalAdvance(text) <= content.width():
            if not chosen and enabled:
                painter.setPen(QColor(style.SECONDARY))
            painter.drawText(content, Qt.AlignmentFlag.AlignVCenter, text)

    def _pixmap(self, name: str, color: str):
        if (name, color) not in self._pixmaps:
            self._pixmaps[name, color] = style.pixmap(name, color, 16)
        return self._pixmaps[name, color]

    def _paint_preview(self, painter, right: float, bottom: float) -> None:
        """O tempo novo, na régua, e uma linha que mostra com o que ele se alinha."""
        start, seconds = self._preview
        edge = self._drag[1]
        x = self._x(start + seconds if edge else start)
        hundredths = round(start * 100)
        text = (f"{seconds:.2f} s".replace(".", ",") if edge else
                f"{format_time(hundredths / 100 + 1e-6, tenths=True)}{hundredths % 10}")
        if _LEFT <= x <= right:
            painter.setPen(QPen(QColor(style.ACCENT), 1, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(x, _RULER - 4), QPointF(x, bottom))
        width = painter.fontMetrics().horizontalAdvance(text) + 16
        pill = QRectF(max(_LEFT, min(x - width / 2, right - width)), 3, width, 22)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(style.ACCENT))
        painter.drawRoundedRect(pill, 6, 6)
        painter.setPen(QColor(style.BG))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)

    # Mouse

    def _hit(self, position: QPointF) -> tuple[Action, bool] | None:
        """A ação sob o mouse e se é a borda direita dela; no vazio, a espera."""
        x, y = position.x(), position.y()
        if not (_LEFT <= x <= _LEFT + self._width() and _RULER <= y < _RULER + _LANES):
            return None
        starts, actions = self._rows[int((y - _RULER) * len(self._rows) / _LANES)]
        last = bisect_right(starts, self._time(x + 4))
        best, distance = None, 5.0
        for action in reversed(actions[max(0, last - 24):last]):
            block = self._block(action)
            stretches = action.kind in _HOLDS
            edge = stretches and x > (block.right() - 6 if block.width() >= 16 else block.right() + 1)
            if action.id in self._selected and edge and x <= block.right() + 6:
                return action, True  # a alça do escolhido ganha do vizinho colado nele
            away = max(block.left() - x, x - block.right(), 0.0)
            if away < distance:
                best, distance = (action, edge), away
        if best is None:
            t = self._time(x)
            index = bisect_right(self._waits[0], t) - 1
            if index >= 0 and self._waits[1][index].end >= t:
                return self._waits[1][index], False
        return best

    def _on_ruler(self, position: QPointF) -> bool:
        return bool(self._actions) and position.y() < _RULER and (
            _LEFT - 4 <= position.x() <= _LEFT + self._width())

    def _mark_edge(self, x: float) -> int | None:
        """A ponta do trecho marcado que está sob o mouse: 0 é o início e 1 o fim."""
        if self.mark is None or self.mark[0] == self.mark[1]:
            return None
        away = [abs(self._x(t) - x) for t in self.mark]
        nearest = away.index(min(away))
        return nearest if away[nearest] <= 6 else None

    def _mark_to(self, x: float) -> None:
        t = max(0.0, min(round(self._time(x), 2), self._timeline.events[-1].t))
        if self._anchor is None:
            self._anchor = t
        self.mark = min(self._anchor, t), max(self._anchor, t)
        self.marked.emit()
        self.update()

    def _begin(self, action: Action, edge: bool, x: float | None) -> None:
        low, high = self._timeline.limits(action.id)
        self._drag, self._grabbed = (action, edge, low, high), x

    def _preview_change(self, change: float) -> None:
        action, edge, low, high = self._drag
        high = min(high, max(_LAST_SECOND, action.end))
        start, seconds = action.start, action.seconds
        if not change:
            self._preview = start, seconds
        elif edge:
            shortest = min(SHORTEST_SECONDS, seconds)
            seconds = max(shortest, min(round(seconds + change, 2), high - start))
        else:
            start = max(low, min(round(start + change, 2), high - seconds))
        self._preview = start, seconds
        self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.commit()
        if self._replaced:
            return  # este clique confirmou outra edição, e o que estava sob o mouse mudou
        if self._on_ruler(event.position()):
            x = event.position().x()
            edge = self._mark_edge(x)
            self._mouse_x = self._grabbed = x
            if edge is None:
                self._mark_to(x)
            else:
                self._anchor = self.mark[1 - edge]
            return
        hit = self._hit(event.position())
        if event.position().y() < _RULER or event.position().x() < _LEFT:
            return
        self._ring = False
        self.picked.emit(hit[0].id if hit else -1)
        if hit and hit[0].kind != "wait":
            self._mouse_x = event.position().x()
            self._begin(*hit, self._mouse_x)

    def _hover(self, position: QPointF) -> None:
        if self._on_ruler(position):
            self._hot = None
            self.setCursor(Qt.CursorShape.PointingHandCursor if self._mark_edge(position.x()) is None
                           else Qt.CursorShape.SizeHorCursor)
            self.update()
            return
        hot = self._hit(position)
        self._hot = None if hot is None or hot[0].kind == "wait" else hot
        self.setCursor(Qt.CursorShape.ArrowCursor if self._hot is None else
                       Qt.CursorShape.SizeHorCursor if self._hot[1] else
                       Qt.CursorShape.OpenHandCursor)
        self.update()

    def mouseMoveEvent(self, event) -> None:
        x = event.position().x()
        if self._grabbed is None:
            self._hover(event.position())
            return
        if not event.buttons() & Qt.MouseButton.LeftButton:
            self.cancel()  # a soltura foi parar em outra janela
            return
        self._mouse_x = x
        if self._anchor is not None:
            if abs(x - self._grabbed) >= 4 or self.mark[0] != self.mark[1]:
                self._mark_to(x)
            self._scroll_past_the_edge(x)
            return
        if self._preview is None:
            if abs(x - self._grabbed) < 4:
                return  # a mão tremeu no clique
            self.setCursor(Qt.CursorShape.SizeHorCursor if self._drag[1]
                           else Qt.CursorShape.ClosedHandCursor)
        self._preview_change((x - self._grabbed) / self._zoom)
        self._scroll_past_the_edge(x)

    def _scroll_past_the_edge(self, x: float) -> None:
        outside = x < _LEFT or x > _LEFT + self._width()
        if outside != self._edge_timer.isActive():
            self._edge_timer.start() if outside else self._edge_timer.stop()

    def _drag_past_the_edge(self) -> None:
        """Com o mouse além da borda, a faixa corre e o bloco vai junto."""
        over = min(0.0, self._mouse_x - _LEFT) or max(0.0, self._mouse_x - _LEFT - self._width())
        before = self._left
        step = max(-24.0, min(over / 2, 24.0)) / self._zoom
        if self._anchor is not None:
            self._set_view(before + step, self._zoom)
            self._mark_to(self._mouse_x)
            return
        self._length = min(max(self._length, self._left + step + self._span()), _LAST_SECOND * 1.1)
        self._set_view(self._left + step, self._zoom)
        self._grabbed -= (self._left - before) * self._zoom
        self._preview_change((self._mouse_x - self._grabbed) / self._zoom)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._grabbed is not None:
            self.commit()
            self._hover(event.position())

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y() or event.angleDelta().x()
        if self._drag is not None or self._anchor is not None or not delta:
            return
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._zoom_by(1.25 ** (delta / 120), event.position().x())
        else:
            self._set_view(self._left - delta * 0.6 / self._zoom, self._zoom)

    def event(self, event) -> bool:
        if event.type() in (QEvent.Type.UngrabMouse, QEvent.Type.Hide) and self._grabbed is not None:
            self.cancel()
        if event.type() == QEvent.Type.ToolTip:
            hit = self._hit(QPointF(event.pos())) if self._drag is None else None
            if self._on_ruler(QPointF(event.pos())) and self._anchor is None:
                QToolTip.showText(event.globalPos(), tip(
                    "Clique para escolher um ponto. Arraste para marcar um trecho"), self)
            elif hit is None:
                QToolTip.hideText()
            else:
                _, text, detail = describe(hit[0])
                if hit[0].kind == "wait":
                    text += f" {format_seconds(hit[0].seconds)}"
                QToolTip.showText(event.globalPos(), tip(", ".join(part for part in (
                    text, detail, f"aos {format_time(hit[0].start, tenths=True)}") if part)), self)
            return True
        return super().event(event)

    def leaveEvent(self, event) -> None:
        if self._hot is not None and self._grabbed is None:
            self._hot = None
            self.update()

    # Teclado

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if self._grabbed is not None:
            if key == Qt.Key.Key_Escape:
                self.cancel()
            return
        side = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(key)
        if side is None:
            self.commit()
        chosen = self._actions[next(iter(self._selected))] if len(self._selected) == 1 else None
        if side is not None:
            edge = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            if chosen is None or chosen.kind == "wait" or edge and chosen.kind not in _HOLDS:
                return
            if self._drag is None or self._drag[1] != edge:
                self.commit()
                # O que foi confirmado agora trocou a lista de ações.
                chosen = self._actions[next(iter(self._selected))]
                self._begin(chosen, edge, None)
            start, seconds = self._preview or (chosen.start, chosen.seconds)
            done = seconds - chosen.seconds if edge else start - chosen.start
            self._preview_change(done + side * _NUDGE)
            at = self._preview[0] + (self._preview[1] if edge else 0)
            self._length = max(self._length, at * 1.04)
            if not self._left <= at <= self._left + self._span():
                self._set_view(at - self._span() / 2, self._zoom)
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self._actions:
            row = chosen.id + (1 if key == Qt.Key.Key_Down else -1) if chosen else 0
            self.picked.emit(max(0, min(row, len(self._actions) - 1)))
        elif key == Qt.Key.Key_Delete:
            self.erased.emit()
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self._zoom_by(1.6)
        elif key == Qt.Key.Key_Minus:
            self._zoom_by(1 / 1.6)
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event) -> None:
        # Segurar a seta vira uma edição só, com um só desfazer.
        if not event.isAutoRepeat() and self._grabbed is None and event.key() in (
                Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.commit()

    def focusInEvent(self, event) -> None:
        self._ring = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        # Perder o foco com o botão apertado é perder o mouse para outra janela.
        self.cancel() if self._grabbed is not None else self.commit()
        super().focusOutEvent(event)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.EnabledChange and not self.isEnabled():
            self.cancel()
        super().changeEvent(event)

    def resizeEvent(self, event) -> None:
        self.bar.setGeometry(_LEFT, _RULER + _LANES + 5, int(self._width()), 8)
        if event.size().width() != event.oldSize().width():
            self._show_start()
