"""One type-aware condition row for the grouped Qt filter editor."""

from __future__ import annotations

from typing import Any

import pandas as pd
from PySide6.QtCore import QDateTime, QLocale, QSize, Qt, Signal
from PySide6.QtGui import QDoubleValidator
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDateTimeEdit,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QWidget,
)

from gui_qt.field_help import install_field_help, install_item_help
from gui_qt.i18n import get_or_create_language_controller, translate_ui_text
from gui_qt.theme import code_font
from models.table_view_state import (
    FORMULA_FILTER_OPERATOR,
    ColumnKind,
    ColumnProfile,
    FilterCondition,
    FilterExpression,
)


_OPERATORS_BY_KIND = {
    ColumnKind.TEXT: (
        "==",
        "!=",
        "contains",
        "startswith",
        "endswith",
        "in",
        "not_in",
        "isna",
        "notna",
    ),
    ColumnKind.NUMBER: (
        "==",
        "!=",
        ">",
        ">=",
        "<",
        "<=",
        "between",
        "in",
        "not_in",
        "isna",
        "notna",
    ),
    ColumnKind.BOOLEAN: ("==", "!=", "in", "not_in", "isna", "notna"),
    ColumnKind.DATETIME: (
        "==",
        "!=",
        ">",
        ">=",
        "<",
        "<=",
        "between",
        "in",
        "not_in",
        "isna",
        "notna",
    ),
}

# Column-combo data of the trailing "filter by formula" entry.
FORMULA_COLUMN_KEY = "\x00formula"

_OPERATOR_LABELS = {
    FORMULA_FILTER_OPERATOR: "公式为真",
    "==": "等于",
    "!=": "不等于",
    "contains": "包含",
    "startswith": "开头为",
    "endswith": "结尾为",
    ">": "大于",
    ">=": "大于或等于",
    "<": "小于",
    "<=": "小于或等于",
    "between": "范围",
    "in": "属于",
    "not_in": "不属于",
    "isna": "为空",
    "notna": "不为空",
}


def operator_label(code: str) -> str:
    return _OPERATOR_LABELS.get(code, code)


def _number_validator(parent: QWidget) -> QDoubleValidator:
    """Match the dot-decimal format consumed by Core's numeric parser."""

    validator = QDoubleValidator(parent)
    locale = QLocale.c()
    locale.setNumberOptions(
        locale.numberOptions() | QLocale.NumberOption.RejectGroupSeparator
    )
    validator.setLocale(locale)
    return validator


def _date_time(value: Any) -> QDateTime | None:
    """A stored date as the editor shows it; what the filter reads as a date
    may be written in more ways than Qt knows."""

    parsed = QDateTime.fromString(str(value), Qt.DateFormat.ISODate)
    if parsed.isValid():
        return parsed
    moment = pd.to_datetime(value, errors="coerce")
    if pd.isna(moment):
        return None
    return QDateTime.fromString(moment.strftime("%Y-%m-%dT%H:%M:%S"), Qt.DateFormat.ISODate)


class _CurrentEditorStack(QStackedWidget):
    """Size the stack for its visible editor, not its largest hidden editor.

    It asks for no more width than it needs, as the row shares it out equally.
    """

    def sizeHint(self) -> QSize:
        current = self.currentWidget()
        height = (current.sizeHint() if current is not None else super().sizeHint()).height()
        return QSize(self.minimumSizeHint().width(), height)

    def minimumSizeHint(self) -> QSize:
        current = self.currentWidget()
        return (
            current.minimumSizeHint()
            if current is not None
            else super().minimumSizeHint()
        )

    def setCurrentWidget(self, widget: QWidget) -> None:
        super().setCurrentWidget(widget)
        self.updateGeometry()


