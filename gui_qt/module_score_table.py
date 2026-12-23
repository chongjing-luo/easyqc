"""Shared draft-only behavior for QC-module score tables."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QSizePolicy,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
)

from core.column_types import CATEGORY, NUMBER, is_number_text
from gui_qt.i18n import (
    LanguageController,
    get_or_create_language_controller,
    translate_ui_text,
)
from gui_qt.theme import configure_data_grid
from models.qcmodule import Score

SCORE_ROW_HEIGHT = 32
# Item, options, and what the options make of it: a number or a category.
VALUES_COLUMN = 1
TYPE_COLUMN = 2


def score_type(values: str) -> str:
    """``number``, ``category`` or, while the text is not usable, nothing.

    ``4`` and ``0-4`` give numbers. So do numbers separated by commas, which
    is how both are stored; any other option makes the score a category.
    """

    try:
        # Row 1 only names the row in the message, which nobody sees here.
        options = [option for option in score_options_text(1, values).split(",") if option]
    except ValueError:
        return ""  # Refused on saving, with the reason.
    if not options:
        return ""
    return NUMBER if all(map(is_number_text, options)) else CATEGORY


def show_score_types(table: QTableWidget) -> None:
    """Write the type of every score into the read-only last column."""

    if table.columnCount() <= TYPE_COLUMN:
        return
    language = get_or_create_language_controller()
    was_blocked = table.blockSignals(True)
    try:
        for row in range(table.rowCount()):
            values = table.item(row, VALUES_COLUMN)
            kind = score_type(values.text() if values is not None else "")
            item = table.item(row, TYPE_COLUMN)
            if item is None:
                item = QTableWidgetItem()
                item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                table.setItem(row, TYPE_COLUMN, item)
            item.setText(language.tr(f"score.type.{kind}") if kind else "")
            item.setToolTip(language.tr(f"score.type.{kind}.help") if kind else "")
    finally:
        table.blockSignals(was_blocked)


def set_up_score_columns(table: QTableWidget) -> None:
    """Give a score table its columns; the type follows what is typed."""

    table.setColumnCount(TYPE_COLUMN + 1)
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setSectionResizeMode(0, QHeaderView.Interactive)
    header.setSectionResizeMode(VALUES_COLUMN, QHeaderView.Stretch)
    header.setSectionResizeMode(TYPE_COLUMN, QHeaderView.ResizeToContents)

    def changed(item: QTableWidgetItem) -> None:
        if item.column() == VALUES_COLUMN:
            show_score_types(item.tableWidget())

    table.itemChanged.connect(changed)


def sync_score_table_height(table: QTableWidget) -> int:
    """Apply native header/row/frame height to one score table and return it."""

    if not isinstance(table, QTableWidget):
        raise TypeError("score table height requires QTableWidget")
    table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    if table.property("dataGrid") != "true":
        configure_data_grid(table)
        # High enough for the editor that opens in a cell.
        table.verticalHeader().setMinimumSectionSize(SCORE_ROW_HEIGHT)
    show_score_types(table)
    table.resizeRowsToContents()
    header_height = table.horizontalHeader().height()
    if header_height <= 0:
        header_height = table.horizontalHeader().sizeHint().height()
    height = (
        header_height
        + sum(table.rowHeight(row) for row in range(table.rowCount()))
        + table.frameWidth() * 2
    )
    table.setFixedHeight(height)
    policy = table.sizePolicy()
    policy.setVerticalPolicy(QSizePolicy.Fixed)
    table.setSizePolicy(policy)
    return height


def move_score_row(table: QTableWidget, delta: int) -> bool:
    """Move the selected complete score row by one position in the draft."""

    if not isinstance(table, QTableWidget):
        raise TypeError("score row movement requires QTableWidget")
    if (
        isinstance(delta, bool)
        or not isinstance(delta, int)
        or delta not in (-1, 1)
    ):
        raise ValueError("score row delta must be -1 or 1")

    selection_model = table.selectionModel()
    source_row = table.currentRow()
    if (
        source_row < 0
        or selection_model is None
        or not selection_model.hasSelection()
    ):
        return False
    target_row = source_row + delta
    if target_row < 0 or target_row >= table.rowCount():
        return False

    current_column = table.currentColumn()
    source_items = [
        table.takeItem(source_row, column)
        for column in range(table.columnCount())
    ]
    target_items = [
        table.takeItem(target_row, column)
        for column in range(table.columnCount())
    ]
    for column, item in enumerate(source_items):
        if item is not None:
            table.setItem(target_row, column, item)
    for column, item in enumerate(target_items):
        if item is not None:
            table.setItem(source_row, column, item)

    table.clearSelection()
    table.selectRow(target_row)
    if table.columnCount():
        table.setCurrentCell(
            target_row,
            min(max(current_column, 0), table.columnCount() - 1),
        )
    sync_score_table_height(table)
    return True


def update_score_move_actions(
    table: QTableWidget,
    up: QAction | QAbstractButton,
    down: QAction | QAbstractButton,
) -> None:
    """Enable score move controls only when the selected row can move."""

    if not isinstance(table, QTableWidget):
        raise TypeError("score move actions require QTableWidget")
    if not isinstance(up, (QAction, QAbstractButton)) or not isinstance(
        down,
        (QAction, QAbstractButton),
    ):
        raise TypeError("score move controls require QAction or QAbstractButton")

    selection_model = table.selectionModel()
    row = table.currentRow()
    selected = (
        row >= 0
        and selection_model is not None
        and selection_model.hasSelection()
    )
    up.setEnabled(selected and row > 0)
    down.setEnabled(selected and row < table.rowCount() - 1)


# What a new score row shows before it is edited. It becomes rating data once
# the module is saved, so it is English whatever the interface language is
# (the user asked for this on 2026-12-19; before it followed the interface).
DEFAULT_SCORE_ROW: tuple[str, str] = ("Quality", "Poor,Fair,Good")


def default_score_row(language: LanguageController) -> tuple[str, str]:
    """Return the starter score row, the same in every interface language.

    The values are never translated again afterwards. ``language`` is still
    taken so that both editors that add score rows call this the same way.
    """

    if not isinstance(language, LanguageController):
        raise TypeError("default score row requires LanguageController")
    return DEFAULT_SCORE_ROW


# Which of the manual's rules a refused spelling breaks; shown in the message.
_REVERSED_RANGE = "范围的结束不能小于起始，例如 0-4"
_NOT_A_COUNT = "数量必须是正整数，例如 4 表示 1 到 4"
_BROKEN_OPTIONS = "用英文逗号分隔的选项不能为空、不能重复，也不能含换行"
# A count written with a minus sign: Score.PATTERNS has no pattern for it.
_NEGATIVE_COUNT = re.compile(r"-\s*\d+")
# At most this many options come out of a range or a count, so that a mistyped
# count such as 44444444 is refused instead of expanded.
MAX_SCORE_OPTIONS = 1000
_TOO_MANY_OPTIONS = f"范围或数量最多 {MAX_SCORE_OPTIONS} 个选项"


def _refused_options(row: int, value: str, reason: str) -> ValueError:
    return ValueError(
        translate_ui_text(f"第 {row} 行评分项的分值“{value}”无效：{reason}")
    )


def score_options_text(row: int, text: str) -> str:
    """Return the stored option list for the values cell of one rating item.

    ``row`` is the number of the score row as the person sees it (from 1).
    The manual promises three spellings, which ``Score.parse_num`` expands: a
    range such as ``0-4``, a count such as ``4`` (1 to 4), and options
    separated by commas. One option that is neither, such as ``Done``, and an
    empty cell are returned unchanged. A spelling that looks like one of the
    three but is not (``5-1``, ``0``, ``a,,b``, ``a,a``) raises ``ValueError``
    naming the row and the text: stored as typed, it would be one button
    called ``5-1``. A range or a count is also refused when it would give
    more than ``MAX_SCORE_OPTIONS`` options, before anything is expanded.
    """

    value = text.strip()
    if not value:
        return ""
    if "," not in value:
        # Judge a range or a count by its numbers before parse_num expands it.
        numbers = re.fullmatch(Score.PATTERNS["range"], value)
        if numbers is not None:
            count = int(numbers.group(2)) - int(numbers.group(1)) + 1
        else:
            numbers = re.fullmatch(Score.PATTERNS["single"], value)
            count = int(numbers.group(1)) if numbers is not None else None
        if count is not None and count > MAX_SCORE_OPTIONS:
            raise _refused_options(row, value, _TOO_MANY_OPTIONS)
    parsed = Score.parse_num(value)
    if isinstance(parsed, list):
        return ",".join(parsed)
    if isinstance(parsed, str):
        return parsed
    # parse_num refused the text: tell which of its rules it breaks.
    if "," in value:
        reason = _BROKEN_OPTIONS
    elif re.fullmatch(Score.PATTERNS["range"], value):
        reason = _REVERSED_RANGE
    elif (
        re.fullmatch(Score.PATTERNS["single"], value)
        or _NEGATIVE_COUNT.fullmatch(value)
    ):
        reason = _NOT_A_COUNT
    else:
        return value
    raise _refused_options(row, value, reason)


__all__ = [
    "default_score_row",
    "move_score_row",
    "score_options_text",
    "sync_score_table_height",
    "update_score_move_actions",
]
