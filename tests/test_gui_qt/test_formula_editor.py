from __future__ import annotations

import secrets

import pandas as pd
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
)

from core.column_types import BOOLEAN, CATEGORY, NUMBER, ColumnType
from core.formula_engine import FormulaEngine
from core.formula_parser import FormulaParser
from gui_qt import formula_templates
from gui_qt.formula_editor import FormulaEditorWidget
from gui_qt.formula_templates import (
    column_reference,
    formula_literal,
    render_cleanup_formula,
    render_concatenate_formula,
    render_conditional_formula,
    render_extract_formula,
    render_fixed_formula,
    render_numeric_columns_formula,
    render_numeric_fixed_formula,
)


def test_template_renderers_escape_user_text_and_share_the_formula_parser() -> None:
    formulas = (
        render_fixed_formula('A "quoted" value'),
        render_concatenate_formula("site", "_", "file]name"),
        render_extract_formula("filename", "_", position="after"),
        render_conditional_formula(
            "site",
            "=",
            "A",
            "pass",
            "review",
        ),
        render_cleanup_formula("label", operation="trim_upper"),
        render_numeric_columns_formula("age", "-", "baseline age"),
        render_numeric_fixed_formula("score", "/", 2),
    )

    assert formula_literal('A "quoted" value') == '"A ""quoted"" value"'
    assert column_reference("file]name") == "[file]]name]"
    assert formulas[1] == '[site] & "_" & [file]]name]'
    assert formulas[5] == "[age] - [baseline age]"
    for formula in formulas:
        assert FormulaParser().parse(formula).root


@pytest.mark.parametrize(
    ("seed", "expected"),
    (
        (0, "RANDOM(0)"),
        (20260806, "RANDOM(20260806)"),
        (4_294_967_295, "RANDOM(4294967295)"),
    ),
)
def test_random_template_renderer_emits_canonical_parser_accepted_formula(
    seed,
    expected,
) -> None:
    formula = formula_templates.render_random_formula(seed)

    assert formula == expected
    assert FormulaParser().parse(formula).root


@pytest.mark.parametrize(
    "seed",
    (True, 1.5, "1", -1, 4_294_967_296),
)
def test_random_template_renderer_rejects_non_uint32_seed(seed) -> None:
    with pytest.raises((TypeError, ValueError), match="种子"):
        formula_templates.render_random_formula(seed)


def test_two_column_templates_evaluate_without_a_second_executor() -> None:
    frame = pd.DataFrame(
        {
            "site": ["A", "B"],
            "filename": ["sub_01.nii.gz", "scan_02.nii.gz"],
            "age": [30, 42],
            "baseline age": [24, 36],
        },
        index=[5, 8],
    )
    engine = FormulaEngine()

    combined = engine.evaluate(
        frame,
        render_concatenate_formula("site", "_", "filename"),
    )
    numeric = engine.evaluate(
        frame,
        render_numeric_columns_formula("age", "-", "baseline age"),
    )

    assert combined.values.tolist() == [
        "A_sub_01.nii.gz",
        "B_scan_02.nii.gz",
    ]
    assert numeric.values.tolist() == [6.0, 6.0]
    assert not combined.has_errors
    assert not numeric.has_errors


@pytest.mark.parametrize(
    ("call", "message"),
    (
        (lambda: column_reference(""), "列名"),
        (
            lambda: render_extract_formula(
                "filename",
                "",
                position="before",
            ),
            "分隔符",
        ),
        (
            lambda: render_numeric_fixed_formula("score", "+", "bad"),
            "数值",
        ),
        (
            lambda: render_cleanup_formula("label", operation="unknown"),
            "清理",
        ),
    ),
)
def test_template_renderers_fail_loud_on_incomplete_values(call, message) -> None:
    with pytest.raises((TypeError, ValueError), match=message):
        call()


def test_editor_preserves_one_formula_across_modes_and_reports_status(qtbot) -> None:
    widget = FormulaEditorWidget(("site", "评分", "file]name"))
    qtbot.addWidget(widget)
    widget.show()

    widget.set_formula('IF([site] = "A", [评分], BLANK())')
    original = widget.formula()
    assert widget.status_label.property("state") == "valid"
    assert "有效" in widget.status_label.text()

    widget.tabs.setCurrentIndex(1)
    widget.tabs.setCurrentIndex(0)
    assert widget.formula() == original

    widget.set_formula("[missing]")
    assert widget.status_label.property("state") == "invalid"
    assert "未知列" in widget.status_label.text()

    widget.set_formula("IF(")
    assert widget.status_label.property("state") == "invalid"
    assert "语法" in widget.status_label.text()


