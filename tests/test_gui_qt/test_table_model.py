from __future__ import annotations

from dataclasses import replace
from typing import NamedTuple

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from PySide6.QtCore import QModelIndex, Qt

from core.table_view_service import TableViewService
from gui_qt.table_model import QtTableModel, display_value
from models.table_view_state import RowWindow, SortRule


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
        pd.DataFrame({"id": ["STUDYAB0001_01_rest01"] * 3, "a_long_header_name": [1, 2, 3]})
    )
    view.setModel(model)

    id_width = content_column_width(view, 0)
    header_width = content_column_width(view, 1)
    assert id_width > view.fontMetrics().horizontalAdvance("STUDYAB0001_01_rest01")
    assert header_width > view.fontMetrics().horizontalAdvance("a_long_header_name")
    assert content_column_width(view, 0, maximum=80) == 80
    # Numbers line up on the right, header included.
    assert model.headerData(1, Qt.Horizontal, Qt.TextAlignmentRole) & Qt.AlignRight


def test_content_width_reads_a_result_column_in_one_call(qtbot, monkeypatch) -> None:
    from PySide6.QtWidgets import QTableView

    from gui_qt.table_model import (
        FIT_MAX_WIDTH,
        FIT_MIN_WIDTH,
        FIT_PADDING,
        FIT_SAMPLE_ROWS,
        content_column_width,
    )

    setup = _result_model(_mixed_frame(600))
    model = setup.model
    view = QTableView()
    qtbot.addWidget(view)
    view.setModel(model)
    cell_reads = []
    real_data = model.data

    def counting_data(index, role=Qt.DisplayRole):
        cell_reads.append(index)
        return real_data(index, role)

    monkeypatch.setattr(model, "data", counting_data)

    def cell_by_cell(section: int, maximum: int = FIT_MAX_WIDTH) -> int:
        """The width as measured before the model offered a whole column at once: one call per cell."""

        header = view.horizontalHeader().fontMetrics()
        header_text = str(model.headerData(section, Qt.Horizontal, Qt.DisplayRole) or "")
        widest = int(header.horizontalAdvance(header_text) * 1.08) + 18
        metrics = view.fontMetrics()
        for row in range(min(FIT_SAMPLE_ROWS, model.rowCount())):
            text = real_data(model.index(row, section), Qt.DisplayRole)
            if text:
                widest = max(widest, metrics.horizontalAdvance(str(text)))
                if widest >= maximum:
                    break
        return max(FIT_MIN_WIDTH, min(maximum, widest + FIT_PADDING))

    sections = range(model.columnCount())
    widths = [content_column_width(view, section) for section in sections]

    assert cell_reads == []  # no Python call back into the model for every cell
    assert widths == [cell_by_cell(section) for section in sections]
    # The same numbers when the maximum cuts the measurement short.
    assert content_column_width(view, 6, maximum=100) == cell_by_cell(6, maximum=100) == 100


def _mixed_frame(rows: int) -> pd.DataFrame:
    """Every stored kind a result column can carry, with a missing value in most."""

    gaps = [index % 5 == 0 for index in range(rows)]
    stamps = pd.Timestamp("2020-01-02 03:04:05") + pd.to_timedelta(range(rows), unit="h")
    return pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:03d}" for index in range(rows)],
            "score": [np.nan if gap else index / 4 for index, gap in enumerate(gaps)],
            "count": np.arange(rows, dtype="int64"),
            "flag": [index % 2 == 0 for index in range(rows)],
            "status": [None if gap else f"s{index}" for index, gap in enumerate(gaps)],
            "nullable": [pd.NA if gap else 1.0 for index, gap in enumerate(gaps)],
            "seen": stamps.where([not gap for gap in gaps]),
            "seen_tz": stamps.tz_localize("Asia/Shanghai"),
            "grade": pd.Categorical(
                [None if gap else ("a" if index % 2 else "b") for index, gap in enumerate(gaps)]
            ),
        }
    )


def _small_blocks(monkeypatch) -> None:
    """Blocks of 10 rows, at most 3 kept: a 55-row table is six blocks."""

    from gui_qt import table_model as module

    monkeypatch.setattr(module, "RESULT_BLOCK_ROWS", 10)
    monkeypatch.setattr(module, "RESULT_BLOCK_LIMIT", 3)


