from __future__ import annotations

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from gui_qt.i18n import LanguageController
from gui_qt.module_score_table import (
    move_score_row,
    score_options_text,
    sync_score_table_height,
    update_score_move_actions,
)
from models.qcmodule import Score

# Inputs whose expansion would take minutes and gigabytes of memory. The
# product code must refuse them before Score.parse_num expands anything; the
# guard turns a regression into a failed test instead of a hanging one.
_MISTYPED_COUNTS = frozenset({"10000000", "999999999", "44444444"})


@pytest.fixture(autouse=True)
def never_expand_a_mistyped_count(monkeypatch):
    parse_num = Score.parse_num

    def guarded(raw: str):
        if raw.strip() in _MISTYPED_COUNTS:
            raise AssertionError(f"Score.parse_num was asked to expand {raw}")
        return parse_num(raw)

    monkeypatch.setattr(Score, "parse_num", staticmethod(guarded))


def _score_table(qtbot, rows: tuple[tuple[str, str], ...]) -> QTableWidget:
    table = QTableWidget(len(rows), 2)
    qtbot.addWidget(table)
    for row, values in enumerate(rows):
        for column, value in enumerate(values):
            table.setItem(row, column, QTableWidgetItem(value))
    table.show()
    return table


def test_score_table_height_uses_header_rows_and_frame_and_tracks_row_count(
    qtbot,
) -> None:
    table = _score_table(qtbot, (("Quality", "Poor,Fair,Good"),))

    one_row_height = sync_score_table_height(table)
    expected = (
        table.horizontalHeader().height()
        + sum(table.rowHeight(row) for row in range(table.rowCount()))
        + table.frameWidth() * 2
    )
    assert one_row_height == expected
    assert table.minimumHeight() == one_row_height
    assert table.maximumHeight() == one_row_height
    assert table.verticalScrollBarPolicy() == Qt.ScrollBarAlwaysOff

    table.insertRow(1)
    table.setItem(1, 0, QTableWidgetItem("Artifact"))
    table.setItem(1, 1, QTableWidgetItem("None,Mild,Severe"))
    two_row_height = sync_score_table_height(table)
    assert two_row_height > one_row_height

    table.removeRow(1)
    assert sync_score_table_height(table) == one_row_height


def test_move_score_row_transfers_complete_items_metadata_and_selection(qtbot) -> None:
    table = _score_table(
        qtbot,
        (
            ("First", "1,2"),
            ("Second", "3,4"),
            ("Third", "5,6"),
        ),
    )
    source_items = [table.item(1, column) for column in range(2)]
    displaced_items = [table.item(0, column) for column in range(2)]
    for column, item in enumerate(source_items):
        item.setToolTip(f"source tooltip {column}")
        item.setData(Qt.UserRole, {"source": column})
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
    table.selectRow(1)
    table.setCurrentCell(1, 1)

    assert move_score_row(table, -1) is True

    assert [table.item(0, column) for column in range(2)] == source_items
    assert [table.item(1, column) for column in range(2)] == displaced_items
    for column, item in enumerate(source_items):
        assert item.toolTip() == f"source tooltip {column}"
        assert item.data(Qt.UserRole) == {"source": column}
        assert not bool(item.flags() & Qt.ItemIsEditable)
    assert table.currentRow() == 0
    assert table.currentColumn() == 1
    assert {index.row() for index in table.selectedIndexes()} == {0}
    assert table.height() == sync_score_table_height(table)


def test_move_score_row_boundaries_and_invalid_calls_do_not_mutate(qtbot) -> None:
    table = _score_table(qtbot, (("First", "1"), ("Second", "2")))
    original_items = [
        [table.item(row, column) for column in range(2)]
        for row in range(table.rowCount())
    ]

    table.setCurrentCell(0, 0)
    assert move_score_row(table, -1) is False
    table.setCurrentCell(1, 0)
    assert move_score_row(table, 1) is False
    table.setCurrentItem(None)
    assert move_score_row(table, -1) is False

    for delta in (0, 2, True, "-1"):
        with pytest.raises(ValueError, match="delta"):
            move_score_row(table, delta)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="QTableWidget"):
        move_score_row(QWidget(), -1)  # type: ignore[arg-type]

    assert [
        [table.item(row, column) for column in range(2)]
        for row in range(table.rowCount())
    ] == original_items


