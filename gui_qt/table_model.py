"""Read-only Qt models over Core table results and plain previews."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Iterable

import pandas as pd
from pandas.api import types as ptypes
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt

from core.table_view_service import TableViewError, TableViewService
from gui_qt.i18n import LanguageController, get_or_create_language_controller
from models.table_view_state import RowWindow, SortRule, TableViewResult


# Rows are fetched from the source in blocks while the view scrolls; only a
# bounded number of blocks stay in memory, so any table size scrolls smoothly.
RESULT_BLOCK_ROWS = 256
RESULT_BLOCK_LIMIT = 48


@dataclass(frozen=True)
class QtTableRowReference:
    """Stable bridge from a visual row to Core result/source identity."""

    result_position: int
    source_position: int
    easyqcid: str


def display_value(value: Any) -> str:
    """The text a table cell shows for one stored value."""

    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, pd.Timestamp):
        return value.isoformat(sep=" ")
    return str(value)


class QtTableModel(QAbstractTableModel):
    """Expose a Core table result through Qt's model/view roles.

    Two ways to feed it:

    * :meth:`set_result` — every row of an applied result; rows are read from
      the service in blocks while the view scrolls (continuous scrolling).
    * :meth:`set_window` — one materialized :class:`RowWindow`.
    """

    def __init__(
        self,
        window: RowWindow,
        parent=None,
        *,
        language: LanguageController | None = None,
    ) -> None:
        super().__init__(parent)
        self._language = language
        self._frame = pd.DataFrame()
        self._source_positions: tuple[int, ...] = ()
        self._offset = 0
        self._matched_total = 0
        self._sort_rules: tuple[SortRule, ...] = ()
        self._service: TableViewService | None = None
        self._result: TableViewResult | None = None
        self._columns: tuple[str, ...] = ()
        self._blocks: OrderedDict[int, pd.DataFrame] = OrderedDict()
        self._numeric: dict[int, bool] = {}
        self.set_window(window)

    # ---- feeding ---------------------------------------------------------

    def set_window(self, window: RowWindow) -> None:
        if not isinstance(window, RowWindow):
            raise TypeError("QtTableModel requires a RowWindow")
        if len(window.dataframe) != len(window.source_positions):
            raise ValueError("RowWindow dataframe and source_positions must have equal length")
        self.beginResetModel()
        self._clear_result()
        self._frame = window.dataframe.copy(deep=True).reset_index(drop=True)
        self._source_positions = tuple(int(value) for value in window.source_positions)
        self._offset = int(window.offset)
        self._matched_total = int(window.matched_total)
        self.endResetModel()

    def set_result(
        self,
        service: TableViewService,
        result: TableViewResult,
        columns: Iterable[str],
    ) -> None:
        """Show every row of ``result`` (``columns`` in order), read on demand."""

        if not isinstance(service, TableViewService):
            raise TypeError("set_result requires a TableViewService")
        if not isinstance(result, TableViewResult):
            raise TypeError("set_result requires a TableViewResult")
        names = tuple(str(column) for column in columns)
        # Validate once (unknown or duplicate columns fail here, not while painting).
        service.get_window(result, 0, 1, columns=names)
        self.beginResetModel()
        self._clear_result()
        self._frame = pd.DataFrame(columns=list(names))
        self._source_positions = ()
        self._offset = 0
        self._matched_total = int(result.matched_total)
        self._service = service
        self._result = result
        self._columns = names
        self.endResetModel()

    @property
    def is_result(self) -> bool:
        """True while the model shows a whole result (continuous scrolling)."""

        return self._result is not None

    def _clear_result(self) -> None:
        self._service = None
        self._result = None
        self._columns = ()
        self._blocks = OrderedDict()
        self._numeric = {}

    # ---- Qt model API ------------------------------------------------------

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        if self._result is not None:
            return self._matched_total
        return len(self._frame.index)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        if parent.isValid():
            return 0
        if self._result is not None:
            return len(self._columns)
        return len(self._frame.columns)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None
        if role not in (Qt.DisplayRole, Qt.TextAlignmentRole, Qt.UserRole):
            return None
        if role == Qt.TextAlignmentRole:
            horizontal = Qt.AlignRight if self._is_numeric(index.column()) else Qt.AlignLeft
            return horizontal | Qt.AlignVCenter
        try:
            value = self._value(index.row(), index.column())
        except (IndexError, TableViewError):
            return None
        if role == Qt.DisplayRole:
            return self._display_value(value)
        return value

    def headerData(self, section: int, orientation, role: int = Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and 0 <= section < self.columnCount():
            if role == Qt.TextAlignmentRole:
                # Numbers sit on the right like a ledger; the header follows.
                horizontal = Qt.AlignRight if self._is_numeric(section) else Qt.AlignLeft
                return horizontal | Qt.AlignVCenter
            column = self._column_name(section)
            if role == Qt.DisplayRole:
                return column
            if role == Qt.ToolTipRole:
                for priority, rule in enumerate(self._sort_rules, start=1):
                    if rule.column == column:
                        if self._language is None:
                            direction = "升序" if rule.ascending else "降序"
                            return f"排序优先级 {priority} · {direction}"
                        direction = self._language.tr(
                            "table.sort.ascending"
                            if rule.ascending
                            else "table.sort.descending"
                        )
                        return self._language.tr(
                            "table.sort.tooltip",
                            priority=priority,
                            direction=direction,
                        )
        if orientation == Qt.Vertical and 0 <= section < self.rowCount() and role == Qt.DisplayRole:
            return str(self._offset + section + 1)
        return None

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.NoItemFlags
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable

    # ---- EasyQC helpers -----------------------------------------------------

    def column_names(self) -> tuple[str, ...]:
        """The shown columns, in order."""

        if self._result is not None:
            return self._columns
        return tuple(str(column) for column in self._frame.columns)

    def row_reference(self, row: int) -> QtTableRowReference:
        if row < 0 or row >= self.rowCount():
            raise IndexError("table row is outside the current window")
        easyqcid = ""
        names = self.column_names()
        if "easyqcid" in names:
            value = self._value(row, names.index("easyqcid"))
            easyqcid = "" if _missing(value) else str(value).strip()
        if self._result is not None:
            source_position = int(self._result.source_positions[row])
        else:
            source_position = self._source_positions[row]
        return QtTableRowReference(
            result_position=self._offset + row,
            source_position=source_position,
            easyqcid=easyqcid,
        )

    def snapshot(self) -> pd.DataFrame:
        """A detached copy of every shown row (materializes a whole result)."""

        if self._result is not None and self._service is not None:
            if not self._matched_total:
                return pd.DataFrame(columns=list(self._columns))
            return self._service.get_window(
                self._result, 0, self._matched_total, columns=self._columns
            ).dataframe
        return self._frame.copy(deep=True)

    def set_sort_rules(self, rules: tuple[SortRule, ...]) -> None:
        self._sort_rules = tuple(rules)
        if self.columnCount():
            self.headerDataChanged.emit(Qt.Horizontal, 0, self.columnCount() - 1)

    def retranslate_ui(self) -> None:
        if self.columnCount():
            self.headerDataChanged.emit(Qt.Horizontal, 0, self.columnCount() - 1)

    # ---- internals -----------------------------------------------------------

    def _column_name(self, section: int) -> str:
        if self._result is not None:
            return self._columns[section]
        return str(self._frame.columns[section])

    def _value(self, row: int, column: int) -> Any:
        if self._result is None:
            return self._frame.iat[row, column]
        if row < 0 or row >= self._matched_total:
            raise IndexError(row)
        block_index = row // RESULT_BLOCK_ROWS
        block = self._block(block_index)
        return block.iat[row - block_index * RESULT_BLOCK_ROWS, column]

    def _block(self, block_index: int) -> pd.DataFrame:
        block = self._blocks.get(block_index)
        if block is not None:
            self._blocks.move_to_end(block_index)
            return block
        assert self._service is not None and self._result is not None
        block = self._service.get_window(
            self._result,
            block_index * RESULT_BLOCK_ROWS,
            RESULT_BLOCK_ROWS,
            columns=self._columns,
        ).dataframe
        if not self._numeric:
            self._numeric = {
                position: bool(ptypes.is_numeric_dtype(block.dtypes.iloc[position]))
                and not ptypes.is_bool_dtype(block.dtypes.iloc[position])
                for position in range(len(self._columns))
            }
        self._blocks[block_index] = block
        while len(self._blocks) > RESULT_BLOCK_LIMIT:
            self._blocks.popitem(last=False)
        return block

    def _is_numeric(self, column: int) -> bool:
        if self._result is None:
            if column >= len(self._frame.columns):
                return False
            return bool(ptypes.is_numeric_dtype(self._frame.iloc[:, column].dtype))
        if not self._numeric and self._matched_total:
            try:
                self._block(0)
            except TableViewError:
                return False
        return self._numeric.get(column, False)

    @staticmethod
    def _display_value(value: Any) -> str:
        return display_value(value)


class DataFrameTableModel(QAbstractTableModel):
    """Read-only model over one in-memory DataFrame (all rows, painted on demand).

    ``headers`` replaces the shown column titles; titles at
    ``translatable_headers`` and the cells of ``translatable_columns`` are
    interface text (e.g. 行 / 错误 and error messages) and follow the language.
    """

    def __init__(
        self,
        frame: pd.DataFrame | None = None,
        parent=None,
        *,
        language: LanguageController | None = None,
    ) -> None:
        super().__init__(parent)
        self._language = language
        self._frame = pd.DataFrame()
        self._headers: tuple[str, ...] = ()
        self._translatable_headers: frozenset[int] = frozenset()
        self._translatable_columns: frozenset[int] = frozenset()
        self._numeric: tuple[bool, ...] = ()
        if language is not None:
            language.languageChanged.connect(self._language_changed)
        self.set_frame(frame if frame is not None else pd.DataFrame())

    def set_frame(
        self,
        frame: pd.DataFrame,
        *,
        headers: Iterable[str] | None = None,
        translatable_headers: Iterable[int] = (),
        translatable_columns: Iterable[int] = (),
    ) -> None:
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("DataFrameTableModel requires a DataFrame")
        titles = (
            tuple(str(column) for column in frame.columns)
            if headers is None
            else tuple(str(title) for title in headers)
        )
        if len(titles) != len(frame.columns):
            raise ValueError("header count must match the frame's columns")
        self.beginResetModel()
        self._frame = frame.reset_index(drop=True)
        self._headers = titles
        self._translatable_headers = frozenset(int(i) for i in translatable_headers)
        self._translatable_columns = frozenset(int(i) for i in translatable_columns)
        self._numeric = tuple(
            bool(ptypes.is_numeric_dtype(dtype)) and not ptypes.is_bool_dtype(dtype)
            for dtype in self._frame.dtypes
        )
        self.endResetModel()

    def clear(self) -> None:
        self.set_frame(pd.DataFrame())

    def frame(self) -> pd.DataFrame:
        """The shown rows (shared; do not modify)."""

        return self._frame

    def column_names(self) -> tuple[str, ...]:
        return tuple(str(column) for column in self._frame.columns)

    def header_text(self, section: int) -> str:
        text = self._headers[section]
        if section in self._translatable_headers:
            return self._translate(text)
        return text

    def cell_text(self, row: int, column: int) -> str:
        text = display_value(self._frame.iat[row, column])
        if column in self._translatable_columns and text:
            return self._translate(text)
        return text

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._frame.index)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._frame.columns)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None
        if role == Qt.DisplayRole:
            return self.cell_text(index.row(), index.column())
        if role == Qt.TextAlignmentRole:
            numeric = self._numeric[index.column()] if index.column() < len(self._numeric) else False
            return (Qt.AlignRight if numeric else Qt.AlignLeft) | Qt.AlignVCenter
        if role == Qt.UserRole:
            return self._frame.iat[index.row(), index.column()]
        return None

    def headerData(self, section: int, orientation, role: int = Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and 0 <= section < self.columnCount():
            if role == Qt.DisplayRole:
                return self.header_text(section)
            if role == Qt.TextAlignmentRole:
                numeric = self._numeric[section] if section < len(self._numeric) else False
                return (Qt.AlignRight if numeric else Qt.AlignLeft) | Qt.AlignVCenter
            if role == Qt.UserRole:
                return str(self._frame.columns[section])
        if orientation == Qt.Vertical and 0 <= section < self.rowCount() and role == Qt.DisplayRole:
            return str(section + 1)
        return None

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.NoItemFlags
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable

    def localize(self, controller: LanguageController) -> None:
        """Follow ``controller`` (called when a language switch reaches the view)."""

        if controller is not self._language:
            self._language = controller
        self._language_changed()

    def _translate(self, text: str) -> str:
        language = self._language
        if language is None:
            try:
                language = get_or_create_language_controller()
            except RuntimeError:
                return text
        return language.translate_source(text)

    def _language_changed(self, *_args) -> None:
        if self.columnCount():
            self.headerDataChanged.emit(Qt.Horizontal, 0, self.columnCount() - 1)
        if self.rowCount() and self._translatable_columns:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(self.rowCount() - 1, self.columnCount() - 1),
                [Qt.DisplayRole],
            )


def _missing(value: Any) -> bool:
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


FIT_SAMPLE_ROWS = 120
FIT_MIN_WIDTH = 56
FIT_MAX_WIDTH = 340
FIT_PADDING = 38  # 10px cell padding each side, the style's item margins, air


def content_column_width(
    view,
    section: int,
    *,
    sample_rows: int = FIT_SAMPLE_ROWS,
    minimum: int = FIT_MIN_WIDTH,
    maximum: int = FIT_MAX_WIDTH,
) -> int:
    """Width that shows the header and the first rows of one column untruncated.

    Only the first ``sample_rows`` rows are measured, so it stays cheap on
    very long tables; values longer than ``maximum`` are elided as before.
    """

    model = view.model()
    if model is None or not 0 <= section < model.columnCount():
        return minimum
    header_metrics = view.horizontalHeader().fontMetrics()
    header_text = str(model.headerData(section, Qt.Horizontal, Qt.DisplayRole) or "")
    # Header text is semibold and may carry a sort arrow.
    widest = int(header_metrics.horizontalAdvance(header_text) * 1.08) + 18
    metrics = view.fontMetrics()
    for row in range(min(int(sample_rows), model.rowCount())):
        text = model.data(model.index(row, section), Qt.DisplayRole)
        if text:
            widest = max(widest, metrics.horizontalAdvance(str(text)))
            if widest >= maximum:
                break
    return max(int(minimum), min(int(maximum), widest + FIT_PADDING))


def fit_columns_to_content(view, **kwargs) -> None:
    """Size every column of ``view`` with :func:`content_column_width`."""

    model = view.model()
    if model is None:
        return
    for section in range(model.columnCount()):
        view.setColumnWidth(section, content_column_width(view, section, **kwargs))


__all__ = [
    "content_column_width",
    "fit_columns_to_content",
    "DataFrameTableModel",
    "QtTableModel",
    "QtTableRowReference",
    "RESULT_BLOCK_LIMIT",
    "RESULT_BLOCK_ROWS",
    "display_value",
]
