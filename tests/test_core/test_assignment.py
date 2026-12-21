"""Tests for core.assignment — balanced rater assignment as one list column."""

import pandas as pd
import pytest

from core.assignment import (
    ASSIGNMENT_SEPARATOR,
    assign_rater_column,
    check_rater_names,
    count_assigned,
    parse_rater_names,
)


# ---- assign_rater_column ----

def _cells(column: pd.Series) -> list[list[str]]:
    return [cell.split(ASSIGNMENT_SEPARATOR) for cell in column]


def test_three_raters_hundred_rows_two_each() -> None:
    """The use case: x raters, y rows, z raters per row -> one column."""

    frame = pd.DataFrame({"easyqcid": [f"S{i:03d}" for i in range(100)]})
    column = assign_rater_column(frame, ["ra", "rb", "rc"], 2, seed=1)

    assert column.index.equals(frame.index) and len(column) == 100
    cells = _cells(column)
    assert all(len(cell) == 2 and len(set(cell)) == 2 for cell in cells)
    # Names follow the typed order inside each cell: "ra; rc", never "rc; ra".
    order = {"ra": 0, "rb": 1, "rc": 2}
    assert all([order[n] for n in cell] == sorted(order[n] for n in cell) for cell in cells)
    counts = count_assigned(column, ["ra", "rb", "rc"])
    assert sum(counts.values()) == 200
    assert max(counts.values()) - min(counts.values()) <= 2


def test_one_rater_per_row_is_a_plain_name() -> None:
    frame = pd.DataFrame({"easyqcid": [f"S{i}" for i in range(6)]})
    column = assign_rater_column(frame, ["ra", "rb"], 1, seed=2)
    assert set(column) == {"ra", "rb"}
    assert column.value_counts().to_dict() == {"ra": 3, "rb": 3}


def test_seed_repeats_and_input_is_not_changed() -> None:
    frame = pd.DataFrame({"easyqcid": [f"S{i}" for i in range(30)]}, index=range(10, 40))
    before = frame.copy()
    first = assign_rater_column(frame, ["ra", "rb", "rc"], 2, seed=42)
    second = assign_rater_column(frame, ["ra", "rb", "rc"], 2, seed=42)
    assert first.equals(second)
    assert first.index.equals(frame.index)
    pd.testing.assert_frame_equal(frame, before)


def test_unseeded_runs_differ_eventually() -> None:
    frame = pd.DataFrame({"easyqcid": [f"S{i}" for i in range(40)]})
    runs = {tuple(assign_rater_column(frame, ["ra", "rb", "rc", "rd"], 2)) for _ in range(5)}
    assert len(runs) > 1


def test_prior_counts_even_out_the_total() -> None:
    frame = pd.DataFrame({"easyqcid": [f"N{i}" for i in range(10)]})
    column = assign_rater_column(
        frame, ["ra", "rb", "rc"], 1, seed=3, prior_counts={"ra": 10, "rb": 10, "rc": 0}
    )
    # rc starts 10 behind, so it takes every new row.
    assert set(column) == {"rc"}


def test_strata_balance_within_each_stratum_and_overall() -> None:
    frame = pd.DataFrame(
        {
            "easyqcid": [f"s{i:03d}" for i in range(120)],
            "site": ["A"] * 40 + ["B"] * 40 + ["C"] * 40,
        }
    )
    raters = ["r1", "r2", "r3", "r4"]
    column = assign_rater_column(frame, raters, 2, seed=7, strata="site")
    for site in ("A", "B", "C"):
        counts = count_assigned(column[frame["site"] == site], raters)
        assert max(counts.values()) - min(counts.values()) <= 4
    total = count_assigned(column, raters)
    assert max(total.values()) - min(total.values()) <= 2
    with pytest.raises(ValueError, match="分层列不存在"):
        assign_rater_column(frame, raters, 1, strata="missing")
    frame.loc[[0, 5], "site"] = None
    with pytest.raises(ValueError, match="2 个空值"):
        assign_rater_column(frame, raters, 1, strata="site")


def test_bad_counts_raise() -> None:
    frame = pd.DataFrame({"easyqcid": ["S1"]})
    with pytest.raises(ValueError, match="不能超过评分者数"):
        assign_rater_column(frame, ["ra", "rb"], 3)
    with pytest.raises(ValueError, match=">= 1"):
        assign_rater_column(frame, ["ra"], 0)
    with pytest.raises(ValueError, match="不能为空"):
        assign_rater_column(frame, [], 1)


def test_names_a_contains_filter_would_mix_up_are_refused() -> None:
    assert check_rater_names([" ra ", "rb"]) == ["ra", "rb"]
    with pytest.raises(ValueError, match="是“r10”的一部分"):
        check_rater_names(["r1", "r10"])
    with pytest.raises(ValueError, match="不区分大小写"):
        check_rater_names(["Ann", "ann"])
    with pytest.raises(ValueError, match="质控员写法一致"):
        check_rater_names(["rater a"])
    with pytest.raises(ValueError, match="质控员写法一致"):
        check_rater_names(["张三"])


def test_parse_and_count_helpers() -> None:
    assert parse_rater_names("ra, rb；rc  ra\nrd") == ["ra", "rb", "rc", "rd"]
    counts = count_assigned(["ra; rb", None, float("nan"), "rb", "other"], ["ra", "rb"])
    assert counts == {"ra": 1, "rb": 2}
