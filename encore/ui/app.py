"""Abre o Encore."""

import sys
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from encore import __version__
from encore.ui import style
from encore.ui.controller import Controller
from encore.ui.window import Window


APP_USER_MODEL_ID = "Encore.Portable.Desktop"
ICON_PATH = Path(__file__).parent / "assets" / "encore.ico"
_windows_icons: dict[int, int] = {}


def _set_windows_window_icons(hwnd: int) -> None:
    from ctypes import c_ssize_t, windll, wintypes

    with suppress(AttributeError, OSError):
        user32 = windll.user32
        load = user32.LoadImageW
        load.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                         wintypes.INT, wintypes.INT, wintypes.UINT]
        load.restype = wintypes.HANDLE
        send = user32.SendMessageW
        send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        send.restype = c_ssize_t
        for kind, x_metric, y_metric in ((0, 49, 50), (1, 11, 12)):  # ICON_SMALL, ICON_BIG
            icon = _windows_icons.get(kind)
            if not icon:
                icon = load(None, str(ICON_PATH), 1, user32.GetSystemMetrics(x_metric),
                            user32.GetSystemMetrics(y_metric), 0x0010)  # IMAGE_ICON, LR_LOADFROMFILE
                if not icon:
                    continue
                # O Windows usa estes HICONs até a janela ser destruída. Reutilize-os
                # durante toda a vida do processo, inclusive ao trocar de HWND.
                _windows_icons[kind] = icon
            send(hwnd, 0x0080, kind, icon)  # WM_SETICON


def _set_windows_app_id() -> None:
    from ctypes import c_long, c_wchar_p, windll

    with suppress(AttributeError, OSError):
        setter = windll.shell32.SetCurrentProcessExplicitAppUserModelID
        setter.argtypes = [c_wchar_p]
        setter.restype = c_long
        setter(APP_USER_MODEL_ID)


def prepare(app: QApplication) -> None:
    locale = QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil)
    QLocale.setDefault(locale)
    translator = QTranslator(app)
    if translator.load(locale, "qtbase", "_",
                       QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app.setApplicationName("Encore")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setFont(style.font())
    app.setStyleSheet(style.QSS)
    icon = QIcon(str(ICON_PATH))
    if icon.isNull() or icon.pixmap(32, 32).isNull():
        raise RuntimeError(f"Não foi possível carregar o ícone do Encore: {ICON_PATH}")
    app.setWindowIcon(icon)


def main() -> None:
    from encore.inputs import InputHub, Output, modifiers_released
    from encore.player import Player
    from encore.recorder import Recorder
    from encore.store import Store

    if sys.platform == "win32":
        _set_windows_app_id()
    app = QApplication(sys.argv)
    prepare(app)
    controller = Controller(
        Store(), Recorder(), InputHub,
        lambda on_progress, on_finish: Player(
            Output(), on_progress, on_finish, ready=modifiers_released))
    window = Window(controller)
    window.show()
    controller.start()
    app.aboutToQuit.connect(controller.shutdown)  # cobre o fim da sessão do Windows
    sys.exit(app.exec())
