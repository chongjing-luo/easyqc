"""Hover help that explains an item before it is chosen (user request).

The user: hovering a button or an item must say what it does, with an
example; in 新增列 › 高级公式 the explanation and example must appear while
the mouse rests on a function in the list, not only after choosing it.
"""

from __future__ import annotations

import re

import pandas as pd
import pytest
from PySide6.QtWidgets import QToolTip

from gui_qt.derived_column_dialog import DerivedColumnDialog
from gui_qt.field_help import field_help_text, item_help_text, show_item_help_at
from gui_qt.filter_condition_row import FilterConditionRow
from gui_qt.formula_help import (
    FUNCTION_ARGUMENTS,
    FUNCTION_EXAMPLES,
    example_lines,
    example_result,
    function_help_text,
)
from gui_qt.i18n import MESSAGES, get_or_create_language_controller
from core.table_view_service import TableViewService
from models.formula_function import FORMULA_FUNCTION_NAMES

_CJK = re.compile(r"[㐀-鿿　-〿＀-￯]")


def _dialog(qtbot) -> DerivedColumnDialog:
    source = pd.DataFrame(
        {
            "easyqcid": ["S1", "S2"],
            "filename": ["sub-01_T1w", "sub-02_T1w"],
            "score": [2, 4],
        }
    )
    dialog = DerivedColumnDialog(
        source,
        lambda request, overwrite=False, **kwargs: request.name,
        row_count=2,
        allow_overwrite=True,
        assignment_handler=lambda *args, **kwargs: "rater",
    )
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


@pytest.fixture(autouse=True)
def _chinese():
    language = get_or_create_language_controller()
    before = language.language
    language.set_language("zh_CN")
    yield
    language.set_language(before)


def test_every_builtin_function_has_arguments_and_a_worked_example() -> None:
    assert set(FUNCTION_ARGUMENTS) == set(FORMULA_FUNCTION_NAMES)
    assert set(FUNCTION_EXAMPLES) == set(FORMULA_FUNCTION_NAMES)
    for name in FORMULA_FUNCTION_NAMES:
        value, error = example_result(name)
        assert error == "", name  # the shown result is computed, never a row error
        when, result = example_lines(name, "zh_CN")
        assert result.startswith(FUNCTION_EXAMPLES[name].formula), name
        assert "→" in result, name


def test_worked_examples_show_the_real_result() -> None:
    assert example_lines("LEFT", "zh_CN") == (
        '这一行 [filename] = "sub-01_T1w"',
        'LEFT([filename], 6)  →  "sub-01"',
    )
    assert example_lines("IFERROR", "en")[1] == "IFERROR(VALUE([raw]), 0)  →  0"
    # Banker's rounding is stated in the arguments, and the example is exact.
    assert "2.5 得 2" in FUNCTION_ARGUMENTS["ROUND"]["zh_CN"]
    assert example_lines("STDEV", "zh_CN")[1].endswith("≈ 1.4142")


def test_function_help_lists_signature_use_arguments_and_example() -> None:
    text = function_help_text("TEXTBEFORE", "zh_CN")
    lines = text.split("\n")
    assert lines[0] == "TEXTBEFORE(text, delimiter)"
    assert "提取第一个固定分隔符之前的文本" in lines[1]
    assert lines[2].startswith("参数") and "没有分隔符时该行报错" in lines[2]
    assert lines[3] == '例子：这一行 [filename] = "sub-01_T1w"'
    assert lines[4].strip() == 'TEXTBEFORE([filename], "_")  →  "sub-01"'


@pytest.mark.parametrize("name", sorted(FORMULA_FUNCTION_NAMES))
def test_english_function_help_has_no_chinese(name: str) -> None:
    assert not _CJK.search(function_help_text(name, "en")), name


def test_hovering_a_function_in_the_open_list_explains_it_without_choosing_it(
    qtbot,
) -> None:
    dialog = _dialog(qtbot)
    dialog.mode_tabs.setCurrentWidget(dialog.advanced_page)
    combo = dialog.editor.function_combo
    chosen = combo.currentData()
    combo.showPopup()
    row = combo.findData("SPLITPART")
    shown = show_item_help_at(combo.view(), row)
    assert "SPLITPART(text, delimiter, index)" in shown
    assert "-1 是最后一段" in shown
    assert 'SPLITPART([easyqcid], "_", 2)  →  "ses-02"' in shown
    assert "SPLITPART" in QToolTip.text() and QToolTip.text().startswith("<qt>")
    assert combo.currentData() == chosen  # nothing was chosen by hovering
    combo.hidePopup()
    QToolTip.hideText()


