"""Direct read-only Qt page for one accepted QC results projection."""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping

import pandas as pd
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.result_column import ResultColumn
from core.result_column_service import ResultColumnService
from core.result_columns import ResultColumnState, chosen_rows
from core.row_scope import FilteredRows
from core.table_view_service import TableViewService
from gui_qt.i18n import LanguageController, get_or_create_language_controller, translate_ui_text
from gui_qt.independent_windows import show_window
from gui_qt.result_columns_dialog import ResultColumnsDialog
from gui_qt.table_workspace import QtTableWorkspace
from gui_qt.task_runner import RevisionedTaskController
from gui_qt.theme import (
    CONTROL_SPACING,
    TABLE_PAGE_MARGINS,
    set_button_role,
    set_label_tone,
    tool_icon,
)
from models.derived_formula import DerivedColumnFormula
from models.table_view_state import TableViewState


class _QtQcResultsTableWorkspace(QtTableWorkspace):
    """Localize only the results presentation over shared Table behavior."""

    EXPORT_NAME = "qc_results.csv"

    def _update_status(self) -> None:
        super()._update_status()
        matched = self.result.matched_total
        total = self.result.source_total
        self.count_label.setText(
            self._ui_text(f"{matched:,} / {total:,} 行")
        )
        self.range_label.setText("")
        self.columns_status_label.setText(self._columns_status_text())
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