def test_advanced_insertion_uses_exact_columns_and_shared_function_metadata(
    qtbot,
) -> None:
    widget = FormulaEditorWidget(("评分", "file]name"))
    qtbot.addWidget(widget)
    widget.show()
    widget.tabs.setCurrentIndex(1)
    widget.formula_edit.clear()

    function_index = widget.function_combo.findData("ROUND")
    widget.function_combo.setCurrentIndex(function_index)
    assert widget.function_signature.text() == "ROUND(number, digits)"
    assert widget.function_description.text()
    assert widget.function_example.text()
    assert widget.function_combo.count() == 41

    qtbot.mouseClick(widget.insert_function_button, Qt.LeftButton)
    assert widget.formula() == "ROUND()"

    column_index = widget.column_combo.findData("file]name")
    widget.column_combo.setCurrentIndex(column_index)
    qtbot.mouseClick(widget.insert_column_button, Qt.LeftButton)
    assert widget.formula() == "ROUND([file]]name])"


def test_numeric_quick_template_generates_visible_two_column_formula(qtbot) -> None:
    widget = FormulaEditorWidget(("age", "baseline age", "site"))
    qtbot.addWidget(widget)
    widget.show()
    panel = widget.quick_panel
    panel.set_template("numeric")
    panel.numeric_left_combo.setCurrentIndex(
        panel.numeric_left_combo.findData("age")
    )
    panel.numeric_operator_combo.setCurrentIndex(
        panel.numeric_operator_combo.findData("-")
    )
    panel.numeric_right_kind_combo.setCurrentIndex(
        panel.numeric_right_kind_combo.findData("column")
    )
    panel.numeric_right_column_combo.setCurrentIndex(
        panel.numeric_right_column_combo.findData("baseline age")
    )

    qtbot.mouseClick(panel.generate_button, Qt.LeftButton)

    assert widget.formula() == "[age] - [baseline age]"
    assert widget.status_label.property("state") == "valid"


def test_random_quick_template_keeps_seed_visible_and_waits_for_generate(
    qtbot,
    monkeypatch,
) -> None:
    generated = iter((20260806, 4_294_967_295, 7))
    monkeypatch.setattr(secrets, "randbits", lambda bits: next(generated))
    widget = FormulaEditorWidget(("easyqcid", "site"))
    qtbot.addWidget(widget)
    widget.show()
    widget.set_formula("[site]")
    panel = widget.quick_panel

    assert panel.template_combo.count() == 7
    panel.set_template("random")
    assert panel.random_seed_edit.text() == "20260806"
    assert panel.random_seed_edit.isVisibleTo(panel)
    assert panel.random_seed_button.isVisibleTo(panel)
    assert panel.random_seed_button.accessibleName()
    assert widget.formula() == "[site]"

    qtbot.mouseClick(panel.random_seed_button, Qt.LeftButton)

    assert panel.random_seed_edit.text() == "4294967295"
    assert widget.formula() == "[site]"

    panel.random_seed_edit.setText("1.5")
    qtbot.mouseClick(panel.generate_button, Qt.LeftButton)
    assert widget.formula() == "[site]"
    assert widget.status_label.property("state") == "invalid"
    assert "种子" in widget.status_label.text()

    assert panel.generate_random_seed() == 7
    assert panel.random_seed_edit.text() == "7"
    assert widget.formula() == "[site]"
    qtbot.mouseClick(panel.generate_button, Qt.LeftButton)

    assert widget.formula() == "RANDOM(7)"
    assert widget.status_label.property("state") == "valid"


def test_formula_editor_controls_have_visible_labels_and_accessible_names(
    qtbot,
) -> None:
    widget = FormulaEditorWidget(("site", "评分"))
    qtbot.addWidget(widget)
    widget.show()

    assert isinstance(widget.formula_edit, QPlainTextEdit)
    assert widget.formula_edit.accessibleName()
    assert widget.formula_edit.lineWrapMode() == QPlainTextEdit.WidgetWidth
    for control_type in (QAbstractButton, QComboBox, QLineEdit):
        for control in widget.findChildren(control_type):
            assert control.accessibleName(), (
                type(control).__name__,
                control.objectName(),
                control.text() if isinstance(control, QAbstractButton) else "",
            )
    assert widget.focusProxy() is widget.formula_edit