def test_update_score_move_actions_tracks_selection_and_bounds(qtbot) -> None:
    table = _score_table(
        qtbot,
        (("First", "1"), ("Second", "2"), ("Third", "3")),
    )
    up = QPushButton()
    down = QPushButton()
    qtbot.addWidget(up)
    qtbot.addWidget(down)

    table.setCurrentItem(None)
    update_score_move_actions(table, up, down)
    assert not up.isEnabled()
    assert not down.isEnabled()

    table.setCurrentCell(0, 0)
    update_score_move_actions(table, up, down)
    assert not up.isEnabled()
    assert down.isEnabled()

    table.setCurrentCell(1, 1)
    update_score_move_actions(table, up, down)
    assert up.isEnabled()
    assert down.isEnabled()

    table.setCurrentCell(2, 0)
    update_score_move_actions(table, up, down)
    assert up.isEnabled()
    assert not down.isEnabled()

    table.setRowCount(1)
    table.setCurrentCell(0, 0)
    update_score_move_actions(table, up, down)
    assert not up.isEnabled()
    assert not down.isEnabled()


# The manual promises three spellings for the options of a rating item: a
# range (0-4), a count (4 means 1 to 4), and options separated by commas.
_EXPANDED = [
    ("0-4", "0,1,2,3,4"),
    ("4", "1,2,3,4"),
    ("1-5", "1,2,3,4,5"),
    ("差,一般,好", "差,一般,好"),
    ("Reject,Accept", "Reject,Accept"),
    (" 0 - 4 ", "0,1,2,3,4"),
    (" Poor , Fair ", "Poor,Fair"),
    # One option that is neither a range nor a count stays one option.
    ("Done", "Done"),
    ("abc", "abc"),
    (" Done ", "Done"),
    # No options: unchanged.
    ("", ""),
    ("   ", ""),
    # A range or a count of exactly the limit passes (D23: at most 1000).
    ("1000", ",".join(str(number) for number in range(1, 1001))),
    ("0-999", ",".join(str(number) for number in range(0, 1000))),
    ("1-1000", ",".join(str(number) for number in range(1, 1001))),
]


@pytest.mark.parametrize(("text", "expected"), _EXPANDED)
def test_score_options_text_expands_the_manual_spellings(text, expected) -> None:
    assert score_options_text(1, text) == expected


_MALFORMED = [
    ("5-1", "范围的结束不能小于起始"),
    ("5 - 1", "范围的结束不能小于起始"),
    ("0", "数量必须是正整数"),
    ("-3", "数量必须是正整数"),
    ("a,,b", "用英文逗号分隔的选项"),
    ("a,a", "用英文逗号分隔的选项"),
    ("a,", "用英文逗号分隔的选项"),
    (",a", "用英文逗号分隔的选项"),
    ("a, ,b", "用英文逗号分隔的选项"),
    # More options than the limit: a mistyped count is not expanded.
    ("1001", "范围或数量最多 1000 个选项"),
    ("0-1000", "范围或数量最多 1000 个选项"),
    ("1-1001", "范围或数量最多 1000 个选项"),
    ("10000000", "范围或数量最多 1000 个选项"),
    ("999999999", "范围或数量最多 1000 个选项"),
    ("44444444", "范围或数量最多 1000 个选项"),
]


@pytest.mark.parametrize(("text", "reason"), _MALFORMED)
def test_score_options_text_rejects_malformed_spellings(text, reason) -> None:
    with pytest.raises(ValueError) as excinfo:
        score_options_text(2, text)

    message = str(excinfo.value)
    assert "第 2 行" in message
    assert f"“{text}”" in message
    assert reason in message


def test_score_options_text_names_the_row_and_the_text_as_written() -> None:
    with pytest.raises(ValueError) as excinfo:
        score_options_text(3, "5-1")

    assert str(excinfo.value) == (
        "第 3 行评分项的分值“5-1”无效：范围的结束不能小于起始，例如 0-4"
    )


def test_score_options_text_names_the_limit_in_the_message() -> None:
    with pytest.raises(ValueError) as excinfo:
        score_options_text(3, "999999999")

    assert str(excinfo.value) == (
        "第 3 行评分项的分值“999999999”无效：范围或数量最多 1000 个选项"
    )


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        (
            "5-1",
            "The end of a range cannot be smaller than its start, "
            "for example 0-4",
        ),
        (
            "0",
            "The count must be a positive whole number, for example 4 means 1 to 4",
        ),
        (
            "a,,b",
            "Options separated by commas cannot be empty or repeated, "
            "and cannot contain a line break",
        ),
        ("999999999", "A range or count gives at most 1000 options"),
    ],
)
def test_score_options_text_error_reads_as_english(qapp, tmp_path, text, reason) -> None:
    english = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language="en",
    )
    # The per-test isolation fixture removes the controller afterwards.
    english.install_application(qapp)

    with pytest.raises(ValueError) as excinfo:
        score_options_text(2, text)

    assert str(excinfo.value) == (
        f'Rating item 2: the options "{text}" are not valid. {reason}'
    )
