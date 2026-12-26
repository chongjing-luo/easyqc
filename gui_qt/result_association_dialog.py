"""Graphical, transactional editor for read-only result links.

A link picks two groups of the results table with filters (source and
target), pairs one or more columns to join them, like importing with
"merge columns", and shows chosen source columns on the target rows.
"""

from __future__ import annotations

from collections.abc import Sequence
from copy import deepcopy
import html
from dataclasses import dataclass, field
from uuid import uuid4

import pandas as pd
from PySide6.QtCore import QEvent, QObject, QSignalBlocker, Qt, Signal, Slot
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton,
    QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.module_filter import resolve_module_filter_identities
from core.result_association import (
    CONFLICT_REPEATED_DISCRIMINATOR, conflict_message, match_association,
)
from core.table_view_service import TableViewService
from gui_qt.field_help import install_item_help
from gui_qt.filter_dialog import FilterDialog
from gui_qt.i18n import (
    LanguageController, get_or_create_language_controller, list_separator,
    protect_user_text,
)
from gui_qt.independent_windows import make_independent, show_window
from gui_qt.theme import (
    DIALOG_MARGINS,
    PALETTE,
    configure_combo_box_presentation,
    configure_data_grid,
    set_button_role,
    tool_icon,
)
from models.result_association import (
    DEFAULT_OUTPUT_SUFFIX, RANK_PLACEHOLDER, ResultAssociationRule,
)
from models.table_view_state import (
    FilterExpression, filter_expression_from_json_object,
    filter_expression_to_json_object,
)


@dataclass
class _RuleDraft:
    """Unvalidated form state, including incomplete pairs and unchecked columns."""

    rule_id: str
    name: str
    keys: list[tuple[str, str]] = field(default_factory=list)
    # (source column, output name, checked); saved fields first.
    field_rows: list[tuple[str, str, bool]] = field(default_factory=list)
    source_filter: dict | None = None
    target_filter: dict | None = None
    trim: bool = True
    ignore_case: bool = True
    # Many-to-one: the columns telling the matched source rows apart, in the
    # order they were ticked (none: one source per target row), and the suffix
    # on their new column names (None: the default).
    discriminator: tuple[str, ...] = ()
    output_suffix: str | None = None
    # Off: kept with its settings, but makes no columns.
    enabled: bool = True


@dataclass
class _KeyRow:
    source_combo: QComboBox
    equals_label: QLabel
    target_combo: QComboBox
    remove_button: QPushButton | None


# Saved with the rule and used in its column names, so not interface text.
_NEW_RULE_NAME = "link"


def default_output_name(rule_name: str, column: str) -> str:
    """A new column name that cannot pass for a ``Module.rater.field`` column."""

    return f"{rule_name.strip() or _NEW_RULE_NAME}_{column}".replace(".", "_")


class ColumnCheckComboBox(QComboBox):
    """A combo box whose choices are ticked, in the order they were ticked.

    The first item stands for "none": it is the current item while nothing is
    ticked, and ticking it clears the others. Ticking an item keeps the list
    open. ``checked()`` is the data of the ticked items, first ticked first.
    """

    checkedChanged = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked: list[str] = []
        self.view().viewport().installEventFilter(self)

    def add_choice(self, text: str, data: str | None, tip: str = "") -> None:
        """Append one tickable item; ``data`` is what ``checked()`` reports."""

        self.addItem(text, data)
        item = self.model().item(self.count() - 1)
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Unchecked)
        if tip:
            item.setToolTip(tip)

    def clear(self) -> None:
        super().clear()
        self._checked = []

    def checked(self) -> tuple[str, ...]:
        return tuple(self._checked)

    def set_checked(self, columns: Sequence[str]) -> None:
        """Tick exactly these items, in this order."""

        columns = tuple(columns)
        with QSignalBlocker(self.model()):
            for row in range(self.count()):
                data = self.itemData(row)
                ticked = not columns if row == 0 else data in columns
                self.model().item(row).setCheckState(Qt.Checked if ticked else Qt.Unchecked)
        changed = columns != tuple(self._checked)
        self._checked = list(columns)
        self._show_current()
        if changed:
            self.checkedChanged.emit()

    def hidePopup(self) -> None:
        super().hidePopup()
        # Enter picks the highlighted row without ticking it: show what is ticked.
        self._show_current()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is not self.view().viewport():
            return super().eventFilter(watched, event)
        kind = event.type()
        if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            # The list must not see the click: it would pick the row and close.
            return True
        if kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            row = self.view().indexAt(event.position().toPoint()).row()
            if row >= 0:
                self._tick(row)
            return True
        if kind == QEvent.KeyPress and event.key() in (Qt.Key_Space, Qt.Key_Select):
            row = self.view().currentIndex().row()
            if row >= 0:
                self._tick(row)
            return True
        return super().eventFilter(watched, event)

    def _tick(self, row: int) -> None:
        if row == 0:
            self.set_checked(())
            return
        column = self.itemData(row)
        kept = [name for name in self._checked if name != column]
        self.set_checked(kept if column in self._checked else [*kept, column])

    def _show_current(self) -> None:
        # The closed box shows the first ticked item, or the "none" item.
        row = self.findData(self._checked[0]) if self._checked else 0
        with QSignalBlocker(self):
            self.setCurrentIndex(max(0, row))