class _ResultSetup(NamedTuple):
    model: QtTableModel
    served: pd.DataFrame  # the same rows, as the service hands them out
    calls: list  # the offset of every window the model asked the service for
    service: TableViewService


def _result_model(frame: pd.DataFrame) -> _ResultSetup:
    """A result-mode model over every row of ``frame``, fed by a counting service."""

    service = TableViewService(frame)
    result = service.apply_state(service.default_state(page_size=5))
    calls = []
    real_window = service.get_window

    def counting(*args, **kwargs):
        calls.append(args[1] if len(args) > 1 else kwargs.get("offset"))
        return real_window(*args, **kwargs)

    service.get_window = counting
    served = service.get_window(result, 0, len(frame)).dataframe
    model = QtTableModel(service.get_window(result, 0, 1))
    model.set_result(service, result, tuple(str(column) for column in frame.columns))
    calls.clear()
    return _ResultSetup(model, served, calls, service)


def _same_cell(actual, expected) -> bool:
    if actual is expected:
        return True
    try:
        if pd.isna(actual) or pd.isna(expected):
            return bool(pd.isna(actual) and pd.isna(expected))
    except (TypeError, ValueError):
        pass
    return type(actual) is type(expected) and actual == expected


def test_result_shows_the_text_of_the_service_value_for_every_stored_kind(qtbot):
    rows = 600  # two full blocks and a short one; 255, 256 and 257 straddle a block edge
    setup = _result_model(_mixed_frame(rows))
    model, served = setup.model, setup.served

    for row in range(rows):
        for column in range(len(served.columns)):
            assert model.data(model.index(row, column)) == display_value(served.iat[row, column])

    assert model.data(model.index(1, 6)) == "2020-01-02 04:04:05"
    assert model.data(model.index(256, 6)) == "2020-01-12 19:04:05"
    assert model.data(model.index(257, 7)) == "2020-01-12 20:04:05+08:00"
    assert model.data(model.index(255, 7)) == "2020-01-12 18:04:05+08:00"
    # Missing is blank whatever its stored kind: NaN, None, pd.NA and NaT.
    assert [model.data(model.index(0, column)) for column in (1, 4, 5, 6)] == ["", "", "", ""]
    assert model.data(model.index(255, 8)) == ""  # the categorical gap


def test_result_user_role_returns_the_service_value_with_its_type(qtbot):
    rows = 600
    setup = _result_model(_mixed_frame(rows))
    model, served = setup.model, setup.served

    for row in (0, 1, 254, 255, 256, 257, rows - 1):
        for column in range(len(served.columns)):
            actual = model.data(model.index(row, column), Qt.UserRole)
            assert _same_cell(actual, served.iat[row, column])
    assert type(model.data(model.index(1, 2), Qt.UserRole)) is type(served.iat[1, 2])
    seen = model.data(model.index(1, 6), Qt.UserRole)
    assert isinstance(seen, pd.Timestamp) and not isinstance(seen, np.datetime64)
    assert seen == pd.Timestamp("2020-01-02 04:04:05")


def test_result_formats_a_cell_once_and_reads_a_block_once(qtbot, monkeypatch):
    from gui_qt import table_model as module

    _small_blocks(monkeypatch)
    setup = _result_model(_mixed_frame(45))
    formatted = []
    real_display = module.display_value

    def counting_display(value):
        formatted.append(value)
        return real_display(value)

    monkeypatch.setattr(module, "display_value", counting_display)

    cell = setup.model.index(3, 1)  # score of row 3
    for _ in range(100):
        assert setup.model.data(cell) == "0.75"
    assert formatted.count(setup.served.iat[3, 1]) == 1
    # The rest of that column in the block was not formatted over and over either.
    assert len(formatted) <= module.RESULT_BLOCK_ROWS

    setup.calls.clear()
    assert setup.model.data(setup.model.index(12, 0)) == "SUB012"
    assert setup.model.data(setup.model.index(12, 5)) == "1.0"
    assert setup.calls == [10]


class _CountingFrame(pd.DataFrame):
    """A result block's frame that counts how often the model reads its ``dtypes``."""

    dtypes_reads = 0

    @property
    def dtypes(self):
        type(self).dtypes_reads += 1
        return super().dtypes


