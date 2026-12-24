"""Editor de ações: o que o macro faz numa linha do tempo e numa lista, com desfazer."""

from PySide6.QtCore import (
    QAbstractListModel, QEvent, QModelIndex, QRect, QSize, Qt, QTimer, Signal,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QDoubleSpinBox, QHBoxLayout, QListView, QPushButton, QScrollArea, QStyle,
    QStyledItemDelegate, QToolTip, QVBoxLayout, QWidget,
)

from encore.actions import SHORTEST_SECONDS, Action, Timeline
from encore.model import Event, Profile
from encore.ui import style
from encore.ui.controller import MAX_EVENTS, Controller
from encore.ui.timeline import TimelineView, describe, format_seconds
from encore.ui.widgets import format_time, label, line, tip

ROW_HEIGHT = 40
_UNDO_EVENTS = 2_000_000  # soma dos macros guardados para desfazer: limita a memória
_ICON, _DETAIL, _TIME, _FIELD, _LEAD = range(Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 5)


def _has_field(action: Action) -> bool:
    """O tempo muda na própria linha: esperas e o que fica apertado de forma perceptível."""
    return action.kind == "wait" or describe(action)[1].startswith("Segurar")


class ActionModel(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.actions: list[Action] = []

    def show_actions(self, actions: list[Action]) -> None:
        self.beginResetModel()
        self.actions = actions
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.actions)

    def flags(self, index) -> Qt.ItemFlag:
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.isValid() and _has_field(self.actions[index.row()]):
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        action = self.actions[index.row()]
        if role == _FIELD:
            return format_seconds(action.seconds) if _has_field(action) else ""
        if role == _LEAD:  # o que vem antes do campo de tempo, que já mostra a duração
            text = describe(action)[1]
            return text.removesuffix(f" {format_seconds(action.seconds)}") if _has_field(action) else text
        if role == _TIME:
            return format_time(action.start, tenths=True)
        if role in (_ICON, _DETAIL, Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            icon, text, detail = describe(action)
            if role == _ICON:
                return icon
            if role == _DETAIL:
                return detail
            if role == Qt.ItemDataRole.DisplayRole:
                return text
            if action.kind == "wait":
                text += f" {format_seconds(action.seconds)}"
            return ", ".join(part for part in (
                text, detail, f"aos {format_time(action.start, tenths=True)}") if part)
        return None


def _trash_rect(row: QRect) -> QRect:
    return QRect(row.right() - 45, row.top() + 5, 30, 30)


def _field_rect(row: QRect, lead: str = "Esperar") -> QRect:
    before = QFontMetrics(style.font()).horizontalAdvance(lead)
    return QRect(row.left() + 116 + before + 12, row.top() + 6, 72, 28)


class ActionDelegate(QStyledItemDelegate):
    """Linha: momento, ícone, texto, campo de tempo e o botão de apagar."""

    retimed = Signal(int, float)

    def __init__(self, parent):
        super().__init__(parent)
        self._pixmaps = {}
        self.hot = QModelIndex()  # linha com o mouse em cima do botão de apagar

    def _pixmap(self, painter, rect: QRect, name: str, color: str, size: int = 20) -> None:
        # Desenhar o SVG a cada linha pesaria na rolagem.
        found = self._pixmaps.get((name, color, size))
        if found is None:
            found = self._pixmaps[name, color, size] = style.pixmap(name, color, size)
        painter.drawPixmap(rect.x() + (rect.width() - size) // 2,
                           rect.y() + (rect.height() - size) // 2, found)

    def sizeHint(self, option, index) -> QSize:
        return QSize(0, ROW_HEIGHT)

    def paint(self, painter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        state = option.state
        enabled = bool(state & QStyle.StateFlag.State_Enabled)
        selected = bool(state & QStyle.StateFlag.State_Selected)
        hover = enabled and bool(state & QStyle.StateFlag.State_MouseOver)
        focused = bool(state & QStyle.StateFlag.State_HasFocus)
        row = option.rect
        if selected or hover or focused:
            painter.setPen(QColor(style.ACCENT) if focused else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(style.HOVER) if selected else
                             QColor(style.RAISED) if hover else Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(row.adjusted(8, 1, -9, -2), 8, 8)

        def color(name: str) -> str:
            return name if enabled else style.DISABLED

        align = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        painter.setFont(style.font(12))
        painter.setPen(QColor(color(style.MUTED)))
        painter.drawText(row.adjusted(20, 0, 0, 0), align, index.data(_TIME))
        self._pixmap(painter, QRect(row.left() + 84, row.top(), 20, ROW_HEIGHT),
                     index.data(_ICON), color(style.SECONDARY))

        trash = _trash_rect(row)
        text = row.adjusted(116, 0, 0, 0)
        text.setRight(trash.left() - 12)
        painter.setFont(style.font())
        painter.setPen(QColor(color(style.TEXT)))
        lead, seconds = index.data(_LEAD), index.data(_FIELD)
        painter.drawText(text, align, lead)
        if seconds:
            field = _field_rect(row, lead)
            painter.setPen(QColor(style.BORDER if enabled else style.LINE))
            painter.setBrush(QColor(style.RAISED))
            painter.drawRoundedRect(field.toRectF().adjusted(.5, .5, -.5, -.5), 6, 6)
            painter.setPen(QColor(color(style.TEXT)))
            painter.drawText(field, Qt.AlignmentFlag.AlignCenter, seconds)
            text.setLeft(field.right() + 12)
        else:
            text.setLeft(text.left() + painter.fontMetrics().horizontalAdvance(lead) + 12)
        painter.setFont(style.font(12))
        painter.setPen(QColor(color(style.MUTED)))
        painter.drawText(text, align, painter.fontMetrics().elidedText(
            index.data(_DETAIL), Qt.TextElideMode.ElideRight, text.width()))

        hot = enabled and self.hot == index
        if hot:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(style.LINE))
            painter.drawRoundedRect(trash, 8, 8)
        self._pixmap(painter, trash, "trash", color(
            style.RED_TEXT if hot else style.SECONDARY if hover or selected else style.MUTED), 18)
        painter.restore()

    def createEditor(self, parent, option, index) -> QDoubleSpinBox:
        field = QDoubleSpinBox(parent, objectName="waitField", decimals=1)
        field.setRange(0.1, 604800)
        field.setSingleStep(0.5)
        field.setSuffix(" s")
        field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        field.setAlignment(Qt.AlignmentFlag.AlignCenter)
        field.setFont(style.font())
        field.setAccessibleName("Duração em segundos")
        return field

    def updateEditorGeometry(self, editor, option, index) -> None:
        editor.setGeometry(_field_rect(option.rect, index.data(_LEAD)))

    def setEditorData(self, editor, index) -> None:
        editor.setValue(index.model().actions[index.row()].seconds)
        editor.setProperty("shown", editor.value())

    def setModelData(self, editor, model, index) -> None:
        editor.interpretText()
        # Compara com o que a tela mostrava: abrir e sair sem mexer não arredonda o macro.
        if editor.value() != editor.property("shown"):
            if editor.hasFocus():
                self.parent().setFocus()  # a lista é refeita e o campo some com o foco
            self.retimed.emit(index.row(), editor.value())

    def helpEvent(self, event, view, option, index) -> bool:
        if index.isValid() and _trash_rect(option.rect).contains(event.pos()):
            QToolTip.showText(event.globalPos(), tip("Apagar"), view)
        elif index.data(_FIELD) and _field_rect(option.rect, index.data(_LEAD)).contains(event.pos()):
            QToolTip.showText(event.globalPos(), tip("Clique para mudar o tempo"), view)
        else:
            QToolTip.hideText()
        return True


class ActionList(QListView):
    erased = Signal(list)

    def __init__(self):
        super().__init__()
        self._pressed: int | None = None  # linha da lixeira apertada; -1 é um clique ignorado
        self.shifted = False  # as linhas mudaram de lugar durante o clique que está chegando
        self.setItemDelegate(ActionDelegate(self))
        self.setUniformItemSizes(True)  # sem isto, o Qt mede linha por linha
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed
                             | QAbstractItemView.EditTrigger.DoubleClicked)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName("Ações do macro")
        self.setAccessibleDescription("Delete apaga. Enter muda a duração")

    def selected_rows(self) -> list[int]:
        return [row for part in self.selectionModel().selection()
                for row in range(part.top(), part.bottom() + 1)]

    def _on_trash(self, position) -> QModelIndex:
        index = self.indexAt(position)
        inside = index.isValid() and _trash_rect(self.visualRect(index)).contains(position)
        return index if inside else QModelIndex()

    def _set_hot(self, index: QModelIndex) -> None:
        delegate = self.itemDelegate()
        if delegate.hot != index:
            delegate.hot = index
            self.viewport().update()

    def mouseMoveEvent(self, event) -> None:
        self._set_hot(self._on_trash(event.position().toPoint()))
        if self._pressed is None:
            super().mouseMoveEvent(event)

    def viewportEvent(self, event) -> bool:
        if event.type() == QEvent.Type.Leave:
            self._set_hot(QModelIndex())
        return super().viewportEvent(event)

    def mousePressEvent(self, event) -> None:
        # Clicar fora do campo confirma o tempo antes de este clique chegar.
        if self.shifted:
            self._pressed = -1
            return
        position = event.position().toPoint()
        index = self.indexAt(position)
        if event.button() == Qt.MouseButton.LeftButton and index.isValid():
            if self._on_trash(position).isValid():
                self._pressed = index.row()
                return
            if (index.data(_FIELD)
                    and _field_rect(self.visualRect(index), index.data(_LEAD)).contains(position)
                    and event.modifiers() == Qt.KeyboardModifier.NoModifier):
                self.setCurrentIndex(index)
                self.edit(index)
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        pressed, self._pressed = self._pressed, None
        if pressed is None:
            super().mouseReleaseEvent(event)
        elif pressed >= 0 and self._on_trash(event.position().toPoint()).row() == pressed:
            rows = self.selected_rows()
            self.erased.emit(rows if pressed in rows else [pressed])

    def mouseDoubleClickEvent(self, event) -> None:
        if not self._on_trash(event.position().toPoint()).isValid():
            super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        if self.state() == QAbstractItemView.State.EditingState:
            return  # sobra do campo de tempo, como o Enter que confirma
        if event.key() == Qt.Key.Key_Delete:
            rows = self.selected_rows()
            if rows:
                self.erased.emit(rows)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self.currentIndex().data(_FIELD):
                self.edit(self.currentIndex())
        else:
            super().keyPressEvent(event)

    def keyboardSearch(self, search: str) -> None:
        pass  # procurar por letra percorreria o macro inteiro a cada tecla


class Editor(QWidget):
    closed = Signal()

    def __init__(self, controller: Controller):
        super().__init__()
        self.controller = controller
        self._profile: Profile | None = None  # None com o editor fechado
        self._events: list[Event] = []  # a lista que o perfil tinha na última edição daqui
        self._timeline = Timeline([])
        self._undo: list[tuple[list[Event], int]] = []

        self.back_button = QPushButton("Voltar")
        self.back_button.setIcon(style.icon("back"))
        self.back_button.clicked.connect(lambda: self.close_profile())
        self.undo_button = QPushButton("Desfazer")
        self.undo_button.setIcon(style.icon("undo"))
        self.undo_button.setToolTip(tip("Desfazer (Ctrl + Z)"))
        self.undo_button.clicked.connect(lambda: self.undo())
        for button in (self.back_button, self.undo_button):
            button.setFont(style.font())
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        QShortcut(QKeySequence.StandardKey.Undo, self, self.undo)
        self.title = label("Ações do macro")
        self.title.setFont(style.font(weight=QFont.Weight.Medium))
        self.caption = label(role="muted", size=12)
        self.caption.setWordWrap(True)  # com letra grande, o texto não pode alargar o editor

        self.model = ActionModel(self)
        self.list = ActionList()
        self.list.setModel(self.model)
        self.list.erased.connect(self._erase)
        self.list.itemDelegate().retimed.connect(self._retime)
        self.list.setMinimumHeight(3 * ROW_HEIGHT)
        self.timeline = TimelineView()
        self.timeline.picked.connect(self._pick)
        self.timeline.moved.connect(self._move)
        self.timeline.resized.connect(self._resize)
        self.timeline.erased.connect(self._erase_selected)
        self.timeline.marked.connect(self._marked)
        controller.about_to_play.connect(self.commit)
        self.play_button = QPushButton("Tocar daqui")
        self.play_button.setIcon(style.icon("play", style.TEXT))
        self.play_button.setToolTip(tip("Toca uma vez, daqui até o fim do macro"))
        self.play_button.clicked.connect(lambda: self._play_from())
        self.section_button = QPushButton("Regravar trecho")
        self.section_button.setIcon(style.icon("record", style.RED))
        self.section_button.setToolTip(tip(
            "O macro toca até o início do trecho, e daí em diante você grava de novo"))
        self.section_button.clicked.connect(lambda: self._record_section())
        self.section_text = label(role="muted", size=12)
        self.section_text.setWordWrap(True)
        self.list.selectionModel().selectionChanged.connect(self._selection_changed)

        header = QHBoxLayout()
        header.setContentsMargins(12, 8, 12, 8)
        header.setSpacing(12)
        header.addWidget(self.back_button)
        header.addWidget(self.title, 1)
        header.addWidget(self.undo_button)
        section = QHBoxLayout()
        section.setContentsMargins(20, 4, 20, 0)
        section.setSpacing(8)
        for button in (self.play_button, self.section_button):
            button.setFont(style.font())
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            section.addWidget(button)
        section.addSpacing(4)
        section.addWidget(self.section_text, 1)
        hint = QHBoxLayout()
        hint.setContentsMargins(20, 8, 20, 4)
        hint.addWidget(self.caption)
        body = QWidget()
        inside = QVBoxLayout(body)
        inside.setContentsMargins(0, 8, 0, 8)
        inside.setSpacing(0)
        inside.addWidget(self.timeline)
        inside.addLayout(section)
        inside.addLayout(hint)
        inside.addWidget(self.list, 1)
        # Só rola numa tela baixa, onde a linha do tempo e três linhas da lista não cabem.
        area = QScrollArea(widgetResizable=True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        area.setWidget(body)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addLayout(header)
        column.addWidget(line())
        column.addWidget(area, 1)

    def open_profile(self, profile: Profile) -> None:
        self._profile = profile
        self._undo.clear()
        self._show(profile.events, 0, fresh=True)
        self.list.scrollToTop()
        self.list.clearSelection()  # nada a apagar antes de a pessoa escolher
        self.list.setFocus()

    def close_profile(self) -> None:
        if self._profile is None:
            return
        self.commit()
        self._profile = None
        self._undo.clear()
        self._show([], 0)
        self.controller.save_pending()
        self.closed.emit()

    def sync(self) -> None:
        """Fecha se o perfil na tela, ou o macro dele, já não é o que está aberto aqui."""
        if self._profile is not None and (self.controller.current is not self._profile
                                          or self._profile.events is not self._events):
            self.timeline.cancel()
            self.close_profile()

    def commit(self) -> None:
        """Aplica o tempo que ainda está sendo digitado, ou o arrasto em andamento."""
        self.timeline.commit()
        delegate = self.list.itemDelegate()
        for field in self.list.viewport().findChildren(QDoubleSpinBox):
            if not field.isHidden():
                delegate.commitData.emit(field)
                delegate.closeEditor.emit(field)

    def undo(self) -> None:
        if self._undo:
            events, row = self._undo.pop()
            self._show(events, row)
            self.controller.set_events(self._profile, events)

    def _pick(self, row: int) -> None:
        if row < 0:
            self.timeline.mark = None
            self.list.clearSelection()
            self._show_section()
        else:
            self.list.setCurrentIndex(self.model.index(row))

    def _selection_changed(self) -> None:
        self.timeline.select(self.list.selected_rows())
        self._show_caption()
        self._show_section()

    def _marked(self) -> None:
        self.list.clearSelection()
        self._show_section()

    def _section(self) -> tuple[float, float] | None:
        """O que foi marcado na régua ou, sem isso, o que as ações escolhidas ocupam."""
        chosen = [self._timeline.actions[row] for row in self.list.selected_rows()]
        if self.timeline.mark is not None or not chosen:
            return self.timeline.mark
        return min(a.start for a in chosen), max(a.end for a in chosen)

    def _show_section(self) -> None:
        section = self._section()
        start, end = section or (0.0, 0.0)
        long = end - start >= SHORTEST_SECONDS
        self.play_button.setEnabled(section is not None and start < self._events[-1].t)
        self.section_button.setEnabled(long)
        if section is None:
            text = "Arraste na régua para marcar um trecho" if self._events else ""
        elif long:
            text = (f"De {format_time(start, tenths=True)} a {format_time(end, tenths=True)} "
                    f"({format_seconds(end - start)})")
        else:
            text = f"Em {format_time(start, tenths=True)}. Arraste na régua para marcar um trecho"
        self.section_text.setText(text)

    def _play_from(self) -> None:
        start, _ = self._section()
        self.controller.play_from(start)

    def _record_section(self) -> None:
        start, end = self._section()
        self.controller.record_section(
            start, end, lambda events, stop: self._put_section(events, start, stop))

    def _put_section(self, events: list[Event], start: float, end: float) -> None:
        def first(timeline: Timeline) -> int:
            return next((a.id for a in timeline.actions if a.end > start), 0)

        timeline = Timeline(events)
        self._change(timeline, first(timeline), first(self._timeline))
        if self._timeline is timeline:
            self.timeline.set_mark(start, end)  # para conferir com Tocar daqui
            self.controller.notice.emit("Trecho regravado. Desfazer traz o anterior de volta", False)

    def _erase_selected(self) -> None:
        rows = self.list.selected_rows()
        if rows:
            self._erase(rows)

    def _erase(self, rows: list[int]) -> None:
        self._change(self._timeline.without(rows), min(rows), min(rows))

    def _move(self, row: int, start: float) -> None:
        self._change(*self._timeline.moved(row, start), row)
        self._ignore_click()

    def _resize(self, row: int, seconds: float) -> None:
        self._change(*self._timeline.resized(row, seconds), row)
        self._ignore_click()

    def _ignore_click(self) -> None:
        """O clique que confirmou uma edição encontraria outra linha no lugar da que se vê."""
        self.list.shifted = True
        QTimer.singleShot(0, self, lambda: setattr(self.list, "shifted", False))

    def _retime(self, row: int, seconds: float) -> None:
        def layout():
            return [a.kind for a in self._timeline.actions], self.list.verticalScrollBar().value()

        before = layout()
        edited = row
        waiting = self._timeline.actions[row].kind == "wait"
        if waiting:
            timeline = self._timeline.with_wait(row, seconds)
        else:
            timeline, row = self._timeline.resized(row, seconds)
        self._change(timeline, row, edited)
        if layout() != before:
            if waiting:
                self.list.clearSelection()  # a espera sumiu: Delete não pode cair na vizinha
            self._ignore_click()
        if not waiting and timeline.actions[row].seconds < seconds - 0.05:
            self.controller.notice.emit(
                "A duração parou onde a mesma tecla ou o mesmo botão é apertado de novo", False)

    def _change(self, timeline: Timeline, row: int, before: int) -> None:
        """row é a linha da ação depois da edição; before, a de antes, que o desfazer escolhe."""
        if self._profile.events is not self._events or not any(
                profile is self._profile for profile in self.controller.profiles):
            return  # uma gravação trocou o macro, ou o perfil foi excluído
        if len(timeline.events) > MAX_EVENTS:  # o perfil não abriria mais
            self.controller.notice.emit(
                "A mudança não foi feita: o macro passaria do tamanho máximo. "
                "Apague outra ação antes", True)
            return
        self._undo.append((self._events, before))
        while len(self._undo) > 1 and sum(len(events) for events, _ in self._undo) > _UNDO_EVENTS:
            del self._undo[0]
        self._show(timeline.events, row, timeline)
        self.controller.set_events(self._profile, timeline.events)

    def _show(self, events: list[Event], row: int, timeline: Timeline | None = None,
              fresh: bool = False) -> None:
        self._events = events
        self._timeline = timeline or Timeline(events)
        self.timeline.show_timeline(self._timeline, fresh)
        self.model.show_actions(self._timeline.actions)
        self.undo_button.setEnabled(bool(self._undo))
        index = self.model.index(min(row, self.model.rowCount() - 1))
        if index.isValid():
            self.list.setCurrentIndex(index)
        self._show_caption()
        self._show_section()

    def _show_caption(self) -> None:
        count = self.model.rowCount()
        chosen = sum(part.height() for part in self.list.selectionModel().selection())
        if not count:
            text = "O perfil ficou vazio. Desfazer traz as ações de volta"
        elif chosen > 1:
            text = f"{chosen:,} ações selecionadas. Delete apaga todas".replace(",", ".")
        else:
            total = f"{count:,}".replace(",", ".")
            text = (f"{total} {'ação' if count == 1 else 'ações'}. "
                    "Arraste um bloco para mudar o momento, ou a borda direita para a duração")
        self.caption.setText(text)