class _NarrowComboBox(QComboBox):
    """A drop-down that shares a row: it may be narrower than its entries.

    The open list is as wide as they need.
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(110, super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt API
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        room = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, self
        )
        option.currentText = option.fontMetrics.elidedText(
            option.currentText, Qt.TextElideMode.ElideRight, room.width() - 4
        )
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)

    def showPopup(self) -> None:  # noqa: N802 - Qt API
        view = self.view()
        view.setMinimumWidth(max(self.width(), min(view.sizeHintForColumn(0) + 32, 480)))
        super().showPopup()


class FilterConditionRow(QFrame):
    """Render one condition and return one GUI-independent condition value."""

    removeRequested = Signal(object)

    def __init__(
        self,
        profiles: tuple[ColumnProfile, ...],
        condition_id: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not profiles:
            raise ValueError("FilterConditionRow requires at least one column profile")
        if not condition_id.strip():
            raise ValueError("FilterConditionRow requires a condition_id")
        self.setObjectName("filterConditionRow")
        self._profiles = {profile.name: profile for profile in profiles}
        self.condition_id = condition_id
        self._touched = False
        self.operator_codes: tuple[str, ...] = ()
        self.value_control_kind = "literal"
        self._build_ui()
        self._populate_columns()
        self._refresh_operators()
        self._set_accessible_names()

    @property
    def is_formula(self) -> bool:
        return self.column_combo.currentData() == FORMULA_COLUMN_KEY

    @property
    def profile(self) -> ColumnProfile:
        if self.is_formula:
            raise ValueError("A formula condition has no single column profile")
        return self._profiles[str(self.column_combo.currentData())]

    @property
    def error_text(self) -> str:
        return self.error_label.text()

    def _build_ui(self) -> None:
        layout = QGridLayout(self)
        self._grid = layout
        self._formula_layout = False
        # In line with the group's own controls above and below the rows.
        layout.setContentsMargins(0, 8, 0, 8)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(5)

        # Three columns of the same width: column, operator, value. The check box
        # and the remove button stand in the first and the last heading.
        self.column_header = QWidget(self)
        column_header = QHBoxLayout(self.column_header)
        self.enabled_checkbox = QCheckBox("启用", self.column_header)
        self.enabled_checkbox.setChecked(True)
        self.column_label = QLabel("列", self.column_header)
        self.operator_label_widget = QLabel("条件", self)
        self.value_header = QWidget(self)
        value_header = QHBoxLayout(self.value_header)
        self.value_label = QLabel("值", self.value_header)
        self.remove_button = QPushButton("删除", self.value_header)
        self.remove_button.setObjectName("removeFilterCondition")
        for header, first, last in (
            (column_header, self.enabled_checkbox, self.column_label),
            (value_header, self.value_label, self.remove_button),
        ):
            header.setContentsMargins(0, 0, 0, 0)
            header.setSpacing(8)
            header.addWidget(first)
            if header is value_header:
                header.addStretch(1)
            header.addWidget(last)
        column_header.addStretch(1)
        self.column_combo = _NarrowComboBox(self)
        self.column_combo.setObjectName("filterColumn")
        self.operator_combo = _NarrowComboBox(self)
        self.operator_combo.setObjectName("filterOperator")

        self.value_stack = _CurrentEditorStack(self)
        self.literal_edit = QLineEdit(self.value_stack)
        self.literal_edit.setObjectName("filterValue")
        self.literal_edit.setClearButtonEnabled(True)
        self.choice_combo = _NarrowComboBox(self.value_stack)
        self.choice_combo.setObjectName("filterChoice")
        self.membership_edit = QPlainTextEdit(self.value_stack)
        self.membership_edit.setObjectName("filterMembership")
        self.membership_edit.setPlaceholderText("每行一个值")
        self.membership_edit.setTabChangesFocus(True)

        self.range_widget = QWidget(self.value_stack)
        range_layout = QHBoxLayout(self.range_widget)
        range_layout.setContentsMargins(0, 0, 0, 0)
        range_layout.setSpacing(6)
        self.range_start = QLineEdit(self.range_widget)
        self.range_start.setObjectName("filterRangeStart")
        self.range_end = QLineEdit(self.range_widget)
        self.range_end.setObjectName("filterRangeEnd")
        range_layout.addWidget(QLabel("从", self.range_widget))
        range_layout.addWidget(self.range_start)
        range_layout.addWidget(QLabel("到", self.range_widget))
        range_layout.addWidget(self.range_end)

        self.datetime_edit = QDateTimeEdit(self.value_stack)
        self.datetime_edit.setObjectName("filterDateTime")
        self.datetime_edit.setCalendarPopup(True)
        self.datetime_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.datetime_range_widget = QWidget(self.value_stack)
        datetime_range_layout = QHBoxLayout(self.datetime_range_widget)
        datetime_range_layout.setContentsMargins(0, 0, 0, 0)
        datetime_range_layout.setSpacing(6)
        self.datetime_range_start = QDateTimeEdit(self.datetime_range_widget)
        self.datetime_range_end = QDateTimeEdit(self.datetime_range_widget)
        for editor in (self.datetime_range_start, self.datetime_range_end):
            editor.setCalendarPopup(True)
            editor.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        datetime_range_layout.addWidget(QLabel("从", self.datetime_range_widget))
        datetime_range_layout.addWidget(self.datetime_range_start)
        datetime_range_layout.addWidget(QLabel("到", self.datetime_range_widget))
        datetime_range_layout.addWidget(self.datetime_range_end)
        self.no_value_label = QLabel("无需填写值", self.value_stack)
        self.formula_edit = QLineEdit(self.value_stack)
        self.formula_edit.setObjectName("filterFormula")
        self.formula_edit.setClearButtonEnabled(True)
        self.formula_edit.setFont(code_font())
        self.formula_edit.setPlaceholderText('例如 [fd_mean] > 0.5 AND [site] = "A"')
        self.formula_edit.setToolTip(
            "写法与“新增列 › 高级公式”相同，结果为真的行会保留；"
            "可以使用内置函数和“设置 › 函数库”中的自定义函数。"
        )

        install_field_help(self.operator_combo, "help.filter.operator")
        install_item_help(self.operator_combo, self._operator_help)
        install_field_help(self.enabled_checkbox, "help.filter.enabled")
        install_field_help(self.membership_edit, "help.filter.membership")

        for widget in (
            self.literal_edit,
            self.choice_combo,
            self.membership_edit,
            self.range_widget,
            self.datetime_edit,
            self.datetime_range_widget,
            self.no_value_label,
            self.formula_edit,
        ):
            self.value_stack.addWidget(widget)

        layout.addWidget(self.column_header, 0, 0)
        layout.addWidget(self.operator_label_widget, 0, 1)
        layout.addWidget(self.value_header, 0, 2)
        layout.addWidget(self.column_combo, 1, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.operator_combo, 1, 1, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.value_stack, 1, 2)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("filterConditionError")
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label, 2, 0, 1, 3)
        for column in range(3):
            layout.setColumnStretch(column, 1)

        self.column_combo.currentIndexChanged.connect(self._refresh_operators)
        self.operator_combo.currentIndexChanged.connect(self._refresh_value_control)
        self.column_combo.activated.connect(self._mark_touched)
        self.operator_combo.activated.connect(self._mark_touched)
        self.enabled_checkbox.toggled.connect(self._mark_touched)
        self.literal_edit.textEdited.connect(self._mark_touched)
        self.formula_edit.textEdited.connect(self._mark_touched)
        self.choice_combo.activated.connect(self._mark_touched)
        self.membership_edit.textChanged.connect(self._mark_touched)
        self.range_start.textEdited.connect(self._mark_touched)
        self.range_end.textEdited.connect(self._mark_touched)
        self.datetime_edit.dateTimeChanged.connect(self._mark_touched)
        self.datetime_range_start.dateTimeChanged.connect(self._mark_touched)
        self.datetime_range_end.dateTimeChanged.connect(self._mark_touched)
        self.remove_button.clicked.connect(lambda: self.removeRequested.emit(self))

    def _mark_touched(self, *_args: object) -> None:
        self._touched = True

    def _set_accessible_names(self) -> None:
        suffix = self.condition_id
        self.enabled_checkbox.setAccessibleName(f"启用筛选条件 {suffix}")
        self.column_combo.setAccessibleName(f"筛选条件 {suffix} 的列")
        self.operator_combo.setAccessibleName(f"筛选条件 {suffix} 的判断方式")
        self.literal_edit.setAccessibleName(f"筛选条件 {suffix} 的值")
        self.formula_edit.setAccessibleName(f"筛选条件 {suffix} 的公式")
        self.choice_combo.setAccessibleName(f"筛选条件 {suffix} 的选项")
        self.membership_edit.setAccessibleName(
            f"筛选条件 {suffix} 的多个值，每行一个"
        )
        self.range_start.setAccessibleName(f"筛选条件 {suffix} 的起始值")
        self.range_end.setAccessibleName(f"筛选条件 {suffix} 的结束值")
        self.datetime_edit.setAccessibleName(f"筛选条件 {suffix} 的日期时间")
        self.datetime_range_start.setAccessibleName(
            f"筛选条件 {suffix} 的起始日期时间"
        )
        self.datetime_range_end.setAccessibleName(
            f"筛选条件 {suffix} 的结束日期时间"
        )
        self.remove_button.setAccessibleName(f"删除筛选条件 {suffix}")
        self.error_label.setAccessibleName(f"筛选条件 {suffix} 错误")

    def _populate_columns(self) -> None:
        for profile in self._profiles.values():
            self.column_combo.addItem(profile.name, profile.name)
        self.column_combo.insertSeparator(self.column_combo.count())
        self.column_combo.addItem("用公式筛选…", FORMULA_COLUMN_KEY)

    def _operator_help(self, row: int, language) -> str:
        code = self.operator_combo.itemData(row)
        if code is None:
            return ""
        key = "formula" if code == FORMULA_FILTER_OPERATOR else str(code)
        return language.tr(f"help.filter.op.{key}")

    def _refresh_operators(self) -> None:
        current = self.operator_combo.currentData()
        self.operator_codes = (
            (FORMULA_FILTER_OPERATOR,)
            if self.is_formula
            else _OPERATORS_BY_KIND[self.profile.kind]
        )
        self.operator_combo.blockSignals(True)
        self.operator_combo.clear()
        for code in self.operator_codes:
            self.operator_combo.addItem(operator_label(code), code)
        selected = self.operator_combo.findData(current)
        self.operator_combo.setCurrentIndex(selected if selected >= 0 else 0)
        self.operator_combo.blockSignals(False)
        self._refresh_value_control()

    def _refresh_value_control(self) -> None:
        operator = str(self.operator_combo.currentData())
        self.literal_edit.setValidator(None)
        self.literal_edit.setCompleter(None)
        self.range_start.setValidator(None)
        self.range_end.setValidator(None)
        formula = operator == FORMULA_FILTER_OPERATOR
        self._set_formula_layout(formula)
        self.value_label.setText("公式" if formula else "值")
        if formula:
            self.value_control_kind = "formula"
            self.value_stack.setCurrentWidget(self.formula_edit)
            return
        profile = self.profile

        if operator in {"isna", "notna"}:
            self.value_control_kind = "none"
            self.value_stack.setCurrentWidget(self.no_value_label)
        elif operator == "between":
            if profile.kind == ColumnKind.DATETIME:
                self.value_control_kind = "datetime_range"
                self.value_stack.setCurrentWidget(self.datetime_range_widget)
                return
            self.value_control_kind = "range"
            if profile.kind == ColumnKind.NUMBER:
                self.range_start.setValidator(_number_validator(self.range_start))
                self.range_end.setValidator(_number_validator(self.range_end))
                placeholder = "数值"
            else:
                placeholder = "值"
            self.range_start.setPlaceholderText(placeholder)
            self.range_end.setPlaceholderText(placeholder)
            self.value_stack.setCurrentWidget(self.range_widget)
        elif operator in {"in", "not_in"}:
            self.value_control_kind = "multi"
            self.value_stack.setCurrentWidget(self.membership_edit)
        elif operator in {"==", "!="} and (
            profile.kind == ColumnKind.BOOLEAN or profile.values
        ):
            self.value_control_kind = "choice"
            self.choice_combo.clear()
            values = (True, False) if profile.kind == ColumnKind.BOOLEAN else profile.values
            for value in values:
                label = "是" if value is True else "否" if value is False else str(value)
                self.choice_combo.addItem(label, value)
            self.value_stack.setCurrentWidget(self.choice_combo)
        elif profile.kind == ColumnKind.DATETIME:
            self.value_control_kind = "datetime"
            self.value_stack.setCurrentWidget(self.datetime_edit)
        else:
            self.value_control_kind = "literal"
            if profile.kind == ColumnKind.NUMBER:
                self.literal_edit.setValidator(_number_validator(self.literal_edit))
                self.literal_edit.setPlaceholderText("数值")
            else:
                self.literal_edit.setPlaceholderText("值")
                if profile.values:
                    completer = QCompleter(
                        [str(value) for value in profile.values],
                        self.literal_edit,
                    )
                    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                    self.literal_edit.setCompleter(completer)
            self.value_stack.setCurrentWidget(self.literal_edit)

    def _set_formula_layout(self, formula: bool) -> None:
        """Give a formula the operator's space too; it has no operator to pick."""

        if formula == self._formula_layout:
            return
        self._formula_layout = formula
        grid = self._grid
        for widget in (self.value_header, self.value_stack):
            grid.removeWidget(widget)
        self.operator_label_widget.setVisible(not formula)
        self.operator_combo.setVisible(not formula)
        first, columns = (1, 2) if formula else (2, 1)
        grid.addWidget(self.value_header, 0, first, 1, columns)
        grid.addWidget(self.value_stack, 1, first, 1, columns)

    def set_column(self, column: str) -> None:
        index = self.column_combo.findData(column or FORMULA_COLUMN_KEY)
        if index < 0:
            raise ValueError(f"Unknown filter column: {column}")
        self.column_combo.setCurrentIndex(index)
        self._touched = True

    def set_operator(self, operator: str) -> None:
        index = self.operator_combo.findData(operator)
        if index < 0:
            raise ValueError(f"Operator is not valid for the selected column: {operator}")
        self.operator_combo.setCurrentIndex(index)
        self._touched = True

    def set_value(self, value: Any) -> None:
        self._touched = True
        if self.value_control_kind == "none":
            return
        if self.value_control_kind == "formula":
            self.formula_edit.setText("" if value is None else str(value))
            return
        if self.value_control_kind == "datetime_range":
            values = tuple(value or ()) if not isinstance(value, str) else ()
            if len(values) == 2:
                for editor, item in zip(
                    (self.datetime_range_start, self.datetime_range_end),
                    values,
                ):
                    parsed = _date_time(item)
                    if parsed is not None:
                        editor.setDateTime(parsed)
            return
        if self.value_control_kind == "range":
            values = (
                tuple(value or ())
                if not isinstance(value, str)
                else tuple(value.split(",", 1))
            )
            if len(values) == 2:
                self.range_start.setText(str(values[0]))
                self.range_end.setText(str(values[1]))
            return
        if self.value_control_kind == "multi":
            values = value if isinstance(value, (tuple, list)) else (value,)
            self.membership_edit.setPlainText(
                "\n".join(str(item) for item in values if item is not None)
            )
            return
        if self.value_control_kind == "choice":
            for index in range(self.choice_combo.count()):
                item = self.choice_combo.itemData(index)
                if item == value or str(item) == str(value):
                    self.choice_combo.setCurrentIndex(index)
                    return
            self.choice_combo.addItem(str(value), value)
            self.choice_combo.setCurrentIndex(self.choice_combo.count() - 1)
            return
        if self.value_control_kind == "datetime":
            parsed = _date_time(value)
            if parsed is not None:
                self.datetime_edit.setDateTime(parsed)
            return
        self.literal_edit.setText("" if value is None else str(value))

    def set_condition(self, condition: FilterCondition) -> None:
        self.condition_id = condition.condition_id or self.condition_id
        self._set_accessible_names()
        self.enabled_checkbox.setChecked(condition.enabled)
        self.set_column(
            FORMULA_COLUMN_KEY
            if condition.operator == FORMULA_FILTER_OPERATOR
            else condition.column
        )
        self.set_operator(condition.operator)
        self.set_value(condition.value)

    def set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))
        if message:
            self.column_combo.setFocus(Qt.FocusReason.OtherFocusReason)

    def is_blank(self) -> bool:
        if not self._touched:
            return True
        if self.value_control_kind in {
            "none",
            "choice",
            "datetime",
            "datetime_range",
        }:
            return False
        if self.value_control_kind == "formula":
            return not self.formula_edit.text().strip()
        if self.value_control_kind == "range":
            return not self.range_start.text().strip() and not self.range_end.text().strip()
        if self.value_control_kind == "multi":
            return not self.membership_edit.toPlainText().strip()
        return not self.literal_edit.text().strip()

    def condition(self) -> FilterCondition:
        operator = str(self.operator_combo.currentData())
        if operator == FORMULA_FILTER_OPERATOR:
            return FilterCondition(
                column="",
                operator=FORMULA_FILTER_OPERATOR,
                value=self.formula_edit.text().strip(),
                condition_id=self.condition_id,
                enabled=self.enabled_checkbox.isChecked(),
            )
        value: Any = None
        if self.value_control_kind == "datetime_range":
            value = (
                self.datetime_range_start.dateTime().toPython(),
                self.datetime_range_end.dateTime().toPython(),
            )
        elif self.value_control_kind == "range":
            value = (self.range_start.text().strip(), self.range_end.text().strip())
        elif self.value_control_kind == "multi":
            value = tuple(
                line.strip()
                for line in self.membership_edit.toPlainText().splitlines()
                if line.strip()
            )
        elif self.value_control_kind == "choice":
            value = self.choice_combo.currentData()
        elif self.value_control_kind == "datetime":
            value = self.datetime_edit.dateTime().toPython()
        elif self.value_control_kind == "literal":
            text = self.literal_edit.text()
            if self.profile.kind == ColumnKind.NUMBER:
                try:
                    value = float(text)
                except ValueError:
                    value = text
            else:
                value = text
        return FilterCondition(
            column=str(self.column_combo.currentData()),
            operator=operator,
            value=value,
            condition_id=self.condition_id,
            enabled=self.enabled_checkbox.isChecked(),
        )


