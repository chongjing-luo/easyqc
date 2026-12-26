"""Professional Qt Table workspace over the GUI-independent Core service."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from threading import Event
from typing import Any, NamedTuple

import pandas as pd
from PySide6.QtCore import QElapsedTimer, QEvent, QItemSelectionModel, QPoint, QSize, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QMessageBox,
    QMenu,
    QPushButton,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QSplitter,
    QTableView,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.table_export_service import (
    DEFAULT_EXPORT_CHUNK_ROWS,
    ExportReceipt,
    TableExportCancelled,
    TableExportError,
    TableExportService,
)
from core.result_column import ResultColumn
from core.row_scope import FilteredRows, SelectedRows
from core.table_view_service import (
    QcIdentityError,
    TableViewError,
    TableViewService,
    filter_condition_columns,
    sort_rule_columns,
)
from gui_qt.independent_windows import show_window
from gui_qt.field_help import install_field_help
from gui_qt.columns_dialog import ColumnsDialog
from gui_qt.columns_panel import ColumnsPanel
from gui_qt.delete_columns_dialog import DeleteColumnsDialog
from gui_qt.rename_column_dialog import RenameColumnDialog
from gui_qt.delete_rows_dialog import DeleteRowsDialog
from gui_qt.derived_column_dialog import DerivedColumnDialog, ResultsTarget
from gui_qt.filter_dialog import FilterDialog
from gui_qt.filter_panel import FilterPanel, operator_label
from gui_qt.i18n import LanguageController, translate_ui_text
from gui_qt.python_column_page import PythonTabConfig
from gui_qt.qc_row_context_menu import QcRowContextMenu
from gui_qt.table_clipboard import (
    copy_selected_cells, create_copy_menu, install_table_copy_shortcut,
    prepare_cell_context_selection, selected_cell_count,
)
from gui_qt.sort_dialog import SortDialog, duplicate_sort_columns
from gui_qt.sort_panel import SortPanel
from gui_qt.table_model import QtTableModel, QtTableRowReference, content_column_width
from gui_qt.task_runner import RevisionedTaskController
from gui_qt.theme import MessageLabel, configure_data_grid, set_button_role, tool_icon
from models.derived_formula import DerivedColumnFormula
from models.qc_row_context import QcModuleMenuEntry, QcRecordMenuEntry, QcRowContext
from models.table_view_state import (
    FORMULA_FILTER_OPERATOR,
    ColumnViewState,
    FilterCondition,
    FilterExpression,
    FilterGroup,
    RowWindow,
    SortRule,
    TableViewResult,
    TableViewState,
)


def _condition_columns_available(condition: FilterCondition, available) -> bool:
    """Whether every column a (possibly formula) condition reads still exists."""

    columns = filter_condition_columns(condition)
    return columns is not None and all(column in available for column in columns)


def _sort_rule_columns_available(rule: SortRule, available) -> bool:
    """Whether every column a column or formula sort key reads still exists."""

    columns = sort_rule_columns(rule)
    return columns is not None and all(column in available for column in columns)


class _BackgroundQuery(NamedTuple):
    """What the background query of ``_commit_state`` hands back."""

    result: TableViewResult
    blank_columns: frozenset[str]


def _blank_column_candidates(state: TableViewState) -> tuple[str, ...]:
    """The shown columns a filter may hide: not easyqcid, pinned, or read by a condition."""
    keep = {"easyqcid", *state.columns.pinned}
    keep.update(
        condition.column
        for condition in state.conditions
        if condition.column and condition.operator != FORMULA_FILTER_OPERATOR
    )
    return tuple(
        column for column in state.columns.visible_columns if column not in keep
    )


def _blank_columns_of(
    service: TableViewService | _StoppableService,
    state: TableViewState,
    result: TableViewResult,
) -> frozenset[str]:
    """The shown columns that are blank in every row ``result`` shows.

    Empty without a filter, or when the filter shows no rows.
    """
    if not state.conditions or not result.matched_total:
        return frozenset()
    return frozenset(service.blank_columns(result, _blank_column_candidates(state)))


def _query_state(
    service: TableViewService | _StoppableService,
    state: TableViewState,
) -> _BackgroundQuery:
    """Apply ``state`` and find the columns it leaves blank; runs off the GUI thread.

    Every blank-column test scans a whole column, which on a wide text table
    costs as much as the filter itself. Done here it holds up the "正在应用…"
    label instead of the GUI thread.
    """
    result = service.apply_state(state)
    return _BackgroundQuery(result, _blank_columns_of(service, result.state, result))


class _StoppableService:
    """The service as a background query reads it once the query can be given up.

    ``TableViewService.blank_columns`` scans every column it is given before
    it answers, so this asks for one column at a time and looks at
    ``cancel_event`` before each. Closing the window while a query runs then
    waits for the column the query is in, not for the columns still to come.
    """

    def __init__(self, service: TableViewService, cancel_event: Event) -> None:
        self._service = service
        self._cancel_event = cancel_event

    def apply_state(self, state: TableViewState) -> TableViewResult:
        return self._service.apply_state(state)

    def blank_columns(
        self,
        result: TableViewResult,
        columns: tuple[str, ...] | list[str],
    ) -> tuple[str, ...]:
        blank: list[str] = []
        for column in columns:
            if self._cancel_event.is_set():
                break
            blank.extend(self._service.blank_columns(result, (column,)))
        return tuple(blank)


def _run_query(
    service: TableViewService,
    state: TableViewState,
    cancel_event: Event,
) -> _BackgroundQuery | None:
    """``_query_state`` as the background task runs it: None once ``cancel_event`` is set.

    The event is looked at before the query starts, between two columns and
    once it is done. Nothing raises on the way out: the window that asked is
    closing, and a query that was superseded has been dropped already.
    """
    if cancel_event.is_set():
        return None
    query = _query_state(_StoppableService(service, cancel_event), state)
    return None if cancel_event.is_set() else query


LEGACY_DEFAULT_COLUMN_WIDTH = 132

# Columns off the first screen are fitted between frames, one 0 ms timer per
# frame; a frame hands the GUI thread back once it has held it this long.
COLUMN_FIT_FRAME_BUDGET_MS = 16


class QtTableWorkspace(QWidget):
    """Coordinate typed view state, continuous-scroll rendering and identity-safe actions."""

    # The person changed the columns, the filter or the sorting.
    viewChanged = Signal()
    exportProgress = Signal(int, int, int)
    deriveBusyChanged = Signal(bool)
    mutationBusyChanged = Signal(bool)
    PINNED_SURFACE_FRACTION = 0.45
    EXPORT_NAME = "master_qc_list.csv"

    def __init__(
        self,
        source: pd.DataFrame | TableViewService,
        *,
        initial_state: TableViewState | None = None,
        on_open_qc: Callable[[str], None] | None = None,
        derive_column_callback: (
            Callable[[DerivedColumnFormula], str] | None
        ) = None,
        derive_preview_source: Callable[[], pd.DataFrame] | None = None,
        on_derived_column_committed: Callable[[str], None] | None = None,
        delete_rows_callback: Callable[[tuple[str, ...]], int] | None = None,
        delete_columns_callback: Callable[[tuple[str, ...]], int] | None = None,
        rename_column_callback: Callable[[str, str], int] | None = None,
        list_columns: Callable[[], tuple[str, ...]] | None = None,
        rater_assignment_callback: Callable[..., str] | None = None,
        on_data_mutation_committed: Callable[[], None] | None = None,
        protected_delete_columns: tuple[str, ...] = (),
        row_key_columns: tuple[str, ...] = ("easyqcid",),
        row_context_provider: Callable[[str], QcRowContext] | None = None,
        on_open_qc_module: (
            Callable[[str, QcModuleMenuEntry], None] | None
        ) = None,
        on_open_qc_record: Callable[[QcRecordMenuEntry], None] | None = None,
        page_size: int = 500,
        background_row_threshold: int = 10_000,
        language: LanguageController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(source, (pd.DataFrame, TableViewService)):
            raise TypeError(
                "QtTableWorkspace source must be a pandas DataFrame or "
                "prepared TableViewService"
            )
        if initial_state is not None and not isinstance(initial_state, TableViewState):
            raise TypeError("initial_state must be a TableViewState or None")
        if derive_preview_source is not None and not callable(derive_preview_source):
            raise TypeError("derive_preview_source must be callable")
        if any(value is not None and not callable(value) for value in (rename_column_callback, list_columns, rater_assignment_callback)):
            raise TypeError("Column rename callbacks must be callable")
        deletion_callbacks = (delete_rows_callback, delete_columns_callback)
        if any(callback is not None for callback in deletion_callbacks) and not all(
            callable(callback) for callback in deletion_callbacks
        ):
            raise TypeError("Table deletion callbacks must be both callable or both None")
        if not isinstance(protected_delete_columns, tuple) or not all(
            isinstance(column, str) and column
            for column in protected_delete_columns
        ):
            raise TypeError("protected_delete_columns must be a tuple of column names")
        if len(set(protected_delete_columns)) != len(protected_delete_columns):
            raise ValueError("protected_delete_columns cannot contain duplicates")
        if on_data_mutation_committed is not None and not callable(
            on_data_mutation_committed
        ):
            raise TypeError("on_data_mutation_committed must be callable")
        self.setObjectName("qtTableWorkspace")
        self.setAccessibleName("EasyQC 表格工作区")
        self.language = language
        self._pinned_width_update_pending = False
        self._pinned_width_timer = QTimer(self)
        self._pinned_width_timer.setSingleShot(True)
        self._pinned_width_timer.timeout.connect(
            self._apply_scheduled_pinned_width_update
        )
        self._scroll_refresh_timer = QTimer(self)
        self._scroll_refresh_timer.setSingleShot(True)
        self._scroll_refresh_timer.timeout.connect(
            self._refresh_external_scrollbars
        )
        self._column_fit_timer = QTimer(self)
        self._column_fit_timer.setSingleShot(True)
        self._column_fit_timer.timeout.connect(self._fit_deferred_columns)
        self._deferred_fit_sections: deque[int] = deque()
        self.service = (
            source if isinstance(source, TableViewService) else TableViewService(source)
        )
        self.row_key_columns = self._validate_row_key_columns(
            row_key_columns,
            self.service,
        )
        self.export_service = TableExportService(self.service)
        if background_row_threshold <= 0:
            raise ValueError("background_row_threshold must be greater than zero")
        self.background_row_threshold = int(background_row_threshold)
        self.task_controller = RevisionedTaskController(self)
        self.task_controller.resultReady.connect(self._accept_background_result)
        self.task_controller.errorRaised.connect(self._handle_background_error)
        self.task_controller.busyChanged.connect(self._set_background_busy)
        self.mutation_task_controller = RevisionedTaskController(self)
        self.mutation_task_controller.resultReady.connect(
            self._accept_mutation_result
        )
        self.mutation_task_controller.errorRaised.connect(
            self._handle_mutation_error
        )
        self.mutation_task_controller.busyChanged.connect(
            self._set_mutation_busy
        )
        self._mutation_revision = 0
        self._pending_mutation: (
            tuple[
                int,
                str,
                tuple[str, ...],
                DeleteRowsDialog | DeleteColumnsDialog | RenameColumnDialog,
            ]
            | None
        ) = None
        self.export_task_controller = RevisionedTaskController(self)
        self.export_task_controller.resultReady.connect(self._accept_export_result)
        self.export_task_controller.errorRaised.connect(self._handle_export_error)
        self.export_task_controller.busyChanged.connect(self._set_export_busy)
        self.exportProgress.connect(self._update_export_progress)
        self._pending_state: TableViewState | None = None
        self._pending_reset_page = False
        self._query_cancel_event: Event | None = None
        self._export_cancel_event: Event | None = None
        self._export_revision: int | None = None
        self.last_export_receipt: ExportReceipt | None = None
        self.on_open_qc = on_open_qc
        self.derive_column_callback = derive_column_callback
        self.derive_preview_source = derive_preview_source
        self.on_derived_column_committed = on_derived_column_committed
        self.delete_rows_callback = delete_rows_callback
        self.delete_columns_callback = delete_columns_callback
        self.rename_column_callback = rename_column_callback
        self.rater_assignment_callback = rater_assignment_callback
        self.list_columns = list_columns
        self._renamed_view_state: TableViewState | None = None
        self.on_data_mutation_committed = on_data_mutation_committed
        self.protected_delete_columns = frozenset(protected_delete_columns)
        self._data_mutation_enabled = bool(
            delete_rows_callback is not None or rename_column_callback is not None
        )
        self.row_context_provider = row_context_provider
        self.on_open_qc_module = on_open_qc_module
        self.on_open_qc_record = on_open_qc_record
        self.on_execute_qc_module: Callable[[str, QcModuleMenuEntry], None] | None = None
        self.on_open_execute_qc_module: Callable[[str, QcModuleMenuEntry], None] | None = None
        self.on_debug_qc_module: Callable[[str, QcModuleMenuEntry], None] | None = None
        self.on_show_rating_history: Callable[[QcRecordMenuEntry], None] | None = None
        # Optional: called when an export starts; what it returns records the
        # finished export (on the worker thread).
        self.export_recorder: (
            Callable[[TableViewState], Callable[[ExportReceipt], object]] | None
        ) = None
        # Optional "write a journal entry about this row" entry point.
        self.on_write_journal: Callable[[str], None] | None = None
        # Optional Python page in "新增列"; the owner decides table and rules.
        self.python_tab_factory: Callable[[], PythonTabConfig | None] | None = None
        # Results page: how a new column stays in this table (or, given one of
        # its columns, how that is changed).
        self.results_target: Callable[[ResultColumn | None], ResultsTarget] | None = None
        # The options of the score columns among the given ones, by column.
        self.score_options: Callable[[Iterable[str]], Mapping[str, tuple[str, ...]]] | None = None
        self.active_row_context_menu: QMenu | None = None
        self.initial_state = (
            self.service.default_state(page_size=page_size)
            if initial_state is None
            else self.service.validate_state(initial_state)
        )
        self.applied_state = self.initial_state
        self.draft_state: TableViewState | None = None
        self.filter_dialog: FilterDialog | None = None
        self.sort_dialog: SortDialog | None = None
        self.columns_dialog: ColumnsDialog | None = None
        self.derived_column_dialog: DerivedColumnDialog | None = None
        # Rows the filter showed when the open new-column window was opened.
        self._derive_opened_rows: FilteredRows | None = None
        self.delete_rows_dialog: DeleteRowsDialog | None = None
        self.delete_columns_dialog: DeleteColumnsDialog | None = None
        self.rename_column_dialog: RenameColumnDialog | None = None
        self._derive_busy = False
        self._pending_reveal: str | None = None
        self._inspector_origin_revision: int | None = None
        self._inspector_widths: tuple = ()
        # "筛选后隐藏整列为空的列": on by default; set in 列显示.
        self.hide_empty_columns = True
        self._empty_columns_cache: tuple[object, ...] | None = None
        self.result = self.service.apply_state(self.applied_state)
        self.selected_source_position: int | None = None
        self.selection_outside_view = False
        self._rendering = False
        self._auto_column_widths: dict[str, int] = {}
        self._header_only_widths: dict[str, int] = {}
        self._build_ui()
        self._update_data_mutation_actions()
        self._render_result()

    @classmethod
    def from_prepared_service(
        cls,
        service: TableViewService,
        initial_state: TableViewState,
        **kwargs: Any,
    ) -> "QtTableWorkspace":
        """Build over one profiled service without reconstructing its source."""

        if not isinstance(service, TableViewService):
            raise TypeError("from_prepared_service requires TableViewService")
        if not isinstance(initial_state, TableViewState):
            raise TypeError("from_prepared_service requires TableViewState")
        return cls(service, initial_state=initial_state, **kwargs)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        self.action_toolbar = QToolBar("表格操作", self)
        self.action_toolbar.setObjectName("tableToolbar")
        self.action_toolbar.setProperty("toolbarStyle", "quiet")
        self.action_toolbar.setAccessibleName("表格操作")
        self.action_toolbar.setMovable(False)
        self.action_toolbar.setFloatable(False)
        self.action_toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.action_toolbar.setIconSize(QSize(16, 16))
        self._toolbar_shortcuts: list[QShortcut] = []

        self.filter_action = self._add_toolbar_action(
            self.action_toolbar,
            "筛选",
            QKeySequence("Ctrl+Shift+F"),
            self.open_filter_inspector,
            glyph="funnel",
        )
        self.sort_action = self._add_toolbar_action(
            self.action_toolbar,
            "排序",
            QKeySequence("Ctrl+Shift+S"),
            self.open_sort_inspector,
            glyph="sort",
        )
        self.columns_action = self._add_toolbar_action(
            self.action_toolbar,
            "列显示",
            QKeySequence("Ctrl+Shift+C"),
            self.open_columns_inspector,
            glyph="columns",
        )
        self.action_toolbar.addSeparator()
        self.derive_action = (
            self._add_toolbar_action(
                self.action_toolbar,
                "新增列",
                QKeySequence("Ctrl+Shift+D"),
                self.open_derived_column_dialog,
                glyph="column-plus",
            )
            if self.derive_column_callback is not None
            else None
        )
        self.rename_column_action = (
            self._add_toolbar_action(self.action_toolbar, "重命名列", QKeySequence(), self.open_rename_column_dialog, glyph="pencil")
            if self.rename_column_callback is not None else None
        )
        self.delete_rows_action = (
            self._add_toolbar_action(
                self.action_toolbar,
                "删除行",
                QKeySequence("Ctrl+Shift+Backspace"),
                self.open_delete_rows_dialog,
                glyph="trash",
            )
            if self.delete_rows_callback is not None
            else None
        )
        self.delete_columns_action = (
            self._add_toolbar_action(
                self.action_toolbar,
                "删除列",
                QKeySequence("Ctrl+Alt+Backspace"),
                self.open_delete_columns_dialog,
                glyph="trash",
            )
            if self.delete_columns_callback is not None
            else None
        )
        # Search and export sit at the right end; the spacer collapses first
        # when the window narrows, before buttons move into the overflow menu.
        toolbar_spacer = QWidget(self.action_toolbar)
        toolbar_spacer.setObjectName("tableToolbarSpacer")
        toolbar_spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.action_toolbar.addWidget(toolbar_spacer)
        self.filter_button = self.action_toolbar.widgetForAction(self.filter_action)
        self.sort_button = self.action_toolbar.widgetForAction(self.sort_action)
        self.columns_button = self.action_toolbar.widgetForAction(self.columns_action)
        self.rename_column_button = (
            self.action_toolbar.widgetForAction(self.rename_column_action)
            if self.rename_column_action is not None else None
        )
        self.derive_button = (
            self.action_toolbar.widgetForAction(self.derive_action)
            if self.derive_action is not None
            else None
        )
        self.delete_rows_button = (
            self.action_toolbar.widgetForAction(self.delete_rows_action)
            if self.delete_rows_action is not None
            else None
        )
        self.delete_columns_button = (
            self.action_toolbar.widgetForAction(self.delete_columns_action)
            if self.delete_columns_action is not None
            else None
        )
        self.filter_button.setObjectName("filterButton")
        self.sort_button.setObjectName("sortButton")
        self.columns_button.setObjectName("columnsButton")
        if self.derive_button is not None:
            self.derive_button.setObjectName("deriveColumnButton")
        if self.delete_rows_button is not None:
            self.delete_rows_button.setObjectName("deleteTableRowsButton")
            self.delete_rows_button.setAccessibleName("按条件删除质控总名单行")
        if self.delete_columns_button is not None:
            self.delete_columns_button.setObjectName("deleteTableColumnButton")
            self.delete_columns_button.setAccessibleName("选择删除质控总名单列")
        for button, key in (
            (self.filter_button, "help.table.filter"),
            (self.sort_button, "help.table.sort"),
            (self.columns_button, "help.table.columns"),
            (self.derive_button, "help.table.derive"),
            (self.delete_rows_button, "help.table.delete_rows"),
            (self.delete_columns_button, "help.table.delete_columns"),
            (self.rename_column_button, "help.table.rename_column"),
        ):
            if button is not None:
                install_field_help(button, key)
        self.find_edit = QLineEdit(self.action_toolbar)
        self.find_edit.setObjectName("findIdentity")
        install_field_help(self.find_edit, "help.table.find_identity")
        self.find_edit.setAccessibleName("查找精确 easyqcid")
        self.find_edit.setPlaceholderText("查找精确 easyqcid")
        self.find_edit.setClearButtonEnabled(True)
        self.find_edit.addAction(
            tool_icon("search"), QLineEdit.ActionPosition.LeadingPosition
        )
        self.action_toolbar.addWidget(self.find_edit)
        self.find_action = self._add_toolbar_action(
            self.action_toolbar,
            "查找",
            QKeySequence("Ctrl+F"),
            lambda: self.find_identity_exact(self.find_edit.text()),
        )
        self.export_action = self._add_toolbar_action(
            self.action_toolbar,
            "导出…",
            QKeySequence("Ctrl+E"),
            self._choose_export_destination,
            glyph="export",
        )
        self.cancel_export_action = self._add_toolbar_action(
            self.action_toolbar,
            "取消导出",
            QKeySequence("Ctrl+Shift+E"),
            self.cancel_export,
        )
        self.cancel_export_action.setVisible(False)
        self.find_button = self.action_toolbar.widgetForAction(self.find_action)
        install_field_help(self.find_button, "help.table.find")
        install_field_help(
            self.action_toolbar.widgetForAction(self.export_action), "help.table.export"
        )
        self.critical_actions = tuple(
            action
            for action in (
            self.filter_action,
            self.sort_action,
            self.columns_action,
            self.derive_action,
            self.delete_rows_action,
            self.delete_columns_action,
            self.find_action,
            self.export_action,
            self.cancel_export_action,
            )
            if action is not None
        )
        self.critical_shortcuts = tuple(self._toolbar_shortcuts)
        self.open_qc_action = QAction(self)
        self.open_qc_action.setObjectName("internalOpenQcAction")
        self.open_qc_action.setVisible(False)
        self.open_qc_action.setEnabled(False)
        self.open_qc_button = None
        layout.addWidget(self.action_toolbar)

        self.applied_toolbar = QToolBar("已应用视图", self)
        self.applied_toolbar.setObjectName("appliedFilterChips")
        self.applied_toolbar.setAccessibleName("已应用筛选")
        self.applied_toolbar.setMovable(False)
        self.applied_toolbar.setFloatable(False)
        self.applied_toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        layout.addWidget(self.applied_toolbar)

        self.workspace_splitter = QSplitter(Qt.Horizontal, self)
        self.workspace_splitter.setObjectName("tableWorkspaceSplitter")
        self.workspace_splitter.setAccessibleName("表格与视图设置")
        self.workspace_splitter.setChildrenCollapsible(False)
        self.table_panel = QWidget(self.workspace_splitter)
        self.table_panel.setObjectName("tableMainPanel")
        self.table_panel.setMinimumWidth(0)
        table_panel_layout = QVBoxLayout(self.table_panel)
        table_panel_layout.setContentsMargins(0, 0, 0, 0)
        table_panel_layout.setSpacing(6)

        self.empty_state_label = QLabel(
            "没有可显示的质控总名单。",
            self.table_panel,
        )
        self.empty_state_label.setObjectName("previewEmptyState")
        self.empty_state_label.setProperty("role", "secondary")
        self.empty_state_label.setWordWrap(True)
        self.empty_state_label.setAlignment(Qt.AlignCenter)
        table_panel_layout.addWidget(self.empty_state_label)

        self.table_surface = QFrame(self.table_panel)
        self.table_surface.setObjectName("tableSurface")
        self.table_surface.setProperty("surface", "true")
        self.table_surface.setMinimumWidth(0)
        self.table_surface.installEventFilter(self)
        table_layout = QGridLayout(self.table_surface)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(0)
        table_layout.setColumnStretch(1, 1)
        table_layout.setRowStretch(0, 1)

        self.table_model = QtTableModel(
            RowWindow(pd.DataFrame(), (), 0, 1, 0),
            self,
            language=self.language,
        )
        self.table_view = QTableView(self.table_surface)
        self.table_view.setObjectName("previewTable")
        self.table_view.setAccessibleName("EasyQC 质控总名单")
        self.table_view.setAccessibleDescription(
            "只读名单；筛选和排序作用于完整结果。"
        )
        self.pinned_view = QTableView(self.table_surface)
        self.pinned_view.setObjectName("pinnedIdentityTable")
        self.pinned_view.setAccessibleName("固定 easyqcid 列")
        self._configure_table(self.table_view)
        self._configure_table(self.pinned_view)
        self.table_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.pinned_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table_view.setModel(self.table_model)
        self.pinned_view.setModel(self.table_model)
        self.pinned_view.setSelectionModel(self.table_view.selectionModel())
        # A viewport that widens uncovers columns still waiting for their width.
        self._fit_viewports = (self.pinned_view.viewport(), self.table_view.viewport())
        for viewport in self._fit_viewports:
            viewport.installEventFilter(self)
        self._copy_views = (self.pinned_view, self.table_view)
        self._copy_shortcuts = [install_table_copy_shortcut(view, self._copy_views) for view in self._copy_views]
        self.pinned_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pinned_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.pinned_view.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.table_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table_view.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.pinned_view.verticalHeader().setVisible(True)
        self.table_view.verticalHeader().setVisible(False)
        self.pinned_view.horizontalHeader().setStretchLastSection(False)
        self.table_view.horizontalHeader().setStretchLastSection(True)
        self.table_view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.pinned_view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.pinned_view.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.pinned_view.setMinimumWidth(0)
        self.table_view.setMinimumWidth(0)
        table_layout.addWidget(self.pinned_view, 0, 0)
        table_layout.addWidget(self.table_view, 0, 1)
        self.vertical_scrollbar = QScrollBar(Qt.Vertical, self.table_surface)
        self.vertical_scrollbar.setObjectName("sharedTableVerticalScrollBar")
        self.vertical_scrollbar.setAccessibleName("表格纵向滚动")
        table_layout.addWidget(self.vertical_scrollbar, 0, 2)
        self.horizontal_scrollbar = QScrollBar(Qt.Horizontal, self.table_surface)
        self.horizontal_scrollbar.setObjectName("sharedTableHorizontalScrollBar")
        self.horizontal_scrollbar.setAccessibleName("表格横向滚动")
        table_layout.addWidget(self.horizontal_scrollbar, 1, 0, 1, 2)
        self.scrollbar_corner = QWidget(self.table_surface)
        self.scrollbar_corner.setFixedSize(
            self.vertical_scrollbar.sizeHint().width(),
            self.horizontal_scrollbar.sizeHint().height(),
        )
        table_layout.addWidget(self.scrollbar_corner, 1, 2)

        table_panel_layout.addWidget(self.table_surface, 1)

        footer = QFrame(self.table_panel)
        footer.setObjectName("tableFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(4, 2, 4, 2)
        footer_layout.setSpacing(16)
        self.count_label = QLabel("", footer)
        self.count_label.setObjectName("tableStatus")
        self.count_label.setAccessibleName("表格行数")
        self.range_label = QLabel("", footer)
        self.columns_status_label = QLabel("", footer)
        self.sort_status_label = QLabel("", footer)
        self.export_status_label = QLabel("", footer)
        self.export_status_label.setAccessibleName("表格导出状态")
        self.derive_status_label = QLabel("", footer)
        self.derive_status_label.setAccessibleName("新增列状态")
        self.mutation_status_label = QLabel("", footer)
        self.mutation_status_label.setAccessibleName("名单删除状态")
        self.selection_status_label = QLabel("未选择记录", footer)
        for status_label in (
            self.count_label,
            self.range_label,
            self.columns_status_label,
            self.sort_status_label,
            self.export_status_label,
            self.derive_status_label,
            self.mutation_status_label,
            self.selection_status_label,
        ):
            # Preferred with an explicit 1 px minimum: the labels show at
            # their natural width and may still shrink in a narrow window
            # (an "ignored" width beside the stretch collapsed them to 0 px).
            status_label.setMinimumWidth(1)
            status_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
            status_label.setProperty("role", "secondary")
        footer_layout.addWidget(self.count_label)
        footer_layout.addWidget(self.range_label)
        footer_layout.addWidget(self.columns_status_label)
        footer_layout.addWidget(self.sort_status_label)
        footer_layout.addWidget(self.export_status_label)
        footer_layout.addWidget(self.derive_status_label)
        footer_layout.addWidget(self.mutation_status_label)
        footer_layout.addStretch(1)
        footer_layout.addWidget(self.selection_status_label)
        table_panel_layout.addWidget(footer)

        self.error_label = MessageLabel("", self.table_panel)
        self.error_label.setObjectName("tableError")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.setAccessibleName("表格操作错误")
        table_panel_layout.addWidget(self.error_label)

        self._build_view_inspector()
        self.workspace_splitter.addWidget(self.table_panel)
        self.workspace_splitter.addWidget(self.view_inspector)
        self.workspace_splitter.setCollapsible(0, False)
        self.workspace_splitter.setCollapsible(1, True)
        self.workspace_splitter.setStretchFactor(0, 4)
        self.workspace_splitter.setStretchFactor(1, 1)
        self.workspace_splitter.setSizes((800, 320))
        self.view_inspector.hide()
        layout.addWidget(self.workspace_splitter, 1)

        self.find_edit.returnPressed.connect(lambda: self.find_identity_exact(self.find_edit.text()))
        self.table_view.horizontalHeader().sectionClicked.connect(self._header_clicked)
        self.pinned_view.horizontalHeader().sectionClicked.connect(self._header_clicked)
        # Dragging a header changes the order; pinned columns stay in front.
        self._header_restoring = False
        self.table_view.horizontalHeader().setSectionsMovable(True)
        self.table_view.horizontalHeader().sectionMoved.connect(self._header_moved)
        self.pinned_view.horizontalHeader().sectionResized.connect(self._pinned_section_resized)
        self.table_view.selectionModel().selectionChanged.connect(self._selection_changed)
        self.table_view.customContextMenuRequested.connect(
            lambda point: self._open_row_context_menu(self.table_view, point)
        )
        self.pinned_view.customContextMenuRequested.connect(
            lambda point: self._open_row_context_menu(self.pinned_view, point)
        )
        self.table_view.horizontalScrollBar().rangeChanged.connect(
            self._sync_horizontal_scroll_range
        )
        self.table_view.horizontalScrollBar().valueChanged.connect(
            self._sync_horizontal_scroll_value_from_view
        )
        self.horizontal_scrollbar.valueChanged.connect(
            self._set_main_horizontal_scroll
        )
        self.table_view.verticalScrollBar().rangeChanged.connect(
            self._sync_vertical_scroll_range
        )
        self.table_view.verticalScrollBar().valueChanged.connect(
            self._sync_vertical_scroll_value_from_view
        )
        self.pinned_view.verticalScrollBar().valueChanged.connect(
            self._sync_vertical_scroll_value_from_view
        )
        self.vertical_scrollbar.valueChanged.connect(
            self._set_shared_vertical_scroll
        )

    def _build_view_inspector(self) -> None:
        """Compose one draft-only Filter/Sort/Columns inspector."""

        self.view_inspector = QFrame(self.workspace_splitter)
        self.view_inspector.setObjectName("viewInspector")
        self.view_inspector.setProperty("surface", "true")
        self.view_inspector.setAccessibleName("表格视图设置")
        self.view_inspector.setMinimumWidth(0)
        self.view_inspector.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        inspector_layout = QVBoxLayout(self.view_inspector)
        inspector_layout.setContentsMargins(8, 8, 8, 8)
        inspector_layout.setSpacing(8)

        header = QHBoxLayout()
        self.inspector_title = QLabel("视图设置", self.view_inspector)
        self.inspector_title.setProperty("role", "sectionTitle")
        header.addWidget(self.inspector_title)
        header.addStretch(1)
        self.inspector_close_button = QPushButton("关闭", self.view_inspector)
        self.inspector_close_button.setObjectName("inspectorCloseButton")
        self.inspector_close_button.setAccessibleName("关闭表格视图设置")
        header.addWidget(self.inspector_close_button)
        inspector_layout.addLayout(header)

        self.inspector_scroll = QScrollArea(self.view_inspector)
        self.inspector_scroll.setObjectName("tableInspectorScroll")
        self.inspector_scroll.setAccessibleName("可滚动表格视图草稿")
        self.inspector_scroll.setWidgetResizable(True)
        self.inspector_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.inspector_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.inspector_tabs = QTabWidget(self.inspector_scroll)
        self.inspector_tabs.setObjectName("tableInspector")
        self.inspector_tabs.setAccessibleName("筛选、排序和列设置草稿")
        self.inspector_tabs.setMinimumWidth(0)
        self._rebuild_inspector_panels()
        self.inspector_scroll.setWidget(self.inspector_tabs)
        inspector_layout.addWidget(self.inspector_scroll, 1)

        self.inspector_error_label = QLabel("", self.view_inspector)
        self.inspector_error_label.setObjectName("tableInspectorError")
        self.inspector_error_label.setProperty("role", "error")
        self.inspector_error_label.setAccessibleName("表格视图设置错误")
        self.inspector_error_label.setWordWrap(True)
        self.inspector_error_label.setVisible(False)
        inspector_layout.addWidget(self.inspector_error_label)

        action_row = QHBoxLayout()
        self.inspector_reset_button = QPushButton("重置", self.view_inspector)
        self.inspector_cancel_button = QPushButton("取消", self.view_inspector)
        self.inspector_apply_button = QPushButton("应用", self.view_inspector)
        self.inspector_reset_button.setAccessibleName("重置全部视图草稿")
        self.inspector_cancel_button.setAccessibleName("取消表格视图编辑")
        self.inspector_apply_button.setAccessibleName("应用表格视图草稿")
        set_button_role(self.inspector_apply_button, "primary")
        action_row.addWidget(self.inspector_reset_button)
        action_row.addStretch(1)
        action_row.addWidget(self.inspector_cancel_button)
        action_row.addWidget(self.inspector_apply_button)
        inspector_layout.addLayout(action_row)

        self.inspector_close_button.clicked.connect(self.close_view_inspector)
        self.inspector_cancel_button.clicked.connect(self.close_view_inspector)
        self.inspector_reset_button.clicked.connect(self.reset_view_inspector)
        self.inspector_apply_button.clicked.connect(self.apply_view_inspector)

    def _rebuild_inspector_panels(self) -> None:
        """Drop the draft panels when the connected table changes.

        They are made again when they are next needed: every saved rating
        replaces the table, and the inspector is closed most of the time.
        """

        while self.inspector_tabs.count():
            panel = self.inspector_tabs.widget(0)
            self.inspector_tabs.removeTab(0)
            panel.deleteLater()
        self._inspector_panels: tuple[FilterPanel, SortPanel, ColumnsPanel] | None = None
        self._inspector_origin_revision = None

    _INSPECTOR_TABS = ("筛选", "排序", "列显示")

    def _inspector_panel(self, index: int) -> QWidget:
        if self._inspector_panels is None:
            self._inspector_panels = (
                FilterPanel(self.service.profiles, self.inspector_tabs),
                SortPanel(tuple(self.initial_state.columns.order), self.inspector_tabs),
                ColumnsPanel(
                    self._columns_with_current_widths(self.latest_state.columns),
                    self.inspector_tabs,
                    language=self.language,
                ),
            )
            for panel, title in zip(self._inspector_panels, self._INSPECTOR_TABS):
                self.inspector_tabs.addTab(panel, self._ui_text(title))
            if self.language is not None:
                self.language.localize_widget_tree(self.inspector_tabs)
        return self._inspector_panels[index]

    @property
    def inspector_filter_panel(self) -> FilterPanel:
        return self._inspector_panel(0)

    @property
    def inspector_sort_panel(self) -> SortPanel:
        return self._inspector_panel(1)

    @property
    def inspector_columns_panel(self) -> ColumnsPanel:
        return self._inspector_panel(2)

    def _load_inspector_draft(self) -> None:
        self.inspector_filter_panel.set_expression(
            self.latest_state.effective_filter
        )
        self.inspector_sort_panel.set_rules(self.latest_state.sort_rules)
        self.inspector_columns_panel.set_state(
            self._columns_with_current_widths(self.latest_state.columns)
        )
        self.inspector_columns_panel.set_hide_empty(self.hide_empty_columns)
        self.inspector_columns_panel.set_empty_columns(self.blank_filtered_columns())
        self._inspector_widths = self.inspector_columns_panel.state().widths
        self._set_inspector_error("")
        self._inspector_origin_revision = self.latest_state.revision

    def _open_view_inspector(self, index: int) -> None:
        if self.view_inspector.isHidden():
            self._load_inspector_draft()
        self.inspector_tabs.setCurrentIndex(index)
        self.view_inspector.show()
        available = max(1, self.workspace_splitter.contentsRect().width())
        target = max(1, int(available * 0.35))
        self.workspace_splitter.setSizes((max(1, available - target), target))
        self.inspector_tabs.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def open_filter_inspector(self) -> None:
        self._open_view_inspector(0)

    def open_sort_inspector(self) -> None:
        self._open_view_inspector(1)

    def open_columns_inspector(self) -> None:
        self._open_view_inspector(2)

    def reset_view_inspector(self) -> None:
        self.inspector_filter_panel.set_expression(
            self.initial_state.effective_filter
        )
        self.inspector_sort_panel.set_rules(self.initial_state.sort_rules)
        self.inspector_columns_panel.set_state(self.initial_state.columns)
        self.inspector_columns_panel.set_hide_empty(True)
        self._set_inspector_error("")

    def close_view_inspector(self) -> None:
        self.view_inspector.hide()
        self._inspector_origin_revision = None
        self._set_inspector_error("")

    def apply_view_inspector(self) -> bool:
        """Commit the three typed drafts as one revision-safe view state."""

        if self._inspector_origin_revision != self.latest_state.revision:
            self._set_inspector_error(
                "已应用视图发生变化，请重新打开视图设置后再试。"
            )
            return False
        try:
            expression = self.inspector_filter_panel.expression()
            rules = self.inspector_sort_panel.rules()
            columns = self.inspector_columns_panel.state()
        except (TypeError, ValueError) as exc:
            self._set_inspector_error(str(exc))
            return False
        if columns.widths == self._inspector_widths:
            # Untouched here (a reset changes them): the widths dragged in the
            # table since the panel was opened stay.
            columns = self._columns_with_current_widths(columns)
        duplicate_columns = duplicate_sort_columns(rules)
        if duplicate_columns:
            self.inspector_tabs.setCurrentWidget(self.inspector_sort_panel)
            self.inspector_sort_panel.set_error(
                "每一列只能用于一条排序规则："
                + ", ".join(duplicate_columns)
            )
            return False
        candidate = replace(
            self.latest_state.with_filter(expression),
            sort_rules=rules,
            columns=columns,
        )
        previous_hide_empty = self.hide_empty_columns
        self.hide_empty_columns = self.inspector_columns_panel.hide_empty()
        if not self._commit_state(
            candidate,
            reset_page=True,
            capture_current_widths=False,
        ):
            self.hide_empty_columns = previous_hide_empty
            group_id, condition_id = self._locate_filter_error(
                expression,
                self.error_text,
            )
            if group_id is not None or condition_id is not None:
                self.inspector_tabs.setCurrentWidget(self.inspector_filter_panel)
                self.inspector_filter_panel.set_error(
                    self.error_text,
                    group_id=group_id,
                    condition_id=condition_id,
                )
            else:
                self._set_inspector_error(self.error_text)
            return False
        self.close_view_inspector()
        return True

    def _set_inspector_error(self, message: str) -> None:
        self.inspector_error_label.setText(str(message))
        self.inspector_error_label.setVisible(bool(message))

    def _add_toolbar_action(
        self,
        toolbar: QToolBar,
        text: str,
        shortcut: QKeySequence,
        callback: Callable[[], Any],
        *,
        glyph: str | None = None,
    ) -> QAction:
        action = QAction(text, toolbar)
        if glyph:
            action.setIcon(tool_icon(glyph))
        action.setToolTip(f"{text} ({shortcut.toString(QKeySequence.PortableText)})")
        action.triggered.connect(callback)
        toolbar.addAction(action)
        button = toolbar.widgetForAction(action)
        if isinstance(button, QToolButton):
            button.setAutoRaise(False)
        shortcut_binding = QShortcut(shortcut, self)
        shortcut_binding.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut_binding.activated.connect(action.trigger)
        self._toolbar_shortcuts.append(shortcut_binding)
        return action

    @staticmethod
    def _configure_table(table: QTableView) -> None:
        configure_data_grid(table)
        table.setAlternatingRowColors(True)
        table.setSelectionBehavior(QAbstractItemView.SelectItems)
        table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSortingEnabled(False)
        table.setWordWrap(False)
        table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)

    @staticmethod
    def _set_scroll_value(scrollbar: QScrollBar, value: int) -> None:
        scrollbar.setValue(int(value))

    def _sync_horizontal_scroll_range(self, minimum: int, maximum: int) -> None:
        source = self.table_view.horizontalScrollBar()
        previous = self.horizontal_scrollbar.blockSignals(True)
        try:
            self.horizontal_scrollbar.setRange(int(minimum), int(maximum))
            self.horizontal_scrollbar.setSingleStep(source.singleStep())
            self.horizontal_scrollbar.setPageStep(source.pageStep())
            self.horizontal_scrollbar.setValue(source.value())
        finally:
            self.horizontal_scrollbar.blockSignals(previous)

    def _sync_horizontal_scroll_value_from_view(self, value: int) -> None:
        self._set_scroll_value(self.horizontal_scrollbar, value)

    def _set_main_horizontal_scroll(self, value: int) -> None:
        self._set_scroll_value(self.table_view.horizontalScrollBar(), value)

    def _sync_vertical_scroll_range(self, minimum: int, maximum: int) -> None:
        source = self.table_view.verticalScrollBar()
        previous = self.vertical_scrollbar.blockSignals(True)
        try:
            self.vertical_scrollbar.setRange(int(minimum), int(maximum))
            self.vertical_scrollbar.setSingleStep(source.singleStep())
            self.vertical_scrollbar.setPageStep(source.pageStep())
            self.vertical_scrollbar.setValue(source.value())
        finally:
            self.vertical_scrollbar.blockSignals(previous)
        self._set_scroll_value(
            self.pinned_view.verticalScrollBar(),
            source.value(),
        )

    def _sync_vertical_scroll_value_from_view(self, value: int) -> None:
        self._set_scroll_value(self.vertical_scrollbar, value)
        self._set_scroll_value(self.table_view.verticalScrollBar(), value)
        self._set_scroll_value(self.pinned_view.verticalScrollBar(), value)

    def _set_shared_vertical_scroll(self, value: int) -> None:
        self._set_scroll_value(self.table_view.verticalScrollBar(), value)
        self._set_scroll_value(self.pinned_view.verticalScrollBar(), value)

    def _refresh_external_scrollbars(self) -> None:
        self._update_pinned_view_width()
        horizontal = self.table_view.horizontalScrollBar()
        vertical = self.table_view.verticalScrollBar()
        self._sync_horizontal_scroll_range(
            horizontal.minimum(),
            horizontal.maximum(),
        )
        self._sync_vertical_scroll_range(
            vertical.minimum(),
            vertical.maximum(),
        )
        self.scrollbar_corner.setFixedSize(
            self.vertical_scrollbar.sizeHint().width(),
            self.horizontal_scrollbar.sizeHint().height(),
        )

    def event(self, event: QEvent) -> bool:
        handled = super().event(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.StyleChange,
            QEvent.Type.ScreenChangeInternal,
        ) and hasattr(self, "table_surface"):
            self._schedule_pinned_width_update()
            self._schedule_external_scrollbar_refresh()
        return handled

    def eventFilter(self, watched: object, event: QEvent) -> bool:
        if (
            watched is getattr(self, "table_surface", None)
            and event.type() == QEvent.Type.Resize
        ):
            self._schedule_pinned_width_update()
            self._schedule_external_scrollbar_refresh()
        if (
            event.type() == QEvent.Type.Resize
            and watched in getattr(self, "_fit_viewports", ())
        ):
            self._fit_uncovered_columns()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "table_surface"):
            self._schedule_pinned_width_update()
            self._schedule_external_scrollbar_refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if hasattr(self, "table_surface"):
            self._schedule_pinned_width_update()
            self._schedule_external_scrollbar_refresh()

    def _schedule_pinned_width_update(self) -> None:
        if self._pinned_width_update_pending:
            return
        self._pinned_width_update_pending = True
        self._pinned_width_timer.start(0)

    def _schedule_external_scrollbar_refresh(self) -> None:
        if not self._scroll_refresh_timer.isActive():
            self._scroll_refresh_timer.start(0)

    def _apply_scheduled_pinned_width_update(self) -> None:
        self._pinned_width_update_pending = False
        self._update_pinned_view_width()

    def _pinned_content_width(self) -> int:
        """Return the current metric-derived width of all pinned sections."""

        columns = self.table_model.column_names()
        pinned = set(self.applied_state.columns.pinned)
        header = self.pinned_view.horizontalHeader()
        sections_width = sum(
            header.sectionSize(section)
            for section, column in enumerate(columns)
            if column in pinned and not header.isSectionHidden(section)
        )
        return (
            sections_width
            + self.pinned_view.verticalHeader().width()
            + 2 * self.pinned_view.frameWidth()
        )

    def _update_pinned_view_width(self) -> None:
        if not self.pinned_view.isVisibleTo(self):
            return
        available_width = max(0, self.table_surface.contentsRect().width())
        cap = int(available_width * self.PINNED_SURFACE_FRACTION)
        target = min(self._pinned_content_width(), cap)
        if self.pinned_view.width() != target:
            self.pinned_view.setFixedWidth(target)
            layout = self.table_surface.layout()
            layout.invalidate()
            layout.activate()
            self._schedule_external_scrollbar_refresh()

    @property
    def error_text(self) -> str:
        return self.error_label.text()

    def show_error(self, message: str) -> None:
        """Show a message from outside the page in its error line ("" clears)."""

        self._set_error(message)

    @property
    def latest_state(self) -> TableViewState:
        """What the user asked for last, also while a query for it still runs.

        A change starts from here: built on ``applied_state`` it would undo
        the one that is on its way.
        """

        return self._pending_state if self._pending_state is not None else self.applied_state

    @property
    def filter_count(self) -> int:
        return len(self.applied_state.conditions)

    def blank_filtered_columns(self) -> frozenset[str]:
        """Shown columns that are blank in every row the applied filter shows.

        Empty without a filter, or when the filter shows no rows. easyqcid,
        pinned columns and columns a filter condition uses are never listed.
        A commit that ran in the background brings its answer with the result
        (see _query_state); a synchronous commit, or a replaced service, asks
        for it here.
        """

        visible = self.applied_state.columns.visible_columns
        cache = self._empty_columns_cache
        if cache is not None and cache[0] is self.result and cache[1] == visible:
            return cache[2]
        blank = _blank_columns_of(self.service, self.applied_state, self.result)
        self._empty_columns_cache = (self.result, visible, blank)
        return blank

    def hidden_empty_columns(self) -> frozenset[str]:
        """The blank filtered columns that are not shown (option on)."""

        return self.blank_filtered_columns() if self.hide_empty_columns else frozenset()

    def shown_columns(self) -> tuple[str, ...]:
        """The columns on screen and in exports, in order."""

        visible = self.applied_state.columns.visible_columns
        hidden = self.hidden_empty_columns()
        if not hidden:
            return visible
        return tuple(column for column in visible if column not in hidden)

    def _columns_status_text(self) -> str:
        shown = len(self.shown_columns())
        total = len(self.applied_state.columns.order)
        emptied = len(self.hidden_empty_columns())
        if emptied:
            return self._ui_text(f"列 {shown}/{total}（{emptied} 列筛选后为空，未显示）")
        return self._ui_text(f"列 {shown}/{total}")

    @property
    def applied_chip_texts(self) -> tuple[str, ...]:
        return tuple(self._condition_summary(condition) for condition in self.applied_state.conditions)

    @property
    def visible_range(self) -> tuple[int, int]:
        """First and last row of the shown result (every row is scrollable)."""

        if not self.result.matched_total:
            return (0, 0)
        return (1, self.result.matched_total)

    def _close_open_dialogs(self, *, keep: tuple[str, ...] = ()) -> None:
        for attribute in (
            "filter_dialog",
            "sort_dialog",
            "columns_dialog",
            "derived_column_dialog",
            "delete_rows_dialog",
            "delete_columns_dialog",
            "rename_column_dialog",
        ):
            if attribute in keep:
                continue
            dialog = getattr(self, attribute)
            if dialog is not None:
                dialog.reject()
                setattr(self, attribute, None)

    @staticmethod
    def _validate_row_key_columns(
        columns: tuple[str, ...],
        service: TableViewService,
    ) -> tuple[str, ...]:
        if not isinstance(columns, tuple) or not columns:
            raise TypeError("row_key_columns must be a non-empty tuple")
        if any(not isinstance(column, str) or not column for column in columns):
            raise ValueError("row_key_columns must contain non-empty strings")
        if len(set(columns)) != len(columns):
            raise ValueError("row_key_columns cannot contain duplicates")
        if columns[0] != "easyqcid":
            raise ValueError("row_key_columns must start with easyqcid")
        available = {profile.name for profile in service.profiles}
        missing = [column for column in columns if column not in available]
        if missing:
            raise ValueError(f"row_key_columns are missing from the table: {missing}")
        return columns

    def set_row_key_columns(self, columns: tuple[str, ...]) -> None:
        """Select the exact source-row identity used by QC row actions."""

        self.row_key_columns = self._validate_row_key_columns(
            columns,
            self.service,
        )

    def capture_state(self) -> TableViewState:
        """Return the applied state with the table's current visual widths."""

        return replace(
            self.latest_state,
            columns=self._columns_with_current_widths(
                self.latest_state.columns
            ),
        )

    def _selected_identity(self) -> str:
        if self.selected_source_position is None:
            return ""
        position = self.service.find_result_position(
            self.result,
            self.selected_source_position,
        )
        if position is None:
            return ""
        try:
            window = self.service.get_window(
                self.result,
                position,
                1,
                columns=("easyqcid",),
            )
        except TableViewError:
            return ""
        value = window.dataframe.iloc[0]["easyqcid"]
        return "" if pd.isna(value) else str(value).strip()

    @staticmethod
    def _compatible_state(
        previous: TableViewState,
        service: TableViewService,
    ) -> TableViewState:
        default = service.default_state(page_size=previous.page_size)
        available = set(default.columns.order)
        required_pinned = tuple(default.columns.pinned)
        pinned = required_pinned + tuple(
            column
            for column in previous.columns.order
            if column in previous.columns.pinned
            and column in available
            and column not in required_pinned
        )
        retained = [
            column
            for column in previous.columns.order
            if column in available and column not in pinned
        ]
        appended = [
            column
            for column in default.columns.order
            if column not in retained and column not in pinned
        ]
        order = pinned + tuple(retained + appended)
        hidden = tuple(
            column
            for column in previous.columns.hidden
            if column in available and column not in pinned
        ) + tuple(
            # New columns are shown or hidden as in the table's default view.
            column
            for column in appended
            if column in default.columns.hidden and column not in previous.columns.order
        )
        widths = tuple(
            (column, width)
            for column, width in previous.columns.widths
            if column in available
        )
        expression = previous.effective_filter
        compatible_groups: list[FilterGroup] = []
        for group in expression.groups:
            conditions = tuple(
                condition
                for condition in group.conditions
                if _condition_columns_available(condition, available)
            )
            if conditions:
                compatible_groups.append(
                    FilterGroup(group.group_id, group.join, conditions)
                )
        return TableViewState(
            columns=ColumnViewState(
                order=order,
                hidden=hidden,
                widths=widths,
                pinned=pinned,
            ),
            filter=FilterExpression(
                expression.group_join,
                tuple(compatible_groups),
            ),
            sort_rules=tuple(
                rule
                for rule in previous.sort_rules
                if _sort_rule_columns_available(rule, available)
            ),
            density=previous.density,
            page_size=previous.page_size,
            revision=previous.revision + 1,
        )

    def replace_service(
        self,
        service: TableViewService,
        *,
        preserve_state: bool,
        preferred_state: TableViewState | None = None,
        preserve_selection: bool = True,
    ) -> None:
        """Atomically replace a prepared source and retain compatible view state.

        A refresh (``preserve_state``) leaves open windows, what is typed in
        them and a running export alone where the columns they offer are still
        there; what they do is computed on the table of that moment.
        """

        if not isinstance(service, TableViewService):
            raise TypeError("replace_service requires TableViewService")
        if preferred_state is not None and not isinstance(
            preferred_state,
            TableViewState,
        ):
            raise TypeError("preferred_state must be a TableViewState or None")
        previous_identity = self._selected_identity()
        previous_source_position = self.selected_source_position
        previous = self.capture_state()
        if preserve_state and self._renamed_view_state is not None:
            previous = self._renamed_view_state
        self._renamed_view_state = None
        old_columns = [profile.name for profile in self.service.profiles]
        new_columns = [profile.name for profile in service.profiles]
        same_columns = preserve_state and old_columns == new_columns
        keep: tuple[str, ...] = ()
        if preserve_state and set(old_columns) <= set(new_columns):
            keep = (
                "derived_column_dialog", "delete_rows_dialog",
                "delete_columns_dialog", "rename_column_dialog",
            )
        if same_columns:
            keep += ("filter_dialog", "sort_dialog", "columns_dialog")
        self._close_open_dialogs(keep=keep)
        keep_inspector = (
            same_columns
            and not self.view_inspector.isHidden()
            and self._inspector_origin_revision == self.latest_state.revision
        )
        if not keep_inspector:
            self.close_view_inspector()
        self.task_controller.cancel()
        if not preserve_state:
            if self._export_cancel_event is not None:
                self._export_cancel_event.set()
            self.export_task_controller.cancel()
            self._clear_export_request()
            self.last_export_receipt = None
            self.export_status_label.setText("")
        self._pending_state = None
        self._pending_reset_page = False
        if self.active_row_context_menu is not None:
            self.active_row_context_menu.close()
            self.active_row_context_menu.deleteLater()
            self.active_row_context_menu = None
        self.service = service
        self._auto_column_widths = {}
        self._header_only_widths = {}
        self.export_service = TableExportService(service)
        source_state = preferred_state or previous
        self.initial_state = service.default_state(page_size=source_state.page_size)
        candidate = (
            self._compatible_state(source_state, service)
            if preserve_state or preferred_state is not None
            else self.initial_state
        )
        kept = {condition.condition_id for condition in candidate.conditions}
        lost = [
            self._condition_summary(condition)
            for condition in source_state.conditions
            if condition.enabled and condition.condition_id not in kept
        ] if candidate is not self.initial_state else []
        # More rows are shown than before: never without saying why.
        dropped = f"筛选用到的列已经不在表里，去掉了这些条件：{'、'.join(lost)}" if lost else ""
        try:
            next_result = service.apply_state(candidate)
        except TableViewError as exc:
            # The filter or sorting does not work on this data: say so, and
            # keep the columns as they were set.
            dropped = f"原来的筛选和排序用不了，已经去掉：{exc}"
            candidate = replace(candidate, conditions=(), filter=None, sort_rules=())
            next_result = service.apply_state(candidate)
        self.applied_state = candidate
        self.draft_state = None
        self.result = next_result
        if keep_inspector:
            self._inspector_origin_revision = candidate.revision
        else:
            self._rebuild_inspector_panels()
        self.selected_source_position = None
        self.selection_outside_view = False
        self._render_result()
        if preserve_selection and previous_identity:
            try:
                position = service.find_identity(self.result, previous_identity)
            except QcIdentityError:
                position = None
            if position is not None:
                self.selected_source_position = int(self.result.source_positions[position])
                self._render_result(scroll_to_selection=True)
            elif previous_source_position is not None:
                self.selected_source_position = previous_source_position
                self.selection_outside_view = True
                self._update_status()
        self._sync_derive_filter_warning()
        if dropped:
            self._set_error(dropped)

    def open_filter_dialog(self) -> FilterDialog:
        """Open one non-blocking modal draft over the current applied filter."""

        if self.filter_dialog is not None and self.filter_dialog.isVisible():
            self.filter_dialog.raise_()
            self.filter_dialog.activateWindow()
            return self.filter_dialog
        dialog = FilterDialog(
            self.service.profiles,
            self.latest_state.effective_filter,
            self,
        )
        dialog.applyRequested.connect(
            lambda expression, current=dialog: self._apply_filter_from_dialog(
                current,
                expression,
            )
        )
        dialog.finished.connect(
            lambda _result, current=dialog: self._filter_dialog_finished(current)
        )
        self.filter_dialog = dialog
        show_window(dialog)
        return dialog

    def _filter_dialog_finished(self, dialog: FilterDialog) -> None:
        if self.filter_dialog is dialog:
            self.filter_dialog = None

    def open_sort_dialog(self) -> SortDialog:
        """Open one non-blocking modal draft over the applied sort rules."""

        if self.sort_dialog is not None and self.sort_dialog.isVisible():
            self.sort_dialog.raise_()
            self.sort_dialog.activateWindow()
            return self.sort_dialog
        dialog = SortDialog(
            self.latest_state.columns.order,
            self.latest_state.sort_rules,
            self,
        )
        dialog.applyRequested.connect(
            lambda rules, current=dialog: self._apply_sort_from_dialog(
                current,
                rules,
            )
        )
        dialog.finished.connect(
            lambda _result, current=dialog: self._sort_dialog_finished(current)
        )
        self.sort_dialog = dialog
        show_window(dialog)
        return dialog

    def _sort_dialog_finished(self, dialog: SortDialog) -> None:
        if self.sort_dialog is dialog:
            self.sort_dialog = None

    def _apply_sort_from_dialog(self, dialog: SortDialog, rules: object) -> None:
        if not isinstance(rules, tuple) or not all(
            isinstance(rule, SortRule) for rule in rules
        ):
            dialog.set_error("排序窗口返回了无效草稿")
            return
        if not self.apply_sort_rules(rules):
            dialog.set_error(self.error_text)
            return
        dialog.complete_apply()

    def open_columns_dialog(self) -> ColumnsDialog:
        """Open one non-blocking modal draft over the applied column layout."""

        if self.columns_dialog is not None and self.columns_dialog.isVisible():
            self.columns_dialog.raise_()
            self.columns_dialog.activateWindow()
            return self.columns_dialog
        dialog = ColumnsDialog(
            self._columns_with_current_widths(self.latest_state.columns),
            self.initial_state.columns,
            self,
            language=self.language,
        )
        dialog.editor.set_hide_empty(self.hide_empty_columns)
        dialog.editor.set_empty_columns(self.blank_filtered_columns())
        dialog.applyRequested.connect(
            lambda columns, current=dialog: self._apply_columns_from_dialog(
                current,
                columns,
            )
        )
        dialog.finished.connect(
            lambda _result, current=dialog: self._columns_dialog_finished(current)
        )
        self.columns_dialog = dialog
        show_window(dialog)
        return dialog

    def _columns_dialog_finished(self, dialog: ColumnsDialog) -> None:
        if self.columns_dialog is dialog:
            self.columns_dialog = None

    def _apply_columns_from_dialog(
        self,
        dialog: ColumnsDialog,
        columns: object,
    ) -> None:
        if not isinstance(columns, ColumnViewState):
            dialog.set_error("列设置窗口返回了无效草稿")
            return
        previous_hide_empty = self.hide_empty_columns
        self.hide_empty_columns = dialog.editor.hide_empty()
        if not self.apply_column_state(columns):
            self.hide_empty_columns = previous_hide_empty
            dialog.set_error(self.error_text)
            return
        dialog.complete_apply()

    @property
    def derive_busy(self) -> bool:
        return self._derive_busy

    def set_derive_column_enabled(self, enabled: bool) -> None:
        if self.derive_action is not None:
            self.derive_action.setEnabled(bool(enabled) and not self._derive_busy)

    def change_result_column(
        self, column: ResultColumn, frame: pd.DataFrame, rows: FilteredRows | None
    ) -> DerivedColumnDialog | None:
        """Open the window on a column of the results table, to change it.

        ``frame`` has the columns it may use, ``rows`` those its filter chooses.
        """

        return self._open_derive_dialog(column, frame, rows)

    def open_derived_column_dialog(self) -> DerivedColumnDialog | None:
        """Open the window that computes a new column over this table."""

        return self._open_derive_dialog(None, None, None)

    def _open_derive_dialog(
        self,
        editing: ResultColumn | None,
        preview_source: pd.DataFrame | None,
        filtered_rows: FilteredRows | None,
    ) -> DerivedColumnDialog | None:

        if self.derive_column_callback is None:
            self._set_error("当前表格不能写入新增列")
            return None
        if (
            self.derived_column_dialog is not None
            and self.derived_column_dialog.isVisible()
        ):
            self.derived_column_dialog.raise_()
            self.derived_column_dialog.activateWindow()
            return self.derived_column_dialog
        try:
            if preview_source is not None:
                pass
            elif self.derive_preview_source is not None:
                preview_source = self.derive_preview_source()
                if not isinstance(preview_source, pd.DataFrame):
                    raise TypeError("新增列预览来源必须是表格")
            else:
                # The whole table, in source order: previews cover every row.
                preview_source = self.service.source_frame()
            python = (
                self.python_tab_factory()
                if self.python_tab_factory is not None
                else None
            )
            results = self.results_target(editing) if self.results_target is not None else None
            # The rows of a column's own filter do not follow the table's.
            follows_table = filtered_rows is None
            if follows_table:
                filtered_rows = self.derive_filtered_rows()
        except Exception as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)
            return None
        dialog = DerivedColumnDialog(
            preview_source,
            self.derive_column_callback,
            self,
            row_count=self.service.source_total,
            existing_columns=self._own_columns(),
            assignment_handler=self.rater_assignment_callback,
            allow_overwrite=True,
            python=python,
            filtered_rows=filtered_rows,
            score_options=(
                self.score_options([str(name) for name in preview_source.columns])
                if self.score_options is not None
                else None
            ),
            results=results,
        )
        self._derive_opened_rows = filtered_rows if follows_table else None
        dialog.busyChanged.connect(self._set_derive_busy)
        dialog.columnCommitted.connect(self._derived_column_committed)
        dialog.finished.connect(
            lambda _result, current=dialog: self._derived_column_dialog_finished(
                current
            )
        )
        self.derived_column_dialog = dialog
        self._set_error("")
        show_window(dialog)
        return dialog

    @Slot(bool)
    def _set_derive_busy(self, busy: bool) -> None:
        next_busy = bool(busy)
        if self._derive_busy == next_busy:
            return
        self._derive_busy = next_busy
        if self.derive_action is not None:
            self.derive_action.setEnabled(not next_busy)
        self._update_data_mutation_actions()
        self.deriveBusyChanged.emit(next_busy)

    @Slot(str)
    def _derived_column_committed(self, name: str) -> None:
        self.derive_status_label.setText(f"已生成列：{name}")
        self._set_error("")
        self.reveal_column(name)
        if self.on_derived_column_committed is None:
            return
        try:
            self.on_derived_column_committed(name)
        except Exception as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)

    def _derived_column_dialog_finished(
        self,
        dialog: DerivedColumnDialog,
    ) -> None:
        if self.derived_column_dialog is dialog:
            self.derived_column_dialog = None
            self._derive_opened_rows = None
        dialog.release()

    def derive_filtered_rows(self) -> FilteredRows | None:
        """The rows the applied filter shows, by easyqcid ("只计算筛选出的行").

        None when the table has no easyqcid column. A long results table
        shows one easyqcid in several rows; ``view_rows`` counts table rows.
        """

        if "easyqcid" not in {profile.name for profile in self.service.profiles}:
            return None
        if self.filter_count == 0:
            return FilteredRows(active=False)
        matched = self.result.matched_total
        if matched == 0:
            return FilteredRows(active=True)
        window = self.service.get_window(
            self.result, 0, limit=matched, columns=("easyqcid",)
        )
        identities = tuple(
            str(value).strip()
            for value in window.dataframe["easyqcid"].tolist()
            if not pd.isna(value) and str(value).strip()
        )
        return FilteredRows(
            active=True,
            easyqcids=identities,
            view_rows=matched,
            filter=self.applied_state.effective_filter,
        )

    def _sync_derive_filter_warning(self) -> None:
        """Tell an open new-column window when the filtered rows changed."""

        dialog = getattr(self, "derived_column_dialog", None)
        opened = getattr(self, "_derive_opened_rows", None)
        if dialog is None or opened is None:
            return
        try:
            current = self.derive_filtered_rows()
        except Exception:  # noqa: BLE001 - a warning only; never block the table
            current = None
        changed = (
            current is None
            or current.active != opened.active
            or set(current.easyqcids) != set(opened.easyqcids)
        )
        dialog.set_filter_changed(changed)

    def _apply_filter_from_dialog(
        self,
        dialog: FilterDialog,
        expression: object,
    ) -> None:
        if not isinstance(expression, FilterExpression):
            dialog.set_error("筛选窗口返回了无效草稿")
            return
        candidate = self.latest_state.with_filter(expression)
        if not self._commit_state(candidate, reset_page=True):
            group_id, condition_id = self._locate_filter_error(
                expression,
                self.error_text,
            )
            dialog.set_error(
                self.error_text,
                group_id=group_id,
                condition_id=condition_id,
            )
            return
        dialog.complete_apply()

    def _locate_filter_error(
        self,
        expression: FilterExpression,
        message: str,
    ) -> tuple[str | None, str | None]:
        for group in expression.groups:
            if group.group_id in message:
                for condition in group.conditions:
                    if condition.condition_id in message:
                        return group.group_id, condition.condition_id
                return group.group_id, None
        for group in expression.groups:
            for condition in group.conditions:
                probe = FilterExpression(
                    "all",
                    (FilterGroup(group.group_id, "all", (condition,)),),
                )
                try:
                    self.service.validate_state(self.latest_state.with_filter(probe))
                except TableViewError:
                    return group.group_id, condition.condition_id
        return None, None

    def begin_filter_edit(self) -> None:
        if self.draft_state is None:
            self.draft_state = replace(self.latest_state)

    def set_filter_draft(self, conditions: tuple[FilterCondition, ...]) -> None:
        if self.draft_state is None:
            self.begin_filter_edit()
        self.draft_state = self.draft_state.with_conditions(tuple(conditions))

    def cancel_filter_draft(self) -> None:
        self.draft_state = None

    def apply_filter_draft(self) -> bool:
        if self.draft_state is None:
            self.begin_filter_edit()
        candidate = self.draft_state
        if not self._commit_state(candidate, reset_page=True):
            return False
        self.draft_state = None
        return True

    def remove_applied_condition(self, condition_id: str) -> bool:
        expression = self.latest_state.effective_filter
        removed = False
        groups: list[FilterGroup] = []
        for group in expression.groups:
            conditions = tuple(
                condition
                for condition in group.conditions
                if condition.condition_id != condition_id
            )
            removed = removed or len(conditions) != len(group.conditions)
            if conditions:
                groups.append(FilterGroup(group.group_id, group.join, conditions))
        if not removed:
            return False
        return self._commit_state(
            self.latest_state.with_filter(
                FilterExpression(expression.group_join, tuple(groups))
            ),
            reset_page=True,
        )

    def apply_sort_rules(self, rules: tuple[SortRule, ...]) -> bool:
        return self._commit_state(
            replace(self.latest_state, sort_rules=tuple(rules)),
            reset_page=True,
        )

    def cycle_header_sort(self, column: str, *, additive: bool = False) -> bool:
        rules = list(self.latest_state.sort_rules)
        index = next((i for i, rule in enumerate(rules) if rule.column == column), None)
        if not additive:
            if index == 0 and rules[0].ascending:
                candidate = (SortRule(column, False),)
            elif index == 0:
                candidate = ()
            else:
                candidate = (SortRule(column, True),)
        elif index is None:
            candidate = tuple(rules + [SortRule(column, True)])
        elif rules[index].ascending:
            rules[index] = SortRule(column, False)
            candidate = tuple(rules)
        else:
            rules.pop(index)
            candidate = tuple(rules)
        return self.apply_sort_rules(candidate)

    def _header_clicked(self, section: int) -> None:
        columns = self.table_model.column_names()
        if 0 <= section < len(columns):
            additive = bool(Qt.KeyboardModifier.ShiftModifier & QApplication.keyboardModifiers())
            self.cycle_header_sort(str(columns[section]), additive=additive)

    @Slot(int, int, int)
    def _header_moved(self, _logical: int, old: int, new: int) -> None:
        if not self._header_restoring:
            # Qt is still handling the release: change the table afterwards.
            QTimer.singleShot(0, self, lambda: self._finish_header_move(old, new))

    def _finish_header_move(self, old: int, new: int) -> None:
        """Put the header back and store the order: the view keeps none itself."""

        self._header_restoring = True
        try:
            self.table_view.horizontalHeader().moveSection(new, old)
        finally:
            self._header_restoring = False
        shown = [str(column) for column in self.table_model.column_names()]
        column = shown.pop(old)
        shown.insert(new, column)
        columns = self.latest_state.columns
        order = [name for name in columns.order if name != column]
        # Beside its new neighbour: columns that are not shown stay in place.
        if new + 1 < len(shown):
            place = order.index(shown[new + 1])
        else:
            place = order.index(shown[new - 1]) + 1
        order.insert(max(place, len(columns.pinned)), column)
        self.apply_column_state(replace(columns, order=tuple(order)))

    def apply_column_state(self, columns: ColumnViewState) -> bool:
        current_widths = dict(
            self._columns_with_current_widths(self.latest_state.columns).widths
        )
        current_widths.update(dict(columns.widths))
        columns = replace(
            columns,
            widths=tuple(
                (column, current_widths[column])
                for column in columns.order
                if column in current_widths
            ),
        )
        return self._commit_state(
            replace(self.latest_state, columns=columns),
            reset_page=False,
            capture_current_widths=False,
        )

    def _choose_export_destination(self) -> None:
        destination, _selected_filter = QFileDialog.getSaveFileName(
            self,
            translate_ui_text("导出当前表格视图"),
            self.EXPORT_NAME,
            translate_ui_text("CSV 文件 (*.csv)"),
        )
        if not destination:
            return
        output = Path(destination)
        if output.suffix.casefold() != ".csv":
            # CSV is what is written: a name without an ending opens in no
            # program, and Excel refuses CSV text in a file named .xlsx.
            output = output.with_name(f"{output.name}.csv")
            if output.exists():  # the file window asked about the other name
                self._set_error(
                    f"{output.name} 已经存在，没有覆盖；要覆盖它，请写出完整的文件名"
                )
                return
        self.start_export(output)

    def start_export(
        self,
        destination: str | Path,
        *,
        chunk_size: int = DEFAULT_EXPORT_CHUNK_ROWS,
    ) -> bool:
        """Submit one captured applied-result export without blocking Qt."""

        if self.export_task_controller.busy:
            self._set_error("表格导出任务仍在运行")
            return False
        try:
            output_path = Path(destination)
        except TypeError:
            self._set_error("导出位置必须是文件路径")
            return False
        token = Event()
        revision = self.result.state.revision
        result = self.result
        columns = self.shown_columns()
        exporter = self.export_service
        record = (
            self.export_recorder(result.state) if self.export_recorder is not None else None
        )

        def export() -> ExportReceipt:
            receipt = exporter.export_applied_csv(
                result,
                columns,
                output_path,
                token,
                lambda completed, total: self.exportProgress.emit(
                    revision,
                    completed,
                    total,
                ),
                chunk_size=chunk_size,
            )
            if record is not None:
                record(receipt)
            return receipt

        self._export_cancel_event = token
        self._export_revision = revision
        self.last_export_receipt = None
        self.export_status_label.setText(
            f"正在导出 0 / {result.matched_total:,} 行…"
        )
        self._set_error("")
        self.export_task_controller.submit(revision, export)
        return True

    def cancel_export(self) -> bool:
        """Request cooperative cancellation of the current chunked export."""

        if not self.export_task_controller.busy or self._export_cancel_event is None:
            return False
        self._export_cancel_event.set()
        self.export_status_label.setText("正在取消导出…")
        self.cancel_export_action.setEnabled(False)
        return True

    @Slot(int, int, int)
    def _update_export_progress(
        self,
        revision: int,
        completed: int,
        total: int,
    ) -> None:
        if revision != self._export_revision:
            return
        self.export_status_label.setText(
            f"正在导出 {completed:,} / {total:,} 行…"
        )

    @Slot(int, object)
    def _accept_export_result(self, revision: int, result: object) -> None:
        if revision != self._export_revision:
            return
        if not isinstance(result, ExportReceipt):
            self._handle_export_error(
                revision,
                TableExportError("后台表格导出任务返回了无效回执"),
            )
            return
        self.last_export_receipt = result
        self.export_status_label.setText(
            f"已导出 {result.rows:,} 行 · {result.destination.name}"
        )
        self._set_error("")
        self._clear_export_request()

    @Slot(int, object)
    def _handle_export_error(self, revision: int, error: object) -> None:
        if revision != self._export_revision:
            return
        if isinstance(error, TableExportCancelled):
            self.export_status_label.setText("导出已取消")
            self._set_error("")
        else:
            message = str(error).strip() or type(error).__name__
            self.export_status_label.setText("导出失败")
            self._set_error(message)
        self._clear_export_request()

    @Slot(bool)
    def _set_export_busy(self, busy: bool) -> None:
        self.export_action.setEnabled(not busy)
        self.cancel_export_action.setVisible(busy)
        self.cancel_export_action.setEnabled(busy)

    def _clear_export_request(self) -> None:
        self._export_cancel_event = None
        self._export_revision = None

    def find_identity_exact(self, identity: str | None = None) -> bool:
        query = (self.find_edit.text() if identity is None else identity).strip()
        if not query:
            self._set_error("请输入精确的 easyqcid")
            return False
        try:
            result_position = self.service.find_identity(self.result, query)
        except QcIdentityError:
            self._set_error("当前结果中没有 easyqcid 列")
            return False
        if result_position is None:
            self._set_error(f"没有匹配的 easyqcid：{query}")
            return False
        self.selected_source_position = int(self.result.source_positions[result_position])
        self._set_error("")
        self._render_result(scroll_to_selection=True)
        return True

    def select_source_position(self, source_position: int) -> bool:
        source_position = int(source_position)
        result_position = self.service.find_result_position(
            self.result,
            source_position,
        )
        if result_position is None:
            self.selected_source_position = source_position
            self.selection_outside_view = True
            self.table_view.clearSelection()
            self._update_status()
            return False
        self.selected_source_position = source_position
        self._render_result(scroll_to_selection=True)
        return self.table_view.selectionModel().hasSelection()

    def _selection_changed(self, *_args: Any) -> None:
        if self._rendering:
            return
        # Never expand the selection into per-cell indexes: a select-all on a
        # large table would freeze the interface for minutes. The selection
        # model answers the same questions from its ranges.
        selection_model = self.table_view.selectionModel()
        if not selection_model.hasSelection():
            if self.selected_source_position is not None and not self.selection_outside_view:
                self.selected_source_position = None
                self._update_status()
            return
        current = self.table_view.currentIndex()
        if selection_model.isSelected(current):
            index = current
        else:
            index = selection_model.selection()[0].topLeft()
        reference = self.table_model.row_reference(index.row())
        self.selected_source_position = reference.source_position
        self.selection_outside_view = False
        self._set_error("")
        self._update_status()

    def set_data_mutation_enabled(self, enabled: bool) -> None:
        """Enable authoritative list deletion only for a current safe context."""

        self._data_mutation_enabled = bool(enabled)
        self._update_data_mutation_actions()

    def _update_data_mutation_actions(self) -> None:
        enabled = (
            self._data_mutation_enabled
            and not self._derive_busy
            and not self.task_controller.busy
            and not self.mutation_task_controller.busy
        )
        has_deletable_columns = any(
            column not in self.protected_delete_columns
            for column in self._own_columns()
        )
        if self.delete_rows_action is not None:
            self.delete_rows_action.setEnabled(enabled and self.service.source_total > 0)
        if self.delete_columns_action is not None:
            self.delete_columns_action.setEnabled(enabled and has_deletable_columns)
        if self.rename_column_action is not None:
            self.rename_column_action.setEnabled(enabled and bool(self._renamable_columns()))

    def _own_columns(self) -> tuple[str, ...]:
        """The columns stored in the list, without the ratings shown beside them."""

        if self.list_columns is not None:
            return tuple(str(name) for name in self.list_columns())
        return tuple(str(profile.name) for profile in self.service.profiles)

    def _renamable_columns(self) -> tuple[str, ...]:
        return tuple(name for name in self._own_columns() if name != "easyqcid")

    def open_rename_column_dialog(self) -> RenameColumnDialog | None:
        if self.rename_column_action is None or not self.rename_column_action.isEnabled():
            return None
        if self.rename_column_dialog is not None:
            self.rename_column_dialog.raise_()
            return self.rename_column_dialog
        columns = tuple(profile.name for profile in self.service.profiles)
        allowed = set(self._renamable_columns())
        dialog = RenameColumnDialog(columns, self,
            protected_columns=tuple(name for name in columns if name not in allowed),
            language=self.language)
        self.rename_column_dialog = dialog
        service = self.service

        def apply_rename(old: str, new: str) -> None:
            if self.service is not service or not self._data_mutation_enabled or old not in self._renamable_columns():
                dialog.set_error("名单已变化，请重新打开重命名列")
                return
            if not self._submit_data_mutation("rename", (old, new), dialog,
                lambda: self.rename_column_callback(old, new)):
                dialog.set_error(self.error_text)

        dialog.renameRequested.connect(apply_rename)
        dialog.finished.connect(lambda _result: setattr(self, "rename_column_dialog", None))
        show_window(dialog)
        return dialog

    def open_delete_rows_dialog(self) -> DeleteRowsDialog | None:
        """Open a filter-backed deletion draft over the complete source list."""

        if self.delete_rows_callback is None or not self._data_mutation_enabled:
            self._set_error("当前表格不能删除名单行")
            return None
        if self.mutation_task_controller.busy:
            self._set_error("另一项名单删除任务仍在运行")
            return None
        if self.service.source_total <= 0:
            self._set_error("当前没有可维护的质控总名单")
            return None
        if self.delete_rows_dialog is not None and self.delete_rows_dialog.isVisible():
            self.delete_rows_dialog.raise_()
            self.delete_rows_dialog.activateWindow()
            return self.delete_rows_dialog
        dialog = DeleteRowsDialog(
            self.service.profiles,
            self.applied_state.effective_filter,
            self,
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
        self._set_error("")
        show_window(dialog)
        return dialog

    def _delete_rows_dialog_finished(self, dialog: DeleteRowsDialog) -> None:
        if self.delete_rows_dialog is dialog:
            self.delete_rows_dialog = None

    def _identities_for_delete_filter(
        self,
        expression: FilterExpression,
    ) -> tuple[str, ...]:
        if not isinstance(expression, FilterExpression):
            raise TypeError("删除行窗口返回了无效条件")
        if not expression.groups:
            raise TableViewError("至少添加一个删除条件")
        state = self.service.default_state(
            page_size=self.applied_state.page_size
        ).with_filter(expression)
        result = self.service.apply_state(state)
        if not result.matched_total:
            raise TableViewError("删除条件没有匹配任何质控总名单行")
        return SelectedRows(self.service.validate_qc_identities(result), expression)

    def _delete_rows_from_dialog(
        self,
        dialog: DeleteRowsDialog,
        expression: object,
    ) -> None:
        try:
            identities = self._identities_for_delete_filter(expression)
        except (ArithmeticError, RuntimeError, TypeError, ValueError) as exc:
            dialog.set_error(str(exc).strip() or type(exc).__name__)
            return
        question = (
            f"将从质控总名单删除 {len(identities):,} 行。\n"
            "现有评分记录不会被删除。是否继续？"
        )
        response = QMessageBox.question(
            self,
            self._ui_text("确认删除"),
            self._ui_text(question),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if response != QMessageBox.Yes:
            dialog.set_error("")
            return
        if not self._submit_data_mutation(
            "rows",
            identities,
            dialog,
            lambda: self.delete_rows_callback(identities),
        ):
            dialog.set_error(self.error_text)

    def open_delete_columns_dialog(self) -> DeleteColumnsDialog | None:
        """Open a searchable multi-column deletion draft over the source schema."""

        if self.delete_columns_callback is None or not self._data_mutation_enabled:
            self._set_error("当前表格不能删除名单列")
            return None
        if self.mutation_task_controller.busy:
            self._set_error("另一项名单删除任务仍在运行")
            return None
        columns = self._own_columns()
        deletable = tuple(
            column
            for column in columns
            if column not in self.protected_delete_columns
        )
        if not deletable:
            self._set_error("当前没有可删除的质控总名单列")
            return None
        if (
            self.delete_columns_dialog is not None
            and self.delete_columns_dialog.isVisible()
        ):
            self.delete_columns_dialog.raise_()
            self.delete_columns_dialog.activateWindow()
            return self.delete_columns_dialog
        protected = tuple(
            column
            for column in columns
            if column in self.protected_delete_columns
        )
        dialog = DeleteColumnsDialog(
            columns,
            self,
            protected_columns=protected,
            language=self.language,
        )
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
        self._set_error("")
        show_window(dialog)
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
        available = self._own_columns()
        if (
            not isinstance(columns, tuple)
            or not columns
            or not all(isinstance(column, str) and column for column in columns)
            or len(set(columns)) != len(columns)
        ):
            dialog.set_error("删除列窗口返回了无效选择")
            return
        missing = tuple(column for column in columns if column not in available)
        if missing:
            dialog.set_error(f"质控总名单列不存在或已变化: {missing}")
            return
        protected = tuple(
            column for column in columns if column in self.protected_delete_columns
        )
        if protected:
            dialog.set_error(
                f"质控总名单不能删除受保护列: {protected}"
            )
            return
        names = "、".join(columns)
        question = (
            f"将从质控总名单删除 {len(columns):,} 列：{names}。\n"
            "现有评分记录不会被删除。是否继续？"
        )
        response = QMessageBox.question(
            self,
            self._ui_text("确认删除"),
            self._ui_text(question),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if response != QMessageBox.Yes:
            dialog.set_error("")
            return
        if not self._submit_data_mutation(
            "columns",
            columns,
            dialog,
            lambda: self.delete_columns_callback(columns),
        ):
            dialog.set_error(self.error_text)

    def _submit_data_mutation(
        self,
        operation: str,
        targets: tuple[str, ...],
        dialog: DeleteRowsDialog | DeleteColumnsDialog | RenameColumnDialog,
        function: Callable[[], int],
    ) -> bool:
        if operation not in {"rows", "columns", "rename"}:
            raise ValueError(f"Unsupported table mutation: {operation}")
        if self.mutation_task_controller.busy:
            self._set_error("另一项名单删除任务仍在运行")
            return False
        self._mutation_revision += 1
        revision = self._mutation_revision
        self._pending_mutation = (revision, operation, targets, dialog)
        self._set_error("")
        self.mutation_task_controller.submit(revision, function)
        return True

    @property
    def mutation_busy(self) -> bool:
        return self.mutation_task_controller.busy

    @Slot(int, object)
    def _accept_mutation_result(self, revision: int, result: object) -> None:
        pending = self._pending_mutation
        if pending is None or pending[0] != revision:
            return
        operation, targets, dialog = pending[1], pending[2], pending[3]
        expected = 1 if operation == "rename" else len(targets)
        if isinstance(result, bool) or not isinstance(result, int) or result != expected:
            self._handle_mutation_error(
                revision,
                TableViewError(
                    "名单行删除返回了无效结果"
                    if operation == "rows"
                    else "名单列删除返回了无效结果"
                ),
            )
            return
        self._pending_mutation = None
        if operation == "rename":
            self._renamed_view_state = self.capture_state().rename_column(*targets)
            self.mutation_status_label.setText(self._ui_text("列已重命名；评分记录已保留"))
            self._set_error("")
            dialog.complete_rename()
            if self.on_data_mutation_committed is not None:
                try:
                    self.on_data_mutation_committed()
                except Exception as exc:
                    self._set_error(str(exc).strip() or type(exc).__name__)
            self._update_data_mutation_actions()
            return
        self.selected_source_position = None
        self.selection_outside_view = False
        self.table_view.clearSelection()
        if operation == "rows":
            message = f"已从质控总名单删除 {result:,} 行；评分记录已保留"
        else:
            names = "、".join(targets)
            message = (
                f"已从质控总名单删除 {result:,} 列：{names}；"
                "评分记录已保留"
            )
        self.mutation_status_label.setText(self._ui_text(message))
        self._set_error("")
        dialog.complete_delete()
        if self.on_data_mutation_committed is not None:
            try:
                self.on_data_mutation_committed()
            except Exception as exc:
                self._set_error(str(exc).strip() or type(exc).__name__)
        self._update_data_mutation_actions()

    @Slot(int, object)
    def _handle_mutation_error(self, revision: int, error: object) -> None:
        pending = self._pending_mutation
        if pending is None or pending[0] != revision:
            return
        dialog = pending[3]
        self._pending_mutation = None
        message = str(error).strip() or type(error).__name__
        self.mutation_status_label.setText(self._ui_text(
            "列重命名失败" if pending[1] == "rename" else "名单删除失败"
        ))
        dialog.set_error(message)
        self._set_error(message)
        self._update_data_mutation_actions()

    @Slot(bool)
    def _set_mutation_busy(self, busy: bool) -> None:
        if busy:
            self.mutation_status_label.setText(self._ui_text(
                "正在重命名列…" if self._pending_mutation and self._pending_mutation[1] == "rename"
                else "正在删除名单…"
            ))
        self._update_data_mutation_actions()
        self.mutationBusyChanged.emit(bool(busy))

    def open_selected_qc(self) -> bool:
        selection_model = self.table_view.selectionModel()
        if not selection_model.hasSelection():
            self._set_error(
                "所选记录不在当前视图中"
                if self.selected_source_position is not None
                else "请先选择一行"
            )
            return False
        rows = {
            row
            for selected_range in selection_model.selection()
            for row in range(selected_range.top(), selected_range.bottom() + 1)
        }
        if len(rows) != 1:
            self._set_error("请先选择一行")
            return False
        return self.open_qc_reference(self.table_model.row_reference(rows.pop()))

    def open_qc_reference(self, reference: QtTableRowReference) -> bool:
        if not isinstance(reference, QtTableRowReference):
            raise TypeError("open_qc_reference requires QtTableRowReference")
        position = reference.result_position
        if (
            position < 0
            or position >= self.result.matched_total
            or self.result.source_positions[position] != reference.source_position
            or self.selected_source_position != reference.source_position
        ):
            self._set_error("所选记录引用已失效，请重新选择")
            return False
        local_row = position
        if local_row < 0 or local_row >= self.table_model.rowCount():
            self._set_error("所选记录不在当前视图中")
            return False
        current = self.table_model.row_reference(local_row)
        if current != reference:
            self._set_error("所选记录引用已失效，请重新选择")
            return False
        try:
            row_key = self.service.validate_row_key(
                self.result,
                position,
                self.row_key_columns,
            )
        except TableViewError as exc:
            self._set_error(str(exc))
            return False
        identity = row_key[self.row_key_columns.index("easyqcid")]
        if identity != reference.easyqcid:
            self._set_error("所选记录引用已失效，请重新选择")
            return False
        if self.on_open_qc is None:
            self._set_error("当前只读表格不能打开质控")
            return False
        self._set_error("")
        self.on_open_qc(identity)
        return True

    def set_row_context_actions(
        self,
        provider: Callable[[str], QcRowContext] | None,
        on_module: Callable[[str, QcModuleMenuEntry], None] | None,
        on_record: Callable[[QcRecordMenuEntry], None] | None,
        *,
        on_execute: Callable[[str, QcModuleMenuEntry], None] | None = None,
        on_open_execute: Callable[[str, QcModuleMenuEntry], None] | None = None,
        on_debug: Callable[[str, QcModuleMenuEntry], None] | None = None,
        on_record_history: Callable[[QcRecordMenuEntry], None] | None = None,
    ) -> None:
        """Install row facts/open callbacks and optional explicit execution modes."""

        supplied = (provider, on_module, on_record)
        if any(item is not None for item in supplied) and not all(
            callable(item) for item in supplied
        ):
            raise TypeError("QC row context actions must be all callable or all None")
        if any(callback is not None and not callable(callback) for callback in (on_execute, on_open_execute, on_debug, on_record_history)):
            raise TypeError("QC execution callbacks must be callable or None")
        self.row_context_provider = provider
        self.on_open_qc_module = on_module
        self.on_open_qc_record = on_record
        self.on_execute_qc_module = on_execute
        self.on_open_execute_qc_module = on_open_execute
        self.on_debug_qc_module = on_debug
        self.on_show_rating_history = on_record_history
        if self.active_row_context_menu is not None:
            self.active_row_context_menu.close()
            self.active_row_context_menu.deleteLater()
            self.active_row_context_menu = None

    def _open_row_context_menu(
        self,
        view: QTableView,
        point: QPoint,
    ) -> None:
        if view not in {self.table_view, self.pinned_view}:
            raise ValueError("QC row menu requires one of this workspace's tables")
        index = view.indexAt(point)
        if not index.isValid():
            return
        prepare_cell_context_selection(view, index)
        if selected_cell_count(self._copy_views) > 1 or self.row_context_provider is None:
            menu = create_copy_menu(self._copy_views, view, language=self.language)
            self._show_row_context_menu(menu, view, point)
            return
        reference = self.table_model.row_reference(index.row())
        try:
            if (
                reference.result_position < 0
                or reference.result_position >= self.result.matched_total
                or int(
                    self.result.source_positions[reference.result_position]
                )
                != reference.source_position
            ):
                raise TableViewError("所选记录引用已失效，请重新选择")
            row_key = self.service.validate_row_key(
                self.result,
                reference.result_position,
                self.row_key_columns,
            )
            identity = row_key[self.row_key_columns.index("easyqcid")]
            if identity != reference.easyqcid:
                raise TableViewError("所选记录引用已失效，请重新选择")
            if (
                self.row_context_provider is None
                or self.on_open_qc_module is None
                or self.on_open_qc_record is None
            ):
                raise TableViewError("当前表格不能打开质控菜单")
            provider = self.row_context_provider
            module_callback = self.on_open_qc_module
            record_callback = self.on_open_qc_record
            context = provider(identity)
            menu = QcRowContextMenu(
                context,
                on_module=lambda entry: module_callback(identity, entry),
                on_record=record_callback,
                on_copy=lambda: copy_selected_cells(self._copy_views),
                on_execute=(lambda entry, callback=self.on_execute_qc_module: callback(identity, entry))
                if self.on_execute_qc_module is not None else None,
                on_open_execute=(lambda entry, callback=self.on_open_execute_qc_module: callback(identity, entry))
                if self.on_open_execute_qc_module is not None else None,
                on_debug=(lambda entry, callback=self.on_debug_qc_module: callback(identity, entry))
                if self.on_debug_qc_module is not None else None,
                on_journal=(lambda callback=self.on_write_journal: callback(identity))
                if self.on_write_journal is not None else None,
                on_record_history=self.on_show_rating_history,
                parent=view,
                language=self.language,
            )
        except (ArithmeticError, RuntimeError, TypeError, ValueError) as exc:
            self._set_error(str(exc).strip() or type(exc).__name__)
            return
        self._show_row_context_menu(menu, view, point)

    def _show_row_context_menu(self, menu: QMenu, view: QTableView, point: QPoint) -> None:
        if self.active_row_context_menu is not None:
            self.active_row_context_menu.close()
            self.active_row_context_menu.deleteLater()
        self.active_row_context_menu = menu
        self._set_error("")
        menu.popup(view.viewport().mapToGlobal(point))

    def _commit_state(
        self,
        candidate: TableViewState,
        *,
        reset_page: bool,
        capture_current_widths: bool = True,
    ) -> bool:
        if capture_current_widths:
            candidate = replace(
                candidate,
                columns=self._columns_with_current_widths(candidate.columns),
            )
        next_state = replace(candidate, revision=self.latest_state.revision + 1)
        try:
            validated_state = self.service.validate_state(next_state)
        except TableViewError as exc:
            self._set_error(str(exc))
            return False
        if self.service.source_total >= self.background_row_threshold:
            self._pending_state = validated_state
            self._pending_reset_page = reset_page
            self._set_error("")
            service = self.service
            # One event per query. A query this one supersedes gets its event
            # set: dropped already, it leaves the pool's only thread at its
            # next checkpoint instead of scanning on to an answer nobody takes.
            if self._query_cancel_event is not None:
                self._query_cancel_event.set()
            self._query_cancel_event = cancel_event = Event()
            self.task_controller.submit(
                validated_state.revision,
                lambda state=validated_state, cancel_event=cancel_event: _run_query(
                    service,
                    state,
                    cancel_event,
                ),
            )
            return True
        try:
            next_result = self.service.apply_state(validated_state)
        except TableViewError as exc:
            self._set_error(str(exc))
            return False
        self._apply_result(next_result, reset_page=reset_page)
        return True

    def _apply_result(
        self,
        next_result: TableViewResult,
        *,
        reset_page: bool,
        blank_columns: frozenset[str] | None = None,
    ) -> None:
        self.applied_state = next_result.state
        self.result = next_result
        self._set_error("")
        if blank_columns is not None:
            # Found by the background query: the render, the column panels and
            # an export read this instead of scanning the columns here.
            self._empty_columns_cache = (
                next_result,
                next_result.state.columns.visible_columns,
                blank_columns,
            )
        self._render_result(keep_scroll=not reset_page)
        self._sync_derive_filter_warning()
        self.viewChanged.emit()

    @Slot(int, object)
    def _accept_background_result(self, revision: int, result: object) -> None:
        pending = self._pending_state
        if pending is None or revision != pending.revision:
            return
        if not isinstance(result, _BackgroundQuery):
            self._handle_background_error(
                revision,
                TableViewError("后台表格查询返回了无效结果"),
            )
            return
        reset_page = self._pending_reset_page
        self._pending_state = None
        self._pending_reset_page = False
        self._apply_result(
            result.result,
            reset_page=reset_page,
            blank_columns=result.blank_columns,
        )

    @Slot(int, object)
    def _handle_background_error(self, revision: int, error: object) -> None:
        pending = self._pending_state
        if pending is None or revision != pending.revision:
            return
        self._pending_state = None
        self._pending_reset_page = False
        message = str(error).strip() or type(error).__name__
        self._set_error(message)

    @Slot(bool)
    def _set_background_busy(self, busy: bool) -> None:
        self.inspector_apply_button.setEnabled(not busy)
        if busy:
            self.count_label.setText("正在应用…")
        else:
            self._update_status()
        self._update_data_mutation_actions()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._pending_state = None
        self._pending_reset_page = False
        self._pending_mutation = None
        self._pinned_width_timer.stop()
        self._scroll_refresh_timer.stop()
        self._cancel_deferred_fit()
        self._pinned_width_update_pending = False
        self._close_open_dialogs()
        self.close_view_inspector()
        if self._query_cancel_event is not None:
            # Destroying the workspace waits for the pool's thread: the query
            # in flight has to stop at its next checkpoint, not run to its end.
            self._query_cancel_event.set()
        self.task_controller.cancel()
        self.mutation_task_controller.cancel()
        if self._export_cancel_event is not None:
            self._export_cancel_event.set()
        self.export_task_controller.cancel()
        super().closeEvent(event)

    def _stretched_section(self) -> int | None:
        """The table's last shown column, which stretches to the edge."""

        header = self.table_view.horizontalHeader()
        if not header.stretchLastSection():
            return None
        for visual in range(header.count() - 1, -1, -1):
            logical = header.logicalIndex(visual)
            if not header.isSectionHidden(logical):
                return logical
        return None

    def _columns_with_current_widths(self, columns: ColumnViewState) -> ColumnViewState:
        if not hasattr(self, "table_model"):
            return columns
        widths = dict(columns.widths)
        pinned = set(columns.pinned)
        stretched = self._stretched_section()
        for section, column in enumerate(self.table_model.column_names()):
            column = str(column)
            if column not in pinned and section == stretched:
                # The last column is stretched to the table's edge, not set by
                # the person: storing that width kept it that wide (pushing a
                # newly generated column off-screen) once it was no longer last.
                continue
            view = self.pinned_view if column in pinned else self.table_view
            width = view.columnWidth(section)
            # A width the fit measured while the table had no rows only knows
            # the header. It is not the person's, so it is not stored and the
            # column is fitted again once rows come; one the person resized no
            # longer equals it, and is stored like any other.
            if column not in widths and width == self._header_only_widths.get(column):
                continue
            widths[column] = width
        ordered = tuple(
            (column, widths[column])
            for column in columns.order
            if column in widths
        )
        return replace(columns, widths=ordered)

    def _render_result(
        self,
        *,
        keep_scroll: bool = False,
        scroll_to_selection: bool = False,
    ) -> None:
        """Show every row of the applied result (continuous scrolling)."""

        # Every column is sized afresh below: the pass this interrupts is dropped
        # before the model changes under its section numbers.
        self._cancel_deferred_fit()
        scroll_bar = self.table_view.verticalScrollBar()
        previous_scroll = scroll_bar.value()
        self._rendering = True
        try:
            self.table_model.set_result(
                self.service,
                self.result,
                self.shown_columns(),
            )
            self.table_model.set_sort_rules(self.applied_state.sort_rules)
            self._configure_columns()
            self._apply_pending_reveal()
            selected_row = self._restore_selection()
            if scroll_to_selection and selected_row is not None:
                self.table_view.scrollTo(
                    self.table_model.index(selected_row, 0),
                    QAbstractItemView.ScrollHint.PositionAtCenter,
                )
            elif keep_scroll:
                scroll_bar.setValue(min(previous_scroll, scroll_bar.maximum()))
            else:
                scroll_bar.setValue(0)
            self._render_chips()
            self._update_status()
        finally:
            self._rendering = False
        self._schedule_external_scrollbar_refresh()

    def _configure_columns(self) -> None:
        visible = self.table_model.column_names()
        pinned = set(self.applied_state.columns.pinned)
        stored = dict(self.applied_state.columns.widths)
        # Columns on the first screen are fitted in this render; the others get
        # the placeholder and are fitted between frames (see
        # _fit_deferred_columns). The first screen runs from the left edge to
        # the viewport's right edge, so a table that is scrolled to the right
        # keeps the columns beside it from shrinking under it. The last column
        # belongs to it too: the table stretches it, which would undo a later
        # change of its width.
        table_view = self.table_view
        table_edge = table_view.horizontalScrollBar().value() + table_view.viewport().width()
        pinned_edge = self.pinned_view.viewport().width()
        unpinned = [str(column) not in pinned for column in visible]
        stretched = max((index for index, free in enumerate(unpinned) if free), default=None)
        table_left = 0
        pinned_left = 0
        deferred: list[int] = []
        for index, column in enumerate(visible):
            # A width the person set wins; otherwise fit the header and the
            # first rows so identifiers are not cut off at a fixed 132 px.
            width = stored.get(str(column))
            # 132 px was the fixed default that every saved view captured, so
            # it says nothing about the person's choice: fit those too.
            if width is None or width == LEGACY_DEFAULT_COLUMN_WIDTH:
                width = self._auto_column_widths.get(str(column))
                if width is None:
                    if unpinned[index]:
                        on_first_screen = table_left < table_edge or index == stretched
                    else:
                        on_first_screen = pinned_left < pinned_edge
                    if on_first_screen:
                        width = self._measure_column(index)
                    else:
                        deferred.append(index)
                        width = LEGACY_DEFAULT_COLUMN_WIDTH
            self.table_view.setColumnWidth(index, width)
            self.pinned_view.setColumnWidth(index, width)
            self.pinned_view.setColumnHidden(index, str(column) not in pinned)
            self.table_view.setColumnHidden(index, str(column) in pinned)
            if unpinned[index]:
                table_left += width
            else:
                pinned_left += width
        self._start_deferred_fit(deferred)
        has_pinned = any(str(column) in pinned for column in visible)
        self.pinned_view.setVisible(has_pinned)
        if has_pinned:
            self._update_pinned_view_width()
            self._schedule_pinned_width_update()

        header = self.table_view.horizontalHeader()
        if self.applied_state.sort_rules:
            primary = self.applied_state.sort_rules[0]
            try:
                section = [str(column) for column in visible].index(primary.column)
            except ValueError:
                header.setSortIndicatorShown(False)
            else:
                header.setSortIndicator(
                    section,
                    Qt.AscendingOrder if primary.ascending else Qt.DescendingOrder,
                )
                header.setSortIndicatorShown(True)
        else:
            header.setSortIndicatorShown(False)

    def _measure_column(self, section: int) -> int:
        """Fit one column to its header and first rows; remember the width."""

        width = content_column_width(self.table_view, section)
        name = str(self.table_model.column_names()[section])
        # Measure once there are rows; an empty table only knows its headers.
        if self.table_model.rowCount():
            self._auto_column_widths[name] = width
            # Fitted to rows now: what the header alone gave is no longer shown.
            self._header_only_widths.pop(name, None)
        else:
            # Kept apart, so it never passes for the person's width
            # (see _columns_with_current_widths).
            self._header_only_widths[name] = width
        return width

    def _column_view(self, section: int) -> QTableView:
        """The view that shows the column: pinned columns have their own."""

        if str(self.table_model.column_names()[section]) in self.applied_state.columns.pinned:
            return self.pinned_view
        return self.table_view

    def _column_waits_for_fit(self, section: int) -> bool:
        """Whether the column still shows the placeholder nobody chose."""

        return self._column_view(section).columnWidth(section) == LEGACY_DEFAULT_COLUMN_WIDTH

    def _fit_column_now(self, section: int) -> None:
        """Measure a waiting column and give both views its width."""

        width = self._measure_column(section)
        self.table_view.setColumnWidth(section, width)
        self.pinned_view.setColumnWidth(section, width)

    def _start_deferred_fit(self, sections: list[int]) -> None:
        """Fit ``sections`` between frames."""

        self._column_fit_timer.stop()
        self._deferred_fit_sections = deque(sections)
        if sections:
            self._column_fit_timer.start(0)

    def _cancel_deferred_fit(self) -> None:
        self._column_fit_timer.stop()
        self._deferred_fit_sections.clear()

    def _fit_deferred_columns(self) -> None:
        """Fit the columns off the first screen, one frame at a time."""

        frame = QElapsedTimer()
        frame.start()
        while self._deferred_fit_sections:
            section = self._deferred_fit_sections.popleft()
            # The person may have resized the column while it waited: theirs wins.
            if self._column_waits_for_fit(section):
                self._fit_column_now(section)
            if (
                self._deferred_fit_sections
                and frame.elapsed() >= COLUMN_FIT_FRAME_BUDGET_MS
            ):
                self._column_fit_timer.start(0)
                return

    def _fit_uncovered_columns(self) -> None:
        """Fit the waiting columns a viewport now shows, before they are painted at the placeholder."""

        if not self._deferred_fit_sections:
            return
        for section in list(self._deferred_fit_sections):
            view = self._column_view(section)
            position = view.horizontalHeader().sectionViewportPosition(section)
            if 0 <= position < view.viewport().width():
                self._deferred_fit_sections.remove(section)
                if self._column_waits_for_fit(section):
                    self._fit_column_now(section)
        if not self._deferred_fit_sections:
            self._column_fit_timer.stop()

    def _fit_columns_up_to(self, section: int) -> int:
        """Fit every waiting column from the left edge up to ``section``; return how many.

        Their widths are what places ``section``, so nothing fitted later
        moves it (the reveal of a new column scrolls by them).
        """

        fitted = 0
        while self._deferred_fit_sections and self._deferred_fit_sections[0] <= section:
            waiting = self._deferred_fit_sections.popleft()
            if self._column_waits_for_fit(waiting):
                self._fit_column_now(waiting)
                fitted += 1
        if not self._deferred_fit_sections:
            self._column_fit_timer.stop()
        return fitted

    def reveal_column(self, name: str) -> None:
        """Scroll sideways to ``name`` (a newly generated column).

        The table may only get the column after the project reloads, so the
        request waits for the render that has it.
        """

        self._pending_reveal = str(name)
        self._apply_pending_reveal()

    def _apply_pending_reveal(self) -> None:
        name = getattr(self, "_pending_reveal", None)
        if name is None:
            return
        columns = [str(column) for column in self.table_model.column_names()]
        if name not in columns:
            return
        self._pending_reveal = None
        section = columns.index(name)
        if self.table_view.isColumnHidden(section):
            return  # pinned: always shown on the left
        # Columns to the left that are still at the placeholder would shrink
        # later and slide this one out of the viewport.
        if self._fit_columns_up_to(section):
            # Qt brings the scroll range up to date on the next turn of the
            # event loop; the scroll below needs it now.
            self.table_view.updateGeometries()
        scroll_bar = self.table_view.horizontalScrollBar()
        header = self.table_view.horizontalHeader()
        left = header.sectionPosition(section)
        right = left + header.sectionSize(section)
        visible = self.table_view.viewport().width()
        value = scroll_bar.value()
        if left < value:
            scroll_bar.setValue(left)
        elif right > value + visible:
            scroll_bar.setValue(min(right - visible, scroll_bar.maximum()))
        self._schedule_external_scrollbar_refresh()

    def _pinned_section_resized(self, section: int, _old: int, _size: int) -> None:
        columns = self.table_model.column_names()
        if (
            0 <= section < len(columns)
            and columns[section] in self.applied_state.columns.pinned
        ):
            self._schedule_pinned_width_update()

    def _restore_selection(self) -> int | None:
        """Reselect the selected source row if the result has it; return its row."""

        selection_model = self.table_view.selectionModel()
        selection_model.clearSelection()
        if self.selected_source_position is None:
            self.selection_outside_view = False
            return None
        local_row = self.service.find_result_position(
            self.result,
            self.selected_source_position,
        )
        if local_row is None:
            self.selection_outside_view = True
            return None
        index = self.table_model.index(local_row, 0)
        selection_model.select(
            index,
            QItemSelectionModel.ClearAndSelect,
        )
        selection_model.setCurrentIndex(index, QItemSelectionModel.NoUpdate)
        self.selection_outside_view = False
        return local_row

    def _render_chips(self) -> None:
        for action in self.applied_toolbar.actions():
            self.applied_toolbar.removeAction(action)
            action.deleteLater()
        for condition in self.applied_state.conditions:
            summary = self._condition_summary(condition)
            action = QAction(f"{summary}  ×", self.applied_toolbar)
            action.setData(condition.condition_id)
            remove_text = (
                self.language.tr("table.filter.remove", summary=summary)
                if self.language is not None
                else f"移除筛选 {summary}"
            )
            action.setToolTip(remove_text)
            action.triggered.connect(
                lambda _checked=False, condition_id=condition.condition_id: self.remove_applied_condition(condition_id)
            )
            self.applied_toolbar.addAction(action)
            chip = self.applied_toolbar.widgetForAction(action)
            if chip is not None:
                chip.setObjectName("filterChip")
                chip.setAccessibleName(remove_text)
                if isinstance(chip, QToolButton):
                    chip.setAutoRaise(False)
        self.applied_toolbar.setVisible(bool(self.applied_state.conditions))

    def _condition_summary(self, condition: FilterCondition) -> str:
        if condition.operator == FORMULA_FILTER_OPERATOR:
            return str(condition.value)
        if condition.value is None:
            value = ""
        elif isinstance(condition.value, (tuple, list)):
            value = ", ".join(str(item) for item in condition.value)
        else:
            value = str(condition.value)
        operator = operator_label(condition.operator)
        if self.language is not None:
            operator = self.language.translate_source(operator)
        return f"{condition.column} {operator}{(' ' + value) if value else ''}"

    def _ui_text(self, source: str) -> str:
        if self.language is not None:
            return self.language.translate_source(source)
        return translate_ui_text(source)

    def retranslate_ui(self) -> None:
        """Refresh dynamic table presentation without touching view state."""

        self.table_model.retranslate_ui()
        if self.delete_rows_action is not None:
            self.delete_rows_action.setText(self._ui_text("删除行"))
            self.delete_rows_action.setToolTip(
                self._ui_text("删除行 (Ctrl+Shift+Backspace)")
            )
        if self.delete_columns_action is not None:
            self.delete_columns_action.setText(self._ui_text("删除列"))
            self.delete_columns_action.setToolTip(
                self._ui_text("删除列 (Ctrl+Alt+Backspace)")
            )
        self._render_chips()
        self._update_status()

    def _update_status(self) -> None:
        matched = self.result.matched_total
        total = self.result.source_total
        self.count_label.setText(
            self._ui_text(f"{matched:,} / {total:,} 行")
        )
        self.empty_state_label.setVisible(matched == 0)
        self.range_label.setText("")
        visible = len(self.shown_columns())
        column_total = len(self.applied_state.columns.order)
        self.columns_status_label.setText(self._columns_status_text())
        # A count only appears once something is active, so an untouched
        # table reads "筛选 排序 列显示" instead of a row of zeros.
        filters = len(self.applied_state.conditions)
        sorts = len(self.applied_state.sort_rules)
        hidden = visible < column_total
        self.filter_action.setText(
            self._ui_text(f"筛选 ({filters})" if filters else "筛选")
        )
        self.sort_action.setText(
            self._ui_text(f"排序 ({sorts})" if sorts else "排序")
        )
        self.columns_action.setText(
            self._ui_text(
                f"列显示 ({visible}/{column_total})" if hidden else "列显示"
            )
        )
        for button, active in (
            (self.filter_button, bool(filters)),
            (self.sort_button, bool(sorts)),
            (self.columns_button, hidden),
        ):
            if button is not None and bool(button.property("active")) != active:
                button.setProperty("active", "true" if active else None)
                button.style().unpolish(button)
                button.style().polish(button)
        if self.rename_column_action is not None:
            self.rename_column_action.setText(self._ui_text("重命名列"))
            self.rename_column_action.setToolTip(self._ui_text("重命名列"))
        self.sort_status_label.setText(
            " · ".join(
                f"{priority} {rule.label} {'↑' if rule.ascending else '↓'}"
                for priority, rule in enumerate(self.applied_state.sort_rules, start=1)
            )
        )
        if self.selection_outside_view:
            self.selection_status_label.setText(
                self._ui_text("所选记录不在当前视图中")
            )
        elif self.selected_source_position is not None:
            self.selection_status_label.setText(
                self._ui_text(
                    f"已选原始第 {self.selected_source_position + 1:,} 行"
                )
            )
        else:
            self.selection_status_label.setText(
                self._ui_text("未选择记录")
            )
        self.open_qc_action.setEnabled(False)

    def _set_error(self, message: str) -> None:
        self.error_label.setText(self._ui_text(message))
        self.error_label.setVisible(bool(message))


__all__ = ["QtTableWorkspace"]
