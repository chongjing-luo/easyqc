"""RI-13a selected-cell serialization: visible order and no unselected data."""

import contextlib
import csv
import io

import pytest
from PySide6.QtCore import (
    QAbstractTableModel,
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QSettings,
    Qt,
)
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QMessageBox,
    QTableView,
)

from gui_qt import table_clipboard
from gui_qt.i18n import LanguageController
from gui_qt.table_clipboard import (
    copy_selected_cells,
    create_copy_menu,
    prepare_cell_context_selection,
    selected_cell_count,
    selected_cells_tsv,
)


def _views(qtbot, rows: int = 3):
    model = QStandardItemModel()
    for row in range(rows):
        model.appendRow([QStandardItem(f"{row}:{column}") for column in range(4)])
    views = (QTableView(), QTableView())
    for view in views:
        qtbot.addWidget(view)
        view.setModel(model)
        view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        view.setSelectionBehavior(QAbstractItemView.SelectItems)
    views[1].setSelectionModel(views[0].selectionModel())
    return model, views


def _select(model, view, *cells):
    for row, column in cells:
        view.selectionModel().select(model.index(row, column), QItemSelectionModel.Select)


def _select_areas(model, view, *areas):
    """Ctrl+drag each ((top, left), (bottom, right)) rectangle into the selection."""

    for (top, left), (bottom, right) in areas:
        view.selectionModel().select(
            QItemSelection(model.index(top, left), model.index(bottom, right)),
            QItemSelectionModel.Select,
        )


def test_copy_visual_order_deduplicates_frozen_columns_and_omits_hidden(qtbot):
    model, (frozen, main) = _views(qtbot)
    for column in (1, 2, 3):
        frozen.hideColumn(column)
    main.hideColumn(2)
    main.horizontalHeader().moveSection(3, 1)
    _select(model, main, (0, 0), (0, 1), (0, 2), (0, 3))
    assert selected_cells_tsv((frozen, main)) == "0:0\t0:3\t0:1"


def test_sparse_selection_keeps_holes_without_leaking_unselected_values(qtbot):
    model, views = _views(qtbot)
    _select(model, views[0], (0, 0), (2, 3))
    assert selected_cells_tsv(views) == "0:0\t\t\t\n\t\t\t\n\t\t\t2:3"
    for view in views:
        view.hideRow(1)
    assert selected_cells_tsv(views) == "0:0\t\t\t\n\t\t\t2:3"


def test_copy_quotes_embedded_tsv_delimiters_and_writes_only_when_selected(qtbot):
    model, views = _views(qtbot)
    model.setData(model.index(0, 0), 'line\nwith\ttab and "quote"')
    _select(model, views[0], (0, 0))
    result = selected_cells_tsv(views)
    assert list(csv.reader(io.StringIO(result), delimiter="\t")) == [
        ['line\nwith\ttab and "quote"']
    ]
    clipboard = QApplication.clipboard()
    previous = clipboard.text()
    try:
        assert copy_selected_cells(views)
        assert clipboard.text() == result
        views[0].clearSelection()
        assert not copy_selected_cells(views)
        assert clipboard.text() == result
    finally:
        clipboard.setText(previous)


def test_context_click_preserves_inside_selection_and_replaces_outside(qtbot):
    model, views = _views(qtbot)
    _select(model, views[0], (0, 0), (0, 1))
    prepare_cell_context_selection(views[0], model.index(0, 0))
    assert len(views[0].selectionModel().selectedIndexes()) == 2
    prepare_cell_context_selection(views[0], model.index(2, 3))
    assert views[0].selectionModel().selectedIndexes() == [model.index(2, 3)]


def test_different_table_models_are_rejected(qtbot):
    _model, views = _views(qtbot)
    other = QTableView()
    qtbot.addWidget(other)
    other.setModel(QStandardItemModel(1, 1, other))
    with pytest.raises(ValueError, match="same model"):
        selected_cells_tsv((views[0], other))


def test_copy_uses_visual_row_order_not_original_source_order(qtbot):
    model, views = _views(qtbot)
    views[0].verticalHeader().moveSection(2, 0)
    _select(model, views[0], (0, 0), (2, 0))
    assert selected_cells_tsv(views) == "2:0\n0:0"


def test_empty_and_hidden_only_selection_are_empty(qtbot):
    assert selected_cells_tsv(()) == ""
    model, views = _views(qtbot)
    assert selected_cells_tsv(views) == ""
    _select(model, views[0], (0, 1))
    for view in views:
        view.hideColumn(1)
    assert selected_cells_tsv(views) == ""


