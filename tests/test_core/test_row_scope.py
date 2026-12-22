"""新增列 › 只计算筛选出的行: core helpers and every way of adding a column."""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from core.configuration_service import ConfigurationError, ConfigurationService
from core.journal_service import JournalService
from core.project_service import ProjectService
from core.python_table_session import PythonTableRules, run_python_script
from core.row_scope import (
    FilteredRows, RowScopeError, SelectedRows, merge_column, row_mask, unique_rows,
)
from core.table_service import TableService
from models.derived_formula import DerivedColumnFormula
from models.table_view_state import FilterCondition, FilterExpression, FilterGroup


# ---- helpers -------------------------------------------------------------


def test_unique_rows_keeps_order_and_refuses_blanks() -> None:
    assert unique_rows([" S2", "S1", "S2"]) == ("S2", "S1")
    with pytest.raises(RowScopeError, match="空的 easyqcid"):
        unique_rows(["S1", " "])
    with pytest.raises(RowScopeError, match="没有要计算的行"):
        unique_rows([])
    with pytest.raises(TypeError):
        unique_rows("S1")


def test_filtered_rows_without_a_filter_names_no_rows() -> None:
    assert FilteredRows(active=True, easyqcids=("a", "a", "b"), view_rows=5).easyqcids == ("a", "b")
    assert FilteredRows(active=False).easyqcids == ()
    with pytest.raises(RowScopeError):
        FilteredRows(active=False, easyqcids=("a",))


def test_row_mask_ignores_rows_that_are_gone_and_needs_one_left() -> None:
    frame = pd.DataFrame({"easyqcid": ["S1", "S2", " S3", None]})
    assert row_mask(frame, ["S3", "S1", "deleted"]).tolist() == [True, False, True, False]
    with pytest.raises(RowScopeError, match="都已不在表格中"):
        row_mask(frame, ["deleted"])
    with pytest.raises(RowScopeError, match="缺少 easyqcid"):
        row_mask(pd.DataFrame({"id": ["S1"]}), ["S1"])


def test_merge_column_blanks_new_columns_and_keeps_existing_values() -> None:
    mask = np.array([True, False, True, False])
    new = merge_column(pd.Series([1, 2]), mask)
    assert str(new.dtype) == "Int64"  # whole numbers stay whole next to blanks
    assert new.tolist() == [1, pd.NA, 2, pd.NA]
    kept = merge_column(pd.Series([1, 2]), mask, base=pd.Series([9, 8, 7, 6]))
    assert kept.tolist() == [1, 8, 2, 6]
    assert merge_column(pd.Series(["a", "b"]), mask, base=pd.Series(list("wxyz"))).tolist() == [
        "a", "x", "b", "z",
    ]
    assert merge_column(pd.Series([True, False]), mask).tolist() == [True, pd.NA, False, pd.NA]
    every = merge_column(pd.Series([5, 6, 7, 8]), np.ones(4, dtype=bool), base=pd.Series(list("abcd")))
    assert every.tolist() == [5, 6, 7, 8]
    with pytest.raises(RowScopeError, match="行数"):
        merge_column(pd.Series([1]), mask)


# ---- Python --------------------------------------------------------------


def test_python_sees_only_the_rows_and_the_rest_is_kept_or_blank() -> None:
    frame = pd.DataFrame(
        {
            "easyqcid": ["A", "B", "C", "D"],
            "age": [10, 20, 30, 40],
            "site": ["p", "q", "r", "s"],
            "m.r.score1": [1, 2, 3, 4],
        }
    )
    code = (
        "df['n'] = len(df)\n"
        "df['centred'] = df['age'] - df['age'].mean()\n"
        "df['site'] = df['site'].str.upper()"
    )
    result = run_python_script(
        frame, code, rules=PythonTableRules.master(frozenset({"m.r.score1"})), rows=("B", "D")
    )

    assert result.applicable and result.scoped_rows == 2
    assert result.changes.added == ("n", "centred")
    assert result.changes.modified == (("site", 2),)
    assert result.changes.rows_before == result.changes.rows_after == 4
    out = result.frame
    assert out["easyqcid"].tolist() == ["A", "B", "C", "D"]
    assert out["n"].tolist() == [pd.NA, 2, pd.NA, 2]  # the script saw 2 rows
    assert out["centred"].tolist()[1::2] == [-10.0, 10.0]  # mean of B and D only
    assert out["centred"].isna().tolist() == [True, False, True, False]
    assert out["site"].tolist() == ["p", "Q", "r", "S"]  # other rows keep values
    assert "m.r.score1" not in out.columns


def test_python_results_view_and_failed_runs_with_rows() -> None:
    frame = pd.DataFrame({"easyqcid": ["A", "B"], "x": [1, 2]})
    added = run_python_script(frame, "df['y'] = df['x'] * 10", rules=PythonTableRules.results(), rows=("A",))
    assert added.frame["y"].tolist() == [10, pd.NA]
    failed = run_python_script(frame, "raise ValueError('no')", rules=PythonTableRules.results(), rows=("A",))
    assert not failed.applicable and failed.scoped_rows == 1
    with pytest.raises(ValueError, match="行数不变"):
        run_python_script(frame, "pass", rules=PythonTableRules.draft(), rows=("A",))


