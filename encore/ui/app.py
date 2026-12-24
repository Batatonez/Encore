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
