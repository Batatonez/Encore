"""Abre o Encore."""

import sys
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from encore.ui import style
from encore.ui.controller import Controller
from encore.ui.window import Window


def prepare(app: QApplication) -> None:
    locale = QLocale(QLocale.Language.Portuguese, QLocale.Country.Brazil)
    QLocale.setDefault(locale)
    translator = QTranslator(app)
    if translator.load(locale, "qtbase", "_",
                       QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
    app.setApplicationName("Encore")
    app.setStyle("Fusion")
    app.setFont(style.font())
    app.setStyleSheet(style.QSS)
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "encore.ico")))


def main() -> None:
    from encore.inputs import InputHub, Output, modifiers_released
    from encore.player import Player
    from encore.recorder import Recorder
    from encore.store import Store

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