def _render_conditional(
    qtbot,
    widget: FormulaEditorWidget,
    column: str,
    operator: str,
    compare_text: str,
) -> None:
    """Fill in the 条件生成 template with ``y``/``n`` and press 生成公式."""
    panel = widget.quick_panel
    panel.set_template("conditional")
    panel.condition_column_combo.setCurrentIndex(
        panel.condition_column_combo.findData(column)
    )
    panel.condition_operator_combo.setCurrentIndex(
        panel.condition_operator_combo.findData(operator)
    )
    panel.condition_compare_edit.setText(compare_text)
    panel.condition_true_edit.setText("y")
    panel.condition_false_edit.setText("n")
    qtbot.mouseClick(panel.generate_button, Qt.LeftButton)


@pytest.mark.parametrize(
    ("operator", "compare_text", "literal"),
    (("<", "3", "3"), ("=", "2", "2"), ("=", "2.5", "2.5"), ("=", "0", "0")),
)
def test_conditional_template_writes_a_number_for_a_numeric_column(
    qtbot,
    operator,
    compare_text,
    literal,
) -> None:
    widget = FormulaEditorWidget(
        ("age", "site"),
        column_types={"age": ColumnType(NUMBER)},
    )
    qtbot.addWidget(widget)
    widget.show()

    _render_conditional(qtbot, widget, "age", operator, compare_text)

    assert widget.formula() == f'IF([age] {operator} {literal}, "y", "n")'
    assert widget.status_label.property("state") == "valid"


@pytest.mark.parametrize(
    ("values", "operator", "compare_text", "expected"),
    (
        ([2, 31, 3, 29], "<", "3", ["y", "n", "n", "n"]),
        ([2, 31, 3, 29], "=", "2", ["y", "n", "n", "n"]),
        ([2.5, 4.0, 3.0], "=", "2.5", ["y", "n", "n"]),
        ([0, 1, 0.0], "=", "0", ["y", "n", "y"]),
    ),
)
def test_conditional_formula_on_a_numeric_column_evaluates_like_a_hand_written_one(
    qtbot,
    values,
    operator,
    compare_text,
    expected,
) -> None:
    """``IF([age] < "3", …)`` gave a row error on every row; ``= "2"`` matched nothing."""
    frame = pd.DataFrame(
        {"age": values, "site": ["A"] * len(values)},
        index=range(10, 10 + len(values)),
    )
    widget = FormulaEditorWidget(
        ("age", "site"),
        column_types={"age": ColumnType(NUMBER)},
    )
    qtbot.addWidget(widget)
    widget.show()

    _render_conditional(qtbot, widget, "age", operator, compare_text)

    engine = FormulaEngine()
    generated = engine.evaluate(frame, widget.formula())
    hand_written = engine.evaluate(
        frame,
        f'IF([age] {operator} {compare_text}, "y", "n")',
    )

    assert widget.formula() == f'IF([age] {operator} {compare_text}, "y", "n")'
    assert not generated.has_errors
    assert generated.errors.notna().tolist() == [False] * len(values)
    assert generated.values.tolist() == expected
    assert hand_written.values.tolist() == expected


def test_conditional_template_keeps_the_text_of_a_text_column(qtbot) -> None:
    widget = FormulaEditorWidget(("id", "age"), column_types={"age": ColumnType(NUMBER)})
    qtbot.addWidget(widget)
    widget.show()

    _render_conditional(qtbot, widget, "id", "=", "0055")

    assert widget.formula() == 'IF([id] = "0055", "y", "n")'
    assert widget.status_label.property("state") == "valid"


