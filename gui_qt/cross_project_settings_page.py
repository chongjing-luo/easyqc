"""Installation-scoped constants, modules, custom formula functions and language."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt, QTimer, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.module_repository import ModuleRecord
from core.template_service import TemplateService
from gui_qt.i18n import (
    LanguageController,
    protect_user_text,
    translate_ui_text,
)
from gui_qt.module_command_editor import confirm_command_group_syntax
from gui_qt.module_template_editor import QtModuleTemplateEditor
from gui_qt.custom_function_panel import CustomFunctionPanel
from gui_qt.code_templates import (
    COLUMN_CODE_KIND,
    LIST_CODE_KIND,
    SCOPE_INSTALLATION,
    CodeKind,
    CodeTemplates,
    CodeTemplatesPanel,
)
from gui_qt.qc_preferences import (
    auto_open_viewer_on_start,
    row_commands_close_previous,
    set_auto_open_viewer_on_start,
    set_row_commands_close_previous,
)
from gui_qt.terminal_environment_panel import TerminalEnvironmentPage
from gui_qt.theme import (
    CONTENT_MARGIN,
    CONTROL_SPACING,
    SECTION_SPACING,
    configure_data_grid,
    set_button_role,
)
from gui_qt.unsaved_changes import ask_unsaved
from models.qcmodule import QCModule


class QtCrossProjectSettingsPage(QWidget):
    """Present one installation's template library without project coupling."""

    MODULE_ID_ROLE = int(Qt.ItemDataRole.UserRole) + 1

    def __init__(
        self,
        templates: TemplateService,
        language: LanguageController,
        parent: QWidget | None = None,
        *,
        settings: QSettings | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(templates, TemplateService):
            raise TypeError(
                "QtCrossProjectSettingsPage requires TemplateService"
            )
        if not isinstance(language, LanguageController):
            raise TypeError(
                "QtCrossProjectSettingsPage requires LanguageController"
            )
        self.templates = templates
        self.language = language
        # Per-user preferences; the product window passes its own QSettings.
        self.settings = settings if settings is not None else QSettings()
        self._editing_constant_name: str | None = None
        self._editing_module_id: str | None = None
        # The template editor's controls as last loaded, saved or discarded.
        self._module_template_baseline: tuple | None = None
        # The template to show once the edited one is saved.
        self._template_after_save: str | None = None
        self.setObjectName("crossProjectSettingsPage")
        self._build_ui()
        self.language.languageChanged.connect(self.retranslate_ui)
        self.refresh()
        self.retranslate_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, CONTROL_SPACING, 0, 0)
        layout.setSpacing(0)
        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("crossProjectSettingsTabs")
        layout.addWidget(self.tabs)
        self._build_constants_tab()
        self._build_modules_tab()
        self._build_custom_functions_tab()
        self._build_code_tabs()
        self._build_qc_window_tab()
        self.environment_tab = TerminalEnvironmentPage(
            self.settings, self.language, self.tabs
        )
        self._build_language_tab()
        self.tabs.addTab(self.constants_tab, "")
        self.tabs.addTab(self.modules_tab, "")
        self.tabs.addTab(self.custom_functions_tab, "")
        self.tabs.addTab(self.list_generators_tab, "")
        self.tabs.addTab(self.column_code_tab, "")
        self.tabs.addTab(self.qc_window_tab, "")
        self.tabs.addTab(self.environment_tab, "")
        self.tabs.addTab(self.language_tab, "")

    def _new_tab_layout(self, tab: QWidget) -> QVBoxLayout:
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
            CONTENT_MARGIN,
        )
        layout.setSpacing(SECTION_SPACING)
        return layout

    def _build_constants_tab(self) -> None:
        self.constants_tab = QWidget(self.tabs)
        self.constants_tab.setObjectName("constantTemplatesTab")
        layout = self._new_tab_layout(self.constants_tab)

        form_panel = QFrame(self.constants_tab)
        form_panel.setProperty("surface", "true")
        form = QHBoxLayout(form_panel)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(CONTROL_SPACING)
        self.constant_name = QLineEdit(form_panel)
        self.constant_value = QLineEdit(form_panel)
        self.cancel_constant_button = QPushButton(form_panel)
        self.save_constant_button = QPushButton(form_panel)
        set_button_role(self.save_constant_button, "primary")
        form.addWidget(self.constant_name, 2)
        form.addWidget(self.constant_value, 4)
        form.addWidget(self.cancel_constant_button)
        form.addWidget(self.save_constant_button)
        layout.addWidget(form_panel)

        search_row = QHBoxLayout()
        self.constant_search = QLineEdit(self.constants_tab)
        self.refresh_constants_button = QPushButton(self.constants_tab)
        search_row.addWidget(self.constant_search, 1)
        search_row.addWidget(self.refresh_constants_button)
        layout.addLayout(search_row)

        self.constants_table = QTableWidget(0, 2, self.constants_tab)
        configure_data_grid(self.constants_table, row_height=32)
        self.constants_table.setObjectName("constantTemplatesTable")
        self.constants_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.constants_table.setSelectionMode(QTableWidget.SingleSelection)
        self.constants_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.constants_table.setAlternatingRowColors(True)
        self.constants_table.verticalHeader().hide()
        self.constants_table.horizontalHeader().setSectionResizeMode(
            0,
            QHeaderView.ResizeToContents,
        )
        self.constants_table.horizontalHeader().setSectionResizeMode(
            1,
            QHeaderView.Stretch,
        )
        protect_user_text(self.constants_table, "items")
        layout.addWidget(self.constants_table, 1)

        self.constant_empty_label = QLabel(self.constants_tab)
        self.constant_empty_label.setProperty("role", "secondary")
        self.constant_empty_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.constant_empty_label)

        constant_footer = QHBoxLayout()
        self.constant_error_label = QLabel(self.constants_tab)
        self.constant_error_label.setProperty("role", "error")
        self.constant_error_label.setWordWrap(True)
        constant_footer.addWidget(self.constant_error_label)
        constant_footer.addStretch(1)
        self.delete_constant_button = QPushButton(self.constants_tab)
        set_button_role(self.delete_constant_button, "danger")
        constant_footer.addWidget(self.delete_constant_button)
        layout.addLayout(constant_footer)

        self.save_constant_button.clicked.connect(self._save_constant)
        self.cancel_constant_button.clicked.connect(self._reset_constant_form)
        self.refresh_constants_button.clicked.connect(self.refresh_constants)
        self.delete_constant_button.clicked.connect(
            self._delete_selected_constant
        )
        self.constant_search.textChanged.connect(self._filter_constants)
        self.constants_table.itemSelectionChanged.connect(
            self._update_constant_actions
        )
        self.constants_table.cellDoubleClicked.connect(
            self._edit_constant_row
        )

    def _build_modules_tab(self) -> None:
        self.modules_tab = QWidget(self.tabs)
        self.modules_tab.setObjectName("moduleTemplatesTab")
        layout = self._new_tab_layout(self.modules_tab)
        splitter = QSplitter(Qt.Horizontal, self.modules_tab)
        splitter.setChildrenCollapsible(False)

        list_panel = QFrame(splitter)
        list_panel.setProperty("surface", "true")
        left = QVBoxLayout(list_panel)
        left.setContentsMargins(14, 14, 14, 14)
        left.setSpacing(CONTROL_SPACING)
        module_header = QHBoxLayout()
        self.module_list_title = QLabel(list_panel)
        self.module_list_title.setProperty("role", "sectionTitle")
        self.new_module_button = QPushButton(list_panel)
        self.import_module_button = QPushButton(list_panel)
        module_header.addWidget(self.module_list_title)
        module_header.addStretch(1)
        module_header.addWidget(self.new_module_button)
        module_header.addWidget(self.import_module_button)
        left.addLayout(module_header)

        self.module_list = QListWidget(list_panel)
        self.module_list.setObjectName("moduleTemplatesList")
        self.module_list.setAlternatingRowColors(True)
        self.module_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        protect_user_text(self.module_list, "items")
        left.addWidget(self.module_list, 1)

        self.module_empty_label = QLabel(list_panel)
        self.module_empty_label.setProperty("role", "secondary")
        self.module_empty_label.setAlignment(Qt.AlignCenter)
        left.addWidget(self.module_empty_label)

        module_actions = QHBoxLayout()
        self.export_module_button = QPushButton(list_panel)
        self.delete_module_button = QPushButton(list_panel)
        set_button_role(self.delete_module_button, "danger")
        module_actions.addWidget(self.export_module_button)
        module_actions.addWidget(self.delete_module_button)
        left.addLayout(module_actions)

        self.module_editor = QtModuleTemplateEditor(
            self.language,
            self.modules_tab,
        )
        self.module_editor.command_editor.set_software_library(self.templates)
        self.module_editor_scroll = QScrollArea(splitter)
        self.module_editor_scroll.setObjectName("moduleTemplateEditorScroll")
        self.module_editor_scroll.setWidgetResizable(True)
        self.module_editor_scroll.setFrameShape(QFrame.NoFrame)
        self.module_editor_scroll.setWidget(self.module_editor)
        splitter.addWidget(list_panel)
        splitter.addWidget(self.module_editor_scroll)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([380, 600])
        layout.addWidget(splitter, 1)

        self.module_error_label = QLabel(self.modules_tab)
        self.module_error_label.setProperty("role", "error")
        self.module_error_label.setWordWrap(True)
        layout.addWidget(self.module_error_label)

        self.new_module_button.clicked.connect(self._confirm_new_module_template)
        self.import_module_button.clicked.connect(self._choose_module_import)
        self.export_module_button.clicked.connect(self._choose_module_export)
        self.delete_module_button.clicked.connect(
            self._confirm_delete_selected_module
        )
        self.module_list.currentRowChanged.connect(self._module_row_changed)
        self.module_editor.saveRequested.connect(self._save_module_template)
        # The debug window's "Apply and save module" saves through the same
        # method and closes only when it answers True.
        self.module_editor.set_save_handler(self._save_module_template)

    def _build_custom_functions_tab(self) -> None:
        self.custom_functions_tab = QWidget(self.tabs)
        self.custom_functions_tab.setObjectName("customFunctionsTab")
        layout = self._new_tab_layout(self.custom_functions_tab)
        self.custom_functions = CustomFunctionPanel(
            self.templates,
            self.language,
            self.custom_functions_tab,
        )
        layout.addWidget(self.custom_functions, 1)

    def _build_code_tabs(self) -> None:
        """Code templates shared by every project: list-making and column code."""

        def tab(kind: CodeKind, name: str) -> tuple[QWidget, CodeTemplatesPanel]:
            page = QWidget(self.tabs)
            page.setObjectName(name)
            panel = CodeTemplatesPanel(
                CodeTemplates(None, self.templates, kind),
                page,
                scopes=(SCOPE_INSTALLATION,),
                loadable=False,
            )
            self._new_tab_layout(page).addWidget(panel, 1)
            return page, panel

        self.list_generators_tab, self.list_generators = tab(
            LIST_CODE_KIND, "listGeneratorTemplatesTab"
        )
        self.column_code_tab, self.column_code = tab(
            COLUMN_CODE_KIND, "columnCodeTemplatesTab"
        )

    def show_custom_functions(self, name: str | None = None) -> None:
        """Bring the custom-function library forward, optionally on one function."""

        self.tabs.setCurrentWidget(self.custom_functions_tab)
        panel = self.custom_functions
        open_key = panel.expanded_key
        if (
            name
            and open_key is not None
            and open_key[1] != str(name).upper()
            and panel.has_unsaved_changes()
            and not panel.confirm_leave()
        ):
            name = None  # keep editing the open card
        panel.refresh(name)

    def _build_qc_window_tab(self) -> None:
        self.qc_window_tab = QWidget(self.tabs)
        self.qc_window_tab.setObjectName("qcWindowSettingsTab")
        layout = self._new_tab_layout(self.qc_window_tab)

        self.qc_start_group = QGroupBox(self.qc_window_tab)
        group = QVBoxLayout(self.qc_start_group)
        group.setSpacing(CONTROL_SPACING)
        self.auto_open_viewer_box = QCheckBox(self.qc_start_group)
        self.auto_open_viewer_box.setObjectName("autoOpenViewerOnStart")
        self.auto_open_viewer_box.setChecked(
            auto_open_viewer_on_start(self.settings)
        )
        self.auto_open_viewer_hint = QLabel(self.qc_start_group)
        self.auto_open_viewer_hint.setProperty("role", "secondary")
        self.auto_open_viewer_hint.setWordWrap(True)
        group.addWidget(self.auto_open_viewer_box)
        group.addWidget(self.auto_open_viewer_hint)
        layout.addWidget(self.qc_start_group)

        # Right-click "仅执行命令" in the lists (also 调试命令 from there).
        self.row_commands_group = QGroupBox(self.qc_window_tab)
        row_group = QVBoxLayout(self.row_commands_group)
        row_group.setSpacing(CONTROL_SPACING)
        self.row_commands_close_box = QCheckBox(self.row_commands_group)
        self.row_commands_close_box.setObjectName("rowCommandsClosePrevious")
        self.row_commands_close_box.setChecked(
            row_commands_close_previous(self.settings)
        )
        self.row_commands_close_hint = QLabel(self.row_commands_group)
        self.row_commands_close_hint.setProperty("role", "secondary")
        self.row_commands_close_hint.setWordWrap(True)
        row_group.addWidget(self.row_commands_close_box)
        row_group.addWidget(self.row_commands_close_hint)
        layout.addWidget(self.row_commands_group)
        layout.addStretch(1)

        self.auto_open_viewer_box.toggled.connect(self._apply_auto_open_viewer)
        self.row_commands_close_box.toggled.connect(self._apply_row_commands_close)

    @Slot(bool)
    def _apply_auto_open_viewer(self, checked: bool) -> None:
        set_auto_open_viewer_on_start(self.settings, bool(checked))

    @Slot(bool)
    def _apply_row_commands_close(self, checked: bool) -> None:
        set_row_commands_close_previous(self.settings, bool(checked))

    def _build_language_tab(self) -> None:
        self.language_tab = QWidget(self.tabs)
        self.language_tab.setObjectName("languageSettingsTab")
        layout = self._new_tab_layout(self.language_tab)

        self.language_intro = QLabel(self.language_tab)
        self.language_intro.setProperty("role", "secondary")
        self.language_intro.setWordWrap(True)
        layout.addWidget(self.language_intro)

        self.language_group = QGroupBox(self.language_tab)
        group = QVBoxLayout(self.language_group)
        group.setSpacing(CONTROL_SPACING)
        self.language_zh_radio = QRadioButton(self.language_group)
        self.language_en_radio = QRadioButton(self.language_group)
        group.addWidget(self.language_zh_radio)
        group.addWidget(self.language_en_radio)
        layout.addWidget(self.language_group)
        layout.addStretch(1)

        self.language_zh_radio.toggled.connect(self._apply_language_selection)
        self.language_en_radio.toggled.connect(self._apply_language_selection)

    def refresh(self) -> None:
        self.refresh_constants()
        self.refresh_modules()
        if hasattr(self, "custom_functions"):
            self.custom_functions.refresh()
        if hasattr(self, "list_generators"):
            self.list_generators.refresh()
            self.column_code.refresh()

    @Slot()
    def refresh_constants(self) -> None:
        selected = self._editing_constant_name
        try:
            constants = self.templates.constants()
        except Exception as exc:
            self._set_constant_error(str(exc))
            return
        self.constants_table.setRowCount(0)
        for row, (name, value) in enumerate(
            sorted(constants.items(), key=lambda item: item[0].casefold())
        ):
            self.constants_table.insertRow(row)
            name_item = QTableWidgetItem(name)
            value_item = QTableWidgetItem(str(value))
            name_item.setToolTip(name)
            value_item.setToolTip(str(value))
            self.constants_table.setItem(row, 0, name_item)
            self.constants_table.setItem(row, 1, value_item)
            if name == selected:
                self.constants_table.selectRow(row)
        self.constant_empty_label.setVisible(not constants)
        self._set_constant_error("")
        self._filter_constants(self.constant_search.text())
        self._update_constant_actions()

    @Slot()
    def _save_constant(self) -> None:
        try:
            self.templates.set_constant(
                self.constant_name.text(),
                self.constant_value.text(),
                old_name=self._editing_constant_name,
            )
        except Exception as exc:
            self._set_constant_error(str(exc))
            return
        self._reset_constant_form()
        self.refresh_constants()

    @Slot(int, int)
    def _edit_constant_row(self, row: int, _column: int) -> None:
        name_item = self.constants_table.item(row, 0)
        value_item = self.constants_table.item(row, 1)
        if name_item is None or value_item is None:
            return
        self._editing_constant_name = name_item.text()
        self.constant_name.setText(name_item.text())
        self.constant_name.setReadOnly(False)
        self.constant_value.setText(value_item.text())
        self._set_constant_error("")
        self.retranslate_ui()

    @Slot()
    def _reset_constant_form(self) -> None:
        self._editing_constant_name = None
        self.constant_name.setReadOnly(False)
        self.constant_name.clear()
        self.constant_value.clear()
        self._set_constant_error("")
        self.retranslate_ui()

    @Slot()
    def _delete_selected_constant(self) -> None:
        row = self.constants_table.currentRow()
        item = self.constants_table.item(row, 0) if row >= 0 else None
        if item is None:
            return
        answer = QMessageBox.question(
            self,
            translate_ui_text("删除常量"),
            translate_ui_text(f"删除常量 {item.text()}？该操作不可撤销。"),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.templates.delete_constant(item.text())
        except Exception as exc:
            self._set_constant_error(str(exc))
            return
        self._reset_constant_form()
        self.refresh_constants()

    @Slot(str)
    def _filter_constants(self, query: str) -> None:
        normalized = str(query).strip().casefold()
        for row in range(self.constants_table.rowCount()):
            text = " ".join(
                (
                    self.constants_table.item(row, column).text()
                    if self.constants_table.item(row, column) is not None
                    else ""
                )
                for column in range(2)
            ).casefold()
            self.constants_table.setRowHidden(
                row,
                bool(normalized and normalized not in text),
            )
        self._update_constant_actions()

    @Slot()
    def _update_constant_actions(self) -> None:
        row = self.constants_table.currentRow()
        selected = (
            row >= 0
            and self.constants_table.item(row, 0) is not None
            and not self.constants_table.isRowHidden(row)
        )
        self.delete_constant_button.setEnabled(selected)

    def _set_constant_error(self, message: str) -> None:
        text = str(message).strip()
        self.constant_error_label.setText(text)
        self.constant_error_label.setVisible(bool(text))

    def refresh_modules(self, preferred_id: str | None = None) -> None:
        selected_id = preferred_id or self._editing_module_id
        snapshot = self.templates.modules()
        self.module_list.blockSignals(True)
        self.module_list.clear()
        selected_row = -1
        for row, record in enumerate(snapshot.records):
            text = (
                record.module.name
                if record.module.label == record.module.name
                else f"{record.module.name} — {record.module.label}"
            )
            item = QListWidgetItem(text, self.module_list)
            item.setData(self.MODULE_ID_ROLE, record.module_id)
            item.setToolTip(text)
            if record.module_id == selected_id:
                selected_row = row
        self.module_list.blockSignals(False)
        self.module_empty_label.setVisible(not snapshot.records)
        error = "\n".join(item.message for item in snapshot.errors)
        self._set_module_error(error)
        if snapshot.records:
            # The selection belongs to this refresh, not to a row switch by the
            # person: it must not ask about unsaved edits.
            self.module_list.blockSignals(True)
            self.module_list.setCurrentRow(
                selected_row if selected_row >= 0 else 0
            )
            self.module_list.blockSignals(False)
            self._load_module_template(self.module_list.currentRow())
        else:
            self.new_module_template()
        self._update_module_actions()

    @Slot(int)
    def _module_row_changed(self, row: int) -> None:
        item = self.module_list.item(row) if row >= 0 else None
        if item is None:
            return
        if self.has_unsaved_module_template_edits():
            choice = self._ask_unsaved_template()
            if choice != "discard":
                # Saving rebuilds the list, which is still handling this row
                # and selects it right after this signal: both wait for the
                # next pass of the event loop.
                self._template_after_save = (
                    item.data(self.MODULE_ID_ROLE) if choice == "save" else None
                )
                QTimer.singleShot(0, self._leave_or_reselect_editing_module)
                return
        self._load_module_template(row)

    def _leave_or_reselect_editing_module(self) -> None:
        """Save the edited template and show the one chosen; else stay on it."""

        target, self._template_after_save = self._template_after_save, None
        if target is not None and self.module_editor.save_now():
            self.module_list.setCurrentRow(self._module_row_of(target))
        else:
            self._reselect_editing_module()

    def _load_module_template(self, row: int) -> None:
        """Show the listed template in the editor; it starts out saved."""

        item = self.module_list.item(row) if row >= 0 else None
        if item is None:
            return
        module_id = item.data(self.MODULE_ID_ROLE)
        try:
            record = self.templates.module(module_id)
        except Exception as exc:
            self._set_module_error(str(exc))
            return
        self._editing_module_id = record.module_id
        self.module_editor.load_module(record.module)
        self._module_template_baseline = self._module_template_signature()
        self._update_module_actions()

    def _module_row_of(self, module_id: str | None) -> int:
        """Return the list row of the template with ``module_id``; -1 when absent."""

        return next(
            (
                row
                for row in range(self.module_list.count())
                if self.module_list.item(row).data(self.MODULE_ID_ROLE) == module_id
            ),
            -1,
        )

    def _reselect_editing_module(self) -> None:
        self.module_list.blockSignals(True)
        if self._editing_module_id is None:
            self.module_list.setCurrentRow(-1)
        else:
            self.module_list.setCurrentRow(
                self._module_row_of(self._editing_module_id)
            )
        self.module_list.blockSignals(False)

    def _module_template_signature(self) -> tuple:
        """Return the template editor's controls exactly as rendered."""

        editor = self.module_editor

        def cell(row: int, column: int) -> str:
            item = editor.score_table.item(row, column)
            return item.text().strip() if item is not None else ""

        return (
            editor.module_name.text().strip(),
            editor.module_label.text().strip(),
            editor.module_rater.text().strip(),
            tuple(
                (cell(row, 0), cell(row, 1))
                for row in range(editor.score_table.rowCount())
            ),
            editor.tag_editor.tags(),
            editor.command_editor.groups(),
            editor.command_editor.group_software(),
            editor.module_control.isChecked(),
        )

    def has_unsaved_module_template_edits(self) -> bool:
        """True while the editor shows a template edited since it was loaded.

        Only the controls are compared with the baseline; nothing is read or
        written.
        """

        return (
            self._module_template_baseline is not None
            and self._module_template_signature() != self._module_template_baseline
        )

    def _ask_unsaved_template(self) -> str:
        """Ask about the editor's edits: "save", "discard" or "cancel"."""

        edited = self.module_list.item(self._module_row_of(self._editing_module_id))
        return ask_unsaved(
            self.window(),
            self.language,
            edited.text()
            if edited is not None
            else self.module_editor.module_name.text().strip()
            or self.language.tr("unsaved.new_template"),
        )

    def confirm_leaving_module_template_edits(self) -> bool:
        """Before the edited template is left: save or drop its edits, or stay.

        Returns True when the caller may go on (nothing unsaved, saved, or to
        be dropped) and False when the person keeps editing or the save
        failed; the reason of a failed save is shown on the page.
        """

        if not self.has_unsaved_module_template_edits():
            return True
        choice = self._ask_unsaved_template()
        return self.module_editor.save_now() if choice == "save" else choice == "discard"

    def discard_module_template_edits(self) -> None:
        """Show the stored template again, as the editor's own Discard does."""

        self.module_editor.discard()
        self._module_template_baseline = self._module_template_signature()

    @Slot()
    def _confirm_new_module_template(self) -> None:
        """The "新建" button: unsaved edits are dropped only after a "Yes"."""

        if not self.confirm_leaving_module_template_edits():
            return
        self.new_module_template()

    @Slot()
    def new_module_template(self) -> None:
        self._editing_module_id = None
        # No current row, so that a click on the one shown before counts.
        self.module_list.blockSignals(True)
        self.module_list.setCurrentRow(-1)
        self.module_list.blockSignals(False)
        self.module_editor.clear()
        self._module_template_baseline = self._module_template_signature()
        self._set_module_error("")
        self._update_module_actions()

    @Slot(object)
    def _save_module_template(self, module: object) -> bool:
        """Store the candidate; False (with the reason shown) when not stored.

        The Save button ignores the answer; the debug window's "应用并保存
        模块" closes only on True.
        """

        if not isinstance(module, QCModule):
            self._set_module_error("模块候选无效")
            return False
        if confirm_command_group_syntax(
            self, self.language, self.module_editor.command_editor.groups()
        ) is None:
            return False
        try:
            if self._editing_module_id is None:
                snapshot = self.templates.modules()
                if snapshot.errors:
                    raise ValueError(
                        "; ".join(item.message for item in snapshot.errors)
                    )
                display_order = (
                    max(
                        (
                            record.display_order
                            for record in snapshot.records
                        ),
                        default=0,
                    )
                    + 10
                )
                saved = self.templates.add_module(
                    module,
                    display_order=display_order,
                )
            else:
                current = self.templates.module(self._editing_module_id)
                saved = self.templates.save_module(
                    ModuleRecord.create(
                        module,
                        scope="template",
                        display_order=current.display_order,
                        module_id=current.module_id,
                    )
                )
        except Exception as exc:
            self._set_module_error(str(exc))
            self.module_editor.set_error(str(exc))
            return False
        self._editing_module_id = saved.module_id
        self._set_module_error("")
        self.module_editor.set_error("")
        self.refresh_modules(saved.module_id)
        return True

    def delete_module_template(self, module_id: str) -> bool:
        try:
            deleted = self.templates.delete_module(module_id)
        except Exception as exc:
            self._set_module_error(str(exc))
            return False
        if self._editing_module_id == module_id:
            self._editing_module_id = None
        self._set_module_error("")
        self.refresh_modules()
        return deleted

    @Slot()
    def _confirm_delete_selected_module(self) -> None:
        if self._editing_module_id is None:
            return
        # One box: when the template has unsaved edits, the same confirmation
        # says that they go with it.
        confirm_key = (
            "cross.delete_module_confirm_dirty"
            if self.has_unsaved_module_template_edits()
            else "cross.delete_module_confirm"
        )
        answer = QMessageBox.question(
            self,
            self.language.tr("cross.delete_module"),
            self.language.tr(confirm_key),
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_module_template(self._editing_module_id)

    @Slot()
    def _choose_module_import(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            self.language.tr("cross.import_module"),
            "",
            self.language.tr("cross.json_files"),
        )
        if not path:
            return
        # Ask before the template library is written: "No" must not import.
        if not self.confirm_leaving_module_template_edits():
            return
        try:
            saved = self.templates.import_module(path)
        except Exception as exc:
            self._set_module_error(str(exc))
            return
        self._set_module_error("")
        self.refresh_modules(saved.module_id)

    @Slot()
    def _choose_module_export(self) -> None:
        if self._editing_module_id is None:
            return
        record = self.templates.module(self._editing_module_id)
        path, _selected = QFileDialog.getSaveFileName(
            self,
            self.language.tr("cross.export_module"),
            f"qcmodule_{record.module.name}.json",
            self.language.tr("cross.json_files"),
        )
        if not path:
            return
        try:
            self.templates.export_module(record.module_id, path)
        except Exception as exc:
            self._set_module_error(str(exc))
            return
        self._set_module_error("")

    def _set_module_error(self, message: str) -> None:
        text = str(message).strip()
        self.module_error_label.setText(text)
        self.module_error_label.setVisible(bool(text))

    def _update_module_actions(self) -> None:
        selected = self._editing_module_id is not None
        self.export_module_button.setEnabled(selected)
        self.delete_module_button.setEnabled(selected)

    @Slot()
    def _apply_language_selection(self) -> None:
        target = (
            "zh_CN" if self.language_zh_radio.isChecked() else "en"
        )
        self.language.set_language(target)

    @Slot()
    def retranslate_ui(self) -> None:
        tr = self.language.tr
        self.tabs.setTabText(
            self.tabs.indexOf(self.constants_tab), tr("cross.constants_tab")
        )
        self.tabs.setTabText(
            self.tabs.indexOf(self.modules_tab), tr("cross.modules_tab")
        )
        self.tabs.setTabText(
            self.tabs.indexOf(self.custom_functions_tab),
            tr("cross.custom_functions_tab"),
        )
        self.tabs.setTabText(
            self.tabs.indexOf(self.list_generators_tab),
            tr("cross.list_generators_tab"),
        )
        self.tabs.setTabText(
            self.tabs.indexOf(self.column_code_tab), tr("cross.column_code_tab")
        )
        self.constant_name.setPlaceholderText(tr("cross.constant_name"))
        self.constant_value.setPlaceholderText(tr("cross.constant_value"))
        self.cancel_constant_button.setText(tr("cross.cancel"))
        self.cancel_constant_button.setVisible(
            self._editing_constant_name is not None
        )
        self.save_constant_button.setText(
            tr("cross.save_changes")
            if self._editing_constant_name is not None
            else tr("cross.add_constant")
        )
        self.constant_search.setPlaceholderText(tr("cross.search_constants"))
        self.refresh_constants_button.setText(tr("cross.refresh"))
        self.constants_table.setHorizontalHeaderLabels(
            [tr("cross.name"), tr("cross.value")]
        )
        self.constant_empty_label.setText(tr("cross.no_constants"))
        self.delete_constant_button.setText(tr("cross.delete_constant"))
        self.module_list_title.setText(tr("cross.module_list"))
        self.new_module_button.setText(tr("cross.new_module"))
        self.import_module_button.setText(tr("cross.import_module"))
        self.export_module_button.setText(tr("cross.export_module"))
        self.delete_module_button.setText(tr("cross.delete_module"))
        self.module_empty_label.setText(tr("cross.no_modules"))
        self.module_editor.retranslate_ui()
        self.tabs.setTabText(
            self.tabs.indexOf(self.qc_window_tab), tr("cross.qc_window_tab")
        )
        self.qc_start_group.setTitle(tr("cross.qc_start_group"))
        self.auto_open_viewer_box.setText(tr("cross.auto_open_viewer"))
        self.auto_open_viewer_hint.setText(tr("cross.auto_open_viewer_hint"))
        self.row_commands_group.setTitle(tr("cross.row_commands_group"))
        self.row_commands_close_box.setText(tr("cross.row_commands_close_previous"))
        self.row_commands_close_hint.setText(tr("cross.row_commands_close_previous_hint"))
        self.tabs.setTabText(
            self.tabs.indexOf(self.environment_tab), tr("environment.tab")
        )
        self.environment_tab.retranslate_ui()
        self.tabs.setTabText(
            self.tabs.indexOf(self.language_tab), tr("cross.language_tab")
        )
        self.language_intro.setText(tr("cross.language_intro"))
        self.language_group.setTitle(tr("cross.language_group"))
        self.language_zh_radio.setText(tr("cross.language_zh"))
        self.language_en_radio.setText(tr("cross.language_en"))
        self.language_zh_radio.setChecked(self.language.language == "zh_CN")
        self.language_en_radio.setChecked(self.language.language == "en")
        self.setAccessibleName(tr("cross.page_accessible"))


__all__ = ["QtCrossProjectSettingsPage"]
