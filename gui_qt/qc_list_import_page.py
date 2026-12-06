"""Draft-only Qt QC-list import page over Core-owned parsing and persistence."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

import pandas as pd
from pandas.api import types as ptypes
from PySide6.QtCore import QEvent, QSettings, Qt, Signal, Slot
from PySide6.QtGui import QCloseEvent, QIcon
from PySide6.QtWidgets import (
    QDialog,
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableView,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.configuration_service import ConfigurationService
from core.python_table_session import PythonTableRules
from core.subject_import import (
    IDENTITY_COLUMN,
    MATCH_CATEGORIES,
    ImportMatch,
    ImportMatchOptions,
    SubjectImportError,
    match_import,
)
from core.table_transform import TableTransformEngine
from core.table_view_service import TableViewError, TableViewService
from gui_qt.columns_dialog import ColumnsDialog
from gui_qt.delete_columns_dialog import DeleteColumnsDialog
from gui_qt.delete_rows_dialog import DeleteRowsDialog
from gui_qt.derived_column_dialog import DerivedColumnDialog
from gui_qt.filter_condition_row import journal_filter_description
from gui_qt.filter_dialog import FilterDialog
from gui_qt.import_match_dialogs import ImportChangesDialog, ImportColumnsDialog
from gui_qt.i18n import get_or_create_language_controller, protect_user_text, translate_ui_text
from gui_qt.python_column_page import PythonTabConfig, python_change_summary
from gui_qt.rename_column_dialog import RenameColumnDialog
from gui_qt.sort_dialog import SortDialog
from gui_qt.table_model import QtTableModel, content_column_width
from gui_qt.table_clipboard import (
    create_copy_menu, install_table_copy_shortcut, prepare_cell_context_selection,
)
from gui_qt.task_runner import RevisionedTaskController
from gui_qt.empty_state import EmptyStateOverlay
from gui_qt.icons import glyph_icon
from gui_qt.theme import (
    configure_data_grid,
    repolish,
    segmented_control,
    set_button_role,
    set_label_tone,
    set_tool_button,
    size_window_to_screen,
    tool_icon,
)
from models.derived_formula import DerivedColumnFormula
from models.folder_match import FolderMatchRequest
from models.table_view_state import (
    ColumnViewState,
    FilterExpression,
    RowWindow,
    SortRule,
    TableViewResult,
    TableViewState,
)


def _blank_row_like(frame: pd.DataFrame) -> pd.DataFrame:
    """One empty row for ``frame``: columns that can hold a missing value keep
    their type, the rest become text-like (object) as before."""

    data = {}
    for column in frame.columns:
        dtype = frame[column].dtype
        if ptypes.is_extension_array_dtype(dtype) or dtype.kind in "fmM":
            data[column] = pd.Series([None], dtype=dtype)
        else:
            data[column] = pd.Series([pd.NA], dtype="object")
    return pd.DataFrame(data, columns=frame.columns)


@dataclass(frozen=True)
class _PreparedImportPreview:
    """Worker-built draft/view pair; no Qt object crosses the thread boundary."""

    draft: pd.DataFrame | None
    service: TableViewService
    draft_positions: tuple[int, ...]


def _display_value(value: object) -> str:
    if value is None:
        return translate_ui_text("（空）")
    try:
        if pd.isna(value):
            return translate_ui_text("（空）")
    except (TypeError, ValueError):
        pass
    text = str(value)
    return text if len(text) <= 60 else text[:59] + "…"


class QtQcListImportPage(QWidget):
    """Own one non-authoritative import draft and one explicit apply action."""

    deriveBusyChanged = Signal(bool)
    PAGE_SIZE = 500
    PREVIEW_MIN_HEIGHT = 240

    def __init__(
        self,
        configuration: ConfigurationService,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(configuration, ConfigurationService):
            raise TypeError("QtQcListImportPage requires ConfigurationService")
        self.configuration = configuration
        self._draft = pd.DataFrame()
        self._current = pd.DataFrame(columns=["easyqcid"])
        self._source_mode = "file"
        self._revision = 0
        self._pending: tuple[int, str] | None = None
        self._preview_service: TableViewService | None = None
        self._preview_state: TableViewState | None = None
        self._preview_result: TableViewResult | None = None
        self._preview_draft_positions: tuple[int, ...] = ()
        self._derive_busy = False
        self._task_busy = False
        self._derive_enabled = self.configuration.current_project is not None
        self._draft_revision = 0
        self._derived_draft_result: tuple[int, str, pd.DataFrame, str] | None = None
        # Work journal: the draft's source and the staging steps applied to it,
        # written into one journal entry when the draft is merged into the list.
        self._draft_source: tuple[str, str] = ("", "")
        self._pending_source: tuple[str, str] = ("", "")
        self._journal_steps: list[str] = []
        self.filter_dialog: FilterDialog | None = None
        self.sort_dialog: SortDialog | None = None
        self.columns_dialog: ColumnsDialog | None = None
        self.derived_column_dialog: DerivedColumnDialog | None = None
        self.delete_rows_dialog: DeleteRowsDialog | None = None
        self.delete_columns_dialog: DeleteColumnsDialog | None = None
        self.rename_column_dialog: RenameColumnDialog | None = None
        self._pending_rename: tuple[int, str, str, RenameColumnDialog] | None = None
        self.write_columns_dialog: ImportColumnsDialog | None = None
        self.changes_dialog: ImportChangesDialog | None = None
        # Matching: the last computed match, the draft columns not written,
        # and the match category the preview is narrowed to (None: all rows).
        self._match: ImportMatch | None = None
        self._excluded_columns: set[str] = set()
        self._match_category: str | None = None

        self.task_controller = RevisionedTaskController(self)
        self.task_controller.resultReady.connect(self._handle_result)
        self.task_controller.errorRaised.connect(self._handle_error)
        self.task_controller.busyChanged.connect(self._set_busy)
        self.setObjectName("qtQcListImportPage")
        self.setAccessibleName("质控名单导入")
        self._preview_column_widths: dict[str, int] = {}
        self._sizing_preview = False
        self._action_icons_shown = True
        self._build_ui()
        self._render_empty_preview()
        self.preview_empty_state = EmptyStateOverlay(
            self.preview_table,
            glyph="import",
            title_key="import.empty_title",
            hint_key="import.empty_hint",
            language=get_or_create_language_controller(),
            should_show=lambda: self._draft.empty,
        )
        self.preview_table.horizontalHeader().sectionResized.connect(
            self._remember_preview_width
        )
        self._set_source_mode("file")
        self._update_draft_summary()
        self._update_actions()
        # Match tags and the summary line are formatted in the current
        # language, so they are rebuilt when it changes.
        get_or_create_language_controller().languageChanged.connect(self._language_changed)

    @Slot(str)
    def _language_changed(self, _language: str) -> None:
        self._action_icons_shown = None
        self._sync_action_icons()
        self._update_stats()
        self._update_draft_summary()
        self._update_preview_count()

    @property
    def draft(self) -> pd.DataFrame:
        return self._draft.copy(deep=True)

    @property
    def current_row_count(self) -> int:
        return len(self._current)

    @property
    def error_text(self) -> str:
        return self.error_label.text()

    @property
    def derive_busy(self) -> bool:
        return self._derive_busy

    @property
    def journal_steps(self) -> tuple[str, ...]:
        """Staging steps applied to the current draft, in order."""

        return tuple(self._journal_steps)

    @property
    def draft_source(self) -> tuple[str, str]:
        """(short name, full description) of where the current draft came from."""

        return self._draft_source

    def _record_step(self, key: str, **values: object) -> None:
        try:
            text = get_or_create_language_controller().tr(key, **values)
        except (KeyError, RuntimeError):
            return
        self._journal_steps.append(text)
        self._update_draft_summary()

    def _describe_source(self, mode: str) -> tuple[str, str]:
        if mode == "text":
            try:
                label = get_or_create_language_controller().tr("journal.source.text")
            except RuntimeError:
                label = "粘贴的文本"
            return (label, "")
        path = self.source_path_edit.text().strip()
        name = Path(path).name or path
        return (name, path)

    @property
    def preview_columns(self) -> ColumnViewState:
        if self._preview_state is None:
            return ColumnViewState(order=())
        return self._preview_state.columns

    def _build_ui(self) -> None:
        page_layout = QVBoxLayout(self)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(10)
        page_layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        # Where the draft comes from.
        self.source_panel = QFrame(self)
        self.source_panel.setObjectName("qcListImportSourcePanel")
        self.source_panel.setProperty("surface", "true")
        layout = QVBoxLayout(self.source_panel)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(10)
        page_layout.addWidget(self.source_panel)

        source_mode_row = QHBoxLayout()
        source_mode_row.setSpacing(12)
        self.source_title_label = QLabel("导入来源", self)
        self.source_title_label.setProperty("role", "cardTitle")
        source_mode_row.addWidget(self.source_title_label)
        self.source_mode_group = QButtonGroup(self)
        self.source_mode_group.setExclusive(True)
        self.folder_mode_button = QPushButton("文件夹", self)
        self.file_mode_button = QPushButton("文件", self)
        self.text_mode_button = QPushButton("直接输入", self)
        for mode, button in (
            ("folder", self.folder_mode_button),
            ("file", self.file_mode_button),
            ("text", self.text_mode_button),
        ):
            button.setCheckable(True)
            self.source_mode_group.addButton(button)
            button.clicked.connect(
                lambda _checked=False, selected=mode: self._set_source_mode(selected)
            )
        self.source_mode_track = segmented_control(
            self,
            (self.folder_mode_button, self.file_mode_button, self.text_mode_button),
            object_name="qcListImportSourceMode",
        )
        self.source_mode_track.setAccessibleName("导入方式")
        source_mode_row.addWidget(self.source_mode_track)
        source_mode_row.addStretch(1)
        layout.addLayout(source_mode_row)

        self.source_stack = QStackedWidget(self)
        self.source_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        path_page = QWidget(self.source_stack)
        path_layout = QHBoxLayout(path_page)
        path_layout.setContentsMargins(0, 0, 0, 0)
        self.source_path_edit = QLineEdit(path_page)
        self.source_path_edit.setObjectName("qcListImportSourcePath")
        self.source_path_edit.setAccessibleName("导入来源路径")
        self.source_path_edit.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.source_path_edit.textChanged.connect(self.source_path_edit.setToolTip)
        self.browse_button = QPushButton("浏览…", path_page)
        self.browse_button.clicked.connect(self._browse_source)
        path_layout.addWidget(self.source_path_edit, 1)
        path_layout.addWidget(self.browse_button)
        self.source_stack.addWidget(path_page)

        text_page = QWidget(self.source_stack)
        text_layout = QVBoxLayout(text_page)
        text_layout.setContentsMargins(0, 0, 0, 0)
        self.direct_text_edit = QTextEdit(text_page)
        self.direct_text_edit.setObjectName("qcListDirectText")
        self.direct_text_edit.setAccessibleName("直接输入名单")
        self.direct_text_edit.setPlaceholderText("用空格、逗号或换行分隔")
        self.direct_text_edit.setMaximumHeight(110)
        text_layout.addWidget(self.direct_text_edit)
        self.source_stack.addWidget(text_page)
        layout.addWidget(self.source_stack)

        self.folder_options_widget = QWidget(self)
        folder_options_layout = QVBoxLayout(self.folder_options_widget)
        folder_options_layout.setContentsMargins(0, 0, 0, 0)
        folder_options_layout.setSpacing(8)
        folder_mode_row = QHBoxLayout()
        folder_mode_row.addWidget(QLabel("文件夹读取", self.folder_options_widget))
        self.folder_read_mode_group = QButtonGroup(self.folder_options_widget)
        self.folder_read_mode_group.setExclusive(True)
        self.folder_default_button = QPushButton(
            "直接下一级文件夹",
            self.folder_options_widget,
        )
        self.folder_match_button = QPushButton(
            "模式匹配",
            self.folder_options_widget,
        )
        for button in (self.folder_default_button, self.folder_match_button):
            button.setCheckable(True)
            self.folder_read_mode_group.addButton(button)
        folder_mode_row.addWidget(
            segmented_control(
                self.folder_options_widget,
                (self.folder_default_button, self.folder_match_button),
            )
        )
        self.folder_default_button.setChecked(True)
        folder_mode_row.addStretch(1)
        folder_options_layout.addLayout(folder_mode_row)

        self.folder_match_panel = QFrame(self.folder_options_widget)
        self.folder_match_panel.setObjectName("folderMatchPanel")
        self.folder_match_panel.setProperty("surface", "subtle")
        folder_match_form = QFormLayout(self.folder_match_panel)
        folder_match_form.setContentsMargins(8, 8, 8, 8)
        folder_match_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        self.folder_target_combo = QComboBox(self.folder_match_panel)
        self.folder_target_combo.addItem("文件夹", "directory")
        self.folder_target_combo.addItem("文件", "file")
        self.folder_target_combo.addItem("文件夹和文件", "both")
        folder_match_form.addRow("目标类型", self.folder_target_combo)

        self.folder_match_kind_combo = QComboBox(self.folder_match_panel)
        self.folder_match_kind_combo.addItem("开头是", "starts_with")
        self.folder_match_kind_combo.addItem("结尾是", "ends_with")
        self.folder_match_kind_combo.addItem("包含", "contains")
        self.folder_match_kind_combo.addItem("通配符", "wildcard")
        self.folder_match_kind_combo.addItem("正则", "regex")
        folder_match_form.addRow("匹配方式", self.folder_match_kind_combo)

        self.folder_pattern_edit = QLineEdit(self.folder_match_panel)
        self.folder_pattern_edit.setPlaceholderText("输入名称匹配模式")
        folder_match_form.addRow("匹配模式", self.folder_pattern_edit)

        self.folder_scope_combo = QComboBox(self.folder_match_panel)
        self.folder_scope_combo.addItem("直接下一级", "direct")
        self.folder_scope_combo.addItem("指定层级", "exact")
        self.folder_scope_combo.addItem("所有层级", "all")
        folder_match_form.addRow("查找范围", self.folder_scope_combo)

        self.folder_exact_depth_spin = QSpinBox(self.folder_match_panel)
        self.folder_exact_depth_spin.setRange(1, 100)
        self.folder_exact_depth_spin.setValue(1)
        folder_match_form.addRow("层级", self.folder_exact_depth_spin)

        parent_output = QWidget(self.folder_match_panel)
        parent_output_layout = QHBoxLayout(parent_output)
        parent_output_layout.setContentsMargins(0, 0, 0, 0)
        self.include_parent_column_checkbox = QCheckBox(
            "输出相对父路径",
            parent_output,
        )
        self.include_parent_column_checkbox.setChecked(True)
        self.parent_column_name_edit = QLineEdit(parent_output)
        self.parent_column_name_edit.setPlaceholderText("相对父路径字段名")
        self.parent_column_name_edit.setText("relative_parent")
        parent_output_layout.addWidget(self.include_parent_column_checkbox)
        parent_output_layout.addWidget(self.parent_column_name_edit, 1)
        folder_match_form.addRow("父路径", parent_output)
        folder_options_layout.addWidget(self.folder_match_panel)
        layout.addWidget(self.folder_options_widget)

        self.folder_default_button.toggled.connect(
            self._sync_folder_match_controls
        )
        self.folder_match_button.toggled.connect(
            self._sync_folder_match_controls
        )
        self.folder_scope_combo.currentIndexChanged.connect(
            self._sync_folder_match_controls
        )
        self.include_parent_column_checkbox.toggled.connect(
            self._sync_folder_match_controls
        )

        single_column_row = QHBoxLayout()
        single_column_row.addWidget(QLabel("单列字段名", self))
        self.single_column_name = QLineEdit(self)
        self.single_column_name.setObjectName("singleColumnName")
        self.single_column_name.setAccessibleName("单列字段名")
        self.single_column_name.setPlaceholderText("例如 easyqcid 或 scanner_model")
        self.single_column_name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.single_column_name.setMaximumWidth(300)
        single_column_row.addWidget(self.single_column_name, 1)
        single_column_hint = QLabel("仅在导入单列数据时使用", self)
        single_column_hint.setObjectName("singleColumnHint")
        single_column_hint.setProperty("role", "meta")
        single_column_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        single_column_row.addWidget(single_column_hint, 1)
        self.read_preview_button = QPushButton("读取并预览", self)
        self.read_preview_button.setObjectName("primaryAction")
        set_button_role(self.read_preview_button, "primary")
        self.read_preview_button.setIcon(glyph_icon("import", "#FFFFFF", size=16))
        self.read_preview_button.clicked.connect(self.read_preview)
        single_column_row.addWidget(self.read_preview_button)
        layout.addLayout(single_column_row)

        # The page holds settings only: source, a short account of the draft,
        # write settings and the commit dock. Looking at and tidying the rows
        # happens in the draft window, which can be maximized.
        self.draft_card = QFrame(self)
        self.draft_card.setObjectName("qcListImportDraftCard")
        self.draft_card.setProperty("surface", "true")
        draft_layout = QVBoxLayout(self.draft_card)
        draft_layout.setContentsMargins(16, 12, 16, 14)
        draft_layout.setSpacing(6)
        draft_header = QHBoxLayout()
        draft_header.setSpacing(12)
        self.draft_title_label = QLabel("导入草稿", self.draft_card)
        self.draft_title_label.setProperty("role", "cardTitle")
        draft_header.addWidget(self.draft_title_label)
        self.draft_summary_label = QLabel("", self.draft_card)
        self.draft_summary_label.setObjectName("qcListImportDraftSummary")
        self.draft_summary_label.setProperty("role", "secondary")
        self.draft_summary_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.draft_summary_label.setMinimumWidth(1)
        protect_user_text(self.draft_summary_label, "text")
        draft_header.addWidget(self.draft_summary_label, 1)
        self.open_window_button = QPushButton("预览与整理…", self.draft_card)
        self.open_window_button.setObjectName("qcListImportOpenWindow")
        self.open_window_button.setToolTip(
            "在独立窗口中查看全部行，并筛选、排序、新增列或删除行；只改导入草稿"
        )
        set_button_role(self.open_window_button, "secondary")
        self.open_window_button.setIcon(tool_icon("table"))
        self.open_window_button.clicked.connect(
            lambda _checked=False: self.open_preview_window()
        )
        draft_header.addWidget(self.open_window_button)
        draft_layout.addLayout(draft_header)
        self.draft_steps_label = QLabel("", self.draft_card)
        self.draft_steps_label.setObjectName("qcListImportDraftSteps")
        self.draft_steps_label.setProperty("role", "meta")
        self.draft_steps_label.setWordWrap(True)
        draft_layout.addWidget(self.draft_steps_label)
        page_layout.addWidget(self.draft_card)

        self.preview_window = QDialog(self)
        self.preview_window.setObjectName("qcListImportDraftWindow")
        self.preview_window.setModal(False)
        self.preview_window.setWindowTitle("导入草稿")
        self.preview_window.setAccessibleName("导入草稿：查看与整理")
        self.preview_window.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.preview_window.setWindowFlag(Qt.WindowType.WindowMinimizeButtonHint, True)
        self.preview_window.installEventFilter(self)
        layout = QVBoxLayout(self.preview_window)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        preview_header = QHBoxLayout()
        preview_header.setContentsMargins(2, 0, 0, 0)
        preview_header.setSpacing(10)
        self.preview_title_label = QLabel("导入预览", self)
        self.preview_title_label.setProperty("role", "cardTitle")
        preview_header.addWidget(self.preview_title_label)
        self.preview_count_label = QLabel("", self)
        self.preview_count_label.setObjectName("qcListImportPreviewCount")
        self.preview_count_label.setProperty("role", "meta")
        preview_header.addWidget(self.preview_count_label)
        preview_header.addStretch(1)
        self.preview_search = QLineEdit(self)
        self.preview_search.setObjectName("qcListPreviewSearch")
        self.preview_search.setAccessibleName("搜索导入预览")
        self.preview_search.setPlaceholderText("搜索预览")
        self.preview_search.setClearButtonEnabled(True)
        # A fixed, modest width: with an "ignored" width the stretch beside it
        # used to squeeze the search box to nothing.
        self.preview_search.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.preview_search.setMinimumWidth(120)
        self.preview_search.setMaximumWidth(240)
        self.preview_search.addAction(
            tool_icon("search"), QLineEdit.ActionPosition.LeadingPosition
        )
        self.preview_search.returnPressed.connect(self.run_preview_search)
        preview_header.addWidget(self.preview_search)
        layout.addLayout(preview_header)

        preview_actions = QHBoxLayout()
        preview_actions.setContentsMargins(0, 0, 0, 0)
        preview_actions.setSpacing(2)
        self.preview_actions_layout = preview_actions
        self.filter_button = QPushButton("筛选", self)
        self.sort_button = QPushButton("排序", self)
        self.columns_button = QPushButton("列显示", self)
        self.derive_button = QPushButton("新增列", self)
        self.rename_column_button = QPushButton("重命名列", self)
        self.rename_column_button.clicked.connect(self.open_rename_column_dialog)
        self.delete_rows_button = QPushButton("删除行", self)
        self.add_row_button = QPushButton("增加空行", self)
        self.add_row_button.clicked.connect(self._insert_blank_row_after_current)
        self.delete_rows_button.setAccessibleName("按条件删除导入草稿行")
        self.delete_rows_button.setToolTip(
            "使用筛选条件删除当前导入草稿行；评分记录不会被删除"
        )
        self.delete_column_button = QPushButton("删除列", self)
        self.delete_column_button.setAccessibleName("选择删除导入草稿列")
        self.delete_column_button.setToolTip(
            "从列清单选择一个或多个导入草稿列；评分记录不会被删除"
        )
        self.derive_button.setAccessibleName("为导入草稿新增列")
        self.derive_button.setToolTip(
            "使用导入草稿中的已有列或固定值生成普通新列"
        )
        self.filter_button.clicked.connect(self.open_filter_dialog)
        self.sort_button.clicked.connect(self.open_sort_dialog)
        self.columns_button.clicked.connect(self.open_columns_dialog)
        self.derive_button.clicked.connect(self.open_derived_column_dialog)
        self.delete_rows_button.clicked.connect(self.open_delete_rows_dialog)
        self.delete_column_button.clicked.connect(self.open_delete_columns_dialog)
        # Three groups — view, columns, rows — left-aligned at their natural
        # width; they shrink together only when the page gets narrow.
        self._preview_action_glyphs = {
            self.filter_button: "funnel",
            self.sort_button: "sort",
            self.columns_button: "columns",
            self.derive_button: "column-plus",
            self.rename_column_button: "pencil",
            self.delete_column_button: "trash",
            self.delete_rows_button: "trash",
            self.add_row_button: "row-plus",
        }
        groups = (
            (self.filter_button, self.sort_button, self.columns_button),
            (self.derive_button, self.rename_column_button, self.delete_column_button),
            (self.delete_rows_button, self.add_row_button),
        )
        for group_index, group in enumerate(groups):
            if group_index:
                divider = QFrame(self)
                divider.setProperty("role", "toolDivider")
                preview_actions.addSpacing(6)
                preview_actions.addWidget(divider, 0, Qt.AlignVCenter)
                preview_actions.addSpacing(6)
            for button in group:
                set_tool_button(button, self._preview_action_glyphs[button])
                # Natural width when there is room; an explicit 1 px minimum
                # lets the row shrink in a narrow window instead of clipping.
                button.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
                button.setMinimumWidth(1)
                preview_actions.addWidget(button)
        preview_actions.addStretch(1)
        layout.addLayout(preview_actions)

        self.preview_table = QTableView(self)
        self.preview_table.setObjectName("qcListImportPreview")
        self.preview_table.setAccessibleName("只读导入预览")
        self.preview_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview_table.setSelectionBehavior(QAbstractItemView.SelectItems)
        self.preview_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._copy_shortcut = install_table_copy_shortcut(self.preview_table, (self.preview_table,))
        self.active_preview_context_menu: QMenu | None = None
        self.preview_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.preview_table.setAlternatingRowColors(True)
        configure_data_grid(self.preview_table)
        self.preview_table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.preview_table.horizontalHeader().setStretchLastSection(True)
        self.preview_table.customContextMenuRequested.connect(
            self._show_preview_context_menu
        )
        self.preview_table.setMinimumHeight(self.PREVIEW_MIN_HEIGHT)
        layout.addWidget(self.preview_table, 1)
        self.preview_window_hint = QLabel(
            "这里的整理只改导入草稿；写入在「质控名单导入」页面完成。",
            self.preview_window,
        )
        self.preview_window_hint.setObjectName("qcListImportDraftWindowHint")
        self.preview_window_hint.setProperty("role", "meta")
        layout.addWidget(self.preview_window_hint)
        layout = page_layout

        # Writing: the settings card (always shown) above a commit dock.
        # The dock stays light while there is nothing to write and turns navy
        # once a draft waits, so the one irreversible step is easy to find.
        apply_panel = QFrame(self)
        apply_panel.setObjectName("qcListImportApplyPanel")
        self.apply_panel = apply_panel
        apply_panel_layout = QVBoxLayout(apply_panel)
        apply_panel_layout.setContentsMargins(0, 0, 0, 0)
        apply_panel_layout.setSpacing(8)

        self.write_details = QFrame(apply_panel)
        self.write_details.setObjectName("qcListImportWriteDetails")
        self.write_details.setProperty("surface", "true")
        details_layout = QVBoxLayout(self.write_details)
        details_layout.setContentsMargins(16, 12, 16, 12)
        details_layout.setSpacing(10)
        page_layout.addWidget(self.write_details)

        self.dock = QFrame(apply_panel)
        self.dock.setObjectName("qcListImportDock")
        self.dock.setProperty("state", "idle")
        apply_panel_layout.addWidget(self.dock)
        apply_header_row = QHBoxLayout(self.dock)
        apply_header_row.setContentsMargins(16, 8, 10, 8)
        apply_header_row.setSpacing(8)
        # Left: what will be written (title over one summary line), so the
        # summary keeps the full width; right: the three decisions.
        dock_text = QVBoxLayout()
        dock_text.setContentsMargins(0, 0, 0, 0)
        dock_text.setSpacing(1)
        apply_header_row.addLayout(dock_text, 1)
        self.dock_title_label = QLabel("写入：质控总名单", self.dock)
        self.dock_title_label.setObjectName("qcListImportDockTitle")
        dock_text.addWidget(self.dock_title_label)
        dock_summary = QHBoxLayout()
        dock_summary.setContentsMargins(0, 0, 0, 0)
        dock_summary.setSpacing(0)
        dock_text.addLayout(dock_summary)
        self.stats_label = QLabel("尚未读取导入数据", self.dock)
        self.stats_label.setObjectName("qcListImportStats")
        self.stats_label.setProperty("role", "secondary")
        self.stats_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.stats_label.setMinimumWidth(1)
        dock_summary.addWidget(self.stats_label)
        self.match_summary_label = QLabel("", self.dock)
        self.match_summary_label.setObjectName("qcListImportMatchSummary")
        self.match_summary_label.setProperty("role", "secondary")
        self.match_summary_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.match_summary_label.setMinimumWidth(1)
        dock_summary.addSpacing(14)
        dock_summary.addWidget(self.match_summary_label)
        dock_summary.addStretch(1)
        self.clear_button = QPushButton("清空导入数据", self.dock)
        set_button_role(self.clear_button, "secondary")
        self.apply_button = QPushButton("写入质控总名单", self.dock)
        self.apply_button.setObjectName("primaryAction")
        self.apply_button.setToolTip(
            "写入前会校验 easyqcid、重复行和字段冲突；失败不会修改原名单。"
        )
        set_button_role(self.apply_button, "primary")
        self.clear_button.clicked.connect(self.clear_draft)
        self.apply_button.clicked.connect(self.apply_draft)
        apply_header_row.addWidget(self.clear_button)
        apply_header_row.addWidget(self.apply_button)
        apply_layout = details_layout
        self.write_details_title = QLabel("写入设置", self.write_details)
        self.write_details_title.setProperty("role", "cardTitle")
        apply_layout.addWidget(self.write_details_title)

        apply_mode_row = QHBoxLayout()
        self.write_mode_label = QLabel("写入方式", apply_panel)
        self.write_mode_combo = QComboBox(apply_panel)
        self.write_mode_label.setBuddy(self.write_mode_combo)
        self.write_mode_combo.setAccessibleName("质控名单写入方式")
        self.write_mode_combo.addItem("按 easyqcid 合并列", "merge_columns")
        self.write_mode_combo.addItem("追加行", "append")
        self.write_mode_combo.addItem("替换现有名单", "replace")
        apply_mode_row.addWidget(self.write_mode_label)
        apply_mode_row.addWidget(self.write_mode_combo)
        self.conflict_policy_label = QLabel("冲突处理", apply_panel)
        self.conflict_policy_combo = QComboBox(apply_panel)
        self.conflict_policy_label.setBuddy(self.conflict_policy_combo)
        self.conflict_policy_combo.setAccessibleName("质控名单冲突处理")
        apply_mode_row.addWidget(self.conflict_policy_label)
        apply_mode_row.addWidget(self.conflict_policy_combo)
        self.unmatched_label = QLabel("没匹配上的行", apply_panel)
        self.unmatched_combo = QComboBox(apply_panel)
        self.unmatched_label.setBuddy(self.unmatched_combo)
        self.unmatched_combo.setAccessibleName("没匹配上的行")
        self.unmatched_combo.addItem("作为新条目加入", "add")
        self.unmatched_combo.addItem("忽略", "ignore")
        apply_mode_row.addStretch(1)
        apply_layout.addLayout(apply_mode_row)
        # Only shown when merging columns; a row of its own keeps the panel
        # narrow enough for small windows.
        unmatched_row = QHBoxLayout()
        unmatched_row.addWidget(self.unmatched_label)
        unmatched_row.addWidget(self.unmatched_combo)
        unmatched_row.addStretch(1)
        apply_layout.addLayout(unmatched_row)

        match_row = QHBoxLayout()
        self.key_column_label = QLabel("匹配列", apply_panel)
        self.key_column_combo = QComboBox(apply_panel)
        self.key_column_combo.setObjectName("qcListImportKeyColumn")
        self.key_column_combo.setAccessibleName("对应 easyqcid 的匹配列")
        self.key_column_combo.setToolTip(
            "导入表中的哪一列对应质控总名单的 easyqcid；写入时这一列的值作为 easyqcid。"
        )
        self.key_column_combo.setPlaceholderText("选择对应 easyqcid 的列")
        self.key_column_combo.setMinimumContentsLength(10)
        self.key_column_label.setBuddy(self.key_column_combo)
        protect_user_text(self.key_column_combo, "items")
        self.trim_checkbox = QCheckBox("忽略首尾空格", apply_panel)
        self.trim_checkbox.setChecked(True)
        self.case_checkbox = QCheckBox("忽略大小写", apply_panel)
        self.case_checkbox.setChecked(True)
        self.case_checkbox.setToolTip(
            "大小写不同的编号也算同一条；匹配上的行沿用质控总名单里原来的写法。"
        )
        self.write_columns_button = QPushButton("", apply_panel)
        self.write_columns_button.setObjectName("qcListImportWriteColumns")
        self.write_columns_button.setToolTip("选择要写入质控总名单的列")
        match_row.addWidget(self.key_column_label)
        match_row.addWidget(self.key_column_combo)
        match_row.addWidget(self.trim_checkbox)
        match_row.addWidget(self.case_checkbox)
        match_row.addStretch(1)
        match_row.addWidget(self.write_columns_button)
        apply_layout.addLayout(match_row)

        tags_row = QHBoxLayout()
        tags_row.setSpacing(6)
        self.match_buttons: dict[str, QPushButton] = {}
        for category in MATCH_CATEGORIES:
            button = QPushButton("", apply_panel)
            button.setObjectName(f"qcListImportMatch_{category}")
            button.setProperty("matchTag", "true")
            button.setCheckable(True)
            button.setToolTip("只在预览中显示这些行；再点一次显示全部")
            button.clicked.connect(
                lambda _checked=False, current=category: self.show_match_rows(current)
            )
            self.match_buttons[category] = button
            tags_row.addWidget(button)
        self.only_in_list_label = QLabel("", apply_panel)
        self.only_in_list_label.setObjectName("qcListImportOnlyInList")
        self.only_in_list_label.setProperty("role", "pill")
        tags_row.addWidget(self.only_in_list_label, 0, Qt.AlignVCenter)
        tags_row.addStretch(1)
        self.changes_button = QPushButton("查看会改动的值…", apply_panel)
        self.changes_button.setObjectName("qcListImportChanges")
        set_button_role(self.changes_button, "quiet")
        self.changes_button.clicked.connect(lambda _checked=False: self.open_changes_dialog())
        tags_row.addWidget(self.changes_button)
        apply_layout.addLayout(tags_row)
        self.key_column_combo.currentIndexChanged.connect(self._match_options_changed)
        self.trim_checkbox.toggled.connect(self._match_options_changed)
        self.case_checkbox.toggled.connect(self._match_options_changed)
        self.unmatched_combo.currentIndexChanged.connect(self._update_stats)
        self.write_columns_button.clicked.connect(
            lambda _checked=False: self.open_write_columns_dialog()
        )
        self.write_mode_combo.currentIndexChanged.connect(
            self._sync_import_policy_controls
        )
        self.conflict_policy_combo.currentIndexChanged.connect(self._update_stats)
        # The commit dock sits at the bottom of the page.
        layout.addStretch(1)
        layout.addWidget(apply_panel)

        self.status_label = QLabel("", self)
        self.status_label.setObjectName("qcListImportStatus")
        self.status_label.setProperty("role", "meta")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.context_error_label = QLabel("", self)
        self.context_error_label.setObjectName("qcListImportContextError")
        self.context_error_label.setAccessibleName("项目加载错误")
        self.context_error_label.setProperty("role", "error")
        self.context_error_label.setWordWrap(True)
        self.context_error_label.hide()
        layout.addWidget(self.context_error_label)
        self.error_label = QLabel("", self)
        self.error_label.setObjectName("qcListImportError")
        self.error_label.setProperty("role", "error")
        self.error_label.setAccessibleName("质控名单导入错误")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self._sync_import_policy_controls()
        self._sync_folder_match_controls()

    def _set_source_mode(self, mode: str) -> None:
        if mode not in {"folder", "file", "text"}:
            raise ValueError(f"Unsupported list-import source mode: {mode}")
        self._source_mode = mode
        button = {
            "folder": self.folder_mode_button,
            "file": self.file_mode_button,
            "text": self.text_mode_button,
        }[mode]
        button.setChecked(True)
        self.source_stack.setCurrentIndex(1 if mode == "text" else 0)
        self.source_stack.setMaximumHeight(
            max(1, self.source_stack.currentWidget().sizeHint().height())
        )
        self.folder_options_widget.setVisible(mode == "folder")
        self._sync_folder_match_controls()
        if mode == "folder":
            self.source_path_edit.setPlaceholderText("选择包含名单目录的文件夹")
        elif mode == "file":
            self.source_path_edit.setPlaceholderText("选择 CSV、TSV、Excel、TXT 或 LIST 文件")

    def _browse_source(self) -> None:
        if self._source_mode == "folder":
            selected = QFileDialog.getExistingDirectory(
                self,
                translate_ui_text("选择导入文件夹"),
            )
        else:
            selected, _selected_filter = QFileDialog.getOpenFileName(
                self,
                translate_ui_text("选择导入文件"),
                "",
                ";;".join((
                    translate_ui_text("所有文件 (*)"),
                    translate_ui_text("名单文件 (*.csv *.tsv *.xlsx *.xls *.txt *.list)"),
                )),
            )
        if selected:
            self.source_path_edit.setText(selected)

    def read_preview(self) -> bool:
        self._preview_column_widths = {}
        mode = self._source_mode
        column_name = self.single_column_name.text()
        self._pending_source = self._describe_source(mode)
        if mode == "folder":
            path = self.source_path_edit.text()
            if self.folder_match_button.isChecked():
                request_values = {
                    "target_kind": str(self.folder_target_combo.currentData()),
                    "match_kind": str(
                        self.folder_match_kind_combo.currentData()
                    ),
                    "pattern": self.folder_pattern_edit.text(),
                    "scope": str(self.folder_scope_combo.currentData()),
                    "exact_depth": self.folder_exact_depth_spin.value(),
                    "item_column": column_name,
                    "parent_column": (
                        self.parent_column_name_edit.text()
                        if self.include_parent_column_checkbox.isChecked()
                        else None
                    ),
                }

                def reader() -> _PreparedImportPreview:
                    request = FolderMatchRequest(**request_values)
                    return self._prepare_import_preview(
                        self.configuration.draft_from_folder_matches(
                            path,
                            request,
                        ),
                        keep_draft=True,
                    )

            else:
                reader = lambda: self._prepare_import_preview(
                    self.configuration.draft_from_folder(path, column_name),
                    keep_draft=True,
                )
        elif mode == "file":
            path = self.source_path_edit.text()
            reader = lambda: self._prepare_import_preview(
                self.configuration.draft_from_file(path, column_name or None),
                keep_draft=True,
            )
        else:
            text = self.direct_text_edit.toPlainText()
            reader = lambda: self._prepare_import_preview(
                self.configuration.draft_from_text(text, column_name),
                keep_draft=True,
            )
        return self._submit("read", reader)

    def _sync_folder_match_controls(self) -> None:
        match_mode = (
            self._source_mode == "folder"
            and self.folder_match_button.isChecked()
        )
        self.folder_match_panel.setVisible(match_mode)
        self.folder_exact_depth_spin.setEnabled(
            match_mode and self.folder_scope_combo.currentData() == "exact"
        )
        self.parent_column_name_edit.setEnabled(
            match_mode and self.include_parent_column_checkbox.isChecked()
        )

    def apply_draft(self) -> bool:
        if self._draft.empty:
            self._set_error("请先读取导入数据")
            return False
        draft = self._draft.copy(deep=True)
        mode, conflict_policy = self.current_import_policy()
        options = self.match_options()
        if options is None:
            self._set_error("请先选择匹配列：导入表中哪一列对应 easyqcid")
            return False
        source, source_detail = self._draft_source
        steps = tuple(self._journal_steps)
        changes = None
        if self._updates_existing_values():
            try:
                changes = self.configuration.preview_subject_import_changes(
                    draft, mode=mode, conflict_policy=conflict_policy, options=options
                )
            except Exception as exc:  # validation errors are shown, nothing is written
                self._set_error(str(exc))
                return False
        response = QMessageBox.question(
            self,
            translate_ui_text("确认写入质控总名单"),
            self._import_confirmation_text(mode, conflict_policy, changes=changes),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if response != QMessageBox.Yes:
            return False

        def apply() -> pd.DataFrame:
            self.configuration.import_subjects(
                draft,
                mode=mode,
                conflict_policy=conflict_policy,
                notify=False,
                journal_source=source,
                journal_source_detail=source_detail,
                journal_steps=steps,
                options=options,
            )
            return self.configuration.subjects()

        return self._submit("apply", apply)

    def current_import_policy(self) -> tuple[str, str | None]:
        mode = str(self.write_mode_combo.currentData())
        policy = (
            str(self.conflict_policy_combo.currentData())
            if mode != "replace"
            else None
        )
        return mode, policy

    @Slot()
    def _sync_import_policy_controls(self) -> None:
        mode = str(self.write_mode_combo.currentData())
        current_policy = self.conflict_policy_combo.currentData()
        self.conflict_policy_combo.blockSignals(True)
        self.conflict_policy_combo.clear()
        if mode == "merge_columns":
            self.conflict_policy_combo.addItem(
                translate_ui_text("保留已有值"),
                "preserve",
            )
            self.conflict_policy_combo.addItem(
                translate_ui_text("用导入值更新"),
                "update",
            )
        elif mode == "append":
            self.conflict_policy_combo.addItem(
                translate_ui_text("去除重复"),
                "deduplicate",
            )
            self.conflict_policy_combo.addItem(
                translate_ui_text("用导入行替换"),
                "replace",
            )
        if current_policy is not None:
            index = self.conflict_policy_combo.findData(current_policy)
            if index >= 0:
                self.conflict_policy_combo.setCurrentIndex(index)
        self.conflict_policy_combo.blockSignals(False)
        has_policy = mode != "replace"
        self.conflict_policy_label.setVisible(has_policy)
        self.conflict_policy_combo.setVisible(has_policy)
        merge = mode == "merge_columns"
        self.unmatched_label.setVisible(merge)
        self.unmatched_combo.setVisible(merge)
        self._update_stats()

    def _import_confirmation_text(
        self,
        mode: str,
        conflict_policy: str | None,
        *,
        changes=None,
    ) -> str:
        text = translate_ui_text(self._base_confirmation_text(mode, conflict_policy))
        if changes is None:
            return text
        if not changes.total:
            note = translate_ui_text("不会改动质控总名单中已有的值。")
        else:
            columns = translate_ui_text("、").join(
                translate_ui_text("{column} {count} 处").format(
                    column=change.column, count=f"{change.count:,}"
                )
                for change in changes.columns[:8]
            )
            if len(changes.columns) > 8:
                columns += translate_ui_text("等 {count} 列").format(count=len(changes.columns))
            example = changes.columns[0].examples[0]
            note = "\n".join(
                (
                    translate_ui_text("将改动已有值 {count} 处：{columns}").format(
                        count=f"{changes.total:,}", columns=columns
                    ),
                    translate_ui_text("例如 {identity} 的 {column}：{old} → {new}").format(
                        identity=example[0],
                        column=changes.columns[0].column,
                        old=_display_value(example[1]),
                        new=_display_value(example[2]),
                    ),
                    translate_ui_text("可以先用“查看会改动的值…”查看全部。"),
                )
            )
        head, separator, tail = text.rpartition("\n")
        return f"{head}\n{note}{separator}{tail}" if separator else f"{note}\n{text}"

    def _base_confirmation_text(
        self,
        mode: str,
        conflict_policy: str | None,
    ) -> str:
        mode_label = {
            "merge_columns": "按 easyqcid 合并列",
            "append": "追加行",
            "replace": "替换现有名单",
        }[mode]
        if conflict_policy is None:
            detail = (
                f"将使用导入草稿替换现有质控总名单"
                f"（{len(self._current):,} 行 → {len(self._draft):,} 行）。"
            )
        else:
            policy_label = {
                "preserve": "保留已有值",
                "update": "用导入值更新",
                "deduplicate": "去除重复",
                "replace": "用导入行替换",
            }[conflict_policy]
            detail = f"写入方式：{mode_label}；冲突处理：{policy_label}。"
            if mode == "append":
                detail = translate_ui_text("写入方式：{mode}；冲突处理：{policy}。").format(
                    mode=translate_ui_text(mode_label), policy=translate_ui_text(policy_label),
                )
                lines = [detail, translate_ui_text("同名列对齐，新列保留；新行缺少的字段留空。")]
                if conflict_policy == "replace":
                    lines.append(translate_ui_text("重复编号：只更新导入表提供的列（含空值），未提供的列保留旧值。"))
                else:
                    lines.append(translate_ui_text("重复编号整行跳过，不补写新字段。"))
                lines.append(translate_ui_text("现有评分记录不会被删除。是否继续？"))
                return "\n".join(lines)
        return f"{detail}\n现有评分记录不会被删除。是否继续？"

    def _submit(self, operation: str, function: Callable[[], object]) -> bool:
        if operation not in {"read", "search", "apply", "rename"}:
            raise ValueError(f"Unsupported list-import operation: {operation}")
        if self.task_controller.busy:
            self._set_error("另一项名单导入任务仍在运行")
            return False
        self._revision += 1
        self._pending = (self._revision, operation)
        self._set_error("")
        self.status_label.setText(
            "正在读取导入预览…"
            if operation == "read"
            else "正在重命名列…"
            if operation == "rename"
            else "正在搜索导入预览…"
            if operation == "search"
            else "正在写入质控总名单…"
        )
        self.task_controller.submit(self._revision, function)
        return True

    @Slot(int, object)
    def _handle_result(self, revision: int, result: object) -> None:
        if self._pending is None or self._pending[0] != revision:
            return
        operation = self._pending[1]
        try:
            if operation == "rename":
                pending = self._pending_rename
                if pending is None or pending[0] != self._draft_revision:
                    raise ValueError("导入草稿已变化，请重新打开重命名列")
                if not isinstance(result, _PreparedImportPreview):
                    raise TypeError("名单预览任务返回了无效结果")
                _origin, old, new, dialog = pending
                self._record_step("journal.step.rename", old=old, new=new)
                preferred = (
                    self._preview_state.rename_column(old, new)
                    if self._preview_state is not None else None
                )
                self._install_prepared_draft(result, preferred_state=preferred)
                self.status_label.setText(translate_ui_text("导入草稿列已重命名；尚未写入"))
                self._pending_rename = None
                dialog.complete_rename()
            elif operation in {"read", "search"}:
                if not isinstance(result, _PreparedImportPreview):
                    raise TypeError("名单预览任务返回了无效结果")
                if operation == "read":
                    if result.draft is None:
                        raise TypeError("名单读取任务缺少导入草稿")
                    self._excluded_columns = set()
                    self._install_prepared_draft(result)
                    self._draft_source = self._pending_source
                    self._journal_steps = []
                    self._update_draft_summary()
                    self.open_preview_window()
                else:
                    self._install_preview_service(
                        result.service,
                        draft_positions=result.draft_positions,
                        reset_state=False,
                    )
                self.status_label.setText(
                    (
                        f"已读取 {len(self._draft):,} 条、{len(self._draft.columns):,} 列；尚未写入"
                        if operation == "read"
                        else f"预览搜索完成，匹配 {result.service.source_total:,} 条"
                    )
                )
            else:
                if not isinstance(result, pd.DataFrame):
                    raise TypeError("名单写入任务返回了无效表格")
                self.refresh_current(result)
                self.configuration.publish_subjects_changed()
                self.status_label.setText(f"已写入质控总名单，共 {len(result):,} 条")
        except Exception as exc:
            if operation == "rename" and self._pending_rename is not None:
                self._pending_rename[3].set_error(str(exc))
                self._pending_rename = None
            self._pending = None
            self.status_label.setText("名单导入任务失败")
            self._set_error(str(exc))
            return
        self._pending = None
        self._set_error("")
        self._update_actions()

    @Slot(int, object)
    def _handle_error(self, revision: int, error: object) -> None:
        if self._pending is None or self._pending[0] != revision:
            return
        if self._pending[1] == "rename" and self._pending_rename is not None:
            self._pending_rename[3].set_error(str(error))
            self._pending_rename = None
        self._pending = None
        self.status_label.setText("名单导入任务失败")
        self._set_error(str(error).strip() or type(error).__name__)
        self._update_actions()

    @Slot(bool)
    def _set_busy(self, busy: bool) -> None:
        self._task_busy = bool(busy)
        enabled = not busy
        for widget in (
            self.folder_mode_button,
            self.file_mode_button,
            self.text_mode_button,
            self.source_path_edit,
            self.browse_button,
            self.folder_default_button,
            self.folder_match_button,
            self.folder_target_combo,
            self.folder_match_kind_combo,
            self.folder_pattern_edit,
            self.folder_scope_combo,
            self.folder_exact_depth_spin,
            self.include_parent_column_checkbox,
            self.parent_column_name_edit,
            self.direct_text_edit,
            self.single_column_name,
            self.read_preview_button,
            self.preview_search,
            self.filter_button,
            self.sort_button,
            self.columns_button,
            self.derive_button,
            self.delete_rows_button,
            self.delete_column_button,
            self.rename_column_button,
            self.write_mode_combo,
            self.conflict_policy_combo,
            self.unmatched_combo,
            self.key_column_combo,
            self.trim_checkbox,
            self.case_checkbox,
            self.write_columns_button,
            self.changes_button,
            *self.match_buttons.values(),
            self.clear_button,
        ):
            widget.setEnabled(enabled)
        if enabled:
            self._sync_folder_match_controls()
        self._update_actions()

    def refresh_current(self, frame: pd.DataFrame) -> None:
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("Current QC list must be a pandas DataFrame")
        self._current = frame.copy(deep=True)
        self._update_stats()
        self._update_actions()

    def _install_draft(self, frame: pd.DataFrame) -> None:
        prepared = self._prepare_import_preview(frame.copy(deep=True), keep_draft=True)
        self._install_prepared_draft(prepared)

    @staticmethod
    def _prepare_import_preview(
        frame: pd.DataFrame,
        *,
        keep_draft: bool,
        draft_positions: tuple[int, ...] | None = None,
    ) -> _PreparedImportPreview:
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("Import preview requires a pandas DataFrame")
        detached = frame.copy(deep=True).reset_index(drop=True)
        positions = (
            tuple(range(len(detached)))
            if draft_positions is None
            else tuple(int(position) for position in draft_positions)
        )
        if len(positions) != len(detached):
            raise ValueError(
                "Import preview rows and draft positions must have equal length"
            )
        return _PreparedImportPreview(
            draft=detached if keep_draft else None,
            service=TableViewService(detached),
            draft_positions=positions,
        )

    def _install_prepared_draft(
        self,
        prepared: _PreparedImportPreview,
        *,
        reset_state: bool = True,
        preferred_state: TableViewState | None = None,
    ) -> None:
        if prepared.draft is None:
            raise TypeError("Prepared import draft is missing its source table")
        if preferred_state is not None:
            prepared.service.validate_state(preferred_state)
        self._draft = prepared.draft
        self._draft_revision += 1
        self._derived_draft_result = None
        self._match_category = None
        for button in self.match_buttons.values():
            button.setChecked(False)
        self._refresh_key_columns()
        self.preview_search.clear()
        self._install_preview_service(
            prepared.service,
            draft_positions=prepared.draft_positions,
            reset_state=reset_state,
            preferred_state=preferred_state,
        )
        self._update_stats()
        self._update_draft_summary()
        self._update_actions()

    def clear_draft(self) -> None:
        self._draft = pd.DataFrame()
        self._preview_column_widths = {}
        self._excluded_columns = set()
        self._match_category = None
        for button in self.match_buttons.values():
            button.setChecked(False)
        self.key_column_combo.clear()
        self._draft_source = ("", "")
        self._journal_steps = []
        self._draft_revision += 1
        self._derived_draft_result = None
        self.preview_search.clear()
        self._render_empty_preview()
        self.preview_window.hide()
        self._update_draft_summary()
        self.status_label.setText("已清空导入草稿；质控总名单未改变")
        self._set_error("")
        self._update_stats()
        self._update_actions()

    def run_preview_search(self) -> bool:
        if self._draft.empty:
            return False
        self._match_category = None
        for button in self.match_buttons.values():
            button.setChecked(False)
        query = self.preview_search.text().strip().casefold()
        draft = self._draft

        def search() -> _PreparedImportPreview:
            if not query:
                filtered = draft
                positions = tuple(range(len(draft)))
            else:
                text = draft.astype("string")
                mask = text.apply(
                    lambda column: column.str.casefold().str.contains(
                        query,
                        regex=False,
                        na=False,
                    )
                ).any(axis=1)
                positions = tuple(
                    position
                    for position, matched in enumerate(mask.tolist())
                    if bool(matched)
                )
                filtered = draft.iloc[list(positions)].reset_index(drop=True)
            return self._prepare_import_preview(
                filtered,
                keep_draft=False,
                draft_positions=positions,
            )

        return self._submit("search", search)

    def _install_preview_service(
        self,
        service: TableViewService,
        *,
        draft_positions: tuple[int, ...],
        reset_state: bool,
        preferred_state: TableViewState | None = None,
    ) -> None:
        previous = self._preview_state
        default = service.default_state(page_size=self.PAGE_SIZE)
        state = default
        if (
            not reset_state
            and previous is not None
            and previous.columns.order == default.columns.order
        ):
            state = replace(previous, page_size=self.PAGE_SIZE)
        try:
            if preferred_state is not None:
                state = preferred_state
            result = service.apply_state(state)
        except TableViewError:
            if preferred_state is not None:
                raise
            state = default
            result = service.apply_state(state)
        self._preview_service = service
        self._preview_state = state
        self._preview_result = result
        self._preview_draft_positions = tuple(draft_positions)
        self._render_preview()

    def apply_preview_filter(self, expression: FilterExpression) -> bool:
        if self._preview_service is None or self._preview_state is None:
            return False
        if not isinstance(expression, FilterExpression):
            raise TypeError("Import preview filter requires FilterExpression")
        candidate = self._preview_state.with_filter(expression)
        try:
            result = self._preview_service.apply_state(candidate)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._preview_state = candidate
        self._preview_result = result
        self._render_preview()
        self._set_error("")
        return True

    def apply_preview_columns(self, columns: ColumnViewState) -> bool:
        if self._preview_service is None or self._preview_state is None:
            return False
        if not isinstance(columns, ColumnViewState):
            raise TypeError("Import preview columns require ColumnViewState")
        candidate = replace(self._preview_state, columns=columns)
        try:
            result = self._preview_service.apply_state(candidate)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._preview_state = candidate
        self._preview_result = result
        self._render_preview()
        self._set_error("")
        return True

    def apply_preview_sort(self, rules: tuple[SortRule, ...]) -> bool:
        if self._preview_service is None or self._preview_state is None:
            return False
        if not isinstance(rules, tuple) or not all(
            isinstance(rule, SortRule) for rule in rules
        ):
            raise TypeError("Import preview sort requires SortRule values")
        candidate = self._preview_state.with_sort_rules(rules)
        try:
            result = self._preview_service.apply_state(candidate)
        except Exception as exc:
            self._set_error(str(exc))
            return False
        self._preview_state = candidate
        self._preview_result = result
        self._render_preview()
        self._set_error("")
        return True

    def open_filter_dialog(self) -> None:
        if self._preview_service is None or self._preview_state is None:
            return
        if self.filter_dialog is not None:
            self.filter_dialog.reject()
        dialog = FilterDialog(
            self._preview_service.profiles,
            self._preview_state.effective_filter,
            self._dialog_parent(),
        )
        self.filter_dialog = dialog

        def apply(expression: FilterExpression) -> None:
            if self.apply_preview_filter(expression):
                dialog.complete_apply()
            else:
                dialog.set_error(self.error_text)

        dialog.applyRequested.connect(apply)
        dialog.finished.connect(lambda _result: setattr(self, "filter_dialog", None))
        dialog.open()

    def open_sort_dialog(self) -> None:
        if self._preview_service is None or self._preview_state is None:
            return
        if self.sort_dialog is not None:
            self.sort_dialog.reject()
        dialog = SortDialog(
            tuple(self._preview_state.columns.order),
            self._preview_state.sort_rules,
            self._dialog_parent(),
        )
        self.sort_dialog = dialog

        def apply(rules: object) -> None:
            if not isinstance(rules, tuple) or not all(
                isinstance(rule, SortRule) for rule in rules
            ):
                dialog.set_error("排序窗口返回了无效草稿")
                return
            if self.apply_preview_sort(rules):
                dialog.complete_apply()
            else:
                dialog.set_error(self.error_text)

        dialog.applyRequested.connect(apply)
        dialog.finished.connect(lambda _result: setattr(self, "sort_dialog", None))
        dialog.open()

    def open_columns_dialog(self) -> None:
        if self._preview_service is None or self._preview_state is None:
            return
        if self.columns_dialog is not None:
            self.columns_dialog.reject()
        default = self._preview_service.default_state(page_size=self.PAGE_SIZE).columns
        dialog = ColumnsDialog(self._preview_state.columns, default, self._dialog_parent())
        self.columns_dialog = dialog

        def apply(columns: ColumnViewState) -> None:
            if self.apply_preview_columns(columns):
                dialog.complete_apply()
            else:
                dialog.set_error(self.error_text)

        dialog.applyRequested.connect(apply)
        dialog.finished.connect(lambda _result: setattr(self, "columns_dialog", None))
        dialog.open()

    def set_derive_column_enabled(self, enabled: bool) -> None:
        self._derive_enabled = bool(enabled)
        self._update_actions()

    def set_context_error(self, message: str) -> None:
        """Keep project-load failures visible independently of draft operations."""
        text = (
            "项目加载失败；请返回项目管理页重新加载。\n" + message
            if message else ""
        )
        self.context_error_label.setText(text)
        self.context_error_label.setVisible(bool(text))

    def open_derived_column_dialog(self) -> DerivedColumnDialog | None:
        if not self._derive_enabled or self.configuration.current_project is None:
            self._set_error("请先打开项目")
            return None
        if (
            self.derived_column_dialog is not None
            and self.derived_column_dialog.isVisible()
        ):
            self.derived_column_dialog.raise_()
            self.derived_column_dialog.activateWindow()
            return self.derived_column_dialog
        try:
            draft_source = self._draft.copy(deep=True)
            draft_revision = self._draft_revision
            preview_source = draft_source
            python = PythonTabConfig(
                target="draft",
                source=lambda: (draft_source, PythonTableRules.draft(), draft_revision),
                apply=lambda result, code, token: (token, result.frame, code, result.changes),
                on_applied=self._python_draft_applied,
                constants=self.configuration.constants,
            )
            dialog = DerivedColumnDialog(
                preview_source,
                lambda request, overwrite: self._derive_import_draft_column(
                    request,
                    source=draft_source,
                    draft_revision=draft_revision,
                ),
                self._dialog_parent(),
                python=python,
            )
        except Exception as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)
            return None
        dialog.busyChanged.connect(self._set_derive_busy)
        dialog.columnCommitted.connect(self._derived_column_committed)
        dialog.finished.connect(
            lambda _result, current=dialog: self._derived_column_dialog_finished(
                current
            )
        )
        self.derived_column_dialog = dialog
        self._set_error("")
        dialog.open()
        return dialog

    def _derive_import_draft_column(
        self,
        request: DerivedColumnFormula,
        *,
        source: pd.DataFrame,
        draft_revision: int,
    ) -> str:
        """Materialize one formula in the captured detached import draft."""

        result = TableTransformEngine().derive_column_from_formula(
            source,
            request,
        )
        self._derived_draft_result = (
            draft_revision,
            request.name,
            result,
            request.expression,
        )
        return request.name

    @Slot(bool)
    def _set_derive_busy(self, busy: bool) -> None:
        self._derive_busy = bool(busy)
        self._update_actions()
        self.deriveBusyChanged.emit(self._derive_busy)

    @Slot(str)
    def _derived_column_committed(self, name: str) -> None:
        prepared = self._derived_draft_result
        self._derived_draft_result = None
        if prepared is None:
            self._set_error("新增列任务没有返回导入草稿")
            return
        revision, prepared_name, result, expression = prepared
        if revision != self._draft_revision or prepared_name != name:
            self._set_error("导入草稿已变化，请重新生成新增列")
            return
        try:
            self._replace_draft(result, reset_state=True)
        except Exception as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)
            return
        self._record_step("journal.step.derive", name=name, expression=expression)
        self.status_label.setText(f"已生成导入草稿列：{name}；尚未写入")
        self._set_error("")

    def _python_draft_applied(self, payload: object) -> None:
        """Install a Python result as the new draft and remember the step."""

        revision, frame, code, changes = payload  # type: ignore[misc]
        language = get_or_create_language_controller()
        if revision != self._draft_revision:
            raise ValueError("导入草稿已变化，请重新运行 Python 代码")
        self._replace_draft(frame, reset_state=True)
        summary = python_change_summary(language, changes)
        recorded = str(code).strip()
        if len(recorded) > 4_000:
            recorded = recorded[:3_998].rstrip() + " …"
        self._record_step("journal.step.python", summary=summary, code=recorded)
        self.status_label.setText(
            language.tr("python.applied.draft", summary=summary)
        )
        self._set_error("")

    def _derived_column_dialog_finished(
        self,
        dialog: DerivedColumnDialog,
    ) -> None:
        if self.derived_column_dialog is dialog:
            self.derived_column_dialog = None
        self._derive_busy = False
        self._update_actions()

    def draft_position_for_preview_row(self, row: int) -> int:
        """Map one visible preview row to its authoritative draft position."""

        reference = self.preview_model.row_reference(int(row))
        service_position = reference.source_position
        if service_position < 0 or service_position >= len(
            self._preview_draft_positions
        ):
            raise IndexError("preview row no longer maps to the import draft")
        draft_position = self._preview_draft_positions[service_position]
        if draft_position < 0 or draft_position >= len(self._draft):
            raise IndexError("preview row points outside the import draft")
        return draft_position

    def _replace_draft(
        self,
        frame: pd.DataFrame,
        *,
        reset_state: bool,
    ) -> None:
        prepared = self._prepare_import_preview(frame, keep_draft=True)
        self._install_prepared_draft(prepared, reset_state=reset_state)

    def insert_blank_draft_row(self, *, after_position: int | None) -> bool:
        """Insert one blank row without writing the active project list."""

        if (
            self.task_controller.busy
            or self._derive_busy
            or not self._draft.columns.size
        ):
            return False
        if after_position is None:
            insertion = len(self._draft)
        else:
            position = int(after_position)
            if position < 0 or position >= len(self._draft):
                raise IndexError("blank-row insertion position is outside the draft")
            insertion = position + 1
        blank = _blank_row_like(self._draft)
        result = pd.concat(
            (
                self._draft.iloc[:insertion],
                blank,
                self._draft.iloc[insertion:],
            ),
            ignore_index=True,
        )
        self._replace_draft(result, reset_state=True)
        self._record_step("journal.step.insert_row")
        if insertion < self.preview_model.rowCount():
            self.preview_table.setCurrentIndex(self.preview_model.index(insertion, 0))
        self.status_label.setText("已增加 1 行导入草稿；尚未写入")
        self._set_error("")
        return True

    def _draft_positions_for_filter(
        self,
        expression: FilterExpression,
    ) -> tuple[int, ...]:
        if not isinstance(expression, FilterExpression):
            raise TypeError("删除导入草稿行需要筛选表达式")
        if not expression.groups:
            raise TableViewError("至少添加一个删除条件")
        service = TableViewService(self._draft)
        state = service.default_state(page_size=self.PAGE_SIZE).with_filter(
            expression
        )
        result = service.apply_state(state)
        return tuple(int(position) for position in result.source_positions)

    def delete_draft_rows_by_filter(
        self,
        expression: FilterExpression,
    ) -> bool:
        """Delete all full-draft rows matching one explicit filter."""

        if self.task_controller.busy or self._derive_busy:
            return False
        try:
            positions = self._draft_positions_for_filter(expression)
            if not positions:
                raise TableViewError("删除条件没有匹配任何导入草稿行")
            result = self._draft.drop(index=list(positions)).reset_index(drop=True)
            self._replace_draft(result, reset_state=True)
        except (ArithmeticError, IndexError, RuntimeError, TypeError, ValueError) as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)
            return False
        self._record_filter_deletion(expression, len(positions))
        self.status_label.setText(
            f"已删除 {len(positions):,} 行导入草稿；尚未写入"
        )
        self._set_error("")
        return True

    def delete_draft_columns(self, columns: tuple[str, ...]) -> bool:
        """Delete exact checked columns from the detached import draft."""

        if self.task_controller.busy or self._derive_busy:
            return False
        if (
            not isinstance(columns, tuple)
            or not columns
            or not all(isinstance(column, str) and column for column in columns)
            or len(set(columns)) != len(columns)
        ):
            self._set_error("至少选择一个要删除的列")
            return False
        try:
            result = TableTransformEngine().drop_columns(
                self._draft,
                list(columns),
            )
            self._replace_draft(result, reset_state=True)
        except (ArithmeticError, TypeError, ValueError) as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)
            return False
        self._record_step("journal.step.delete_columns", names=", ".join(columns))
        names = "、".join(columns)
        self.status_label.setText(
            translate_ui_text(
                f"已删除 {len(columns):,} 个导入草稿列：{names}；尚未写入"
            )
        )
        self._set_error("")
        return True

    def _record_filter_deletion(self, expression: FilterExpression, count: int) -> None:
        condition = journal_filter_description(expression)
        self._record_step(
            "journal.step.delete_rows",
            count=f"{count:,}",
            condition=condition,
        )

    def open_delete_rows_dialog(self) -> DeleteRowsDialog | None:
        if self._draft.empty or not self._draft.columns.size:
            self._set_error("当前没有可删除的导入草稿行")
            return None
        if self.delete_rows_dialog is not None and self.delete_rows_dialog.isVisible():
            self.delete_rows_dialog.raise_()
            self.delete_rows_dialog.activateWindow()
            return self.delete_rows_dialog
        initial = (
            self._preview_state.effective_filter
            if self._preview_state is not None
            else FilterExpression()
        )
        dialog = DeleteRowsDialog(
            TableViewService(self._draft).profiles,
            initial,
            self._dialog_parent(),
        )
        self.delete_rows_dialog = dialog
        dialog.deleteRequested.connect(
            lambda expression, current=dialog: self._delete_rows_from_dialog(
                current,
                expression,
            )
        )
        dialog.finished.connect(
            lambda _result, current=dialog: self._delete_rows_dialog_finished(
                current
            )
        )
        dialog.open()
        return dialog

    def _delete_rows_dialog_finished(self, dialog: DeleteRowsDialog) -> None:
        if self.delete_rows_dialog is dialog:
            self.delete_rows_dialog = None

    def _delete_rows_from_dialog(
        self,
        dialog: DeleteRowsDialog,
        expression: object,
    ) -> None:
        if not isinstance(expression, FilterExpression):
            dialog.set_error("删除行窗口返回了无效条件")
            return
        try:
            positions = self._draft_positions_for_filter(expression)
        except (ArithmeticError, RuntimeError, TypeError, ValueError) as exc:
            dialog.set_error(str(exc).strip() or type(exc).__name__)
            return
        if not positions:
            dialog.set_error("删除条件没有匹配任何导入草稿行")
            return
        question = (
            f"将从当前导入草稿删除 {len(positions):,} 行。\n"
            "现有评分记录不会被删除。是否继续？"
        )
        response = QMessageBox.question(
            self,
            translate_ui_text("确认删除"),
            translate_ui_text(question),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if response != QMessageBox.Yes:
            dialog.set_error("")
            return
        if self.delete_draft_rows_by_filter(expression):
            dialog.complete_delete()
        else:
            dialog.set_error(self.error_text)

    def open_rename_column_dialog(self) -> RenameColumnDialog | None:
        if self.task_controller.busy or self._derive_busy or not self._draft.columns.size:
            return None
        if self.rename_column_dialog is not None:
            self.rename_column_dialog.raise_()
            return self.rename_column_dialog
        dialog = RenameColumnDialog(tuple(map(str, self._draft.columns)), self._dialog_parent())
        self.rename_column_dialog = dialog
        origin = self._draft_revision
        dialog.renameRequested.connect(
            lambda old, new: self._rename_draft_from_dialog(dialog, old, new, origin)
        )
        dialog.finished.connect(lambda _result: setattr(self, "rename_column_dialog", None))
        dialog.open()
        return dialog

    def _rename_draft_from_dialog(
        self, dialog: RenameColumnDialog, old: str, new: str, origin: int,
    ) -> None:
        if origin != self._draft_revision:
            dialog.set_error("导入草稿已变化，请重新打开重命名列")
            return
        if new in self.configuration.constants():
            dialog.set_error("新列名与常量冲突")
            return
        if self.task_controller.busy or self._derive_busy:
            dialog.set_error("另一项名单导入任务仍在运行")
            return
        draft = self._draft
        self._pending_rename = (origin, old, new, dialog)

        def rename():
            candidate = TableTransformEngine().rename_columns(draft, {old: new})
            return self._prepare_import_preview(candidate, keep_draft=True)

        if not self._submit("rename", rename):
            self._pending_rename = None
            dialog.set_error(self.error_text)

    def open_delete_columns_dialog(self) -> DeleteColumnsDialog | None:
        columns = tuple(str(column) for column in self._draft.columns)
        if not columns:
            self._set_error("当前没有可删除的导入草稿列")
            return None
        if (
            self.delete_columns_dialog is not None
            and self.delete_columns_dialog.isVisible()
        ):
            self.delete_columns_dialog.raise_()
            self.delete_columns_dialog.activateWindow()
            return self.delete_columns_dialog
        dialog = DeleteColumnsDialog(columns, self._dialog_parent())
        self.delete_columns_dialog = dialog
        dialog.deleteRequested.connect(
            lambda selected, current=dialog: self._delete_columns_from_dialog(
                current,
                selected,
            )
        )
        dialog.finished.connect(
            lambda _result, current=dialog: self._delete_columns_dialog_finished(
                current
            )
        )
        dialog.open()
        return dialog

    def _delete_columns_dialog_finished(
        self,
        dialog: DeleteColumnsDialog,
    ) -> None:
        if self.delete_columns_dialog is dialog:
            self.delete_columns_dialog = None

    def _delete_columns_from_dialog(
        self,
        dialog: DeleteColumnsDialog,
        columns: object,
    ) -> None:
        if not isinstance(columns, tuple):
            dialog.set_error("删除列窗口返回了无效选择")
            return
        names = "、".join(columns)
        question = (
            f"将从当前导入草稿删除 {len(columns):,} 个列：{names}。\n"
            "现有评分记录不会被删除。是否继续？"
        )
        response = QMessageBox.question(
            self,
            translate_ui_text("确认删除"),
            translate_ui_text(question),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if response != QMessageBox.Yes:
            dialog.set_error("")
            return
        if self.delete_draft_columns(columns):
            dialog.complete_delete()
        else:
            dialog.set_error(self.error_text)

    def create_preview_context_menu(
        self,
        *,
        after_position: int | None,
    ) -> QMenu:
        """Build a copy-only menu; draft rows have no accepted QC identity."""
        return create_copy_menu((self.preview_table,), self.preview_table)

    def _insert_blank_row_after_current(self) -> None:
        index = self.preview_table.currentIndex()
        position = self.draft_position_for_preview_row(index.row()) if index.isValid() else None
        self.insert_blank_draft_row(after_position=position)

    @Slot(object)
    def _show_preview_context_menu(self, position: object) -> None:
        index = self.preview_table.indexAt(position)
        if index.isValid():
            prepare_cell_context_selection(self.preview_table, index)
        menu = self.create_preview_context_menu(after_position=None)
        if self.active_preview_context_menu is not None:
            self.active_preview_context_menu.close()
            self.active_preview_context_menu.deleteLater()
        self.active_preview_context_menu = menu
        menu.popup(self.preview_table.viewport().mapToGlobal(position))

    def _render_empty_preview(self) -> None:
        empty = RowWindow(
            dataframe=pd.DataFrame(),
            source_positions=(),
            offset=0,
            limit=self.PAGE_SIZE,
            matched_total=0,
        )
        if hasattr(self, "preview_model"):
            self.preview_model.set_window(empty)
        else:
            self.preview_model = QtTableModel(empty, self)
            self.preview_table.setModel(self.preview_model)
            selection_model = self.preview_table.selectionModel()
            selection_model.selectionChanged.connect(self._update_actions)
            selection_model.currentChanged.connect(self._update_actions)
        self._preview_service = None
        self._preview_state = None
        self._preview_result = None
        self._preview_draft_positions = ()
        self._update_preview_count()
        self._update_preview_buttons()

    def _render_preview(self) -> None:
        if (
            self._preview_service is None
            or self._preview_state is None
            or self._preview_result is None
        ):
            self._render_empty_preview()
            return
        # Every row of the (filtered, sorted) draft; rows are read while scrolling.
        self._sizing_preview = True
        try:
            self.preview_model.set_result(
                self._preview_service,
                self._preview_result,
                self._preview_state.columns.visible_columns,
            )
            self.preview_model.set_sort_rules(self._preview_state.sort_rules)
            self._fit_preview_columns()
        finally:
            self._sizing_preview = False
        self.preview_table.verticalScrollBar().setValue(0)
        self._update_preview_count()
        self._update_preview_buttons()

    def _sync_action_icons(self) -> None:
        """Drop the toolbar glyphs when the labels alone barely fit."""

        layout = getattr(self, "preview_actions_layout", None)
        if layout is None:
            return
        buttons = tuple(self._preview_action_glyphs)
        icon_room = sum(16 + 6 for _button in buttons)
        text_room = sum(
            button.fontMetrics().horizontalAdvance(translate_ui_text(button.text())) + 22
            for button in buttons
        )
        dividers = 2 * (12 + 1) + layout.spacing() * (len(buttons) + 3)
        show = text_room + icon_room + dividers <= self.preview_window.width() - 32
        if show == self._action_icons_shown:
            return
        self._action_icons_shown = show
        for button, glyph in self._preview_action_glyphs.items():
            button.setIcon(tool_icon(glyph) if show else QIcon())

    def _fit_preview_columns(self) -> None:
        """Size new columns to their content; keep widths the person dragged."""

        header = self.preview_table.horizontalHeader()
        for section, column in enumerate(self.preview_model.column_names()):
            width = self._preview_column_widths.get(str(column))
            if width is None:
                width = content_column_width(self.preview_table, section)
                self._preview_column_widths[str(column)] = width
            if header.sectionSize(section) != width:
                self.preview_table.setColumnWidth(section, width)

    @Slot(int, int, int)
    def _remember_preview_width(self, section: int, _old: int, new: int) -> None:
        if self._sizing_preview:
            return
        columns = self.preview_model.column_names()
        if 0 <= section < len(columns):
            self._preview_column_widths[str(columns[section])] = int(new)

    def _sync_dock_state(self) -> None:
        state = "idle" if self._draft.empty else "ready"
        if self.dock.property("state") != state:
            self.dock.setProperty("state", state)
            repolish(self.dock)

    def _update_preview_count(self) -> None:
        tr = get_or_create_language_controller().tr
        total = len(self._draft)
        shown = self._preview_result.matched_total if self._preview_result is not None else 0
        if not total:
            text = ""
        elif shown == total:
            text = tr("import.preview_count_all", total=f"{total:,}")
        else:
            text = tr("import.preview_count", shown=f"{shown:,}", total=f"{total:,}")
        self.preview_count_label.setText(text)

    # ---- layout: the draft card and the draft window ----------------------

    MAX_LISTED_STEPS = 6

    def _update_draft_summary(self) -> None:
        """Describe the draft on the page: source, size and staging steps."""

        tr = get_or_create_language_controller().tr
        has_draft = not self._draft.empty
        if not has_draft:
            self.draft_summary_label.setText(tr("import.draft_empty"))
            self.draft_summary_label.setToolTip("")
            self.draft_steps_label.hide()
            self.preview_window.setWindowTitle(translate_ui_text("导入草稿"))
            return
        name, detail = self._draft_source
        self.draft_summary_label.setText(
            tr(
                "import.source_summary",
                source=name or "—",
                rows=f"{len(self._draft):,}",
                columns=f"{len(self._draft.columns):,}",
            )
        )
        self.draft_summary_label.setToolTip(detail or name)
        steps = list(self._journal_steps)
        if steps:
            shown = steps[-self.MAX_LISTED_STEPS:]
            first = len(steps) - len(shown) + 1
            separator = "; " if get_or_create_language_controller().language == "en" else "；"
            listed = separator.join(
                f"{number}. {text}" for number, text in enumerate(shown, start=first)
            )
            self.draft_steps_label.setText(
                tr("import.draft_steps", count=len(steps), steps=listed)
            )
        else:
            self.draft_steps_label.setText(tr("import.draft_no_steps"))
        self.draft_steps_label.show()
        self.preview_window.setWindowTitle(
            translate_ui_text("导入草稿") + (f" — {name}" if name else "")
        )

    def _dialog_parent(self) -> QWidget:
        """Dialogs started from the draft window open over it."""

        return self.preview_window if self.preview_window.isVisible() else self

    def open_preview_window(self) -> QDialog | None:
        """Show the draft in its own window: every row, plus the tidy-up tools."""

        if self._draft.empty:
            return None
        window = self.preview_window
        if not window.isVisible():
            geometry = QSettings().value(self.PREVIEW_WINDOW_GEOMETRY_KEY)
            if not (geometry and window.restoreGeometry(geometry)):
                size_window_to_screen(window, width_ratio=0.85, height_ratio=0.85)
        window.show()
        window.raise_()
        window.activateWindow()
        self.preview_table.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        self._sync_action_icons()
        return window

    PREVIEW_WINDOW_GEOMETRY_KEY = "qc_list_import/draft_window_geometry"

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is getattr(self, "preview_window", None):
            if event.type() == QEvent.Type.Resize:
                self._sync_action_icons()
            elif event.type() in (QEvent.Type.Hide, QEvent.Type.Close):
                QSettings().setValue(
                    self.PREVIEW_WINDOW_GEOMETRY_KEY, watched.saveGeometry()
                )
        return super().eventFilter(watched, event)

    def _update_preview_buttons(self) -> None:
        if self._preview_state is None:
            self.filter_button.setText("筛选")
            self.sort_button.setText("排序")
            self.columns_button.setText("列显示")
            return
        filter_count = len(self._preview_state.conditions)
        sort_count = len(self._preview_state.sort_rules)
        visible = len(self._preview_state.columns.visible_columns)
        total = len(self._preview_state.columns.order)
        self.filter_button.setText("筛选" if not filter_count else f"筛选 ({filter_count})")
        self.sort_button.setText("排序" if not sort_count else f"排序 ({sort_count})")
        self.columns_button.setText(
            f"列显示 ({visible}/{total})" if visible < total else "列显示"
        )

    # ------------------------------------------------------------ matching
    _MATCH_TAG_TEXT = {
        "matched": "匹配 {count}",
        "new": "新条目 {count}",
        "duplicate": "编号重复 {count}",
        "blank": "编号为空 {count}",
    }

    def match_options(self) -> ImportMatchOptions | None:
        """The matching choices of the write panel (None: no match column)."""

        key = self.key_column_combo.currentData()
        if not isinstance(key, str) or not key or key not in self._draft.columns:
            return None
        mode, _policy = self.current_import_policy()
        columns = None
        if self._excluded_columns & set(self._writable_columns(key)):
            columns = tuple(
                column
                for column in self._writable_columns(key)
                if column not in self._excluded_columns
            )
        return ImportMatchOptions(
            key_column=key,
            trim=self.trim_checkbox.isChecked(),
            ignore_case=self.case_checkbox.isChecked(),
            columns=columns,
            unmatched=str(self.unmatched_combo.currentData())
            if mode == "merge_columns"
            else "add",
        )

    def _writable_columns(self, key: str | None = None) -> tuple[str, ...]:
        key = key if key is not None else self.key_column_combo.currentData()
        return tuple(
            str(column)
            for column in self._draft.columns
            if column != IDENTITY_COLUMN and column != key
        )

    def _written_columns(self) -> tuple[str, ...]:
        return tuple(
            column for column in self._writable_columns() if column not in self._excluded_columns
        )

    def _refresh_key_columns(self) -> None:
        """Offer the draft's columns as match columns, keeping the choice if possible."""

        previous = self.key_column_combo.currentData()
        columns = [str(column) for column in self._draft.columns]
        self.key_column_combo.blockSignals(True)
        self.key_column_combo.clear()
        for column in columns:
            self.key_column_combo.addItem(column, column)
        if isinstance(previous, str) and previous in columns:
            self.key_column_combo.setCurrentIndex(self.key_column_combo.findData(previous))
        elif IDENTITY_COLUMN in columns:
            self.key_column_combo.setCurrentIndex(self.key_column_combo.findData(IDENTITY_COLUMN))
        else:
            self.key_column_combo.setCurrentIndex(-1)
        self.key_column_combo.blockSignals(False)
        self._excluded_columns &= set(columns)

    @Slot()
    def _match_options_changed(self, *_args) -> None:
        if self._match_category is not None:
            self.show_match_rows(None)
        self._update_stats()

    def _updates_existing_values(self) -> bool:
        mode, policy = self.current_import_policy()
        return (mode, policy) in {("merge_columns", "update"), ("append", "replace")}

    def show_match_rows(self, category: str | None) -> bool:
        """Narrow the preview to one match category; the same one again shows all."""

        if category is not None and category not in MATCH_CATEGORIES:
            raise ValueError(f"Unknown match category: {category}")
        if category is not None and category == self._match_category:
            category = None
        if self._draft.empty or (category is not None and self._match is None):
            category = None
        self._match_category = category
        for key, button in self.match_buttons.items():
            button.setChecked(key == category)
        if self._draft.empty:
            return False
        positions = (
            tuple(range(len(self._draft)))
            if category is None
            else self._match.positions(category)  # type: ignore[union-attr]
        )
        subset = self._draft.iloc[list(positions)].reset_index(drop=True)
        prepared = self._prepare_import_preview(
            subset, keep_draft=False, draft_positions=positions
        )
        self.preview_search.clear()
        self._install_preview_service(
            prepared.service,
            draft_positions=prepared.draft_positions,
            reset_state=False,
        )
        if category is not None:
            # A match tag means "show me these rows": bring the window up.
            self.open_preview_window()
        if category is None:
            self.status_label.setText(translate_ui_text("预览显示全部 {count} 行").format(
                count=f"{len(self._draft):,}"
            ))
        else:
            self.status_label.setText(
                translate_ui_text("预览只显示“{tag}”的 {count} 行；再点一次显示全部").format(
                    tag=translate_ui_text(self._MATCH_TAG_TEXT[category].split(" ")[0]),
                    count=f"{len(positions):,}",
                )
            )
        return True

    def open_write_columns_dialog(self) -> ImportColumnsDialog | None:
        if self._draft.empty:
            return None
        dialog = ImportColumnsDialog(self._writable_columns(), set(self._excluded_columns), self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        def accepted() -> None:
            self._excluded_columns = dialog.excluded()
            self._update_stats()

        dialog.accepted.connect(accepted)
        self.write_columns_dialog = dialog
        dialog.open()
        return dialog

    def open_changes_dialog(self) -> ImportChangesDialog | None:
        options = self.match_options()
        if self._draft.empty or options is None:
            self._set_error("请先选择匹配列：导入表中哪一列对应 easyqcid")
            return None
        mode, policy = self.current_import_policy()
        try:
            changes = self.configuration.preview_subject_import_changes(
                self._draft, mode=mode, conflict_policy=policy, options=options
            )
        except Exception as exc:
            self._set_error(str(exc))
            return None
        self._set_error("")
        dialog = ImportChangesDialog(changes, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.changes_dialog = dialog
        dialog.open()
        return dialog

    def _update_match_tags(self) -> None:
        match = self._match
        for category, button in self.match_buttons.items():
            count = len(match.positions(category)) if match is not None else 0
            button.setText(
                translate_ui_text(self._MATCH_TAG_TEXT[category]).format(count=f"{count:,}")
            )
            button.setVisible(match is not None)
            button.setEnabled(match is not None and count > 0)
            tone = "warning" if category in {"duplicate", "blank"} and count else ""
            if button.property("tone") != tone:
                button.setProperty("tone", tone)
                button.style().unpolish(button)
                button.style().polish(button)
        only = match.only_in_list if match is not None else ()
        self.only_in_list_label.setVisible(match is not None and bool(len(self._current)))
        self.only_in_list_label.setText(
            translate_ui_text("只在名单里 {count}").format(count=f"{len(only):,}")
        )
        listed = "、".join(only[:30]) + ("…" if len(only) > 30 else "")
        self.only_in_list_label.setToolTip(
            translate_ui_text("质控总名单中有、导入表中没有的条目：{ids}").format(ids=listed)
            if only
            else translate_ui_text("质控总名单的条目都在导入表中")
        )
        writable = self._writable_columns() if not self._draft.empty else ()
        written = len([column for column in writable if column not in self._excluded_columns])
        self.write_columns_button.setText(
            translate_ui_text("写入的列：全部 {count} 列").format(count=written)
            if written == len(writable)
            else translate_ui_text("写入的列：{written}/{total} 列").format(
                written=written, total=len(writable)
            )
        )
        self.changes_button.setVisible(self._updates_existing_values() and match is not None)
        self._update_match_summary()

    def _update_match_summary(self) -> None:
        """Counts shown on the write bar, so they stay visible when settings are folded."""

        match = self._match
        if match is None:
            self.match_summary_label.setText("")
            set_label_tone(self.match_summary_label, "secondary")
            return
        tr = get_or_create_language_controller().tr
        parts = [
            tr(
                "import.match_summary",
                matched=f"{len(match.matched):,}",
                new=f"{len(match.new):,}",
            )
        ]
        if match.duplicate:
            parts.append(tr("import.match_duplicate", count=f"{len(match.duplicate):,}"))
        if match.blank:
            parts.append(tr("import.match_blank", count=f"{len(match.blank):,}"))
        self.match_summary_label.setText(" · ".join(parts))
        set_label_tone(
            self.match_summary_label,
            "secondary",
            "warning" if match.duplicate or match.blank else None,
        )

    def _update_stats(self) -> None:
        self._match = None
        self._sync_dock_state()
        if self._draft.empty:
            self.stats_label.setText("尚未读取导入数据")
            self._update_match_tags()
            return
        options = self.match_options()
        if options is None:
            self.stats_label.setText(translate_ui_text("请选择匹配列（对应 easyqcid）"))
            self._update_match_tags()
            return
        current_ids = (
            self._current["easyqcid"].astype(str).tolist()
            if "easyqcid" in self._current.columns
            else []
        )
        try:
            self._match = match_import(self._draft, current_ids, options)
        except SubjectImportError as exc:
            self.stats_label.setText(str(exc))
            self._update_match_tags()
            return
        self._update_match_tags()
        mode, conflict_policy = self.current_import_policy()
        written = set(self._written_columns())
        current_columns = set(str(column) for column in self._current.columns)
        overlapping = len(written & current_columns)
        new_columns = len(written - current_columns)
        if mode == "merge_columns":
            policy_label = "保留已有值" if conflict_policy == "preserve" else "用导入值更新"
            self.stats_label.setText(
                translate_ui_text("重复列 {overlap} · {policy} · 新增列 {columns}").format(
                    overlap=f"{overlapping:,}",
                    policy=translate_ui_text(policy_label),
                    columns=f"{new_columns:,}",
                )
            )
        elif mode == "append":
            policy_label = "去除重复" if conflict_policy == "deduplicate" else "用导入行替换"
            self.stats_label.setText(
                translate_ui_text("{policy} · 新增列 {columns}").format(
                    policy=translate_ui_text(policy_label),
                    columns=f"{new_columns:,}",
                )
            )
        else:
            self.stats_label.setText(
                translate_ui_text("替换现有名单 · {before} 行 → {after} 行").format(
                    before=f"{len(self._current):,}",
                    after=f"{len(self._draft):,}",
                )
            )

    def _update_actions(self) -> None:
        busy = self._task_busy or self.task_controller.busy
        has_draft = not self._draft.empty
        for widget in (
            self.key_column_combo,
            self.trim_checkbox,
            self.case_checkbox,
            self.write_columns_button,
            self.changes_button,
            self.unmatched_combo,
        ):
            widget.setEnabled(not busy and has_draft)
        self.apply_button.setEnabled(not busy and has_draft)
        self.clear_button.setEnabled(not busy and has_draft)
        self.filter_button.setEnabled(not busy and self._preview_service is not None)
        self.open_window_button.setEnabled(not busy and self._preview_service is not None and has_draft)
        self.sort_button.setEnabled(not busy and self._preview_service is not None)
        self.columns_button.setEnabled(not busy and self._preview_service is not None)
        draft_actions_enabled = (
            not busy
            and not self._derive_busy
            and bool(self._draft.columns.size)
        )
        self.delete_rows_button.setEnabled(
            draft_actions_enabled and not self._draft.empty
        )
        self.add_row_button.setEnabled(draft_actions_enabled)
        self.delete_column_button.setEnabled(
            draft_actions_enabled
        )
        self.rename_column_button.setEnabled(draft_actions_enabled)
        self.derive_button.setEnabled(
            not busy
            and not self._derive_busy
            and self._derive_enabled
            and self.configuration.current_project is not None
            and has_draft
        )

    def _set_error(self, message: str) -> None:
        self.error_label.setText(translate_ui_text(message))
        self.error_label.setVisible(bool(message))

    def closeEvent(self, event: QCloseEvent) -> None:
        self._pending = None
        self.task_controller.cancel()
        for dialog in (
            self.filter_dialog,
            self.sort_dialog,
            self.columns_dialog,
            self.derived_column_dialog,
            self.delete_rows_dialog,
            self.delete_columns_dialog,
            self.rename_column_dialog,
            self.write_columns_dialog,
            self.changes_dialog,
        ):
            if dialog is not None:
                try:
                    dialog.reject()
                except RuntimeError:  # already deleted on close
                    pass
        self.preview_window.close()
        super().closeEvent(event)


__all__ = ["QtQcListImportPage"]
