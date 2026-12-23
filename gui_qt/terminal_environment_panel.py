"""The environment variables of external commands in the interface.

:class:`TerminalEnvironmentPage` is 设置 › 环境变量: the automatic reading, an
environment file, a box for code, and what came of them.
:class:`TerminalEnvironmentDialog` lists every variable an external command
gets and where it comes from. Reading and merging are in
:mod:`core.terminal_environment`.
"""

from __future__ import annotations

import os
import re
import shutil

from PySide6.QtCore import QSettings, Qt, QTimer, Slot
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.code_executor import build_external_process_environment
from core.terminal_environment import (
    CUSTOM_TIMEOUT,
    FAILED,
    READ_TIMEOUT,
    READY,
    REASON_NO_FILE,
    REASON_NO_RESULT,
    REASON_NO_SHELL,
    REASON_TIMEOUT,
    EnvironmentOptions,
    terminal_environment,
)
from gui_qt.i18n import LanguageController, protect_user_text
from gui_qt.independent_windows import make_independent, show_window
from gui_qt.qc_preferences import environment_options, set_environment_options
from gui_qt.theme import (
    CONTENT_MARGIN,
    CONTROL_SPACING,
    SECTION_SPACING,
    code_font,
    configure_data_grid,
    set_button_role,
    set_label_tone,
    size_window_to_screen,
)

_POLL_MS = 200
_NAMES_SHOWN = 8
# The program of each part of a Shell line: "export A=1 && freeview x" gives
# export and freeview. Quoted or expanded names are left out.
_SHELL_PROGRAM = re.compile(
    r"(?:^|&&|\|\||[;|&\n(])\s*(?:[A-Za-z_]\w*=\S*\s+)*([A-Za-z0-9_][\w.+-]*)(?=\s|$|[;|&)])"
)
INHERITED = "inherited"
TERMINAL = "terminal"
CUSTOM = "custom"


def _on_windows() -> bool:
    return terminal_environment.system == "Windows"


def command_environment_origins() -> list[tuple[str, str, str]]:
    """``(name, value, origin)`` for an external command, by name."""

    inherited = build_external_process_environment()
    merged = terminal_environment.apply(inherited)
    changes = terminal_environment.state.result.custom
    custom = changes.changed() if changes is not None else set()
    return [
        (
            name, value,
            CUSTOM if name in custom else TERMINAL if inherited.get(name) != value else INHERITED,
        )
        for name, value in sorted(merged.items(), key=lambda item: item[0].casefold())
    ]


def programs_found_through_terminal(text: str, *, shell: bool) -> list[tuple[str, str]]:
    """Programs of one command that only the settings of this computer find.

    ``text`` is a Shell command line, or the program of a direct command.
    """

    inherited = build_external_process_environment()
    merged = terminal_environment.apply(inherited)
    if merged.get("PATH") == inherited.get("PATH"):
        return []
    names = _SHELL_PROGRAM.findall(text) if shell else [text]
    found = []
    for name in dict.fromkeys(names):
        if os.path.dirname(name) or shutil.which(name, path=inherited.get("PATH")):
            continue
        path = shutil.which(name, path=merged.get("PATH"))
        if path:
            found.append((name, path))
    return found


def terminal_environment_status(language: LanguageController) -> tuple[str, bool]:
    """What the automatic step read, in one sentence, and whether it failed."""

    state = terminal_environment.state
    if state.reading:
        return language.tr("environment.status.reading"), False
    if state.result.status == READY:
        count = sum(origin == TERMINAL for _name, _value, origin in command_environment_origins())
        if _on_windows():
            return language.tr("environment.status.ready_windows", count=count), False
        key = "ready_terminal" if state.keep_own_values else "ready"
        return language.tr(f"environment.status.{key}", shell=state.shell, count=count), False
    if state.result.status == FAILED:
        # What each sentence names; the others name nothing.
        values = {
            REASON_TIMEOUT: {"shell": state.shell, "seconds": int(READ_TIMEOUT)},
            REASON_NO_RESULT: {"shell": state.shell},
        }.get(state.result.reason, {})
        return language.tr(f"environment.status.{state.result.reason}", **values), True
    return language.tr("environment.status.off"), False


