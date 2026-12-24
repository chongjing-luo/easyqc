"""Writing code and keeping it as templates: the parts every code box shares.

``CodeEditor`` is a code box with its output below, a menu of saved templates
(its button names the loaded one), a menu that inserts constants, and the same
code in a window of its own (``CodeWindow``). What the code does and how it is
run belongs to the page: ``ListGeneratorEditor`` (QC list import › 代码生成) and
``PythonColumnPage`` (新增列 › Python) are both this editor.

``CodeKind`` says what differs between them. Templates are kept per kind, in
two places reached through ``CodeTemplates``: the project settings ("本项目")
and the installation ("所有项目"). ``CodeTemplatesPanel`` lists and deletes them
and edits their name and remark; the "管理模板…" window and the cross-project
settings page use it. The templates that come with EasyQC ("内置",
``core.builtin_templates``) are in the menu only: they can be loaded, not changed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QSize, Qt, Signal, Slot
from PySide6.QtGui import QKeySequence, QShortcut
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

from core.builtin_templates import builtin_templates
from core.configuration_service import ConfigurationError, ConfigurationService
from core.constant_values import PROJECT_DIR
from core.list_generator import (
    COLUMN_CODE,
    LIST_CODE,
    ListGeneratorError,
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
    code_font,
    segmented_control,
    set_button_role,
    set_label_tone,
    set_tool_button,
    size_window_to_screen,
)
from utils.logger import log_error
from utils.record_text import english_text

SCOPE_PROJECT = "project"
SCOPE_INSTALLATION = "installation"
SCOPES = (SCOPE_PROJECT, SCOPE_INSTALLATION)
# Comes with EasyQC: loaded from the menu, never a place to save to.
SCOPE_BUILTIN = "builtin"


@dataclass(frozen=True)
class CodeKind:
    """One purpose of code: where its templates are kept and what it is called.

    ``texts`` is the prefix of the messages that differ between kinds, and of
    their help texts (``help.<texts>.…``).
    """

    key: str
    languages: tuple[str, ...]
    texts: str

    def tr(self, name: str, **values: object) -> str:
        return _tr(f"{self.texts}.{name}", **values)

    def template_label(self, script: ListGeneratorScript, separator: str) -> str:
        """The name, with the language where there is a choice of it."""

        if len(self.languages) == 1:
            return script.name
        return f"{script.name}{separator}{_tr(f'listgen.language.{script.language}')}"


LIST_CODE_KIND = CodeKind(LIST_CODE, ("python", "shell"), "listcode")
COLUMN_CODE_KIND = CodeKind(COLUMN_CODE, ("python",), "columncode")


def _tr(key: str, **values: object) -> str:
    return get_or_create_language_controller().tr(key, **values)


def scope_label(scope: str) -> str:
    return _tr(f"listgen.scope.{scope}")


class CodeTemplates:
    """The templates of one kind, in the project and in the installation."""

    def __init__(
        self,
        configuration: ConfigurationService | None,
        templates: TemplateService | None,
        kind: CodeKind = LIST_CODE_KIND,
    ) -> None:
        self.configuration = configuration
        self.templates = templates
        self.kind = kind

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

    def menu_scopes(self) -> tuple[str, ...]:
        """The places the menu lists: where templates are kept, then the built-in ones."""

        built_in = (SCOPE_BUILTIN,) if builtin_templates(self.kind.key) else ()
        return (*self.available_scopes(), *built_in)

    def _keeper(self, scope: str) -> ConfigurationService | TemplateService:
        """Both keep templates through the same methods."""

        if scope not in self.available_scopes():
            raise ConfigurationError(_tr("listgen.scope_unavailable"))
        return self.configuration if scope == SCOPE_PROJECT else self.templates

    def scripts(self, scope: str) -> tuple[ListGeneratorScript, ...]:
        if scope == SCOPE_BUILTIN:
            return builtin_templates(self.kind.key)
        if scope not in self.available_scopes():
            return ()
        return self._keeper(scope).code_templates(self.kind.key)

    def find(self, scope: str, name: str) -> ListGeneratorScript | None:
        key = str(name).strip().casefold()
        for script in self.scripts(scope):
            if script.name.casefold() == key:
                return script
        return None

    def save(self, scope: str, script: ListGeneratorScript, *, overwrite: bool) -> None:
        self._keeper(scope).save_code_template(
            script, overwrite=overwrite, kind=self.kind.key
        )

    def edit(self, scope: str, name: str, *, new_name: str, description: str) -> None:
        """Change a template's name and remark; its code stays."""

        self._keeper(scope).edit_code_template(
            name, new_name=new_name, description=description, kind=self.kind.key
        )

    def delete(self, scope: str, name: str) -> bool:
        if scope not in self.available_scopes():
            return False
        return self._keeper(scope).delete_code_template(name, kind=self.kind.key)