@pytest.mark.parametrize("compare_text", ("abc", "", " ", "1,5", "三"))
def test_conditional_template_refuses_a_non_number_on_a_numeric_column(
    qtbot,
    compare_text,
) -> None:
    widget = FormulaEditorWidget(
        ("age", "site"),
        column_types={"age": ColumnType(NUMBER)},
    )
    qtbot.addWidget(widget)
    widget.show()
    widget.set_formula("[site]")
    validation_errors = []
    widget.validationError.connect(validation_errors.append)

    _render_conditional(qtbot, widget, "age", "<", compare_text)

    assert widget.formula() == "[site]"
    assert widget.status_label.property("state") == "invalid"
    assert widget.status_label.text() == "数值列的比较值必须是数字"
    assert validation_errors[-1] == "数值列的比较值必须是数字"


@pytest.mark.parametrize(
    ("column", "operator", "compare_text", "expected"),
    (
        ("age", "<", "3", 'IF([age] < "3", "y", "n")'),
        ("age", "=", "2.5", 'IF([age] = "2.5", "y", "n")'),
        ("age", "=", "", 'IF([age] = "", "y", "n")'),
        ("age", "<", "abc", 'IF([age] < "abc", "y", "n")'),
        ("site", "=", 'a"b', 'IF([site] = "a""b", "y", "n")'),
    ),
)
def test_conditional_template_without_numeric_columns_still_writes_text(
    qtbot,
    column,
    operator,
    compare_text,
    expected,
) -> None:
    widget = FormulaEditorWidget(("age", "site"))
    qtbot.addWidget(widget)
    widget.show()

    _render_conditional(qtbot, widget, column, operator, compare_text)

    assert widget.formula() == expected
    assert widget.status_label.property("state") == "valid"


@pytest.mark.parametrize(
    ("compare_text", "literal"),
    (
        ("-3", "-3"),
        (" 3 ", "3"),
        ("+3", "3"),
        ("3.0", "3.0"),
        ("1e3", "1000.0"),
    ),
)
def test_conditional_template_parses_the_compare_value_like_the_numeric_template(
    qtbot,
    compare_text,
    literal,
) -> None:
    widget = FormulaEditorWidget(
        ("age", "site"),
        column_types={"age": ColumnType(NUMBER)},
    )
    qtbot.addWidget(widget)
    widget.show()

    _render_conditional(qtbot, widget, "age", "<", compare_text)

    assert widget.formula() == f'IF([age] < {literal}, "y", "n")'
    assert widget.status_label.property("state") == "valid"


def test_conditional_template_names_the_compare_value_a_value(qtbot) -> None:
    """The field holds a number for a numeric column, not only text to match."""
    widget = FormulaEditorWidget(("age", "site"))
    qtbot.addWidget(widget)
    widget.show()
    panel = widget.quick_panel
    panel.set_template("conditional")

    label = panel.pages.currentWidget().layout().labelForField(
        panel.condition_compare_edit
    )

    assert label.text() == "比较值"


@pytest.mark.parametrize(
    ("fixed_text", "formula", "message"),
    (
        ("3", "[age] + 3", ""),
        (" 2.5 ", "[age] + 2.5", ""),
        ("abc", "[site]", "固定数值格式无效"),
        ("", "[site]", "请输入固定数值"),
    ),
)
def test_numeric_quick_template_reads_its_fixed_value_as_before(
    qtbot,
    fixed_text,
    formula,
    message,
) -> None:
    """The conditional template reads its number the same way; that reading must not change."""
    widget = FormulaEditorWidget(("age", "site"))
    qtbot.addWidget(widget)
    widget.show()
    widget.set_formula("[site]")
    panel = widget.quick_panel
    panel.set_template("numeric")
    panel.numeric_left_combo.setCurrentIndex(panel.numeric_left_combo.findData("age"))
    panel.numeric_operator_combo.setCurrentIndex(
        panel.numeric_operator_combo.findData("+")
    )
    panel.numeric_right_kind_combo.setCurrentIndex(
        panel.numeric_right_kind_combo.findData("fixed")
    )
    panel.numeric_right_value_edit.setText(fixed_text)

    qtbot.mouseClick(panel.generate_button, Qt.LeftButton)

    assert widget.formula() == formula
    assert widget.status_label.property("state") == ("invalid" if message else "valid")
    assert widget.status_label.text() == (message or "公式有效 · 引用 1 列")


