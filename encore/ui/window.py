"""A barra do Encore e o painel que abre embaixo dela."""

import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QEasingCurve, QRect, QStandardPaths, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLabel, QLayout, QListWidget, QListWidgetItem,
    QMenu, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QStyle, QVBoxLayout, QWidget,
)

from encore import __version__
from encore.ui import style
from encore.ui.controller import Controller, State, duration, format_hotkey
from encore.ui.editor import Editor
from encore.ui.widgets import (
    ConfirmDialog, HotkeyField, IconButton, NameEdit, ProfileDelegate, Segmented, Stepper,
    Switch, format_time, label, line, paint_window, restyle, tip,
)

WIDTH = 560
BAR_HEIGHT = 60
PANEL_HEIGHT = 528
FILE_FILTER = "Perfil do Encore (*.json)"
SPEEDS = [("0,5x", 0.5), ("1x", 1.0), ("2x", 2.0), ("5x", 5.0), ("10x", 10.0)]
MODES = [("Quantidade", "count"), ("Tempo", "time"), ("Sem parar", "forever")]


def _scrolling(content: QWidget) -> QScrollArea:
    """Só rola quando a tela é baixa demais para o painel inteiro."""
    area = QScrollArea(widgetResizable=True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(content)
    return area


def _with_hotkey(text: str, combo: str) -> str:
    return f"{text} ({format_hotkey(combo)})" if combo else text


def _documents() -> str:
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)


