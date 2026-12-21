from __future__ import annotations

import pandas as pd
import pytest

import core.formula_parser as formula_parser_module
from core.formula_parser import (
    FormulaError,
    FormulaParser,
    FormulaSyntaxError,
    FormulaValidationError,
)
from models.derived_formula import DerivedColumnFormula


def test_formula_request_is_trimmed_immutable_and_bounded() -> None:
    request = DerivedColumnFormula(
        name="scan_key",
        expression='  IF([site] = "A", "yes", "no")  ',
    )

    assert request.name == "scan_key"
    assert request.expression == 'IF([site] = "A", "yes", "no")'
    with pytest.raises(AttributeError):
        request.expression = '"changed"'  # type: ignore[misc]
    with pytest.raises(ValueError, match="4,096"):
        DerivedColumnFormula(name="too_long", expression="x" * 4097)


def test_parser_normalizes_first_throughput_formula_to_closed_ast() -> None:
    parsed = FormulaParser().parse(
        '=IF([site] = "A", UPPER(TEXTBEFORE([filename], "_")), '
        '[site] & "_" & [filename])'
    )

    assert parsed.root.kind == "call"
    assert parsed.root.value == "IF"
    assert parsed.referenced_columns == ("site", "filename")
    assert parsed.node_count <= 256
    assert parsed.depth <= 32


@pytest.mark.parametrize(
    "expression",
    (
        'Shell("rm -rf x")',
        "For i = 1 To 10",
        'CreateObject("WScript.Shell")',
        "[site].upper()",
        "x = 1",
    ),
)
def test_parser_rejects_programming_language_and_object_syntax(
    expression: str,
) -> None:
    with pytest.raises(FormulaError):
        FormulaParser().parse(expression)


def test_parser_preserves_unicode_space_and_bracket_column_names() -> None:
    parsed = FormulaParser().parse('[评分 列] & [a]]b]')

    assert parsed.referenced_columns == ("评分 列", "a]b")


# ---- nesting limit ---------------------------------------------------------

NESTING_MESSAGE = "公式嵌套不能超过 32 层"


def test_deep_parentheses_are_refused_with_the_nesting_message() -> None:
    with pytest.raises(FormulaValidationError) as raised:
        FormulaParser().parse("(" * 2000 + "1" + ")" * 2000)

    assert str(raised.value) == NESTING_MESSAGE


def test_parentheses_past_the_depth_limit_are_counted_before_parsing() -> None:
    # Thirty-two redundant parentheses are still allowed; one more is refused
    # even though the expression inside them is trivial.
    assert FormulaParser().parse("(" * 32 + "1" + ")" * 32).depth == 1
    with pytest.raises(FormulaValidationError) as raised:
        FormulaParser().parse("(" * 33 + "1" + ")" * 33)

    assert str(raised.value) == NESTING_MESSAGE


def test_nesting_limit_still_cuts_between_32_and_33_levels_of_calls() -> None:
    # 31 calls around one group: 32 levels, both of parentheses and of the tree.
    assert FormulaParser().parse("ABS(" * 31 + "(1)" + ")" * 31).depth == 32
    # One more call: 33 levels, refused as before parentheses were counted.
    with pytest.raises(FormulaValidationError) as raised:
        FormulaParser().parse("ABS(" * 32 + "(1)" + ")" * 32)

    assert str(raised.value) == NESTING_MESSAGE


def test_deep_nesting_without_parentheses_gets_the_nesting_message() -> None:
    parser = FormulaParser()

    with pytest.raises(FormulaValidationError) as raised:
        parser.parse("-" * 2000 + "1")

    assert str(raised.value) == NESTING_MESSAGE
    assert parser.parse("[a] + 1").depth == 2