_OPERATOR_SYMBOLS = {
    "==": "=",
    "!=": "≠",
    ">": ">",
    ">=": "≥",
    "<": "<",
    "<=": "≤",
}


def _describe_value(value: object) -> str:
    if isinstance(value, str):
        return f'"{value}"'
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def describe_filter_condition(condition: FilterCondition) -> str:
    """Return one readable condition such as ``[fd_mean] > 0.5``."""

    operator = condition.operator
    if operator == FORMULA_FILTER_OPERATOR:
        return str(condition.value)
    column = f"[{condition.column}]"
    if operator in _OPERATOR_SYMBOLS:
        return f"{column} {_OPERATOR_SYMBOLS[operator]} {_describe_value(condition.value)}"
    label = translate_ui_text(operator_label(operator))
    if operator in {"isna", "notna"}:
        return f"{column} {label}"
    if operator == "between" and isinstance(condition.value, (list, tuple)) and len(condition.value) == 2:
        low, high = condition.value
        return f"{column} {label} {_describe_value(low)}–{_describe_value(high)}"
    if operator in {"in", "not_in"} and isinstance(condition.value, (list, tuple)):
        values = ", ".join(_describe_value(item) for item in condition.value)
        return f"{column} {label} ({values})"
    return f"{column} {label} {_describe_value(condition.value)}"