def _template_errors() -> tuple[type[Exception], ...]:
    # ConfigurationError and ListGeneratorError are ValueErrors.
    return (TemplateServiceError, ValueError, OSError)


def _monospace_edit(parent: QWidget, *, read_only: bool) -> QPlainTextEdit:
    edit = QPlainTextEdit(parent)
    edit.setFont(code_font())
    edit.setLineWrapMode(QPlainTextEdit.NoWrap)
    edit.setTabStopDistance(edit.fontMetrics().horizontalAdvance(" ") * 4)
    edit.setReadOnly(read_only)
    return edit


def _remark_edit(parent: QWidget, kind: CodeKind, *, lines: int = 3) -> QPlainTextEdit:
    """A small box for a template's remark; Tab leaves it."""

    edit = QPlainTextEdit(parent)
    edit.setTabChangesFocus(True)
    edit.setFixedHeight(edit.fontMetrics().lineSpacing() * lines + 22)
    edit.setPlaceholderText(kind.tr("remark_placeholder"))
    protect_user_text(edit, "text")
    return edit


class _CodeAndOutput(QSplitter):
    """The code above what it printed; the divider between them can be moved.

    With ``source`` it is a second view of the same two texts.
    """

    OUTPUT_LINES = 12  # The output opens as tall as its text, up to this.

    def __init__(self, parent: QWidget, source: "_CodeAndOutput | None" = None) -> None:
        super().__init__(Qt.Orientation.Vertical, parent)
        self.setChildrenCollapsible(False)
        self._moved = False
        self.code_edit = _monospace_edit(self, read_only=False)
        self.code_edit.setMinimumHeight(110)
        self.output_edit = _monospace_edit(self, read_only=True)
        self.output_edit.setMinimumHeight(56)
        if source is not None:
            self.code_edit.setDocument(source.code_edit.document())
            self.output_edit.setDocument(source.output_edit.document())
            self.code_edit.setPlaceholderText(source.code_edit.placeholderText())
        else:
            self.output_edit.setMaximumBlockCount(5_000)
        self.addWidget(self.code_edit)
        self.addWidget(self.output_edit)
        self.setStretchFactor(0, 1)
        self.setStretchFactor(1, 0)
        self.output_edit.hide()
        self.splitterMoved.connect(self._remember_moved)

    def sizeHint(self) -> QSize:  # noqa: N802
        """The height asked for in a low window; a higher one gives more."""

        hint = super().sizeHint()
        return QSize(hint.width(), 150 if self.output_edit.isHidden() else 270)

    @Slot(int, int)
    def _remember_moved(self, _position: int, _index: int) -> None:
        self._moved = True

    def show_output(self, *, at_end: bool) -> None:
        """Show the output text if there is any, at its start or its end."""

        text = self.output_edit.toPlainText()
        first = self.output_edit.isHidden()
        self.output_edit.setVisible(bool(text))
        if not text:
            return
        if not self._moved or first:
            lines = max(2, min(self.OUTPUT_LINES, text.count("\n") + 1))
            wanted = self.output_edit.fontMetrics().lineSpacing() * lines + 20
            # The code keeps at least half of the room.
            wanted = min(wanted, max(56, self.height() // 2))
            self.setSizes([max(1, self.height() - wanted), wanted])
        bar = self.output_edit.verticalScrollBar()
        bar.setValue(bar.maximum() if at_end else 0)


class SaveCodeTemplateDialog(QDialog):
    """Name a piece of code and store it in this project or for all projects."""

    saved = Signal(str, str)  # scope, name

    def __init__(
        self,
        store: CodeTemplates,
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
        self.name_edit.setPlaceholderText(store.kind.tr("name_placeholder"))
        protect_user_text(self.name_edit, "text")
        self.description_edit = _remark_edit(self, store.kind)
        self.description_edit.setObjectName("listGeneratorTemplateDescription")
        self.description_edit.setPlainText(description)
        self._description_given = bool(description)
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
        self.resize(520, self.sizeHint().height())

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
            named = self.script.named(
                self.name_edit.text(), self.description_edit.toPlainText()
            )
            existing = self.store.find(scope, named.name)
            overwrite = existing is not None
            if overwrite and not named.description and not self._description_given:
                # The stored remark was never shown here, so it is not dropped.
                named = named.named(named.name, existing.description)
            if overwrite and not self._confirm_overwrite(scope, existing.name):
                return False
            self.store.save(scope, named, overwrite=overwrite)
        except _template_errors() as exc:
            self.set_error(translate_ui_text(str(exc)))
            return False
        self.saved.emit(scope, named.name)
        self.accept()
        return True


class CodeTemplatesPanel(QWidget):
    """List saved code by scope; edit its name and remark, delete it, maybe load it."""

    loadRequested = Signal(object)  # ListGeneratorScript
    templateChanged = Signal(str, str, str)  # scope, name before, name now ("" = deleted)

    NAME_ROLE = int(Qt.ItemDataRole.UserRole) + 1

    def __init__(
        self,
        store: CodeTemplates,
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
        # Long names wrap instead of running out of the list.
        self.template_list.setWordWrap(True)
        self.template_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.template_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.template_list.setMinimumWidth(200)
        protect_user_text(self.template_list, "items")
        detail = QWidget(splitter)
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.name_label = QLabel(detail)
        self.name_edit = QLineEdit(detail)
        self.name_edit.setObjectName("listGeneratorTemplateEditName")
        protect_user_text(self.name_edit, "text")
        self.description_label = QLabel(detail)
        self.description_edit = _remark_edit(detail, store.kind)
        self.description_edit.setObjectName("listGeneratorTemplateEditDescription")
        self.name_label.setBuddy(self.name_edit)
        self.description_label.setBuddy(self.description_edit)
        form.addRow(self.name_label, self.name_edit)
        form.addRow(self.description_label, self.description_edit)
        detail_layout.addLayout(form)
        self.code_view = _monospace_edit(detail, read_only=True)
        self.code_view.setObjectName("listGeneratorTemplateCode")
        detail_layout.addWidget(self.code_view, 1)
        splitter.addWidget(self.template_list)
        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([280, 620])
        layout.addWidget(splitter, 1)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("listGeneratorTemplatesError")
        self.error_label.setWordWrap(True)
        set_label_tone(self.error_label, "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        actions = QHBoxLayout()
        self.delete_button = QPushButton(self)
        self.delete_button.setObjectName("listGeneratorTemplateDelete")
        set_tool_button(self.delete_button, "trash")
        self.delete_button.clicked.connect(self.delete_selected)
        actions.addWidget(self.delete_button)
        actions.addStretch(1)
        self.save_button = QPushButton(self)
        self.save_button.setObjectName("listGeneratorTemplateSaveChanges")
        set_button_role(self.save_button, "secondary")
        self.save_button.clicked.connect(self.save_changes)
        actions.addWidget(self.save_button)
        self.load_button = QPushButton(self)
        self.load_button.setObjectName("listGeneratorTemplateLoad")
        set_button_role(self.load_button, "primary")
        self.load_button.clicked.connect(self.load_selected)
        self.load_button.setVisible(loadable)
        actions.addWidget(self.load_button)
        layout.addLayout(actions)

        self._shown: ListGeneratorScript | None = None
        self.name_edit.textChanged.connect(self._sync_actions)
        self.description_edit.textChanged.connect(self._sync_actions)
        self.template_list.currentRowChanged.connect(lambda _row: self._selection_changed())
        self.template_list.itemDoubleClicked.connect(lambda _item: self.load_selected())
        get_or_create_language_controller().languageChanged.connect(self.retranslate_ui)
        self.retranslate_ui()
        self.refresh()

    @property
    def scope(self) -> str:
        return self._scope

    def showEvent(self, event) -> None:  # noqa: N802
        # Templates may have been saved elsewhere (a code box) meanwhile.
        if not self.has_edits():
            self.refresh()
        super().showEvent(event)

    def set_scope(self, scope: str) -> None:
        if scope not in self.scopes:
            raise ValueError(f"unknown template scope: {scope}")
        if scope != self._scope and not self.leave_edits():
            self.scope_buttons[self._scope].setChecked(True)
            return
        self._scope = scope
        self.refresh()

    @Slot()
    def retranslate_ui(self, *_args) -> None:
        for scope, button in self.scope_buttons.items():
            button.setText(scope_label(scope))
        self.name_label.setText(_tr("listgen.save.name"))
        self.description_label.setText(_tr("listgen.save.description"))
        self.description_edit.setPlaceholderText(
            self.store.kind.tr("remark_placeholder")
        )
        self.save_button.setText(_tr("listgen.manage.save"))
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
            # No-break spaces: a long name wraps, the language is not left alone.
            item = QListWidgetItem(
                self.store.kind.template_label(script, "\u00a0·\u00a0")
            )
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
            text = self.store.kind.tr("no_templates")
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
        self._shown = script
        self.set_error("")
        self.name_edit.setText(script.name if script else "")
        self.description_edit.setPlainText(script.description if script else "")
        self.code_view.setPlainText(script.code if script else "")
        for widget in (self.name_edit, self.description_edit):
            widget.setEnabled(script is not None)
        self._sync_actions()

    @Slot()
    def _sync_actions(self) -> None:
        self.delete_button.setEnabled(self._shown is not None)
        self.load_button.setEnabled(self._shown is not None)
        self.save_button.setEnabled(self.has_edits())

    def set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))

    # ---- name and remark ---------------------------------------------------

    def has_edits(self) -> bool:
        """Whether the shown name or remark differs from the stored one."""

        shown = self._shown
        return shown is not None and (
            self.name_edit.text().strip(), self.description_edit.toPlainText().strip()
        ) != (shown.name, shown.description)

    @Slot()
    def save_changes(self) -> bool:
        """Store the shown name and remark; False when nothing was stored."""

        if not self.has_edits():
            return False
        before, name = self._shown.name, self.name_edit.text().strip()
        try:
            self.store.edit(
                self._scope, before, new_name=name,
                description=self.description_edit.toPlainText(),
            )
        except _template_errors() as exc:
            self.set_error(translate_ui_text(str(exc)))
            return False
        self.refresh(select=name)
        self.templateChanged.emit(self._scope, before, name)
        return True

    def discard_edits(self) -> None:
        self._show_selected()

    def _ask_unsaved(self) -> QMessageBox.StandardButton:
        return QMessageBox.question(
            self,
            _tr("listgen.manage.unsaved_title"),
            _tr("listgen.manage.unsaved", name=self._shown.name),
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )

    def leave_edits(self) -> bool:
        """Before another template is shown: save or drop edits, or stay (False)."""

        if not self.has_edits():
            return True
        answer = self._ask_unsaved()
        if answer == QMessageBox.StandardButton.Save:
            return self.save_changes()
        if answer == QMessageBox.StandardButton.Discard:
            self.discard_edits()
            return True
        return False

    def _selection_changed(self) -> None:
        if not self.has_edits():
            self._show_selected()
            return
        chosen, shown = self.selected_name(), self._shown.name
        # The edited template stays selected while the question is open.
        self._select(shown)
        if self.leave_edits():
            self.refresh(select=chosen)

    def _select(self, name: str) -> None:
        self.template_list.blockSignals(True)
        for row in range(self.template_list.count()):
            if self.template_list.item(row).data(self.NAME_ROLE) == name:
                self.template_list.setCurrentRow(row)
        self.template_list.blockSignals(False)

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
            self.set_error(translate_ui_text(str(exc)))
            return False
        self.refresh()
        if deleted:
            self.templateChanged.emit(self._scope, name, "")
        return deleted

    @Slot()
    def load_selected(self) -> bool:
        if not self.loadable or not self.leave_edits():
            return False
        script = self.selected_script()
        if script is None:
            return False
        self.loadRequested.emit(script)
        return True


class CodeTemplatesDialog(QDialog):
    """Both template scopes with edit, load and delete, opened from the editor."""

    def __init__(
        self,
        store: CodeTemplates,
        parent: QWidget | None = None,
        *,
        scope: str | None = None,
    ) -> None:
        super().__init__(parent)
        make_independent(self)
        self.setObjectName("listGeneratorTemplatesDialog")
        self.setWindowTitle(store.kind.tr("templates_title"))
        layout = QVBoxLayout(self)
        self.panel = CodeTemplatesPanel(store, self)
        if scope in self.panel.scopes:
            self.panel.set_scope(scope)
        layout.addWidget(self.panel, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.panel.loadRequested.connect(lambda _script: self.accept())
        self.resize(940, 620)

    def reject(self) -> None:
        # Also reached by Esc and by the window's close button.
        if self.panel.leave_edits():
            super().reject()

    def close_without_asking(self) -> None:
        self.panel.discard_edits()
        super().reject()


class CodeWindow(QDialog):
    """The editor's code and output in a large window; the same text, not a copy."""

    def __init__(self, editor: "CodeEditor") -> None:
        super().__init__(editor)
        make_independent(self)
        self.editor = editor
        self.setObjectName("listGeneratorCodeWindow")
        layout = QVBoxLayout(self)
        layout.setSpacing(CONTROL_SPACING)
        self.pane = _CodeAndOutput(self, editor.pane)
        self.pane.code_edit.setObjectName("listGeneratorWindowCode")
        self.pane.output_edit.setObjectName("listGeneratorWindowOutput")
        layout.addWidget(self.pane, 1)
        row = QHBoxLayout()
        self.status_label = QLabel(self)
        self.status_label.setProperty("role", "secondary")
        self.status_label.setWordWrap(True)
        row.addWidget(self.status_label, 1)
        self.stop_button = QPushButton(self)
        set_button_role(self.stop_button, "quiet")
        self.stop_button.clicked.connect(editor.stopRequested)
        row.addWidget(self.stop_button)
        self.run_button = QPushButton(self)
        set_button_role(self.run_button, "primary")
        self.run_button.setAutoDefault(False)
        self.run_button.clicked.connect(editor.runRequested)
        row.addWidget(self.run_button)
        layout.addLayout(row)
        editor.add_run_shortcuts(self.pane.code_edit)
        self.pane.code_edit.textChanged.connect(self.sync)
        self.sync()
        size_window_to_screen(self, width_ratio=0.7, height_ratio=0.8)

    @Slot()
    def sync(self) -> None:
        """Follow the editor: language, title, running state and status."""

        editor = self.editor
        self.setWindowTitle(editor.window_title())
        self.pane.code_edit.setPlaceholderText(editor.code_edit.placeholderText())
        self.pane.code_edit.setReadOnly(editor.running)
        text, tone = editor.window_status()
        self.status_label.setText(text)
        set_label_tone(self.status_label, tone)
        self.run_button.setText(editor.kind.tr("run"))
        self.run_button.setEnabled(not editor.running and bool(editor.code().strip()))
        self.stop_button.setText(editor.stop_button.text())
        self.stop_button.setEnabled(editor.stop_button.isEnabled())
        self.stop_button.setVisible(editor.running)


class CodeEditor(QWidget):
    """Write code, keep it as templates, and see what the last run printed.

    A page adds its own buttons with :meth:`add_tool` and shows the outcome of a run
    through :meth:`show_output` and :meth:`set_status`.
    """

    runRequested = Signal()
    stopRequested = Signal()

    def __init__(
        self,
        store: CodeTemplates,
        constants: Callable[[], dict],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.kind = store.kind
        self._constants = constants
        self._language = self.kind.languages[0]
        self._buffers = dict.fromkeys(self.kind.languages, "")
        self._running = False
        self.status_tone = "secondary"
        self._output_at_end = False
        # The template the code came from: (its scope if known, the template).
        self._loaded: tuple[str | None, ListGeneratorScript] | None = None
        self.save_dialog: SaveCodeTemplateDialog | None = None
        self.templates_dialog: CodeTemplatesDialog | None = None
        self.code_window: CodeWindow | None = None
        self.setObjectName("listGeneratorEditor")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(CONTROL_SPACING)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(CONTROL_SPACING)
        self.language_group = QButtonGroup(self)
        self.language_group.setExclusive(True)
        self.language_buttons: dict[str, QPushButton] = {}
        for language in self.kind.languages:
            button = QPushButton(self)
            button.setCheckable(True)
            self.language_group.addButton(button)
            button.clicked.connect(
                lambda _checked=False, value=language: self.set_language(value)
            )
            self.language_buttons[language] = button
        self.language_track = segmented_control(
            self,
            tuple(self.language_buttons.values()),
            object_name="listGeneratorLanguage",
        )
        self.language_track.setVisible(len(self.kind.languages) > 1)
        toolbar.addWidget(self.language_track)
        self.templates_button = QToolButton(self)
        self.templates_button.setObjectName("listGeneratorTemplatesButton")
        self.templates_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.templates_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        set_tool_button(self.templates_button, "layers")
        self.templates_button.setMinimumWidth(200)
        protect_user_text(self.templates_button, "text", "toolTip")
        self.templates_menu = QMenu(self.templates_button)
        self.templates_menu.setToolTipsVisible(True)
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
        self._tools_end = toolbar.count()
        self._toolbar = toolbar
        toolbar.addStretch(1)
        self.stop_button = QPushButton(self)
        self.stop_button.setObjectName("listGeneratorStopButton")
        set_button_role(self.stop_button, "quiet")
        self.stop_button.clicked.connect(self.stopRequested)
        self.stop_button.hide()
        toolbar.addWidget(self.stop_button)
        self.window_button = QPushButton(self)
        self.window_button.setObjectName("listGeneratorWindowButton")
        set_tool_button(self.window_button, "open-external")
        self.window_button.clicked.connect(lambda _checked=False: self.open_code_window())
        toolbar.addWidget(self.window_button)
        layout.addLayout(toolbar)

        self.hint_label = QLabel("", self)
        self.hint_label.setObjectName("listGeneratorHint")
        self.hint_label.setProperty("role", "meta")
        self.hint_label.setWordWrap(True)
        self.hint_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.hint_label)

        self.remark_label = QLabel("", self)
        self.remark_label.setObjectName("listGeneratorLoadedRemark")
        self.remark_label.setTextFormat(Qt.TextFormat.PlainText)
        self.remark_label.setProperty("role", "secondary")
        self.remark_label.setWordWrap(True)
        protect_user_text(self.remark_label, "text")
        self.remark_label.hide()
        layout.addWidget(self.remark_label)

        self.pane = _CodeAndOutput(self)
        self.pane.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.code_edit = self.pane.code_edit
        self.code_edit.setObjectName("listGeneratorCode")
        self.output_edit = self.pane.output_edit
        self.output_edit.setObjectName("listGeneratorOutput")
        layout.addWidget(self.pane, 1)

        self.status_label = QLabel("", self)
        self.status_label.setObjectName("listGeneratorStatus")
        self.status_label.setProperty("role", "secondary")
        self.status_label.setWordWrap(True)
        self.status_label.hide()
        layout.addWidget(self.status_label)
        self.add_run_shortcuts(self.code_edit)
        self.code_edit.textChanged.connect(self._sync_loaded_template)
        for widget, topic in (
            (self.templates_button, "templates"),
            (self.constants_button, "constants"),
            (self.code_edit, "code"),
        ):
            install_field_help(widget, f"help.{self.kind.texts}.{topic}")
        install_field_help(self.language_track, "help.import.code_language")
        install_field_help(self.window_button, "help.import.code_window")
        get_or_create_language_controller().languageChanged.connect(self.retranslate_ui)
        self.language_buttons[self._language].setChecked(True)
        self.retranslate_ui()

    # ---- state -----------------------------------------------------------

    @property
    def code_language(self) -> str:
        return self._language

    def add_tool(self, widget: QWidget, *, right: bool = False) -> None:
        """Put a page's own button after the menus, or before the window button."""

        if right:
            self._toolbar.insertWidget(self._toolbar.indexOf(self.window_button), widget)
        else:
            self._toolbar.insertWidget(self._tools_end, widget)
            self._tools_end += 1

    @property
    def running(self) -> bool:
        return self._running

    def add_run_shortcuts(self, edit: QPlainTextEdit) -> None:
        for sequence in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(sequence), edit)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(self.runRequested)

    def set_status(self, text: str, *, error: bool = False) -> None:
        self.status_tone = "error" if error else "secondary"
        self.status_label.setText(text)
        set_label_tone(self.status_label, self.status_tone)
        self.status_label.setVisible(bool(text))
        self._sync_window()

    def _sync_window(self) -> None:
        if self.code_window is not None:
            self.code_window.sync()

    def loaded_template(self) -> ListGeneratorScript | None:
        """The template the shown code came from; ``None`` for own code."""

        if self._loaded is None or not self.code().strip():
            return None
        script = self._loaded[1]
        return script if script.language == self._language else None

    @Slot()
    def _sync_loaded_template(self) -> None:
        """Name the loaded template on its button, with its remark below."""

        script = self.loaded_template()
        if script is None:
            text, tip, remark = _tr("listgen.templates"), "", ""
        else:
            name = self.templates_button.fontMetrics().elidedText(
                script.name, Qt.TextElideMode.ElideRight, 300
            )
            changed = script.code != self.code()
            text = _tr(
                "listgen.templates.changed" if changed else "listgen.templates.loaded",
                name=name,
            )
            tip = "\n".join(part for part in (script.name, script.description) if part)
            # One line here; the tooltip has the whole remark.
            first, _newline, more = script.description.partition("\n")
            if more:
                first += " …"
            remark = _tr("listgen.templates.remark", text=first) if first else ""
        self.templates_button.setText(text)
        self.templates_button.setToolTip(tip)
        self.remark_label.setText(remark)
        self.remark_label.setVisible(bool(remark))
        self._sync_window()

    def window_status(self) -> tuple[str, str]:
        """What the large window says about the last run: (text, tone)."""

        return self.status_label.text(), self.status_tone

    def window_title(self) -> str:
        script = self.loaded_template()
        parts = [self.kind.tr("window_title")]
        if len(self.kind.languages) > 1:
            parts.append(_tr(f"listgen.language.{self._language}"))
        if script is not None:
            parts.append(script.name)
        return " · ".join(parts)

    def code(self) -> str:
        return self.code_edit.toPlainText()

    def set_code(self, code: str) -> None:
        self.code_edit.setPlainText(code)

    def script(self) -> ListGeneratorScript:
        """The code in the editor; raises ``ListGeneratorError`` when unusable."""

        return ListGeneratorScript(self._language, self.code())

    def set_language(self, language: str) -> None:
        if language not in self.kind.languages:
            raise ValueError(f"unknown language: {language}")
        self.language_buttons[language].setChecked(True)
        if language == self._language:
            return
        # Each language keeps its own code while the other one is shown.
        self._buffers[self._language] = self.code()
        self._language = language
        self.set_code(self._buffers.get(language, ""))
        self._retranslate_language_texts()

    def set_running(self, running: bool) -> None:
        self._running = bool(running)
        self.code_edit.setReadOnly(self._running)
        for widget in (
            *self.language_buttons.values(),
            self.templates_button,
            self.constants_button,
        ):
            widget.setEnabled(not self._running)
        self.stop_button.setVisible(self._running)
        self.stop_button.setEnabled(self._running)
        self.stop_button.setText(_tr("listgen.stop"))
        self._sync_window()

    def set_stopping(self) -> None:
        self.stop_button.setEnabled(False)
        self.stop_button.setText(_tr("python.stopping"))
        self._sync_window()

    def show_output(self, text: str, *, at_end: bool) -> None:
        """Show what a run printed; an error is best read from its end."""

        self.output_edit.setPlainText(text)
        self._output_at_end = at_end
        for pane in self._panes():
            pane.show_output(at_end=at_end)

    def _panes(self) -> tuple[_CodeAndOutput, ...]:
        window = self.code_window
        return (self.pane,) if window is None else (self.pane, window.pane)

    def clear_result(self) -> None:
        self.set_status("")
        self.output_edit.clear()
        for pane in self._panes():
            pane.output_edit.hide()

    # ---- menus -------------------------------------------------------------

    def _fill_templates_menu(self) -> None:
        menu = self.templates_menu
        menu.clear()
        for scope in self.store.menu_scopes():
            # A plain disabled entry: the style sheet draws no section titles.
            if menu.actions():
                menu.addSeparator()
            header = menu.addAction(scope_label(scope))
            header.setEnabled(False)
            font = header.font()
            font.setBold(True)
            header.setFont(font)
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
                action = menu.addAction(self.kind.template_label(script, "  ·  "))
                protect_user_text(action, "text", "toolTip")
                action.setToolTip(script.description or script.name)
                action.triggered.connect(
                    lambda _checked=False, value=script, where=scope: self.load_template(value, where)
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
                f"Constants were not read: {type(exc).__name__}: {english_text(exc)}",
                type(self).__name__,
                show_popup=False,
            )
            failed = menu.addAction(
                f"{translate_ui_text('读取常量失败')}: {translate_ui_text(str(exc))}"
            )
            failed.setEnabled(False)
            return
        if not set(constants) - {PROJECT_DIR}:
            empty = menu.addAction(_tr("listgen.constants.none"))
            empty.setEnabled(False)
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

    def load_template(self, script: ListGeneratorScript, scope: str | None = None) -> bool:
        if self._running or script.language not in self.kind.languages:
            return False
        if script.language != self._language:
            self.set_language(script.language)
        current = self.code().strip()
        if current and current != script.code.strip() and not self._confirm_replace(script.name):
            return False
        self._loaded = (scope, script)
        self.set_code(script.code)
        self._sync_loaded_template()
        self.clear_result()
        return True

    def open_save_dialog(self) -> SaveCodeTemplateDialog | None:
        try:
            script = self.script()
        except ListGeneratorError:
            return None
        name = description = ""
        scope = None
        if self.loaded_template() is not None:
            scope, template = self._loaded
            name, description = template.name, template.description
        if self.save_dialog is not None:
            self.save_dialog.close()
        dialog = SaveCodeTemplateDialog(
            self.store, script, self, name=name, description=description, scope=scope,
        )
        dialog.saved.connect(self._template_saved)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda _result: setattr(self, "save_dialog", None))
        self.save_dialog = dialog
        show_window(dialog)
        return dialog

    @Slot(str, str)
    def _template_saved(self, scope: str, name: str) -> None:
        self._loaded = (scope, self.store.find(scope, name))
        self._sync_loaded_template()
        self.set_status(_tr("listgen.save.done", name=name, scope=scope_label(scope)))

    @Slot(str, str, str)
    def _template_changed(self, scope: str, before: str, name: str) -> None:
        """The loaded template was renamed, got another remark or was deleted."""

        if self._loaded is None or self._loaded[0] != scope or self._loaded[1].name != before:
            return
        stored = self.store.find(scope, name) if name else None
        self._loaded = None if stored is None else (scope, stored)
        self._sync_loaded_template()

    def open_code_window(self) -> CodeWindow:
        if self.code_window is None:
            window = CodeWindow(self)
            window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            window.finished.connect(lambda _result: setattr(self, "code_window", None))
            self.code_window = window
        show_window(self.code_window)
        self.code_window.pane.show_output(at_end=self._output_at_end)
        self.code_window.pane.code_edit.setFocus()
        return self.code_window

    def project_changed(self) -> None:
        """Another project is open: let go of the last one's templates.

        Its template windows would save into the new project.
        """

        self._close(self.save_dialog, self.templates_dialog)
        if self._loaded is not None and self._loaded[0] not in (
            SCOPE_INSTALLATION, SCOPE_BUILTIN,
        ):
            self._loaded = None
            self._sync_loaded_template()

    def close_windows(self) -> None:
        self._close(self.save_dialog, self.templates_dialog, self.code_window)

    @staticmethod
    def _close(*dialogs: QDialog | None) -> None:
        """Close windows without asking about unsaved edits."""

        for dialog in dialogs:
            if dialog is None:
                continue
            try:
                if isinstance(dialog, CodeTemplatesDialog):
                    dialog.close_without_asking()
                else:
                    dialog.reject()
            except RuntimeError:  # already deleted on close
                pass

    def open_templates_dialog(self) -> CodeTemplatesDialog | None:
        if not self.store.available_scopes():
            return None
        if self.templates_dialog is not None and self.templates_dialog.isVisible():
            show_window(self.templates_dialog)
            return self.templates_dialog
        scope, script = self._loaded or (None, None)
        dialog = CodeTemplatesDialog(self.store, self, scope=scope)
        if scope is not None:
            dialog.panel.refresh(select=script.name)
        dialog.panel.loadRequested.connect(
            lambda script, panel=dialog.panel: self.load_template(script, panel.scope)
        )
        dialog.panel.templateChanged.connect(self._template_changed)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda _result: setattr(self, "templates_dialog", None))
        self.templates_dialog = dialog
        show_window(dialog)
        return dialog

    # ---- language ----------------------------------------------------------

    def _retranslate_language_texts(self) -> None:
        self.hint_label.setText(self.hint_text())
        self.code_edit.setPlaceholderText(self.placeholder_text())
        self._sync_loaded_template()

    def hint_text(self) -> str:
        """What the code can use and must do."""

        return ""

    def placeholder_text(self) -> str:
        """An example, shown while there is no code."""

        return ""

    @Slot()
    def retranslate_ui(self, *_args) -> None:
        self.window_button.setText(_tr("listgen.window.open"))
        self.constants_button.setText(_tr("listgen.constants"))
        self.stop_button.setText(_tr("listgen.stop"))
        self.language_track.setAccessibleName(_tr("listgen.language"))
        for language, button in self.language_buttons.items():
            button.setText(_tr(f"listgen.language.{language}"))
        self.code_edit.setAccessibleName(self.kind.tr("code"))
        self.output_edit.setAccessibleName(_tr("listgen.output"))
        self._retranslate_language_texts()


__all__ = [
    "COLUMN_CODE_KIND",
    "CodeEditor",
    "CodeKind",
    "CodeTemplates",
    "CodeTemplatesDialog",
    "CodeTemplatesPanel",
    "CodeWindow",
    "LIST_CODE_KIND",
    "SCOPE_INSTALLATION",
    "SCOPE_PROJECT",
    "SaveCodeTemplateDialog",
    "scope_label",
]