def test_result_takes_the_dtypes_of_a_block_once(qtbot):
    # ``DataFrame.dtypes`` is built again over every column on each read. To
    # line a 301-column table up, the first block read it twice for each column
    # (602 reads) before it showed a row.
    columns = 301
    frame = pd.DataFrame(
        {
            f"flag_{position:03d}" if position % 2 else f"number_{position:03d}": (
                [position % 2 == 0, True, False, True]
                if position % 2
                else [position, position + 1, position + 2, position + 3]
            )
            for position in range(columns)
        }
    )
    service = TableViewService(frame)
    result = service.apply_state(service.default_state(page_size=5))
    names = tuple(str(column) for column in frame.columns)
    real_window = service.get_window

    def counting(*args, **kwargs):
        window = real_window(*args, **kwargs)
        return replace(window, dataframe=_CountingFrame(window.dataframe))

    service.get_window = counting
    model = QtTableModel(real_window(result, 0, 1))
    model.set_result(service, result, names)
    _CountingFrame.dtypes_reads = 0

    number, flag = 0, 1
    assert model.headerData(number, Qt.Horizontal, Qt.TextAlignmentRole) & Qt.AlignRight
    assert model.headerData(flag, Qt.Horizontal, Qt.TextAlignmentRole) & Qt.AlignLeft
    assert model._numeric == {position: position % 2 == 0 for position in range(columns)}
    assert _CountingFrame.dtypes_reads == 1


def test_result_keeps_only_the_last_blocks_and_drops_them_all_on_set_result(qtbot, monkeypatch):
    from gui_qt import table_model as module

    _small_blocks(monkeypatch)
    rows = 55  # six blocks
    setup = _result_model(_mixed_frame(rows))
    model, calls = setup.model, setup.calls
    for start in range(0, rows, module.RESULT_BLOCK_ROWS):
        model.data(model.index(start, 0))
    assert 0 < len(model._blocks) <= module.RESULT_BLOCK_LIMIT

    calls.clear()
    assert model.data(model.index(0, 0)) == "SUB000"  # block 0 was evicted and read again
    assert calls == [0]

    descending = setup.service.apply_state(
        setup.service.default_state().with_sort_rules((SortRule("count", False),))
    )
    model.set_result(setup.service, descending, ("easyqcid",))
    assert not model._blocks
    calls.clear()
    assert model.data(model.index(0, 0)) == "SUB054"  # nothing of the old result survives
    assert calls == [0]


def test_display_texts_returns_the_first_rows_of_one_column(qtbot, monkeypatch):
    _small_blocks(monkeypatch)
    rows = 45
    setup = _result_model(_mixed_frame(rows))
    model, served, calls = setup.model, setup.served, setup.calls

    texts = model.display_texts(1, 25)  # rows 0-24: three blocks
    assert texts == [display_value(served.iat[row, 1]) for row in range(25)]
    assert texts == [model.data(model.index(row, 1)) for row in range(25)]
    assert calls == [0, 10, 20]  # one window per block, nothing per cell
    assert len(model.display_texts(1, rows * 2)) == rows  # never more rows than the model has
    assert model.display_texts(1, 0) == []
    again = model.display_texts(1, 25)
    assert again == texts and again is not texts  # a fresh list every call
    for column in (len(served.columns), -1):
        with pytest.raises(IndexError):
            model.display_texts(column, 5)

    # The same contract over one materialized window.
    window = RowWindow(pd.DataFrame({"a": [1.5, None], "b": ["x", "y"]}), (0, 1), 0, 2, 2)
    window_model = QtTableModel(window)
    assert window_model.display_texts(1, 5) == ["x", "y"]
    assert window_model.display_texts(0, 2) == ["1.5", ""]
    assert window_model.display_texts(0, 0) == []
    with pytest.raises(IndexError):
        window_model.display_texts(2, 3)
    with pytest.raises(IndexError):
        window_model.display_texts(-1, 3)


# The item roles of Qt 6: data() answers the first three and comes back with None
# for every other one.
_ANSWERED_ROLES = (Qt.DisplayRole, Qt.TextAlignmentRole, Qt.UserRole)
_UNANSWERED_ROLES = (
    Qt.DecorationRole, Qt.EditRole, Qt.ToolTipRole, Qt.StatusTipRole, Qt.WhatsThisRole,
    Qt.FontRole, Qt.BackgroundRole, Qt.ForegroundRole, Qt.CheckStateRole,
    Qt.AccessibleTextRole, Qt.AccessibleDescriptionRole, Qt.SizeHintRole,
    Qt.InitialSortOrderRole,
)


