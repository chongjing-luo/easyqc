"""Typed Qt project, subject, constant and module configuration pages."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path

import pandas as pd
from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Slot
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFont,
    QFontMetrics,
    QKeySequence,
    QPainter,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.code_executor import default_command_mode, external_command_environment
from core.constant_values import constant_problems, constants_using, resolve_constants
from core.configuration_service import (
    ConfigurationService,
    ConfigurationSnapshot,
    ProjectListEntry,
)
from core.module_filter import (
    ModuleFilterCompatibilityError,
    normalize_module_filter,
    resolve_module_filter_identities,
)
from core.module_order import ORDER_RANDOM, ModuleOrder, module_order
from core.project_context_service import module_variable_table
from core.module_repository import ModuleRecord
from core.project_clone_service import ProjectCloneError, ProjectCloneService
from core.table_view_service import TableViewService, filter_expression_custom_functions
from core.project_template_service import ProjectTemplateService
from core.template_service import TemplateService
from gui_qt.independent_windows import show_window
from gui_qt.empty_state import EmptyStateOverlay
from gui_qt.filter_dialog import FilterDialog
from gui_qt.project_clone_dialog import ProjectCloneDialog, describe_clone_issue
from gui_qt.i18n import (
    LanguageController,
    get_or_create_language_controller,
    protect_user_text,
    translate_ui_text,
)
from gui_qt.module_command_editor import (
    CommandDebugSource,
    ModuleCommandGroupsEditor,
    command_groups,
    confirm_command_group_syntax,
)
from gui_qt.module_order_dialog import ModuleOrderDialog
from gui_qt.module_score_table import (
    default_score_row,
    move_score_row,
    score_options_text,
    set_up_score_columns,
    sync_score_table_height,
    update_score_move_actions,
)
from gui_qt.field_help import install_field_help
from gui_qt.module_tag_editor import (
    ModuleTagEditor,
    normalize_stored_tag_labels,
)
from gui_qt.qc_list_import_page import QtQcListImportPage
from gui_qt.read_only_table_preview_dialog import ReadOnlyTablePreviewDialog
from gui_qt.row_order_header import RowOrderHeader
from gui_qt.row_order_list import RowOrderList
from gui_qt.table_clipboard import (
    create_copy_menu, install_table_copy_shortcut, prepare_cell_context_selection,
)
from gui_qt.task_runner import RevisionedTaskController
from gui_qt.template_copy_dialogs import (
    ConstantTemplateCopyDialog,
    ModuleTemplateCopyDialog,
)
from gui_qt.project_overview import ProjectOverview
from gui_qt.theme import (
    CONTROL_SPACING,
    PALETTE,
    MessageLabel,
    configure_data_grid,
    set_button_role,
    set_label_tone,
)
from gui_qt.unsaved_changes import ask_unsaved
from models.qcmodule import (
    QCModule,
    Score,
    SoftwareVersion,
    Tag,
    normalize_module_commands,
    ordered_command_groups,
)
from models.table_view_state import FilterExpression, TableViewState


@dataclass(frozen=True)
class _PreparedModuleListPreview:
    """One revision-bound module-list snapshot prepared outside the GUI thread."""

    revision: int
    module_name: str
    service: TableViewService
    expression: FilterExpression
    matched_total: int | None
    compatibility_error: str = ""
    order: ModuleOrder = ModuleOrder()
    # Not empty: the order cannot be used (a column that is gone, for example).
    order_error: str = ""
    # A random order cannot be a sort rule: these are the entries, in that order.
    shuffled: TableViewService | None = None

    def preview(self) -> tuple[TableViewService, TableViewState]:
        """The list as QC goes through it."""

        if self.shuffled is not None:
            return self.shuffled, self.shuffled.default_state(page_size=200)
        state = self.service.default_state(page_size=200).with_filter(self.expression)
        return self.service, state.with_sort_rules(self.order.sort_rules)


def _module_identity_text(label: str, name: str, rater: str | None) -> str:
    """One line for a module: its label, its name if that differs, its rater."""

    parts = [label] if label == name else [label, name]
    return " · ".join([*parts, rater or translate_ui_text("只读")])


class _ModuleIdentityLabel(QLabel):
    """Paint a module's line on one row, the label stronger than the rest."""

    def __init__(self, text: str, label: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._label = label

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt virtual API
        painter = QPainter(self)
        area = self.contentsRect()
        rest = self.text()[len(self._label):]
        strong = QFont(self.font())
        strong.setWeight(QFont.Weight.DemiBold)
        flags = int(Qt.AlignLeft | Qt.AlignVCenter)
        for text, font, color in (
            (self._label, strong, self.palette().windowText().color()),
            (rest, self.font(), QColor(PALETTE["text_secondary"])),
        ):
            metrics = QFontMetrics(font)
            painter.setFont(font)
            painter.setPen(color)
            shown = metrics.elidedText(text, Qt.ElideRight, max(0, area.width()))
            painter.drawText(area, flags, shown)
            if shown != text:
                break
            area.setLeft(area.left() + metrics.horizontalAdvance(text))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt virtual API
        hint = super().minimumSizeHint()
        return QSize(0, hint.height())


def _new_strip_toolbar(
    title: str,
    object_name: str,
    parent: QWidget,
) -> QToolBar:
    """One non-movable text-only strip toolbar for module action groups."""

    toolbar = QToolBar(title, parent)
    toolbar.setObjectName(object_name)
    toolbar.setAccessibleName(title)
    toolbar.setMovable(False)
    toolbar.setFloatable(False)
    toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
    toolbar.setSizePolicy(
        QSizePolicy.Preferred,
        QSizePolicy.Fixed,
    )
    return toolbar


# The one tag a new module starts with. Like the starter score row it becomes
# rating data, so it is English whatever the interface language is.
DEFAULT_MODULE_TAG = "Needs review"


class QtProjectConfigWorkspace(QWidget):
    """Render typed configuration forms; Core owns every read/write action."""

    MODULE_LABEL_ROLE = int(Qt.ItemDataRole.UserRole) + 1

    def __init__(
        self,
        configuration: ConfigurationService,
        parent: QWidget | None = None,
        *,
        auto_refresh: bool = True,
        project_loader: Callable[[str], bool] | None = None,
        module_launcher: Callable[[str], bool] | None = None,
        templates: TemplateService | None = None,
        project_templates: ProjectTemplateService | None = None,
        language: LanguageController | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(configuration, ConfigurationService):
            raise TypeError("QtProjectConfigWorkspace requires ConfigurationService")
        self.configuration = configuration
        self.project_loader = project_loader
        self.module_launcher = module_launcher
        if (templates is None) != (project_templates is None):
            raise TypeError(
                "project template UI requires both template services"
            )
        self.templates = templates
        self.project_templates = project_templates
        self.language = language or get_or_create_language_controller()
        self.constant_template_dialog: ConstantTemplateCopyDialog | None = None
        self.project_clone_dialog: ProjectCloneDialog | None = None
        self.module_template_dialog: ModuleTemplateCopyDialog | None = None
        # The open project of the snapshot rendered last ("" when none).
        self._rendered_project_name = ""
        self._loading = False
        # Backing field of the ``_selected_module_name`` property; set before
        # the footer actions exist, so it bypasses the action sync.
        self._selected_module_value: str | None = None
        self._editing_constant_name: str | None = None
        self._constant_project_path: str | None = None
        self._module_form_baseline: tuple | None = None
        # The module to show once the edited one is saved.
        self._module_after_save: str | None = None
        # What the module form shows: the listed module it was loaded from
        # (None for a new module) and the project it belongs to (name, path).
        # Unsaved edits are kept across a refresh only while that project is
        # still the open one.
        self._module_form_module_name: str | None = None
        self._module_form_project: tuple[str, str] | None = None
        self.module_start_buttons: dict[str, QPushButton] = {}
        self._module_filter_subjects = pd.DataFrame(columns=["easyqcid"])
        # (project name, associated values) handed over by the last context refresh.
        self._remembered_association_values: tuple[str, pd.DataFrame] | None = None
        # What the command debug window fills in: project constants and the
        # saved modules (for the module's own QC-list filter).
        self._debug_constants: dict = {}
        self._constant_items: list[tuple[str, object]] = []
        self._list_columns: tuple[str, ...] = ()
        self._debug_modules: dict = {}
        # What ``ProjectOverview.show_project`` takes, for the open project.
        self._overview_values: dict = {
            "entries": 0, "modules": 0, "constants": 0, "ratings": None, "progress": (),
        }
        self._module_filter_profiles = ()
        self._module_filter_expression = FilterExpression()
        self._module_filter_ready_name: str | None = None
        self._module_list_preview: _PreparedModuleListPreview | None = None
        self._module_list_preview_dialogs: list[ReadOnlyTablePreviewDialog] = []
        self._module_filter_revision = 0
        self._pending_module_filter: tuple[
            int,
            str,
            str,
            FilterDialog | None,
        ] | None = None
        self._module_filter_dialog: FilterDialog | None = None
        self._module_order_dialog: ModuleOrderDialog | None = None
        self._io_revision = 0
        self._pending_io: tuple[int, str] | None = None
        self.io_task_controller = RevisionedTaskController(self)
        self.io_task_controller.resultReady.connect(self._handle_io_result)
        self.io_task_controller.errorRaised.connect(self._handle_io_error)
        self.io_task_controller.busyChanged.connect(self._set_io_busy)
        self.module_filter_task_controller = RevisionedTaskController(self)
        self.module_filter_task_controller.resultReady.connect(
            self._handle_module_filter_result
        )
        self.module_filter_task_controller.errorRaised.connect(
            self._handle_module_filter_error
        )
        self.module_filter_task_controller.busyChanged.connect(
            self._set_module_filter_busy
        )
        self.setObjectName("qtProjectConfigWorkspace")
        self.setAccessibleName("EasyQC 项目配置")
        self._build_ui()
        self._install_field_help()
        current = self.configuration.current_project
        self.refresh(
            ConfigurationSnapshot(
                projects=self.configuration.projects(),
                current_project_name=current.name if current is not None else "",
                subjects=pd.DataFrame(columns=["easyqcid"]),
                constants={},
                modules=(),
            )
        )
        if auto_refresh:
            self._submit_io("refresh", self.configuration.snapshot)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.project_splitter = QSplitter(Qt.Horizontal, self)
        self.project_splitter.setObjectName("projectSelectionSplitter")

        project_list_panel = QWidget(self.project_splitter)
        project_list_panel.setObjectName("projectListPanel")
        project_list_panel.setProperty("surface", "true")
        project_list_layout = QVBoxLayout(project_list_panel)
        project_list_layout.setContentsMargins(14, 12, 14, 14)
        project_list_layout.setSpacing(10)
        self.project_list_header = QWidget(project_list_panel)
        project_header_layout = QHBoxLayout(self.project_list_header)
        project_header_layout.setContentsMargins(0, 0, 0, 0)
        project_header_layout.setSpacing(6)
        self.project_list_title = QLabel("项目列表", self.project_list_header)
        self.project_list_title.setObjectName("projectListTitle")
        self.project_list_title.setProperty("role", "cardTitle")
        project_header_layout.addWidget(self.project_list_title)
        project_header_layout.addStretch(1)
        self.project_toolbar = QToolBar("项目列表操作", self.project_list_header)
        self.project_toolbar.setObjectName("configProjectToolbar")
        self.project_toolbar.setProperty("compact", "true")
        self.project_toolbar.setAccessibleName("项目列表操作")
        self.project_toolbar.setMovable(False)
        self.project_toolbar.setFloatable(False)
        self.project_toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.new_project_action, self.new_project_button = self._add_toolbar_action(
            self.project_toolbar,
            "新建项目",
            QKeySequence("Ctrl+N"),
            self._prompt_create_project,
        )
        (
            self.import_project_action,
            self.import_project_button,
        ) = self._add_toolbar_action(
            self.project_toolbar,
            "导入项目",
            QKeySequence("Ctrl+I"),
            self._prompt_import_project,
        )
        # The list is never too narrow for its two buttons.
        self.project_toolbar.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        project_header_layout.addWidget(self.project_toolbar)
        project_list_layout.addWidget(self.project_list_header)

        self.project_list = QListWidget(project_list_panel)
        self.project_list.setObjectName("projectList")
        self.project_list.setAccessibleName("已登记项目")
        protect_user_text(self.project_list, "items")
        self.project_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        project_list_layout.addWidget(self.project_list, 1)
        self.project_list_empty_state = EmptyStateOverlay(
            self.project_list,
            glyph="folder",
            title_key="empty.projects.title",
            hint_key="empty.projects.hint",
            language=self.language,
        )

        project_info_panel = QWidget(self.project_splitter)
        project_info_panel.setObjectName("projectInfoPanel")
        project_info_panel.setProperty("surface", "true")
        project_info_layout = QVBoxLayout(project_info_panel)
        project_info_layout.setContentsMargins(20, 16, 20, 18)
        project_info_layout.setSpacing(14)
        # Name and folder stay fields, so that they can be selected and copied.
        self.project_name_preview = QLineEdit(project_info_panel)
        self.project_name_preview.setObjectName("projectNamePreview")
        self.project_name_preview.setAccessibleName("项目名称")
        protect_user_text(self.project_name_preview, "toolTip")
        self.project_path_preview = QLineEdit(project_info_panel)
        self.project_path_preview.setObjectName("projectPathPreview")
        self.project_path_preview.setAccessibleName("项目目录")
        protect_user_text(self.project_path_preview, "toolTip")
        self.project_path_preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        for field in (self.project_name_preview, self.project_path_preview):
            field.setReadOnly(True)
            field.setProperty("plain", "true")
            # A line edit draws its text 2px inside its frame; there is none.
            field.setTextMargins(-2, 0, 0, 0)
        self.project_state_preview = QLabel("", project_info_panel)
        self.project_state_preview.setObjectName("projectStatePreview")
        self.project_state_preview.setProperty("role", "pill")
        self.project_state_preview.setAccessibleName("项目状态")
        identity_row = QHBoxLayout()
        identity_row.setSpacing(CONTROL_SPACING)
        identity_row.addWidget(self.project_name_preview, 1)
        identity_row.addWidget(self.project_state_preview, 0, Qt.AlignVCenter)
        identity_layout = QVBoxLayout()
        identity_layout.setSpacing(2)
        identity_layout.addLayout(identity_row)
        identity_layout.addWidget(self.project_path_preview)
        project_info_layout.addLayout(identity_layout)

        self.project_detail_toolbar = QToolBar("项目信息操作", project_info_panel)
        self.project_detail_toolbar.setObjectName("projectDetailToolbar")
        self.project_detail_toolbar.setAccessibleName("项目信息操作")
        self.project_detail_toolbar.setMovable(False)
        self.project_detail_toolbar.setFloatable(False)
        self.project_detail_toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.project_detail_toolbar.setProperty("compact", "true")
        self.load_project_action, self.load_project_button = self._add_toolbar_action(
            self.project_detail_toolbar,
            "打开项目",
            QKeySequence("Ctrl+L"),
            self._load_selected_project,
        )
        (
            self.open_project_directory_action,
            self.open_project_directory_button,
        ) = self._add_toolbar_action(
            self.project_detail_toolbar,
            "打开目录",
            QKeySequence(),
            self._open_selected_project_directory,
        )
        (
            self.clone_project_action,
            self.clone_project_button,
        ) = self._add_toolbar_action(
            self.project_detail_toolbar,
            "复制项目…",
            QKeySequence(),
            self._prompt_clone_project,
        )
        self.reload_projects_action, self.reload_projects_button = self._add_toolbar_action(
            self.project_detail_toolbar,
            "刷新",
            QKeySequence(),
            self._reload_projects,
        )
        toolbar_spacer = QWidget(self.project_detail_toolbar)
        toolbar_spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.project_detail_toolbar.addWidget(toolbar_spacer)
        (
            self.remove_project_action,
            self.remove_project_button,
        ) = self._add_toolbar_action(
            self.project_detail_toolbar,
            "取消登记",
            QKeySequence("Ctrl+Shift+Delete"),
            self._confirm_remove_project,
        )
        self.load_project_button.setObjectName("primaryAction")
        set_button_role(self.load_project_button, "primary")
        set_button_role(self.remove_project_button, "danger")
        project_info_layout.addWidget(self.project_detail_toolbar)
        divider = QFrame(project_info_panel)
        divider.setFrameShape(QFrame.HLine)
        project_info_layout.addWidget(divider)
        self.project_overview = ProjectOverview(self.language, project_info_panel)
        project_info_layout.addWidget(self.project_overview, 1)

        self.project_splitter.addWidget(project_list_panel)
        self.project_splitter.addWidget(project_info_panel)
        self.project_splitter.setCollapsible(0, False)
        self.project_splitter.setCollapsible(1, False)
        self.project_splitter.setStretchFactor(0, 1)
        self.project_splitter.setStretchFactor(1, 2)
        self.project_splitter.setSizes([360, 720])
        layout.addWidget(self.project_splitter, 1)

        # Compatibility-only selector for the existing product shell. It is
        # deliberately not part of the visible project-selection interface.
        self.project_combo = QComboBox(self)
        self.project_combo.setObjectName("internalProjectSelector")
        protect_user_text(self.project_combo, "items")
        self.project_combo.hide()

        self.tabs = QTabWidget(self)
        self.tabs.setObjectName("configTabs")
        self.subjects_tab = QtQcListImportPage(
            self.configuration, self.tabs, templates=self.templates,
        )
        self.constants_tab = QWidget(self.tabs)
        self.modules_tab = QWidget(self.tabs)
        self.tabs.addTab(self.subjects_tab, "质控名单导入")
        self.tabs.addTab(self.constants_tab, "常量设置")
        self.tabs.addTab(self.modules_tab, "质控模块")
        self._build_constants_tab()
        self._build_modules_tab()
        self.subject_model = self.subjects_tab.preview_model
        self.subject_table = self.subjects_tab.preview_table
        layout.addWidget(self.tabs, 1)

        self.status_label = MessageLabel("", self)
        self.status_label.setObjectName("configStatus")
        self.status_label.setProperty("role", "secondary")
        self.status_label.setAccessibleName("配置任务状态")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        self.error_label = MessageLabel("", self)
        self.error_label.setObjectName("configError")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.setAccessibleName("配置错误")
        layout.addWidget(self.error_label)

        self.project_list.currentItemChanged.connect(self._preview_project_item)
        self.project_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.project_list.customContextMenuRequested.connect(
            self._show_project_context_menu
        )
        self.project_combo.currentTextChanged.connect(self.project_combo.setToolTip)

    @property
    def _selected_module_name(self) -> str | None:
        return self._selected_module_value

    @_selected_module_name.setter
    def _selected_module_name(self, name: str | None) -> None:
        self._selected_module_value = name
        self._sync_module_selection_actions()

    def _sync_module_selection_actions(self) -> None:
        """Enable list-footer actions only while a module is selected.

        Every selection change goes through the property setter, so the
        footer can never offer Delete/Export/Move for nothing.
        """

        selected = self._selected_module_value is not None
        for action in (
            self.delete_module_action,
            self.export_module_action,
            self.module_up_action,
            self.module_down_action,
        ):
            action.setEnabled(selected)

    def _add_toolbar_action(
        self,
        toolbar: QToolBar,
        text: str,
        shortcut: QKeySequence,
        callback: Callable[[], object],
    ) -> tuple[QAction, QWidget]:
        """Add one native action and return its action/tool-button pair."""

        action = QAction(text, toolbar)
        if not shortcut.isEmpty():
            action.setShortcut(shortcut)
            action.setShortcutContext(Qt.WindowShortcut)
        action.triggered.connect(callback)
        toolbar.addAction(action)
        button = toolbar.widgetForAction(action)
        button.setAccessibleName(text)
        if isinstance(button, QToolButton):
            button.setAutoRaise(False)
            set_button_role(button, "secondary")
        return action, button

    def _sync_module_toolbar_minimum(self) -> None:
        """Keep module toolbar button text readable in narrow windows.

        A QToolButton's minimum size hint is far below its text, so a
        narrowing pane used to compress every button and push the
        rightmost 保存模块 against the edge until it was unclickable.
        Pinning each button to text width plus the theme's QSS padding
        (5px 11px + 1px border per side) stops text clipping; buttons
        that still do not fit overflow into the toolbar's extension menu,
        and the window keeps shrinking freely. Re-run after language
        switches because translated widths differ.
        """

        for toolbar in (self.module_list_footer_toolbar, self.module_commit_toolbar):
            for button in toolbar.findChildren(QToolButton):
                text = button.text()
                if text:
                    button.setMinimumWidth(
                        button.fontMetrics().horizontalAdvance(text) + 24
                    )

    def _install_field_help(self) -> None:
        """Hover help with an example on constants and module fields."""

        for widget, key in (
            (self.constant_name, "help.constant.name"),
            (self.constant_value, "help.constant.value"),
            (self.constant_from_template_button, "help.constant.template"),
            (self.module_name, "help.module.name"),
            (self.module_label, "help.module.label"),
            (self.module_rater, "help.module.rater"),
            (self.set_module_filter_button, "help.module.filter"),
            (self.module_filter_summary, "help.module.filter"),
            (self.clear_module_filter_button, "help.module.clear_filter"),
            (self.set_module_order_button, "help.module.order"),
            (self.module_order_summary, "help.module.order"),
            (self.module_list.viewport(), "help.module.drag"),
            (self.view_filtered_list_button, "help.module.view_filtered"),
            (self.score_section_label, "help.module.scores"),
            (self.score_table.horizontalHeader().viewport(), "help.module.scores"),
            (self.tag_editor.add_button, "help.module.add_tag"),
            (self.module_viewer_title, "help.module.commands"),
            (self.save_module_template_button, "help.module.save_template"),
            (self.save_module_as_new_button, "help.module.save_as_new"),
            (self.import_module_button, "help.module.import"),
            (self.export_module_button, "help.module.export"),
            (self.module_from_template_button, "help.module.from_template"),
        ):
            install_field_help(widget, key, self.language)

    def _build_constants_tab(self) -> None:
        layout = QVBoxLayout(self.constants_tab)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        form = QHBoxLayout()
        self.constant_name = QLineEdit(self.constants_tab)
        self.constant_name.setPlaceholderText("例如 DATA_ROOT")
        self.constant_name.setAccessibleName("常量名")
        self.constant_value = QLineEdit(self.constants_tab)
        self.constant_value.setPlaceholderText("例如 /data/study")
        self.constant_value.setAccessibleName("常量值")
        self.constant_value.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.constant_value.textChanged.connect(self.constant_value.setToolTip)
        self.save_constant_button = QPushButton("添加常量", self.constants_tab)
        self.save_constant_button.setObjectName("primaryAction")
        set_button_role(self.save_constant_button, "primary")
        self.constant_from_template_button = QPushButton(
            "从模板添加",
            self.constants_tab,
        )
        self.cancel_constant_button = QPushButton("取消编辑", self.constants_tab)
        self.cancel_constant_button.hide()
        form.addWidget(QLabel("常量名", self.constants_tab))
        form.addWidget(self.constant_name)
        form.addWidget(QLabel("值", self.constants_tab))
        form.addWidget(self.constant_value, 2)
        form.addWidget(self.cancel_constant_button)
        form.addWidget(self.constant_from_template_button)
        form.addWidget(self.save_constant_button)
        layout.addLayout(form)

        search_row = QHBoxLayout()
        self.constant_search = QLineEdit(self.constants_tab)
        self.constant_search.setObjectName("constantSearch")
        self.constant_search.setAccessibleName("搜索常量")
        self.constant_search.setPlaceholderText("搜索常量名或值")
        self.constant_search.setClearButtonEnabled(True)
        self.refresh_constants_button = QPushButton("刷新", self.constants_tab)
        search_row.addWidget(self.constant_search, 1)
        search_row.addWidget(self.refresh_constants_button)
        layout.addLayout(search_row)
        self.constants_hint_label = QLabel(
            self.language.tr("page.constants.hint"), self.constants_tab
        )
        self.constants_hint_label.setProperty("role", "tertiary")
        self.constants_hint_label.setWordWrap(True)
        layout.addWidget(self.constants_hint_label)

        self.constants_table = QTableWidget(0, 4, self.constants_tab)
        self.constants_table.setObjectName("constantsTable")
        self.constants_table.setAccessibleName("项目常量")
        self.constants_table.setHorizontalHeaderLabels(["常量名", "值", "操作", "实际值"])
        self.constants_row_header = RowOrderHeader(self.constants_table)
        self.constants_table.setVerticalHeader(self.constants_row_header)
        self.constants_row_header.rowDropped.connect(self._move_constant_row)
        configure_data_grid(self.constants_table, row_height=36)
        constants_header = self.constants_table.horizontalHeader()
        constants_header.setStretchLastSection(False)
        constants_header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        constants_header.setSectionResizeMode(1, QHeaderView.Stretch)
        # As wide as its buttons, see _refresh_constants.
        constants_header.setSectionResizeMode(2, QHeaderView.Fixed)
        # Shown before the buttons, and only when a value is built on others.
        constants_header.setSectionResizeMode(3, QHeaderView.Stretch)
        constants_header.moveSection(3, 2)
        self.constants_table.setColumnHidden(3, True)
        # Single cells, so that a name or a value can be copied on its own.
        self.constants_table.setSelectionBehavior(QTableWidget.SelectItems)
        self.constants_table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.constants_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._constants_copy_shortcut = install_table_copy_shortcut(
            self.constants_table, (self.constants_table,)
        )
        self.active_constants_context_menu: QMenu | None = None
        self.constants_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.constants_table.customContextMenuRequested.connect(
            self._show_constants_context_menu
        )
        layout.addWidget(self.constants_table, 1)
        self.constants_empty_state = EmptyStateOverlay(
            self.constants_table,
            glyph="braces",
            title_key="empty.constants.title",
            hint_key="empty.constants.hint",
            language=self.language,
        )
        self.constant_error_label = QLabel("", self.constants_tab)
        self.constant_error_label.setObjectName("constantError")
        self.constant_error_label.setProperty("role", "error")
        self.constant_error_label.setAccessibleName("常量操作错误")
        self.constant_error_label.setWordWrap(True)
        self.constant_error_label.hide()
        layout.addWidget(self.constant_error_label)
        self.save_constant_button.clicked.connect(self._save_constant)
        self.cancel_constant_button.clicked.connect(self._reset_constant_form)
        self.refresh_constants_button.clicked.connect(lambda: self._refresh_constants())
        self.constant_from_template_button.clicked.connect(
            self._open_constant_template_dialog
        )
        self.constant_from_template_button.setEnabled(self.templates is not None)
        self.constant_search.textChanged.connect(self._filter_constants)
        self.constants_table.cellDoubleClicked.connect(self._edit_constant_row)

    def _build_modules_tab(self) -> None:
        layout = QVBoxLayout(self.modules_tab)
        layout.setContentsMargins(0, 0, 0, 0)
        self.module_splitter = QSplitter(Qt.Horizontal, self.modules_tab)
        self.module_splitter.setObjectName("configModuleSplitter")
        left_panel = QWidget(self.module_splitter)
        left_panel.setObjectName("moduleListPanel")
        left_panel.setProperty("surface", "true")
        left = QVBoxLayout(left_panel)
        left.setContentsMargins(14, 14, 14, 14)
        left.setSpacing(10)
        self.module_list_header = QWidget(left_panel)
        module_header_layout = QHBoxLayout(self.module_list_header)
        module_header_layout.setContentsMargins(0, 0, 0, 0)
        module_header_layout.setSpacing(6)
        self.module_list_title = QLabel("模块列表", self.module_list_header)
        self.module_list_title.setObjectName("moduleListTitle")
        self.module_list_title.setProperty("role", "cardTitle")
        module_header_layout.addWidget(self.module_list_title)
        module_header_layout.addStretch(1)
        self.module_list_toolbar = QToolBar("模块列表操作", self.module_list_header)
        self.module_list_toolbar.setObjectName("configModuleListToolbar")
        self.module_list_toolbar.setProperty("compact", "true")
        self.module_list_toolbar.setAccessibleName("模块列表操作")
        self.module_list_toolbar.setMovable(False)
        self.module_list_toolbar.setFloatable(False)
        self.module_list_toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.new_module_action, self.new_module_button = self._add_toolbar_action(
            self.module_list_toolbar,
            "新建模块",
            QKeySequence("Ctrl+Shift+N"),
            self._confirm_new_module,
        )
        self.import_module_action, self.import_module_button = self._add_toolbar_action(
            self.module_list_toolbar,
            "导入模块",
            QKeySequence("Ctrl+Shift+I"),
            self._choose_module_import,
        )
        (
            self.module_from_template_action,
            self.module_from_template_button,
        ) = self._add_toolbar_action(
            self.module_list_toolbar,
            "从模板添加",
            QKeySequence(),
            self._open_module_template_dialog,
        )
        self.module_from_template_action.setEnabled(self.templates is not None)
        module_header_layout.addWidget(self.module_list_toolbar)
        left.addWidget(self.module_list_header)
        self.module_list = RowOrderList(left_panel)
        self.module_list.rowDropped.connect(self._move_module_row)
        self.module_list.setObjectName("moduleList")
        self.module_list.setAccessibleName("质控模块列表")
        protect_user_text(self.module_list, "items")
        self.module_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        left.addWidget(self.module_list, 1)
        self.module_list_empty_state = EmptyStateOverlay(
            self.module_list,
            glyph="layers",
            title_key="empty.modules.title",
            hint_key="empty.modules.hint",
            language=self.language,
        )
        self.module_list_footer_toolbar = _new_strip_toolbar(
            "模块列表操作",
            "configModuleListFooterActions",
            left_panel,
        )
        self.delete_module_action, self.delete_module_button = self._add_toolbar_action(
            self.module_list_footer_toolbar,
            "删除模块",
            QKeySequence("Ctrl+Delete"),
            self._delete_selected_module,
        )
        self.export_module_action, self.export_module_button = self._add_toolbar_action(
            self.module_list_footer_toolbar,
            "导出模块",
            QKeySequence("Ctrl+E"),
            self._choose_module_export,
        )
        self.module_up_action, self.module_up_button = self._add_toolbar_action(
            self.module_list_footer_toolbar,
            "上移",
            QKeySequence(),
            lambda: self._move_selected_module(-1),
        )
        self.module_down_action, self.module_down_button = self._add_toolbar_action(
            self.module_list_footer_toolbar,
            "下移",
            QKeySequence(),
            lambda: self._move_selected_module(1),
        )
        set_button_role(self.delete_module_button, "danger")
        left.addWidget(self.module_list_footer_toolbar)
        self.module_editor_scroll = QScrollArea(self.module_splitter)
        self.module_editor_scroll.setObjectName("configModuleEditorScroll")
        self.module_editor_scroll.setWidgetResizable(True)
        self.module_editor_scroll.setFrameShape(QFrame.NoFrame)
        editor_widget = QWidget(self.module_editor_scroll)
        editor_widget.setObjectName("configModuleEditor")
        editor = QVBoxLayout(editor_widget)
        editor.setContentsMargins(18, 14, 18, 16)
        editor.setSpacing(10)
        self.module_editor_title = QLabel("模块编辑", editor_widget)
        self.module_editor_title.setObjectName("moduleEditorTitle")
        self.module_editor_title.setProperty("role", "cardTitle")
        editor.addWidget(self.module_editor_title)
        identity_grid = QGridLayout()
        identity_grid.setHorizontalSpacing(10)
        identity_grid.setVerticalSpacing(4)
        self.module_name = QLineEdit(editor_widget)
        self.module_name.setPlaceholderText("模块名称（内部 ID）")
        self.module_name.setAccessibleName("质控模块名称")
        protect_user_text(self.module_name, "toolTip")
        self.module_label = QLineEdit(editor_widget)
        self.module_label.setPlaceholderText("显示标签")
        self.module_label.setAccessibleName("质控模块显示标签")
        protect_user_text(self.module_label, "toolTip")
        self.module_rater = QLineEdit(editor_widget)
        self.module_rater.setPlaceholderText("质控员（留空为只读）")
        self.module_rater.setAccessibleName("质控模块质控员")
        protect_user_text(self.module_rater, "toolTip")
        for column, (title, field) in enumerate(
            (
                ("名称", self.module_name),
                ("显示标签", self.module_label),
                (self.language.tr("cross.rater"), self.module_rater),
            )
        ):
            field_title = QLabel(title, editor_widget)
            field_title.setProperty("role", "fieldTitle")
            field_title.setBuddy(field)
            identity_grid.addWidget(field_title, 0, column)
            if field is self.module_rater:
                self.module_rater_title = field_title
            identity_grid.addWidget(field, 1, column)
            identity_grid.setColumnStretch(column, 1)
        editor.addLayout(identity_grid)

        self.module_filter_section = QFrame(editor_widget)
        self.module_filter_section.setObjectName("moduleFilterSection")
        self.module_filter_section.setProperty("surface", "subtle")
        filter_layout = QVBoxLayout(self.module_filter_section)
        filter_layout.setContentsMargins(12, 10, 12, 10)
        filter_layout.setSpacing(6)
        self.module_filter_title = QLabel("质控名单", self.module_filter_section)
        self.module_filter_title.setObjectName("moduleFilterTitle")
        self.module_filter_title.setProperty("role", "sectionTitle")
        self.module_filter_summary = QLabel("未选择模块", self.module_filter_section)
        self.module_filter_summary.setObjectName("moduleFilterSummary")
        self.module_filter_summary.setAccessibleName("质控名单筛选摘要")
        self.set_module_filter_button = QPushButton(
            "设置筛选",
            self.module_filter_section,
        )
        self.clear_module_filter_button = QPushButton(
            "清除筛选",
            self.module_filter_section,
        )
        self.view_filtered_list_button = QPushButton(
            "查看名单",
            self.module_filter_section,
        )
        self.set_module_filter_button.setAccessibleName("设置质控名单筛选")
        self.clear_module_filter_button.setAccessibleName("清除质控名单筛选")
        self.view_filtered_list_button.setAccessibleName("查看名单")
        self.module_order_summary = QLabel("", self.module_filter_section)
        self.module_order_summary.setObjectName("moduleOrderSummary")
        self.module_order_summary.setWordWrap(True)
        protect_user_text(self.module_order_summary, "text")
        self.set_module_order_button = QPushButton(self.module_filter_section)
        # All buttons beside the title, what is set in one line below.
        button_row = QHBoxLayout()
        button_row.addWidget(self.module_filter_title)
        button_row.addStretch(1)
        for button in (
            self.set_module_filter_button,
            self.clear_module_filter_button,
            self.set_module_order_button,
            self.view_filtered_list_button,
        ):
            button_row.addWidget(button)
        filter_layout.addLayout(button_row)
        summary_row = QHBoxLayout()
        summary_row.setSpacing(16)
        summary_row.addWidget(self.module_filter_summary)
        summary_row.addWidget(self.module_order_summary, 1)
        filter_layout.addLayout(summary_row)
        self.module_filter_error_label = QLabel("", self.module_filter_section)
        self.module_filter_error_label.setObjectName("moduleFilterError")
        self.module_filter_error_label.setProperty("role", "error")
        self.module_filter_error_label.setAccessibleName("质控名单筛选错误")
        self.module_filter_error_label.setWordWrap(True)
        self.module_filter_error_label.hide()
        filter_layout.addWidget(self.module_filter_error_label)
        editor.addWidget(self.module_filter_section)

        self.score_table = QTableWidget(0, 2, editor_widget)
        self.score_table.horizontalHeader().setDefaultSectionSize(150)
        set_up_score_columns(self.score_table)
        self.score_table.setHorizontalHeaderLabels(["评分项", "选项（逗号分隔）", "类型"])
        self.score_section_label = QLabel("评分项", editor_widget)
        self.score_section_label.setProperty("role", "sectionTitle")
        editor.addWidget(self.score_section_label)
        editor.addWidget(self.score_table)

        self.module_row_actions_toolbar = QToolBar("模块条目操作", editor_widget)
        self.module_row_actions_toolbar.setObjectName("configModuleRowActions")
        self.module_row_actions_toolbar.setMovable(False)
        self.module_row_actions_toolbar.setFloatable(False)
        self.module_row_actions_toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.add_score_action, self.add_score_button = self._add_toolbar_action(
            self.module_row_actions_toolbar,
            "添加评分项",
            QKeySequence(),
            lambda: self._append_score_row(default_score_row(self.language)),
        )
        (
            self.remove_score_action,
            self.remove_score_button,
        ) = self._add_toolbar_action(
            self.module_row_actions_toolbar,
            "删除评分项",
            QKeySequence(),
            self._remove_score_row,
        )
        (
            self.move_score_up_action,
            self.move_score_up_button,
        ) = self._add_toolbar_action(
            self.module_row_actions_toolbar,
            self.language.tr("cross.move_score_up"),
            QKeySequence(),
            lambda: self._move_score_row(-1),
        )
        (
            self.move_score_down_action,
            self.move_score_down_button,
        ) = self._add_toolbar_action(
            self.module_row_actions_toolbar,
            self.language.tr("cross.move_score_down"),
            QKeySequence(),
            lambda: self._move_score_row(1),
        )
        editor.addWidget(self.module_row_actions_toolbar)
        self.score_table.itemSelectionChanged.connect(
            self._update_score_move_actions
        )
        self._update_score_move_actions()

        self.module_tags_title = QLabel("标签", editor_widget)
        self.module_tags_title.setProperty("role", "sectionTitle")
        editor.addWidget(self.module_tags_title)
        self.tag_editor = ModuleTagEditor(self.language, editor_widget)
        editor.addWidget(self.tag_editor)

        self.module_viewer_section = QFrame(editor_widget)
        self.module_viewer_section.setObjectName("moduleViewerSection")
        self.module_viewer_section.setProperty("surface", "subtle")
        viewer_layout = QVBoxLayout(self.module_viewer_section)
        viewer_layout.setContentsMargins(12, 10, 12, 10)
        viewer_layout.setSpacing(6)
        self.module_viewer_title = QLabel("外部图像查看器", self.module_viewer_section)
        self.module_viewer_title.setObjectName("moduleViewerTitle")
        self.module_viewer_title.setProperty("role", "sectionTitle")
        viewer_layout.addWidget(self.module_viewer_title)
        self.command_editor = ModuleCommandGroupsEditor(
            self.language,
            self.module_viewer_section,
        )
        self.command_editor.set_debug_source_provider(self._command_debug_source)
        # The debug window's "Apply and save module" saves the whole form the
        # way the 保存模块 button does, and closes only when that saved.
        self.command_editor.set_apply_saver(self._save_module_form)
        self.command_editor.set_software_library(self.templates)
        viewer_layout.addWidget(self.command_editor)
        self.module_control = QCheckBox(
            "重新启动前关闭由 EasyQC 管理的查看器",
            self.module_viewer_section,
        )
        self.module_control.setToolTip(
            "开启后，切换条目或重新打开查看器前，先关闭 EasyQC 启动的查看器窗口，避免窗口越开越多。"
            "只能关闭 EasyQC 直接启动的程序：如果命令通过 macOS 的 open -a 或其他启动后立即退出的"
            "包装程序打开查看器，窗口无法被关闭；请改为直接调用程序本身，例如 "
            "/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL。"
        )
        viewer_layout.addWidget(self.module_control)
        editor.addWidget(self.module_viewer_section)
        # A tall (maximized) window used to spread the sections apart, since
        # every section kept its own height; the spare height goes below.
        editor.addStretch(1)

        self.module_commit_toolbar = _new_strip_toolbar(
            "模块保存操作",
            "configModuleCommitActions",
            self.modules_tab,
        )
        (
            self.save_module_template_action,
            self.save_module_template_button,
        ) = self._add_toolbar_action(
            self.module_commit_toolbar,
            "存为模板",
            QKeySequence(),
            self._save_module_as_template,
        )
        self.save_module_template_action.setEnabled(self.templates is not None)
        (
            self.save_module_as_new_action,
            self.save_module_as_new_button,
        ) = self._add_toolbar_action(
            self.module_commit_toolbar,
            "另存为新模块",
            QKeySequence(),
            self._save_module_form_as_new,
        )
        self.discard_module_action, self.discard_module_button = self._add_toolbar_action(
            self.module_commit_toolbar,
            "放弃更改",
            QKeySequence(),
            self._discard_module_form,
        )
        self.save_module_action, self.save_module_button = self._add_toolbar_action(
            self.module_commit_toolbar,
            "保存模块",
            QKeySequence("Ctrl+S"),
            self._save_module_form,
        )
        self._sync_module_toolbar_minimum()
        self.save_module_button.setObjectName("primaryAction")
        set_button_role(self.save_module_button, "primary")
        self.module_editor_scroll.setWidget(editor_widget)
        editor_pane = QWidget(self.modules_tab)
        editor_pane.setObjectName("configModuleEditorPane")
        editor_pane.setProperty("surface", "true")
        editor_pane_layout = QVBoxLayout(editor_pane)
        editor_pane_layout.setContentsMargins(1, 1, 1, 1)
        editor_pane_layout.setSpacing(0)
        editor_pane_layout.addWidget(self.module_editor_scroll, 1)
        module_commit_row = QWidget(editor_pane)
        module_commit_row.setObjectName("configModuleCommitRow")
        module_commit_layout = QHBoxLayout(module_commit_row)
        module_commit_layout.setContentsMargins(12, 10, 12, 10)
        module_commit_layout.addStretch(1)
        module_commit_layout.addWidget(self.module_commit_toolbar)
        editor_pane_layout.addWidget(module_commit_row)
        self.module_splitter.addWidget(left_panel)
        self.module_splitter.addWidget(editor_pane)
        self.module_splitter.setCollapsible(0, False)
        self.module_splitter.setCollapsible(1, False)
        self.module_splitter.setStretchFactor(0, 2)
        self.module_splitter.setStretchFactor(1, 3)
        self.module_splitter.setSizes([450, 550])
        layout.addWidget(self.module_splitter, 1)
        self.module_launch_status_label = QLabel("", self.modules_tab)
        self.module_launch_status_label.setObjectName("moduleLaunchStatus")
        self.module_launch_status_label.setProperty("role", "secondary")
        self.module_launch_status_label.setAccessibleName("质控启动状态")
        self.module_launch_status_label.setWordWrap(True)
        self.module_launch_status_label.hide()
        layout.addWidget(self.module_launch_status_label)

        self.module_list.currentRowChanged.connect(self._module_row_changed)
        self.set_module_filter_button.clicked.connect(
            self._open_module_filter_dialog
        )
        self.clear_module_filter_button.clicked.connect(
            self._clear_module_filter
        )
        self.set_module_order_button.clicked.connect(self._open_module_order_dialog)
        self.view_filtered_list_button.clicked.connect(
            lambda: self._open_module_list_preview()
        )
        self._update_module_filter_action_state()

    @property
    def error_text(self) -> str:
        return self.error_label.text()

    def refresh(
        self,
        snapshot: ConfigurationSnapshot | None = None,
        *,
        keep_unsaved_module_edits: bool = False,
    ) -> None:
        """Render a configuration snapshot.

        The project, subject and constant views always follow ``snapshot``.
        The module form is reloaded from it unless it has unsaved edits of the
        project still open; ``_refresh_modules`` decides. Therefore
        ``keep_unsaved_module_edits`` is accepted for its callers and has no
        effect of its own any more.
        """
        snapshot = self.configuration.snapshot() if snapshot is None else snapshot
        self._loading = True
        try:
            previous_item = self.project_list.currentItem()
            previous_preview = previous_item.text() if previous_item is not None else ""
            previous_entry = (
                previous_item.data(Qt.UserRole) if previous_item is not None else None
            )
            # With nothing open before, the list sat on its fallback row, not
            # on a project the user picked to preview: it follows the project
            # that is open now.
            previous_was_current = bool(
                isinstance(previous_entry, ProjectListEntry)
                and previous_entry.is_current
            ) or not self._rendered_project_name
            entries_by_name = {
                entry.name: entry for entry in self.configuration.project_entries()
            }
            missing_entries = set(snapshot.projects) - set(entries_by_name)
            if missing_entries:
                raise ValueError(
                    f"项目预览信息不可用：{sorted(missing_entries)}"
                )
            self.project_list.blockSignals(True)
            self.project_list.clear()
            self.project_combo.clear()
            for project_name in snapshot.projects:
                entry = entries_by_name[project_name]
                self.project_list.addItem(project_name)
                list_item = self.project_list.item(self.project_list.count() - 1)
                list_item.setData(Qt.UserRole, entry)
                list_item.setToolTip(
                    f"{entry.name}\n{entry.path}" if str(entry.path) not in {"", "."} else entry.name
                )
                self.project_combo.addItem(project_name)
                self.project_combo.setItemData(
                    self.project_combo.count() - 1,
                    project_name,
                    Qt.ToolTipRole,
                )
            if snapshot.current_project_name:
                self.project_combo.setCurrentText(snapshot.current_project_name)
            selected_name = snapshot.current_project_name if previous_was_current else previous_preview
            if selected_name not in snapshot.projects:
                selected_name = snapshot.current_project_name
            selected_items = self.project_list.findItems(selected_name, Qt.MatchExactly)
            if selected_items:
                self.project_list.setCurrentItem(selected_items[0])
            elif self.project_list.count():
                self.project_list.setCurrentRow(0)
            self.project_list.blockSignals(False)
            if (
                snapshot.rating_count is None
                and self._rendered_project_name == snapshot.current_project_name
            ):
                # Read from the settings alone: the ratings counted last stay
                # until the context that follows has read them again.
                ratings = self._overview_values["ratings"]
                progress = self._overview_values["progress"]
            else:
                ratings, progress = snapshot.rating_count, snapshot.module_progress
            self._overview_values = {
                "entries": len(snapshot.subjects),
                "modules": len(snapshot.modules),
                "constants": len(snapshot.constants),
                "ratings": ratings,
                "progress": progress,
            }
            self._rendered_project_name = snapshot.current_project_name
            self._preview_project_item(self.project_list.currentItem())
            self._refresh_subjects(snapshot.subjects)
            self._refresh_constants(snapshot.constants)
            self._module_filter_subjects = self._module_filter_table(snapshot)
            # The list follows the snapshot. Whether the form is reloaded or
            # keeps its unsaved edits is decided inside _refresh_modules, by
            # the project the form belongs to.
            self._refresh_modules(
                self._selected_module_name, snapshot.modules, keep_new_form=True
            )
        finally:
            self._loading = False

    def _preview_project_item(self, current, _previous=None) -> None:
        """Render one registered project without changing the active project."""

        entry = current.data(Qt.UserRole) if current is not None else None
        if not isinstance(entry, ProjectListEntry):
            self.project_name_preview.clear()
            self.project_path_preview.clear()
            self.project_path_preview.setToolTip("")
            self.project_state_preview.clear()
            self.project_state_preview.hide()
            self.project_overview.clear()
            self.project_combo.setCurrentIndex(-1)
            self._update_project_action_state()
            return
        path_text = "" if str(entry.path) == "." else str(entry.path)
        self.project_name_preview.setText(entry.name)
        self.project_name_preview.setToolTip(entry.name)
        self.project_path_preview.setText(path_text)
        self.project_path_preview.setToolTip(path_text)
        state_source = (
            "当前打开"
            if entry.is_current
            else "最近打开"
            if entry.is_most_recent
            else "已登记"
        )
        state = translate_ui_text(state_source)
        self.project_state_preview.setText(state)
        self.project_state_preview.show()
        set_label_tone(
            self.project_state_preview, "pill", "success" if entry.is_current else None
        )
        if entry.is_current:
            self.project_overview.show_project(**self._overview_values)
        else:
            self.project_overview.clear()
        if self.configuration.current_project is not None:
            self.project_combo.setCurrentText(entry.name)
        else:
            # No project is open (for example after a failed start). Previewing
            # a registered project must not make the selector look as if that
            # project were the open one; the list row is what "open" acts on.
            self.project_combo.setCurrentIndex(-1)
        self._update_project_action_state()

    def retranslate_ui(self) -> None:
        """Refresh presentation-only project status without changing selection."""

        add_from_template = self.language.tr("cross.add_from_template")
        self.constant_from_template_button.setText(add_from_template)
        self.constant_from_template_button.setAccessibleName(add_from_template)
        self.module_from_template_action.setText(add_from_template)
        self.module_from_template_button.setAccessibleName(add_from_template)
        for action, button, key in (
            (
                self.move_score_up_action,
                self.move_score_up_button,
                "cross.move_score_up",
            ),
            (
                self.move_score_down_action,
                self.move_score_down_button,
                "cross.move_score_down",
            ),
        ):
            text = self.language.tr(key)
            action.setText(text)
            action.setToolTip(text)
            button.setAccessibleName(text)
            button.setToolTip(text)
        self.constants_hint_label.setText(self.language.tr("page.constants.hint"))
        self._show_actual_values()
        self._fit_constant_actions()
        self._show_module_order()
        self.module_rater_title.setText(self.language.tr("cross.rater"))
        self.tag_editor.retranslate_ui()
        self.command_editor.retranslate_ui()
        self._sync_module_toolbar_minimum()
        sync_score_table_height(self.score_table)
        self._update_score_move_actions()
        self._preview_project_item(self.project_list.currentItem())
        self._retranslate_module_rows()

    def _retranslate_module_rows(self) -> None:
        """Refresh module-row chrome while retaining project-owned labels."""

        for row in range(self.module_list.count()):
            item = self.module_list.item(row)
            row_widget = self.module_list.itemWidget(item)
            if row_widget is None:
                continue
            label = str(row_widget.property("_easyqc_module_label") or "")
            name = str(row_widget.property("_easyqc_module_name") or "")
            rater = str(row_widget.property("_easyqc_module_rater") or "")
            identity_text = _module_identity_text(label, name, rater)
            identity = row_widget.findChild(QLabel, "moduleRowIdentity")
            start_button = row_widget.findChild(QPushButton, "moduleRowStart")
            if identity is not None:
                identity.setText(identity_text)
                identity.setToolTip(identity_text)
            if start_button is not None:
                start_button.setAccessibleName(
                    f"{translate_ui_text('启动质控')} {label}"
                )

    def _selected_project_entry(self) -> ProjectListEntry | None:
        item = self.project_list.currentItem()
        entry = item.data(Qt.UserRole) if item is not None else None
        return entry if isinstance(entry, ProjectListEntry) else None

    def _update_project_action_state(self) -> None:
        selected = self._selected_project_entry() is not None
        enabled = (
            selected
            and not self.io_task_controller.busy
            and not self.module_filter_write_busy
        )
        self.load_project_action.setEnabled(enabled)
        self.open_project_directory_action.setEnabled(enabled)
        self.clone_project_action.setEnabled(enabled)
        self.remove_project_action.setEnabled(enabled)

    def _reload_projects(self) -> None:
        self._submit_io("refresh", self.configuration.snapshot)

    def _open_selected_project_directory(self) -> None:
        entry = self._selected_project_entry()
        if entry is None:
            return
        path = Path(entry.path)
        if not path.is_dir():
            self._set_error(f"项目目录不存在: {path}")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self._set_error(f"无法打开项目目录: {path}")
            return
        self._set_error("")

    def _refresh_subjects(self, frame: pd.DataFrame | None = None) -> None:
        if frame is None:
            frame = (
                self.configuration.subjects()
                if self.configuration.current_project
                else pd.DataFrame(columns=["easyqcid"])
            )
        self.subjects_tab.refresh_current(frame)
        self._list_columns = tuple(str(column) for column in frame.columns)
        self._show_actual_values()

    def _refresh_constants(self, constants: dict | None = None) -> None:
        project = self.configuration.current_project
        project_path = str(project.path) if project is not None else None
        if project_path != self._constant_project_path:
            self._reset_constant_form()
            self._constant_project_path = project_path
        items = list(
            (self.configuration.constants() if constants is None else constants).items()
        )
        # The page shows the text as written; the debugger uses the values.
        values = (
            resolve_constants(dict(items), project.path) if project is not None else {}
        )
        self._debug_constants = values
        self._constant_items = items
        self.constants_table.setRowCount(len(items))
        for row, (name, value) in enumerate(items):
            name_item = QTableWidgetItem(str(name))
            name_item.setToolTip(str(name))
            value_item = QTableWidgetItem(str(value))
            value_item.setToolTip(str(value))
            self.constants_table.setItem(row, 0, name_item)
            self.constants_table.setItem(row, 1, value_item)
            # Holds buttons, no text: never part of what is selected and copied.
            actions_item = QTableWidgetItem()
            actions_item.setFlags(Qt.ItemIsEnabled)
            self.constants_table.setItem(row, 2, actions_item)
            actions = QWidget(self.constants_table)
            action_layout = QHBoxLayout(actions)
            action_layout.setContentsMargins(0, 0, 0, 0)
            action_layout.setSpacing(4)
            edit_button = QPushButton("编辑", actions)
            template_button = QPushButton("存为模板", actions)
            template_button.setEnabled(self.templates is not None)
            delete_button = QPushButton("删除", actions)
            set_button_role(edit_button, "quiet")
            set_button_role(template_button, "quiet")
            set_button_role(delete_button, "danger")
            edit_button.clicked.connect(
                lambda _checked=False, constant_name=str(name): self._edit_constant_name(
                    constant_name
                )
            )
            template_button.clicked.connect(
                lambda _checked=False, constant_name=str(name): (
                    self._save_constant_as_template(constant_name)
                )
            )
            delete_button.clicked.connect(
                lambda _checked=False, constant_name=str(name): self._delete_constant(
                    constant_name
                )
            )
            action_layout.addStretch(1)
            action_layout.addWidget(edit_button)
            action_layout.addWidget(template_button)
            action_layout.addWidget(delete_button)
            self.constants_table.setCellWidget(row, 2, actions)
        self._show_actual_values()
        self._fit_constant_actions()
        self._filter_constants(self.constant_search.text())

    @Slot(object)
    def _show_constants_context_menu(self, position: object) -> None:
        table = self.constants_table
        prepare_cell_context_selection(table, table.indexAt(position))
        if self.active_constants_context_menu is not None:
            self.active_constants_context_menu.close()
            self.active_constants_context_menu.deleteLater()
        menu = create_copy_menu((table,), table, language=self.language)
        self.active_constants_context_menu = menu
        menu.popup(table.viewport().mapToGlobal(position))

    def _show_actual_values(self) -> None:
        """Fill the column with the worked-out values, or what looks wrong.

        A mistyped name is no error, the text could be meant that way, but
        otherwise it shows only when a viewer does not find its file.
        """

        constants = dict(self._constant_items)
        environment = external_command_environment() if constants else {}
        wanted = False
        for row, (name, value) in enumerate(self._constant_items):
            actual = self._debug_constants.get(name, value)
            problems = [
                self.language.tr(f"constants.problem.{problem.kind}", name=problem.name)
                for problem in constant_problems(
                    name, constants, self._list_columns, environment
                )
            ]
            wanted = wanted or bool(problems) or actual != value
            item = QTableWidgetItem("" if actual == value else str(actual))
            item.setToolTip("\n".join([*problems, str(actual)]))
            if problems:
                item.setText(self.language.tr("constants.problem.separator").join(problems))
                item.setForeground(QColor(PALETTE["warning"]))
            self.constants_table.setItem(row, 3, item)
        self.constants_table.setColumnHidden(3, not wanted)

    def _fit_constant_actions(self) -> None:
        """Make the actions column as wide as its buttons in this language."""

        metrics = self.constants_table.fontMetrics()
        # Per button its padding and border, then the gaps and the cell's edge.
        self.constants_table.setColumnWidth(
            2,
            sum(
                metrics.horizontalAdvance(translate_ui_text(text)) + 24
                for text in ("编辑", "存为模板", "删除")
            )
            + 20,
        )

    def _refresh_modules(
        self,
        selected_name: str | None = None,
        modules: tuple | None = None,
        *,
        reload_form: bool = False,
        keep_new_form: bool = False,
    ) -> None:
        """Rebuild the module list from ``modules``, then show ``selected_name``.

        The form is not reloaded while it has unsaved edits of the project
        still open: it keeps them, and the module they belong to is selected
        again (no row for a new module), whatever ``selected_name`` names.
        Callers that must show what is stored (after a save, a delete or
        "放弃更改") pass ``reload_form=True``. A refresh from outside passes
        ``keep_new_form=True``: a new module's form also stays while it is
        empty, or what is typed next would go into another module.
        """

        modules = self.configuration.modules() if modules is None else modules
        new_form = (
            self._module_form_baseline is not None
            and self._module_form_module_name is None
        )
        keep_form = (
            not reload_form
            and (self.has_unsaved_module_edits() or (keep_new_form and new_form))
            and self._module_form_project == self._current_project_identity()
        )
        self._debug_modules = {module.name: module for module in modules}
        self.module_list.blockSignals(True)
        self.module_list.clear()
        self.module_start_buttons = {}
        for module in modules:
            item_text = module.label
            identity_text = _module_identity_text(module.label, module.name, module.rater)
            tooltip = identity_text
            item = QListWidgetItem("", self.module_list)
            item.setData(Qt.UserRole, module.name)
            item.setData(self.MODULE_LABEL_ROLE, item_text)
            item.setData(
                Qt.AccessibleTextRole,
                identity_text,
            )
            item.setToolTip(tooltip)
            row_widget = QWidget(self.module_list)
            row_widget.setProperty("_easyqc_module_label", module.label)
            row_widget.setProperty("_easyqc_module_name", module.name)
            row_widget.setProperty("_easyqc_module_rater", module.rater or "")
            row_layout = QHBoxLayout(row_widget)
            row_layout.setContentsMargins(10, 5, 8, 5)
            row_layout.setSpacing(8)
            identity = _ModuleIdentityLabel(identity_text, module.label, row_widget)
            identity.setObjectName("moduleRowIdentity")
            protect_user_text(identity, "text", "toolTip")
            identity.setToolTip(tooltip)
            identity.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            row_layout.addWidget(identity, 1)
            start_button = QPushButton("启动质控", row_widget)
            start_button.setObjectName("moduleRowStart")
            protect_user_text(start_button, "accessibleName")
            set_button_role(start_button, "soft")
            start_button.setAccessibleName(
                f"{translate_ui_text('启动质控')} {module.label}"
            )
            start_button.setEnabled(self.module_launcher is not None)
            install_field_help(start_button, "help.module.start", self.language)
            start_button.clicked.connect(
                lambda _checked=False, module_name=module.name: self._start_module_from_row(
                    module_name
                )
            )
            row_layout.addWidget(start_button)
            item.setSizeHint(QSize(0, row_widget.sizeHint().height()))
            self.module_list.setItemWidget(item, row_widget)
            self.module_start_buttons[module.name] = start_button
        if keep_form:
            # Unsaved edits of this project outlive the rebuilt list: the
            # form is left alone and its own module is selected again. The
            # caller named the module it meant to show, not the one shown.
            self.module_list.setCurrentRow(self._module_row_of(self._module_form_module_name))
            self.module_list.blockSignals(False)
            self._selected_module_name = self._module_form_module_name
            return
        target = next(
            (index for index, module in enumerate(modules) if module.name == selected_name),
            0 if modules else -1,
        )
        self.module_list.setCurrentRow(target)
        self.module_list.blockSignals(False)
        if target >= 0:
            self._load_module_form(modules[target])
        else:
            self._selected_module_name = None
            self._module_form_module_name = None
            self._module_form_project = self._current_project_identity()
            self._module_form_baseline = None
            self._module_filter_ready_name = None
            self._module_list_preview = None
            self.module_filter_summary.setText("未选择模块")
            self._set_module_filter_error("")
            self._update_module_filter_action_state()

    def save_module_commands(
        self,
        module_name: str,
        groups: tuple[tuple[str, str], ...],
        *,
        parent: QWidget | None = None,
        software: tuple[tuple[SoftwareVersion, ...], ...] = (),
    ) -> QCModule | None:
        """Save only a module's command groups (the debugger's Save to module).

        Scores, tags, filter and the control switch stay as stored. Refused
        while this page shows the module with unsaved edits. Direct-mode
        Shell syntax asks once, as on this page; None means cancelled.
        Change events are not sent: the caller refreshes the views and keeps
        open QC windows. Raises with a message on failure. The settings state
        is captured before the stored module is read, so a write that lands in
        between (the background filter save) is refused, not written back.
        """

        if (
            self._selected_module_name == module_name
            and self._module_form_baseline is not None
            and self._module_form_signature() != self._module_form_baseline
        ):
            raise ValueError(self.language.tr("debug.save.module_dirty"))
        expected_state = self.configuration.capture_settings_state()
        stored = next(
            (module for module in self.configuration.modules() if module.name == module_name),
            None,
        )
        if stored is None:
            raise ValueError(self.language.tr("debug.save.unknown_module", name=module_name))
        allow_separators = confirm_command_group_syntax(
            parent or self, self.language, tuple(groups)
        )
        if allow_separators is None:
            return None
        module = deepcopy(stored)
        module.commands = command_groups(groups, software) or None
        module.code = None
        normalize_module_commands(module)
        self.configuration.save_module(
            module,
            original_name=module_name,
            allow_shell_separators=allow_separators,
            notify=False,
            expected_state=expected_state,
        )
        saved = next(
            item for item in self.configuration.modules() if item.name == module_name
        )
        self._debug_modules[module_name] = saved
        if self._selected_module_name == module_name:
            # Clean form of this module: show what was saved.
            self._refresh_modules(module_name)
        return saved

    def _module_filter_table(self, snapshot: ConfigurationSnapshot) -> pd.DataFrame:
        """The table the module filter and the command debugger read.

        The list's columns plus the associated columns ("结果关联"), which only
        a context snapshot knows (``association_values``, keyed by easyqcid).
        The page's own refreshes read settings, not ratings, and bring no
        values: they join the last ones of the same project onto the fresh
        list. Another project's list gets none.
        """

        values = snapshot.association_values
        if values is None:
            remembered = self._remembered_association_values
            if remembered is None or remembered[0] != snapshot.current_project_name:
                return snapshot.subjects
            values = remembered[1]
        else:
            self._remembered_association_values = (
                snapshot.current_project_name,
                values,
            )
        return module_variable_table(snapshot.subjects, values)

    def _command_debug_source(self) -> CommandDebugSource:
        """List entries, constants and the module's own QC list for debugging.

        The module's QC list is its saved QC-list filter applied to the
        master list, as a QC session would build its queue. It is offered
        only when it differs from the master list.
        """

        subjects = self._module_filter_subjects
        module = self._debug_modules.get(self._selected_module_name)
        identities = None
        reason = "debug.source.module_unsaved"
        detail = ""
        if module is not None:
            try:
                expression = normalize_module_filter(module.to_legacy_dict())
                matched = resolve_module_filter_identities(subjects, expression)
            except Exception as exc:
                reason = "debug.source.module_invalid"
                detail = self.language.translate_source(str(exc).strip() or type(exc).__name__)
            else:
                master = tuple(str(value) for value in subjects.get("easyqcid", ()))
                if tuple(matched) == master:
                    reason = "debug.source.module_same"
                else:
                    identities = tuple(matched)
                    reason = ""
        return CommandDebugSource(
            subjects=subjects,
            constants=dict(self._debug_constants),
            module_identities=identities,
            module_list_reason=(
                self.language.tr(reason, detail=detail)
                if reason == "debug.source.module_invalid"
                else self.language.tr(reason) if reason else ""
            ),
            module_name=module.name if module is not None else self.module_name.text().strip(),
            module_label=module.label if module is not None else self.module_label.text().strip(),
        )

    def _module_form_signature(self) -> tuple:
        """Return the editable module fields exactly as rendered."""

        def item_text(table: QTableWidget, row: int, column: int) -> str:
            item = table.item(row, column)
            return item.text().strip() if item is not None else ""

        return (
            self.module_name.text().strip(),
            self.module_label.text().strip(),
            self.module_rater.text().strip(),
            tuple(
                (
                    item_text(self.score_table, row, 0),
                    item_text(self.score_table, row, 1),
                )
                for row in range(self.score_table.rowCount())
            ),
            self.tag_editor.tags(),
            self.command_editor.groups(),
            self.command_editor.group_software(),
            self.module_control.isChecked(),
        )

    def has_unsaved_module_edits(self) -> bool:
        """True while the form differs from what it was loaded or started from:
        a listed module edited since it was loaded, or a new module with input.
        Edits in the debug window that are not applied yet count too: that
        window closes with the module."""

        return self._module_form_baseline is not None and (
            self._module_form_signature() != self._module_form_baseline
            or self.command_editor.has_unapplied_debug_edits()
        )

    def _current_project_identity(self) -> tuple[str, str] | None:
        """Name and path of the open project; None while none is open."""

        project = self.configuration.current_project
        if project is None:
            return None
        return (str(project.name), str(project.path))

    def _refuse_project_switch_for_module_edits(self) -> bool:
        """Refuse to replace the form while it has unsaved module edits.

        Another project is the one case where the form cannot be kept: it
        belongs to the project being left, and reloading it would silently
        drop the edits. As for unsaved QC drafts (the main window's
        ``load_project``), the action is refused with a message and the
        person saves or drops the edits first.
        """

        if not self.has_unsaved_module_edits():
            return False
        self._set_error("请先保存或放弃当前模块修改，再切换项目")
        return True

    def _module_filter_write_allowed(self) -> bool:
        if self._selected_module_name is None or self._module_form_baseline is None:
            self._set_error(
                "请先保存或放弃当前模块更改，再设置或清除质控名单筛选"
            )
            return False
        if self._module_form_signature() != self._module_form_baseline:
            self._set_error(
                "请先保存或放弃当前模块更改，再设置或清除质控名单筛选"
            )
            return False
        return True

    def _set_module_filter_error(self, message: str) -> None:
        self.module_filter_error_label.setText(message)
        self.module_filter_error_label.setVisible(bool(message))

    def show_module_filter_error(self, message: str) -> None:
        """Present module-filter feedback in the module page's visible region."""

        self._set_module_filter_error(str(message))

    def _set_module_filter_summary(
        self,
        expression: FilterExpression,
        matched_total: int,
    ) -> None:
        self.module_filter_summary.setText(
            "全部名单"
            if not expression.groups
            else f"已筛选：{int(matched_total)} 条"
        )

    def _update_module_filter_action_state(self) -> None:
        idle = not self.module_filter_task_controller.busy
        selected = self._selected_module_name is not None
        prepared = self._module_list_preview
        preview_ready = bool(
            idle
            and selected
            and prepared is not None
            and prepared.revision == self._module_filter_revision
            and prepared.module_name == self._selected_module_name
        )
        self.view_filtered_list_button.setEnabled(
            preview_ready
            and not prepared.compatibility_error
            and not prepared.order_error
        )
        self.set_module_order_button.setEnabled(
            preview_ready and not prepared.compatibility_error
        )
        self._show_module_order()
        if not selected:
            self.set_module_filter_button.setEnabled(idle)
            self.clear_module_filter_button.setEnabled(idle)
            return
        self.set_module_filter_button.setEnabled(
            idle
            and self._module_filter_ready_name == self._selected_module_name
        )
        self.clear_module_filter_button.setEnabled(idle)

    @Slot(bool)
    def _set_module_filter_busy(self, busy: bool) -> None:
        enabled = not self.module_filter_write_busy and not self.io_task_controller.busy
        self.project_combo.setEnabled(enabled)
        self.project_list.setEnabled(enabled)
        self.reload_projects_action.setEnabled(enabled)
        self.new_project_action.setEnabled(enabled)
        self.import_project_action.setEnabled(enabled)
        self.tabs.setEnabled(enabled)
        self.subjects_tab.setEnabled(enabled)
        self.constants_tab.setEnabled(enabled)
        self.modules_tab.setEnabled(enabled)
        self._update_project_action_state()
        if busy:
            self.set_module_filter_button.setEnabled(False)
            self.clear_module_filter_button.setEnabled(False)
            self.set_module_order_button.setEnabled(False)
            self.view_filtered_list_button.setEnabled(False)
            return
        self._update_module_filter_action_state()

    @property
    def module_filter_write_busy(self) -> bool:
        pending = self._pending_module_filter
        return bool(
            self.module_filter_task_controller.busy
            and pending is not None
            and pending[1] == "save"
        )

    def _request_module_filter_preview(self, module) -> None:
        module_name = str(module.name)
        if (
            self._pending_module_filter is not None
            and self._pending_module_filter[1] == "save"
        ):
            self._module_filter_ready_name = None
            self.module_filter_summary.setText("正在等待筛选保存…")
            self._set_module_filter_error("")
            self._update_module_filter_action_state()
            return

        if (
            self._module_filter_dialog is not None
            and self._module_filter_dialog.isVisible()
        ):
            self._module_filter_dialog.reject()
        if self._module_order_dialog is not None:
            self._module_order_dialog.reject()
        self._module_filter_revision += 1
        revision = self._module_filter_revision
        payload = deepcopy(module.to_legacy_dict())
        subjects = self._module_filter_subjects
        self._pending_module_filter = (
            revision,
            "prepare",
            module_name,
            None,
        )
        self._module_filter_ready_name = None
        self._module_list_preview = None
        self._module_filter_profiles = ()
        self.module_filter_summary.setText("正在计算…")
        self._set_module_filter_error("")

        def prepare_filter():
            table_view = TableViewService(subjects)
            # Profiles are lazy: read them here so the GUI slot never profiles the list.
            table_view.profiles
            try:
                expression = normalize_module_filter(payload)
            except ModuleFilterCompatibilityError as exc:
                return _PreparedModuleListPreview(
                    revision=revision,
                    module_name=module_name,
                    service=table_view,
                    expression=FilterExpression(),
                    matched_total=None,
                    compatibility_error=str(exc),
                )
            state = table_view.default_state(
                page_size=max(1, table_view.source_total)
            ).with_filter(expression)
            result = table_view.apply_state(state)
            prepared = _PreparedModuleListPreview(
                revision=revision,
                module_name=module_name,
                service=table_view,
                expression=expression,
                matched_total=result.matched_total,
            )
            try:
                order = module_order(payload)
                prepared = replace(prepared, order=order)
                table_view.validate_state(state.with_sort_rules(order.sort_rules))
                if order.mode == ORDER_RANDOM:
                    identities = resolve_module_filter_identities(subjects, expression, order)
                    rows = pd.Index(subjects["easyqcid"].astype(str).str.strip())
                    return replace(
                        prepared,
                        shuffled=TableViewService(subjects.iloc[rows.get_indexer(identities)]),
                    )
            except (TypeError, ValueError) as exc:
                return replace(prepared, order_error=str(exc))
            return prepared

        self.module_filter_task_controller.submit(revision, prepare_filter)

    def _reload_selected_module_filter_preview(self) -> None:
        if self._selected_module_name is None:
            self._update_module_filter_action_state()
            return
        module = next(
            (
                item
                for item in self.configuration.modules()
                if item.name == self._selected_module_name
            ),
            None,
        )
        if module is None:
            self._module_filter_ready_name = None
            self._module_list_preview = None
            self.module_filter_summary.setText("未选择模块")
            self._update_module_filter_action_state()
            return
        self._request_module_filter_preview(module)

    @Slot(int, object)
    def _handle_module_filter_result(self, revision: int, result: object) -> None:
        pending = self._pending_module_filter
        if pending is None or pending[0] != revision:
            return
        _revision, operation, expected_name, dialog = pending
        self._pending_module_filter = None

        if operation == "prepare":
            if not isinstance(result, _PreparedModuleListPreview):
                self._handle_module_filter_result_error(
                    expected_name,
                    ValueError("质控名单筛选任务返回了无效结果"),
                )
                return
            if (
                result.revision != revision
                or result.module_name != expected_name
                or self._selected_module_name != expected_name
                or revision != self._module_filter_revision
            ):
                return
            self._module_filter_profiles = tuple(result.service.profiles)
            self._module_filter_expression = result.expression
            self._module_filter_ready_name = result.module_name
            self._module_list_preview = result
            if result.compatibility_error:
                self.module_filter_summary.setText("兼容性错误：旧版筛选不可用")
                self._set_module_filter_error(result.compatibility_error)
            else:
                self._set_module_filter_summary(
                    result.expression,
                    int(result.matched_total),
                )
                self._set_module_filter_error(result.order_error)
            self._update_module_filter_action_state()
            return

        if operation != "save":
            self._handle_module_filter_result_error(
                expected_name,
                ValueError(f"不支持的质控名单筛选任务: {operation}"),
            )
            return
        if not isinstance(result, tuple) or len(result) != 3:
            self._handle_module_filter_result_error(
                expected_name,
                ValueError("质控名单筛选保存任务返回了无效结果"),
                dialog,
                preserve_ready=True,
            )
            return
        module_name, expression, identities = result
        if module_name != expected_name:
            self._handle_module_filter_result_error(
                expected_name,
                ValueError("质控名单筛选保存结果与所选模块不一致"),
                dialog,
                preserve_ready=True,
            )
            return

        if dialog is not None:
            dialog.complete_apply()
        if self._selected_module_name == module_name:
            self._module_filter_expression = expression
            self._module_filter_ready_name = module_name
            prepared = self._module_list_preview
            if prepared is not None and prepared.module_name == module_name:
                self._module_list_preview = replace(
                    prepared,
                    revision=revision,
                    expression=expression,
                    matched_total=len(identities),
                    compatibility_error="",
                )
            self._set_module_filter_summary(expression, len(identities))
            self._set_module_filter_error("")
            self._set_error("")
        self.configuration.publish_modules_changed()
        prepared = self._module_list_preview
        if self._selected_module_name != module_name or (
            prepared is not None and prepared.shuffled is not None
        ):
            self._reload_selected_module_filter_preview()
        else:
            self._update_module_filter_action_state()

    def _handle_module_filter_result_error(
        self,
        module_name: str,
        error: object,
        dialog: FilterDialog | None = None,
        *,
        preserve_ready: bool = False,
    ) -> None:
        message = str(error).strip() or type(error).__name__
        if dialog is not None:
            dialog.set_error(message)
        if self._selected_module_name == module_name:
            if not preserve_ready:
                self._module_filter_ready_name = None
                self._module_list_preview = None
                self.module_filter_summary.setText("筛选不可用")
            elif (
                self._module_list_preview is not None
                and self._module_list_preview.module_name == module_name
            ):
                self._module_list_preview = replace(
                    self._module_list_preview,
                    revision=self._module_filter_revision,
                )
            self._set_module_filter_error(message)
            self._set_error(message)
        self._update_module_filter_action_state()

    @Slot(int, object)
    def _handle_module_filter_error(self, revision: int, error: object) -> None:
        pending = self._pending_module_filter
        if pending is None or pending[0] != revision:
            return
        _revision, operation, module_name, dialog = pending
        self._pending_module_filter = None
        self._handle_module_filter_result_error(
            module_name,
            error,
            dialog,
            preserve_ready=operation == "save",
        )
        if operation == "save" and self._selected_module_name != module_name:
            self._reload_selected_module_filter_preview()

    def _filter_dialog_finished(self, dialog: FilterDialog) -> None:
        pending = self._pending_module_filter
        if pending is not None and pending[3] is dialog:
            self._pending_module_filter = (
                pending[0],
                pending[1],
                pending[2],
                None,
            )
        if self._module_filter_dialog is dialog:
            self._module_filter_dialog = None

    def _preview_dialog_finished(
        self,
        dialog: ReadOnlyTablePreviewDialog,
    ) -> None:
        if dialog in self._module_list_preview_dialogs:
            self._module_list_preview_dialogs.remove(dialog)

    def _open_module_list_preview(self) -> ReadOnlyTablePreviewDialog | None:
        """Open the current revision's prepared module-list snapshot."""

        prepared = self._module_list_preview
        if (
            self.module_filter_task_controller.busy
            or prepared is None
            or prepared.revision != self._module_filter_revision
            or prepared.module_name != self._selected_module_name
            or prepared.compatibility_error
            or prepared.order_error
        ):
            self._set_error("质控名单预览仍在加载或已失效")
            return None
        service, state = prepared.preview()
        dialog = ReadOnlyTablePreviewDialog(
            service,
            state,
            f"模块质控名单：{prepared.module_name}",
            self,
            language=self.language,
        )
        dialog.finished.connect(
            lambda _result, target=dialog: self._preview_dialog_finished(target)
        )
        self._module_list_preview_dialogs.append(dialog)
        self._set_error("")
        show_window(dialog)
        return dialog

    def _show_module_order(self) -> None:
        """Say in one line in which order the module's entries are checked."""

        tr = self.language.tr
        self.set_module_order_button.setText(tr("order.set"))
        prepared = self._module_list_preview
        if self._selected_module_name is None or prepared is None:
            self.module_order_summary.setText("")
            return
        order = prepared.order
        if order.sort_rules:
            names = self.language.list_separator().join(
                rule.label if rule.ascending else tr("order.descending", name=rule.label)
                for rule in order.sort_rules
            )
            text = tr("order.summary.columns", names=names)
        elif order.mode == ORDER_RANDOM:
            text = tr("order.summary.random")
        else:
            text = tr("order.summary.list")
        self.module_order_summary.setText(text)

    def _open_module_order_dialog(self) -> None:
        prepared = self._module_list_preview
        if prepared is None or prepared.module_name != self._selected_module_name:
            return
        if self.has_unsaved_module_edits():
            self._set_error(self.language.tr("order.edits_first"))
            return
        if self._module_order_dialog is not None:
            self._module_order_dialog.reject()
        dialog = ModuleOrderDialog(
            tuple(map(str, self._module_filter_subjects.columns)),
            prepared.order,
            self.language,
            self,
        )
        name = prepared.module_name
        dialog.applyRequested.connect(
            lambda order, target=dialog: self._save_module_order(name, order, target)
        )
        dialog.finished.connect(self._module_order_dialog_closed)
        self._module_order_dialog = dialog
        self._set_error("")
        show_window(dialog)

    @Slot()
    def _module_order_dialog_closed(self) -> None:
        if self.sender() is self._module_order_dialog:
            self._module_order_dialog = None

    def _save_module_order(
        self, module_name: str, order: ModuleOrder, dialog: ModuleOrderDialog
    ) -> None:
        if self.module_filter_task_controller.busy or self.io_task_controller.busy:
            dialog.set_error("项目配置任务仍在运行，请稍后重试")
            return
        try:
            self.configuration.save_module_order(
                module_name, order, filter_subjects=self._module_filter_subjects
            )
        except Exception as exc:
            dialog.set_error(str(exc))
            return
        dialog.accept()
        self._set_error("")
        self._reload_selected_module_filter_preview()

    @Slot(int, int)
    def _move_module_row(self, row: int, target: int) -> None:
        item = self.module_list.item(row)
        if item is not None:
            self.move_module(item.data(Qt.UserRole), target - row)

    def _open_module_filter_dialog(self) -> None:
        if not self._module_filter_write_allowed():
            return
        if (
            self.module_filter_task_controller.busy
            or self._module_filter_ready_name != self._selected_module_name
        ):
            self._set_error("质控名单筛选信息仍在加载")
            return
        dialog = FilterDialog(
            self._module_filter_profiles,
            self._module_filter_expression,
            self,
        )
        module_name = self._selected_module_name
        dialog.applyRequested.connect(
            lambda expression, target=dialog, name=module_name: (
                self._submit_module_filter_save(name, expression, target)
            )
        )
        dialog.finished.connect(
            lambda _result, target=dialog: self._filter_dialog_finished(target)
        )
        self._module_filter_dialog = dialog
        self._set_error("")
        show_window(dialog)

    def _submit_module_filter_save(
        self,
        module_name: str,
        expression: FilterExpression,
        dialog: FilterDialog | None = None,
    ) -> None:
        if not self._module_filter_write_allowed():
            if dialog is not None:
                dialog.set_error(self.error_text)
            return
        if module_name != self._selected_module_name:
            message = "所选模块已变化，请重新打开质控名单筛选"
            if dialog is not None:
                dialog.set_error(message)
            self._set_error(message)
            return
        if self.module_filter_task_controller.busy:
            message = "另一项质控名单筛选任务仍在运行"
            if dialog is not None:
                dialog.set_error(message)
            self._set_error(message)
            return
        if self.io_task_controller.busy:
            message = "项目配置任务仍在运行，请稍后重试"
            if dialog is not None:
                dialog.set_error(message)
            self._set_error(message)
            return
        custom = filter_expression_custom_functions(expression)
        if custom and not self._confirm_custom_filter_functions(custom):
            if dialog is not None:
                dialog.set_error("")
            return
        try:
            expected_state = self.configuration.capture_settings_state()
        except Exception as exc:
            message = str(exc).strip() or type(exc).__name__
            if dialog is not None:
                dialog.set_error(message)
            self._set_error(message)
            return
        self._module_filter_revision += 1
        revision = self._module_filter_revision
        self._pending_module_filter = (
            revision,
            "save",
            module_name,
            dialog,
        )
        self._set_error("")
        subjects = self._module_filter_subjects

        def save_filter():
            identities = self.configuration.save_module_filter(
                module_name,
                expression,
                notify=False,
                filter_subjects=subjects,
                expected_state=expected_state,
            )
            return module_name, expression, identities

        self.module_filter_task_controller.submit(revision, save_filter)

    def _confirm_custom_filter_functions(self, names: tuple[str, ...]) -> bool:
        """Warn that a saved module list depends on this computer's function library."""

        answer = QMessageBox.question(
            self,
            "使用了自定义函数",
            "这个质控名单筛选用到了自定义函数 "
            + "、".join(names)
            + "。自定义函数保存在本机的函数库里：换一台电脑、或在函数库中删除或修改这些函数后，"
            "这个模块的名单可能无法计算或结果不同。仍要保存吗？",
        )
        return answer == QMessageBox.StandardButton.Yes

    def _clear_module_filter(self) -> None:
        if not self._module_filter_write_allowed():
            return
        self._submit_module_filter_save(
            self._selected_module_name,
            FilterExpression(),
        )

    def _start_module_from_row(self, module_name: str) -> bool:
        # QC runs the stored module: ask first, or it would run without the
        # edits that are still on the form.
        if self.has_unsaved_module_edits():
            edited = self._selected_module_name
            if not self.confirm_leaving_module_edits():
                return False
            if self.has_unsaved_module_edits():
                self._discard_module_form()
            elif module_name == edited:
                # The save may have renamed it.
                module_name = self._selected_module_name
        selected_label = module_name
        for row in range(self.module_list.count()):
            item = self.module_list.item(row)
            if item.data(Qt.UserRole) == module_name:
                self.module_list.setCurrentItem(item)
                selected_label = (
                    item.data(self.MODULE_LABEL_ROLE) or module_name
                )
                break
        self.set_module_launch_feedback("")
        if self.module_launcher is None:
            self.set_module_launch_feedback("启动失败：当前界面无法启动质控")
            return False
        try:
            accepted = bool(self.module_launcher(module_name))
        except Exception as exc:
            self.set_module_launch_feedback(f"启动失败：{exc}")
            return False
        if not accepted:
            if not self.module_launch_status_label.text():
                self.set_module_launch_feedback(
                    "启动失败：质控启动请求未被接受"
                )
            return False
        self.set_module_launch_feedback(f"已启动质控：{selected_label}")
        self._set_error("")
        return True

    def set_module_launch_feedback(self, message: str) -> None:
        """Show one launch outcome on the page that owns the launch button."""

        text = str(message).strip()
        self.module_launch_status_label.setText(text)
        self.module_launch_status_label.setVisible(bool(text))
        if text.startswith("启动失败"):
            self._set_error(text.removeprefix("启动失败："))

    def _load_selected_project(self) -> None:
        entry = self._selected_project_entry()
        if entry is None:
            return
        name = entry.name
        if self.project_loader is not None:
            if not self.project_loader(name):
                self._set_error("项目打开请求未被接受")
            else:
                self._set_error("")
                self.status_label.setText("正在加载项目…")
            return
        configuration = self.configuration
        if self._refuse_project_switch_for_module_edits():
            return

        def load_project() -> ConfigurationSnapshot:
            configuration.load_project(name, notify=False)
            return configuration.snapshot()

        self._submit_io("load_project", load_project)

    def create_project(self, name: str, path: str) -> bool:
        if self._refuse_project_switch_for_module_edits():
            return False
        try:
            self.configuration.create_project(name, path)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._selected_module_name = None
        self._set_error("")
        self.refresh()
        return True

    def import_project(self, path: str) -> bool:
        if self._refuse_project_switch_for_module_edits():
            return False
        try:
            self.configuration.import_project(path)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._selected_module_name = None
        self._set_error("")
        self.refresh()
        return True

    def remove_project(self, name: str) -> bool:
        # Removing the open project leaves no project, which replaces the
        # form as surely as switching to another one does.
        current = self.configuration.current_project
        if current is not None and current.name == name:
            if self._refuse_project_switch_for_module_edits():
                return False
        try:
            self.configuration.remove_project(name)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._selected_module_name = None
        self._set_error("")
        self.refresh()
        return True

    def _prompt_create_project(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        name, accepted = QInputDialog.getText(
            self,
            translate_ui_text("新建 EasyQC 项目"),
            translate_ui_text("项目名称"),
        )
        if not accepted or not name.strip():
            return
        directory = QFileDialog.getExistingDirectory(
            self,
            translate_ui_text("选择项目上级目录"),
        )
        if directory:
            self.create_project(name, directory)

    def _prompt_import_project(self) -> None:
        if self._refuse_project_switch_for_module_edits():
            return
        directory = QFileDialog.getExistingDirectory(
            self,
            translate_ui_text("选择 EasyQC 项目目录"),
        )
        if directory:
            configuration = self.configuration

            def import_project() -> ConfigurationSnapshot:
                configuration.import_project(directory, notify=False)
                return configuration.snapshot()

            self._submit_io("import_project", import_project)

    def _show_project_context_menu(self, position) -> None:
        item = self.project_list.itemAt(position)
        if item is None:
            return
        self.project_list.setCurrentItem(item)
        menu = QMenu(self.project_list)
        menu.setObjectName("projectListContextMenu")
        menu.addAction(self.load_project_action)
        clone_action = menu.addAction(translate_ui_text("复制为新项目…"))
        clone_action.setEnabled(self.clone_project_action.isEnabled())
        clone_action.triggered.connect(self._prompt_clone_project)
        menu.addAction(self.open_project_directory_action)
        menu.addSeparator()
        menu.addAction(self.remove_project_action)
        menu.popup(self.project_list.viewport().mapToGlobal(position))
        self.project_context_menu = menu

    def _open_cloned_project(self, name: str) -> None:
        items = self.project_list.findItems(name, Qt.MatchExactly)
        if not items:
            return
        self.project_list.setCurrentItem(items[0])
        self._load_selected_project()

    def _project_clone_service(self) -> ProjectCloneService:
        return ProjectCloneService(
            self.configuration.project_service,
            self.configuration.table_service,
            journal=self.configuration.journal,
        )

    def _prompt_clone_project(self) -> None:
        entry = self._selected_project_entry()
        if entry is None:
            return
        current = self.project_clone_dialog
        if current is not None and current.isVisible():
            if current.source_name == entry.name:
                show_window(current)
                return
            current.reject()
        try:
            dialog = ProjectCloneDialog(
                self._project_clone_service(),
                entry.name,
                language=self.language,
                parent=self,
            )
        except Exception as exc:
            self._set_error(str(exc))
            return
        self.project_clone_dialog = dialog
        # Bound slots and an explicit deleteLater() (see QtQcControllerWindow
        # .show_running_commands): no lambda keeps the dialog alive.
        dialog.accepted.connect(self._clone_dialog_accepted)
        dialog.finished.connect(self._clone_dialog_finished)
        show_window(dialog)

    @Slot()
    def _clone_dialog_accepted(self) -> None:
        dialog = self.project_clone_dialog
        if dialog is not None:
            self.clone_project(
                dialog.source_name, dialog.options(), open_after=dialog.open_after
            )

    @Slot(int)
    def _clone_dialog_finished(self, _result: int = 0) -> None:
        dialog, self.project_clone_dialog = self.project_clone_dialog, None
        if dialog is not None:
            dialog.deleteLater()

    def clone_project(self, source_name: str, options, *, open_after: bool = False) -> bool:
        """Run one clone in the background; refresh, select and optionally open it."""

        service = self._project_clone_service()
        configuration = self.configuration
        language = self.language

        def clone_project() -> tuple:
            try:
                project = service.clone(source_name, options)
            except ProjectCloneError as exc:
                raise RuntimeError(
                    "; ".join(
                        describe_clone_issue(language, issue) for issue in exc.issues
                    )
                ) from exc
            return (configuration.snapshot(), project.name, bool(open_after))

        return self._submit_io("clone_project", clone_project)

    def _confirm_remove_project(self) -> None:
        entry = self._selected_project_entry()
        if entry is None:
            return
        name = entry.name
        answer = QMessageBox.question(
            self,
            translate_ui_text("取消项目登记"),
            translate_ui_text(f"取消登记 {name}？项目文件不会被删除。"),
        )
        if answer == QMessageBox.Yes:
            self.remove_project(name)

    def _filter_constants(self, query: str) -> None:
        normalized = str(query).strip().casefold()
        for row in range(self.constants_table.rowCount()):
            name_item = self.constants_table.item(row, 0)
            value_item = self.constants_table.item(row, 1)
            actual_item = self.constants_table.item(row, 3)
            haystack = " ".join(
                item.text()
                for item in (name_item, value_item, actual_item)
                if item is not None
            ).casefold()
            self.constants_table.setRowHidden(
                row,
                bool(normalized and normalized not in haystack),
            )
        # Between hidden rows it would be unclear where a row is dropped.
        self.constants_row_header.set_reorderable(not normalized)
        install_field_help(
            self.constants_row_header.viewport(),
            "help.constant.order_search" if normalized else "help.constant.order",
            self.language,
        )

    @Slot(int, int)
    def _move_constant_row(self, row: int, target: int) -> None:
        item = self.constants_table.item(row, 0)
        if item is None:
            return
        try:
            self.configuration.move_constant(item.text(), target)
        except Exception as exc:
            self._set_constant_error(str(exc))
            return
        self._set_constant_error("")
        self._refresh_constants()
        self.constants_table.selectRow(target)

    def _edit_constant_name(self, name: str) -> None:
        for row in range(self.constants_table.rowCount()):
            item = self.constants_table.item(row, 0)
            if item is not None and item.text() == name:
                self._edit_constant_row(row, 0)
                return

    def _edit_constant_row(self, row: int, _column: int) -> None:
        name_item = self.constants_table.item(row, 0)
        value_item = self.constants_table.item(row, 1)
        if name_item is None or value_item is None:
            return
        self._editing_constant_name = name_item.text()
        self.constant_name.setText(name_item.text())
        self.constant_name.setReadOnly(False)
        self.constant_value.setText(value_item.text())
        self.save_constant_button.setText("保存")
        self.cancel_constant_button.show()
        self.constant_value.setFocus()
        self.constant_value.selectAll()

    def _reset_constant_form(self) -> None:
        self._editing_constant_name = None
        self.constant_name.setReadOnly(False)
        self.constant_name.clear()
        self.constant_value.clear()
        self.save_constant_button.setText("添加常量")
        self.cancel_constant_button.hide()

    def _set_constant_error(self, message: str) -> None:
        self.constant_error_label.setText(message)
        self.constant_error_label.setVisible(bool(message))
        self._set_error(message)

    def _save_constant(self) -> None:
        try:
            if self._editing_constant_name is None:
                self.configuration.add_constant(
                    self.constant_name.text(), self.constant_value.text(),
                )
            else:
                self.configuration.update_constant(
                    self._editing_constant_name,
                    self.constant_name.text(), self.constant_value.text(),
                )
        except Exception as exc:
            self._set_constant_error(str(exc))
            return
        self._reset_constant_form()
        self._set_constant_error("")
        self._refresh_constants()

    def _delete_constant(self, name: str) -> None:
        users = constants_using(name, self.configuration.constants())
        answer = QMessageBox.question(
            self,
            translate_ui_text("删除常量"),
            translate_ui_text(f"删除常量 {name}？该操作不可撤销。")
            + (
                "\n\n" + self.language.tr(
                    "constants.delete.used",
                    names=self.language.list_separator().join(users),
                )
                if users
                else ""
            ),
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.configuration.delete_constant(name)
        except Exception as exc:
            self._set_constant_error(str(exc))
            return
        if self._editing_constant_name == name:
            self._reset_constant_form()
        self._set_constant_error("")
        self._refresh_constants()

    def _save_constant_as_template(self, name: str) -> None:
        if self.templates is None:
            self._set_constant_error(
                translate_ui_text("模板服务不可用，无法保存常量模板")
            )
            return
        constants = self.configuration.constants()
        if name not in constants:
            self._set_constant_error(f"所选常量已不存在：{name}")
            return
        existing = name in self.templates.constants()
        if existing:
            answer = QMessageBox.question(
                self,
                translate_ui_text("覆盖常量模板"),
                translate_ui_text(
                    f"模板库中已存在同名常量模板 {name}。用当前值覆盖它？"
                ),
            )
        else:
            answer = QMessageBox.question(
                self,
                translate_ui_text("保存常量模板"),
                translate_ui_text(f"将常量 {name} 保存为安装模板？"),
            )
        if answer != QMessageBox.Yes:
            return
        try:
            self.templates.set_constant(
                name,
                constants[name],
                old_name=name if existing else None,
            )
        except Exception as exc:
            self._set_constant_error(str(exc))
            return
        self._set_constant_error("")
        self.status_label.setText(translate_ui_text("常量模板已保存"))

    @Slot()
    def _open_constant_template_dialog(self) -> None:
        if self.templates is None or self.project_templates is None:
            self._set_constant_error("模板服务不可用")
            return
        dialog = ConstantTemplateCopyDialog(
            self.templates,
            self.project_templates,
            self.configuration,
            self.language,
            self,
        )
        dialog.accepted.connect(self._constant_template_copied)
        self.constant_template_dialog = dialog
        self._set_constant_error("")
        show_window(dialog)

    @Slot()
    def _constant_template_copied(self) -> None:
        dialog = self.constant_template_dialog
        if dialog is None or not dialog.copied_name:
            return
        self._reset_constant_form()
        self._refresh_constants()
        self._set_constant_error("")

    @Slot()
    def _open_module_template_dialog(self) -> None:
        if self.templates is None or self.project_templates is None:
            self._set_error("模板服务不可用")
            return
        dialog = ModuleTemplateCopyDialog(
            self.templates,
            self.project_templates,
            self.configuration,
            self.language,
            self,
        )
        dialog.accepted.connect(self._module_template_copied)
        self.module_template_dialog = dialog
        self._set_error("")
        show_window(dialog)

    @Slot()
    def _module_template_copied(self) -> None:
        dialog = self.module_template_dialog
        if dialog is None or not dialog.copied_name:
            return
        self._selected_module_name = dialog.copied_name
        self._set_error("")
        self._refresh_modules(dialog.copied_name)

    def _module_row_changed(self, row: int) -> None:
        if self._loading or row < 0:
            return
        modules = self.configuration.modules()
        if row >= len(modules):
            return
        if self.has_unsaved_module_edits():
            choice = self._ask_unsaved_module()
            if choice != "discard":
                # Saving rebuilds the list, which is still handling this row
                # and selects it right after this signal: both wait for the
                # next pass of the event loop.
                self._module_after_save = modules[row].name if choice == "save" else None
                QTimer.singleShot(0, self._leave_or_reselect_edited_module)
                return
            # The reason of a failed save belongs to the edits just dropped.
            self._set_error("")
        self._load_module_form(modules[row])

    def select_module(self, name: str) -> None:
        """Select one module's row, as a click on it would."""

        row = self._module_row_of(name)
        if row >= 0:
            self.module_list.setCurrentRow(row)

    def _module_row_of(self, name: str | None) -> int:
        """Return the list row of the module named ``name``; -1 when absent."""

        return next(
            (
                row
                for row in range(self.module_list.count())
                if self.module_list.item(row).data(Qt.UserRole) == name
            ),
            -1,
        )

    def _ask_unsaved_module(self) -> str:
        """Ask about the form's edits: "save", "discard" or "cancel"."""

        return ask_unsaved(
            self.window(),
            self.language,
            self._selected_module_name
            or self.module_name.text().strip()
            or self.language.tr("unsaved.new_module"),
        )

    def confirm_leaving_module_edits(self) -> bool:
        """Before the edited module is left: save or drop its edits, or stay.

        Returns True when the caller may go on (nothing unsaved, saved, or to
        be dropped) and False when the person keeps editing or the save
        failed; the reason of a failed save is shown on the page.
        """

        if not self.has_unsaved_module_edits():
            return True
        choice = self._ask_unsaved_module()
        if choice == "save":
            self.command_editor.apply_debug_edits()
            return self._save_module_form()
        return choice == "discard"

    def _leave_or_reselect_edited_module(self) -> None:
        """Save the edited module and show the one chosen; else stay on it."""

        target, self._module_after_save = self._module_after_save, None
        if target is not None:
            self.command_editor.apply_debug_edits()
        if target is not None and self._save_module_form():
            self.select_module(target)
        else:
            self._reselect_edited_module()

    @Slot()
    def _confirm_new_module(self) -> None:
        """The "新建模块" button: unsaved edits are not dropped unasked."""

        if self.has_unsaved_module_edits():
            if not self.confirm_leaving_module_edits():
                return
            self._set_error("")
        self._prepare_new_module()

    def _reselect_edited_module(self) -> None:
        self.module_list.blockSignals(True)
        self.module_list.setCurrentRow(self._module_row_of(self._selected_module_name))
        self.module_list.blockSignals(False)

    def _load_module_form(self, module) -> None:
        self._selected_module_name = module.name
        self.module_name.setText(module.name)
        self.module_name.setToolTip(module.name)
        self.module_label.setText(module.label)
        self.module_label.setToolTip(module.label)
        self.module_rater.setText(module.rater or "")
        self.module_rater.setToolTip(module.rater or "")
        self.command_editor.set_module(module)
        self.module_control.setChecked(module.control)
        self.score_table.setRowCount(len(module.scores))
        for row, score in enumerate(module.scores.values()):
            label_item = QTableWidgetItem(score.label or "")
            label_item.setToolTip(score.label or "")
            values_item = QTableWidgetItem(score.num_ or score.num or "")
            values_item.setToolTip(score.num_ or score.num or "")
            self.score_table.setItem(row, 0, label_item)
            self.score_table.setItem(row, 1, values_item)
        sync_score_table_height(self.score_table)
        self._update_score_move_actions()
        self.tag_editor.set_tags(
            normalize_stored_tag_labels(
                tag.label for tag in module.tags.values()
            )
        )
        self._module_form_module_name = module.name
        self._module_form_project = self._current_project_identity()
        self._module_form_baseline = self._module_form_signature()
        self._request_module_filter_preview(module)

    def _prepare_new_module(self) -> None:
        self._selected_module_name = None
        # The editor no longer shows a listed module, so the list must not
        # keep highlighting one; clicking that row afterwards selects it again.
        self.module_list.blockSignals(True)
        self.module_list.setCurrentRow(-1)
        self.module_list.blockSignals(False)
        self.module_name.clear()
        self.module_name.setToolTip("")
        self.module_label.clear()
        self.module_label.setToolTip("")
        self.module_rater.clear()
        self.module_rater.setToolTip("")
        self.command_editor.set_groups([("", default_command_mode())])
        # New modules close earlier viewers by default.
        self.module_control.setChecked(True)
        # Starter values become rating data, so they are English whatever the
        # interface language is (the user asked for this on 2026-12-19).
        score_label, score_values = default_score_row(self.language)
        self.score_table.setRowCount(1)
        self.score_table.setItem(0, 0, QTableWidgetItem(score_label))
        self.score_table.setItem(0, 1, QTableWidgetItem(score_values))
        sync_score_table_height(self.score_table)
        self._update_score_move_actions()
        self.tag_editor.set_tags((DEFAULT_MODULE_TAG,))
        if (
            self._pending_module_filter is not None
            and self._pending_module_filter[1] == "prepare"
        ):
            self._pending_module_filter = None
            self.module_filter_task_controller.cancel()
        self._module_filter_ready_name = None
        self._module_list_preview = None
        self.module_filter_summary.setText("请先保存模块")
        self._set_module_filter_error("")
        self._update_module_filter_action_state()
        # Input into the new module is unsaved work: the empty form is the
        # baseline it is compared with, as a loaded module is for its edits.
        self._module_form_module_name = None
        self._module_form_project = self._current_project_identity()
        self._module_form_baseline = self._module_form_signature()

    def _discard_module_form(self) -> None:
        self.command_editor.close_debug_windows()
        if self._selected_module_name is None:
            self._prepare_new_module()
            self._set_error("")
            return
        module = next(
            (
                item
                for item in self.configuration.modules()
                if item.name == self._selected_module_name
            ),
            None,
        )
        if module is None:
            # "放弃更改" is explicit: the stored list replaces the form even
            # if the form of the module that is gone still has edits.
            self._selected_module_name = None
            self._refresh_modules(reload_form=True)
            return
        self._load_module_form(module)
        self._set_error("")

    def _append_score_row(self, values: tuple[str, str]) -> None:
        """Append one score draft row and resynchronize native height."""

        row = self.score_table.rowCount()
        self.score_table.insertRow(row)
        for column, value in enumerate(values):
            self.score_table.setItem(row, column, QTableWidgetItem(value))
        self.score_table.setCurrentCell(row, 0)
        sync_score_table_height(self.score_table)
        self._update_score_move_actions()

    def _remove_score_row(self) -> None:
        """Remove the selected score draft while retaining one starter row."""

        row = self.score_table.currentRow()
        if row >= 0 and self.score_table.rowCount() > 1:
            self.score_table.removeRow(row)
            sync_score_table_height(self.score_table)
        self._update_score_move_actions()

    def _move_score_row(self, delta: int) -> None:
        move_score_row(self.score_table, delta)
        self._update_score_move_actions()

    def _update_score_move_actions(self) -> None:
        update_score_move_actions(
            self.score_table,
            self.move_score_up_action,
            self.move_score_down_action,
        )

    def add_module(self, name: str, label: str) -> bool:
        try:
            self.configuration.add_module(name, label)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._selected_module_name = name
        self._set_error("")
        self._refresh_modules(name)
        return True

    def move_module(self, name: str, delta: int) -> bool:
        try:
            moved = self.configuration.move_module(name, delta)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._selected_module_name = name
        self._set_error("")
        self._refresh_modules(name)
        return moved

    def _move_selected_module(self, delta: int) -> None:
        if self._selected_module_name:
            self.move_module(self._selected_module_name, delta)

    def _collect_module_from_form(self) -> QCModule | None:
        name = self.module_name.text().strip()
        label = self.module_label.text().strip() or name
        scores = {}
        for row in range(self.score_table.rowCount()):
            score_label = self.score_table.item(row, 0)
            score_values = self.score_table.item(row, 1)
            values = score_values.text().strip() if score_values else ""
            # 分值按手册的三种写法展开（范围、数量、逗号选项）；畸形写法在这里拦下。
            try:
                num_ = score_options_text(row + 1, values)
            except ValueError as exc:
                self._set_error(str(exc))
                return None
            scores[str(row + 1)] = Score(
                key=str(row + 1),
                label=score_label.text().strip() if score_label else "",
                num=values,
                num_=num_,
            )
        tags = {}
        for row, tag_label in enumerate(self.tag_editor.tags()):
            tags[str(row + 1)] = Tag(
                key=str(row + 1),
                label=tag_label.strip(),
            )
        if self._selected_module_name is None:
            module = QCModule(name=name, label=label)
        else:
            module = next(
                (item for item in self.configuration.modules() if item.name == self._selected_module_name),
                None,
            )
            if module is None:
                self._set_error("所选模块已不存在，请重新选择")
                return None
        module = deepcopy(module)
        module.name = name
        module.label = label
        module.rater = self.module_rater.text().strip() or None
        # 项目保存和存为模板共用同一份 0/1/N 归一结果。
        module.commands = self.command_editor.command_groups_payload() or None
        module.code = None
        normalize_module_commands(module)
        module.control = self.module_control.isChecked()
        module.scores = scores
        module.tags = tags
        return module

    def _confirm_direct_shell_syntax(self) -> bool | None:
        """Warn about direct-mode Shell syntax; None means save cancelled.

        多命令组逐组检查、一次弹框汇总列出（组号即界面上的命令组序号）。
        """

        return confirm_command_group_syntax(
            self, self.language, self.command_editor.groups()
        )

    def _save_module_form_as_new(self) -> None:
        """按当前表单内容追加一个新模块；同名时建议副本名，原模块保留。"""

        module = self._collect_module_from_form()
        if module is None:
            return
        if (
            self._selected_module_name is not None
            and module.name.casefold() == self._selected_module_name.casefold()
        ):
            suggested = self.configuration.suggest_module_name(module.name)
            if suggested is None:
                self._set_error(
                    translate_ui_text(f"没有可用的模块副本名字：{module.name}")
                )
                return
            answer = QMessageBox.question(
                self,
                translate_ui_text("另存为新模块"),
                translate_ui_text(
                    f"名字与当前模块 {module.name} 相同。以 {suggested} 为名保存一个副本？"
                ),
            )
            if answer != QMessageBox.Yes:
                return
            module.name = suggested
        allow_separators = self._confirm_direct_shell_syntax()
        if allow_separators is None:
            return
        try:
            self.configuration.create_module(
                module,
                allow_shell_separators=allow_separators,
            )
        except Exception as exc:
            self._set_error(str(exc))
            return
        self._selected_module_name = module.name
        self._set_error("")
        # Just saved: the form shows the stored module, edits included.
        self._refresh_modules(module.name, reload_form=True)

    def _save_module_form(self) -> bool:
        """Save the whole form; False (with the reason shown) when not saved.

        The debug window's "应用并保存模块" saves through here as well and
        closes only on True.
        """

        module = self._collect_module_from_form()
        if module is None:
            return False
        allow_separators = self._confirm_direct_shell_syntax()
        if allow_separators is None:
            return False
        try:
            if self._selected_module_name is None:
                self.configuration.create_module(
                    module,
                    allow_shell_separators=allow_separators,
                )
            else:
                self.configuration.save_module(
                    module,
                    original_name=self._selected_module_name,
                    allow_shell_separators=allow_separators,
                )
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._selected_module_name = module.name
        self._set_error("")
        # Just saved: the form shows the stored module, edits included.
        self._refresh_modules(module.name, reload_form=True)
        return True

    def _delete_selected_module(self) -> None:
        if not self._selected_module_name:
            self._set_error("请先在模块列表中选择要删除的模块")
            return
        name = self._selected_module_name
        answer = QMessageBox.question(
            self,
            translate_ui_text("删除质控模块"),
            translate_ui_text(f"删除模块 {name}？该操作不可撤销。"),
        )
        if answer != QMessageBox.Yes:
            return
        try:
            self.configuration.remove_module(name)
        except Exception as exc:
            self._set_error(str(exc))
            return
        self._selected_module_name = None
        self._set_error("")
        # The module was deleted on confirmation, its unsaved edits with it:
        # the form shows what is left, as before.
        self._refresh_modules(reload_form=True)

    def _confirm_module_file_shell_syntax(self, path: str) -> bool | None:
        """Read one module file and ask about its direct-mode Shell syntax.

        None 取消。读取与确认都在界面线程完成（文件很小），调用方确认之后才
        提交写操作。逐组的划分与 Core 的保存门一致（空白组丢弃、单组按
        code 检查）：多命令组时，弹框里的「命令组 N」与保存门拒绝消息里的
        序号相同。
        """

        payload = self.configuration.read_module_file(path)
        module = QCModule.from_legacy_dict(payload)
        normalize_module_commands(module)
        if module.commands:
            groups = tuple(
                (group.code, group.interper)
                for group in ordered_command_groups(module.commands)
            )
        else:
            groups = ((module.code or "", module.interper),)
        return confirm_command_group_syntax(self, self.language, groups)

    def import_module(self, path: str) -> bool:
        """Import one module file; direct-mode Shell syntax asks first.

        用户取消时停下：项目不变、不报错。
        """

        self._set_error("")
        try:
            allow_separators = self._confirm_module_file_shell_syntax(path)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        if allow_separators is None:
            return False
        try:
            self.configuration.import_module_file(
                path, allow_shell_separators=allow_separators
            )
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._set_error("")
        self._refresh_modules()
        return True

    def export_selected_module(self, path: str) -> bool:
        if not self._selected_module_name:
            return False
        try:
            self.configuration.export_module(self._selected_module_name, path)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._set_error("")
        return True

    def _choose_module_import(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self,
            translate_ui_text("导入质控模块"),
            "",
            translate_ui_text("JSON 文件 (*.json)"),
        )
        if path:
            # 读文件与确认在界面线程完成（文件很小）；确认之后才提交写操作
            self._set_error("")
            try:
                allow_separators = self._confirm_module_file_shell_syntax(path)
            except Exception as exc:
                self.status_label.setText("配置任务失败")
                self._set_error(str(exc))
                return
            if allow_separators is None:
                return
            configuration = self.configuration

            def import_module() -> tuple:
                configuration.import_module_file(
                    path, notify=False, allow_shell_separators=allow_separators
                )
                return configuration.modules()

            self._submit_io("import_module", import_module)

    def _choose_module_export(self) -> None:
        if not self._selected_module_name:
            return
        path, _filter = QFileDialog.getSaveFileName(
            self,
            translate_ui_text("导出质控模块"),
            f"qcmodule_{self._selected_module_name}.json",
            translate_ui_text("JSON 文件 (*.json)"),
        )
        if path:
            configuration = self.configuration
            module_name = self._selected_module_name
            self._submit_io(
                "export_module",
                lambda: configuration.export_module(module_name, path),
            )

    def _save_module_as_template(self) -> None:
        if self.templates is None:
            self._set_error(translate_ui_text("模板服务不可用，无法保存模块模板"))
            return
        module = self._collect_module_from_form()
        if module is None:
            return
        if self._confirm_direct_shell_syntax() is None:
            return
        existing = next(
            (
                record
                for record in self.templates.modules().records
                if record.module.name == module.name
            ),
            None,
        )
        if existing is not None:
            answer = QMessageBox.question(
                self,
                translate_ui_text("覆盖模块模板"),
                translate_ui_text(
                    f"模板库中已存在同名模板 {module.name}。用当前模块内容覆盖它？"
                ),
            )
        else:
            answer = QMessageBox.question(
                self,
                translate_ui_text("保存模块模板"),
                translate_ui_text(f"将当前模块 {module.name} 保存为安装模板？"),
            )
        if answer != QMessageBox.Yes:
            return
        templates = self.templates

        def save_template():
            if existing is not None:
                record = ModuleRecord.create(
                    module,
                    scope="template",
                    display_order=existing.display_order,
                    module_id=existing.module_id,
                )
                return templates.save_module(record)
            snapshot = templates.modules()
            display_order = (
                max(
                    (record.display_order for record in snapshot.records),
                    default=0,
                )
                + 10
            )
            return templates.add_module(module, display_order=display_order)

        self._submit_io("save_module_template", save_template)

    def _submit_io(self, operation: str, function: Callable[[], object]) -> bool:
        if self.io_task_controller.busy:
            self._set_error("另一项配置任务仍在运行")
            return False
        if self.module_filter_write_busy:
            self._set_error("质控名单筛选事务正在完成，请稍候")
            return False
        labels = {
            "refresh": "正在加载配置…",
            "load_project": "正在加载项目…",
            "import_project": "正在导入项目…",
            "import_module": "正在导入质控模块…",
            "export_module": "正在导出质控模块…",
            "save_module_template": "正在保存模块模板…",
            "clone_project": "正在复制项目…",
        }
        if operation not in labels:
            raise ValueError(f"Unsupported background operation: {operation}")
        self._io_revision += 1
        self._pending_io = (self._io_revision, operation)
        self._set_error("")
        self.status_label.setText(labels[operation])
        self.io_task_controller.submit(self._io_revision, function)
        return True

    @Slot(int, object)
    def _handle_io_result(self, revision: int, result: object) -> None:
        if self._pending_io is None or self._pending_io[0] != revision:
            return
        operation = self._pending_io[1]
        try:
            if operation in {"refresh", "load_project", "import_project"}:
                if not isinstance(result, ConfigurationSnapshot):
                    raise TypeError("项目加载任务返回了无效快照")
                if operation != "refresh":
                    self.configuration.publish_project_changed()
                if operation != "refresh":
                    self._selected_module_name = None
                self.refresh(result)
            elif operation == "clone_project":
                snapshot, new_name, open_after = result
                if not isinstance(snapshot, ConfigurationSnapshot):
                    raise TypeError("项目复制任务返回了无效快照")
                self.refresh(snapshot)
                cloned_items = self.project_list.findItems(new_name, Qt.MatchExactly)
                if cloned_items:
                    self.project_list.setCurrentItem(cloned_items[0])
            elif operation == "import_module":
                if not isinstance(result, tuple):
                    raise TypeError("模块导入任务返回了无效模块列表")
                self.configuration.publish_modules_changed()
                self._refresh_modules(self._selected_module_name, modules=result)
            elif operation not in {"export_module", "save_module_template"}:
                raise ValueError(f"Unsupported background operation: {operation}")
        except Exception as exc:
            self._pending_io = None
            self.status_label.setText("配置任务失败")
            self._set_error(str(exc))
            return
        completion = {
            "refresh": "配置已加载",
            "load_project": "项目已加载",
            "import_project": "项目导入完成",
            "import_module": "质控模块导入完成",
            "export_module": "导出完成",
            "save_module_template": "模块模板已保存",
            "clone_project": "项目复制完成",
        }
        self._pending_io = None
        self._set_error("")
        self.status_label.setText(completion[operation])
        if operation == "clone_project" and result[2]:
            # Opening is another background task; start it once this one
            # has released the controller (see _set_io_busy).
            self._open_after_clone = str(result[1])

    @Slot(int, object)
    def _handle_io_error(self, revision: int, error: object) -> None:
        if self._pending_io is None or self._pending_io[0] != revision:
            return
        self._pending_io = None
        self.status_label.setText("配置任务失败")
        self._set_error(str(error).strip() or type(error).__name__)

    @Slot(bool)
    def _set_io_busy(self, busy: bool) -> None:
        pending_open = getattr(self, "_open_after_clone", None)
        if not busy and pending_open:
            self._open_after_clone = None
            QTimer.singleShot(0, lambda name=pending_open: self._open_cloned_project(name))
        enabled = not busy and not self.module_filter_write_busy
        self.project_combo.setEnabled(enabled)
        self.project_list.setEnabled(enabled)
        self.reload_projects_action.setEnabled(enabled)
        self.new_project_action.setEnabled(enabled)
        self.import_project_action.setEnabled(enabled)
        self._update_project_action_state()
        self.tabs.setEnabled(enabled)
        self.subjects_tab.setEnabled(enabled)
        self.constants_tab.setEnabled(enabled)
        self.modules_tab.setEnabled(enabled)

    def close_project_windows(self) -> None:
        """Close the open windows that act on the current project.

        They no longer block the main window, so the project can be switched
        while one is open; applying it afterwards would change the new project.
        """

        for dialog in (
            self.constant_template_dialog,
            self.module_template_dialog,
            self._module_filter_dialog,
            self._module_order_dialog,
        ):
            if dialog is not None and dialog.isVisible():
                dialog.reject()
        self.constant_template_dialog = None
        self.module_template_dialog = None
        self._module_filter_dialog = None
        self._module_order_dialog = None
        for dialog in tuple(self._module_list_preview_dialogs):
            dialog.close()
        self._module_list_preview_dialogs.clear()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._pending_io = None
        self.io_task_controller.cancel()
        self._pending_module_filter = None
        self.module_filter_task_controller.cancel()
        for dialog in tuple(self._module_list_preview_dialogs):
            dialog.close()
        self._module_list_preview_dialogs.clear()
        super().closeEvent(event)

    def _set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))


__all__ = ["QtProjectConfigWorkspace"]
