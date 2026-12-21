"""Code source of the QC list import page: write, run and keep list-making code.

``ListGeneratorEditor`` is the "代码生成" source: a Python / Shell switch, the
code, a menu of saved templates, a menu that inserts constants and the output
of the last run. The import page runs the code through 「读取并预览」.

Templates live in two places, both reached through ``ListGeneratorTemplates``:
the project settings ("本项目") and the installation template library ("所有
项目"). ``ListGeneratorTemplatesPanel`` lists, shows and deletes them; it is
used by the "管理模板…" dialog here and, for the installation library only,
by the cross-project settings page.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QAction, QFontDatabase, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.configuration_service import ConfigurationError, ConfigurationService
from core.list_generator import (
    ListGeneratorError,
    ListGeneratorResult,
    ListGeneratorScript,
)
from core.template_service import TemplateService, TemplateServiceError
from gui_qt.field_help import install_field_help
from gui_qt.independent_windows import make_independent, show_window
from gui_qt.i18n import (
    get_or_create_language_controller,
    protect_user_text,
    translate_ui_text,
)
from gui_qt.theme import (
    CONTROL_SPACING,
    segmented_control,
    set_button_role,
    set_label_tone,
    set_tool_button,
)
from utils.logger import log_error

SCOPE_PROJECT = "project"
SCOPE_INSTALLATION = "installation"
SCOPES = (SCOPE_PROJECT, SCOPE_INSTALLATION)
LANGUAGE_LABELS = {"python": "Python", "shell": "Shell"}
MAX_SOURCE_DETAIL = 4000


def _tr(key: str, **values: object) -> str:
    return get_or_create_language_controller().tr(key, **values)


def scope_label(scope: str) -> str:
    return _tr(f"listgen.scope.{scope}")


class ListGeneratorTemplates:
    """Project and installation templates behind one small interface."""

    def __init__(
        self,
        configuration: ConfigurationService | None,
        templates: TemplateService | None,
    ) -> None:
        self.configuration = configuration
        self.templates = templates

    def available_scopes(self) -> tuple[str, ...]:
        scopes = []
        if (
            self.configuration is not None
            and self.configuration.current_project is not None
        ):
            scopes.append(SCOPE_PROJECT)
        if self.templates is not None:
            scopes.append(SCOPE_INSTALLATION)
        return tuple(scopes)

    def scripts(self, scope: str) -> tuple[ListGeneratorScript, ...]:
        if scope not in self.available_scopes():
            return ()
        if scope == SCOPE_PROJECT:
            return self.configuration.list_generator_templates()
        return self.templates.list_generators()

    def find(self, scope: str, name: str) -> ListGeneratorScript | None:
        key = str(name).strip().casefold()
        for script in self.scripts(scope):
            if script.name.casefold() == key:
                return script
        return None

    def save(self, scope: str, script: ListGeneratorScript, *, overwrite: bool) -> None:
        if scope not in self.available_scopes():
            raise ConfigurationError(_tr("listgen.scope_unavailable"))
        if scope == SCOPE_PROJECT:
            self.configuration.save_list_generator_template(script, overwrite=overwrite)
        else:
            self.templates.save_list_generator(script, overwrite=overwrite)

    def delete(self, scope: str, name: str) -> bool:
        if scope not in self.available_scopes():
            return False
        if scope == SCOPE_PROJECT:
            return self.configuration.delete_list_generator_template(name)
        return self.templates.delete_list_generator(name)


def _template_errors() -> tuple[type[Exception], ...]:
    # ConfigurationError and ListGeneratorError are ValueErrors.
    return (TemplateServiceError, ValueError, OSError)


def _monospace_edit(parent: QWidget, *, read_only: bool) -> QPlainTextEdit:
    edit = QPlainTextEdit(parent)
    edit.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    edit.setLineWrapMode(QPlainTextEdit.NoWrap)
    edit.setTabStopDistance(edit.fontMetrics().horizontalAdvance(" ") * 4)
    edit.setReadOnly(read_only)
    return edit


class SaveListGeneratorTemplateDialog(QDialog):
    """Name a piece of code and store it in this project or for all projects."""

    saved = Signal(str, str)  # scope, name

    def __init__(
        self,
        store: ListGeneratorTemplates,
        script: ListGeneratorScript,
        parent: QWidget | None = None,
        *,
        name: str = "",
        description: str = "",
        scope: str | None = None,
    ) -> None:
        super().__init__(parent)
        make_independent(self)
        self.store = store
        self.script = script
        self.setObjectName("saveListGeneratorTemplateDialog")
        self.setWindowTitle(_tr("listgen.save.title"))
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit(name, self)
        self.name_edit.setObjectName("listGeneratorTemplateName")
        self.name_edit.setPlaceholderText(_tr("listgen.save.name_placeholder"))
        protect_user_text(self.name_edit, "text")
        self.description_edit = QLineEdit(description, self)
        self.description_edit.setObjectName("listGeneratorTemplateDescription")
        self.description_edit.setPlaceholderText(_tr("listgen.save.description_placeholder"))
        protect_user_text(self.description_edit, "text")
        form.addRow(_tr("listgen.save.name"), self.name_edit)
        form.addRow(_tr("listgen.save.description"), self.description_edit)
        scope_row = QHBoxLayout()
        self.scope_group = QButtonGroup(self)
        self.scope_buttons: dict[str, QRadioButton] = {}
        available = store.available_scopes()
        for item in SCOPES:
            button = QRadioButton(scope_label(item), self)
            button.setEnabled(item in available)
            self.scope_group.addButton(button)
            self.scope_buttons[item] = button
            scope_row.addWidget(button)
        scope_row.addStretch(1)
        chosen = scope if scope in available else (available[0] if available else None)
        if chosen is not None:
            self.scope_buttons[chosen].setChecked(True)
        form.addRow(_tr("listgen.save.scope"), scope_row)
        layout.addLayout(form)
        self.error_label = QLabel("", self)
        self.error_label.setObjectName("listGeneratorTemplateError")
        self.error_label.setWordWrap(True)
        set_label_tone(self.error_label, "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.resize(460, self.sizeHint().height())

    def selected_scope(self) -> str | None:
        for scope, button in self.scope_buttons.items():
            if button.isChecked():
                return scope
        return None

    def _confirm_overwrite(self, scope: str, name: str) -> bool:
        answer = QMessageBox.question(
            self,
            _tr("listgen.save.overwrite_title"),
            _tr("listgen.save.overwrite", scope=scope_label(scope), name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))

    @Slot()
    def save(self) -> bool:
        scope = self.selected_scope()
        if scope is None:
            self.set_error(_tr("listgen.scope_unavailable"))
            return False
        try:
            named = self.script.named(self.name_edit.text(), self.description_edit.text())
            existing = self.store.find(scope, named.name)
            overwrite = existing is not None
            if overwrite and not self._confirm_overwrite(scope, existing.name):
                return False
            self.store.save(scope, named, overwrite=overwrite)
        except _template_errors() as exc:
            self.set_error(translate_ui_text(str(exc)))
            return False
        self.saved.emit(scope, named.name)
        self.accept()
        return True


class ListGeneratorTemplatesPanel(QWidget):
    """List saved list-making code by scope; show it, delete it, maybe load it."""

    loadRequested = Signal(object)  # ListGeneratorScript
    changed = Signal()

    NAME_ROLE = int(Qt.ItemDataRole.UserRole) + 1

    def __init__(
        self,
        store: ListGeneratorTemplates,
        parent: QWidget | None = None,
        *,
        scopes: tuple[str, ...] = SCOPES,
        loadable: bool = True,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.scopes = tuple(scope for scope in scopes if scope in SCOPES)
        self.loadable = loadable
        self._scope = self.scopes[0] if self.scopes else SCOPE_INSTALLATION
        self.setObjectName("listGeneratorTemplatesPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(CONTROL_SPACING)

        self.scope_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for scope in self.scopes:
            button = QPushButton(self)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, value=scope: self.set_scope(value))
            group.addButton(button)
            self.scope_buttons[scope] = button
        self.scope_track = segmented_control(self, tuple(self.scope_buttons.values()))
        self.scope_track.setVisible(len(self.scopes) > 1)
        layout.addWidget(self.scope_track, 0, Qt.AlignmentFlag.AlignLeft)

        self.message_label = QLabel("", self)
        self.message_label.setObjectName("listGeneratorTemplatesMessage")
        self.message_label.setWordWrap(True)
        self.message_label.setProperty("role", "secondary")
        layout.addWidget(self.message_label)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.setChildrenCollapsible(False)
        self.template_list = QListWidget(splitter)
        self.template_list.setObjectName("listGeneratorTemplateList")
        protect_user_text(self.template_list, "items")
        detail = QWidget(splitter)
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        self.description_label = QLabel("", detail)
        self.description_label.setObjectName("listGeneratorTemplateDescriptionLabel")
        self.description_label.setWordWrap(True)
        protect_user_text(self.description_label, "text")
        detail_layout.addWidget(self.description_label)
        self.code_view = _monospace_edit(detail, read_only=True)
        self.code_view.setObjectName("listGeneratorTemplateCode")
        detail_layout.addWidget(self.code_view, 1)
        splitter.addWidget(self.template_list)
        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.delete_button = QPushButton(self)
        self.delete_button.setObjectName("listGeneratorTemplateDelete")
        set_tool_button(self.delete_button, "trash")
        self.delete_button.clicked.connect(self.delete_selected)
        actions.addWidget(self.delete_button)
        self.load_button = QPushButton(self)
        self.load_button.setObjectName("listGeneratorTemplateLoad")
        set_button_role(self.load_button, "primary")
        self.load_button.clicked.connect(self.load_selected)
        self.load_button.setVisible(loadable)
        actions.addWidget(self.load_button)
        layout.addLayout(actions)

        self.template_list.currentRowChanged.connect(lambda _row: self._show_selected())
        self.template_list.itemDoubleClicked.connect(lambda _item: self.load_selected())
        get_or_create_language_controller().languageChanged.connect(self.retranslate_ui)
        self.retranslate_ui()
        self.refresh()

    @property
    def scope(self) -> str:
        return self._scope

    def showEvent(self, event) -> None:  # noqa: N802
        # Templates may have been saved elsewhere (the import page) meanwhile.
        self.refresh()
        super().showEvent(event)

    def set_scope(self, scope: str) -> None:
        if scope not in self.scopes:
            raise ValueError(f"unknown template scope: {scope}")
        self._scope = scope
        self.refresh()

    @Slot()
    def retranslate_ui(self, *_args) -> None:
        for scope, button in self.scope_buttons.items():
            button.setText(scope_label(scope))
        self.delete_button.setText(_tr("listgen.manage.delete"))
        self.load_button.setText(_tr("listgen.manage.load"))
        self.code_view.setPlaceholderText(_tr("listgen.manage.select"))
        self._update_message()

    def refresh(self, select: str | None = None) -> None:
        if self._scope in self.scope_buttons:
            self.scope_buttons[self._scope].setChecked(True)
        current = select or self.selected_name()
        self.template_list.blockSignals(True)
        self.template_list.clear()
        self._error = ""
        try:
            scripts = self.store.scripts(self._scope)
        except _template_errors() as exc:
            scripts = ()
            self._error = str(exc)
        for script in scripts:
            item = QListWidgetItem(f"{script.name}  ·  {LANGUAGE_LABELS[script.language]}")
            item.setData(self.NAME_ROLE, script.name)
            item.setToolTip(script.description or script.name)
            self.template_list.addItem(item)
            if current is not None and script.name.casefold() == current.casefold():
                self.template_list.setCurrentItem(item)
        if self.template_list.currentRow() < 0 and self.template_list.count():
            self.template_list.setCurrentRow(0)
        self.template_list.blockSignals(False)
        self._scripts = {script.name: script for script in scripts}
        self._show_selected()
        self._update_message()

    def _update_message(self) -> None:
        if getattr(self, "_error", ""):
            text = translate_ui_text(self._error)
        elif self._scope not in self.store.available_scopes():
            text = _tr("listgen.manage.no_project")
        elif not self.template_list.count():
            text = _tr("listgen.manage.empty")
        else:
            text = _tr(f"listgen.manage.where.{self._scope}")
        self.message_label.setText(text)

    def selected_name(self) -> str | None:
        item = self.template_list.currentItem()
        return None if item is None else str(item.data(self.NAME_ROLE))

    def selected_script(self) -> ListGeneratorScript | None:
        name = self.selected_name()
        return None if name is None else getattr(self, "_scripts", {}).get(name)

    def _show_selected(self) -> None:
        script = self.selected_script()
        self.description_label.setText(script.description if script else "")
        self.description_label.setVisible(bool(script and script.description))
        self.code_view.setPlainText(script.code if script else "")
        self.delete_button.setEnabled(script is not None)
        self.load_button.setEnabled(script is not None)

    def _confirm_delete(self, name: str) -> bool:
        answer = QMessageBox.question(
            self,
            _tr("listgen.manage.delete_title"),
            _tr("listgen.manage.delete_confirm", scope=scope_label(self._scope), name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    @Slot()
    def delete_selected(self) -> bool:
        name = self.selected_name()
        if name is None or not self._confirm_delete(name):
            return False
        try:
            deleted = self.store.delete(self._scope, name)
        except _template_errors() as exc:
            self._error = str(exc)
            self._update_message()
            return False
        self.refresh()
        if deleted:
            self.changed.emit()
        return deleted

    @Slot()
    def load_selected(self) -> bool:
        script = self.selected_script()
        if script is None or not self.loadable:
            return False
        self.loadRequested.emit(script)
        return True


class ListGeneratorTemplatesDialog(QDialog):
    """Both template scopes with load and delete, opened from the editor."""

    def __init__(
        self,
        store: ListGeneratorTemplates,
        parent: QWidget | None = None,
        *,
        scope: str | None = None,
    ) -> None:
        super().__init__(parent)
        make_independent(self)
        self.setObjectName("listGeneratorTemplatesDialog")
        self.setWindowTitle(_tr("listgen.manage.title"))
        layout = QVBoxLayout(self)
        self.panel = ListGeneratorTemplatesPanel(store, self)
        if scope in self.panel.scopes:
            self.panel.set_scope(scope)
        layout.addWidget(self.panel, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.panel.loadRequested.connect(lambda _script: self.accept())
        self.resize(760, 460)


class ListGeneratorEditor(QWidget):
    """Write the code that builds a QC list draft (Python or Shell)."""

    runRequested = Signal()
    stopRequested = Signal()

    def __init__(
        self,
        store: ListGeneratorTemplates,
        constants: Callable[[], dict],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self._constants = constants
        self._language = "python"
        self._buffers = {"python": "", "shell": ""}
        self._running = False
        self._loaded_template: tuple[str, str] | None = None  # (name, code)
        self.save_dialog: SaveListGeneratorTemplateDialog | None = None
        self.templates_dialog: ListGeneratorTemplatesDialog | None = None
        self.setObjectName("listGeneratorEditor")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(CONTROL_SPACING)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(CONTROL_SPACING)
        self.language_group = QButtonGroup(self)
        self.language_group.setExclusive(True)
        self.python_button = QPushButton(LANGUAGE_LABELS["python"], self)
        self.shell_button = QPushButton(LANGUAGE_LABELS["shell"], self)
        for language, button in (("python", self.python_button), ("shell", self.shell_button)):
            button.setCheckable(True)
            self.language_group.addButton(button)
            button.clicked.connect(
                lambda _checked=False, value=language: self.set_language(value)
            )
        self.language_track = segmented_control(
            self,
            (self.python_button, self.shell_button),
            object_name="listGeneratorLanguage",
        )
        toolbar.addWidget(self.language_track)
        self.templates_button = QToolButton(self)
        self.templates_button.setObjectName("listGeneratorTemplatesButton")
        self.templates_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.templates_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        set_tool_button(self.templates_button, "layers")
        self.templates_menu = QMenu(self.templates_button)
        self.templates_menu.aboutToShow.connect(self._fill_templates_menu)
        self.templates_button.setMenu(self.templates_menu)
        toolbar.addWidget(self.templates_button)
        self.constants_button = QToolButton(self)
        self.constants_button.setObjectName("listGeneratorConstantsButton")
        self.constants_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.constants_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        set_tool_button(self.constants_button, "braces")
        self.constants_menu = QMenu(self.constants_button)
        self.constants_menu.aboutToShow.connect(self._fill_constants_menu)
        self.constants_button.setMenu(self.constants_menu)
        toolbar.addWidget(self.constants_button)
        toolbar.addStretch(1)
        self.stop_button = QPushButton(self)
        self.stop_button.setObjectName("listGeneratorStopButton")
        set_button_role(self.stop_button, "quiet")
        self.stop_button.clicked.connect(self.stopRequested)
        self.stop_button.hide()
        toolbar.addWidget(self.stop_button)
        layout.addLayout(toolbar)

        self.hint_label = QLabel("", self)
        self.hint_label.setObjectName("listGeneratorHint")
        self.hint_label.setProperty("role", "meta")
        self.hint_label.setWordWrap(True)
        self.hint_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.hint_label)

        self.code_edit = _monospace_edit(self, read_only=False)
        self.code_edit.setObjectName("listGeneratorCode")
        self.code_edit.setMinimumHeight(150)
        self.code_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self.code_edit, 1)

        self.status_label = QLabel("", self)
        self.status_label.setObjectName("listGeneratorStatus")
        self.status_label.setProperty("role", "secondary")
        self.status_label.setWordWrap(True)
        self.status_label.hide()
        layout.addWidget(self.status_label)
        self.output_edit = _monospace_edit(self, read_only=True)
        self.output_edit.setObjectName("listGeneratorOutput")
        self.output_edit.setMaximumBlockCount(5_000)
        self.output_edit.hide()
        layout.addWidget(self.output_edit)

        for sequence in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(sequence), self.code_edit)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(self.runRequested)
        install_field_help(self.language_track, "help.import.code_language")
        install_field_help(self.templates_button, "help.import.code_templates")
        install_field_help(self.constants_button, "help.import.code_constants")
        install_field_help(self.code_edit, "help.import.code")
        get_or_create_language_controller().languageChanged.connect(self.retranslate_ui)
        self.python_button.setChecked(True)
        self.retranslate_ui()

    # ---- state -----------------------------------------------------------

    @property
    def language(self) -> str:
        return self._language

    def code(self) -> str:
        return self.code_edit.toPlainText()

    def set_code(self, code: str) -> None:
        self.code_edit.setPlainText(code)

    def script(self) -> ListGeneratorScript:
        """The code in the editor; raises ``ListGeneratorError`` when unusable."""

        return ListGeneratorScript(self._language, self.code())

    def source_description(self) -> tuple[str, str]:
        """(short name, detail) of the code for the draft summary and journal."""

        language = LANGUAGE_LABELS[self._language]
        code = self.code()
        if self._loaded_template is not None and self._loaded_template[1] == code:
            label = _tr("journal.source.code_template", language=language, name=self._loaded_template[0])
        else:
            label = _tr("journal.source.code", language=language)
        detail = code.strip()
        if len(detail) > MAX_SOURCE_DETAIL:
            detail = detail[:MAX_SOURCE_DETAIL] + "…"
        return label, detail

    def set_language(self, language: str) -> None:
        if language not in LANGUAGE_LABELS:
            raise ValueError(f"unknown language: {language}")
        if language == self._language:
            {"python": self.python_button, "shell": self.shell_button}[language].setChecked(True)
            return
        # Each language keeps its own code while the other one is shown.
        self._buffers[self._language] = self.code()
        self._language = language
        {"python": self.python_button, "shell": self.shell_button}[language].setChecked(True)
        self.set_code(self._buffers.get(language, ""))
        self._retranslate_language_texts()

    def set_running(self, running: bool) -> None:
        self._running = bool(running)
        self.code_edit.setReadOnly(self._running)
        for widget in (
            self.python_button,
            self.shell_button,
            self.templates_button,
            self.constants_button,
        ):
            widget.setEnabled(not self._running)
        self.stop_button.setVisible(self._running)
        self.stop_button.setEnabled(self._running)
        self.stop_button.setText(_tr("listgen.stop"))
        if self._running:
            self.status_label.setText(_tr("listgen.running"))
            self.status_label.show()
        elif self.status_label.text() == _tr("listgen.running"):
            # The run ended without a result to show (e.g. a settings error).
            self.clear_result()

    def set_stopping(self) -> None:
        self.stop_button.setEnabled(False)
        self.stop_button.setText(_tr("python.stopping"))

    def show_result(self, result: ListGeneratorResult) -> None:
        """Show what the last run printed and how it ended."""

        seconds = f"{result.elapsed:.2f}"
        language = LANGUAGE_LABELS.get(result.language, result.language)
        if result.cancelled:
            status = _tr("listgen.result.stopped", language=language)
        elif result.ok:
            status = _tr(
                "listgen.result.done",
                language=language,
                seconds=seconds,
                rows=f"{len(result.frame):,}",
                columns=f"{len(result.frame.columns):,}",
                detected=_tr(f"listgen.detected.{result.detected}"),
            )
        else:
            status = _tr("listgen.result.failed", language=language, seconds=seconds)
        self.status_label.setText(status)
        self.status_label.show()
        parts = [translate_ui_text(note) for note in result.notes]
        if result.output.strip():
            parts.append(result.output.rstrip())
        if result.error and not result.cancelled:
            # The full error (a traceback for Python) sits next to the code.
            parts.append(translate_ui_text(result.error.rstrip()))
        text = "\n".join(parts)
        self.output_edit.setPlainText(text)
        # As tall as the output, up to about eight lines (then it scrolls).
        lines = max(2, min(8, text.count("\n") + 1))
        self.output_edit.setFixedHeight(
            self.output_edit.fontMetrics().lineSpacing() * lines
            + 2 * self.output_edit.frameWidth()
            + 16
        )
        self.output_edit.setVisible(bool(parts))

    def clear_result(self) -> None:
        self.status_label.clear()
        self.status_label.hide()
        self.output_edit.clear()
        self.output_edit.hide()

    # ---- menus -------------------------------------------------------------

    def _fill_templates_menu(self) -> None:
        menu = self.templates_menu
        menu.clear()
        for scope in self.store.available_scopes():
            header = menu.addSection(scope_label(scope))
            header.setEnabled(False)
            try:
                scripts = self.store.scripts(scope)
            except _template_errors() as exc:
                broken = menu.addAction(translate_ui_text(str(exc)))
                broken.setEnabled(False)
                continue
            if not scripts:
                empty = menu.addAction(_tr("listgen.templates.none"))
                empty.setEnabled(False)
            for script in scripts:
                action = menu.addAction(f"{script.name}  ·  {LANGUAGE_LABELS[script.language]}")
                protect_user_text(action, "text", "toolTip")
                action.setToolTip(script.description or script.name)
                action.triggered.connect(
                    lambda _checked=False, value=script: self.load_template(value)
                )
        menu.addSeparator()
        save = menu.addAction(_tr("listgen.templates.save"))
        save.setObjectName("listGeneratorSaveTemplateAction")
        save.setEnabled(bool(self.code().strip()) and bool(self.store.available_scopes()))
        save.triggered.connect(lambda _checked=False: self.open_save_dialog())
        manage = menu.addAction(_tr("listgen.templates.manage"))
        manage.setEnabled(bool(self.store.available_scopes()))
        manage.triggered.connect(lambda _checked=False: self.open_templates_dialog())

    def _fill_constants_menu(self) -> None:
        menu = self.constants_menu
        menu.clear()
        try:
            constants = dict(self._constants() or {})
        except Exception as exc:  # noqa: BLE001 - the failure is shown and logged
            log_error(
                f"读取常量失败: {type(exc).__name__}: {exc}",
                "ListGeneratorEditor",
                show_popup=False,
            )
            failed = menu.addAction(
                f"{translate_ui_text('读取常量失败')}: {translate_ui_text(str(exc))}"
            )
            failed.setEnabled(False)
            return
        if not constants:
            empty = menu.addAction(_tr("listgen.constants.none"))
            empty.setEnabled(False)
            return
        for name, value in constants.items():
            shown = str(value)
            if len(shown) > 50:
                shown = shown[:49] + "…"
            action = menu.addAction(f"{name} = {shown}")
            protect_user_text(action, "text")
            action.triggered.connect(
                lambda _checked=False, constant=str(name): self.insert_constant(constant)
            )

    def constant_reference(self, name: str) -> str:
        if self._language == "python":
            return f"const[{name!r}]"
        return "{" + name + "}"

    def insert_constant(self, name: str) -> None:
        if self._running:
            return
        self.code_edit.insertPlainText(self.constant_reference(name))
        self.code_edit.setFocus()

    # ---- templates ---------------------------------------------------------

    def _confirm_replace(self, name: str) -> bool:
        answer = QMessageBox.question(
            self,
            _tr("listgen.replace.title"),
            _tr("listgen.replace.confirm", name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def load_template(self, script: ListGeneratorScript) -> bool:
        if self._running:
            return False
        if script.language != self._language:
            self.set_language(script.language)
        current = self.code().strip()
        if current and current != script.code.strip() and not self._confirm_replace(script.name):
            return False
        self.set_code(script.code)
        self._loaded_template = (script.name, script.code)
        self.clear_result()
        return True

    def open_save_dialog(self) -> SaveListGeneratorTemplateDialog | None:
        try:
            script = self.script()
        except ListGeneratorError:
            return None
        name = description = ""
        if self._loaded_template is not None:
            name = self._loaded_template[0]
        if self.save_dialog is not None:
            self.save_dialog.close()
        dialog = SaveListGeneratorTemplateDialog(
            self.store, script, self, name=name, description=description,
        )
        dialog.saved.connect(self._template_saved)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.destroyed.connect(lambda _obj=None: setattr(self, "save_dialog", None))
        self.save_dialog = dialog
        show_window(dialog)
        return dialog

    @Slot(str, str)
    def _template_saved(self, scope: str, name: str) -> None:
        self._loaded_template = (name, self.code())
        self.status_label.setText(
            _tr("listgen.save.done", name=name, scope=scope_label(scope))
        )
        self.status_label.show()

    def open_templates_dialog(self) -> ListGeneratorTemplatesDialog | None:
        if not self.store.available_scopes():
            return None
        if self.templates_dialog is not None:
            self.templates_dialog.close()
        dialog = ListGeneratorTemplatesDialog(self.store, self)
        dialog.panel.loadRequested.connect(self.load_template)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.destroyed.connect(lambda _obj=None: setattr(self, "templates_dialog", None))
        self.templates_dialog = dialog
        show_window(dialog)
        return dialog

    # ---- language ----------------------------------------------------------

    def _retranslate_language_texts(self) -> None:
        self.hint_label.setText(_tr(f"listgen.hint.{self._language}"))
        self.code_edit.setPlaceholderText(_tr(f"listgen.placeholder.{self._language}"))

    @Slot()
    def retranslate_ui(self, *_args) -> None:
        self.templates_button.setText(_tr("listgen.templates"))
        self.constants_button.setText(_tr("listgen.constants"))
        self.stop_button.setText(_tr("listgen.stop"))
        self.language_track.setAccessibleName(_tr("listgen.language"))
        self.code_edit.setAccessibleName(_tr("listgen.code"))
        self.output_edit.setAccessibleName(_tr("listgen.output"))
        self._retranslate_language_texts()


__all__ = [
    "ListGeneratorEditor",
    "ListGeneratorTemplates",
    "ListGeneratorTemplatesDialog",
    "ListGeneratorTemplatesPanel",
    "SCOPE_INSTALLATION",
    "SCOPE_PROJECT",
    "SaveListGeneratorTemplateDialog",
    "scope_label",
]