def _same_answer(actual, expected) -> bool:
    """Same value and same type: the enum objects go back to Qt as before."""

    return actual is expected or (type(actual) is type(expected) and actual == expected)


def test_result_data_answers_each_item_role_as_before(qtbot):
    setup = _result_model(_mixed_frame(45))
    model, served = setup.model, setup.served

    for row, column in ((0, 0), (3, 1), (30, 6), (44, 8)):  # text, float, datetime, category
        index = model.index(row, column)
        assert model.data(index, Qt.DisplayRole) == display_value(served.iat[row, column])
        assert _same_cell(model.data(index, Qt.UserRole), served.iat[row, column])
        expected = (Qt.AlignRight if column == 1 else Qt.AlignLeft) | Qt.AlignVCenter
        assert _same_answer(model.data(index, Qt.TextAlignmentRole), expected)
        for role in _UNANSWERED_ROLES:
            assert model.data(index, role) is None
        for role in _ANSWERED_ROLES + _UNANSWERED_ROLES:
            assert model.data(QModelIndex(), role) is None

    # Qt calls in with the plain role number, not with the enum member.
    index = model.index(3, 1)
    assert model.data(index, 0) == display_value(served.iat[3, 1])
    assert _same_answer(model.data(index, 7), Qt.AlignRight | Qt.AlignVCenter)
    assert _same_cell(model.data(index, 256), served.iat[3, 1])
    for number in (1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 257):
        assert model.data(index, number) is None


def test_result_flags_are_enabled_selectable_and_never_editable(qtbot):
    setup = _result_model(_mixed_frame(45))
    model = setup.model

    for row, column in ((0, 0), (30, 6), (44, 8)):
        flags = model.flags(model.index(row, column))
        assert _same_answer(flags, Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        assert not flags & Qt.ItemIsEditable
    for index in (QModelIndex(), model.index(45, 0), model.index(0, 99)):
        assert _same_answer(model.flags(index), Qt.NoItemFlags)

    # The same over one materialized window.
    window_model = QtTableModel(RowWindow(pd.DataFrame({"a": [1]}), (0,), 0, 1, 1))
    assert _same_answer(window_model.flags(window_model.index(0, 0)), Qt.ItemIsEnabled | Qt.ItemIsSelectable)
    assert _same_answer(window_model.flags(QModelIndex()), Qt.NoItemFlags)


def test_result_header_answers_each_role_as_before(qtbot):
    setup = _result_model(_mixed_frame(3))
    model, served = setup.model, setup.served

    for section, name in enumerate(served.columns):
        assert model.headerData(section, Qt.Horizontal, Qt.DisplayRole) == name
        expected = (Qt.AlignRight if section in (1, 2) else Qt.AlignLeft) | Qt.AlignVCenter  # score, count
        assert _same_answer(model.headerData(section, Qt.Horizontal, Qt.TextAlignmentRole), expected)
        for role in _UNANSWERED_ROLES:
            assert model.headerData(section, Qt.Horizontal, role) is None  # no sort rule yet
        if section < len(served):  # the row headers: three rows, numbered from offset 0
            assert model.headerData(section, Qt.Vertical, Qt.DisplayRole) == str(section + 1)
            for role in _ANSWERED_ROLES[1:] + _UNANSWERED_ROLES:
                assert model.headerData(section, Qt.Vertical, role) is None
    for section in (len(served.columns), -1):
        assert model.headerData(section, Qt.Horizontal, Qt.DisplayRole) is None
        assert model.headerData(section, Qt.Vertical, Qt.DisplayRole) is None
    assert model.headerData(3, Qt.Vertical, Qt.DisplayRole) is None  # three rows

    model.set_sort_rules((SortRule("score", True), SortRule("status", False)))
    assert model.headerData(1, Qt.Horizontal, Qt.ToolTipRole) == "排序优先级 1 · 升序"
    assert model.headerData(4, Qt.Horizontal, Qt.ToolTipRole) == "排序优先级 2 · 降序"
    assert model.headerData(0, Qt.Horizontal, Qt.ToolTipRole) is None
    for role in _UNANSWERED_ROLES:
        if role is not Qt.ToolTipRole:  # the tooltip names the sort priority of its column
            assert model.headerData(1, Qt.Horizontal, role) is None