class Window(QWidget):
    def __init__(self, controller: Controller):
        super().__init__()
        self.controller = controller
        controller.confirm = self.ask
        self._drag_from = None

        self.setWindowTitle("Encore")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._apply_flags()
        self.setWindowIcon(QGuiApplication.windowIcon())

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        column.addWidget(self._build_bar())
        column.addWidget(self._build_notice())
        column.addWidget(self._build_panel())

        self._clock = QTimer(self, interval=100)
        self._clock.timeout.connect(self._refresh_readout)
        self._hide_notice = QTimer(self, interval=6000, singleShot=True)
        self._hide_notice.timeout.connect(self.dismiss_notice)

        controller.changed.connect(self.refresh)
        controller.cycle_changed.connect(self._refresh_readout)
        controller.notice.connect(self.show_notice)
        controller.ready_to_close.connect(self.close)
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._watch_screen)
        app.screenRemoved.connect(self._screens_changed)
        for screen in app.screens():
            self._watch_screen(screen)

        self.refresh()
        self.adjustSize()
        area = app.primaryScreen().availableGeometry()
        self.move(area.center().x() - WIDTH // 2, area.top() + 24)
        self.setFocus()  # senão o Qt foca em Gravar e Espaço começaria uma gravação

    # Construção

    def _build_bar(self) -> QWidget:
        c = self.controller
        bar = QWidget()
        bar.setFixedSize(WIDTH, BAR_HEIGHT)
        logo = QLabel()
        logo.setPixmap(style.logo())
        self.record_button = IconButton("record", "Gravar", "transport")
        self.record_button.clicked.connect(
            lambda: c.toggle_record(by_click=self.record_button.by_mouse))
        self.play_button = IconButton("play", "Repetir", "transport")
        self.play_button.clicked.connect(lambda: c.toggle_play())

        self.selector = QPushButton()
        self.selector.setProperty("kind", "selector")
        self.selector.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.selector.setFixedWidth(172)
        self.selector.clicked.connect(lambda: self._open_menu())
        inside = QHBoxLayout(self.selector)
        inside.setContentsMargins(12, 0, 8, 0)
        inside.setSpacing(4)
        self.selector_name = label(role="name")
        self.selector_arrow = arrow = QLabel()
        arrow.setPixmap(style.pixmap("down", style.MUTED, 16))
        for item in (self.selector_name, arrow):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        inside.addWidget(self.selector_name, 1)
        inside.addWidget(arrow)

        self.status = label(role="muted", size=12)
        self.figure = label(size=18)
        self.figure.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        readout = QVBoxLayout()
        readout.setSpacing(0)
        readout.addStretch()
        readout.addWidget(self.status)
        readout.addWidget(self.figure)
        readout.addStretch()

        self.expand_button = IconButton("down", "Abrir perfis e configurações")
        self.expand_button.clicked.connect(lambda: self.set_expanded(not self.expanded))
        minimize = IconButton("minus", "Minimizar")
        minimize.clicked.connect(lambda: self.showMinimized())
        close = IconButton("close", "Fechar")
        close.clicked.connect(lambda: self._close_clicked(close))

        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 0, 10, 0)
        row.setSpacing(0)
        row.addWidget(logo)
        row.addSpacing(12)
        row.addWidget(self.record_button)
        row.addSpacing(6)
        row.addWidget(self.play_button)
        row.addSpacing(12)
        row.addWidget(self.selector)
        row.addSpacing(16)
        row.addLayout(readout, 1)
        row.addWidget(self.expand_button)
        row.addWidget(minimize)
        row.addWidget(close)
        return bar

    def _build_notice(self) -> QWidget:
        self.notice_bar = QWidget()
        self.notice_bar.setFixedWidth(WIDTH)
        self.notice_icon = QLabel()
        self.notice_text = label()
        self.notice_text.setWordWrap(True)
        dismiss = IconButton("close", "Dispensar aviso")
        dismiss.clicked.connect(lambda: self.dismiss_notice())
        row = QHBoxLayout()
        row.setContentsMargins(18, 5, 9, 5)
        row.setSpacing(10)
        row.addWidget(self.notice_icon)
        row.addWidget(self.notice_text, 1)
        row.addWidget(dismiss)
        column = QVBoxLayout(self.notice_bar)
        column.setContentsMargins(1, 0, 1, 0)
        column.setSpacing(0)
        column.addWidget(line())
        column.addLayout(row)
        self.notice_bar.hide()
        return self.notice_bar

    def _build_panel(self) -> QWidget:
        # O conteúdo tem tamanho fixo e a moldura é que abre: nada se espreme na animação.
        self.expanded = False
        self.panel = QWidget()
        self.panel.setFixedSize(WIDTH, 0)
        self.panel.hide()
        self.panel_content = content = QWidget(self.panel)
        content.setFixedSize(WIDTH, PANEL_HEIGHT)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_profiles())
        self.pages.addWidget(self._build_settings())
        self.editor = Editor(self.controller)
        self.editor.closed.connect(self._editor_closed)
        self.pages.addWidget(self.editor)
        self.tab_bar = QWidget()
        tabs = QHBoxLayout()
        tabs.setContentsMargins(12, 8, 12, 8)
        tabs.setSpacing(4)
        self.tabs = QButtonGroup(self)
        for index, text in enumerate(("Perfis", "Configurações")):
            tab = QPushButton(text, checkable=True, checked=index == 0)
            tab.setProperty("kind", "tab")
            tab.setFont(style.font())
            self.tabs.addButton(tab, index)
            tabs.addWidget(tab)
        tabs.addStretch()
        self.tabs.idClicked.connect(self.pages.setCurrentIndex)
        above = QVBoxLayout(self.tab_bar)
        above.setContentsMargins(0, 0, 0, 0)
        above.setSpacing(0)
        above.addLayout(tabs)
        above.addWidget(line())

        column = QVBoxLayout(content)
        column.setContentsMargins(1, 0, 1, 1)
        column.setSpacing(0)
        column.addWidget(line())
        column.addWidget(self.tab_bar)
        column.addWidget(self.pages, 1)

        self._animation = QVariantAnimation(self)
        self._animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._animation.valueChanged.connect(self.panel.setFixedHeight)
        self._animation.finished.connect(self._expansion_done)
        return self.panel

    def _build_profiles(self) -> QWidget:
        c = self.controller
        page = QWidget()

        self.list = QListWidget()
        self.list.setItemDelegate(ProfileDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setAccessibleName("Perfis")
        self.list.currentItemChanged.connect(self._list_changed)
        new = QPushButton("Novo perfil")
        new.setIcon(style.icon("plus"))
        new.setFont(style.font())
        new.clicked.connect(lambda: self._new_profile())
        import_button = IconButton("import", "Importar perfil")
        import_button.clicked.connect(lambda: self._import())
        actions = QHBoxLayout()
        actions.setSpacing(4)
        actions.addWidget(new, 1)
        actions.addWidget(import_button)
        side = QWidget()
        side.setFixedWidth(220)
        left = QVBoxLayout(side)
        left.setContentsMargins(12, 12, 12, 12)
        left.setSpacing(8)
        left.addWidget(self.list, 1)
        left.addLayout(actions)

        self.name_edit = NameEdit()
        self.name_edit.setFont(style.font(16, QFont.Weight.Medium))
        self.name_edit.editingFinished.connect(self._rename)
        self.name_edit.returnPressed.connect(lambda: self.setFocus())
        header = QHBoxLayout()
        header.setSpacing(0)
        header.addWidget(self.name_edit, 1)
        for icon, tip, action in (
                ("rename", "Renomear", self._edit_name), ("copy", "Duplicar", c.duplicate_profile),
                ("export", "Exportar", self._export), ("trash", "Excluir", c.delete_profile)):
            button = IconButton(icon, tip)
            button.clicked.connect(lambda _=False, action=action: action())
            header.addWidget(button)
        self.summary = label(role="muted", size=12)

        self.edit_button = QPushButton("Editar ações")
        self.edit_button.setIcon(style.icon("list"))
        self.edit_button.setFont(style.font())
        self.edit_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.edit_button.setAccessibleDescription("Ver, apagar e mudar o tempo do que o macro faz")
        self.edit_button.clicked.connect(lambda: self._open_editor())

        self.speed_presets = Segmented(SPEEDS, "Velocidade")
        self.speed_presets.chosen.connect(lambda value: c.set_playback(speed=value))
        self.speed = Stepper("Velocidade", 0.5, 10, 0.25, decimals=2, suffix="x", width=108)
        self.speed.changed.connect(lambda value: c.set_playback(speed=value))
        speed_row = QHBoxLayout()
        speed_row.setSpacing(8)
        speed_row.addWidget(self.speed_presets, 1)
        speed_row.addWidget(self.speed)

        self.mode = Segmented(MODES, "Repetir")
        self.mode.chosen.connect(lambda value: c.set_playback(mode=value))
        self.count = Stepper("Quantidade", 1, 999999, width=136)
        self.count.changed.connect(lambda value: c.set_playback(count=value))
        self.minutes = Stepper("Minutos", 0, 10080, suffix=" min", width=128)
        self.seconds = Stepper("Segundos", 0, 59, suffix=" s", width=108)
        for part in (self.minutes, self.seconds):
            part.changed.connect(self._time_changed)
        self.forever_hint = label(role="secondary")
        self.amount = QStackedWidget()
        self.amount.setFixedHeight(32)
        for widgets in ((self.count, label("vezes", "secondary")),
                        (self.minutes, self.seconds), (self.forever_hint,)):
            holder = QWidget()
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            for widget in widgets:
                row.addWidget(widget)
            row.addStretch()
            self.amount.addWidget(holder)

        self.start_selector = QPushButton()
        self.start_selector.setProperty("kind", "selector")
        self.start_selector.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.start_selector.setAccessibleDescription("Roda uma vez antes de repetir")
        self.start_selector.clicked.connect(lambda: self._open_menu(start=True))
        inside = QHBoxLayout(self.start_selector)
        inside.setContentsMargins(12, 0, 8, 0)
        inside.setSpacing(4)
        self.start_name = label(role="secondary")
        self.start_arrow = arrow = QLabel()
        arrow.setPixmap(style.pixmap("down", style.MUTED, 16))
        for item in (self.start_name, arrow):
            item.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        inside.addWidget(self.start_name, 1)
        inside.addWidget(arrow)

        self.profile_hotkey = self._hotkey_field("profile", "Atalho do perfil")
        self.clear_hotkey = IconButton("close", "Limpar atalho")
        self.clear_hotkey.clicked.connect(lambda: self._clear_hotkey())
        hotkey_row = QHBoxLayout()
        hotkey_row.setSpacing(4)
        hotkey_row.addWidget(self.profile_hotkey)
        hotkey_row.addWidget(self.clear_hotkey)
        hotkey_row.addStretch()

        detail = QWidget()
        right = QVBoxLayout(detail)
        right.setContentsMargins(20, 12, 20, 16)
        right.setSpacing(0)
        right.addLayout(header)
        right.addWidget(self.summary)
        right.addSpacing(12)
        right.addWidget(self.edit_button, 0, Qt.AlignmentFlag.AlignLeft)
        right.addSpacing(16)
        right.addWidget(label("Velocidade", "secondary"))
        right.addSpacing(8)
        right.addLayout(speed_row)
        right.addSpacing(16)
        right.addWidget(label("Repetir", "secondary"))
        right.addSpacing(8)
        right.addWidget(self.mode)
        right.addSpacing(8)
        right.addWidget(self.amount)
        right.addSpacing(16)
        right.addWidget(label("Ao iniciar", "secondary"))
        right.addSpacing(8)
        right.addWidget(self.start_selector)
        right.addSpacing(4)
        right.addWidget(label("Roda uma vez antes de repetir", "muted", size=12))
        right.addSpacing(16)
        right.addWidget(label("Atalho para repetir este perfil", "secondary"))
        right.addSpacing(8)
        right.addLayout(hotkey_row)
        right.addStretch()

        self.empty = label(role="secondary")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.detail_stack = QStackedWidget()
        self.detail_stack.addWidget(_scrolling(detail))
        self.detail_stack.addWidget(self.empty)

        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(side)
        row.addWidget(line(vertical=True))
        row.addWidget(self.detail_stack, 1)
        return page

    def _build_settings(self) -> QWidget:
        c = self.controller
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(20, 8, 20, 8)
        column.setSpacing(0)

        self.hotkeys = {
            "record_hotkey": self._hotkey_field("record_hotkey", "Atalho de gravar"),
            "play_hotkey": self._hotkey_field("play_hotkey", "Atalho de repetir"),
            "stop_hotkey": self._hotkey_field("stop_hotkey", "Parada de emergência"),
        }
        self.countdown = Stepper("Contagem", 0, 10, suffix=" s", width=108)
        self.countdown.changed.connect(lambda value: c.set_setting("countdown", value))
        self.on_top = Switch("Sempre no topo")
        self.on_top.clicked.connect(self._on_top_changed)
        rows = [
            ("Gravar", "Começa e termina a gravação", self.hotkeys["record_hotkey"]),
            ("Repetir", "Começa e para o perfil escolhido", self.hotkeys["play_hotkey"]),
            ("Parada de emergência", "Para tudo, a qualquer momento", self.hotkeys["stop_hotkey"]),
            ("Contagem", "Espera antes de começar a gravar", self.countdown),
            ("Sempre no topo", "Mantém o Encore na frente das outras janelas", self.on_top),
        ]
        for index, (title, hint, control) in enumerate(rows):
            if index:
                column.addWidget(line())
            holder = QWidget()
            holder.setFixedHeight(64)
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            texts.addStretch()
            texts.addWidget(label(title))
            texts.addWidget(label(hint, "muted", 12))
            texts.addStretch()
            row.addLayout(texts, 1)
            row.addWidget(control)
            column.addWidget(holder)
        column.addStretch()
        column.addWidget(label(f"Encore {__version__}", "muted", 12))
        return _scrolling(page)

    def _hotkey_field(self, target: str, name: str) -> HotkeyField:
        field = HotkeyField(name)
        field.capture.connect(lambda: self.controller.start_capture(target))
        field.cancel.connect(self.controller.cancel_capture)
        return field

    # Mostrar o estado

    def refresh(self) -> None:
        c = self.controller
        waiting = c.state is State.COUNTDOWN
        recording = c.state is State.RECORDING
        playing = c.state is State.PLAYING
        idle = c.state is State.IDLE

        if not idle:
            # Sem foco nos botões: Espaço digitado no macro não pode apertar Parar.
            self.setFocus()
        self.pages.setEnabled(idle)
        self.start_selector.setEnabled(idle)
        self.start_arrow.setPixmap(style.pixmap(
            "down", style.MUTED if idle else style.DISABLED, 16))
        self.selector.setEnabled(idle)
        self.selector_arrow.setVisible(idle)
        self.record_button.setEnabled(not playing)
        self.play_button.setEnabled(not (recording or waiting))
        if recording or waiting:
            self.record_button.show_icon("stop", style.ACCENT)
        else:
            self.record_button.show_icon("record", style.RED)
        self.play_button.show_icon("stop" if playing else "play",
                                   style.BG if playing else style.TEXT)
        restyle(self.record_button, "live", "record" if recording or waiting else "")
        restyle(self.play_button, "live", "play" if playing else "")
        settings = c.settings
        self.record_button.set_tip(_with_hotkey(
            "Cancelar contagem" if waiting else "Parar gravação" if recording else "Gravar",
            settings.record_hotkey))
        self.play_button.set_tip(_with_hotkey(
            "Parar repetição" if playing else "Repetir", settings.play_hotkey))

        self._show_name()
        self._refresh_readout()
        if recording:
            self._clock.start()
        else:
            self._clock.stop()
        self._refresh_list()
        self._refresh_detail()
        self.editor.sync()
        for field, widget in self.hotkeys.items():
            widget.show_state(format_hotkey(getattr(settings, field)), c.capturing == field)
        self.countdown.set_value(settings.countdown)
        self.on_top.setChecked(settings.always_on_top)

    def _show_name(self) -> None:
        c = self.controller
        name = c.shown_name
        self.selector_name.setText(self.selector_name.fontMetrics().elidedText(
            name or "Nenhum perfil", Qt.TextElideMode.ElideRight, 130))
        full = _with_hotkey(name, c.current.hotkey if c.current else "") or "Escolher perfil"
        self.selector.setToolTip(tip(full))
        self.selector.setAccessibleName(f"Perfil: {full}")

    def _refresh_readout(self) -> None:
        c = self.controller
        color, size = style.TEXT, 18
        if c.state is State.COUNTDOWN:
            status, figure, color = "Gravando em", str(c.count_left), style.RED_TEXT
        elif c.state is State.RECORDING:
            status, figure, color = "Gravando", format_time(c.elapsed, tenths=True), style.RED_TEXT
        elif c.state is State.PLAYING and c.cycle == 0:
            status, figure, color, size = "Iniciando", c.starting_name, style.ACCENT, 12
        elif c.state is State.PLAYING:
            playback = c.current.playback
            status, figure, color = "Repetindo", f"Ciclo {c.cycle}", style.ACCENT
            if playback.mode == "count":
                figure = f"{c.cycle} de {playback.count}"
        elif c.current and c.current.events:
            status, figure = "Pronto", format_time(duration(c.current))
            color = style.SECONDARY  # o número só acende quando algo está rodando
        else:
            status, figure, color, size = "Pronto", "Sem macro", style.SECONDARY, 15
        if len(figure) > 11:
            size = 12
        self.status.setText(status)
        self.figure.setFont(style.font(size))
        initiating = status == "Iniciando"
        self.figure.setText(self.figure.fontMetrics().elidedText(
            figure, Qt.TextElideMode.ElideRight, self.figure.width()) if initiating else figure)
        self.figure.setToolTip(tip(figure) if initiating else "")
        self.figure.setStyleSheet(f"color: {color};")

    def _refresh_list(self) -> None:
        c = self.controller
        self.list.blockSignals(True)
        self.list.clear()
        for profile in c.profiles:
            item = QListWidgetItem(profile.name)
            item.setData(Qt.ItemDataRole.UserRole, profile.id)
            item.setData(Qt.ItemDataRole.UserRole + 1,
                         format_time(duration(profile)) if profile.events else "vazio")
            item.setToolTip(tip(_with_hotkey(profile.name, profile.hotkey)))
            self.list.addItem(item)
            if profile is c.current:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)

    def _refresh_detail(self) -> None:
        c = self.controller
        profile = c.current
        self.detail_stack.setCurrentIndex(0 if profile else 1)
        if profile is None:
            key = format_hotkey(c.settings.record_hotkey)
            how = f"Aperte {key}" if key else "Aperte Gravar"
            self.empty.setText(f"Nenhum perfil ainda\n{how} para gravar o primeiro macro")
            return
        self.name_edit.set_name(profile.name)
        self.edit_button.setEnabled(bool(profile.events))
        if profile.events:
            count = f"{len(profile.events):,}".replace(",", ".")
            self.summary.setText(f"{format_time(duration(profile))} de macro, "
                                 f"{count} {'evento' if count == '1' else 'eventos'}")
        else:
            self.summary.setText("Sem macro. Grave para preencher este perfil")
        playback = profile.playback
        self.speed_presets.set_value(playback.speed)
        self.speed.set_value(playback.speed)
        self.mode.set_value(playback.mode)
        self.amount.setCurrentIndex([mode for _, mode in MODES].index(playback.mode))
        self.count.set_value(playback.count)
        minutes, seconds = divmod(round(playback.seconds), 60)
        self.minutes.set_value(minutes)
        self.seconds.set_value(seconds)
        key = format_hotkey(c.settings.play_hotkey)
        self.forever_hint.setText(f"Até você apertar {key}" if key else "Até você apertar Parar")
        name = next((other.name for other in c.profiles
                     if other is not profile and other.id == profile.start_profile_id), "Nada")
        self.start_name.setText(self.start_name.fontMetrics().elidedText(
            name, Qt.TextElideMode.ElideRight, 230))
        self.start_selector.setAccessibleName(f"Ao iniciar: {name}")
        self.start_selector.setToolTip(tip(name))
        self.profile_hotkey.show_state(format_hotkey(profile.hotkey), c.capturing == "profile")
        self.clear_hotkey.setVisible(bool(profile.hotkey))

    def show_notice(self, text: str, error: bool) -> None:
        self.notice_icon.setPixmap(style.pixmap("alert" if error else "info",
                                                style.ACCENT if error else style.SECONDARY))
        self.notice_text.setText(text)
        self.notice_bar.show()
        self._fit_panel()
        # Erro fica até ser dispensado; aviso comum some sozinho.
        if error:
            self._hide_notice.stop()
        else:
            self._hide_notice.start()

    def dismiss_notice(self) -> None:
        self.notice_bar.hide()
        self._fit_panel()

    def ask(self, title: str, text: str, action: str) -> bool:
        dialog = ConfirmDialog(self, title, text, action)
        self.controller.emergency.connect(dialog.reject)
        accepted = dialog.exec() == ConfirmDialog.DialogCode.Accepted
        dialog.deleteLater()
        return accepted

    # Ações

    def _open_menu(self, start: bool = False) -> None:
        c = self.controller
        menu = QMenu(self)
        menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        menu.setFont(style.font())
        selector = self.start_selector if start else self.selector
        menu.setMinimumWidth(selector.width())
        if start:
            nothing = menu.addAction("Nada")
            nothing.setCheckable(True)
            nothing.setChecked(not any(p is not c.current and p.id == c.current.start_profile_id
                                       for p in c.profiles))
            nothing.triggered.connect(lambda: c.set_start_profile(""))
        for profile in c.profiles:
            if start and profile is c.current:
                continue
            # Depois do tab, o Qt alinha o texto à direita como atalho.
            name = profile.name.replace("\t", " ").replace("&", "&&")
            action = menu.addAction(name if start else f"{name}\t{format_hotkey(profile.hotkey)}")
            action.setCheckable(True)
            action.setChecked(profile.id == c.current.start_profile_id if start else profile is c.current)
            select = c.set_start_profile if start else c.select
            action.triggered.connect(lambda _=False, id=profile.id: select(id))
        if not start:
            if c.profiles:
                menu.addSeparator()
            menu.addAction("Novo perfil").triggered.connect(lambda: self._new_profile())
        menu.exec(selector.mapToGlobal(selector.rect().bottomLeft()))
        menu.deleteLater()

    def _list_changed(self, item, _previous) -> None:
        if item is not None:
            # Fora do sinal: selecionar redesenha a lista que está avisando.
            profile_id = item.data(Qt.ItemDataRole.UserRole)
            QTimer.singleShot(0, lambda: self.controller.select(profile_id))

    def _new_profile(self) -> None:
        if self.controller.state is not State.IDLE:
            return  # um atalho pode ter começado algo com o menu aberto
        self.controller.new_profile()
        self.pages.setCurrentIndex(0)
        self.tabs.button(0).setChecked(True)
        self.set_expanded(True)
        self._edit_name()

    def _open_editor(self) -> None:
        self.controller.cancel_capture()
        self.tab_bar.hide()
        self.pages.setCurrentWidget(self.editor)
        self.editor.open_profile(self.controller.current)

    def _editor_closed(self) -> None:
        by_keyboard = self.editor.back_button.hasFocus()
        self.tab_bar.show()
        self.pages.setCurrentIndex(0)
        (self.edit_button if by_keyboard else self).setFocus()

    def _edit_name(self) -> None:
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _rename(self) -> None:
        # O Qt avisa também sem edição, quando o texto pode ser o encurtado.
        if self.controller.current and self.name_edit.isModified():
            self.controller.rename_profile(self.name_edit.text())

    def _clear_hotkey(self) -> None:
        self.controller.cancel_capture()
        self.controller.set_hotkey("profile", "")

    def _time_changed(self) -> None:
        total = self.minutes.spin.value() * 60 + self.seconds.spin.value()
        self.controller.set_playback(seconds=float(min(max(total, 1), 604800)))

    def _on_top_changed(self, checked: bool) -> None:
        self.controller.set_setting("always_on_top", checked)
        position = self.pos()
        self._apply_flags()  # o Qt esconde a janela ao trocar as opções dela
        self.move(position)
        self.show()

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Importar perfil", _documents(), FILE_FILTER)
        if path:
            self.controller.import_profile(Path(path))

    def _export(self) -> None:
        profile = self.controller.current
        path, _ = QFileDialog.getSaveFileName(
            self, "Exportar perfil",
            str(Path(_documents()) / self.controller.export_filename()), FILE_FILTER)
        if path:
            self.controller.export_profile(profile, Path(path))

    # Janela

    def event(self, event: QEvent) -> bool:
        if (sys.platform == "win32" and event.type() in (QEvent.Type.Show, QEvent.Type.WinIdChange)
                and QGuiApplication.platformName() == "windows"):
            # A criação do QWidget ainda pode atualizar o ícone pelo plugin do Qt.
            QTimer.singleShot(0, self, self._set_native_icons)
        return super().event(event)

    def _set_native_icons(self) -> None:
        from encore.ui.app import _set_windows_window_icons

        hwnd = self.effectiveWinId()
        if hwnd:
            _set_windows_window_icons(int(hwnd))

    def _apply_flags(self) -> None:
        flags = (Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
                 | Qt.WindowType.WindowSystemMenuHint | Qt.WindowType.WindowMinimizeButtonHint)
        if self.controller.settings.always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)

    def set_expanded(self, expanded: bool) -> None:
        if expanded == self.expanded:
            return
        self.expanded = expanded
        self.controller.cancel_capture()
        self.expand_button.show_icon("up" if expanded else "down")
        self.expand_button.set_tip(
            "Fechar perfis e configurações" if expanded else "Abrir perfis e configurações")
        self.panel.show()
        # Zero quando o usuário desligou as animações no sistema.
        allowed = self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration)
        self._animation.stop()
        self._fit_panel()
        self._animation.setDuration(min(160, allowed))
        self._animation.setStartValue(self.panel.height())
        self._animation.setEndValue(self.panel_content.height() if expanded else 0)
        self._animation.start()

    def _expansion_done(self) -> None:
        self.panel.setFixedHeight(self.panel_content.height() if self.expanded else 0)
        self.panel.setVisible(self.expanded)

    def _fit_panel(self) -> None:
        """O painel encolhe para a janela caber na tela; o conteúdo dele rola."""
        used = BAR_HEIGHT
        if not self.notice_bar.isHidden():
            used += self.notice_bar.sizeHint().height()
        height = min(PANEL_HEIGHT, self._screen_area().height() - used)
        self.panel_content.setFixedHeight(height)
        if self.expanded and self._animation.state() != QVariantAnimation.State.Running:
            self.panel.setFixedHeight(height)

    def _watch_screen(self, screen) -> None:
        screen.availableGeometryChanged.connect(self._screens_changed)

    def _screens_changed(self) -> None:
        QTimer.singleShot(0, self._settle)

    def _settle(self) -> None:
        self._fit_panel()
        self.keep_visible()

    def _screen_area(self) -> QRect:
        center = self.frameGeometry().center()
        screen = QGuiApplication.screenAt(center) or QGuiApplication.primaryScreen()
        return screen.availableGeometry()

    def keep_visible(self) -> None:
        """Traz a janela inteira para dentro do monitor onde ela está."""
        frame = self.frameGeometry()
        area = self._screen_area()
        self.move(max(area.left(), min(frame.x(), area.right() + 1 - frame.width())),
                  max(area.top(), min(frame.y(), area.bottom() + 1 - frame.height())))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.isVisible() and self._drag_from is None:
            self.keep_visible()

    def paintEvent(self, event) -> None:
        paint_window(self)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_from is not None:
            self.move(event.globalPosition().toPoint() - self._drag_from)

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_from is not None:
            self._drag_from = None
            self._settle()

    def _close_clicked(self, button: IconButton) -> None:
        if self.controller.state is State.RECORDING:
            # Tira do macro o clique que fechou o app.
            self.controller.toggle_record(by_click=button.by_mouse)
        self.close()

    def closeEvent(self, event) -> None:
        self.editor.commit()
        event.setAccepted(self.controller.close())
