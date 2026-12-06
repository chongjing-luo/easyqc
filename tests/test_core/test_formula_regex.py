"""Regular-expression functions of EasyQC Formula."""

from __future__ import annotations

import pandas as pd
import pytest

from core.formula_engine import FormulaEngine
from core.formula_parser import FormulaValidationError


@pytest.fixture
def frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["CCNPPEK0001_01_rest01", "SUB_02_anat", None, "007_x"],
            "filename": ["a.nii.gz", "b.nii", "c.txt", "d.NII"],
        },
        index=[5, 6, 7, 8],
    )


def _values(result) -> list[object]:
    return [None if pd.isna(value) else value for value in result.values.tolist()]


def test_regexmatch_searches_anywhere_and_supports_inline_flags(frame):
    engine = FormulaEngine()
    assert _values(engine.evaluate(frame, r'REGEXMATCH([easyqcid], "_rest\d+$")')) == [True, False, None, False]
    assert _values(engine.evaluate(frame, 'REGEXMATCH([filename], "(?i)\\.nii$")')) == [False, True, False, True]
    assert str(engine.evaluate(frame, 'REGEXMATCH([easyqcid], "x")').values.dtype) == "boolean"


def test_regexextract_returns_first_group_or_requested_group(frame):
    engine = FormulaEngine()
    first = engine.evaluate(frame, r'REGEXEXTRACT([easyqcid], "^([A-Z]+)\d+")')
    assert _values(first) == ["CCNPPEK", None, None, None]
    assert first.errors.tolist()[1] == "REGEXEXTRACT 未匹配"
    assert pd.isna(first.errors.tolist()[2])  # blank text stays blank
    whole = engine.evaluate(frame, r'REGEXEXTRACT([easyqcid], "_(\d+)_", 0)')
    assert _values(whole)[:2] == ["_01_", "_02_"]
    leading = engine.evaluate(frame, r'REGEXEXTRACT([easyqcid], "^(\d+)_")')
    assert _values(leading)[3] == "007"  # text, leading zeros kept
    handled = engine.evaluate(frame, r'IFERROR(REGEXEXTRACT([easyqcid], "^([A-Z]+)\d+"), "none")')
    assert _values(handled) == ["CCNPPEK", "none", None, "none"]
    assert not handled.has_errors


def test_regexreplace_replaces_all_matches_with_group_references(frame):
    engine = FormulaEngine()
    assert _values(engine.evaluate(frame, r'REGEXREPLACE([filename], "\.nii(\.gz)?$", "")')) == ["a", "b", "c.txt", "d.NII"]
    swapped = engine.evaluate(frame, r'REGEXREPLACE([easyqcid], "^(\w+?)_(\d+)", "\2-\1")')
    assert _values(swapped)[:2] == ["01-CCNPPEK0001_rest01", "02-SUB_anat"]
    assert _values(engine.evaluate(frame, 'REGEXREPLACE([easyqcid], "[0-9]", "#")'))[0] == "CCNPPEK####_##_rest##"


@pytest.mark.parametrize(
    "formula, message",
    [
        ('REGEXMATCH([easyqcid], "(")', "正则表达式无效"),
        ('REGEXMATCH([easyqcid], [filename])', "必须是固定文本"),
        ('REGEXMATCH([easyqcid], "")', "不能为空"),
        ('REGEXEXTRACT([easyqcid], "a", 2)', "超出分组数量"),
        ('REGEXEXTRACT([easyqcid], "(a)", -1)', "不能小于 0"),
        (r'REGEXREPLACE([easyqcid], "C", "\9")', "替换文本无效"),
    ],
)
def test_invalid_patterns_are_reported_once_for_the_formula(frame, formula, message):
    with pytest.raises(FormulaValidationError, match=message):
        FormulaEngine().evaluate(frame, formula)


def test_empty_frames_and_large_frames(frame):
    engine = FormulaEngine()
    assert engine.evaluate(frame.iloc[0:0], 'REGEXEXTRACT([easyqcid], "a")').values.empty
    big = pd.DataFrame({"easyqcid": [f"SUB{i:06d}_01_rest" for i in range(100_000)]})
    result = engine.evaluate(big, r'REGEXEXTRACT([easyqcid], "^SUB(\d+)_")')
    assert result.values.iloc[-1] == "099999" and not result.has_errors