def custom_environment_status(language: LanguageController) -> tuple[str, bool]:
    """What the file and the code did, and whether they failed; "" for none."""

    tr = language.tr
    state = terminal_environment.state
    if not state.options.custom:
        return "", False
    if state.reading:
        return tr("environment.custom.running"), False
    result = state.result
    if result.custom_reason:
        values = {}
        if result.custom_reason not in {REASON_NO_FILE, REASON_NO_SHELL}:
            values["stage"] = tr(f"environment.custom.stage.{result.custom_stage or 'both'}")
        if result.custom_reason == REASON_TIMEOUT:
            values["seconds"] = int(CUSTOM_TIMEOUT)
        text = tr(f"environment.custom.{result.custom_reason}", **values)
        if result.custom is not None:
            text += "\n" + tr("environment.custom.previous_kept")
        return text, True
    if result.custom is None:
        return "", False
    names = sorted(result.custom.changed(), key=str.casefold)
    if not names:
        return tr(
            "environment.custom.ready_none", keyword="set" if _on_windows() else "export"
        ), False
    shown = language.list_separator().join(names[:_NAMES_SHOWN])
    if len(names) > _NAMES_SHOWN:
        shown += " …"
    return tr("environment.custom.ready", count=len(names), names=shown), False


class TerminalEnvironmentPage(QWidget):
    """The three sources, their outcome, and the list of variables."""

    def __init__(
        self, settings: QSettings, language: LanguageController, parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("environmentSettingsTab")
        self.settings = settings
        self.language = language
        self._saved = environment_options(settings)
        # Options being tried by 应用, and the finished count before that.
        self._trying: tuple[EnvironmentOptions, int] | None = None
        self._build_ui()
        self._poll = QTimer(self)  # The read runs outside Qt; its end is noticed by looking.
        self._poll.setInterval(_POLL_MS)
        self._poll.timeout.connect(self.refresh)
        self.enable_box.toggled.connect(self._toggled)
        self.reload_button.clicked.connect(self._reload)
        self.show_button.clicked.connect(self._show_variables)
        self.browse_button.clicked.connect(self._browse)
        self.file_edit.textChanged.connect(self._sync_buttons)
        self.code_edit.textChanged.connect(self._sync_buttons)
        self.apply_button.clicked.connect(self._apply)
        self.discard_button.clicked.connect(self._discard)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget(scroll)
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(CONTENT_MARGIN, CONTENT_MARGIN, CONTENT_MARGIN, CONTENT_MARGIN)
        layout.setSpacing(SECTION_SPACING)
        self.intro_label = self._note(body)
        layout.addWidget(self.intro_label)

        self.automatic_group = QGroupBox(body)
        automatic = QVBoxLayout(self.automatic_group)
        automatic.setSpacing(CONTROL_SPACING)
        self.enable_box = QCheckBox(self.automatic_group)
        self.enable_box.setObjectName("readTerminalEnvironment")
        self.enable_box.setChecked(self._saved.automatic)
        self.hint_label = self._note(self.automatic_group)
        self.status_label = self._status(self.automatic_group, "terminalEnvironmentStatus")
        self.reload_button = self._button(self.automatic_group)
        self.show_button = self._button(self.automatic_group)
        for widget in (self.enable_box, self.hint_label, self.status_label):
            automatic.addWidget(widget)
        automatic.addLayout(self._row(self.reload_button, self.show_button))
        layout.addWidget(self.automatic_group)

        self.custom_group = QGroupBox(body)
        custom = QVBoxLayout(self.custom_group)
        custom.setSpacing(CONTROL_SPACING)
        self.custom_hint = self._note(self.custom_group)
        custom.addWidget(self.custom_hint)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.file_edit = QLineEdit(self._saved.file, self.custom_group)
        self.file_edit.setObjectName("environmentFile")
        self.file_edit.setClearButtonEnabled(True)
        protect_user_text(self.file_edit, "text")
        self.browse_button = self._button(self.custom_group)
        file_row = QHBoxLayout()
        file_row.setSpacing(CONTROL_SPACING)
        file_row.addWidget(self.file_edit, 1)
        file_row.addWidget(self.browse_button)
        self.file_label = QLabel(self.custom_group)
        self.file_label.setBuddy(self.file_edit)
        form.addRow(self.file_label, file_row)
        self.code_edit = self._code_box(self.custom_group, lines=7)
        self.code_edit.setObjectName("environmentCode")
        self.code_edit.setPlainText(self._saved.code)
        self.code_label = QLabel(self.custom_group)
        self.code_label.setBuddy(self.code_edit)
        form.addRow(self.code_label, self.code_edit)
        custom.addLayout(form)
        self.apply_button = self._button(self.custom_group, "primary")
        self.discard_button = self._button(self.custom_group)
        self.unapplied_label = QLabel(self.custom_group)
        set_label_tone(self.unapplied_label, "secondary", "warning")
        custom.addLayout(self._row(self.apply_button, self.discard_button, self.unapplied_label))
        self.custom_status = self._status(self.custom_group, "environmentCustomStatus")
        custom.addWidget(self.custom_status)
        self.output_label = QLabel(self.custom_group)
        self.output_edit = self._code_box(self.custom_group, lines=5)
        self.output_edit.setObjectName("environmentOutput")
        self.output_edit.setReadOnly(True)
        custom.addWidget(self.output_label)
        custom.addWidget(self.output_edit)
        layout.addWidget(self.custom_group)
        layout.addStretch(1)

    @staticmethod
    def _note(parent: QWidget) -> QLabel:
        label = QLabel(parent)
        label.setProperty("role", "secondary")
        label.setWordWrap(True)
        return label

    @staticmethod
    def _status(parent: QWidget, name: str) -> QLabel:
        label = QLabel(parent)
        label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        protect_user_text(label, "text")
        return label

    @staticmethod
    def _button(parent: QWidget, role: str = "secondary") -> QPushButton:
        button = QPushButton(parent)
        set_button_role(button, role)
        button.setAutoDefault(False)
        return button

    @staticmethod
    def _row(*widgets: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(CONTROL_SPACING)
        for widget in widgets:
            row.addWidget(widget)
        row.addStretch(1)
        return row

    @staticmethod
    def _code_box(parent: QWidget, *, lines: int) -> QPlainTextEdit:
        edit = QPlainTextEdit(parent)
        edit.setFont(code_font())
        edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        edit.setFixedHeight(edit.fontMetrics().lineSpacing() * lines + 24)
        edit.setTabChangesFocus(True)
        return edit

    # --- Actions ------------------------------------------------------------

    def _entered(self) -> EnvironmentOptions:
        return EnvironmentOptions(
            automatic=self.enable_box.isChecked(),
            file=self.file_edit.text().strip(),
            code=self.code_edit.toPlainText().rstrip(),
        )

    def has_unapplied_changes(self) -> bool:
        entered = self._entered()
        return (entered.file, entered.code) != (self._saved.file, self._saved.code)

    def _save(self, options: EnvironmentOptions) -> None:
        self._saved = options
        set_environment_options(self.settings, options)

    def _start(self, options: EnvironmentOptions) -> None:
        terminal_environment.start(build_external_process_environment(), options)
        self.refresh()

    @Slot(bool)
    def _toggled(self, checked: bool) -> None:
        # Takes effect at once, with the file and code last applied.
        self._save(EnvironmentOptions(bool(checked), self._saved.file, self._saved.code))
        self._start(self._saved)

    @Slot()
    def _reload(self) -> None:
        self._start(self._saved)

    @Slot()
    def _apply(self) -> None:
        options = self._entered()
        if not options.custom:  # nothing to run: cleared
            self._save(options)
            self._trying = None
        else:
            # Saved only once it has worked, so that a mistake does not take
            # the variables away at the next start.
            self._trying = (options, terminal_environment.state.finished)
        self._start(options)

    @Slot()
    def _discard(self) -> None:
        self.file_edit.setText(self._saved.file)
        self.code_edit.setPlainText(self._saved.code)
        if terminal_environment.state.options != self._saved:
            self._trying = None
            self._start(self._saved)

    @Slot()
    def _browse(self) -> None:
        tr = self.language.tr
        kinds = "*.bat *.cmd" if _on_windows() else "*"
        path, _filter = QFileDialog.getOpenFileName(
            self, tr("environment.choose_file"),
            os.path.dirname(self.file_edit.text().strip()) or os.path.expanduser("~"),
            f"{tr('environment.file')} ({kinds})",
        )
        if path:
            self.file_edit.setText(os.path.normpath(path))

    @Slot()
    def _show_variables(self) -> None:
        show_window(TerminalEnvironmentDialog(self.language, self))

    # --- Showing the outcome ------------------------------------------------

    @Slot()
    def refresh(self) -> None:
        state = terminal_environment.state
        if self._trying is not None and not state.reading:
            options, finished = self._trying
            if state.finished != finished:
                self._trying = None
                if not state.result.custom_reason:
                    self._save(EnvironmentOptions(self._saved.automatic, options.file, options.code))
        text, problem = terminal_environment_status(self.language)
        self.status_label.setText(text)
        set_label_tone(self.status_label, "error" if problem else "secondary")
        text, problem = custom_environment_status(self.language)
        self.custom_status.setText(text)
        self.custom_status.setVisible(bool(text))
        set_label_tone(self.custom_status, "error" if problem else "secondary")
        output = "" if state.reading or not state.options.custom else state.result.custom_output
        if self.output_edit.toPlainText() != output:
            self.output_edit.setPlainText(output)
        self.output_label.setVisible(bool(output))
        self.output_edit.setVisible(bool(output))
        self._sync_buttons()
        if state.reading and (self.isVisible() or self._trying is not None):
            self._poll.start()
        else:
            self._poll.stop()

    @Slot()
    def _sync_buttons(self) -> None:
        reading = terminal_environment.state.reading
        unapplied = self.has_unapplied_changes()
        self.enable_box.setEnabled(not reading)
        self.reload_button.setEnabled(self._saved.active and not reading)
        self.apply_button.setEnabled(unapplied and not reading)
        self.discard_button.setEnabled(unapplied and not reading)
        self.unapplied_label.setVisible(unapplied and not reading)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()

    def retranslate_ui(self) -> None:
        tr = self.language.tr
        system = "windows" if _on_windows() else "posix"
        self.intro_label.setText(tr("environment.intro"))
        self.automatic_group.setTitle(tr("environment.automatic_group"))
        self.enable_box.setText(tr("environment.enable"))
        self.hint_label.setText(tr(f"environment.hint.{system}"))
        self.reload_button.setText(tr("environment.reload"))
        self.show_button.setText(tr("environment.show"))
        self.custom_group.setTitle(tr("environment.custom_group"))
        self.custom_hint.setText(tr("environment.custom_hint"))
        self.file_label.setText(tr("environment.file"))
        self.file_edit.setPlaceholderText(tr(f"environment.file_placeholder.{system}"))
        self.browse_button.setText(tr("environment.browse"))
        self.code_label.setText(tr("environment.code"))
        self.code_edit.setPlaceholderText(tr(f"environment.code_placeholder.{system}"))
        self.apply_button.setText(tr("environment.apply"))
        self.discard_button.setText(tr("environment.discard"))
        self.unapplied_label.setText(tr("environment.unapplied"))
        self.output_label.setText(tr("environment.output"))
        self.refresh()


_SECRET_WORDS = frozenset(
    {"KEY", "KEYS", "APIKEY", "TOKEN", "SECRET", "PASS", "PASSWD", "PASSWORD",
     "PASSPHRASE", "CREDENTIAL", "CREDENTIALS"}
)
_URL_PASSWORD = re.compile(r"://[^/@\s:]*:[^/@\s]+@")
_HIDDEN = "••••••••"


def is_secret_variable(name: str, value: str) -> bool:
    """Whether a value is a password or key, which the window does not show.

    Judged by the words of the name (``OPENAI_API_KEY``) or a password inside
    an address. The window is looked at while sharing a screen, and pictures
    of it go into questions to others.
    """

    return bool(
        _SECRET_WORDS.intersection(re.split(r"[^A-Z]+", name.upper()))
        or _URL_PASSWORD.search(value)
    )


class TerminalEnvironmentDialog(QDialog):
    """Every variable external commands get, read-only, with its origin.

    Passwords and keys are listed by name only.
    """

    def __init__(self, language: LanguageController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.language = language
        self.setObjectName("terminalEnvironmentDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        make_independent(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(CONTENT_MARGIN, CONTENT_MARGIN, CONTENT_MARGIN, CONTENT_MARGIN)
        layout.setSpacing(CONTROL_SPACING)
        self.intro_label = QLabel(self)
        self.intro_label.setWordWrap(True)
        self.status_label = QLabel(self)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setWordWrap(True)
        self.status_label.setProperty("role", "secondary")
        protect_user_text(self.status_label, "text")
        self.search_edit = QLineEdit(self)
        self.search_edit.setClearButtonEnabled(True)
        self.table = QTableWidget(0, 3, self)
        configure_data_grid(self.table, row_height=30)
        self.table.setObjectName("terminalEnvironmentVariables")
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        protect_user_text(self.table, "items")
        for widget in (self.intro_label, self.status_label, self.search_edit):
            layout.addWidget(widget)
        layout.addWidget(self.table, 1)
        self.search_edit.textChanged.connect(self._filter)
        language.languageChanged.connect(self.retranslate_ui)
        self.retranslate_ui()
        size_window_to_screen(self, width_ratio=0.55, height_ratio=0.65)

    def _fill(self) -> None:
        tr = self.language.tr
        variables = command_environment_origins()
        self.table.setRowCount(len(variables))
        for row, (name, value, origin) in enumerate(variables):
            secret = is_secret_variable(name, value)
            if secret:
                value = _HIDDEN
            for column, text in enumerate((name, value, tr(f"environment.origin.{origin}"))):
                item = QTableWidgetItem(text)
                if column == 1 and secret:
                    item.setToolTip(tr("environment.secret"))
                elif column == 1:
                    item.setToolTip(
                        value.replace(os.pathsep, os.pathsep + "\n") if name.endswith("PATH") else value
                    )
                self.table.setItem(row, column, item)
        self._filter(self.search_edit.text())

    @Slot(str)
    def _filter(self, text: str) -> None:
        wanted = text.strip().casefold()
        for row in range(self.table.rowCount()):
            shown = any(wanted in self.table.item(row, column).text().casefold() for column in (0, 1))
            self.table.setRowHidden(row, not shown)

    def retranslate_ui(self, *_args) -> None:
        tr = self.language.tr
        self.setWindowTitle(tr("environment.window_title"))
        self.intro_label.setText(tr("environment.window_intro"))
        status = [terminal_environment_status(self.language)[0], custom_environment_status(self.language)[0]]
        self.status_label.setText("\n".join(text for text in status if text))
        self.search_edit.setPlaceholderText(tr("environment.search"))
        self.table.setHorizontalHeaderLabels(
            [tr("debug.column.name"), tr("debug.column.value"), tr("debug.column.origin")]
        )
        self._fill()


__all__ = [
    "TerminalEnvironmentDialog",
    "TerminalEnvironmentPage",
    "command_environment_origins",
    "custom_environment_status",
    "is_secret_variable",
    "programs_found_through_terminal",
    "terminal_environment_status",
]
