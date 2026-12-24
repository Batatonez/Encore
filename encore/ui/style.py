"""Cores, fonte, ícones e folha de estilo da interface."""

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# Preto, cinza neutro e branco. Vermelho só para gravar e para confirmar o que apaga.
BG = "#0a0a0a"
RAISED = "#171717"
HOVER = "#242424"
LINE = "#292929"
BORDER = "#404040"
TEXT = "#f5f5f5"
SECONDARY = "#b8b8b8"
MUTED = "#949494"
DISABLED = "#6b6b6b"
ACCENT = "#ffffff"
ACCENT_HOVER = "#d6d6d6"
RED = "#e5484d"
RED_TEXT = "#ff6b70"
RED_FILL = "#c93a40"
RED_FILL_HOVER = "#b03036"

# Grade de 20 px, traço de 1,5. "C" é trocado pela cor na hora de desenhar.
_ICONS = {
    "record": '<circle cx="10" cy="10" r="5.5" fill="C" stroke="none"/>',
    "stop": '<rect x="5" y="5" width="10" height="10" rx="1.5" fill="C" stroke="none"/>',
    "play": '<path d="M6.5 4.6v10.8L15.5 10z" fill="C"/>',
    "down": '<path d="M5.5 8l4.5 4.5L14.5 8"/>',
    "up": '<path d="M5.5 12L10 7.5 14.5 12"/>',
    "minus": '<path d="M5 10h10"/>',
    "plus": '<path d="M5 10h10M10 5v10"/>',
    "close": '<path d="M5.5 5.500l9 9M14.5 5.500l-9 9"/>',
    "rename": '<path d="M4 16l.8-3.300L13 4.500l2.5 2.5-8.2 8.200zM11.3 6.200l2.5 2.5"/>',
    "copy": '<rect x="7.5" y="7.5" width="8.5" height="8.5" rx="1.5"/>'
            '<path d="M12.5 7.500V5.500A1.5 1.5 0 0 0 11 4H5.500A1.5 1.5 0 0 0 4 5.500V11'
            'a1.5 1.5 0 0 0 1.5 1.500h2"/>',
    "trash": '<path d="M4 6h12M8 6V4h4v2M5.5 6l.7 10h7.600l.7-10M8.5 9v4M11.5 9v4"/>',
    "import": '<path d="M10 3.500v8.500M6.5 8.500L10 12l3.5-3.500M4 12.500V16h12v-3.5"/>',
    "export": '<path d="M10 12V3.500M6.5 7L10 3.5 13.5 7M4 12.500V16h12v-3.5"/>',
    "alert": '<circle cx="10" cy="10" r="7" fill="C"/>'
             f'<path stroke="{BG}" d="M10 6.500v4.200M10 13.200v.3"/>',
    "back": '<path d="M12 5.500L7.5 10l4.5 4.500"/>',
    "undo": '<path d="M7.5 4.500L4 8l3.5 3.500M4 8h7.500a4 4 0 0 1 0 8H8"/>',
    "list": '<path d="M8 5.500h8M8 10h8M8 14.500h8M4 5.500h.8M4 10h.8M4 14.500h.8"/>',
    "zoom_in": '<circle cx="9" cy="9" r="5.5"/><path d="M13 13l3.5 3.500M6.5 9h5M9 6.500v5"/>',
    "zoom_out": '<circle cx="9" cy="9" r="5.5"/><path d="M13 13l3.5 3.500M6.5 9h5"/>',
    "clock": '<circle cx="10" cy="10" r="6.5"/><path d="M10 6.500V10l2.5 1.500"/>',
    "key": '<rect x="3.5" y="3.5" width="13" height="13" rx="3"/><path d="M7.5 13h5"/>',
    "move": '<path d="M5 3.500l10.5 4.800-4.500 1.700-1.700 4.500z"/>',
    "drag": '<path d="M9 8l7 3-3 1.200L11.800 15zM3.500 3.500h4M3.500 3.500v4M3.500 3.500L7 7"/>',
    "turn": '<path d="M15.500 7A6.500 6.500 0 1 0 16.500 10.500M15.800 3.500V7h-3.500"/>',
    "mouse_left": '<rect x="5.5" y="3" width="9" height="14" rx="4.5"/>'
                  '<path d="M10 3v5.500H5.500V7.500A4.500 4.500 0 0 1 10 3z" fill="C"/>',
    "mouse_right": '<rect x="5.5" y="3" width="9" height="14" rx="4.5"/>'
                  '<path d="M10 3v5.500h4.500V7.500A4.500 4.500 0 0 0 10 3z" fill="C"/>',
    "mouse_middle": '<rect x="5.5" y="3" width="9" height="14" rx="4.5"/><path d="M10 6v3"/>',
    "wheel_up": '<path d="M10 16V4.500M5.500 9L10 4.500 14.500 9"/>',
    "wheel_down": '<path d="M10 4v11.500M5.500 11l4.500 4.500 4.500-4.500"/>',
    "info": '<circle cx="10" cy="10" r="6.5"/><path d="M10 9.300v4.200M10 6.500v.3"/>',
}