def describe_filter_expression(
    expression: FilterExpression,
    *,
    and_word: str = "且",
    or_word: str = "或",
) -> str:
    """Return one line describing the enabled conditions of ``expression``."""

    def joined(parts: list[str], join: str) -> str:
        word = and_word if join == "all" else or_word
        return f" {word} ".join(parts)

    groups: list[str] = []
    for group in expression.groups:
        parts = [
            describe_filter_condition(condition)
            for condition in group.conditions
            if condition.enabled
        ]
        if parts:
            groups.append(joined(parts, group.join))
    if len(groups) > 1:
        groups = [f"({group})" if (" " + and_word + " ") in group or (" " + or_word + " ") in group else group for group in groups]
    return joined(groups, expression.group_join)


def filter_description(expression: FilterExpression) -> str:
    """The filter as one line, in the interface language."""

    try:
        language = get_or_create_language_controller()
        return describe_filter_expression(
            expression,
            and_word=language.tr("journal.filter.and"),
            or_word=language.tr("journal.filter.or"),
        )
    except (KeyError, RuntimeError):
        return ""


__all__ = [
    "FORMULA_COLUMN_KEY",
    "filter_description",
    "FilterConditionRow",
    "describe_filter_condition",
    "describe_filter_expression",
    "operator_label",
]