class ResultAssociationDialog(QDialog):
    """Emit a complete rule tuple; the owner validates/saves it outside the UI.

    ``table`` is the results table (master list plus result columns, without
    link outputs). Inputs are snapshots and are never mutated. Apply freezes
    the form until ``set_error`` restores its drafts or ``complete_apply``
    accepts the dialog. This editor writes no files and launches no viewer.
    """

    applyRequested = Signal(object)

    def __init__(
        self,
        table: pd.DataFrame,
        rules: tuple[ResultAssociationRule, ...],
        parent: QWidget | None = None,
        language: LanguageController | None = None,
    ) -> None:
        super().__init__(parent)
        self.language = language or get_or_create_language_controller()
        self._table = table.copy(deep=True)
        self._service = TableViewService(self._table)
        # Profiles are lazy: read them now, not on the first filter-button click.
        self._service.profiles
        self._columns = tuple(str(column) for column in self._table.columns)
        self._drafts = [
            _RuleDraft(
                rule.rule_id, rule.name, list(rule.keys),
                [(source, output, True) for source, output in rule.fields],
                deepcopy(rule.source_filter), deepcopy(rule.target_filter),
                rule.trim, rule.ignore_case, rule.discriminator, rule.output_suffix,
                rule.enabled,
            )
            for rule in rules
        ]
        self.key_rows: list[_KeyRow] = []
        self._selected = -1
        self._pending = False
        self._loading = False
        self._filter_dialog: FilterDialog | None = None
        self._filter_target: tuple[_RuleDraft, str] | None = None
        self._suggestions: tuple[tuple[str, int], ...] = ()
        self.setObjectName("resultAssociationDialog")
        make_independent(self)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self._build_ui()
        self.language.languageChanged.connect(self.retranslate_ui)
        self.retranslate_ui()
        self._refresh_rule_list(0 if self._drafts else -1)
        self.resize(860, 680)

    # ---- layout -----------------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*DIALOG_MARGINS)
        layout.setSpacing(12)
        self.hint_label = QLabel(self)
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)
        self.body = QWidget(self)
        body_layout = QHBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        list_layout = QVBoxLayout()
        self.rule_list = QListWidget(self.body)
        self.rule_list.setObjectName("associationRuleList")
        self.rule_list.setMinimumWidth(120)
        self.rule_list.setMaximumWidth(220)
        protect_user_text(self.rule_list, "items")
        install_item_help(
            self.rule_list,
            lambda _row, language: language.tr("help.association.enabled"),
            self.language,
        )
        self.rule_list_label = QLabel(self.body)
        self.rule_list_label.setProperty("role", "secondary")
        self.rule_list_label.setBuddy(self.rule_list)
        list_layout.addWidget(self.rule_list_label)
        list_layout.addWidget(self.rule_list, 1)
        self.add_button = QPushButton(self.body)
        self.delete_button = QPushButton(self.body)
        list_layout.addWidget(self.add_button)
        list_layout.addWidget(self.delete_button)
        body_layout.addLayout(list_layout, 1)

        self.scroll_area = QScrollArea(self.body)
        self.scroll_area.setWidgetResizable(True)
        self.editor = QWidget(self.scroll_area)
        editor_layout = QVBoxLayout(self.editor)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.name_edit = QLineEdit(self.editor)
        protect_user_text(self.name_edit, "text")

        # Step 1: the two groups.
        self.source_filter_button = QPushButton(self.editor)
        self.source_count_label = QLabel(self.editor)
        self.source_count_label.setProperty("role", "secondary")
        source_row = QHBoxLayout()
        source_row.addWidget(self.source_filter_button)
        source_row.addWidget(self.source_count_label, 1)
        self.target_filter_button = QPushButton(self.editor)
        self.target_count_label = QLabel(self.editor)
        self.target_count_label.setProperty("role", "secondary")
        target_row = QHBoxLayout()
        target_row.addWidget(self.target_filter_button)
        target_row.addWidget(self.target_count_label, 1)

        # Step 2: the column pairs.
        self.keys_grid = QGridLayout()
        self.keys_grid.setHorizontalSpacing(8)
        self.keys_grid.setVerticalSpacing(6)
        self.add_key_button = QPushButton(self.editor)
        set_button_role(self.add_key_button, "quiet")
        self.add_key_button.setIcon(tool_icon("plus", size=14))
        self.keys_grid.setColumnStretch(4, 1)
        self.trim_checkbox = QCheckBox(self.editor)
        self.case_checkbox = QCheckBox(self.editor)
        rules_row = QHBoxLayout()
        rules_row.addWidget(self.trim_checkbox)
        rules_row.addWidget(self.case_checkbox)
        rules_row.addStretch(1)
        keys_box = QVBoxLayout()
        keys_box.addLayout(self.keys_grid)
        keys_box.addLayout(rules_row)

        self._form_labels: list[tuple[str, QLabel, QWidget | None]] = []
        for source, control in (
            ("关联名称", self.name_edit),
            ("来源组", source_row),
            ("目标组", target_row),
            ("对接变量", keys_box),
        ):
            label = QLabel(self.editor)
            if isinstance(control, QWidget):
                label.setBuddy(control)
                form.addRow(label, control)
                self._form_labels.append((source, label, control))
            else:
                form.addRow(label, control)
                self._form_labels.append((source, label, None))
        editor_layout.addLayout(form)

        # How the rule lines up, right after the keys decide it: one source
        # per target row needs nothing more; several sources for some target
        # row need a discriminator column, which only then is offered.
        self.match_label = QLabel(self.editor)
        self.match_label.setObjectName("resultAssociationMatch")
        self.match_label.setWordWrap(True)
        self.match_label.setProperty("role", "secondary")
        protect_user_text(self.match_label, "text")
        editor_layout.addWidget(self.match_label)

        # Many-to-one: columns of the source rows telling apart the ones
        # matched to the same target row. Their new columns are output + suffix.
        self.discriminator_box = QWidget(self.editor)
        self.discriminator_combo = ColumnCheckComboBox(self.discriminator_box)
        self.discriminator_combo.setMinimumContentsLength(12)
        self.discriminator_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        configure_combo_box_presentation(self.discriminator_combo)
        protect_user_text(self.discriminator_combo, "items")
        # Which columns are ticked, in their order: column names, not interface text.
        self.discriminator_summary = QLabel(self.discriminator_box)
        self.discriminator_summary.setProperty("role", "secondary")
        protect_user_text(self.discriminator_summary, "text")
        discriminator_row = QHBoxLayout()
        discriminator_row.setContentsMargins(0, 0, 0, 0)
        discriminator_row.addWidget(self.discriminator_combo)
        discriminator_row.addWidget(self.discriminator_summary, 1)
        # Suggested columns (links that tick them), the names the rule will
        # make, or that a discriminator is no longer needed: built from column
        # names and interface text in _update_counts.
        self.discriminator_advice = QLabel(self.discriminator_box)
        self.discriminator_advice.setObjectName("resultAssociationAdvice")
        self.discriminator_advice.setWordWrap(True)
        self.discriminator_advice.setTextFormat(Qt.RichText)
        self.discriminator_advice.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        self.discriminator_advice.setOpenExternalLinks(False)
        protect_user_text(self.discriminator_advice, "text")
        discriminator_box = QVBoxLayout()
        discriminator_box.setContentsMargins(0, 0, 0, 0)
        discriminator_box.addLayout(discriminator_row)
        discriminator_box.addWidget(self.discriminator_advice)
        self.suffix_edit = QLineEdit(self.discriminator_box)
        protect_user_text(self.suffix_edit, "text")
        self.suffix_hint = QLabel(self.discriminator_box)
        self.suffix_hint.setWordWrap(True)
        self.suffix_hint.setProperty("role", "secondary")
        suffix_box = QVBoxLayout()
        suffix_box.setContentsMargins(0, 0, 0, 0)
        suffix_box.addWidget(self.suffix_edit)
        suffix_box.addWidget(self.suffix_hint)
        discriminator_form = QFormLayout(self.discriminator_box)
        discriminator_form.setContentsMargins(0, 0, 0, 0)
        discriminator_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        for source, control, widget in (
            ("区分列", self.discriminator_combo, discriminator_box),
            ("新列名后缀", self.suffix_edit, suffix_box),
        ):
            label = QLabel(self.discriminator_box)
            label.setBuddy(control)
            discriminator_form.addRow(label, widget)
            self._form_labels.append((source, label, control))
        editor_layout.addWidget(self.discriminator_box)
        self.discriminator_box.hide()


        # Step 3: the columns to show on the target rows.
        self.fields_label = QLabel(self.editor)
        fields_header = QHBoxLayout()
        fields_header.addWidget(self.fields_label)
        fields_header.addStretch(1)
        self.field_search = QLineEdit(self.editor)
        self.field_search.setClearButtonEnabled(True)
        self.field_search.setMaximumWidth(240)
        protect_user_text(self.field_search, "text")
        self.only_checked_box = QCheckBox(self.editor)
        fields_header.addWidget(self.field_search)
        fields_header.addWidget(self.only_checked_box)
        editor_layout.addLayout(fields_header)
        self.fields_table = QTableWidget(0, 2, self.editor)
        configure_data_grid(self.fields_table, row_height=30)
        self.fields_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.fields_table.verticalHeader().hide()
        self.fields_table.setMinimumHeight(200)
        protect_user_text(self.fields_table, "items")
        editor_layout.addWidget(self.fields_table, 1)

        self.scroll_area.setWidget(self.editor)
        body_layout.addWidget(self.scroll_area, 3)
        layout.addWidget(self.body, 1)

        self.empty_label = QLabel(self)
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)
        self.error_label = QLabel(self)
        self.error_label.setTextFormat(Qt.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setProperty("role", "error")
        self.error_label.hide()
        protect_user_text(self.error_label, "text")
        layout.addWidget(self.error_label)
        self.button_box = QDialogButtonBox(QDialogButtonBox.Apply | QDialogButtonBox.Cancel, self)
        self.apply_button = self.button_box.button(QDialogButtonBox.Apply)
        self.cancel_button = self.button_box.button(QDialogButtonBox.Cancel)
        set_button_role(self.apply_button, "primary")
        layout.addWidget(self.button_box)

        self.rule_list.currentRowChanged.connect(self._select_rule)
        self.rule_list.itemChanged.connect(self._rule_item_changed)
        self.add_button.clicked.connect(self._add_rule)
        self.delete_button.clicked.connect(self._delete_rule)
        self.add_key_button.clicked.connect(self._add_key_clicked)
        self.source_filter_button.clicked.connect(self._open_source_filter)
        self.target_filter_button.clicked.connect(self._open_target_filter)
        self.trim_checkbox.toggled.connect(self._form_changed)
        self.case_checkbox.toggled.connect(self._form_changed)
        self.field_search.textChanged.connect(self._filter_field_rows)
        self.only_checked_box.toggled.connect(self._filter_field_rows)
        self.fields_table.itemChanged.connect(self._field_item_changed)
        self.discriminator_combo.checkedChanged.connect(self._discriminator_changed)
        self.discriminator_advice.linkActivated.connect(self._advice_link)
        self.suffix_edit.textChanged.connect(self._form_changed)
        self.apply_button.clicked.connect(self._request_apply)
        self.cancel_button.clicked.connect(self.reject)

    def _combo(self) -> QComboBox:
        combo = QComboBox(self.editor)
        combo.setMinimumContentsLength(12)
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        configure_combo_box_presentation(combo)
        protect_user_text(combo, "items")
        for column in self._columns:
            combo.addItem(column, column)
        combo.setCurrentIndex(-1)
        return combo

    def retranslate_ui(self, _language: str | None = None) -> None:
        text = self.language.translate_source
        self.setWindowTitle(text("结果关联"))
        self.setAccessibleName(self.windowTitle())
        self.hint_label.setText(text(
            "先用筛选选出来源组和目标组，再用一对或几对“来源列 = 目标列”对接，"
            "勾选要带到目标行的列。一个来源可以对多个目标；一个目标行对上几个来源时，"
            "再选一个区分列把它们分开，每个来源一组新列。行不会对上自己。"
            "关联列显示来源的原值，只读、实时更新，不复制也不修改评分。"
        ))
        self.empty_label.setText(text("新增规则后配置关联；应用时保存全部规则。"))
        self.rule_list_label.setText(text("勾选的才应用"))
        for source, label, control in self._form_labels:
            label.setText(text(source))
            if control is not None:
                control.setAccessibleName(text(source))
        for source, control in (
            ("关联规则", self.rule_list), ("添加规则", self.add_button),
            ("删除规则", self.delete_button), ("来源筛选…", self.source_filter_button),
            ("目标筛选…", self.target_filter_button), ("添加对接变量", self.add_key_button),
            ("忽略首尾空格", self.trim_checkbox), ("忽略大小写", self.case_checkbox),
            ("只看已勾选", self.only_checked_box), ("应用", self.apply_button),
            ("取消", self.cancel_button),
        ):
            if isinstance(control, (QPushButton, QCheckBox)):
                control.setText(text(source))
            control.setAccessibleName(text(source))
        for row in self.key_rows:
            if row.remove_button is not None:
                row.remove_button.setText(text("去掉"))
        self.fields_label.setText(text("带到目标行的列"))
        self.field_search.setPlaceholderText(text("搜索列名"))
        self.fields_table.setHorizontalHeaderLabels([text("来源列"), text("新列名")])
        self.fields_table.setAccessibleName(text("带到目标行的列"))
        self.suffix_edit.setPlaceholderText(DEFAULT_OUTPUT_SUFFIX)
        self.suffix_hint.setText(text(
            "{value} 写所有区分列的值（按顺序用 _ 连接），{value:column} 写其中一列的值，"
            "{index} 写排序后的第几个（从 1 起）；后缀留空时用 _{value}"
        ))
        if self._selected >= 0:
            self._capture_current()
            # The list's first choice and the mark of a column missing from
            # the table are interface text: refill it in this language.
            self._load_discriminator(self.discriminator_combo.checked())
        self._update_counts()

    # ---- state --------------------------------------------------------------

    @property
    def error_text(self) -> str:
        return self.error_label.text()

    @staticmethod
    def _select_combo(combo: QComboBox, value: str) -> None:
        if not value:
            combo.setCurrentIndex(-1)
            return
        index = combo.findData(value)
        if index < 0:
            # A saved column that is not in the table now: keep it visible.
            combo.addItem(value, value)
            index = combo.count() - 1
        combo.setCurrentIndex(index)

    def _capture_keys(self) -> list[tuple[str, str]]:
        return [
            (row.source_combo.currentData() or "", row.target_combo.currentData() or "")
            for row in self.key_rows
        ]

    def _capture_fields(self) -> list[tuple[str, str, bool]]:
        return [
            (
                self.fields_table.item(row, 0).data(Qt.UserRole),
                self.fields_table.item(row, 1).text(),
                self.fields_table.item(row, 0).checkState() == Qt.Checked,
            )
            for row in range(self.fields_table.rowCount())
        ]

    def _capture_current(self) -> None:
        if self._selected < 0:
            return
        draft = self._drafts[self._selected]
        draft.name = self.name_edit.text()
        draft.keys = self._capture_keys()
        draft.field_rows = self._capture_fields()
        draft.trim = self.trim_checkbox.isChecked()
        draft.ignore_case = self.case_checkbox.isChecked()
        draft.discriminator = self.discriminator_combo.checked()
        draft.output_suffix = self.suffix_edit.text().strip() or None
        self.rule_list.item(self._selected).setText(
            draft.name or _NEW_RULE_NAME
        )

    def _select_rule(self, row: int) -> None:
        self._capture_current()
        self._load_rule(row)

    def _load_rule(self, row: int) -> None:
        self._selected = row
        self.editor.setEnabled(row >= 0)
        self.delete_button.setEnabled(row >= 0)
        self.empty_label.setVisible(row < 0)
        if row < 0:
            self._set_key_rows([])
            self.fields_table.setRowCount(0)
            self._update_counts()
            return
        draft = self._drafts[row]
        self._loading = True
        self.name_edit.setText(draft.name)
        with QSignalBlocker(self.trim_checkbox), QSignalBlocker(self.case_checkbox):
            self.trim_checkbox.setChecked(draft.trim)
            self.case_checkbox.setChecked(draft.ignore_case)
        self._set_key_rows(draft.keys or [("", "")])
        self._populate_fields(draft.field_rows)
        self._load_discriminator(draft.discriminator)
        with QSignalBlocker(self.suffix_edit):
            self.suffix_edit.setText(draft.output_suffix or "")
        self._loading = False
        self._filter_field_rows()
        self._update_counts()

    def _refresh_rule_list(self, row: int) -> None:
        with QSignalBlocker(self.rule_list):
            self.rule_list.clear()
            for draft in self._drafts:
                item = QListWidgetItem(draft.name or _NEW_RULE_NAME, self.rule_list)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if draft.enabled else Qt.Unchecked)
                self._show_rule_state(item)
            self.rule_list.setCurrentRow(row)
        self._load_rule(row)

    @staticmethod
    def _show_rule_state(item: QListWidgetItem) -> None:
        """The name of a rule that is off is grey."""

        applied = item.checkState() == Qt.Checked
        item.setForeground(QColor(PALETTE["text" if applied else "text_secondary"]))

    @Slot(QListWidgetItem)
    def _rule_item_changed(self, item: QListWidgetItem) -> None:
        # Also sent when a name is typed; the tick is then as it was.
        self._drafts[self.rule_list.row(item)].enabled = item.checkState() == Qt.Checked
        with QSignalBlocker(self.rule_list):
            self._show_rule_state(item)

    def _add_rule(self) -> None:
        self._capture_current()
        self._drafts.append(_RuleDraft(
            str(uuid4()), _NEW_RULE_NAME, [("", "")],
        ))
        self._refresh_rule_list(len(self._drafts) - 1)
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _delete_rule(self) -> None:
        if self._selected >= 0:
            index = self._selected
            del self._drafts[index]
            self._selected = -1
            self._refresh_rule_list(min(index, len(self._drafts) - 1))

    # ---- many-to-one ----------------------------------------------------------

    def _load_discriminator(self, columns: Sequence[str]) -> None:
        """Refill the discriminator choices and tick the saved columns.

        The first choice is "no discriminator"; a saved column that is not in
        the table now stays listed, marked as the fields table marks one.
        """

        text = self.language.translate_source
        combo = self.discriminator_combo
        with QSignalBlocker(combo):
            combo.clear()
            combo.add_choice(text("不区分（一个目标行只对一个来源）"), None)
            for column in self._columns:
                if column != "easyqcid":
                    combo.add_choice(column, column)
            for column in columns:
                if combo.findData(column) < 0:
                    combo.add_choice(column, column, text("总表中暂时没有这一列"))
            combo.set_checked(columns)
        self._update_suffix_enabled()

    def _update_suffix_enabled(self) -> None:
        # The suffix only means something once the source rows are told apart.
        columns = self.discriminator_combo.checked()
        self.suffix_edit.setEnabled(bool(columns))
        self.discriminator_summary.setText(self.language.list_separator().join(columns))

    @Slot()
    def _discriminator_changed(self, *_args) -> None:
        self._update_suffix_enabled()
        self._form_changed()

    # ---- key pairs ------------------------------------------------------------

    def _set_key_rows(self, pairs: list[tuple[str, str]]) -> None:
        for row in self.key_rows:
            for widget in (row.source_combo, row.equals_label, row.target_combo, row.remove_button):
                if widget is not None:
                    self.keys_grid.removeWidget(widget)
                    widget.hide()
                    widget.deleteLater()
        self.key_rows = []
        self.keys_grid.removeWidget(self.add_key_button)
        for source, target in pairs:
            self._append_key_row(source, target)
        self._place_add_key_button()

    def _append_key_row(self, source: str, target: str) -> _KeyRow:
        index = len(self.key_rows)
        source_combo = self._combo()
        target_combo = self._combo()
        self._select_combo(source_combo, source)
        self._select_combo(target_combo, target)
        equals_label = QLabel("=", self.editor)
        remove_button = None
        if index:
            remove_button = QPushButton(self.language.translate_source("去掉"), self.editor)
            set_button_role(remove_button, "quiet")
        row = _KeyRow(source_combo, equals_label, target_combo, remove_button)
        self.key_rows.append(row)
        self.keys_grid.addWidget(source_combo, index, 0)
        self.keys_grid.addWidget(equals_label, index, 1)
        self.keys_grid.addWidget(target_combo, index, 2)
        if remove_button is not None:
            self.keys_grid.addWidget(remove_button, index, 3)
            remove_button.clicked.connect(self._remove_key_clicked)
        source_combo.currentIndexChanged.connect(self._key_source_changed)
        target_combo.currentIndexChanged.connect(self._form_changed)
        return row

    def _place_add_key_button(self) -> None:
        # The first pair has no "remove" button; "add" takes its place.
        self.keys_grid.removeWidget(self.add_key_button)
        self.keys_grid.addWidget(self.add_key_button, 0, 3)

    @Slot()
    def _add_key_clicked(self) -> None:
        self.add_key_pair()

    def add_key_pair(self, source: str = "", target: str = "") -> _KeyRow:
        """Add one more "source column = target column" pair."""

        row = self._append_key_row(source, target)
        self._place_add_key_button()
        self._form_changed()
        return row

    @Slot()
    def _remove_key_clicked(self) -> None:
        button = self.sender()
        pairs = [
            pair
            for row, pair in zip(self.key_rows, self._capture_keys())
            if row.remove_button is not button
        ]
        self._set_key_rows(pairs)
        self._form_changed()

    @Slot()
    def _key_source_changed(self) -> None:
        # Same column on both sides is the usual case: suggest it.
        if self._loading:
            return
        for row in self.key_rows:
            source = row.source_combo.currentData()
            if source and row.target_combo.currentIndex() < 0:
                with QSignalBlocker(row.target_combo):
                    row.target_combo.setCurrentIndex(row.target_combo.findData(source))
        self._form_changed()

    # ---- columns to show --------------------------------------------------

    def _populate_fields(self, existing: list[tuple[str, str, bool]]) -> None:
        stored = {name for name, _output, _enabled in existing}
        rows = list(existing) + [
            (column, "", False) for column in self._columns if column not in stored
        ]
        with QSignalBlocker(self.fields_table):
            self.fields_table.setRowCount(len(rows))
            for row, (name, output, enabled) in enumerate(rows):
                item = QTableWidgetItem(name)
                item.setData(Qt.UserRole, name)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if enabled else Qt.Unchecked)
                if name not in self._columns:
                    item.setToolTip(self.language.translate_source("总表中暂时没有这一列"))
                self.fields_table.setItem(row, 0, item)
                self.fields_table.setItem(row, 1, QTableWidgetItem(output))

    @Slot(QTableWidgetItem)
    def _field_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0 or item.checkState() != Qt.Checked:
            if item.column() == 0:
                self._filter_field_rows()
            return
        output = self.fields_table.item(item.row(), 1)
        if output is not None and not output.text().strip():
            with QSignalBlocker(self.fields_table):
                output.setText(default_output_name(self.name_edit.text(), item.data(Qt.UserRole)))
        self._filter_field_rows()

    @Slot()
    def _filter_field_rows(self, *_args) -> None:
        needle = self.field_search.text().strip().casefold()
        only_checked = self.only_checked_box.isChecked()
        for row in range(self.fields_table.rowCount()):
            item = self.fields_table.item(row, 0)
            if item is None:
                continue
            name = str(item.data(Qt.UserRole))
            hidden = (needle and needle not in name.casefold()) or (
                only_checked and item.checkState() != Qt.Checked
            )
            self.fields_table.setRowHidden(row, bool(hidden))

    def set_field(self, column: str, output: str | None = None, checked: bool = True) -> None:
        """Check (or uncheck) a column to show, optionally naming its new column."""

        for row in range(self.fields_table.rowCount()):
            item = self.fields_table.item(row, 0)
            if item.data(Qt.UserRole) == column:
                if output is not None:
                    self.fields_table.item(row, 1).setText(output)
                item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
                return
        raise KeyError(column)

    # ---- groups and summary ---------------------------------------------------

    def _group_rows(self, payload: dict | None) -> int:
        expression = filter_expression_from_json_object(payload)
        return len(resolve_module_filter_identities(self._table, expression))

    @Slot()
    def _form_changed(self, *_args) -> None:
        if not self._loading:
            self._update_counts()

    def _update_counts(self) -> None:
        text = self.language.translate_source
        if self._selected < 0:
            self.source_count_label.clear()
            self.target_count_label.clear()
            self.match_label.clear()
            return
        draft = self._drafts[self._selected]
        for label, payload in (
            (self.source_count_label, draft.source_filter),
            (self.target_count_label, draft.target_filter),
        ):
            try:
                count = self._group_rows(payload)
            except (TypeError, ValueError) as exc:
                label.setText(str(exc))
                continue
            template = "全部 {count} 行" if payload is None else "筛选后 {count} 行"
            label.setText(text(template).format(count=f"{count:,}"))
        keys = self._capture_keys()
        # Until the keys say how the rule lines up, the discriminator is shown
        # only when one is already chosen.
        self._show_discriminator(bool(self.discriminator_combo.checked()), ())
        if not keys or any(not source or not target for source, target in keys):
            self.match_label.setText(text("请选好对接变量：左边是来源组的列，右边是目标组的列"))
            self._set_match_role(False)
            return
        discriminator = self.discriminator_combo.checked()
        suffix = self.suffix_edit.text().strip() or None
        fields = (("easyqcid", "__preview__"),)
        if discriminator:
            # The names are output + suffix: count and name the real ones.
            typed = tuple(
                (column, output.strip())
                for column, output, enabled in self._capture_fields()
                if enabled and output.strip()
            )
            fields = typed or fields
        try:
            rule = ResultAssociationRule(
                draft.rule_id, draft.name.strip() or "preview", tuple(keys),
                fields, draft.source_filter, draft.target_filter,
                self.trim_checkbox.isChecked(), self.case_checkbox.isChecked(),
                discriminator=discriminator, output_suffix=suffix,
            )
            match = match_association(self._table, rule)
        except (TypeError, ValueError) as exc:
            self.match_label.setText(text(str(exc)))
            self._set_match_role(True)
            return
        summary = text("目标组 {targets} 行中 {matched} 行对上来源组").format(
            targets=f"{match.target_rows:,}", matched=f"{match.matched_targets:,}",
        )
        several = not rule.discriminator and match.max_sources > 1
        if not rule.discriminator and match.matched_targets and not several:
            # One-to-one or one-to-many, said which: a source feeding many
            # target rows can also mean the keys are coarser than intended.
            if match.max_targets > 1:
                summary += text(
                    "；一对多：{sources} 个来源各对上多个目标行（最多 {most} 个），不需要区分列"
                ).format(sources=f"{match.shared_sources:,}", most=f"{match.max_targets:,}")
            else:
                summary += text("；一对一，不需要区分列")
        if rule.discriminator and match.conflict is None:
            summary += text("；共对上 {sources} 个来源行，新列名将生成 {columns} 列").format(
                sources=f"{match.matched_sources:,}", columns=f"{len(match.output_columns):,}",
            )
        if rule.discriminator and match.blank_sources:
            summary += text("；{count} 个来源行的区分列为空，没有带过去").format(
                count=f"{match.blank_sources:,}",
            )
        if match.conflict is not None and match.conflict.kind == CONFLICT_REPEATED_DISCRIMINATOR:
            # Shown like many-to-one: red, and Apply refuses.
            summary += text(
                "；{count} 行对上的来源行在区分列上重复，不能应用："
                "同一个目标行对上的来源行，区分列的值要互不相同"
            ).format(count=f"{match.multiple_targets:,}")
        elif match.multiple_targets:
            # Many-to-one without a discriminator: these rows would stay empty.
            summary += text(
                "；{count} 行对上多个来源（最多 {most} 个），这样不能应用：选一个区分列把它们分开，"
                "或用来源筛选只留一个"
            ).format(count=f"{match.multiple_targets:,}", most=f"{match.max_sources:,}")
        self.match_label.setText(summary)
        self._set_match_role(bool(match.multiple_targets))
        self._show_discriminator(bool(rule.discriminator) or several, match.suggestions)
        self.discriminator_advice.setText(self._advice_html(rule, match))
        self.discriminator_advice.setVisible(bool(self.discriminator_advice.text()))

    def _set_match_role(self, error: bool) -> None:
        self.match_label.setProperty("role", "error" if error else "secondary")
        self.match_label.style().unpolish(self.match_label)
        self.match_label.style().polish(self.match_label)

    def _show_discriminator(self, shown: bool, suggestions: Sequence[tuple[str, int]]) -> None:
        """Offer the discriminator only when it is chosen or needed."""

        self._suggestions = tuple(suggestions)
        self.discriminator_box.setVisible(shown)
        if not shown:
            self.discriminator_advice.clear()
            self.discriminator_advice.hide()
        suffix = self.suffix_edit.text()
        hint = self.language.translate_source(
            "{value} 写所有区分列的值（按顺序用 _ 连接），{value:column} 写其中一列的值，"
            "{index} 写排序后的第几个（从 1 起）；后缀留空时用 _{value}"
        )
        if RANK_PLACEHOLDER in suffix:
            # Ranks follow the values there are now: a new value moves them.
            hint += self.language.translate_source(
                "。注意：{index} 按现在的数据排序，以后来源里多出新的区分值时，"
                "同一列可能换成别的来源；用 {value} 更稳妥"
            )
        self.suffix_hint.setText(hint)

    def _advice_html(self, rule: ResultAssociationRule, match) -> str:
        """Under the discriminator: what to tick, what it makes, or that it is not needed."""

        text = self.language.translate_source
        separator = self.language.list_separator()
        if not rule.discriminator:
            if match.max_sources <= 1:
                return ""
            if not match.suggestions:
                return html.escape(text("没有哪一列能单独把这些来源分开：可以勾选两列，或收紧来源筛选"))
            links = separator.join(
                f'<a href="pick:{index}">{html.escape(column)}</a>'
                + html.escape(text("（{count} 组新列）").format(count=f"{count:,}"))
                for index, (column, count) in enumerate(match.suggestions)
            )
            return html.escape(text("点一列用来区分：")) + links
        if match.conflict is not None:
            return ""
        lines = []
        if match.matched_targets and match.max_sources <= 1:
            # Kept as chosen (the names stay the same if the data changes
            # back), but not needed with the data as it is now.
            lines.append(
                html.escape(text("现在每个目标行只对上一个来源，用不着区分列。"))
                + f'<a href="none">{html.escape(text("不用区分列"))}</a>'
                + html.escape(text("（新列名就不带后缀）"))
            )
        # Before any column is ticked the names are a stand-in: not shown.
        names = tuple(name for name in match.output_columns if not name.startswith("__preview__"))
        if names:
            shown = separator.join(html.escape(name) for name in names[:6])
            if len(names) > 6:
                shown += html.escape(text(" 等 {count} 列").format(count=f"{len(names):,}"))
            lines.append(html.escape(text("将生成：")) + shown)
        return "<br>".join(lines)

    @Slot(str)
    def _advice_link(self, target: str) -> None:
        if target == "none":
            self.discriminator_combo.set_checked(())
            return
        if target.startswith("pick:"):
            index = int(target.partition(":")[2])
            if 0 <= index < len(self._suggestions):
                self.discriminator_combo.set_checked((self._suggestions[index][0],))

    @Slot()
    def _open_source_filter(self) -> None:
        self._open_filter("source")

    @Slot()
    def _open_target_filter(self) -> None:
        self._open_filter("target")

    def _open_filter(self, side: str) -> None:
        if self._selected < 0:
            return
        draft = self._drafts[self._selected]
        try:
            expression = filter_expression_from_json_object(getattr(draft, f"{side}_filter"))
            self._service.validate_state(self._service.default_state().with_filter(expression))
        except (ValueError, TypeError) as exc:
            self.set_error(str(exc))
            return
        if self._filter_dialog is not None:
            self._filter_dialog.reject()
        dialog = FilterDialog(self._service.profiles, expression, self)
        self.language.register_root(dialog)
        # Bound slots only: a lambda holding this dialog and the filter
        # dialog (deleted on close) crashes PySide when they are destroyed.
        dialog.applyRequested.connect(self._filter_applied)
        dialog.finished.connect(self._filter_finished)
        self._filter_dialog = dialog
        self._filter_target = (draft, side)
        show_window(dialog)

    @Slot(object)
    def _filter_applied(self, expression: FilterExpression) -> None:
        dialog, target = self._filter_dialog, self._filter_target
        if dialog is None or target is None:
            return
        self._apply_filter(dialog, target[0], target[1], expression)

    @Slot(int)
    def _filter_finished(self, _result: int) -> None:
        if self.sender() is self._filter_dialog:
            self._filter_dialog = None
            self._filter_target = None

    def _apply_filter(
        self, dialog: FilterDialog, draft: _RuleDraft, side: str, expression: FilterExpression,
    ) -> None:
        try:
            normalized = self._service.validate_state(
                self._service.default_state().with_filter(expression)
            ).effective_filter
            payload = filter_expression_to_json_object(normalized) if normalized.groups else None
        except (ValueError, TypeError) as exc:
            dialog.set_error(str(exc))
            return
        setattr(draft, f"{side}_filter", payload)
        dialog.complete_apply()
        if draft is (self._drafts[self._selected] if self._selected >= 0 else None):
            self._update_counts()

    # ---- apply ----------------------------------------------------------------

    def _rule_from_draft(self, draft: _RuleDraft, outputs: set[str]) -> ResultAssociationRule:
        text = self.language.translate_source
        name = draft.name.strip()
        if not name:
            raise ValueError("关联名称不能为空")
        keys = [(source, target) for source, target in draft.keys]
        if not keys or any(not source or not target for source, target in keys):
            raise ValueError(
                text("关联“{name}”：请选好对接变量：左边是来源组的列，右边是目标组的列").format(name=name)
            )
        for side in (0, 1):
            names = [pair[side] for pair in keys]
            repeated = sorted({column for column in names if names.count(column) > 1})
            if repeated:
                raise ValueError(
                    text("关联“{name}”：对接变量重复：{columns}").format(
                        name=name, columns=list_separator().join(repeated),
                    )
                )
        fields = tuple(
            (column, output.strip()) for column, output, enabled in draft.field_rows if enabled
        )
        if not fields or any(not output for _column, output in fields):
            raise ValueError(
                text("关联“{name}”：至少勾选一列带过去，并填写新列名").format(name=name)
            )
        discriminator = draft.discriminator
        for _column, output in fields:
            # A discriminated rule shows output + suffix, never the bare name;
            # a rule that is off makes no columns.
            if not discriminator and draft.enabled:
                if output in outputs:
                    raise ValueError(
                        text("新列名不能重复，也不能和总表中的列重名：{column}").format(column=output)
                    )
                outputs.add(output)
        try:
            rule = ResultAssociationRule(
                draft.rule_id, name, tuple(keys), fields,
                deepcopy(draft.source_filter), deepcopy(draft.target_filter),
                draft.trim, draft.ignore_case,
                discriminator=discriminator, output_suffix=draft.output_suffix,
                enabled=draft.enabled,
            )
        except ValueError as exc:
            raise ValueError(
                text("关联“{name}”无效：{reason}").format(name=name, reason=str(exc))
            ) from exc
        if rule.discriminator and rule.enabled:
            # Output + suffix: the names actually made must be unique as well.
            for column in match_association(self._table, rule).output_columns:
                if column in outputs:
                    raise ValueError(
                        text("新列名不能重复，也不能和总表中的列重名：{column}").format(column=column)
                    )
                outputs.add(column)
        return rule

    def _request_apply(self) -> None:
        if self._pending:
            return
        self._capture_current()
        outputs = set(self._columns)
        try:
            rules = [self._rule_from_draft(draft, outputs) for draft in self._drafts]
            # One source per target: catch many-to-one before saving.
            for rule in rules:
                if not rule.enabled:
                    continue
                match = match_association(self._table, rule)
                if match.conflict is not None:
                    raise ValueError(conflict_message(match.conflict))
        except (ValueError, TypeError) as exc:
            self.set_error(str(exc))
            return
        self.error_label.hide()
        self._pending = True
        self.body.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.applyRequested.emit(tuple(rules))

    def set_error(self, message: str) -> None:
        """Report a failed validation/save without discarding any draft edits."""

        self._pending = False
        self.error_label.setText(self.language.translate_source(message))
        self.error_label.setVisible(bool(message))
        self.body.setEnabled(True)
        self.apply_button.setEnabled(True)
        self.cancel_button.setEnabled(True)

    def complete_apply(self) -> None:
        """Accept only after the owner has successfully saved the emitted rules."""

        if self._pending:
            self._pending = False
            self.accept()

    def reject(self) -> None:
        if not self._pending:
            super().reject()

    def closeEvent(self, event) -> None:
        if self._pending:
            event.ignore()
        else:
            super().closeEvent(event)


__all__ = ["ResultAssociationDialog", "default_output_name"]