def _draw(svg: str, size: int) -> QPixmap:
    ratio = 3  # sobra resolução para telas com escala de até 300%
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(pixmap.rect()))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def pixmap(name: str, color: str, size: int = 20) -> QPixmap:
    body = _ICONS[name].replace('"C"', f'"{color}"')
    return _draw(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="none" '
        f'stroke="{color}" stroke-width="1.5" stroke-linecap="round" '
        f'stroke-linejoin="round">{body}</svg>', size)


def icon(name: str, color: str = SECONDARY) -> QIcon:
    result = QIcon(pixmap(name, color))
    result.addPixmap(pixmap(name, DISABLED), QIcon.Mode.Disabled)
    return result


def logo(size: int = 24) -> QPixmap:
    """Os três traços escalonados do Encore, na cor TEXT."""
    return _draw(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{TEXT}" stroke-width="3">'
        '<path d="M3.5 5V11.5h2V19 M10.5 5V11.5h2V19 M17.5 5V11.5h2V19"/>'
        '</svg>', size)


def font(size: int = 13, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    result = QFont()
    # "Inter" só existe para quem desenvolve fora do Windows.
    result.setFamilies(["Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI", "Inter"])
    result.setPixelSize(size)
    result.setWeight(weight)
    result.setFeature(QFont.Tag("tnum"), 1)
    return result


QSS = f"""
QWidget {{ color: {TEXT}; }}
QWidget:disabled {{ color: {DISABLED}; }}
QLabel[role="secondary"] {{ color: {SECONDARY}; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="secondary"]:disabled, QLabel[role="muted"]:disabled {{ color: {DISABLED}; }}
QLabel[role="name"]:disabled {{ color: {SECONDARY}; }}
QLabel#turn {{
    background: {HOVER}; padding: 10px 17px;
    border-bottom-left-radius: 13px; border-bottom-right-radius: 13px;
}}
QLabel#turn[live="record"] {{ background: {RED_FILL}; color: {ACCENT}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px 6px; }}

QPushButton {{
    background: {RAISED}; border: 1px solid {LINE}; border-radius: 8px;
    padding: 0 12px; min-height: 30px; max-height: 30px;
}}
QPushButton:hover {{ background: {HOVER}; border-color: {BORDER}; }}
QPushButton:pressed {{ background: {LINE}; }}
QPushButton:focus {{ border: 1px solid {ACCENT}; }}
QPushButton:disabled {{ background: transparent; }}
QPushButton[kind="danger"] {{ background: {RED_FILL}; color: {ACCENT}; border-color: {RED_FILL}; }}
QPushButton[kind="danger"]:hover {{ background: {RED_FILL_HOVER}; border-color: {RED_FILL_HOVER}; }}
QPushButton[kind="danger"]:focus {{ border: 2px solid {ACCENT}; }}
QPushButton[kind="capture"] {{ background: {ACCENT}; border-color: {ACCENT}; color: {BG}; }}

QPushButton[kind="icon"] {{
    background: transparent; border-color: transparent; padding: 0;
    min-width: 30px; max-width: 30px;
}}
QPushButton[kind="icon"]:hover {{ background: {HOVER}; border-color: transparent; }}
QPushButton[kind="icon"]:focus {{ border-color: {ACCENT}; }}

QPushButton[kind="order"] {{
    background: transparent; border-color: transparent; border-radius: 5px; padding: 0;
    min-width: 22px; max-width: 22px; min-height: 14px; max-height: 14px;
}}
QPushButton[kind="order"]:hover {{ background: {HOVER}; }}
QPushButton[kind="order"]:focus {{ border-color: {ACCENT}; }}

QPushButton[kind="selector"] {{ border-radius: 10px; min-height: 38px; max-height: 38px; }}

QPushButton[kind="transport"] {{
    padding: 0; border-radius: 10px;
    min-width: 38px; max-width: 38px; min-height: 38px; max-height: 38px;
}}
QPushButton[kind="transport"][live="record"] {{ background: {RED}; border-color: {RED}; }}
QPushButton[kind="transport"][live="record"]:hover {{ background: {RED_FILL}; border-color: {RED_FILL}; }}
QPushButton[kind="transport"][live="record"]:focus {{ border: 2px solid {ACCENT}; }}
QPushButton[kind="transport"][live="play"] {{ background: {ACCENT}; border-color: {ACCENT}; }}
QPushButton[kind="transport"][live="play"]:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton[kind="transport"][live="play"]:focus {{ border: 2px solid {MUTED}; }}

QPushButton[kind="tab"] {{
    background: transparent; border: 1px solid transparent; color: {MUTED}; padding: 0 10px;
}}
QPushButton[kind="tab"]:hover {{ color: {TEXT}; border-color: transparent; }}
QPushButton[kind="tab"]:checked {{ color: {TEXT}; background: {HOVER}; }}
QPushButton[kind="tab"]:focus {{ border-color: {ACCENT}; }}

QFrame#segmented, QFrame#stepper {{
    background: {RAISED}; border: 1px solid {LINE}; border-radius: 8px;
}}
QFrame#segmented QPushButton {{
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    color: {SECONDARY}; padding: 0 4px; min-height: 24px; max-height: 24px;
}}
QFrame#segmented QPushButton:hover {{ color: {TEXT}; background: {HOVER}; }}
QFrame#segmented QPushButton:checked {{ background: {ACCENT}; color: {BG}; }}
QFrame#segmented QPushButton:checked:hover {{ background: {ACCENT_HOVER}; }}
QFrame#segmented QPushButton:focus {{ border-color: {ACCENT}; }}
QFrame#segmented QPushButton:checked:focus {{ border: 2px solid {MUTED}; }}
QFrame#segmented QPushButton:disabled {{ color: {DISABLED}; }}
QFrame#segmented QPushButton:checked:disabled {{ background: {LINE}; }}
QFrame#stepper[focused="true"] {{ border-color: {ACCENT}; }}
QFrame#stepper QPushButton {{
    background: transparent; border: none; border-radius: 6px; padding: 0;
    min-width: 24px; max-width: 24px; min-height: 24px; max-height: 24px;
}}
QFrame#stepper QPushButton:hover {{ background: {LINE}; }}
QAbstractSpinBox {{
    background: transparent; border: none; padding: 0;
    selection-background-color: {ACCENT}; selection-color: {BG};
}}

QAbstractSpinBox#waitField {{
    background: {RAISED}; border: 1px solid {ACCENT}; border-radius: 6px;
}}

QLineEdit {{
    background: {RAISED}; border: 1px solid {LINE}; border-radius: 8px; padding: 0 8px;
    min-height: 30px; selection-background-color: {ACCENT}; selection-color: {BG};
}}
QLineEdit#profileName {{ background: transparent; border-color: transparent; padding: 0; }}
QLineEdit#profileName:hover {{ border-bottom-color: {BORDER}; border-radius: 0; }}
QLineEdit:focus, QLineEdit#profileName:focus {{
    background: {RAISED}; border: 1px solid {ACCENT}; border-radius: 8px; padding: 0 8px;
}}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}
QListView {{ background: transparent; border: none; outline: none; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 3px; min-height: 24px; margin: 0 1px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent; height: 0;
}}

QMenu {{ background: {RAISED}; border: 1px solid {BORDER}; border-radius: 8px; padding: 4px; menu-scrollable: 1; }}
QMenu::item {{ color: {SECONDARY}; padding: 6px 12px; border-radius: 5px; }}
QMenu::item:checked {{ color: {ACCENT}; background: {HOVER}; }}
QMenu::item:selected {{ color: {ACCENT}; background: {BORDER}; }}
QMenu::indicator {{ width: 0; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
"""