# ---- master list ---------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 16, 9, 0, 0)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def service(tmp_path):
    projects = ProjectService(tmp_path / "projects.json")
    journal = JournalService(author="tester", clock=_Clock())
    configuration = ConfigurationService(projects, TableService(), journal=journal)
    configuration.create_project("SAMPLE", tmp_path)
    configuration.replace_subjects(
        pd.DataFrame(
            {
                "easyqcid": ["S1", "S2", "S3", "S4"],
                "age": [10, 20, 30, 40],
                "label": ["a", "b", "c", "d"],
            }
        ),
        notify=False,
    )
    return configuration, journal


def _last_entry(configuration, journal):
    return journal.load(configuration.current_project)[-1]


def _aggregated(configuration) -> pd.DataFrame:
    return configuration.subjects().loc[:, ["easyqcid"]]


def _cells(series: pd.Series) -> list:
    """Values with every kind of blank shown as None."""

    return [None if pd.isna(value) else value for value in series.tolist()]


def test_formula_on_rows_writes_only_them(service) -> None:
    configuration, journal = service
    configuration.derive_subject_column_from_results(
        DerivedColumnFormula("age2", "[age] * 2"),
        _aggregated(configuration),
        notify=False,
        rows=("S2", "S4"),
    )
    assert _cells(configuration.subjects()["age2"]) == [None, 40, None, 80]
    entry = _last_entry(configuration, journal)
    assert entry.text.splitlines()[-1] == (
        "Computed only the 2 filtered rows (of 4); the other rows were left blank"
    )


def test_overwrite_on_rows_keeps_the_other_rows(service) -> None:
    configuration, journal = service
    configuration.derive_subject_column_from_results(
        DerivedColumnFormula("label", 'IF([age] > 15, "old", "young")'),
        _aggregated(configuration),
        overwrite=True,
        notify=False,
        rows=("S1", "S3"),
    )
    assert configuration.subjects()["label"].tolist() == ["young", "b", "old", "d"]
    lines = _last_entry(configuration, journal).text.splitlines()
    assert lines[-2:] == [
        "Replaced the existing column of the same name",
        "Computed only the 2 filtered rows (of 4); the other rows kept their values",
    ]


def test_formula_errors_outside_the_rows_do_not_block(service) -> None:
    configuration, _journal = service
    configuration.derive_subject_column_from_results(
        DerivedColumnFormula("ratio", "100 / ([age] - 10)"),
        _aggregated(configuration),
        notify=False,
        rows=("S3",),
    )
    assert _cells(configuration.subjects()["ratio"]) == [None, None, 5.0, None]
    with pytest.raises(ConfigurationError, match="都已不在表格中"):
        configuration.derive_subject_column_from_results(
            DerivedColumnFormula("gone", "[age]"),
            _aggregated(configuration),
            notify=False,
            rows=("deleted",),
        )
    assert "gone" not in configuration.subjects().columns


def test_rater_assignment_on_rows_fills_only_them(service) -> None:
    configuration, journal = service
    configuration.add_rater_assignment_column(
        "rater", ["ra", "rb"], per_item=1, seed=1, notify=False, rows=("S1", "S3")
    )
    cells = _cells(configuration.subjects()["rater"])
    assert cells[1] is None and cells[3] is None
    assert sorted([cells[0], cells[2]]) == ["ra", "rb"]
    assert _last_entry(configuration, journal).text.splitlines() == [
        "Rater assignment: ra, rb, 1 per row",
        "Random seed: 1",
        "Assigned only the 2 filtered rows (of 4); the other rows were left blank",
    ]


def test_reassigning_new_rows_keeps_the_others_and_evens_out_totals(service) -> None:
    configuration, journal = service
    configuration.add_rater_assignment_column(
        "rater", ["ra", "rb"], per_item=1, seed=1, notify=False, rows=("S1", "S2")
    )
    before = _cells(configuration.subjects()["rater"])[:2]
    # A third rater joins; only the unassigned rows are given out, and the
    # newcomer is served first because the others already have one each.
    configuration.add_rater_assignment_column(
        "rater", ["ra", "rb", "rc"], per_item=1, seed=2, overwrite=True,
        notify=False, rows=("S3", "S4"),
    )
    after = _cells(configuration.subjects()["rater"])
    assert after[:2] == before
    assert after[2] == "rc"
    totals = pd.Series(after).value_counts()
    assert set(totals.index) == {"ra", "rb", "rc"} and totals.max() - totals.min() <= 1
    lines = _last_entry(configuration, journal).text.splitlines()
    assert lines[-2:] == [
        "Replaced the existing column of the same name",
        "Assigned only the 2 filtered rows (of 4); the other rows kept their raters, "
        "and what they were given counted towards the balance",
    ]


def test_python_on_rows_is_journalled_with_the_rows(service) -> None:
    configuration, journal = service
    frame, revision = configuration.python_session_source()
    code = "df['flag'] = 'x'"
    result = run_python_script(
        frame,
        code,
        rules=PythonTableRules.master(),
        rows=SelectedRows(
            ("S1", "S2"),
            FilterExpression(groups=(FilterGroup("g", "all", (FilterCondition("fd", ">", 0.5),)),)),
        ),
    )
    configuration.apply_python_changes(
        result.frame,
        code=code,
        added=result.changes.added,
        modified=result.changes.modified_names,
        expected_revision=revision,
        notify=False,
        rows=result.rows,
    )
    flags = configuration.subjects()["flag"].tolist()
    assert flags[:2] == ["x", "x"] and all(pd.isna(value) for value in flags[2:])
    assert (
        "Ran on only the 2 filtered rows (of 4); other rows: new columns left blank, "
        "changed columns kept their values\nFilter: [fd] > 0.5\nCode:\n"
        in _last_entry(configuration, journal).text
    )