def test_recursion_limit_hit_inside_a_rule_reads_as_nesting_too(monkeypatch) -> None:
    # Where the limit is hit depends on how deep the stack already is; Lark
    # wraps the error when it happens inside a tree-building rule.
    def number(self, token):
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(formula_parser_module._FormulaAstBuilder, "number", number)

    with pytest.raises(FormulaValidationError) as raised:
        FormulaParser().parse("1")

    assert str(raised.value) == NESTING_MESSAGE


@pytest.mark.parametrize(
    "text",
    ('"' + "(" * 40 + '"', '"(""' + "(" * 40 + '"'),
    ids=("plain", "doubled-quote"),
)
def test_parentheses_inside_text_do_not_count_towards_nesting(text: str) -> None:
    # The second text opens with a doubled quote, which stands for one quote.
    assert FormulaParser().parse(text).root.kind == "literal"
    assert FormulaParser().parse("ABS(" * 31 + text + ")" * 31).depth == 32


# ---- number literals -------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "number"),
    (
        ("1e999", "1e999"),
        ("1E999", "1E999"),
        ("1.8e308", "1.8e308"),
        ("-1e999", "1e999"),
        ("MOD(1e999, 2)", "1e999"),
    ),
)
def test_parser_rejects_number_literals_that_are_not_finite(
    expression: str,
    number: str,
) -> None:
    # The whole message: nothing of the parser's own wraps the refusal.
    with pytest.raises(FormulaSyntaxError) as raised:
        FormulaParser().parse(expression)

    assert str(raised.value) == f"数字太大：{number}"


@pytest.mark.parametrize(
    ("expression", "value"),
    (
        ("1E308", 1e308),
        ("1.7976931348623157e308", 1.7976931348623157e308),
        ("1e-999", 0.0),
    ),
)
def test_parser_keeps_number_literals_that_stay_finite(
    expression: str,
    value: float,
) -> None:
    assert FormulaParser().parse(expression).root.value == value


def test_first_throughput_materializes_one_vectorized_column() -> None:
    from core.table_transform import TableTransformEngine

    source = pd.DataFrame(
        {
            "site": ["A", "B", "A", "B"],
            "filename": [
                "sub_001.nii.gz",
                "scan_002.nii.gz",
                "person_003.nii.gz",
                "image_004.nii.gz",
            ],
        },
        index=[11, 13, 17, 19],
    )
    request = DerivedColumnFormula(
        name="scan_key",
        expression=(
            'IF([site] = "A", UPPER(TEXTBEFORE([filename], "_")), '
            '[site] & "_" & [filename])'
        ),
    )

    result = TableTransformEngine().derive_column_from_formula(source, request)

    assert result is not source
    assert source.columns.tolist() == ["site", "filename"]
    assert result.index.tolist() == [11, 13, 17, 19]
    assert result["scan_key"].tolist() == [
        "SUB",
        "B_scan_002.nii.gz",
        "PERSON",
        "B_image_004.nii.gz",
    ]


def test_first_throughput_rejects_unknown_column_without_mutating_source() -> None:
    from core.table_transform import TableTransformEngine, TableTransformError

    source = pd.DataFrame({"site": ["A"]})
    request = DerivedColumnFormula(name="new", expression="[missing]")

    with pytest.raises(TableTransformError, match="未知列"):
        TableTransformEngine().derive_column_from_formula(source, request)
    assert source.columns.tolist() == ["site"]


def test_first_throughput_materializes_seeded_random_column() -> None:
    from core.table_transform import TableTransformEngine

    source = pd.DataFrame(
        {"easyqcid": ["case-1", "case-2", "case-3"]},
        index=[11, 17, 23],
    )
    request = DerivedColumnFormula(
        name="random_order",
        expression="RANDOM(20260806)",
    )

    result = TableTransformEngine().derive_column_from_formula(source, request)

    assert result is not source
    assert source.columns.tolist() == ["easyqcid"]
    assert result.index.tolist() == [11, 17, 23]
    assert result["random_order"].tolist() == pytest.approx(
        [
            0.4963776898696063,
            0.45833075236414145,
            0.13071530424120104,
        ]
    )
