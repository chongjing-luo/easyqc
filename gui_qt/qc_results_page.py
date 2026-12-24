"""Direct read-only Qt page for one accepted QC results projection."""

from __future__ import annotations

from collections.abc import Callable, Mapping

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from core.table_view_service import TableViewService
from gui_qt.i18n import LanguageController, translate_ui_text
from gui_qt.table_workspace import QtTableWorkspace
from gui_qt.theme import CONTROL_SPACING, TABLE_PAGE_MARGINS, tool_icon
from models.derived_formula import DerivedColumnFormula
from models.table_view_state import TableViewState


class _QtQcResultsTableWorkspace(QtTableWorkspace):
    """Localize only the results presentation over shared Table behavior."""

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
        # Columns added by "新增列 › Python" live only in this view; a results
        # refresh replaces the wide table and clears them (the user re-runs).
        self.wide_version = 0
        self.python_columns: tuple[str, ...] = ()
        # (columns, code) of the runs that made them, for the export's journal
        # entry: the code is kept nowhere else.
        self.python_runs: tuple[tuple[tuple[str, ...], str], ...] = ()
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
        layout.addWidget(self.table_workspace, 1)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("qcResultsError")
        self.error_label.setProperty("role", "error")
        self.error_label.setAccessibleName("质控结果错误")
        self.error_label.setWordWrap(True)
        self.error_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.error_label.hide()
        layout.addWidget(self.error_label)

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

        cleared = tuple(
            column
            for column in self.python_columns
            if column not in {profile.name for profile in wide.profiles}
        )
        self.wide_service = wide
        self.long_service = long
        self.wide_version += 1
        self.python_columns = ()
        self.python_runs = ()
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
        if cleared and self.language is not None:
            sep = self.language.list_separator()
            self.table_workspace.derive_status_label.setText(
                self.language.tr("python.results_cleared", columns=sep.join(cleared))
            )

    def view_states(self) -> dict[str, TableViewState | None]:
        """The views of both tables now; None for one that was never shown."""

        self._mode_states[self.current_mode] = self.table_workspace.capture_state()
        return dict(self._mode_states)

    def wide_frame(self) -> tuple[pd.DataFrame, int]:
        """Return the whole wide results table and its version (Qt thread)."""

        return self.wide_service.source_frame(), self.wide_version

    def add_python_columns(
        self,
        frame: pd.DataFrame,
        added: tuple[str, ...],
        version: int,
        code: str = "",
    ) -> None:
        """Show columns computed by Python in the wide view (not persisted)."""

        if version != self.wide_version:
            message = (
                self.language.tr("python.results_stale")
                if self.language is not None
                else "结果在运行后已刷新，请重新运行后再添加"
            )
            raise ValueError(message)
        previous = self.python_columns
        runs = self.python_runs
        self.replace_services(
            TableViewService(frame),
            self.long_service,
            preserve_state=True,
        )
        self.python_columns = tuple(dict.fromkeys([*previous, *added]))
        self.python_runs = (*runs, (tuple(added), code))
        if self.current_mode != "wide":
            self.toggle_result_mode()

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
        self.set_refresh_busy(self._refresh_busy)
        self._update_mode_action()

    def show_error(self, message: str) -> None:
        text = str(message)
        self.error_label.setText(text)
        self.error_label.setVisible(bool(text))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self.table_workspace.close()
        super().closeEvent(event)


__all__ = ["QtQcResultsPage"]