def test_closed_function_list_and_details_panel_explain_the_current_function(
    qtbot,
) -> None:
    dialog = _dialog(qtbot)
    editor = dialog.editor
    editor.function_combo.setCurrentIndex(editor.function_combo.findData("MID"))
    hover = field_help_text(editor.function_combo)
    assert hover.startswith(MESSAGES["help.formula.function"]["zh_CN"])
    assert 'MID([filename], 5, 2) → "01"' in " ".join(hover.split())
    assert editor.function_arguments.text() == FUNCTION_ARGUMENTS["MID"]["zh_CN"]
    assert editor.function_worked.text() == "\n".join(example_lines("MID", "zh_CN"))


def test_formula_box_explains_the_syntax_with_an_example(qtbot) -> None:
    dialog = _dialog(qtbot)
    text = field_help_text(dialog.editor.formula_edit)
    assert "[score]" in text and "&" in text and "<>" in text
    assert 'IF([score] >= 3, "pass", "review")' in text


def test_quick_template_items_and_fields_explain_themselves(qtbot) -> None:
    dialog = _dialog(qtbot)
    panel = dialog.editor.quick_panel
    for row in range(panel.template_combo.count()):
        template = panel.template_combo.itemData(row)
        assert item_help_text(panel.template_combo, row) == (
            MESSAGES[f"help.formula.template.{template}"]["zh_CN"]
        )
    extract = panel.template_combo.findData("extract")
    assert "得 sub-01（TEXTBEFORE）" in item_help_text(panel.template_combo, extract)
    # Numbers, scores included, are compared by size; unrated rows are "no".
    conditional = item_help_text(
        panel.template_combo, panel.template_combo.findData("conditional")
    )
    assert "数值列按大小比较" in conditional and "还没评的条目" in conditional
    for combo in (
        panel.condition_operator_combo,
        panel.cleanup_operation_combo,
        panel.numeric_operator_combo,
        panel.extract_position_combo,
        panel.numeric_right_kind_combo,
    ):
        for row in range(combo.count()):
            assert item_help_text(combo, row), (combo.accessibleName(), row)
    assert "4294967295" in field_help_text(panel.random_seed_edit)


def test_mode_tabs_and_assignment_fields_explain_themselves(qtbot) -> None:
    dialog = _dialog(qtbot)
    for index in range(dialog.mode_tabs.count()):
        assert item_help_text(dialog.mode_tabs, index), dialog.mode_tabs.tabText(index)
    assert "rater1 和 rater10" in field_help_text(dialog.assign_raters_edit)
    assert "IFERROR" in field_help_text(dialog.generate_button)
    for row in range(dialog.preview_filter_combo.count()):
        assert item_help_text(dialog.preview_filter_combo, row)


def test_filter_operators_explain_themselves_with_examples(qtbot) -> None:
    source = pd.DataFrame(
        {"easyqcid": ["A", "B"], "site": ["x", "y"], "age": [20, 30]}
    )
    profiles = TableViewService(source).profiles
    row = FilterConditionRow(profiles, condition_id="c1")
    qtbot.addWidget(row)
    row.column_combo.setCurrentIndex(row.column_combo.findData("site"))
    for index in range(row.operator_combo.count()):
        assert item_help_text(row.operator_combo, index), row.operator_combo.itemText(index)
    contains = row.operator_combo.findData("contains")
    assert "不区分大小写" in item_help_text(row.operator_combo, contains)


def test_new_help_texts_have_english_without_chinese() -> None:
    keys = [
        key
        for key in MESSAGES
        if key.startswith(
            ("help.formula.", "help.derive.", "help.table.", "help.filter.", "help.sort.", "help.columns.")
        )
    ]
    assert len(keys) > 80
    for key in keys:
        assert MESSAGES[key]["zh_CN"], key
        assert not _CJK.search(MESSAGES[key]["en"]), key
