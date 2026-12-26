"""Values that used to come out wrong without a word (audit of 2026-12-26)."""

from __future__ import annotations

import datetime
import json

import numpy as np
import pandas as pd
import pytest

from core.assignment import assign_rater_column, count_assigned
from core.custom_functions import CustomFunctionError, compile_custom_function
from core.formula_engine import FormulaEngine
from core.formula_parser import FormulaError, FormulaParser
from core.python_table_session import PythonTableRules, run_python_script
from core.subject_import import same_value
from core.table_type_metadata import read_typed_csv
from core.table_view_service import TableViewError, TableViewService
from models.table_view_state import FilterCondition, FilterExpression, FilterGroup
from utils.file_utils import FileUtils


def _evaluate(formula: str, **columns) -> tuple[list, list]:
    result = FormulaEngine().evaluate(pd.DataFrame(columns), formula)
    values = [None if pd.isna(value) else value for value in result.values.tolist()]
    return values, [None if pd.isna(error) else error for error in result.errors.tolist()]


# ---- formulas ---------------------------------------------------------------

@pytest.mark.parametrize(
    "delimiter, cell, expected",
    [("||", "a||b||c", "a"), ("a.b", "xa.by", "x"), ("((", "p((q", "p"), (".", "a.b", "a")],
)
def test_splitpart_takes_the_separator_literally(delimiter, cell, expected):
    assert _evaluate(f'SPLITPART([t], "{delimiter}", 1)', t=[cell]) == ([expected], [None])


@pytest.mark.parametrize("formula", ["[d] + 1", "VALUE([d])", "SUM([d], [d])", "ABS([d])", "[d] * 2"])
@pytest.mark.parametrize(
    "cells",
    [
        pd.to_datetime(["2026-01-01", None]),
        pd.to_timedelta(["1 days", None]),
        pd.Series([datetime.date(2026, 1, 1), None], dtype=object),
    ],
)
def test_dates_are_refused_and_blank_dates_stay_blank(formula, cells):
    values, errors = _evaluate(formula, d=cells)
    assert values[0] is None and errors[0]
    assert values[1] in (None, 0) and errors[1] is None


def test_a_wholly_blank_date_column_computes_to_blank():
    assert _evaluate("[d] * 1", d=pd.to_datetime([None, None])) == ([None, None], [None, None])


def test_true_and_false_are_no_numbers_in_a_mixed_column_either():
    values, errors = _evaluate("[m] * 2", m=pd.Series([True, 3], dtype=object))
    assert values == [None, 6] and errors[0] and errors[1] is None


def test_infinity_written_as_text_is_no_number():
    assert _evaluate('VALUE([t])', t=["inf"])[1][0]


def test_a_blank_condition_counts_as_not_met():
    ids = ["rest01", None]
    assert _evaluate('IF(CONTAINS("rest", [id]), "y", "n")', id=ids) == (["y", "n"], [None, None])
    assert _evaluate('IFS(CONTAINS("rest", [id]), "y", "n")', id=ids) == (["y", "n"], [None, None])
    assert _evaluate('IF(CONTAINS("rest", [id]) AND TRUE, "y", "n")', id=ids)[0] == ["y", "n"]
    assert _evaluate('IF([id], "y", "n")', id=ids)[1][0]  # text is still no condition


def test_names_that_begin_like_a_keyword_can_be_called():
    parsed = FormulaParser().parse("NOT ISBLANK([a]) and not(TRUE)")
    assert parsed.functions == {"ISBLANK"}
    with pytest.raises(FormulaError, match="NOTE"):
        FormulaParser().parse("NOTE([a])")


def test_errors_are_ours_and_point_into_the_text_as_typed():
    with pytest.raises(FormulaError, match="第 2 行，第 7 列"):
        FormulaParser().parse("\n  1 + * 2")
    with pytest.raises(FormulaError, match="太大"):
        FormulaParser().parse("9" * 400)
    with pytest.raises(FormulaError, match="ROUND"):
        _evaluate("ROUND([x], 400)", x=[1.5])


@pytest.mark.parametrize("name", ["EXTENSION", "STEM"])
def test_path_functions_on_a_blank_column(name):
    assert _evaluate(f"{name}([p])", p=pd.Series([None, None], dtype=object))[0] == [None, None]


@pytest.mark.parametrize("pattern", [r"(?:a(?=a)|a)+x", r"(?:a\w|\wa)+x"])
def test_overlapping_branches_of_equal_length_are_refused(pattern):
    with pytest.raises(FormulaError):
        _evaluate(f'REGEXMATCH([t], "{pattern}")', t=["a" * 30])


@pytest.mark.parametrize("pattern", [r"(?:ab|cd)+x", r"(?:a(?=b)|a(?!b))+x", r"(?:sub|ses)-\d+"])
def test_branches_that_exclude_each_other_are_allowed(pattern):
    assert _evaluate(f'REGEXMATCH([t], "{pattern}")', t=["zzz"]) == ([False], [None])


def test_custom_function_results_keep_dates_and_long_integers():
    from core.formula_engine import custom_function_registry

    source = "def AUDITDAY(s):\n    return pd.to_datetime(['2020-01-01', None])"
    big = "def AUDITBIG(x):\n    return 10 ** 30"
    before = custom_function_registry.functions()
    try:
        custom_function_registry.install(
            [compile_custom_function(source, mode="column"), compile_custom_function(big, mode="row")]
        )
        values, _ = _evaluate("AUDITDAY([a])", a=[1, 2])
        assert values[0] == pd.Timestamp("2020-01-01") and values[1] is None
        assert _evaluate("AUDITBIG([a])", a=[1])[0] == [1e30]
    finally:
        custom_function_registry.install(before)


