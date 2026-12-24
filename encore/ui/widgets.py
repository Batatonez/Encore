"""Peças da interface."""

from html import escape

from PySide6.QtCore import QElapsedTimer, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QSpinBox, QStyle, QStyledItemDelegate, QVBoxLayout,
)

from encore.ui import style


def format_time(seconds: float, tenths: bool = False) -> str:
    total = int(seconds * 10) if tenths else round(seconds) * 10
    hours, rest = divmod(total, 36000)
    minutes, rest = divmod(rest, 600)
    text = f"{hours}:{minutes:02}" if hours else str(minutes)
    text += f":{rest // 10:02}"
    return f"{text},{rest % 10}" if tenths else text


def restyle(widget, name: str, value) -> None:
    """Troca uma propriedade usada no QSS e reaplica o estilo."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def tip(text: str) -> str:
    """Dica como texto puro: sem isto, o Qt interpreta HTML no nome de um perfil importado."""
    return f"<qt>{escape(text)}</qt>" if text else ""


def line(vertical: bool = False) -> QFrame:
    result = QFrame()
    result.setStyleSheet(f"background: {style.LINE};")
    result.setFixedWidth(1) if vertical else result.setFixedHeight(1)
    return result


def label(text: str = "", role: str = "", size: int = 13) -> QLabel:
    result = QLabel(text)
    result.setTextFormat(Qt.TextFormat.PlainText)
    result.setFont(style.font(size))
    if role:
        result.setProperty("role", role)
    return result


class IconButton(QPushButton):
    def __init__(self, icon: str, tip: str, kind: str = "icon"):
        super().__init__()
        self.by_mouse = False  # verdadeiro só enquanto um clique do mouse é tratado
        self._shown = None
        self.setProperty("kind", kind)
        self.setFont(style.font())
        self.setIconSize(QSize(20, 20))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.show_icon(icon)
        self.set_tip(tip)

    def show_icon(self, name: str, color: str = style.SECONDARY) -> None:
        if (name, color) != self._shown:
            self._shown = (name, color)
            self.setIcon(style.icon(name, color))

    def set_tip(self, text: str) -> None:
        self.setToolTip(tip(text))
        self.setAccessibleName(text)

    def mouseReleaseEvent(self, event) -> None:
        self.by_mouse = True
        try:
            super().mouseReleaseEvent(event)
        finally:
            self.by_mouse = False


class Segmented(QFrame):
    chosen = Signal(object)

    def __init__(self, options: list[tuple[str, object]], name: str):
        super().__init__(objectName="segmented")
        self._values = [value for _, value in options]
        self._group = QButtonGroup(self)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(2)
        for index, (text, _) in enumerate(options):
            button = QPushButton(text, checkable=True)
            button.setFont(style.font())
            button.setAccessibleName(f"{name}: {text}")
            self._group.addButton(button, index)
            row.addWidget(button, 1)
        self._group.idClicked.connect(lambda index: self.chosen.emit(self._values[index]))

    def set_value(self, value) -> None:
        # Um valor fora da lista (velocidade digitada) deixa todos desmarcados.
        self._group.setExclusive(False)
        for index, option in enumerate(self._values):
            self._group.button(index).setChecked(option == value)
        self._group.setExclusive(True)


class Stepper(QFrame):
    changed = Signal(object)

    def __init__(self, name: str, low: float, high: float, step: float = 1,
                 decimals: int = 0, suffix: str = "", width: int = 112):
        super().__init__(objectName="stepper")
        self.setFixedSize(width, 32)
        self.spin = QDoubleSpinBox(decimals=decimals) if decimals else QSpinBox()
        self.spin.setRange(low, high)
        self.spin.setSingleStep(step)
        self.spin.setSuffix(suffix)
        self.spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin.setFont(style.font())
        self.spin.setAccessibleName(name)
        self.spin.installEventFilter(self)
        self.spin.valueChanged.connect(lambda value: self.changed.emit(value))
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 0, 3, 0)
        row.setSpacing(0)
        row.addWidget(self._button("minus", f"Diminuir {name.lower()}", self.spin.stepDown))
        row.addWidget(self.spin, 1)
        row.addWidget(self._button("plus", f"Aumentar {name.lower()}", self.spin.stepUp))

    def _button(self, icon: str, tip: str, action) -> QPushButton:
        button = QPushButton(autoRepeat=True)
        button.setIcon(style.icon(icon))
        button.setIconSize(QSize(16, 16))
        button.setAccessibleName(tip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # as setas do teclado já fazem isso
        button.clicked.connect(lambda: action())
        return button

    def set_value(self, value: float) -> None:
        if self.spin.value() != value:
            self.spin.blockSignals(True)
            self.spin.setValue(value)
            self.spin.blockSignals(False)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == event.Type.FocusIn:
            restyle(self, "focused", "true")
        elif event.type() == event.Type.FocusOut:
            restyle(self, "focused", "false")
        elif event.type() == event.Type.Wheel and not self.spin.hasFocus():
            return True  # rolar a página não muda ajuste
        return False


class Switch(QAbstractButton):
    def __init__(self, name: str):
        super().__init__(checkable=True)
        self.setAccessibleName(name)
        self.setFixedSize(40, 24)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        if self.isEnabled():
            track, knob = (style.ACCENT, style.BG) if on else (style.BORDER, style.TEXT)
        else:
            track, knob = style.LINE, style.DISABLED
        if self.hasFocus():
            painter.setPen(QPen(QColor(style.MUTED if on else style.ACCENT), 2))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(track))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 11, 11)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(knob))
        painter.drawEllipse(QRect(20 if on else 4, 4, 16, 16))


class HotkeyField(QPushButton):
    """Clique, aperte a combinação. Quem captura é o hub, não o Qt."""

    capture = Signal()
    cancel = Signal()

    def __init__(self, name: str):
        super().__init__()
        self._name = name
        self._capturing = False
        self._since_capture = QElapsedTimer()
        self.setFont(style.font())
        self.setFixedWidth(196)
        self.clicked.connect(lambda: (self.cancel if self._capturing else self.capture).emit())

    def show_state(self, text: str, capturing: bool) -> None:
        if self._capturing and not capturing:
            self._since_capture.start()
        self._capturing = capturing
        shown = "Pressione as teclas" if capturing else text or "Definir atalho"
        self.setText(shown)
        self.setToolTip(tip("Esc cancela" if capturing else "Clique para trocar"))
        self.setAccessibleName(f"{self._name}: {shown}")
        restyle(self, "kind", "capture" if capturing else "")

    def keyPressEvent(self, event) -> None:
        # A tecla capturada também chega ao Qt; Espaço não pode reabrir a captura.
        just_ended = self._since_capture.isValid() and self._since_capture.elapsed() < 400
        if not self._capturing and not just_ended:
            super().keyPressEvent(event)

    def focusNextPrevChild(self, forward: bool) -> bool:
        return False if self._capturing else super().focusNextPrevChild(forward)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        if self._capturing:
            self.cancel.emit()


class NameEdit(QLineEdit):
    """Título que vira campo ao receber foco; fora dele, nome longo termina em reticências."""

    def __init__(self):
        super().__init__(objectName="profileName", maxLength=60)
        self._name = ""
        self.setTextMargins(-2, 0, 0, 0)  # alinha com os textos de baixo
        self.setAccessibleName("Nome do perfil")

    def set_name(self, name: str) -> None:
        if name != self._name or not self.hasFocus():
            self._name = name
            self._show()

    def _show(self) -> None:
        text = self._name
        if not self.hasFocus():
            text = self.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, self.width() - 6)
        self.setText(text)
        self.setToolTip(tip("" if text == self._name else self._name))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if not self.hasFocus():
            self._show()

    def focusInEvent(self, event) -> None:
        self.setText(self._name)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)  # emite editingFinished, que salva o nome
        self._show()


class ProfileDelegate(QStyledItemDelegate):
    """Linha da lista: nome à esquerda, duração à direita."""

    def sizeHint(self, option, index) -> QSize:
        return QSize(0, 36)

    def paint(self, painter, option, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        row = option.rect.adjusted(1, 1, -1, -1)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            focused = selected and option.state & QStyle.StateFlag.State_HasFocus
            painter.setPen(QColor(style.ACCENT) if focused else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(style.HOVER if selected else style.RAISED))
            painter.drawRoundedRect(row, 8, 8)
        text = row.adjusted(11, 0, -11, 0)
        align = Qt.AlignmentFlag.AlignVCenter
        painter.setFont(style.font(12))
        painter.setPen(QColor(style.MUTED if enabled else style.DISABLED))
        time = index.data(Qt.ItemDataRole.UserRole + 1)
        painter.drawText(text, align | Qt.AlignmentFlag.AlignRight, time)
        text.setRight(text.right() - painter.fontMetrics().horizontalAdvance(time) - 12)
        painter.setFont(style.font())
        color = style.TEXT if selected else style.SECONDARY
        painter.setPen(QColor(color if enabled else style.DISABLED))
        name = painter.fontMetrics().elidedText(
            index.data(), Qt.TextElideMode.ElideRight, text.width())
        painter.drawText(text, align | Qt.AlignmentFlag.AlignLeft, name)
        painter.restore()


class ConfirmDialog(QDialog):
    def __init__(self, parent, title: str, text: str, action: str):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(360)
        heading = label(title)
        heading.setFont(style.font(15, QFont.Weight.Medium))
        body = label(text, "secondary")
        body.setWordWrap(True)
        cancel, accept = QPushButton("Cancelar"), QPushButton(action)
        for button in (cancel, accept):
            button.setFont(style.font())
        accept.setProperty("kind", "danger")
        cancel.setDefault(True)  # Enter por reflexo não apaga nada
        cancel.setFocus()
        cancel.clicked.connect(self.reject)
        accept.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(accept)
        column = QVBoxLayout(self)
        column.setContentsMargins(20, 20, 20, 16)
        column.setSpacing(8)
        column.addWidget(heading)
        column.addWidget(body)
        column.addSpacing(12)
        column.addLayout(buttons)

    def paintEvent(self, event) -> None:
        paint_window(self)


def paint_window(widget) -> None:
    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QColor(style.BORDER))
    painter.setBrush(QColor(style.BG))
    painter.drawRoundedRect(widget.rect().toRectF().adjusted(0.5, 0.5, -0.5, -0.5), 14, 14)
