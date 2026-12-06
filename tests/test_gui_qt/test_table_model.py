from __future__ import annotations

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from PySide6.QtCore import Qt

from core.table_view_service import TableViewService
from gui_qt.table_model import QtTableModel
from models.table_view_state import SortRule


def _window():
    frame = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003"],
            "score": [1.5, None, 3.0],
            "status": ["pending", "rated", "pending"],
        }
    )
    service = TableViewService(frame)
    result = service.apply_state(service.default_state(page_size=2))
    return frame, service.get_window(result, offset=1)


def test_qt_table_model_exposes_window_roles_and_stable_row_reference(qtbot):
    source, window = _window()
    original = source.copy(deep=True)

    model = QtTableModel(window)

    assert model.rowCount() == 2
    assert model.columnCount() == 3
    assert model.headerData(0, Qt.Horizontal, Qt.DisplayRole) == "easyqcid"
    assert model.headerData(0, Qt.Vertical, Qt.DisplayRole) == "2"
    assert model.data(model.index(0, 0), Qt.DisplayRole) == "SUB002"
    assert model.data(model.index(0, 1), Qt.DisplayRole) == ""
    assert not (model.flags(model.index(0, 0)) & Qt.ItemIsEditable)

    reference = model.row_reference(0)
    assert reference.result_position == 1
    assert reference.source_position == 1
    assert reference.easyqcid == "SUB002"
    assert_frame_equal(source, original)


def test_qt_table_model_rejects_inconsistent_window_metadata():
    _, window = _window()
    window.source_positions = (1,)

    with pytest.raises(ValueError, match="source_positions"):
        QtTableModel(window)


def test_qt_table_model_returns_an_isolated_snapshot():
    source, window = _window()
    model = QtTableModel(window)

    snapshot = model.snapshot()
    snapshot.iloc[0, 0] = "CHANGED"

    assert model.data(model.index(0, 0), Qt.DisplayRole) == "SUB002"
    assert source.iloc[1, 0] == "SUB002"


def test_result_mode_reads_rows_in_blocks_while_scrolling(qtbot, monkeypatch):
    from gui_qt import table_model as module

    monkeypatch.setattr(module, "RESULT_BLOCK_ROWS", 10)
    monkeypatch.setattr(module, "RESULT_BLOCK_LIMIT", 3)
    rows = 95
    frame = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:03d}" for index in range(rows)],
            "score": [float(index) for index in range(rows)],
            "flag": [index % 2 == 0 for index in range(rows)],
        }
    )
    service = TableViewService(frame)
    result = service.apply_state(service.default_state(page_size=5))
    calls = []
    real = service.get_window

    def counting(*args, **kwargs):
        calls.append(args[1] if len(args) > 1 else kwargs.get("offset"))
        return real(*args, **kwargs)

    monkeypatch.setattr(service, "get_window", counting)
    model = QtTableModel(service.get_window(result, 0, 1))
    calls.clear()
    model.set_result(service, result, ("score", "easyqcid"))

    assert model.is_result
    assert model.rowCount() == rows  # not the old page size
    assert model.column_names() == ("score", "easyqcid")
    assert model.data(model.index(94, 1)) == "SUB094"
    assert model.headerData(94, Qt.Vertical) == "95"
    assert model.data(model.index(3, 0), Qt.TextAlignmentRole) & Qt.AlignRight
    reference = model.row_reference(57)
    assert (reference.result_position, reference.source_position, reference.easyqcid) == (
        57, 57, "SUB057",
    )
    for row in range(0, rows, 10):
        model.data(model.index(row, 0))
    # Only a few blocks are kept, so memory stays bounded on large tables.
    assert len(model._blocks) == 3
    assert len(model.snapshot()) == rows

    filtered = service.apply_state(
        service.default_state().with_sort_rules((SortRule("score", False),))
    )
    model.set_result(service, filtered, ("easyqcid",))
    assert model.data(model.index(0, 0)) == "SUB094"
    with pytest.raises(Exception):
        model.set_result(service, filtered, ("missing",))


def test_dataframe_model_translates_only_interface_text(qtbot, tmp_path):
    from PySide6.QtCore import QSettings
    from gui_qt.i18n import LanguageController
    from gui_qt.table_model import DataFrameTableModel

    controller = LanguageController(
        settings=QSettings(str(tmp_path / "l.ini"), QSettings.IniFormat)
    )
    frame = pd.DataFrame({"r": [1, 2], "v": ["错误", None], "e": ["除数不能为零", None]})
    model = DataFrameTableModel(frame, language=controller)
    model.set_frame(frame, headers=("行", "错误", "错误"), translatable_headers=(0, 2), translatable_columns=(2,))
    assert [model.headerData(i, Qt.Horizontal) for i in range(3)] == ["行", "错误", "错误"]

    controller.set_language("en")
    # Column 1 is a user column that happens to be called 错误: left alone.
    assert [model.headerData(i, Qt.Horizontal) for i in range(3)] == ["Row", "错误", "Error"]
    assert model.data(model.index(0, 1)) == "错误"
    assert model.data(model.index(0, 2)) != "除数不能为零"
    assert model.data(model.index(1, 2)) == ""
    assert model.headerData(1, Qt.Vertical) == "2"


def test_content_width_measures_header_and_first_rows(qtbot) -> None:
    from PySide6.QtWidgets import QTableView

    from gui_qt.table_model import DataFrameTableModel, content_column_width

    view = QTableView()
    qtbot.addWidget(view)
    model = DataFrameTableModel(
        pd.DataFrame({"id": ["CCNPPEK0001_01_rest01"] * 3, "a_long_header_name": [1, 2, 3]})
    )
    view.setModel(model)

    id_width = content_column_width(view, 0)
    header_width = content_column_width(view, 1)
    assert id_width > view.fontMetrics().horizontalAdvance("CCNPPEK0001_01_rest01")
    assert header_width > view.fontMetrics().horizontalAdvance("a_long_header_name")
    assert content_column_width(view, 0, maximum=80) == 80
    # Numbers line up on the right, header included.
    assert model.headerData(1, Qt.Horizontal, Qt.TextAlignmentRole) & Qt.AlignRight
