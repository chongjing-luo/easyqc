"""Cell selection and TSV copy shared by read-only Qt tables.

Views are supplied in left-to-right order (frozen first), over one model.
Serialization has no side effects; only copy_selected_cells writes the clipboard.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence

from PySide6.QtCore import QItemSelectionModel, QModelIndex, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QTableView

from gui_qt.i18n import (
    LanguageController,
    get_or_create_language_controller,
    translate_ui_text,
)

# Copying reads every selected cell through model.data(); the production table
# model takes about 16 µs per cell, so the limit is about 16 seconds of work.
MAX_COPY_CELLS = 1_000_000


class _SelectedCells:
    """Selected cells at least one view shows: one bit per model row for each column.

    Built from selection ranges, never from expanded indexes, so a select-all on
    a large table is a few bitmap operations instead of one object per cell.
    ``len()`` is the number of cells, ``in`` tests a ``(row, column)``, and
    ``rows`` and ``columns`` are the model rows and columns holding a selected
    cell. Without arguments it is the empty selection.
    """

    def __init__(
        self,
        views: Sequence[QTableView] = (),
        rows: Sequence[int] = (),
        columns: Sequence[int] = (),
        shown_rows: Sequence[bytearray] = (),
    ) -> None:
        self._rows = rows
        self._byte_count = len(shown_rows[0]) if shown_rows else 0
        bitmaps: dict[int, int] = {}
        count = 0
        for view, shown in zip(views, shown_rows):
            selection_model = view.selectionModel()
            if selection_model is None:
                continue
            shown_row_bits = int.from_bytes(shown, "little")
            shown_columns = {column for column in columns if not view.isColumnHidden(column)}
            for selected_range in selection_model.selection():
                range_rows = (1 << (selected_range.bottom() + 1)) - (1 << selected_range.top())
                row_bits = shown_row_bits & range_rows
                if not row_bits:
                    continue
                for column in range(selected_range.left(), selected_range.right() + 1):
                    if column not in shown_columns:
                        continue
                    # A cell that an earlier range or view already counted is not counted twice.
                    count += (row_bits & ~bitmaps.get(column, 0)).bit_count()
                    bitmaps[column] = bitmaps.get(column, 0) | row_bits
        self._count = count
        self._bitmaps = bitmaps
        self._by_column = {
            column: bits.to_bytes(self._byte_count, "little")
            for column, bits in bitmaps.items()
        }

    def __len__(self) -> int:
        return self._count

    def __contains__(self, cell: tuple[int, int]) -> bool:
        row, column = cell
        bits = self._by_column.get(column)
        if bits is None or row >= 8 * len(bits):
            return False
        return bool(bits[row >> 3] >> (row & 7) & 1)

    @property
    def rows(self) -> set[int]:
        """Model rows that hold a selected cell."""

        marked = 0
        for bits in self._bitmaps.values():
            marked |= bits
        marked_bytes = marked.to_bytes(self._byte_count, "little")
        return {row for row in self._rows if marked_bytes[row >> 3] >> (row & 7) & 1}

    @property
    def columns(self) -> set[int]:
        """Model columns that hold a selected cell."""

        return set(self._bitmaps)


def _visible_selection(views: Sequence[QTableView]):
    """Return visible axes and selected cells; reject unrelated table models."""
    if not views:
        return None, [], [], _SelectedCells()
    model = views[0].model()
    if any(view.model() is not model for view in views):
        raise ValueError("Clipboard views must share the same model")
    if model is None:
        return None, [], [], _SelectedCells()
    columns = []
    for view in views:
        header = view.horizontalHeader()
        for visual in range(header.count()):
            column = header.logicalIndex(visual)
            if not view.isColumnHidden(column) and column not in columns:
                columns.append(column)
    # A column of buttons cannot be selected, but a range that spans it counts it.
    if model.rowCount():
        columns = [
            column for column in columns
            if model.flags(model.index(0, column)) & Qt.ItemIsSelectable
        ]
    header = views[0].verticalHeader()
    if not any(
        view.verticalHeader().sectionsHidden() or view.verticalHeader().sectionsMoved()
        for view in views
    ):
        # Asking Qt about every row takes most of a second on a long table.
        count = model.rowCount()
        shown = ((1 << count) - 1).to_bytes((count + 7) // 8, "little")
        rows = list(range(count))
        return model, rows, columns, _SelectedCells(
            views, rows, columns, [bytearray(shown) for _ in views]
        )
    rows = [header.logicalIndex(visual) for visual in range(header.count())]
    # One bit per model row for each view, set where the view shows the row.
    shown_rows = [bytearray((model.rowCount() + 7) // 8) for _ in views]
    for row in rows:
        for view, shown in zip(views, shown_rows):
            if not view.isRowHidden(row):
                shown[row >> 3] |= 1 << (row & 7)
    rows = [row for row in rows if any(shown[row >> 3] >> (row & 7) & 1 for shown in shown_rows)]
    return model, rows, columns, _SelectedCells(views, rows, columns, shown_rows)


def selected_cell_count(views: Sequence[QTableView]) -> int:
    """Count visible selected model cells without double-counting frozen views."""
    return len(_visible_selection(views)[3])


def selected_cells_tsv(views: Sequence[QTableView]) -> str:
    """Serialize the visible selection bounding rectangle, leaving holes blank.

    Embedded tabs/newlines are quoted as TSV. Hidden cells and unselected values
    are never read; invalid cross-model view groups fail with ValueError.
    One cell on its own is copied as it reads: a path with quotes in it is not
    quoted again, unless a tab or a line break would split it.
    """
    model, rows, columns, selected = _visible_selection(views)
    if not selected:
        return ""
    selected_rows = selected.rows
    selected_columns = selected.columns
    row_positions = [position for position, row in enumerate(rows) if row in selected_rows]
    column_positions = [position for position, column in enumerate(columns) if column in selected_columns]
    rows = rows[min(row_positions):max(row_positions) + 1]
    columns = columns[min(column_positions):max(column_positions) + 1]
    if len(selected) == 1:
        value = model.data(model.index(rows[0], columns[0]), Qt.DisplayRole)
        text = "" if value is None else str(value)
        if not any(mark in text for mark in "\t\r\n"):
            return text
    output = io.StringIO(newline="")
    # CRLF makes csv quote both kinds of embedded line break. Join the encoded
    # records ourselves so the clipboard still has predictable LF row endings.
    writer = csv.writer(output, delimiter="\t", lineterminator="\r\n")
    encoded_rows = []
    for row in rows:
        values = []
        for column in columns:
            value = model.data(model.index(row, column), Qt.DisplayRole) if (row, column) in selected else ""
            values.append("" if value is None else str(value))
        writer.writerow(values)
        encoded_rows.append(output.getvalue()[:-2])
        output.seek(0)
        output.truncate(0)
    return "\n".join(encoded_rows)


def copy_selected_cells(views: Sequence[QTableView]) -> bool:
    """Write selected cells to the application clipboard.

    Nothing is written while the selection is empty or larger than
    MAX_COPY_CELLS; an oversized selection gets a warning instead.
    """
    count = selected_cell_count(views)
    if not count:
        return False
    if count > MAX_COPY_CELLS:
        QMessageBox.warning(
            views[0].window(),
            translate_ui_text("选择范围过大"),
            translate_ui_text("选中的单元格过多，请缩小选择范围后再复制。"),
        )
        return False
    QApplication.clipboard().setText(selected_cells_tsv(views))
    return True


def install_table_copy_shortcut(view: QTableView, views: Sequence[QTableView]) -> QShortcut:
    """Install the platform Copy shortcut, active only while this table has focus."""
    shortcut = QShortcut(QKeySequence.StandardKey.Copy, view)
    shortcut.setContext(Qt.WidgetWithChildrenShortcut)
    shortcut.activated.connect(lambda: copy_selected_cells(views))
    return shortcut


def prepare_cell_context_selection(view: QTableView, index: QModelIndex) -> None:
    """Preserve a selected context cell; otherwise replace selection with that cell."""
    if not index.isValid():
        return
    selection = view.selectionModel()
    flags = QItemSelectionModel.NoUpdate if selection.isSelected(index) else QItemSelectionModel.ClearAndSelect
    selection.setCurrentIndex(index, flags)


def create_copy_menu(
    views: Sequence[QTableView],
    parent: QTableView,
    *,
    language: LanguageController | None = None,
) -> QMenu:
    """Build a copy-only menu without resolving any row or QC identity."""
    menu = QMenu(parent)
    action = menu.addAction("复制")
    action.setEnabled(bool(selected_cell_count(views)))
    action.triggered.connect(lambda: copy_selected_cells(views))
    (language or get_or_create_language_controller()).register_root(menu)
    return menu
