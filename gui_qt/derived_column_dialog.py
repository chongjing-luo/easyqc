"""Safe one-time EasyQC Formula dialog for an authoritative table."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

import pandas as pd
from PySide6.QtCore import QEvent, QSettings, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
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
    QComboBox,
    QTableView,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.assignment import add_group_column, assign_raters
from core.formula_engine import (
    FormulaEngine,
    FormulaEvaluation,
    FormulaEvaluationError,
)
from core.formula_parser import FormulaError, ParsedFormula
from gui_qt.formula_editor import FormulaEditorWidget
from gui_qt.python_column_page import PythonColumnPage, PythonTabConfig
from gui_qt.table_model import DataFrameTableModel, content_column_width, display_value
from gui_qt.task_runner import RevisionedTaskController
from gui_qt.empty_state import EmptyStateOverlay
from gui_qt.i18n import get_or_create_language_controller, translate_ui_text
from gui_qt.theme import (
    configure_data_grid,
    set_button_role,
    set_label_tone,
    size_window_to_screen,
    tool_icon,
)
from models.derived_formula import DerivedColumnFormula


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
        group_handler: Callable[[str, int], str] | None = None,
        assignment_handler: Callable[[list, int, object, object], int] | None = None,
        allow_overwrite: bool = False,
        python: PythonTabConfig | None = None,
    ) -> None:
        super().__init__(parent)
        if not isinstance(preview_source, pd.DataFrame):
            raise TypeError("DerivedColumnDialog preview source must be a DataFrame")
        if preview_source.columns.empty:
            raise ValueError("新增列预览来源至少需要一个列")
        if not callable(persist_column):
            raise TypeError("DerivedColumnDialog requires a persistence callback")
        # The whole table: "预览结果" computes and shows every row.
        self._preview_source = preview_source.copy(deep=True)
        self._persist_column = persist_column
        self._row_count = max(int(row_count), 0)
        self._existing_columns = frozenset(str(c) for c in existing_columns) or frozenset(
            str(c) for c in self._preview_source.columns
        )
        self._group_handler = group_handler
        self._assignment_handler = assignment_handler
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
        self.setModal(True)

        self.task_controller = RevisionedTaskController(self)
        self.task_controller.resultReady.connect(self._handle_commit_result)
        self.task_controller.errorRaised.connect(self._handle_commit_error)
        self.task_controller.busyChanged.connect(self._set_busy)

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
        self.name_edit.setPlaceholderText("例如：scan_key 或 QC 分组")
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

        # Mode tabs: quick template (default) / advanced formula / Python /
        # grouping / rater assignment. Quick template and advanced formula are
        # two views of one formula editor: the editor moves to whichever of the
        # two pages is shown, so the current formula is shared. Grouping and
        # rater assignment are hidden when their handler is not provided.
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
        self.editor = FormulaEditorWidget(columns, self.quick_page, side_by_side=True)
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
            self.python_page = PythonColumnPage(python, self)
            self.python_page.resultChanged.connect(self._python_result_changed)
            self.python_page.busyChanged.connect(self._python_busy_changed)
            self.mode_tabs.addTab(self.python_page, "Python")

        self.group_page = self._build_group_page()
        self.mode_tabs.addTab(self.group_page, "编组")

        self.assignment_page = self._build_assignment_page()
        self.mode_tabs.addTab(self.assignment_page, "评分者分配")

        if self._group_handler is None:
            self.mode_tabs.removeTab(self.mode_tabs.indexOf(self.group_page))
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

        # One result line under the editor: counts, a sample, and the buttons.
        result_bar = QFrame(content)
        result_bar.setObjectName("derivedColumnResultBar")
        result_bar.setProperty("role", "paneBelow")
        result_layout = QHBoxLayout(result_bar)
        result_layout.setContentsMargins(0, 10, 0, 0)
        result_layout.setSpacing(10)
        content_layout.addWidget(result_bar)
        result_text = QVBoxLayout()
        result_text.setContentsMargins(0, 0, 0, 0)
        result_text.setSpacing(1)
        result_layout.addLayout(result_text, 1)
        self.preview_summary_label = QLabel("", result_bar)
        self.preview_summary_label.setObjectName("derivedColumnPreviewSummary")
        self.preview_summary_label.setProperty("role", "meta")
        self.preview_summary_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        result_text.addWidget(self.preview_summary_label)
        self.preview_sample_label = QLabel("", result_bar)
        self.preview_sample_label.setObjectName("derivedColumnPreviewSample")
        self.preview_sample_label.setProperty("role", "meta")
        self.preview_sample_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        result_text.addWidget(self.preview_sample_label)
        self.preview_hint_label = QLabel(
            "点「预览结果」对全部行计算；结果和逐行错误在单独窗口中查看。",
            result_bar,
        )
        self.preview_hint_label.setObjectName("derivedColumnPreviewHint")
        self.preview_hint_label.setProperty("role", "meta")
        self.preview_hint_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        result_text.addWidget(self.preview_hint_label)
        self.preview_button = QPushButton("预览结果", result_bar)
        self.preview_button.setAccessibleName("对全部行计算并预览新增列结果和逐行错误")
        set_button_role(self.preview_button, "secondary")
        self.preview_button.setIcon(tool_icon("play"))
        result_layout.addWidget(self.preview_button, 0, Qt.AlignVCenter)
        self.view_rows_button = QPushButton("查看全部行…", result_bar)
        self.view_rows_button.setObjectName("derivedColumnViewRows")
        self.view_rows_button.setAccessibleName("在单独窗口中查看新增列全部行预览")
        self.view_rows_button.setToolTip("在可最大化的窗口中查看每一行的结果和错误")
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
        self.preview_window.setModal(False)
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
        self._sync_mode_controls()
        self._set_preview_summary("", None)
        self._set_sample("")
        self._restore_geometry()

    # ---- grouping mode page ----

    def _build_group_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)
        form = QFormLayout()
        self.group_size_spin = QSpinBox(page)
        self.group_size_spin.setRange(1, 1_000_000)
        self.group_size_spin.setValue(30)
        self.group_size_spin.setAccessibleName("每组行数")
        self.group_size_spin.lineEdit().setAccessibleName("每组行数")
        form.addRow("每组行数", self.group_size_spin)
        self.group_order_combo = QComboBox(page)
        self.group_order_combo.setObjectName("groupOrderCombo")
        self.group_order_combo.setAccessibleName("分组方式")
        self.group_order_combo.addItem("顺序", "sequential")
        self.group_order_combo.addItem("倒序", "reverse")
        self.group_order_combo.addItem("随机", "random")
        form.addRow("分组方式", self.group_order_combo)
        self.group_seed_edit = QLineEdit(page)
        self.group_seed_edit.setPlaceholderText("留空则每次随机")
        self.group_seed_edit.setAccessibleName("随机种子")
        self.group_seed_edit.setEnabled(False)
        form.addRow("随机种子（可选）", self.group_seed_edit)
        layout.addLayout(form)
        self.group_order_combo.currentIndexChanged.connect(
            lambda _idx: self.group_seed_edit.setEnabled(
                self.group_order_combo.currentData() == "random"
            )
        )
        self.group_summary_label = QLabel("", page)
        self.group_summary_label.setWordWrap(True)
        self.group_summary_label.setProperty("role", "secondary")
        layout.addWidget(self.group_summary_label)
        hint = QLabel(
            "顺序：按当前表格行顺序编号分组（建议先排序）；倒序：从最后一行开始编号；"
            "随机：成员随机进入各组，每组人数相同。",
            page,
        )
        hint.setWordWrap(True)
        hint.setProperty("role", "secondary")
        layout.addWidget(hint)
        layout.addStretch(1)
        self.group_size_spin.valueChanged.connect(lambda _: self._update_group_summary())
        self._update_group_summary()
        return page

    def _update_group_summary(self) -> None:
        size = self.group_size_spin.value()
        groups = (self._row_count + size - 1) // size if size else 0
        self.group_summary_label.setText(
            f"当前表格 {self._row_count} 行，每组 {size} 行，将生成 {groups} 组。"
        )

    # ---- rater assignment mode page ----

    def _build_assignment_page(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 6, 0, 0)
        form = QFormLayout()
        self.assign_raters_edit = QLineEdit(page)
        self.assign_raters_edit.setPlaceholderText("例如：张三, 李四, 王五, 赵六")
        self.assign_raters_edit.setAccessibleName("评分者名单")
        form.addRow("评分者（逗号分隔）", self.assign_raters_edit)
        self.assign_per_image_spin = QSpinBox(page)
        self.assign_per_image_spin.setRange(1, 20)
        self.assign_per_image_spin.setValue(1)
        self.assign_per_image_spin.setAccessibleName("每图评分人数")
        self.assign_per_image_spin.lineEdit().setAccessibleName("每图评分人数")
        form.addRow("每图评分人数", self.assign_per_image_spin)
        self.assign_seed_edit = QLineEdit(page)
        self.assign_seed_edit.setPlaceholderText("留空则每次随机")
        self.assign_seed_edit.setAccessibleName("随机种子")
        form.addRow("随机种子（可选）", self.assign_seed_edit)
        self.assign_column_edit = QLineEdit("rater", page)
        self.assign_column_edit.setAccessibleName("分配结果列名")
        form.addRow("分配结果列名", self.assign_column_edit)
        self.assign_strata_combo = QComboBox(page)
        self.assign_strata_combo.setAccessibleName("分层列")
        self.assign_strata_combo.addItem("（不分层）", None)
        for column_name in self._preview_source.columns:
            self.assign_strata_combo.addItem(str(column_name), str(column_name))
        form.addRow("分层列（可选）", self.assign_strata_combo)
        layout.addLayout(form)
        self.assign_stats_label = QLabel("", page)
        self.assign_stats_label.setWordWrap(True)
        self.assign_stats_label.setProperty("role", "secondary")
        layout.addWidget(self.assign_stats_label)
        hint = QLabel(
            "每张图像随机分配给多位评分者（每图不重复），总量在评分者之间均衡；"
            "选择分层列后每层内部也均衡（分层列有空值的行会报错）。"
            "结果导出为独立分配表（easyqcid 会按每图人数重复出现），不写回质控前名单。",
            page,
        )
        hint.setWordWrap(True)
        hint.setProperty("role", "secondary")
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _assignment_inputs(
        self,
    ) -> tuple[list[str], int, int | None, str, str | None]:
        raw = self.assign_raters_edit.text()
        names: list[str] = []
        for part in re.split(r"[,，;；\s]+", raw):
            part = part.strip()
            if part and part not in names:
                names.append(part)
        seed_text = self.assign_seed_edit.text().strip()
        seed = int(seed_text) if seed_text else None
        column = self.assign_column_edit.text().strip() or "rater"
        strata = self.assign_strata_combo.currentData()
        return (
            names,
            self.assign_per_image_spin.value(),
            seed,
            column,
            strata if isinstance(strata, str) and strata else None,
        )

    def _validate_assignment(
        self,
    ) -> tuple[list[str], int, int | None, str, str | None]:
        raters, per_image, seed, column, strata = self._assignment_inputs()
        if not raters:
            raise ValueError("请输入评分者名单")
        if per_image > len(raters):
            raise ValueError("每图人数不能超过评分者数")
        if strata is not None and strata not in self._preview_source.columns:
            raise ValueError(f"分层列不存在: {strata}")
        return raters, per_image, seed, column, strata

    # ---- mode routing ----

    def _current_mode(self) -> str:
        page = self.mode_tabs.currentWidget()
        if page is self.group_page:
            return "group"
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

        Python names its own columns and rater assignment has its own column
        field, so those two modes show no name row.
        """

        page = self.mode_tabs.currentWidget()
        mode = self._current_mode()
        if page is None or mode in {"python", "assignment"}:
            self.name_row.hide()
            return
        layout = page.layout()
        if layout is not None and layout.indexOf(self.name_row) != 0:
            layout.insertWidget(0, self.name_row)
        self.name_row.show()

    def _sync_mode_controls(self) -> None:
        python = self._current_mode() == "python"
        self.overwrite_check.setVisible(self._allow_overwrite and not python)
        self.preview_button.setVisible(not python)
        if python and self.python_page is not None:
            self.generate_button.setText(self.python_page.apply_label())
            busy = self.task_controller.busy
            self.generate_button.setEnabled(not busy and self.python_page.applicable)
        else:
            self.generate_button.setText("生成列")
            self.generate_button.setEnabled(not self.task_controller.busy)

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
        self.busyChanged.emit(bool(busy) or self.task_controller.busy)

    def _render_python_preview(self, frame: pd.DataFrame, changes) -> None:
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
        # Python, grouping or rater assignment does not.
        mode = self._current_mode()
        if self._preview_rows is not None and mode != self._preview_mode:
            self._clear_preview()
            if mode == "python":
                self._python_result_changed()
        self.preview_empty_state.set_keys(
            "derive.preview_empty_title",
            "derive.preview_python_hint" if mode == "python" else "derive.preview_empty_hint",
        )
        self.preview_hint_label.setText(
            translate_ui_text(
                "点「运行」后，新增或改动的列可以在单独窗口中查看。"
                if mode == "python"
                else "点「预览结果」对全部行计算；结果和逐行错误在单独窗口中查看。"
            )
        )

    def _overwrite_requested(self) -> bool:
        return self._allow_overwrite and self.overwrite_check.isChecked()

    def _request_formula(self) -> DerivedColumnFormula:
        request = DerivedColumnFormula(
            self.name_edit.text(),
            self.editor.formula(),
        )
        if "." in request.name:
            raise ValueError("新增列名不能包含点号(.);点号保留给评分结果列")
        if request.name in self._preview_source.columns:
            is_rating_column = request.name not in self._existing_columns
            if is_rating_column:
                raise ValueError(f"评分结果列不可覆盖或同名: {request.name}")
            if not self._overwrite_requested():
                raise ValueError(
                    f"列已存在: {request.name}(勾选“覆盖同名列”可重新计算)"
                )
        return request

    def _evaluate_preview(
        self,
    ) -> tuple[DerivedColumnFormula, ParsedFormula, FormulaEvaluation]:
        request = self._request_formula()
        parsed = self._engine.parser.parse(request.expression)
        evaluation = self._engine.evaluate(self._preview_source, parsed)
        return request, parsed, evaluation

    def preview(self) -> bool:
        mode = self._current_mode()
        if mode == "python" and self.python_page is not None:
            return self.python_page.run()
        if mode == "group":
            return self._preview_group()
        if mode == "assignment":
            return self._preview_assignment()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            request, parsed, evaluation = self._evaluate_preview()
        except (ArithmeticError, FormulaError, TypeError, ValueError) as exc:
            self._set_error(str(exc))
            return False
        finally:
            QApplication.restoreOverrideCursor()
        self._render_preview(request, parsed, evaluation)
        self._set_error(self._row_error_summary(evaluation))
        return True

    def _preview_group(self) -> bool:
        try:
            name, size, order, seed = self._request_group_payload()
            preview = add_group_column(
                self._preview_source, size=size, column=name,
                order=order, seed=seed,
            )
        except (ArithmeticError, TypeError, ValueError) as exc:
            self._set_error(str(exc))
            return False
        self._render_plain_preview(preview)
        self._set_error("")
        return True

    def _preview_assignment(self) -> bool:
        try:
            raters, per_image, seed, column, strata = self._validate_assignment()
            preview = assign_raters(
                self._preview_source, raters=raters, per_image=per_image,
                seed=seed, column=column, strata=strata,
            )
        except (ArithmeticError, TypeError, ValueError) as exc:
            self._set_error(str(exc))
            return False
        counts = preview[column].value_counts().to_dict()
        stats = ", ".join(f"{name}: {count}" for name, count in counts.items())
        expected = self._row_count * per_image // max(len(raters), 1)
        strata_note = (
            f" ｜ 按 {strata} 分层（层内均衡）" if strata is not None else ""
        )
        self.assign_stats_label.setText(
            f"预览统计（全部 {len(self._preview_source):,} 行）: {stats} ｜ "
            f"全表 {self._row_count} 行 × 每图 {per_image} 人 ≈ 每人 {expected} 张"
            f"{strata_note}"
        )
        self._render_plain_preview(preview)
        self._set_error("")
        return True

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
            geometry = QSettings().value(self._WINDOW_GEOMETRY_KEY)
            if not (geometry and window.restoreGeometry(geometry)):
                size_window_to_screen(window, width_ratio=0.7, height_ratio=0.8, max_width=1400)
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
        """Show every row of ``frame`` (Python, grouping and rater previews)."""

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
        evaluation: FormulaEvaluation,
    ) -> None:
        """Show the formula result for every row, with its referenced columns."""

        source = self._preview_source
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
        if watched is getattr(self, "preview_window", None) and event.type() in (
            QEvent.Type.Hide,
            QEvent.Type.Close,
        ):
            QSettings().setValue(self._WINDOW_GEOMETRY_KEY, watched.saveGeometry())
        return super().eventFilter(watched, event)

    def done(self, result: int) -> None:
        self._save_geometry()
        self.preview_window.close()
        super().done(result)

    @staticmethod
    def _row_error_summary(evaluation: FormulaEvaluation) -> str:
        try:
            evaluation.raise_for_errors()
        except FormulaEvaluationError as exc:
            return str(exc)
        return ""

    def _request_group_payload(self) -> tuple[str, int, str, int | None]:
        name = self.name_edit.text().strip()
        if not name:
            raise ValueError("请输入非空列名")
        if name in self._existing_columns:
            raise ValueError(f"列已存在: {name}")
        if self._group_handler is None:
            raise ValueError("当前表格不能新增编组列")
        order = self.group_order_combo.currentData() or "sequential"
        seed_text = self.group_seed_edit.text().strip()
        seed = int(seed_text) if seed_text else None
        return name, self.group_size_spin.value(), order, seed

    def _request_commit(self) -> None:
        if self.task_controller.busy:
            return
        mode = self._current_mode()
        if mode == "python":
            self._request_python_apply()
            return
        if mode == "group":
            try:
                name, size, order, seed = self._request_group_payload()
            except (ArithmeticError, TypeError, ValueError) as exc:
                self._set_error(str(exc))
                return
            self._revision += 1
            revision = self._revision
            self._pending_request = (revision, ("group", name))
            self._set_error("")
            self.task_controller.submit(
                revision,
                lambda: self._group_handler(name, size, order, seed),
            )
            return
        if mode == "assignment":
            try:
                raters, per_image, seed, column, strata = self._validate_assignment()
            except (ArithmeticError, TypeError, ValueError) as exc:
                self._set_error(str(exc))
                return
            if self._assignment_handler is None:
                self._set_error("当前表格不能分配评分者")
                return
            self._revision += 1
            revision = self._revision
            self._pending_request = (revision, ("assignment", column))
            self._set_error("")
            self.task_controller.submit(
                revision,
                lambda: self._assignment_handler(raters, per_image, seed, strata),
            )
            return
        try:
            request, _parsed, evaluation = self._evaluate_preview()
            evaluation.raise_for_errors()
        except (ArithmeticError, FormulaError, TypeError, ValueError) as exc:
            self._set_error(str(exc))
            return
        overwrite = self._overwrite_requested()
        if overwrite:
            answer = QMessageBox.question(
                self,
                "覆盖确认",
                f"将用当前数据(含最新已保存评分)重新计算并覆盖列"
                f"“{request.name}”的现有值;该操作不可撤销。继续?",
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
            revision,
            lambda: self._persist_column(request, overwrite),
        )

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
            english = page.language.language == "en"
            columns = (", " if english else "、").join(changes.modified_names)
            answer = QMessageBox.question(
                self,
                page.apply_label(),
                page.language.tr("python.confirm_modify", columns=columns),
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
            if kind == "assignment":
                if result != 1:
                    self._handle_commit_error(
                        revision,
                        TypeError("评分者分配任务没有返回成功结果"),
                    )
                    return
            elif result != name:
                self._handle_commit_error(
                    revision,
                    TypeError("编组任务没有返回正确的列名"),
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
        self.busyChanged.emit(bool(busy))

    def reject(self) -> None:
        if self.task_controller.busy:
            return
        if self.python_page is not None:
            self.python_page.shutdown()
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


__all__ = ["DerivedColumnDialog"]