class QtQcResultsPage(QWidget):
    """Compose shared read-only Table behavior with results refresh feedback."""

    # A task changed the added columns (or failed half-way): read the project again.
    columnsChanged = Signal()
    columnsBusyChanged = Signal(bool)

    def __init__(
        self,
        source: pd.DataFrame,
        *,
        refresh_callback: Callable[[], bool],
        derive_column_callback: (
            Callable[[DerivedColumnFormula], str] | None
        ) = None,
        derive_preview_source: Callable[[], pd.DataFrame] | None = None,
        on_derived_column_committed: Callable[[str], None] | None = None,
        list_columns: Callable[[], tuple[str, ...]] | None = None,
        column_service: ResultColumnService | None = None,
        language: LanguageController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(source, pd.DataFrame):
            raise TypeError("QtQcResultsPage source must be a pandas DataFrame")
        if not callable(refresh_callback):
            raise TypeError("QtQcResultsPage refresh_callback must be callable")
        self._refresh_callback = refresh_callback
        self._derive_column_callback = derive_column_callback
        self._derive_preview_source = derive_preview_source
        self._on_derived_column_committed = on_derived_column_committed
        self._list_columns = list_columns
        self._column_service = column_service
        self.column_states: tuple[ResultColumnState, ...] = ()
        self.columns_dialog: ResultColumnsDialog | None = None
        self._column_error = ""
        self._stop_columns: threading.Event | None = None
        self._column_revision = 0
        self.column_tasks = RevisionedTaskController(self)
        self.column_tasks.resultReady.connect(lambda _rev, _result: self._column_task_done(""))
        self.column_tasks.errorRaised.connect(
            lambda _rev, error: self._column_task_done(str(error).strip() or type(error).__name__)
        )
        self.column_tasks.busyChanged.connect(self._column_busy_changed)
        self.language = language
        self._refresh_busy = False
        self._default_page_size = 500
        self.wide_service = TableViewService(source)
        self.long_service = TableViewService(
            pd.DataFrame(
                {
                    column: pd.Series(dtype="string")
                    for column in (
                        "easyqcid",
                        "module_name",
                        "rater",
                        "notes",
                        "time",
                    )
                }
            )
        )
        self.current_mode = "wide"
        self._mode_states: dict[str, TableViewState | None] = {
            "wide": None,
            "long": None,
        }
        self.setObjectName("qcResultsPage")
        self.setAccessibleName("质控结果")
        self._build_ui()
        if self.language is not None:
            self.language.languageChanged.connect(self.retranslate_ui)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*TABLE_PAGE_MARGINS)
        layout.setSpacing(CONTROL_SPACING)

        self.table_workspace = _QtQcResultsTableWorkspace(
            self.wide_service,
            derive_column_callback=self._derive_column_callback,
            derive_preview_source=self._derive_preview_source,
            on_derived_column_committed=self._on_derived_column_committed,
            list_columns=self._list_columns,
            page_size=self._default_page_size,
            language=self.language,
            parent=self,
        )
        self.table_workspace.setObjectName("qcResultsWorkspace")
        self.table_workspace.setAccessibleName("质控结果表格工具")
        self.table_workspace.action_toolbar.setObjectName("qcResultsToolbar")
        self.table_workspace.applied_toolbar.setObjectName("qcResultsAppliedView")
        self.table_workspace.workspace_splitter.setObjectName("qcResultsTableSplitter")
        self.table_workspace.table_panel.setObjectName("qcResultsTablePanel")
        self.table_workspace.table_surface.setObjectName("qcResultsTableSurface")
        self.table_workspace.table_view.setObjectName("qcResultsTable")
        self.table_workspace.table_view.setAccessibleName("质控结果表格")
        self.table_workspace.table_view.setAccessibleDescription(
            "只读质控结果；筛选、排序和列设置作用于完整结果。"
        )
        self.table_workspace.pinned_view.setObjectName("qcResultsPinnedTable")
        self.table_workspace.pinned_view.setAccessibleName("固定 easyqcid 列")
        self.table_workspace.empty_state_label.setObjectName("qcResultsEmptyState")
        self.table_workspace.count_label.setObjectName("qcResultsStatus")
        self.table_workspace.error_label.setObjectName("qcResultsTableError")
        self.table_workspace.view_inspector.setObjectName("qcResultsViewInspector")
        self.table_workspace.inspector_scroll.setObjectName("qcResultsInspectorScroll")
        self.table_workspace.inspector_tabs.setObjectName("qcResultsInspector")
        self.table_workspace.empty_state_label.setText("没有可显示的质控结果")
        self.table_workspace.find_edit.setPlaceholderText("搜索 easyqcid")
        self.table_workspace.find_edit.setObjectName("qcResultsFindIdentity")
        self.table_workspace.find_edit.setAccessibleName("搜索精确 easyqcid")
        self.table_workspace.find_action.setText("查找")
        self.table_workspace.export_action.setText("导出…")
        self.table_workspace.export_action.setToolTip("导出当前质控结果视图")
        self.table_workspace.inspector_close_button.setText("关闭")
        self.table_workspace.inspector_reset_button.setText("重置")
        self.table_workspace.inspector_cancel_button.setText("取消")
        self.table_workspace.inspector_apply_button.setText("应用")
        for label in self.table_workspace.findChildren(QLabel):
            if label.text() == "View options":
                label.setText("视图设置")
            elif label.text() == "Rows":
                label.setText("每页")

        self.refresh_action = QAction("刷新结果", self)
        self.refresh_action.setIcon(tool_icon("refresh"))
        self.refresh_action.setObjectName("refreshQcResultsAction")
        self.refresh_action.setToolTip("刷新质控结果")
        self.refresh_action.setShortcut(QKeySequence("F5"))
        self.refresh_action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.refresh_action.triggered.connect(self.request_refresh)
        self.table_workspace.action_toolbar.insertAction(
            self.table_workspace.filter_action,
            self.refresh_action,
        )
        self.mode_action = QAction("切换为长表", self)
        self.mode_action.setIcon(tool_icon("swap"))
        self.mode_action.setObjectName("toggleQcResultsModeAction")
        self.mode_action.setShortcut(QKeySequence("Ctrl+Shift+L"))
        self.mode_action.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        self.mode_action.triggered.connect(
            lambda _checked=False: self.toggle_result_mode()
        )
        self.table_workspace.action_toolbar.insertAction(
            self.table_workspace.filter_action,
            self.mode_action,
        )
        self.table_workspace.action_toolbar.insertSeparator(
            self.table_workspace.filter_action
        )
        self.refresh_button = self.table_workspace.action_toolbar.widgetForAction(
            self.refresh_action
        )
        self.refresh_button.setObjectName("refreshQcResultsButton")
        if isinstance(self.refresh_button, QToolButton):
            self.refresh_button.setAutoRaise(False)
        self.mode_button = self.table_workspace.action_toolbar.widgetForAction(
            self.mode_action
        )
        if self.mode_button is not None:
            self.mode_button.setObjectName("toggleQcResultsModeButton")
            if isinstance(self.mode_button, QToolButton):
                self.mode_button.setAutoRaise(False)
        self._update_mode_action()
        layout.addWidget(self._build_columns_notice())
        layout.addWidget(self.table_workspace, 1)
        self.manage_columns_action = QAction("管理新增列…", self)
        self.manage_columns_action.setObjectName("manageResultColumnsAction")
        self.manage_columns_action.triggered.connect(lambda _checked=False: self.manage_columns())
        button = self.table_workspace.derive_button
        if self._column_service is not None and isinstance(button, QToolButton):
            menu = QMenu(button)
            menu.addAction(self.manage_columns_action)
            button.setMenu(menu)
            button.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self._sync_columns()

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("qcResultsError")
        self.error_label.setProperty("role", "error")
        self.error_label.setAccessibleName("质控结果错误")
        self.error_label.setWordWrap(True)
        self.error_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.error_label.hide()
        layout.addWidget(self.error_label)

    # ---- columns added to this table ---------------------------------------

    def _build_columns_notice(self) -> QWidget:
        """One line above the table when an added column needs somebody."""

        self.columns_notice = QWidget(self)
        self.columns_notice.setObjectName("resultColumnsNotice")
        row = QHBoxLayout(self.columns_notice)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(CONTROL_SPACING)
        self.columns_notice_label = QLabel("", self.columns_notice)
        self.columns_notice_label.setObjectName("resultColumnsNoticeText")
        self.columns_notice_label.setWordWrap(True)
        self.columns_notice_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        set_label_tone(self.columns_notice_label, "secondary", "warning")
        row.addWidget(self.columns_notice_label, 1)
        self.run_columns_button = QPushButton(self.columns_notice)
        self.run_columns_button.setObjectName("runResultColumnsButton")
        self.run_columns_button.clicked.connect(self._run_or_stop)
        self.show_columns_button = QPushButton(self.columns_notice)
        self.show_columns_button.setObjectName("showResultColumnsButton")
        self.show_columns_button.clicked.connect(lambda: self.manage_columns())
        for button in (self.run_columns_button, self.show_columns_button):
            set_button_role(button, "secondary")
            row.addWidget(button)
        return self.columns_notice

    @property
    def _words(self) -> LanguageController:
        return self.language or get_or_create_language_controller()

    def set_column_states(self, states: tuple[ResultColumnState, ...]) -> None:
        self.column_states = tuple(states)
        self._sync_columns()

    def _sync_columns(self) -> None:
        """The notice, the menu and the open window, from the present states."""

        tr, busy = self._words.tr, self.column_tasks.busy
        separator = self._words.list_separator()

        def names(states) -> str:
            return separator.join(name for state in states for name in state.column.names)

        stale = [state for state in self.column_states if state.stale and state.shown]
        broken = [state for state in self.column_states if state.problem]
        parts = [translate_ui_text(self._column_error)] if self._column_error else []
        if busy:
            parts = [tr("resultcols.running")]
        else:
            if stale:
                parts.append(tr("resultcols.notice_stale", names=names(stale)))
            if broken:
                parts.append(tr("resultcols.notice_broken", names=names(broken)))
        self.columns_notice_label.setText("\n".join(parts))
        self.columns_notice.setVisible(bool(parts))
        self.run_columns_button.setVisible(busy or bool(stale))
        self.run_columns_button.setText(tr("resultcols.stop" if busy else "resultcols.run"))
        self.run_columns_button.setToolTip(tr("resultcols.run_help"))
        self.show_columns_button.setText(tr("resultcols.show"))
        self.show_columns_button.setVisible(bool(broken or self._column_error) and not busy)
        self.manage_columns_action.setEnabled(bool(self.column_states))
        if self.columns_dialog is not None:
            self.columns_dialog.set_states(self.column_states)
            self.columns_dialog.set_busy(busy)
            self.columns_dialog.set_error(
                "" if busy else translate_ui_text(self._column_error)
            )

    def manage_columns(self) -> ResultColumnsDialog | None:
        """Open the window that lists the added columns."""

        if self._column_service is None:
            return None
        if self.columns_dialog is None:
            dialog = self.columns_dialog = ResultColumnsDialog(self._words, self)
            service = self._column_service
            dialog.changeRequested.connect(self.change_column)
            dialog.runRequested.connect(lambda column: self.run_columns((column,)))
            dialog.listRequested.connect(
                lambda column: self._start_column_task(lambda: service.write_to_list(column))
            )
            dialog.deleteRequested.connect(
                lambda column: self._start_column_task(lambda: service.delete(column))
            )
        self._sync_columns()
        show_window(self.columns_dialog)
        return self.columns_dialog

    def change_column(self, column: ResultColumn) -> None:
        """Open the add-column window on one of the columns."""

        try:
            frame = self._column_service.frame(column)
            rows = None
            if column.filter is not None:
                chosen = chosen_rows(frame, column.filter)
                rows = FilteredRows(True, chosen, len(chosen), column.filter)
        except Exception as exc:  # noqa: BLE001 - said where the button is
            self._column_error = str(exc).strip() or type(exc).__name__
            self._sync_columns()
            return
        self.table_workspace.change_result_column(column, frame, rows)

    @Slot()
    def _run_or_stop(self) -> None:
        if self.column_tasks.busy:
            self.stop_columns()
        else:
            self.run_columns(
                tuple(state.column for state in self.column_states if state.stale and state.shown)
            )

    def run_columns(self, columns: tuple[ResultColumn, ...]) -> None:
        """Run Python columns again, in their order: one may read the one before."""

        service, stop = self._column_service, threading.Event()

        def work() -> None:
            for column in columns:
                if not service.run_again(column, stop):
                    return

        self._stop_columns = stop
        self._start_column_task(work)

    def stop_columns(self) -> None:
        if self._stop_columns is not None:
            self._stop_columns.set()

    def leave_project(self) -> None:
        """Another project is shown next: nothing of this one stays open."""

        self.stop_columns()
        self._column_error = ""
        if self.columns_dialog is not None:
            self.columns_dialog.close()

    def _start_column_task(self, work: Callable[[], object]) -> None:
        if self._column_service is None or self.column_tasks.busy:
            return
        self._column_error = ""
        self._column_revision += 1
        self.column_tasks.submit(self._column_revision, work)

    def _column_task_done(self, error: str) -> None:
        # What was changed before an error is there: the pages are read again.
        self._column_error = error
        self.columnsChanged.emit()

    @Slot(bool)
    def _column_busy_changed(self, busy: bool) -> None:
        self._sync_columns()
        self.columnsBusyChanged.emit(bool(busy))

    def request_refresh(self) -> bool:
        """Request one shell-owned refresh without reading result files here."""

        if self._refresh_busy:
            return False
        self.show_error("")
        try:
            started = bool(self._refresh_callback())
        except Exception as exc:
            self.show_error(str(exc).strip() or type(exc).__name__)
            return False
        if not started:
            if not self.error_label.text():
                self.show_error("质控结果刷新请求未启动")
            return False
        self.show_error("")
        return True

    def _ui_text(self, source: str) -> str:
        if self.language is not None:
            return self.language.translate_source(source)
        return translate_ui_text(source)

    @staticmethod
    def _row_key_columns(mode: str) -> tuple[str, ...]:
        if mode == "wide":
            return ("easyqcid",)
        if mode == "long":
            return ("easyqcid", "module_name", "rater")
        raise ValueError(f"Unknown QC results mode: {mode}")

    def _service_for_mode(self, mode: str) -> TableViewService:
        if mode == "wide":
            return self.wide_service
        if mode == "long":
            return self.long_service
        raise ValueError(f"Unknown QC results mode: {mode}")

    def _update_mode_action(self) -> None:
        target = "long" if self.current_mode == "wide" else "wide"
        label = "切换为长表" if target == "long" else "切换为宽表"
        description = (
            "将质控结果切换为长表"
            if target == "long"
            else "将质控结果切换为宽表"
        )
        self.mode_action.setText(self._ui_text(label))
        self.mode_action.setToolTip(self._ui_text(description))
        if self.mode_button is not None:
            self.mode_button.setAccessibleName(self._ui_text(description))
            self.mode_button.setToolTip(self._ui_text(description))

    def replace_services(
        self,
        wide: TableViewService,
        long: TableViewService,
        *,
        preserve_state: bool,
        states: Mapping[str, TableViewState | None] | None = None,
        start_mode: str = "wide",
        result_columns: tuple[ResultColumnState, ...] = (),
    ) -> None:
        """Accept one prepared wide/long pair without reading rating files.

        Without ``preserve_state`` the page starts in ``start_mode``, with the views
        in ``states`` (the default view where there is none).
        """

        if not isinstance(wide, TableViewService) or not isinstance(
            long,
            TableViewService,
        ):
            raise TypeError("replace_services requires two TableViewService objects")
        for mode, service in (("wide", wide), ("long", long)):
            available = {profile.name for profile in service.profiles}
            missing = [
                column
                for column in self._row_key_columns(mode)
                if column not in available
            ]
            if missing:
                raise ValueError(
                    f"{mode} results service is missing row-key columns: {missing}"
                )
        if preserve_state:
            self._mode_states[self.current_mode] = (
                self.table_workspace.capture_state()
            )
        else:
            self.current_mode = start_mode
            self._mode_states = {"wide": None, "long": None} | dict(states or {})
        self.wide_service = wide
        self.long_service = long
        service = self._service_for_mode(self.current_mode)
        preferred = self._mode_states[self.current_mode]
        if preferred is None:
            preferred = service.default_state(
                page_size=self._default_page_size
            )
        self.table_workspace.replace_service(
            service,
            preserve_state=True,
            preferred_state=preferred,
            preserve_selection=bool(
                preserve_state and self.current_mode == "wide"
            ),
        )
        self.table_workspace.set_row_key_columns(
            self._row_key_columns(self.current_mode)
        )
        self._mode_states[self.current_mode] = (
            self.table_workspace.capture_state()
        )
        self._update_mode_action()
        self.set_refresh_busy(False)
        self.show_error("")
        self.set_column_states(result_columns)

    def view_states(self) -> dict[str, TableViewState | None]:
        """The views of both tables now; None for one that was never shown."""

        self._mode_states[self.current_mode] = self.table_workspace.capture_state()
        return dict(self._mode_states)

    def toggle_result_mode(self) -> str:
        """Switch synchronously to the other already prepared result service."""

        self._mode_states[self.current_mode] = self.table_workspace.capture_state()
        target = "long" if self.current_mode == "wide" else "wide"
        service = self._service_for_mode(target)
        preferred = self._mode_states[target]
        if preferred is None:
            preferred = service.default_state(
                page_size=self._default_page_size
            )
        self.table_workspace.replace_service(
            service,
            preserve_state=True,
            preferred_state=preferred,
            preserve_selection=False,
        )
        self.table_workspace.set_row_key_columns(self._row_key_columns(target))
        self.current_mode = target
        self._mode_states[target] = self.table_workspace.capture_state()
        self._update_mode_action()
        self.show_error("")
        return target

    def replace_service(
        self,
        service: TableViewService,
        *,
        preserve_state: bool,
    ) -> None:
        """Backward-compatible replacement of the professional wide service."""

        self.replace_services(
            service,
            self.long_service,
            preserve_state=preserve_state,
        )

    def set_refresh_busy(self, busy: bool) -> None:
        self._refresh_busy = bool(busy)
        source = "刷新中…" if self._refresh_busy else "刷新结果"
        self.refresh_action.setText(self._ui_text(source))
        self.refresh_action.setEnabled(not self._refresh_busy)

    def retranslate_ui(self, _language: str | None = None) -> None:
        """Refresh dynamic mode/refresh chrome without replacing either view."""

        self.table_workspace.retranslate_ui()
        self.manage_columns_action.setText(self._ui_text("管理新增列…"))
        self._sync_columns()
        self.set_refresh_busy(self._refresh_busy)
        self._update_mode_action()

    def show_error(self, message: str) -> None:
        text = str(message)
        self.error_label.setText(text)
        self.error_label.setVisible(bool(text))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.leave_project()
        self.column_tasks.cancel()
        self.table_workspace.close()
        super().closeEvent(event)


__all__ = ["QtQcResultsPage"]