def test_code_that_only_fails_to_compile_is_reported_like_other_errors():
    table = pd.DataFrame({"easyqcid": ["1"]})
    result = run_python_script(table, "return 1", rules=PythonTableRules.results())
    assert not result.applicable and "return" in result.outcome.error


# ---- raters -----------------------------------------------------------------

@pytest.mark.parametrize("raters, per_item", [(2, 1), (3, 1), (3, 2), (5, 2)])
def test_every_stratum_is_as_even_as_the_whole(raters, per_item):
    names = [f"r{index}" for index in range(raters)]
    for seed in range(8):
        for layers in (2, 3, 4):
            frame = pd.DataFrame({"site": [index % layers for index in range(41)]})
            cells = assign_rater_column(frame, names, per_item, seed=seed, strata="site")
            for part in (cells, *(cells[frame["site"] == layer] for layer in range(layers))):
                counts = count_assigned(part, names).values()
                assert max(counts) - min(counts) <= per_item


# ---- filters ----------------------------------------------------------------

def _rows(frame: pd.DataFrame, operator: str, value) -> list[int]:
    service = TableViewService(frame)
    condition = FilterCondition(str(frame.columns[-1]), operator, value, "c")
    state = service.default_state().with_filter(
        FilterExpression("all", (FilterGroup("g", "all", (condition,)),))
    )
    return list(service.apply_state(state).source_positions)


def test_long_integers_are_compared_exactly():
    frame = pd.DataFrame({"easyqcid": list("abc"), "n": [9007199254740993, 9007199254740992, 1]})
    assert _rows(frame, "==", "9007199254740993") == [0]
    assert _rows(frame, "==", 9007199254740992) == [1]
    assert _rows(frame, "==", "1.0") == [2]
    for value in ("nan", "inf", "1e400"):
        with pytest.raises(TableViewError):
            _rows(frame, "==", value)


def test_numbers_inside_a_text_column_are_found_as_shown():
    frame = pd.DataFrame({"easyqcid": list("abc"), "day": pd.Series(["01", 2, 10], dtype=object)})
    assert _rows(frame, "==", "10") == [2]
    assert _rows(frame, "!=", "10") == [0, 1]
    assert _rows(frame, "in", "01, 2") == [0, 1]


# ---- files ------------------------------------------------------------------

def test_a_header_shorter_than_its_rows_is_refused():
    with pytest.raises(ValueError, match="表头有 2 列，数据却有 3 列"):
        read_typed_csv(b"easyqcid,site\ns1,A,9\ns2,B,8\n", None)
    assert len(read_typed_csv(b"easyqcid,site\n", None)) == 0


def test_json_with_a_byte_order_mark_is_read(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"a": "中"}), encoding="utf-8-sig")
    assert FileUtils.safe_json_load(path) == {"a": "中"}


def test_an_import_writes_what_its_preview_says(tmp_path):
    from core.app_services import build_app_services
    from core.subject_import import ImportMatchOptions

    service = build_app_services(tmp_path / "projects.json").configuration_service
    service.create_project("A", tmp_path)
    service.replace_subjects(
        pd.DataFrame({"easyqcid": ["s1", "s2"], "day": ["01", "10"], "n": [1, 2]})
    )
    draft = pd.DataFrame(
        {"easyqcid": ["s1", "s2"], "day": pd.array([None, 10], dtype="Int64"), "n": [1.0, 5.0]}
    )
    options = ImportMatchOptions(key_column="easyqcid")
    how = {"mode": "merge_columns", "conflict_policy": "update", "options": options}
    changes = service.preview_subject_import_changes(draft, **how)
    assert [(item.column, item.count) for item in changes.columns] == [("n", 1)]
    service.import_subjects(draft, **how)
    # The text column stays text and the whole numbers stay whole.
    table = service.current_project.table_dir / "easyqc_all.csv"
    assert table.read_text(encoding="utf-8").splitlines() == ["easyqcid,day,n", "s1,01,1", "s2,10,5"]
    assert service.subjects()["day"].tolist() == ["01", "10"]


def test_an_export_does_not_replace_the_list_of_the_project(tmp_path):
    from core.table_export_service import TableExportError, TableExportService

    target = tmp_path / "easyqc_all.csv"
    target.write_text("easyqcid\ns1\n", encoding="utf-8")
    service = TableViewService(pd.DataFrame({"easyqcid": ["s1"]}))
    result = service.apply_state(service.default_state())
    export = TableExportService(service).export_applied_csv
    with pytest.raises(TableExportError, match="不能覆盖"):
        export(result, ("easyqcid",), target)
    assert export(result, ("easyqcid",), tmp_path / "mine.csv").rows == 1


def test_a_switched_off_condition_does_not_cost_the_others():
    frame = pd.DataFrame({"easyqcid": ["a", "b"], "n": [1, 2]})
    service = TableViewService(frame)
    gone = FilterCondition("gone", "==", "x", "c1", enabled=False)
    kept = FilterCondition("n", ">", 1, "c2")
    state = service.default_state().with_filter(
        FilterExpression("all", (FilterGroup("g", "all", (gone, kept)),))
    )
    assert list(service.apply_state(state).source_positions) == [1]


def test_utf16_without_a_mark_is_refused():
    with pytest.raises(ValueError, match="UTF-16"):
        read_typed_csv("easyqcid,x\ns1,1\n".encode("utf-16-le"), None)


def test_same_value_ignores_the_type():
    assert same_value("10", 10) and same_value(np.nan, None) and not same_value("01", 1)
