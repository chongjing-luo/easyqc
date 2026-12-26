from __future__ import annotations

from io import StringIO

import pandas as pd
import pytest
from PySide6.QtWidgets import QComboBox, QLineEdit

from core.table_view_service import TableViewService
from gui_qt.filter_panel import FilterPanel
from models.table_view_state import FilterCondition


def _profiles():
    source = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002"],
            "age": [29, 31],
            "passed": [True, False],
            "visit": pd.to_datetime(["2026-01-01", "2026-02-01"]),
        }
    )
    return TableViewService(source).profiles


def test_filter_panel_is_typed_visual_builder_without_json_editor(qtbot):
    panel = FilterPanel(_profiles())
    qtbot.addWidget(panel)
    row = panel.condition_rows[0]

    row.set_column("age")
    assert {">", ">=", "<", "<=", "between"}.issubset(row.operator_codes)
    row.set_operator("between")
    row.set_value(("28", "32"))

    assert row.value_control_kind == "range"
    assert row.condition().value == ("28", "32")
    assert panel.findChildren(QComboBox)
    assert panel.findChildren(QLineEdit)
    assert not hasattr(panel, "json_editor")


def test_filter_panel_round_trips_multiple_draft_conditions(qtbot):
    panel = FilterPanel(_profiles())
    qtbot.addWidget(panel)
    conditions = (
        FilterCondition("passed", "==", True, condition_id="filter-1"),
        FilterCondition("easyqcid", "contains", "002", condition_id="filter-2"),
    )

    panel.set_conditions(conditions)

    assert panel.conditions() == conditions
    assert len(panel.condition_rows) == 2


@pytest.mark.parametrize(
    ("operator", "value", "expected"),
    [("==", True, ["A"]), ("==", False, ["B"]),
     ("in", ("true",), ["A"]), ("not_in", ("false",), ["A"]),
     ("isna", None, ["C"])],
)
def test_filter_panel_applies_nullable_csv_boolean_choices(
    qtbot, operator, value, expected,
):
    source = pd.read_csv(StringIO("easyqcid,flag\nA,True\nB,False\nC,\n"))
    original = source.copy(deep=True)
    service = TableViewService(source)
    panel = FilterPanel(service.profiles)
    qtbot.addWidget(panel)
    row = panel.condition_rows[0]
    row.set_column("flag")
    row.set_operator(operator)
    row.set_value(value)

    state = service.default_state().with_conditions(panel.conditions())
    result = service.apply_state(state)
    actual = service.get_window(result, 0, max(1, result.matched_total)).dataframe

    assert actual["easyqcid"].tolist() == expected
    pd.testing.assert_frame_equal(source, original)


def test_condition_row_can_filter_by_formula(qtbot):
    from gui_qt.filter_condition_row import FORMULA_COLUMN_KEY, describe_filter_condition

    panel = FilterPanel(_profiles())
    qtbot.addWidget(panel)
    row = panel.condition_rows[0]
    combo = row.column_combo
    assert combo.itemData(combo.count() - 1) == FORMULA_COLUMN_KEY
    assert combo.itemText(combo.count() - 1) == "用公式筛选…"
    assert [combo.itemData(i) for i in range(combo.count() - 2)] == [
        "easyqcid",
        "age",
        "passed",
        "visit",
    ]

    row.set_column(FORMULA_COLUMN_KEY)
    assert row.is_formula
    assert row.operator_codes == ("formula",)
    assert row.operator_combo.isHidden()
    assert row.operator_combo.currentText() == "公式为真"
    assert row.value_label.text() == "公式"
    assert row.value_stack.currentWidget() is row.formula_edit
    assert row.is_blank()
    row.formula_edit.setText('  [age] > 30 AND [passed]  ')
    assert not row.is_blank()
    condition = row.condition()
    assert (condition.column, condition.operator, condition.value) == (
        "",
        "formula",
        "[age] > 30 AND [passed]",
    )
    assert describe_filter_condition(condition) == "[age] > 30 AND [passed]"

    # Switching back to a column restores the ordinary editors.
    row.set_column("age")
    assert not row.is_formula
    assert not row.operator_combo.isHidden()
    assert row.value_label.text() == "值"

    panel.set_conditions((condition, FilterCondition("age", ">", 20.0, "filter-2")))
    restored = panel.condition_rows[0]
    assert restored.is_formula
    assert restored.formula_edit.text() == "[age] > 30 AND [passed]"
    assert panel.conditions()[0] == condition
    assert panel.conditions()[1].column == "age"


def test_choices_are_not_cut_off_in_english(qtbot, qapp):
    """The boxes grow with their entries when the language changes."""

    from gui_qt.i18n import get_or_create_language_controller
    from gui_qt.theme import apply_easyqc_theme

    language = get_or_create_language_controller()
    previous = qapp.styleSheet()
    try:
        apply_easyqc_theme(qapp)
        panel = FilterPanel(_profiles())
        qtbot.addWidget(panel)
        panel.resize(760, 300)
        language.register_root(panel)
        panel.show()
        row = panel.condition_rows[0]
        row.set_column("age")
        boxes = (panel.top_join_combo, row.operator_combo)
        # Measured with the Chinese entries first.
        assert all(box.sizeHint().width() > 0 for box in boxes)
        language.set_language("en")
        assert boxes[0].itemText(0) == "Match all groups"
        needed = []
        for box in boxes:
            fresh = QComboBox(panel)
            fresh.addItems([box.itemText(index) for index in range(box.count())])
            fresh.show()
            needed.append(fresh.sizeHint().width())
        # With a wider font (Windows) 760 px is not enough for the row, so
        # widen the panel until every box has the room its entries need.
        for width in (760, 1000, 1300):
            panel.resize(width, 300)
            qtbot.wait(50)
            if all(box.width() >= need for box, need in zip(boxes, needed)):
                break
        assert all(box.width() >= need for box, need in zip(boxes, needed)), [
            (box.width(), need) for box, need in zip(boxes, needed)
        ]
    finally:
        language.set_language("zh_CN")
        qapp.setStyleSheet(previous)