SCORES = pd.DataFrame(
    {
        "easyqcid": ["A", "B", "C"],
        "m.r.score1": pd.Series(["3", "1", None], dtype=object),
        "m.r.score2": pd.Series(["Good", "Poor", None], dtype=object),
        "m.r.tag1": pd.Series([True, False, None], dtype=object),
    }
)
SCORE_TYPES = {
    "m.r.score1": ColumnType(NUMBER, ("0", "1", "2", "3", "4"), as_text=True),
    "m.r.score2": ColumnType(CATEGORY, ("Poor", "Fair", "Good")),
    "m.r.tag1": ColumnType(BOOLEAN),
}


@pytest.mark.parametrize(
    ("column", "operator", "compare", "results", "formula", "expected"),
    [
        (
            "m.r.score1", ">=", "3", ("include", "exclude"),
            'IF(VALUE([m.r.score1]) >= 3, "include", "exclude")',
            ["include", "exclude", "exclude"],
        ),
        (
            "m.r.score1", "=", "3", ("1", "0"),
            "IF(VALUE([m.r.score1]) = 3, 1, 0)",
            [1, 0, 0],
        ),
        (
            "m.r.score2", "=", "Good", ("1", ""),
            'IF([m.r.score2] = "Good", 1, BLANK())',
            [1, None, None],
        ),
        (
            "m.r.score2", "<>", "Poor", ("1", "no"),
            'IF([m.r.score2] <> "Poor", "1", "no")',
            ["1", "no", "1"],
        ),
        ("m.r.tag1", "=", "TRUE", ("007", "0"), 'IF([m.r.tag1] = TRUE, "007", "0")', ["007", "0", "0"]),
    ],
)
def test_conditional_template_follows_the_type_of_a_score(
    qtbot, column, operator, compare, results, formula, expected
) -> None:
    widget = FormulaEditorWidget(tuple(SCORES.columns), column_types=SCORE_TYPES)
    qtbot.addWidget(widget)
    panel = widget.quick_panel
    panel.set_template("conditional")
    panel.condition_column_combo.setCurrentIndex(panel.condition_column_combo.findData(column))
    panel.condition_operator_combo.setCurrentIndex(panel.condition_operator_combo.findData(operator))
    panel.condition_compare_edit.setText(compare)
    panel.condition_true_edit.setText(results[0])
    panel.condition_false_edit.setText(results[1])
    panel.generate_button.click()

    assert widget.formula() == formula
    evaluation = FormulaEngine().evaluate(SCORES, formula)
    assert evaluation.errors.isna().all()
    assert [None if pd.isna(value) else value for value in evaluation.values] == expected


def test_conditional_template_names_the_type_and_refuses_an_order_of_categories(qtbot) -> None:
    widget = FormulaEditorWidget(tuple(SCORES.columns), column_types=SCORE_TYPES)
    qtbot.addWidget(widget)
    problems = []
    widget.validationError.connect(problems.append)
    panel = widget.quick_panel
    panel.set_template("conditional")
    shown = {}
    for column in SCORES.columns:
        panel.condition_column_combo.setCurrentIndex(panel.condition_column_combo.findData(column))
        shown[column] = panel.condition_type_label.text()
    assert shown == {
        "easyqcid": "类型：文字",
        "m.r.score1": "类型：数值（0、1、2、3、4）",
        "m.r.score2": "类型：类别（Poor、Fair、Good）",
        "m.r.tag1": "类型：是或否，比较值填 TRUE 或 FALSE",
    }

    panel.condition_column_combo.setCurrentIndex(panel.condition_column_combo.findData("m.r.score2"))
    panel.condition_operator_combo.setCurrentIndex(panel.condition_operator_combo.findData(">="))
    panel.condition_compare_edit.setText("Fair")
    panel.generate_button.click()
    assert problems[-1] == "类别没有大小，请用 = 或 <> 比较"


def test_numeric_template_calculates_with_scores(qtbot) -> None:
    widget = FormulaEditorWidget(tuple(SCORES.columns), column_types=SCORE_TYPES)
    qtbot.addWidget(widget)
    panel = widget.quick_panel
    panel.set_template("numeric")
    panel.numeric_left_combo.setCurrentIndex(panel.numeric_left_combo.findData("m.r.score1"))
    panel.numeric_right_kind_combo.setCurrentIndex(panel.numeric_right_kind_combo.findData("fixed"))
    panel.numeric_right_value_edit.setText("2")
    panel.generate_button.click()

    assert widget.formula() == "VALUE([m.r.score1]) + 2"
