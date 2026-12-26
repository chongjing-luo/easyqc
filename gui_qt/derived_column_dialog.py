"""Safe one-time EasyQC Formula dialog for an authoritative table."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from PySide6.QtCore import QEvent, QSettings, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QComboBox,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.assignment import (
    assign_rater_column,
    check_rater_names,
    count_assigned,
    parse_rater_names,
)
from core.column_types import column_types
from core.formula_engine import (
    FormulaEngine,
    FormulaEvaluation,
    FormulaEvaluationError,
)
from core.formula_parser import FormulaError, ParsedFormula
from core.result_column import PYTHON, ResultColumn
from core.row_scope import FilteredRows, RowScopeError, SelectedRows, row_mask
from gui_qt.independent_windows import make_independent, place_table_window
from gui_qt.field_help import (
    install_field_help,
    install_item_help,
    install_tab_help,
    keyed_item_help,
)
from gui_qt.formula_editor import FormulaEditorWidget
from gui_qt.python_column_page import PythonColumnPage, PythonTabConfig
from gui_qt.table_model import DataFrameTableModel, content_column_width, display_value
from gui_qt.task_runner import RevisionedTaskController
from gui_qt.empty_state import EmptyStateOverlay
from gui_qt.i18n import get_or_create_language_controller, translate_ui_text
from gui_qt.theme import (
    configure_data_grid,
    set_button_role,
    segmented_control,
    set_label_tone,
    size_window_to_screen,
    tool_icon,
)
from models.derived_formula import DerivedColumnFormula

# A preview task: off the GUI thread, it returns ("formula", …) or
# ("assignment", …) and what the dialog needs to show that result.
_PreviewJob = Callable[[], tuple[str, tuple[Any, ...]]]


@dataclass(frozen=True)
class ResultsTarget:
    """Keeping a new column in the results table, as well as writing it to the list.

    ``save_formula`` (formula, rows to compute) runs on a worker and returns the
    column's name. ``editing`` is the column being changed; it stays where it is.
    """

    save_formula: Callable[[DerivedColumnFormula, tuple[str, ...] | None], str]
    python: PythonTabConfig
    editing: ResultColumn | None = None


class DerivedColumnDialog(QDialog):
    """Preview one formula, then commit it against a context-owned full source."""

    busyChanged = Signal(bool)
    columnCommitted = Signal(str)
    pythonApplied = Signal(object)

    def __init__(
        self,
        preview_source: pd.DataFrame,
        persist_column: Callable[[DerivedColumnFormula, bool], str],
        parent: QWidget | None = None,
        *,
        row_count: int = 0,
        existing_columns: tuple[str, ...] = (),
        assignment_handler: Callable[..., str] | None = None,
        allow_overwrite: bool = False,
        python: PythonTabConfig | None = None,
        filtered_rows: FilteredRows | None = None,
        score_options: Mapping[str, tuple[str, ...]] | None = None,
        results: ResultsTarget | None = None,
    ) -> None:
        """Open the window on ``preview_source``, the whole table to preview.

        ``preview_source`` is taken over as it is, not copied: a deep copy of
        a large table kept the GUI thread busy every time the window opened.
        The caller hands over a table that nobody modifies afterwards (every
        caller passes a detached copy). The dialog only reads it; previews
        and the check before a commit read it off the GUI thread as well.
        """
        super().__init__(parent)
        if not isinstance(preview_source, pd.DataFrame):
            raise TypeError("DerivedColumnDialog preview source must be a DataFrame")
        if preview_source.columns.empty:
            raise ValueError("新增列预览来源至少需要一个列")
        if not callable(persist_column):
            raise TypeError("DerivedColumnDialog requires a persistence callback")
        # The whole table: "预览结果" computes and shows every row.
        self._preview_source = preview_source
        self._persist_column = persist_column
        self._row_count = max(int(row_count), 0)
        self._existing_columns = frozenset(str(c) for c in existing_columns) or frozenset(
            str(c) for c in self._preview_source.columns
        )
        self._assignment_handler = assignment_handler
        # Where the column goes can be chosen (the results page), or it is the list.
        self._results = results
        self._list_python = python
        # "只计算筛选出的行": the rows the table filter showed when this window
        # opened, kept by easyqcid. None hides the option (no table filter).
        self._filtered_rows = filtered_rows
        self._scope_mask: np.ndarray | None = None
        self._scope_ids: tuple[str, ...] = ()
        self._filter_changed = False
        if filtered_rows is not None and filtered_rows.easyqcids:
            try:
                mask = row_mask(self._preview_source, filtered_rows.easyqcids)
            except RowScopeError:
                mask = None
            if mask is not None:
                self._scope_mask = mask
                self._scope_ids = SelectedRows(
                    self._preview_source.loc[mask, "easyqcid"]
                    .astype("string")
                    .str.strip(),
                    filtered_rows.filter,
                )
        self._allow_overwrite = bool(allow_overwrite)
        self._engine = FormulaEngine()
        self._revision = 0
        self._pending_request: (
            tuple[int, tuple[str, Any]] | None
        ) = None
        self.committed_column = ""

        self.setObjectName("derivedColumnDialog")
        self.setWindowTitle("新增列")
        self.setAccessibleName("使用快捷模板或 EasyQC 公式生成新列")
        make_independent(self)

        self.task_controller = RevisionedTaskController(self)
        self.task_controller.resultReady.connect(self._handle_commit_result)
        self.task_controller.errorRaised.connect(self._handle_commit_error)
        self.task_controller.busyChanged.connect(self._background_busy_changed)
        # "预览结果" computes the whole table on a task of its own.
        self.preview_controller = RevisionedTaskController(self)
        self.preview_controller.resultReady.connect(self._handle_preview_result)
        self.preview_controller.errorRaised.connect(self._handle_preview_error)
        self.preview_controller.busyChanged.connect(self._preview_busy_changed)
        self._preview_revision = 0
        # What the running preview was started from. A result for other
        # inputs (the formula was edited, the mode page changed) is dropped.
        self._preview_key: tuple[Any, ...] | None = None

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)
        content = QWidget(self)
        content.setObjectName("derivedColumnContent")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(20, 16, 20, 12)
        content_layout.setSpacing(0)
        outer_layout.addWidget(content, 1)
        # The dialog is for writing the rule: choose how (tabs on top), name
        # the column, edit, then check a one-line result. The full result
        # table opens in its own window ("查看全部行…").
        # No scroll area: without the result table the editor fits, and a
        # scroll area's preferred-height maths showed a needless scrollbar.
        top = QWidget(content)
        top.setObjectName("derivedColumnEditorArea")
        self.editor_area = top
        layout = QVBoxLayout(top)
        layout.setContentsMargins(0, 0, 0, 6)
        layout.setSpacing(10)
        content_layout.addWidget(top, 1)
        # One compact row: name, then the optional overwrite switch. It sits
        # under the mode tabs, at the top of the modes that need a name.
        self.name_row = QWidget(self)
        self.name_row.setObjectName("derivedColumnNameRow")
        name_row = QHBoxLayout(self.name_row)
        name_row.setContentsMargins(0, 2, 0, 6)
        self._name_label = QLabel("新列名", self)
        self.name_edit = QLineEdit(self)
        self.name_edit.setObjectName("derivedColumnName")
        self.name_edit.setAccessibleName("新列名")
        self.name_edit.setPlaceholderText("例如：scan_key 或 qc_pass")
        self._name_label.setBuddy(self.name_edit)
        self.overwrite_check = QCheckBox(
            "覆盖同名列(以当前数据重新计算并替换现有值)",
            self,
        )
        self.overwrite_check.setObjectName("derivedColumnOverwrite")
        self.overwrite_check.setAccessibleName("覆盖同名列")
        self.overwrite_check.setVisible(self._allow_overwrite)
        name_row.addWidget(self._name_label)
        name_row.addWidget(self.name_edit, 1)
        name_row.addWidget(self.overwrite_check)
        # Kept as the tabs' tooltip: a line of its own cost the preview space.
        self._helper_label = None
        helper_text = (
            "快捷模板和高级公式共用同一套计算规则，只写入最终普通列。"
            "需要的函数没有时，可以在“设置 › 函数库”里用 Python 添加。"
        )

        columns = tuple(str(column) for column in self._preview_source.columns)
        # Read off the table's dtypes; the table itself is neither copied nor changed.
        types = column_types(self._preview_source, score_options)

        # Mode tabs: quick template (default) / advanced formula / Python /
        # rater assignment. Quick template and advanced formula are two views
        # of one formula editor: the editor moves to whichever of the two pages
        # is shown, so the current formula is shared. Rater assignment is
        # hidden when its handler is not provided.
        self.mode_tabs = QTabWidget(self)
        self.mode_tabs.setObjectName("derivedColumnModes")
        self.mode_tabs.setAccessibleName("新增列方式")
        self.mode_tabs.setToolTip(helper_text)

        self.quick_page = QWidget(self)
        self.quick_page.setObjectName("derivedColumnQuickPage")
        quick_layout = QVBoxLayout(self.quick_page)
        quick_layout.setContentsMargins(0, 6, 0, 0)
        self.advanced_page = QWidget(self)
        self.advanced_page.setObjectName("derivedColumnAdvancedPage")
        advanced_layout = QVBoxLayout(self.advanced_page)
        advanced_layout.setContentsMargins(0, 6, 0, 0)
        self.editor = FormulaEditorWidget(
            columns,
            self.quick_page,
            side_by_side=True,
            column_types=types,
        )
        self.editor.setObjectName("derivedColumnFormulaEditor")
        self.editor.setAccessibleName("新增列公式编辑器")
        self.editor.validationError.connect(self._formula_validation_changed)
        # The editor's own quick/advanced switch is driven by the dialog tabs.
        self.editor.tabs.tabBar().hide()
        self.editor.tabs.setDocumentMode(True)
        quick_layout.addWidget(self.editor)
        self._placing_editor = False
        self.mode_tabs.addTab(self.quick_page, "快捷模板")
        self.mode_tabs.addTab(self.advanced_page, "高级公式")

        self.python_page: PythonColumnPage | None = None
        if python is not None:
            self.python_page = PythonColumnPage(
                python if results is None else results.python,
                self,
                columns=self._preview_source.columns,
            )
            self.python_page.resultChanged.connect(self._python_result_changed)
            self.python_page.busyChanged.connect(self._python_busy_changed)
            # Its large window and template windows go with this one.
            self.finished.connect(lambda _result: self.python_page.close_windows())
            self.mode_tabs.addTab(self.python_page, "Python")

        self.assignment_page = self._build_assignment_page()
        self.mode_tabs.addTab(self.assignment_page, "评分者分配")

        if self._assignment_handler is None:
            self.mode_tabs.removeTab(self.mode_tabs.indexOf(self.assignment_page))
        self.mode_tabs.currentChanged.connect(lambda _idx: self._clear_error_and_preview())
        self.mode_tabs.currentChanged.connect(lambda _idx: self._place_formula_editor())
        self.mode_tabs.currentChanged.connect(lambda _idx: self._sync_mode_controls())
        self.mode_tabs.currentChanged.connect(lambda _idx: self._place_name_row())
        self.mode_tabs.currentChanged.connect(lambda _idx: self._fit_mode_tabs())
        self.editor.tabs.currentChanged.connect(self._editor_view_changed)
        layout.addWidget(self.mode_tabs, 1)
        self._place_name_row()
        self._fit_mode_tabs()

        # Which rows to compute: shown only for a table that can be filtered.
        self.scope_row = QWidget(content)
        self.scope_row.setObjectName("derivedColumnScopeRow")
        scope_layout = QVBoxLayout(self.scope_row)
        scope_layout.setContentsMargins(0, 8, 0, 8)
        scope_layout.setSpacing(2)
        self.scope_check = QCheckBox("只计算筛选出的行", self.scope_row)
        self.scope_check.setObjectName("derivedColumnScope")
        self.scope_check.setAccessibleName("只计算筛选出的行")
        self.scope_check.setToolTip(
            "范围是打开本窗口时表格筛选出的行（按 easyqcid 记住）。"
            "勾选后，预览和生成都只用这些行。"
        )
        scope_layout.addWidget(self.scope_check)
        # The explanation lines start under the checkbox text, not its box.
        indent = self.style().pixelMetric(
            QStyle.PixelMetric.PM_IndicatorWidth, None, self.scope_check
        ) + self.style().pixelMetric(
            QStyle.PixelMetric.PM_CheckBoxLabelSpacing, None, self.scope_check
        )
        scope_notes = QVBoxLayout()
        scope_notes.setContentsMargins(max(indent, 0), 0, 0, 0)
        scope_notes.setSpacing(2)
        scope_layout.addLayout(scope_notes)
        self.scope_hint_label = QLabel("", self.scope_row)
        self.scope_hint_label.setObjectName("derivedColumnScopeHint")
        self.scope_hint_label.setProperty("role", "secondary")
        self.scope_hint_label.setWordWrap(True)
        self.scope_hint_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        scope_notes.addWidget(self.scope_hint_label)
        self.scope_warning_label = QLabel(
            "表格现在筛选出的行和打开本窗口时不同；这里仍按打开时的行计算。"
            "要按现在的筛选计算，请重新打开本窗口。",
            self.scope_row,
        )
        self.scope_warning_label.setObjectName("derivedColumnScopeWarning")
        set_label_tone(self.scope_warning_label, "secondary", "warning")
        self.scope_warning_label.setWordWrap(True)
        self.scope_warning_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.scope_warning_label.hide()
        scope_notes.addWidget(self.scope_warning_label)
        self.scope_row.setVisible(filtered_rows is not None)
        content_layout.addWidget(self.scope_row)
        self.scope_check.toggled.connect(self._scope_toggled)

        content_layout.addWidget(self._build_destination_row(content))

        # One result line under the editor: counts, a sample, and the buttons.
        result_bar = QFrame(content)
        result_bar.setObjectName("derivedColumnResultBar")
        result_bar.setProperty("role", "paneBelow")
        result_layout = QHBoxLayout(result_bar)
        result_layout.setContentsMargins(0, 10, 0, 0)
        result_layout.setSpacing(10)
        content_layout.addWidget(result_bar)
        # What the result line shows: the last preview with its counts and a
        # sample, the hint until there is one, or "正在计算…" while one runs.
        self.result_line = QWidget(result_bar)
        result_text = QVBoxLayout(self.result_line)
        result_text.setContentsMargins(0, 0, 0, 0)
        result_text.setSpacing(1)
        result_layout.addWidget(self.result_line, 1)
        self.preview_summary_label = QLabel("", self.result_line)
        self.preview_summary_label.setObjectName("derivedColumnPreviewSummary")
        self.preview_summary_label.setProperty("role", "meta")
        self.preview_summary_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        result_text.addWidget(self.preview_summary_label)
        self.preview_sample_label = QLabel("", self.result_line)
        self.preview_sample_label.setObjectName("derivedColumnPreviewSample")
        self.preview_sample_label.setProperty("role", "meta")
        self.preview_sample_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        result_text.addWidget(self.preview_sample_label)
        self.preview_hint_label = QLabel(
            "点「预览结果」对全部行计算；结果和逐行错误在单独窗口中查看。",
            self.result_line,
        )
        self.preview_hint_label.setObjectName("derivedColumnPreviewHint")
        self.preview_hint_label.setProperty("role", "meta")
        self.preview_hint_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        result_text.addWidget(self.preview_hint_label)
        self.preview_busy_label = QLabel("", result_bar)
        self.preview_busy_label.setObjectName("derivedColumnPreviewBusy")
        self.preview_busy_label.setProperty("role", "meta")
        self.preview_busy_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.preview_busy_label.hide()
        result_layout.addWidget(self.preview_busy_label, 1)
        self.preview_button = QPushButton("预览结果", result_bar)
        self.preview_button.setAccessibleName("对全部行计算并预览新增列结果和逐行错误")
        set_button_role(self.preview_button, "secondary")
        self.preview_button.setIcon(tool_icon("play"))
        result_layout.addWidget(self.preview_button, 0, Qt.AlignVCenter)
        self.view_rows_button = QPushButton("查看全部行…", result_bar)
        self.view_rows_button.setObjectName("derivedColumnViewRows")
        self.view_rows_button.setAccessibleName("在单独窗口中查看新增列全部行预览")
        set_button_role(self.view_rows_button, "secondary")
        self.view_rows_button.setIcon(tool_icon("table"))
        self.view_rows_button.setEnabled(False)
        self.view_rows_button.clicked.connect(
            lambda _checked=False: self.open_preview_window()
        )
        result_layout.addWidget(self.view_rows_button, 0, Qt.AlignVCenter)

        # The result table: its own non-modal window, a child of this dialog
        # so it stays usable while the dialog is open.
        self.preview_window = QDialog(self)
        self.preview_window.setObjectName("derivedColumnPreviewWindow")
        make_independent(self.preview_window)
        self.preview_window.setWindowTitle("新增列预览")
        self.preview_window.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.preview_window.installEventFilter(self)
        bottom = self.preview_window
        layout = QVBoxLayout(bottom)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        preview_header = QHBoxLayout()
        preview_header.setSpacing(10)
        self.preview_title_label = QLabel("预览（全部行）", bottom)
        self.preview_title_label.setObjectName("derivedColumnPreviewTitle")
        self.preview_title_label.setProperty("role", "cardTitle")
        preview_header.addWidget(self.preview_title_label)
        self.preview_window_summary_label = QLabel("", bottom)
        self.preview_window_summary_label.setObjectName("derivedColumnWindowSummary")
        self.preview_window_summary_label.setProperty("role", "meta")
        self.preview_window_summary_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        preview_header.addWidget(self.preview_window_summary_label, 1)
        self.preview_filter_combo = QComboBox(bottom)
        self.preview_filter_combo.setObjectName("derivedColumnPreviewFilter")
        self.preview_filter_combo.setAccessibleName("预览显示哪些行")
        self.preview_filter_combo.addItem("显示全部行", "all")
        self.preview_filter_combo.addItem("只看出错的行", "error")
        self.preview_filter_combo.addItem("只看结果为空的行", "empty")
        self.preview_filter_combo.currentIndexChanged.connect(
            lambda _index: self._show_preview_rows()
        )
        self.preview_filter_combo.setEnabled(False)  # until a formula preview exists
        preview_header.addWidget(self.preview_filter_combo)
        layout.addLayout(preview_header)

        self.preview_table = QTableView(bottom)
        self.preview_table.setObjectName("derivedColumnPreview")
        self.preview_table.setAccessibleName("新增列全部行预览")
        self.preview_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preview_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.preview_table.setAlternatingRowColors(True)
        configure_data_grid(self.preview_table, row_height=28, header_height=32)
        self.preview_table.horizontalHeader().setStretchLastSection(True)
        self.preview_model = DataFrameTableModel(None, self)
        self.preview_table.setModel(self.preview_model)
        self.preview_empty_state = EmptyStateOverlay(
            self.preview_table,
            glyph="play",
            title_key="derive.preview_empty_title",
            hint_key="derive.preview_empty_hint",
            language=get_or_create_language_controller(),
        )
        layout.addWidget(self.preview_table, 1)
        layout = outer_layout
        # Rows of the last formula preview; the filter picks what is shown.
        self._preview_rows: pd.DataFrame | None = None
        self._preview_mode: str | None = None
        self._preview_masks: dict[str, pd.Series] = {}
        self._preview_headers: tuple[str, ...] = ()
        self._preview_translatable_headers: tuple[int, ...] = ()
        self._preview_translatable_columns: tuple[int, ...] = ()

        # The decision lives in a footer bar: errors on the left, then the
        # buttons, separated from the content by a hairline.
        footer = QFrame(self)
        footer.setObjectName("derivedColumnFooter")
        footer.setProperty("role", "dialogFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(20, 10, 20, 10)
        footer_layout.setSpacing(16)
        layout.addWidget(footer)
        self.error_label = QLabel("", footer)
        self.error_label.setObjectName("derivedColumnError")
        self.error_label.setAccessibleName("新增列错误")
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.error_label.hide()
        footer_layout.addWidget(self.error_label, 1)
        footer_layout.addStretch(0)

        self.button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self.generate_button = self.button_box.button(
            QDialogButtonBox.StandardButton.Save
        )
        self.cancel_button = self.button_box.button(
            QDialogButtonBox.StandardButton.Cancel
        )
        self.generate_button.setText("生成列")
        self.cancel_button.setText("取消")
        self.generate_button.setAccessibleName("确认计算完整数据并写入新列")
        self.cancel_button.setAccessibleName("取消新增列")
        set_button_role(self.generate_button, "primary")
        set_button_role(self.cancel_button, "secondary")
        footer_layout.addWidget(self.button_box, 0, Qt.AlignRight | Qt.AlignVCenter)

        self.preview_button.clicked.connect(self.preview)
        self.generate_button.clicked.connect(self._request_commit)
        self.cancel_button.clicked.connect(self.reject)
        self.mode_tabs.currentChanged.connect(lambda _idx: self._sync_scope_ui())
        self.overwrite_check.toggled.connect(lambda _checked: self._sync_scope_ui())
        self.name_edit.textChanged.connect(lambda _text: self._sync_scope_ui())
        if self.python_page is not None:
            self.python_page.row_scope = self._scope_rows
        self._sync_mode_controls()
        self._set_preview_summary("", None)
        self._set_sample("")
        self._sync_scope_ui()
        self._install_help()
        self._restore_geometry()
        if results is not None and results.editing is not None:
            self._show_column(results.editing)

    # ---- where the column goes -------------------------------------------

    def _build_destination_row(self, parent: QWidget) -> QWidget:
        """ "只在结果表" or "写进总名单"; only the results page has the choice."""

        row = self.destination_row = QWidget(parent)
        row.setObjectName("derivedColumnDestination")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 2, 0, 10)
        layout.setSpacing(10)
        self.results_button = QPushButton("只在结果表", row)
        self.list_button = QPushButton("写进总名单", row)
        choice = QButtonGroup(row)
        for button in (self.results_button, self.list_button):
            button.setCheckable(True)
            button.setAccessibleName(button.text())
            choice.addButton(button)
        self.results_button.setChecked(self._results is not None)
        self.list_button.setChecked(self._results is None)
        layout.addWidget(QLabel("存到", row))
        layout.addWidget(
            segmented_control(
                row, (self.results_button, self.list_button),
                object_name="derivedColumnDestinationChoice",
            )
        )
        self.destination_hint = QLabel("", row)
        self.destination_hint.setProperty("role", "secondary")
        self.destination_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.destination_hint, 1)
        row.setVisible(self._results is not None and self._results.editing is None)
        self.results_button.toggled.connect(self._destination_changed)
        return row

    def _to_results(self) -> bool:
        return self._results is not None and self.results_button.isChecked()

    @Slot(bool)
    def _destination_changed(self, to_results: bool) -> None:
        if self.python_page is not None and self._results is not None:
            # Other rules apply: a run for the other place cannot be used.
            self.python_page.set_config(
                self._results.python if to_results else self._list_python
            )
        self._set_error("")
        self._sync_mode_controls()
        self._sync_scope_ui()

    def _sync_destination_hint(self) -> None:
        if not self._to_results():
            hint = "存现在的值，以后评分改了也不变"
        elif self._current_mode() == "python":
            hint = "评分改了以后，点一下重新运行"
        else:
            hint = "评分改了会自动重算"
        self.destination_hint.setText(translate_ui_text(hint))

    def _show_column(self, column: ResultColumn) -> None:
        """Open on a column that exists, to change how it is made."""

        self.setWindowTitle("修改列")
        if column.kind == PYTHON:
            if self.python_page is not None:
                self.python_page.code_edit.setPlainText(column.source)
                self.mode_tabs.setCurrentWidget(self.python_page)
        else:
            self.mode_tabs.setCurrentWidget(self.advanced_page)
            self.name_edit.setText(column.names[0])
            self.editor.set_formula(column.source)
        self.scope_check.setChecked(column.filter is not None and self._scope_mask is not None)

    def _install_help(self) -> None:
        """Hover help (with examples) for the fields, tabs and list items."""

        tabs = {
            self.quick_page: "help.derive.tab.quick",
            self.advanced_page: "help.derive.tab.advanced",
            self.assignment_page: "help.derive.tab.assign",
        }
        if self.python_page is not None:
            tabs[self.python_page] = "help.derive.tab.python"
        install_tab_help(self.mode_tabs, tabs)
        for widget, key in (
            (self.name_edit, "help.derive.name"),
            (self.overwrite_check, "help.derive.overwrite"),
            (self.preview_button, "help.derive.preview"),
            (self.view_rows_button, "help.derive.view_rows"),
            (self.generate_button, "help.derive.generate"),
            (self.assign_raters_edit, "help.derive.assign.raters"),
            (self.assign_per_item_spin, "help.derive.assign.per_item"),
            (self.assign_seed_edit, "help.derive.assign.seed"),
            (self.assign_strata_combo, "help.derive.assign.strata"),
        ):
            install_field_help(widget, key)
        install_item_help(
            self.preview_filter_combo,
            keyed_item_help(
                {
                    value: f"help.derive.preview_filter.{value}"
                    for value in ("all", "error", "empty")
                },
                self.preview_filter_combo,
            ),
        )

    # ---- rows to compute ("只计算筛选出的行") ----

    def _scoped(self) -> bool:
        check = getattr(self, "scope_check", None)  # pages are built before it
        return self._scope_mask is not None and check is not None and check.isChecked()

    def _scope_rows(self) -> tuple[str, ...] | None:
        """The easyqcids to compute, or None for every row."""

        return self._scope_ids if self._scoped() else None

    @staticmethod
    def _rows_to_compute(
        frame: pd.DataFrame,
        mask: np.ndarray | None,
        scoped: bool,
    ) -> pd.DataFrame:
        """The rows a background task computes on: all of ``frame``, or the
        filtered ones (a new table; ``frame`` itself is never modified)."""

        return frame.loc[mask] if scoped else frame

    @property
    def scope_count(self) -> int:
        return int(self._scope_mask.sum()) if self._scope_mask is not None else 0

    def set_filter_changed(self, changed: bool) -> None:
        """Warn that the table's filter no longer matches this window's rows."""

        self._filter_changed = bool(changed) and self._filtered_rows is not None
        self.scope_warning_label.setVisible(self._filter_changed)

    @Slot(bool)
    def _scope_toggled(self, _checked: bool) -> None:
        # A preview or Python run belongs to the rows it was computed on.
        self._clear_preview()
        if self.python_page is not None:
            self.python_page.clear_result()
        self.assign_stats_label.setText("")
        self._set_error("")
        self._sync_scope_ui()

    def _scope_mode_hint(self, count: int, rest: int) -> str:
        mode = self._current_mode()
        n, m = f"{count:,}", f"{rest:,}"
        if mode == "assignment":
            name = self.name_edit.text().strip()
            if self._overwrite_requested() and name in self._existing_columns:
                return (
                    f"只重新分配这 {n} 行；其余 {m} 行保留原来的分配，"
                    "均衡时计入它们已分到的数量。"
                )
            return f"只给这 {n} 行分配评分者；其余 {m} 行留空。"
        if self._to_results():
            if mode == "python":
                return (
                    f"df 只含符合这个筛选条件的行（现在 {n} 行），其余 {m} 行留空；"
                    "重新运行时按同样的条件再选一次。"
                )
            return (
                f"只算符合这个筛选条件的行（现在 {n} 行），其余 {m} 行留空；"
                "以后按同样的条件重新判断。"
            )
        if mode == "python":
            return (
                f"df 只含这 {n} 行，均值、排名等整列运算也只在这些行内算；"
                f"其余 {m} 行：新增的列留空，修改的列保留原值。"
            )
        name = self.name_edit.text().strip()
        if self._overwrite_requested() and name in self._existing_columns:
            return f"只重新计算这 {n} 行；其余 {m} 行不计算，保留原值。"
        return f"只计算这 {n} 行；其余 {m} 行不计算，新列在这些行留空。"

    def _sync_scope_ui(self) -> None:
        filtered = self._filtered_rows
        busy = self._background_busy() or (
            self.python_page is not None and self.python_page.busy
        )
        self.destination_row.setEnabled(not busy)
        if filtered is not None:
            total = len(self._preview_source)
            count = self.scope_count
            available = self._scope_mask is not None
            self.scope_check.setEnabled(available and not busy)
            if not available:
                label = "只计算筛选出的行"
                hint = (
                    f"当前筛选没有匹配的行，将对全部 {total:,} 行计算。"
                    if filtered.active
                    else f"表格当前没有筛选，将对全部 {total:,} 行计算。"
                )
            else:
                if filtered.view_rows != count:
                    label = (
                        f"只计算筛选出的 {count:,} 个 easyqcid"
                        f"（表格中 {filtered.view_rows:,} 行）"
                    )
                else:
                    label = f"只计算筛选出的 {count:,} 行"
                if not self.scope_check.isChecked():
                    hint = f"未勾选：对全部 {total:,} 行计算，筛选不影响结果。"
                elif count >= total:
                    hint = f"筛选出的就是全部 {count:,} 行，结果与不勾选相同。"
                else:
                    hint = self._scope_mode_hint(count, total - count)
            self.scope_check.setText(label)
            self.scope_check.setAccessibleName(label)
            self.scope_hint_label.setText(hint)
        self._sync_preview_hints()

    def _sync_preview_hints(self) -> None:
        """Preview texts that say which rows a preview computes."""

        scoped = self._scoped()
        python = self._current_mode() == "python"
        count = f"{self.scope_count:,}"
        if python:
            hint = "点「运行」后，新增或改动的列可以在单独窗口中查看。"
        elif scoped:
            hint = f"点「预览结果」对筛选出的 {count} 行计算；结果和逐行错误在单独窗口中查看。"
        else:
            hint = "点「预览结果」对全部行计算；结果和逐行错误在单独窗口中查看。"
        self.preview_hint_label.setText(translate_ui_text(hint))
        self.preview_title_label.setText(
            f"预览（筛选出的 {count} 行）" if scoped else "预览（全部行）"
        )
        self.preview_button.setAccessibleName(
            "对筛选出的行计算并预览新增列结果和逐行错误"
            if scoped
            else "对全部行计算并预览新增列结果和逐行错误"
        )
        self.preview_empty_state.set_keys(
            "derive.preview_empty_title",
            "derive.preview_python_hint"
            if python
            else ("derive.preview_empty_hint_rows" if scoped else "derive.preview_empty_hint"),
        )

    # ---- rater assignment mode page ----

    def _build_assignment_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)
        form = QFormLayout()
        self.assign_raters_edit = QLineEdit(page)
        self.assign_raters_edit.setPlaceholderText("例如：rater1, rater2, rater3")
        self.assign_raters_edit.setAccessibleName("评分者名单")
        form.addRow("评分者（逗号分隔）", self.assign_raters_edit)
        self.assign_per_item_spin = QSpinBox(page)
        self.assign_per_item_spin.setRange(1, 20)
        self.assign_per_item_spin.setValue(1)
        self.assign_per_item_spin.setAccessibleName("每条由几人评")
        self.assign_per_item_spin.lineEdit().setAccessibleName("每条由几人评")
        form.addRow("每条由几人评", self.assign_per_item_spin)
        self.assign_seed_edit = QLineEdit(page)
        self.assign_seed_edit.setPlaceholderText("留空则每次随机")
        self.assign_seed_edit.setAccessibleName("随机种子")
        form.addRow("随机种子（可选）", self.assign_seed_edit)
        self.assign_strata_combo = QComboBox(page)
        self.assign_strata_combo.setAccessibleName("分层列")
        self.assign_strata_combo.addItem("（不分层）", None)
        # The raters are assigned on the list itself: a rating column, which
        # only the preview has, cannot be used.
        own = set(self._existing_columns)
        for column_name in self._preview_source.columns:
            if own and str(column_name) not in own:
                continue
            self.assign_strata_combo.addItem(str(column_name), str(column_name))
        form.addRow("分层列（可选）", self.assign_strata_combo)
        layout.addLayout(form)
        self.assign_stats_label = QLabel("", page)
        self.assign_stats_label.setWordWrap(True)
        self.assign_stats_label.setProperty("role", "secondary")
        layout.addWidget(self.assign_stats_label)
        hint = QLabel(
            "每条随机分给几位不同的评分者，每人分到的条数尽量相同；选了分层列时，"
            "每层里也尽量相同（分层列有空值会报错）。结果写进上面的新列：每格是分到的评分者，"
            "按填写的顺序用“; ”隔开，例如“rater1; rater3”。评分时，在模块的质控名单筛选里"
            "设“这一列 包含 rater1”即可。评分者名字要和模块里的质控员一致。",
            page,
        )
        hint.setWordWrap(True)
        hint.setProperty("role", "secondary")
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _assignment_inputs(self) -> tuple[list[str], int, int | None, str | None]:
        seed_text = self.assign_seed_edit.text().strip()
        seed = int(seed_text) if seed_text else None
        strata = self.assign_strata_combo.currentData()
        return (
            parse_rater_names(self.assign_raters_edit.text()),
            self.assign_per_item_spin.value(),
            seed,
            strata if isinstance(strata, str) and strata else None,
        )

    def _assignment_target(self) -> tuple[str, bool]:
        """The column to write and whether it replaces an existing one."""

        name = self.name_edit.text().strip()
        if not name:
            raise ValueError("请输入非空列名")
        if "." in name:
            raise ValueError("新增列名不能包含点号(.);点号保留给评分结果列")
        if name == "easyqcid":
            raise ValueError("不能把评分者分配写进 easyqcid")
        if name in self._preview_source.columns:
            if name not in self._existing_columns:
                raise ValueError(f"评分结果列不可覆盖或同名: {name}")
            if not self._overwrite_requested():
                raise ValueError(f"列已存在: {name}(勾选“覆盖同名列”可重新分配)")
            return name, True
        return name, False

    def _validate_assignment(
        self,
    ) -> tuple[str, bool, list[str], int, int | None, str | None]:
        name, replaces = self._assignment_target()
        raters, per_item, seed, strata = self._assignment_inputs()
        if not raters:
            raise ValueError("请输入评分者名单")
        raters = check_rater_names(raters)
        if per_item > len(raters):
            raise ValueError(f"每条的评分人数({per_item})不能超过评分者数({len(raters)})")
        if strata is not None and strata not in self._preview_source.columns:
            raise ValueError(f"分层列不存在: {strata}")
        return name, replaces, raters, per_item, seed, strata

    # ---- mode routing ----

    def _current_mode(self) -> str:
        page = self.mode_tabs.currentWidget()
        if page is self.assignment_page:
            return "assignment"
        if self.python_page is not None and page is self.python_page:
            return "python"
        return "formula"

    def _place_formula_editor(self) -> None:
        """Show the shared formula editor on the quick or advanced page."""

        page = self.mode_tabs.currentWidget()
        if page not in (self.quick_page, self.advanced_page):
            return
        self._placing_editor = True
        try:
            if self.editor.parentWidget() is not page:
                page.layout().addWidget(self.editor)
            self.editor.tabs.setCurrentIndex(0 if page is self.quick_page else 1)
        finally:
            self._placing_editor = False

    @Slot(int)
    def _editor_view_changed(self, index: int) -> None:
        """Keep the dialog tab in step when code switches the editor view."""

        if self._placing_editor:
            return
        target = self.quick_page if index == 0 else self.advanced_page
        if self.mode_tabs.currentWidget() is not target:
            self.mode_tabs.setCurrentWidget(target)

    def _fit_mode_tabs(self) -> None:
        """Size the mode area to the page shown, not the tallest page."""

        current = self.mode_tabs.currentIndex()
        for index in range(self.mode_tabs.count()):
            page = self.mode_tabs.widget(index)
            vertical = QSizePolicy.Preferred if index == current else QSizePolicy.Ignored
            page.setSizePolicy(QSizePolicy.Preferred, vertical)
        self.mode_tabs.updateGeometry()

    def _place_name_row(self) -> None:
        """Put the name row at the top of the current mode, under the tabs.

        Python names its own columns, so it shows no name row. Rater
        assignment suggests "rater" when no name has been typed yet.
        """

        page = self.mode_tabs.currentWidget()
        mode = self._current_mode()
        if page is None or mode == "python":
            self.name_row.hide()
            return
        if mode == "assignment" and not self.name_edit.text().strip():
            self.name_edit.setText("rater")
        layout = page.layout()
        if layout is not None and layout.indexOf(self.name_row) != 0:
            layout.insertWidget(0, self.name_row)
        self.name_row.show()

    def _sync_mode_controls(self) -> None:
        python = self._current_mode() == "python"
        self.overwrite_check.setVisible(
            self._allow_overwrite and not python and not self._to_results()
        )
        self.preview_button.setVisible(not python)
        self._sync_destination_hint()
        if python and self.python_page is not None:
            self.generate_button.setText(self.python_page.apply_label())
            busy = self._background_busy()
            self.generate_button.setEnabled(not busy and self.python_page.applicable)
        else:
            self.generate_button.setText("生成列")
            self.generate_button.setEnabled(not self._background_busy())
        if self._results is not None and self._results.editing is not None:
            self.generate_button.setText("保存修改")

    @Slot()
    def _python_result_changed(self) -> None:
        page = self.python_page
        if page is None:
            return
        result = page.result
        if result is not None and result.frame is not None and result.changes is not None:
            self._render_python_preview(result.frame, result.changes)
        else:
            self._clear_preview()
        self._sync_mode_controls()

    @Slot(bool)
    def _python_busy_changed(self, busy: bool) -> None:
        self._sync_mode_controls()
        self._sync_scope_ui()
        self.busyChanged.emit(bool(busy) or self._background_busy())

    def _render_python_preview(self, frame: pd.DataFrame, changes) -> None:
        if self._scoped() and "easyqcid" in frame.columns:
            # The run saw only these rows; the others are not computed.
            keep = (
                frame["easyqcid"].astype("string").str.strip()
                .isin(set(self._scope_ids)).fillna(False).to_numpy(dtype=bool)
            )
            frame = frame.loc[keep]
        changed = [*changes.added, *changes.modified_names]
        identity = ["easyqcid"] if "easyqcid" in frame.columns else []
        columns = [*identity, *(c for c in changed if c in frame.columns and c not in identity)]
        if not changed:
            columns = [str(c) for c in frame.columns]
        self._render_plain_preview(frame.loc[:, columns])

    def _clear_error_and_preview(self) -> None:
        self._set_error("")
        # A preview belongs to the mode that made it: switching between the
        # quick and advanced views keeps it (same formula), switching to
        # Python or rater assignment does not.
        mode = self._current_mode()
        if self._preview_rows is not None and mode != self._preview_mode:
            self._clear_preview()
            if mode == "python":
                self._python_result_changed()
        self._sync_preview_hints()

    def _overwrite_requested(self) -> bool:
        return (
            self._allow_overwrite
            and self.overwrite_check.isChecked()
            and not self._to_results()
        )

    def _request_formula(self) -> DerivedColumnFormula:
        request = DerivedColumnFormula(
            self.name_edit.text(),
            self.editor.formula(),
        )
        if "." in request.name:
            raise ValueError("新增列名不能包含点号(.);点号保留给评分结果列")
        if self._to_results():
            if request.name in self._preview_source.columns:
                raise ValueError(
                    f"列已存在: {request.name}。要改结果表里新增的列，请到“管理新增列”"
                )
            return request
        if request.name in self._preview_source.columns:
            is_rating_column = request.name not in self._existing_columns
            if is_rating_column:
                raise ValueError(f"评分结果列不可覆盖或同名: {request.name}")
            if not self._overwrite_requested():
                raise ValueError(
                    f"列已存在: {request.name}(勾选“覆盖同名列”可重新计算)"
                )
        return request

    def preview(self) -> bool:
        """Start a preview and return at once; its rows arrive when it is done.

        False means nothing was started: the inputs are wrong (the reason is
        in the error label) or a task is still running.
        """

        mode = self._current_mode()
        if mode == "python" and self.python_page is not None:
            return self.python_page.run()
        if self._background_busy():
            return False
        try:
            job = (
                self._start_assignment_preview()
                if mode == "assignment"
                else self._start_formula_preview()
            )
        except (ArithmeticError, FormulaError, TypeError, ValueError) as exc:
            self._set_error(str(exc))
            return False
        self._preview_revision += 1
        self._preview_key = self._preview_input_key()
        self.preview_controller.submit(self._preview_revision, job)
        return True

    def _preview_input_key(self) -> tuple[Any, ...]:
        """What a preview is computed from; a result for other inputs is stale."""

        mode = self._current_mode()
        if mode == "assignment":
            return (
                mode,
                self.name_edit.text(),
                self.assign_raters_edit.text(),
                self.assign_per_item_spin.value(),
                self.assign_seed_edit.text(),
                self.assign_strata_combo.currentData(),
                self._scoped(),
            )
        return (mode, self.name_edit.text(), self.editor.formula(), self._scoped())

    def _preview_inputs(self) -> tuple[pd.DataFrame, np.ndarray | None, bool]:
        """Data a preview task may read off the GUI thread."""

        return self._preview_source, self._scope_mask, self._scoped()

    def _start_formula_preview(self) -> _PreviewJob:
        """Collect what to compute on the GUI thread; the task does the rest.

        Parsing is cheap, so it happens here. The whole-table evaluation is
        what used to freeze the window: it runs in the task, on an engine of
        its own (``self._engine`` stays on the GUI thread).
        """

        request = self._request_formula()
        parsed = self._engine.parser.parse(request.expression)
        frame, mask, scoped = self._preview_inputs()
        rows_to_compute = self._rows_to_compute

        def job() -> tuple[str, tuple[Any, ...]]:
            source = rows_to_compute(frame, mask, scoped)
            evaluation = FormulaEngine().evaluate(source, parsed)
            return "formula", (request, parsed, source, evaluation)

        return job

    def _start_assignment_preview(self) -> _PreviewJob:
        """Same split as the formula preview: the inputs here, the work there."""

        name, replaces, raters, per_item, seed, strata = self._validate_assignment()
        frame, mask, scoped = self._preview_inputs()
        rows_to_compute = self._rows_to_compute
        # Rows outside the filter keep their raters; their load counts.
        kept = replaces and scoped

        def job() -> tuple[str, tuple[Any, ...]]:
            source = rows_to_compute(frame, mask, scoped)
            prior = count_assigned(frame.loc[~mask, name], raters) if kept else None
            values = assign_rater_column(
                source, raters, per_item, seed=seed, strata=strata, prior_counts=prior,
            )
            return (
                "assignment",
                (
                    name, raters, per_item, strata, source, values,
                    count_assigned(values, raters), prior,
                ),
            )

        return job

    @Slot(int, object)
    def _handle_preview_result(self, revision: int, result: Any) -> None:
        if not self._preview_is_current(revision):
            return
        kind, payload = result
        if kind == "assignment":
            self._render_assignment_preview(*payload)
        else:
            request, parsed, source, evaluation = payload
            self._render_preview(request, parsed, source, evaluation)
            self._set_error(self._row_error_summary(evaluation))

    @Slot(int, object)
    def _handle_preview_error(self, revision: int, error: object) -> None:
        if not self._preview_is_current(revision):
            return
        self._set_error(str(error))

    def _preview_is_current(self, revision: int) -> bool:
        """The latest preview, started from what the dialog still shows."""

        return (
            revision == self._preview_revision
            and self._preview_key == self._preview_input_key()
        )

    def _render_assignment_preview(
        self,
        name: str,
        raters: list[str],
        per_item: int,
        strata: str | None,
        source: pd.DataFrame,
        values: pd.Series,
        counts: dict[str, int],
        prior: dict[str, int] | None,
    ) -> None:
        """Show the assignment the preview task computed, with its statistics."""

        stats = ", ".join(f"{rater}: {count}" for rater, count in counts.items())
        strata_note = (
            f" ｜ 按 {strata} 分层（层内均衡）" if strata is not None else ""
        )
        rows = len(source)
        share = rows * per_item / len(raters)
        expected = f"{share:.0f}" if share.is_integer() else f"{share:.1f}"
        if prior is not None:
            totals = ", ".join(
                f"{rater}: {counts[rater] + prior[rater]}" for rater in raters
            )
            self.assign_stats_label.setText(
                f"预览统计（筛选出的 {rows:,} 行）: {stats} ｜ "
                f"连同其余行原来的分配，每人合计 {totals}{strata_note}"
            )
        elif self._scoped():
            self.assign_stats_label.setText(
                f"预览统计（筛选出的 {rows:,} 行）: {stats} ｜ "
                f"筛选出的 {rows} 行 × 每条 {per_item} 人 ≈ 每人 {expected} 条{strata_note}"
            )
        else:
            self.assign_stats_label.setText(
                f"预览统计（全部 {rows:,} 行）: {stats} ｜ "
                f"{rows} 行 × 每条 {per_item} 人 ≈ 每人 {expected} 条{strata_note}"
            )
        shown = {"easyqcid": source["easyqcid"]} if "easyqcid" in source.columns else {}
        if strata is not None and strata != "easyqcid":
            shown[strata] = source[strata]
        shown[name] = values
        self._render_plain_preview(pd.DataFrame(shown))
        self._set_error("")

    # ---- preview table ----------------------------------------------------

    def _set_preview_summary(self, text: str, tone: str | None) -> None:
        for label in (self.preview_summary_label, self.preview_window_summary_label):
            label.setText(text)
            set_label_tone(label, "meta", tone)
        has_rows = self._preview_rows is not None
        self.preview_hint_label.setVisible(not text)
        self.preview_summary_label.setVisible(bool(text))
        self.view_rows_button.setEnabled(has_rows)
        name = self.name_edit.text().strip()
        self.preview_window.setWindowTitle(
            translate_ui_text("新增列预览") + (f" — {name}" if name else "")
        )

    def _set_sample(self, text: str) -> None:
        self.preview_sample_label.setText(text)
        self.preview_sample_label.setVisible(bool(text))

    @staticmethod
    def _sample_text(identity: pd.Series, values: pd.Series, bad: pd.Series) -> str:
        """One worked example: the first row with a usable result."""

        good = (~bad.reset_index(drop=True)).to_numpy()
        if not good.any():
            return ""
        position = int(good.argmax())
        # Chinese source text; the language controller localizes it with a
        # pattern that keeps the two values as they are.
        row = display_value(identity.iloc[position]).replace("\n", " ")
        value = display_value(values.iloc[position]).replace("\n", " ")
        return f"示例：{row} → {value}"

    def open_preview_window(self) -> QDialog | None:
        """Show every row of the last preview in its own (maximizable) window."""

        if self._preview_rows is None:
            return None
        window = self.preview_window
        if not window.isVisible():
            place_table_window(window, self, self._WINDOW_GEOMETRY_KEY)
        window.show()
        window.raise_()
        window.activateWindow()
        return window

    def _clear_preview(self) -> None:
        self._preview_rows = None
        self._preview_mode = None
        self._preview_masks = {}
        self.preview_model.clear()
        self._set_preview_summary("", None)
        self._set_sample("")
        self.preview_filter_combo.setEnabled(False)

    def _render_plain_preview(self, frame: pd.DataFrame) -> None:
        """Show every row of ``frame`` (Python and rater-assignment previews)."""

        self._preview_rows = frame.reset_index(drop=True)
        self._preview_mode = self._current_mode()
        self._preview_masks = {}
        self._preview_headers = tuple(str(column) for column in frame.columns)
        self._preview_translatable_headers = ()
        self._preview_translatable_columns = ()
        self.preview_filter_combo.blockSignals(True)
        self.preview_filter_combo.setCurrentIndex(0)
        self.preview_filter_combo.blockSignals(False)
        self.preview_filter_combo.setEnabled(False)
        self._set_preview_summary(f"共 {len(frame):,} 行", None)
        self._set_sample("")
        self._show_preview_rows()

    def _render_preview(
        self,
        request: DerivedColumnFormula,
        parsed: ParsedFormula,
        source: pd.DataFrame,
        evaluation: FormulaEvaluation,
    ) -> None:
        """Show the formula result for every computed row, with its referenced columns.

        ``source`` is the table the evaluation ran on.
        """

        has_identity = "easyqcid" in source.columns
        referenced = [
            column
            for column in parsed.referenced_columns
            if not (has_identity and column == "easyqcid")
        ]
        values = evaluation.values.reset_index(drop=True)
        errors = evaluation.errors.reset_index(drop=True)
        data: dict[str, Any] = {}
        data["__row__"] = (
            source["easyqcid"].reset_index(drop=True)
            if has_identity
            else pd.Series(range(1, len(source) + 1))
        )
        for column in referenced:
            data[f"__ref__{column}"] = source[column].reset_index(drop=True)
        data["__value__"] = values
        data["__error__"] = errors
        frame = pd.DataFrame(data)
        self._preview_rows = frame
        self._preview_mode = "formula"
        error_mask = errors.notna()
        empty_mask = values.isna() & ~error_mask
        self._preview_masks = {"error": error_mask, "empty": empty_mask}
        self._preview_headers = (
            "easyqcid" if has_identity else "行",
            *referenced,
            request.name,
            "错误",
        )
        last = len(self._preview_headers) - 1
        self._preview_translatable_headers = ((0,) if not has_identity else ()) + (last,)
        self._preview_translatable_columns = (last,)
        self.preview_filter_combo.setEnabled(True)
        self._set_preview_summary(
            f"共 {len(frame):,} 行 · 出错 {int(error_mask.sum()):,} 行 · "
            f"结果为空 {int(empty_mask.sum()):,} 行",
            "danger" if error_mask.any() else ("warning" if empty_mask.any() else None),
        )
        self._set_sample(
            self._sample_text(frame["__row__"], values, error_mask | empty_mask)
        )
        self._show_preview_rows()

    def _show_preview_rows(self) -> None:
        frame = self._preview_rows
        if frame is None:
            self.preview_model.clear()
            return
        choice = self.preview_filter_combo.currentData()
        mask = self._preview_masks.get(str(choice)) if choice != "all" else None
        shown = frame if mask is None else frame.loc[mask.to_numpy()]
        self.preview_model.set_frame(
            shown,
            headers=self._preview_headers,
            translatable_headers=self._preview_translatable_headers,
            translatable_columns=self._preview_translatable_columns,
        )
        header = self.preview_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        # Fit every column but the last (it stretches) to its header and
        # first rows, so identifiers and values are not cut off.
        for section in range(max(0, self.preview_model.columnCount() - 1)):
            self.preview_table.setColumnWidth(
                section, content_column_width(self.preview_table, section)
            )

    @property
    def preview_rows(self) -> pd.DataFrame:
        """Rows currently shown in the preview (after the row filter)."""

        return self.preview_model.frame()

    # ---- window size --------------------------------------------------------

    # A new key: sizes saved by the taller split layout are not reused.
    _GEOMETRY_KEY = "derived_column_dialog/size"
    _WINDOW_GEOMETRY_KEY = "derived_column_dialog/preview_window"

    def _restore_geometry(self) -> None:
        size_window_to_screen(self, width_ratio=0.62, height_ratio=0.72, max_width=1100)
        geometry = QSettings().value(self._GEOMETRY_KEY)
        if geometry is not None:
            self.restoreGeometry(geometry)

    def _save_geometry(self) -> None:
        settings = QSettings()
        settings.setValue(self._GEOMETRY_KEY, self.saveGeometry())

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        # Hide, not Close: a window that was never opened is closed too, and its
        # size then is the tiny one it was created with.
        if (
            watched is getattr(self, "preview_window", None)
            and event.type() == QEvent.Type.Hide
        ):
            QSettings().setValue(self._WINDOW_GEOMETRY_KEY, watched.saveGeometry())
        return super().eventFilter(watched, event)

    def done(self, result: int) -> None:
        # A preview still running belongs to a window that is going away:
        # drop its result and tell the owner the window is no longer busy.
        self.preview_controller.cancel()
        self._save_geometry()
        self.preview_window.close()
        if self.python_page is not None:
            self.python_page.shutdown()
        super().done(result)

    @Slot()
    def release(self) -> None:
        """Destroy the closed window, and with it its copy of the table.

        Destroying it would wait for a task that still runs (a script that was
        told to stop), so that is let end first.
        """

        controllers = [self.task_controller, self.preview_controller]
        if self.python_page is not None:
            controllers.append(self.python_page.controller)
        if all(controller.idle for controller in controllers):
            self.deleteLater()
        else:
            QTimer.singleShot(500, self.release)

    @staticmethod
    def _row_error_summary(evaluation: FormulaEvaluation) -> str:
        try:
            evaluation.raise_for_errors()
        except FormulaEvaluationError as exc:
            return str(exc)
        return ""

    def _request_commit(self) -> None:
        if self._background_busy():
            return
        mode = self._current_mode()
        if mode == "python":
            self._request_python_apply()
            return
        if mode == "assignment":
            try:
                name, replaces, raters, per_item, seed, strata = self._validate_assignment()
            except (ArithmeticError, TypeError, ValueError) as exc:
                self._set_error(str(exc))
                return
            if self._assignment_handler is None:
                self._set_error("当前表格不能分配评分者")
                return
            rows = self._scope_rows()
            if replaces:
                if rows is None:
                    question = f"将重新分配并覆盖列“{name}”的现有值；该操作不可撤销。继续?"
                else:
                    rest = len(self._preview_source) - self.scope_count
                    question = (
                        f"将重新分配筛选出的 {self.scope_count:,} 行，覆盖列“{name}”在这些行的现有值；"
                        f"其余 {rest:,} 行保留原来的分配，均衡时计入它们已分到的数量。"
                        "该操作不可撤销。继续?"
                    )
                answer = QMessageBox.question(
                    self,
                    "覆盖确认",
                    question,
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            self._revision += 1
            revision = self._revision
            self._pending_request = (revision, ("assignment", name))
            self._set_error("")
            self.task_controller.submit(
                revision,
                (
                    lambda: self._assignment_handler(
                        name, raters, per_item, seed, strata, replaces
                    )
                )
                if rows is None
                else (
                    lambda: self._assignment_handler(
                        name, raters, per_item, seed, strata, replaces, rows=rows
                    )
                ),
            )
            return
        try:
            request = self._request_formula()
            # Parsing is cheap and answers a syntax error before the question
            # below; the whole-table check runs in the task that writes.
            parsed = self._engine.parser.parse(request.expression)
        except (ArithmeticError, FormulaError, TypeError, ValueError) as exc:
            self._set_error(str(exc))
            return
        overwrite = self._overwrite_requested()
        rows = self._scope_rows()
        if self._to_results():
            save = self._results.save_formula
            self._revision += 1
            self._pending_request = (self._revision, ("formula", request))
            self._set_error("")
            self.task_controller.submit(self._revision, lambda: save(request, rows))
            return
        if overwrite and request.name in self._existing_columns:
            if rows is None:
                question = (
                    f"将用当前数据(含最新已保存评分)重新计算并覆盖列"
                    f"“{request.name}”的现有值;该操作不可撤销。继续?"
                )
            else:
                rest = len(self._preview_source) - self.scope_count
                question = (
                    f"将用当前数据(含最新已保存评分)重新计算筛选出的 {self.scope_count:,} 行，"
                    f"覆盖列“{request.name}”在这些行的现有值；"
                    f"其余 {rest:,} 行保留原值。该操作不可撤销。继续?"
                )
            answer = QMessageBox.question(
                self,
                "覆盖确认",
                question,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._revision += 1
        revision = self._revision
        self._pending_request = (revision, ("formula", request))
        self._set_error("")
        self.task_controller.submit(
            revision, self._formula_commit_job(request, parsed, overwrite, rows)
        )

    def _formula_commit_job(
        self,
        request: DerivedColumnFormula,
        parsed: ParsedFormula,
        overwrite: bool,
        rows: tuple[str, ...] | None,
    ) -> Callable[[], str]:
        """Check the formula off the GUI thread, then write.

        The check evaluates the rows this dialog computes, as the preview
        does; a row that fails raises before anything is written.
        """

        persist = self._persist_column
        frame, mask, scoped = self._preview_inputs()
        rows_to_compute = self._rows_to_compute

        def job() -> str:
            evaluation = FormulaEngine().evaluate(
                rows_to_compute(frame, mask, scoped), parsed
            )
            evaluation.raise_for_errors()
            if rows is None:
                return persist(request, overwrite)
            return persist(request, overwrite, rows=rows)

        return job

    def _request_python_apply(self) -> None:
        page = self.python_page
        if page is None or page.busy:
            return
        result = page.result
        if result is None or not page.applicable:
            self._set_error(
                page.language.tr("python.code_edited")
                if result is not None and page.result_code != page.code_edit.toPlainText()
                else page.changes_label.text()
            )
            return
        changes = result.changes
        if page.config.target == "master" and changes is not None and changes.modified:
            columns = page.language.list_separator().join(changes.modified_names)
            message = (
                page.language.tr("python.confirm_modify", columns=columns)
                if result.scoped_rows is None
                else page.language.tr(
                    "python.confirm_modify_rows",
                    columns=columns,
                    count=f"{result.scoped_rows:,}",
                )
            )
            answer = QMessageBox.question(
                self,
                page.apply_label(),
                message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        code = page.result_code
        token = page.token
        apply = page.config.apply
        self._revision += 1
        revision = self._revision
        self._pending_request = (revision, ("python", result))
        self._set_error("")
        self.task_controller.submit(revision, lambda: apply(result, code, token))

    @Slot(int, object)
    def _handle_commit_result(self, revision: int, result: Any) -> None:
        pending = self._pending_request
        if pending is None or pending[0] != revision:
            return
        kind, payload = pending[1]
        if kind == "python":
            self._pending_request = None
            page = self.python_page
            if page is not None and page.config.on_applied is not None:
                try:
                    page.config.on_applied(result)
                except Exception as exc:  # noqa: BLE001 - show, keep dialog open
                    self._set_error(str(exc).strip() or type(exc).__name__)
                    return
            self.pythonApplied.emit(result)
            self.accept()
            return
        if kind == "formula":
            name = payload.name
            if result != name:
                self._handle_commit_error(
                    revision,
                    TypeError("新增列保存任务没有返回正确的列名"),
                )
                return
        else:
            name = payload
            if result != name:
                self._handle_commit_error(
                    revision,
                    TypeError("评分者分配任务没有返回正确的列名"),
                )
                return
        self._pending_request = None
        self.committed_column = name
        self.columnCommitted.emit(name)
        self.accept()

    @Slot(int, object)
    def _handle_commit_error(self, revision: int, error: object) -> None:
        if self._pending_request is None or self._pending_request[0] != revision:
            return
        self._pending_request = None
        self._set_error(str(error).strip() or type(error).__name__)

    def _background_busy(self) -> bool:
        """A commit or a preview task is running off the GUI thread."""

        return (
            self.task_controller.busy
            or self.preview_controller.busy
            or (self.python_page is not None and self.python_page.busy)
        )

    @Slot(bool)
    def _background_busy_changed(self, _busy: bool) -> None:
        # Either task may start or end: the dialog is busy while any runs.
        self._set_busy(self._background_busy())

    @Slot(bool)
    def _preview_busy_changed(self, running: bool) -> None:
        """A preview task started, or ended (result, error, or the window closed)."""

        # The result line says so where the rows will be.
        self.result_line.setVisible(not running)
        self.preview_busy_label.setText(translate_ui_text("正在计算…") if running else "")
        self.preview_busy_label.setVisible(running)
        # The wait cursor is this window's only: an application-wide override
        # could outlive the task once the GUI thread no longer waits for it.
        if running:
            self.setCursor(Qt.CursorShape.WaitCursor)
        else:
            self.unsetCursor()
        self._background_busy_changed(running)

    @Slot(bool)
    def _set_busy(self, busy: bool) -> None:
        for control in (
            self.name_edit,
            self.mode_tabs,
            self.overwrite_check,
            self.preview_button,
            self.generate_button,
            self.cancel_button,
        ):
            control.setEnabled(not busy)
        if not busy:
            self._sync_mode_controls()
        self._sync_scope_ui()
        self.busyChanged.emit(bool(busy))

    def reject(self) -> None:
        if self.task_controller.busy:
            return
        super().reject()

    @Slot(str)
    def _formula_validation_changed(self, message: str) -> None:
        self._set_error(message)

    @Slot(str)
    def _set_error(self, message: str) -> None:
        self.error_label.setText(str(message))
        self.error_label.setVisible(bool(message))

    @staticmethod
    def _display_value(value: Any) -> str:
        if value is None:
            return ""
        if pd.api.types.is_scalar(value) and bool(pd.isna(value)):
            return ""
        return str(value)


__all__ = ["DerivedColumnDialog", "ResultsTarget"]