def test_carriage_returns_inside_cells_round_trip_as_one_tsv_cell(qtbot):
    model, views = _views(qtbot)
    model.setData(model.index(0, 0), "first\rsecond")
    _select(model, views[0], (0, 0))
    assert list(csv.reader(io.StringIO(selected_cells_tsv(views), newline=""), delimiter="\t")) == [
        ["first\rsecond"]
    ]


class _CountingTableModel(QAbstractTableModel):
    """A large table that holds no data and counts how often a cell is read."""

    def __init__(self, rows: int, columns: int) -> None:
        super().__init__()
        self._rows = rows
        self._columns = columns
        self.data_calls = 0

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else self._rows

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else self._columns

    def data(self, index, role=Qt.DisplayRole):  # noqa: N802
        self.data_calls += 1
        return None


class _NoIndexExpansionSelectionModel(QItemSelectionModel):
    """Selection model that fails loudly if anything expands the selection per cell."""

    def selectedIndexes(self):  # noqa: N802
        raise AssertionError("selectedIndexes() expands every selected cell")


def _share_guarded_selection_model(model, views) -> None:
    """Give every view one selection model that refuses per-cell expansion."""

    selection_model = _NoIndexExpansionSelectionModel(model, views[0])
    for view in views:
        view.setSelectionModel(selection_model)


def _english_settings(tmp_path) -> QSettings:
    return QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat)


@contextlib.contextmanager
def _restored_clipboard():
    """Hand out the clipboard and put its text back afterwards."""

    clipboard = QApplication.clipboard()
    previous = clipboard.text()
    try:
        yield clipboard
    finally:
        clipboard.setText(previous)


def _capture_warnings(monkeypatch) -> list[tuple]:
    """Record QMessageBox.warning() calls instead of showing them."""

    warnings: list[tuple] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    return warnings


def test_selected_cell_count_deduplicates_frozen_columns_and_omits_hidden(qtbot):
    model, (frozen, main) = _views(qtbot)
    for column in (1, 2, 3):
        frozen.hideColumn(column)
    main.hideColumn(2)
    _select(model, main, (0, 0), (0, 1), (0, 2), (0, 3))
    # (0, 0) shows in both views but counts once; (0, 2) is hidden in both.
    assert selected_cell_count((frozen, main)) == 3


def test_selected_cell_count_skips_hidden_rows(qtbot):
    model, views = _views(qtbot)
    _select(model, views[0], (0, 0), (1, 1), (2, 2))
    for view in views:
        view.hideRow(1)
    assert selected_cell_count(views) == 2


def test_selected_cell_count_keeps_a_cell_that_any_view_shows(qtbot):
    model, views = _views(qtbot)
    _select(model, views[0], (0, 0), (1, 1), (2, 2))
    views[0].hideRow(1)
    assert selected_cell_count(views) == 3


def test_selection_is_read_as_ranges_and_never_expanded(qtbot, tmp_path):
    model, views = _views(qtbot)
    _share_guarded_selection_model(model, views)
    _select(model, views[0], (0, 0), (0, 1), (2, 3))
    language = LanguageController(settings=_english_settings(tmp_path))
    expected = "0:0\t0:1\t\t\n\t\t\t\n\t\t\t2:3"

    with qtbot.captureExceptions() as exceptions, _restored_clipboard() as clipboard:
        assert selected_cell_count(views) == 3
        assert selected_cells_tsv(views) == expected
        assert create_copy_menu(views, views[0], language=language).actions()[0].isEnabled()
        assert copy_selected_cells(views)
        assert clipboard.text() == expected
        # A right-click inside the selection keeps it, again without expanding.
        prepare_cell_context_selection(views[0], model.index(2, 3))
        assert selected_cell_count(views) == 3

    assert exceptions == []


def test_copy_limit_is_one_million_cells_counted_without_expanding_or_reading_them(
    qtbot,
    monkeypatch,
):
    # Just over the limit, with no data behind it: counting may neither expand
    # the selection nor read a cell.
    model = _CountingTableModel(2_001, 500)
    view = QTableView()
    qtbot.addWidget(view)
    view.setModel(model)
    _share_guarded_selection_model(model, (view,))
    view.selectAll()
    warnings = _capture_warnings(monkeypatch)

    with qtbot.captureExceptions() as exceptions, _restored_clipboard() as clipboard:
        before = clipboard.text()
        assert selected_cell_count((view,)) == 1_000_500
        assert not copy_selected_cells((view,))
        assert clipboard.text() == before

    assert exceptions == []
    assert model.data_calls == 0
    assert len(warnings) == 1
    assert table_clipboard.MAX_COPY_CELLS == 1_000_000


def test_copy_over_the_cell_limit_warns_and_leaves_the_clipboard_alone(qtbot, monkeypatch):
    model, views = _views(qtbot)
    _select(model, views[0], (0, 0), (0, 1), (0, 2), (1, 0))
    monkeypatch.setattr(table_clipboard, "MAX_COPY_CELLS", 3)
    warnings = _capture_warnings(monkeypatch)

    with _restored_clipboard() as clipboard:
        before = clipboard.text()
        assert not copy_selected_cells(views)
        assert clipboard.text() == before

    assert warnings == [(
        views[0].window(),
        "选择范围过大",
        "选中的单元格过多，请缩小选择范围后再复制。",
    )]


def test_copy_at_the_cell_limit_still_copies(qtbot, monkeypatch):
    model, views = _views(qtbot)
    _select(model, views[0], (0, 0), (0, 1))
    monkeypatch.setattr(table_clipboard, "MAX_COPY_CELLS", 2)
    warnings = _capture_warnings(monkeypatch)

    with _restored_clipboard() as clipboard:
        assert copy_selected_cells(views)
        assert clipboard.text() == "0:0\t0:1"

    assert warnings == []


def test_copy_limit_warning_is_translated(qtbot, qapp, tmp_path, monkeypatch):
    qapp._easyqc_language_controller = LanguageController(
        settings=_english_settings(tmp_path),
        language="en",
    )
    model, views = _views(qtbot)
    _select(model, views[0], (0, 0), (0, 1))
    monkeypatch.setattr(table_clipboard, "MAX_COPY_CELLS", 1)
    warnings = _capture_warnings(monkeypatch)

    with _restored_clipboard():
        assert not copy_selected_cells(views)

    assert warnings == [(
        views[0].window(),
        "Selection too large",
        "Too many cells are selected; narrow the selection before copying.",
    )]


def test_copy_of_ctrl_areas_keeps_holes_and_unselected_rows_blank(qtbot):
    model, views = _views(qtbot, rows=4)
    _select_areas(model, views[0], ((1, 0), (1, 1)), ((3, 2), (3, 2)))
    assert selected_cells_tsv(views) == "1:0\t1:1\t\n\t\t\n\t\t3:2"


def test_copy_of_areas_with_hidden_rows_and_columns_shows_what_the_views_show(qtbot):
    model, (frozen, main) = _views(qtbot, rows=4)
    frozen.hideColumn(0)
    main.hideColumn(2)
    frozen.hideRow(0)
    _select_areas(model, main, ((0, 0), (2, 3)), ((3, 1), (3, 1)))
    assert selected_cell_count((frozen, main)) == 12
    assert selected_cells_tsv((frozen, main)) == (
        "0:1\t\t0:3\t0:0\n"
        "1:1\t1:2\t1:3\t1:0\n"
        "2:1\t2:2\t2:3\t2:0\n"
        "3:1\t\t\t"
    )


def test_copy_of_views_hiding_different_rows_and_columns_counts_each_cell_once(qtbot):
    model, (frozen, main) = _views(qtbot, rows=4)
    frozen.hideRow(2)
    frozen.hideColumn(1)
    main.hideRow(1)
    main.hideColumn(3)
    _select_areas(model, frozen, ((1, 0), (2, 3)), ((0, 2), (0, 3)), ((3, 0), (3, 3)))
    assert selected_cell_count((frozen, main)) == 12
    assert selected_cells_tsv((frozen, main)) == (
        "\t0:2\t0:3\t\n"
        "1:0\t1:2\t1:3\t\n"
        "2:0\t2:2\t\t2:1\n"
        "3:0\t3:2\t3:3\t3:1"
    )


def test_copy_leaves_out_a_column_whose_selected_cells_no_view_shows(qtbot):
    # (1, 2) is hidden with the row in the frozen view and with the column in
    # the main view: nothing shows it, so the column must not widen the copy.
    model, (frozen, main) = _views(qtbot, rows=4)
    frozen.hideRow(1)
    frozen.hideColumn(3)
    main.hideColumn(2)
    _select_areas(model, frozen, ((1, 2), (1, 3)))
    assert selected_cell_count((frozen, main)) == 1
    assert selected_cells_tsv((frozen, main)) == "1:3"


def test_copy_of_views_with_their_own_selections_counts_each_cell_once(qtbot):
    model, views = _views(qtbot, rows=4)
    views[1].setSelectionModel(QItemSelectionModel(model, views[1]))
    _select_areas(model, views[0], ((1, 1), (2, 2)))
    _select_areas(model, views[1], ((2, 2), (3, 3)))
    assert selected_cell_count(views) == 7
    assert selected_cells_tsv(views) == "1:1\t1:2\t\n2:1\t2:2\t2:3\n\t3:2\t3:3"
