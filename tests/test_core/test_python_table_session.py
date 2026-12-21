from __future__ import annotations

import math
import sys
import threading
import time
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from core.custom_functions import compile_custom_function, custom_function_registry
from core.python_table_session import (
    PythonRunOutcome,
    PythonTableChanges,
    PythonTableRules,
    _cancel_tracer,
    _changed_cells,
    run_python_script,
)


@pytest.fixture(autouse=True)
def _clean_registry():
    custom_function_registry.clear()
    yield
    custom_function_registry.clear()


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["ABC001", "XY002", "ABC003"],
            "age": [29, 31, 27],
            "site": ["a", "b", None],
            "Anat.r1.score1": [1, 2, 3],
        }
    )


MASTER = PythonTableRules.master(frozenset({"Anat.r1.score1"}))


def test_run_captures_output_and_last_expression_on_a_fresh_copy():
    frame = _frame()
    result = run_python_script(frame, "print('rows', len(df))\nconst['ROOT']", rules=MASTER, constants={"ROOT": "/d"})
    assert result.outcome.ok
    assert result.outcome.output == "rows 3\n"
    assert result.outcome.value == "'/d'"
    assert result.changes.empty and not result.applicable
    assert frame.equals(_frame())  # the source is never touched


def test_master_rules_add_and_modify_columns_but_never_write_rating_columns():
    code = (
        "df['site_code'] = df['easyqcid'].str.extract(r'^([A-Z]+)')[0]\n"
        "df.loc[df['age'] > 30, 'age'] = 99\n"
        "df['qc_ok'] = df['Anat.r1.score1'] >= 2"
    )
    result = run_python_script(_frame(), code, rules=MASTER)
    assert result.applicable
    assert result.changes.added == ("site_code", "qc_ok")
    assert result.changes.modified == (("age", 1),)
    assert list(result.frame.columns) == ["easyqcid", "age", "site", "site_code", "qc_ok"]
    assert result.frame["qc_ok"].tolist() == [False, True, True]
    assert result.frame["age"].tolist() == [29, 99, 27]


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("df = df.iloc[:2]", "不能增加或删除行"),
        ("df.loc[0, 'easyqcid'] = 'NEW'", "不能增加或删除行"),
        ("df = df.drop(columns=['site'])", "不能删除或改名已有列：site"),
        ("df['Anat.r1.score1'] = 0", "评分结果列只读"),
        ("df = 3", "必须仍是 pandas DataFrame"),
        ("df['a.b'] = 1", "点号"),
        ("df[5] = 1", "非空文本"),
    ],
)
def test_master_rules_reject_structural_changes(code, message):
    result = run_python_script(_frame(), code, rules=MASTER)
    assert result.outcome.ok
    assert message in result.rule_error
    assert not result.applicable


def test_row_order_is_realigned_by_easyqcid():
    result = run_python_script(
        _frame(),
        "df = df.sort_values('age').reset_index(drop=True)\ndf['rank'] = range(1, 4)",
        rules=MASTER,
    )
    assert result.changes.added == ("rank",) and result.changes.modified == ()
    assert result.frame["easyqcid"].tolist() == ["ABC001", "XY002", "ABC003"]
    assert result.frame["rank"].tolist() == [2, 3, 1]


def test_draft_rules_allow_any_reshaping():
    code = (
        "df = df[df['age'] < 30].drop(columns=['site'])\n"
        "df = df.rename(columns={'age': 'AGE'})\n"
        "df['note'] = 'x'"
    )
    result = run_python_script(_frame(), code, rules=PythonTableRules.draft())
    assert result.applicable
    changes = result.changes
    assert changes.rows_before == 3 and changes.rows_after == 2
    assert set(changes.dropped) == {"site", "age"}
    assert changes.added == ("AGE", "note")
    assert result.frame["easyqcid"].tolist() == ["ABC001", "ABC003"]
    reordered = run_python_script(_frame(), "df = df[['age', 'easyqcid', 'site', 'Anat.r1.score1']]", rules=PythonTableRules.draft())
    assert reordered.applicable and reordered.changes.reordered_columns


def test_results_rules_only_add_columns():
    added = run_python_script(_frame(), "df['flag'] = df['age'] > 28", rules=PythonTableRules.results())
    assert added.applicable and added.changes.added == ("flag",)
    changed = run_python_script(_frame(), "df['age'] = 0", rules=PythonTableRules.results())
    assert "只能增加新列" in changed.rule_error


def test_errors_show_user_frames_and_syntax_errors():
    result = run_python_script(_frame(), "def f():\n    return 1 / 0\nf()", rules=MASTER)
    assert "ZeroDivisionError" in result.outcome.error
    assert "<easyqc-python>" in result.outcome.error
    assert "python_table_session.py" not in result.outcome.error
    assert "SyntaxError" in run_python_script(_frame(), "df[", rules=MASTER).outcome.error
    assert run_python_script(_frame(), "  \n", rules=MASTER).outcome.error == "代码为空"


def test_custom_functions_are_available_by_name():
    custom_function_registry.install(
        [compile_custom_function("def SITE(text):\n    return text[:2]")]
    )
    result = run_python_script(_frame(), "df['s'] = df['easyqcid'].map(SITE)", rules=MASTER)
    assert result.frame["s"].tolist() == ["AB", "XY", "AB"]


def test_missing_values_and_dtype_only_changes_are_detected():
    filled = run_python_script(_frame(), "df['site'] = df['site'].fillna('c')", rules=MASTER)
    assert filled.changes.modified == (("site", 1),)
    retyped = run_python_script(_frame(), "df['age'] = df['age'].astype(float)", rules=MASTER)
    assert retyped.changes.modified == (("age", 0),)
    same = run_python_script(_frame(), "df['site'] = df['site'].copy()", rules=MASTER)
    assert same.changes.empty


def test_stop_interrupts_a_running_loop():
    cancel = threading.Event()
    holder = {}

    def worker():
        holder["result"] = run_python_script(_frame(), "while True:\n    pass", rules=MASTER, cancel_event=cancel)

    thread = threading.Thread(target=worker)
    thread.start()
    time.sleep(0.2)
    cancel.set()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert holder["result"].outcome.cancelled


def test_output_is_bounded():
    result = run_python_script(_frame(), "print('x' * 200_000)", rules=MASTER)
    assert result.outcome.output_truncated
    assert len(result.outcome.output) == 100_000


def test_large_table_change_detection_is_fast():
    frame = pd.DataFrame(
        {"easyqcid": [f"S{i:06d}" for i in range(100_000)], "value": np.arange(100_000)}
    )
    started = time.perf_counter()
    result = run_python_script(
        frame,
        "df['double'] = df['value'] * 2\ndf.loc[::2, 'value'] = -1",
        rules=PythonTableRules.master(),
    )
    assert time.perf_counter() - started < 3.0
    assert result.changes.added == ("double",)
    assert result.changes.modified == (("value", 50_000),)


# H-2: _changed_cells compared every cell in a Python loop. The loop is kept
# here as the reference, so the array comparison has to count exactly the same.


def _reference_changed_cells(before: pd.Series, after: pd.Series) -> int:
    """The per-cell loop that ``_changed_cells`` was before H-2.

    N-3 added ``pd.NaT`` to the missing check: boxing a numpy datetime64 /
    timedelta64 column keeps a NaT as ``NaT``, and ``NaT == NaT`` is False, so
    the loop as it was counted a missing date against itself. The rest is the
    loop verbatim.
    """

    left = before.to_numpy(dtype=object, na_value=None)
    right = after.to_numpy(dtype=object, na_value=None)
    count = 0
    for old, new in zip(left, right):
        old_missing = (
            old is None or old is pd.NaT or (isinstance(old, float) and math.isnan(old))
        )
        new_missing = (
            new is None or new is pd.NaT or (isinstance(new, float) and math.isnan(new))
        )
        if old_missing and new_missing:
            continue
        if old_missing != new_missing:
            count += 1
            continue
        try:
            same = bool(old == new)
        except Exception:  # noqa: BLE001 - exotic objects
            same = old is new
        if not same:
            count += 1
    return count


class _Uncomparable:
    """A cell value whose comparison raises instead of answering."""

    def __eq__(self, other: object) -> bool:
        raise RuntimeError("cannot compare")


def _object_column(values: list) -> pd.Series:
    """An object column whose cells are exactly ``values``, arrays included."""

    cells = np.empty(len(values), dtype=object)
    for position, value in enumerate(values):
        cells[position] = value
    return pd.Series(cells)


def _edited(series: pd.Series, position: int, value: object) -> pd.Series:
    out = series.copy()
    out.iloc[position] = value
    return out


def _column_kinds() -> dict[str, pd.Series]:
    """One five-row column per dtype family."""

    days = ["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04", "2020-01-05"]
    times = pd.Series(pd.to_datetime(days))
    deltas = pd.Series(pd.to_timedelta([1, 2, 3, 4, 5], unit="s"))
    utc = times.dt.tz_localize("UTC")
    return {
        "float": pd.Series([1.5, np.nan, -0.0, np.inf, 3.25]),
        "float32": pd.Series(np.array([1.5, np.nan, -0.0, np.inf, 3.25], dtype="float32")),
        "int": pd.Series([1, 2, 3, 4, 5]),
        "uint8": pd.Series(np.arange(5, dtype="uint8")),
        "bool": pd.Series([True, False, True, True, False]),
        "object text": _object_column(["a", "b", None, "d", "e"]),
        "object python values": _object_column([1, 2.5, True, None, "x"]),
        "object missing kinds": _object_column([None, np.nan, pd.NA, pd.NaT, "x"]),
        "string": pd.Series(["a", "b", None, "d", "e"], dtype="string"),
        "Int64": pd.Series([1, pd.NA, 3, 4, 5], dtype="Int64"),
        "boolean": pd.Series([True, pd.NA, False, True, True], dtype="boolean"),
        "category": pd.Series(["low", "high", "low", None, "high"], dtype="category"),
        "datetime64": times,
        "datetime64 NaT": _edited(times, 1, pd.NaT),
        "datetime64[s]": times.astype("datetime64[s]"),
        "datetime64[s] NaT": _edited(times.astype("datetime64[s]"), 1, pd.NaT),
        "datetime64 all NaT": pd.Series([pd.NaT] * 5, dtype="datetime64[ns]"),
        "datetime64 tz": utc,
        "datetime64 tz NaT": _edited(utc, 1, pd.NaT),
        "timedelta": deltas,
        "timedelta NaT": _edited(deltas, 4, pd.NaT),
        "timedelta[s] NaT": _edited(deltas.astype("timedelta64[s]"), 4, pd.NaT),
        "timedelta all NaT": pd.Series([pd.NaT] * 5, dtype="timedelta64[ns]"),
        "object lists": _object_column([[0, 1], [1, 2], [2, 3], [3, 4], [4, 5]]),
        "object arrays": _object_column([np.arange(i, i + 3) for i in range(5)]),
    }


def _changed_cell_cases() -> list[tuple[str, pd.Series, pd.Series, int]]:
    kinds = _column_kinds()
    arrays = kinds["object arrays"]
    uncomparable = _Uncomparable()
    return [
        ("float unchanged", kinds["float"], kinds["float"].copy(), 0),
        ("float one cell", kinds["float"], _edited(kinds["float"], 3, 0.0), 1),
        ("float NaN filled", kinds["float"], kinds["float"].fillna(0.0), 1),
        ("float -0.0 vs 0.0", pd.Series([-0.0, 1.0]), pd.Series([0.0, 1.0]), 0),
        ("float inf vs -inf", pd.Series([np.inf, 1.0]), pd.Series([-np.inf, 1.0]), 1),
        ("float32 vs float64 same values", kinds["float32"], kinds["float"], 0),
        (
            "float32 vs float64 0.1",
            pd.Series(np.array([0.1, 0.2], dtype="float32")),
            pd.Series([0.1, 0.2]),
            2,
        ),
        ("int unchanged", kinds["int"], kinds["int"].copy(), 0),
        ("int one cell", kinds["int"], _edited(kinds["int"], 0, 9), 1),
        ("int vs float same values", kinds["int"], kinds["int"].astype(float), 0),
        ("int vs float one cell", kinds["int"], pd.Series([1.0, 2.5, 3.0, 4.0, 5.0]), 1),
        ("int vs float above 2**53", pd.Series([2**53 + 1]), pd.Series([float(2**53 + 1)]), 1),
        ("uint8 vs int64", kinds["uint8"], pd.Series(np.arange(5, dtype="int64")), 0),
        ("bool unchanged", kinds["bool"], kinds["bool"].copy(), 0),
        ("bool flipped", kinds["bool"], ~kinds["bool"], 5),
        ("bool vs int", kinds["bool"], kinds["bool"].astype("int64"), 0),
        ("object text unchanged", kinds["object text"], kinds["object text"].copy(), 0),
        ("object text one cell", kinds["object text"], _edited(kinds["object text"], 1, "B"), 1),
        ("object text vs number", _object_column(["1", 2]), _object_column([1, 2]), 1),
        (
            "object int vs bool",
            _object_column([1, 0, 2]),
            _object_column([True, False, True]),
            1,
        ),
        ("object missing kinds both sides", kinds["object missing kinds"], kinds["object missing kinds"].copy(), 0),
        (
            "object missing kinds one side",
            kinds["object missing kinds"],
            _object_column(["z", np.nan, pd.NA, pd.NaT, "x"]),
            1,
        ),
        ("string unchanged", kinds["string"], kinds["string"].copy(), 0),
        ("string one cell", kinds["string"], _edited(kinds["string"], 0, "z"), 1),
        ("string vs object text", kinds["string"], kinds["object text"], 0),
        ("Int64 unchanged", kinds["Int64"], kinds["Int64"].copy(), 0),
        ("Int64 NA filled", kinds["Int64"], kinds["Int64"].fillna(0), 1),
        ("Int64 above 2**53", pd.Series([2**53 + 1], dtype="Int64"), pd.Series([2**53], dtype="Int64"), 1),
        (
            "Int64 above 2**53 with NA",
            pd.Series([2**53 + 1, pd.NA], dtype="Int64"),
            pd.Series([2**53, pd.NA], dtype="Int64"),
            1,
        ),
        ("category unchanged", kinds["category"], kinds["category"].copy(), 0),
        ("category one cell", kinds["category"], _edited(kinds["category"], 0, "high"), 1),
        (
            "category same values, other categories",
            kinds["category"],
            kinds["category"].cat.set_categories(["high", "low", "mid"]),
            0,
        ),
        ("category renamed categories", kinds["category"], kinds["category"].cat.rename_categories(str.upper), 4),
        (
            "category vs object text",
            kinds["category"],
            _object_column(["low", "high", "low", None, "high"]),
            0,
        ),
        ("datetime64 unchanged", kinds["datetime64"], kinds["datetime64"].copy(), 0),
        (
            "datetime64 one cell",
            kinds["datetime64"],
            _edited(kinds["datetime64"], 2, pd.Timestamp("1999-01-01")),
            1,
        ),
        # A NaT in a numpy datetime64 / timedelta64 column stays NaT after boxing
        # and NaT != NaT, so both paths have to treat it as missing (N-3): an
        # untouched column with a NaT reports 0, a NaT against a date reports 1.
        ("datetime64 NaT both sides", kinds["datetime64 NaT"], kinds["datetime64 NaT"].copy(), 0),
        (
            "datetime64 NaT filled",
            kinds["datetime64 NaT"],
            kinds["datetime64 NaT"].fillna(pd.Timestamp("2000-01-01")),
            1,
        ),
        (
            "datetime64 NaT, another cell changed",
            kinds["datetime64 NaT"],
            _edited(kinds["datetime64 NaT"], 3, pd.Timestamp("1999-01-01")),
            1,
        ),
        (
            "datetime64 cell set to NaT",
            kinds["datetime64"],
            _edited(kinds["datetime64"], 2, pd.NaT),
            1,
        ),
        (
            "datetime64 NaT against blanked cell",
            kinds["datetime64 NaT"],
            kinds["datetime64 NaT"].mask(kinds["datetime64 NaT"].index == 3),
            1,
        ),
        (
            "datetime64 all NaT both sides",
            kinds["datetime64 all NaT"],
            kinds["datetime64 all NaT"].copy(),
            0,
        ),
        (
            "datetime64[s] NaT both sides",
            kinds["datetime64[s] NaT"],
            kinds["datetime64[s] NaT"].copy(),
            0,
        ),
        (
            "datetime64 vs object timestamps",
            kinds["datetime64"],
            _object_column(list(kinds["datetime64"])),
            0,
        ),
        ("datetime64[s] vs [ns]", kinds["datetime64"], kinds["datetime64[s]"], 0),
        ("tz-aware unchanged", kinds["datetime64 tz"], kinds["datetime64 tz"].copy(), 0),
        ("tz-aware NaT both sides", kinds["datetime64 tz NaT"], kinds["datetime64 tz NaT"].copy(), 0),
        (
            "tz-aware one cell",
            kinds["datetime64 tz"],
            _edited(kinds["datetime64 tz"], 4, pd.Timestamp("1999-01-01", tz="UTC")),
            1,
        ),
        ("timedelta unchanged", kinds["timedelta"], kinds["timedelta"].copy(), 0),
        ("timedelta one cell", kinds["timedelta"], _edited(kinds["timedelta"], 0, pd.Timedelta(0)), 1),
        ("timedelta NaT both sides", kinds["timedelta NaT"], kinds["timedelta NaT"].copy(), 0),
        (
            "timedelta NaT filled",
            kinds["timedelta NaT"],
            kinds["timedelta NaT"].fillna(pd.Timedelta(0)),
            1,
        ),
        (
            "timedelta cell set to NaT",
            kinds["timedelta"],
            _edited(kinds["timedelta"], 0, pd.NaT),
            1,
        ),
        (
            "timedelta all NaT both sides",
            kinds["timedelta all NaT"],
            kinds["timedelta all NaT"].copy(),
            0,
        ),
        (
            "timedelta[s] NaT both sides",
            kinds["timedelta[s] NaT"],
            kinds["timedelta[s] NaT"].copy(),
            0,
        ),
        ("object lists same objects", kinds["object lists"], kinds["object lists"].copy(), 0),
        (
            "object lists equal, other objects",
            kinds["object lists"],
            _object_column([value.copy() for value in kinds["object lists"]]),
            0,
        ),
        ("object lists one cell", kinds["object lists"], _edited(kinds["object lists"], 3, [3, 5]), 1),
        ("object arrays same objects", arrays, arrays.copy(), 0),
        (
            "object arrays equal, other objects",
            arrays,
            _object_column([value.copy() for value in arrays]),
            5,
        ),
        (
            "object raising comparison",
            _object_column([uncomparable, 1]),
            _object_column([uncomparable, 2]),
            1,
        ),
        ("empty float", pd.Series([], dtype="float64"), pd.Series([], dtype="float64"), 0),
        ("empty object", pd.Series([], dtype=object), pd.Series([], dtype=object), 0),
        ("empty float vs int", pd.Series([], dtype="float64"), pd.Series([], dtype="int64"), 0),
    ]


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        pytest.param(before, after, expected, id=name)
        for name, before, after, expected in _changed_cell_cases()
    ],
)
def test_changed_cells_counts_match_the_per_cell_loop(before, after, expected):
    assert _reference_changed_cells(before, after) == expected
    assert _changed_cells(before, after) == expected


def test_changed_cells_counts_match_the_loop_for_every_pair_of_column_kinds():
    kinds = _column_kinds()
    # A blanked cell changes the dtype of some kinds (int and uint8 become float64).
    columns = {**kinds, **{f"{name}, cell 3 blank": column.mask(column.index == 2) for name, column in kinds.items()}}
    columns["object raising comparison"] = _object_column([_Uncomparable(), _Uncomparable(), 3, 4, 5])
    for before_name, before in columns.items():
        for after_name, after in columns.items():
            assert _changed_cells(before, after) == _reference_changed_cells(before, after), (
                f"{before_name} ({before.dtype}) against {after_name} ({after.dtype})"
            )


def test_changed_cells_counts_array_cells_by_object():
    arrays = _object_column([np.arange(i, i + 3) for i in range(4)])
    copies = _object_column([array.copy() for array in arrays])

    assert _changed_cells(arrays, arrays.copy()) == 0  # the same array objects
    assert _changed_cells(arrays, copies) == 4  # equal values, other objects


_H2_READONLY = "Anat.r1.score1"
_H2_MASTER = PythonTableRules.master(frozenset({_H2_READONLY}))


def _every_dtype_frame() -> pd.DataFrame:
    """A table with one column per dtype family, so every comparison path runs."""

    return pd.DataFrame(
        {
            "easyqcid": ["S1", "S2", "S3", "S4", "S5", "S6"],
            "num": [1.5, np.nan, 3.0, -0.0, np.inf, 2.5],
            "age": [29, 31, 27, 40, 52, 18],
            "flag": [True, False, True, False, True, False],
            "site": ["a", "b", None, "d", "e", "f"],
            "note": pd.Series(["x", "y", None, "z", "x", "y"], dtype="string"),
            "count": pd.Series([1, pd.NA, 3, 4, 5, 6], dtype="Int64"),
            "grade": pd.Series(["low", "high", "low", None, "high", "low"], dtype="category"),
            "visit": pd.Series(
                pd.to_datetime(["2020-01-01", None, "2020-01-03", "2020-01-04", "2020-01-05", "2020-01-06"])
            ),
            "tz": pd.Series(
                pd.to_datetime(["2020-02-01", "2020-02-02", "2020-02-03", None, "2020-02-05", "2020-02-06"], utc=True)
            ),
            "delta": pd.to_timedelta([1, 2, 3, 4, 5, None], unit="s"),
            _H2_READONLY: [1, 2, 3, 4, 5, 6],
        }
    )


# Expected values were recorded from the implementation before H-2 (2026-12-17),
# then updated for N-3: ``visit`` and ``delta`` hold a NaT in a numpy datetime64 /
# timedelta64 column, and the scripts never touch them, so they are not reported.
@pytest.mark.parametrize(
    ("code", "rows", "rule_error", "changes", "scoped_rows", "cells"),
    [
        pytest.param(
            "df['double'] = df['age'] * 2",
            None,
            "",
            PythonTableChanges(added=("double",), modified=(), rows_before=6, rows_after=6),
            None,
            {"double": [58, 62, 54, 80, 104, 36]},
            id="add-only",
        ),
        pytest.param(
            "df.loc[2, 'age'] = 99",
            None,
            "",
            PythonTableChanges(modified=(("age", 1),), rows_before=6, rows_after=6),
            None,
            {"age": [29, 31, 99, 40, 52, 18]},
            id="edit-one-cell",
        ),
        pytest.param(
            f"df['{_H2_READONLY}'] = 0",
            None,
            f"评分结果列只读，不能修改：{_H2_READONLY}",
            None,
            None,
            {},
            id="edit-readonly-column",
        ),
        pytest.param(
            "df['age'] = df['age'].astype(float)",
            None,
            "",
            PythonTableChanges(modified=(("age", 0),), rows_before=6, rows_after=6),
            None,
            {"age": [29.0, 31.0, 27.0, 40.0, 52.0, 18.0]},
            id="retyped-same-values",
        ),
        pytest.param(
            "df.loc[df['age'] > 20, 'age'] = 0\ndf['tag'] = 'x'",
            ("S2", "S4", "S6"),
            "",
            PythonTableChanges(
                added=("tag",),
                modified=(("age", 2),),
                rows_before=6,
                rows_after=6,
            ),
            3,
            {"age": [29, 0, 27, 0, 52, 18], "tag": [np.nan, "x", np.nan, "x", np.nan, "x"]},
            id="scoped-rows",
        ),
    ],
)
def test_run_python_script_changes_for_each_kind_of_script(code, rows, rule_error, changes, scoped_rows, cells):
    result = run_python_script(_every_dtype_frame(), code, rules=_H2_MASTER, rows=rows)

    assert result.outcome.ok and result.outcome.error == ""
    assert result.rule_error == rule_error
    assert result.changes == changes
    assert result.scoped_rows == scoped_rows
    assert result.applicable == bool(cells)
    for name, values in cells.items():
        assert result.frame[name].tolist() == values


# N-3: a NaT in a numpy datetime64 / timedelta64 column made ``_changed_cells``
# count an untouched column as changed, so ``visit`` and ``delta`` turned up in
# every result and a script that changed nothing could still be applied.
@pytest.mark.parametrize(
    "code",
    [
        pytest.param("df['age'] = df['age'] + 0", id="same-values-reassigned"),
        pytest.param("df['visit'] = df['visit'].copy()", id="nat-column-reassigned"),
        pytest.param("found = df['age'].max()", id="df-untouched"),
    ],
)
def test_run_python_script_with_a_nat_column_reports_only_real_changes(code):
    result = run_python_script(_every_dtype_frame(), code, rules=_H2_MASTER)

    assert result.outcome.ok and result.rule_error == ""
    assert result.changes is not None and result.changes.empty
    assert not result.applicable


def test_run_python_script_reports_the_cells_changed_in_a_nat_column():
    code = (
        "df['visit'] = df['visit'].fillna(pd.Timestamp('2001-01-01'))\n"
        "df.loc[3, 'delta'] = pd.Timedelta(0)"
    )
    result = run_python_script(_every_dtype_frame(), code, rules=_H2_MASTER)

    assert result.outcome.ok and result.rule_error == ""
    assert result.applicable
    assert result.changes.modified == (("visit", 1), ("delta", 1))
    assert result.frame["visit"].tolist() == [
        pd.Timestamp("2020-01-01"),
        pd.Timestamp("2001-01-01"),
        pd.Timestamp("2020-01-03"),
        pd.Timestamp("2020-01-04"),
        pd.Timestamp("2020-01-05"),
        pd.Timestamp("2020-01-06"),
    ]
    assert result.frame["delta"].tolist() == [
        pd.Timedelta(seconds=1),
        pd.Timedelta(seconds=2),
        pd.Timedelta(seconds=3),
        pd.Timedelta(0),
        pd.Timedelta(seconds=5),
        pd.NaT,
    ]


def test_add_only_rules_do_not_reject_untouched_nat_columns():
    # ``modified`` drives the "only new columns here" rule: the two untouched
    # NaT columns used to make it reject a script that only adds a column.
    result = run_python_script(
        _every_dtype_frame(), "df['tag'] = 'x'", rules=PythonTableRules.results()
    )

    assert result.outcome.ok and result.rule_error == ""
    assert result.changes == PythonTableChanges(added=("tag",), rows_before=6, rows_after=6)
    assert result.applicable
    assert result.frame["tag"].tolist() == ["x"] * 6


# M-23: the cancel tracer traced only the frames of the script itself. The
# frames of a custom function have the file name "<custom-function NAME>", so
# a loop inside one never saw the Stop flag and Stop could not end the run.

# How long the worker may take to reach the custom function, and to end once
# Stop is pressed. Wide on purpose: the limits only have to fail when the run
# does not end at all, whatever the load on the machine.
_START_LIMIT = 60.0
_STOP_LIMIT = 30.0

_SPIN_WHILE = "def SPIN(x):\n    while True:\n        pass"
_SPIN_FOR = "def SPIN(x):\n    n = 0\n    for i in range(10**9):\n        n += i\n    return n"
_SPIN_EXCEPT = (
    "def SPIN(x):\n"
    "    while True:\n"
    "        try:\n"
    "            len(x)\n"
    "        except Exception:\n"
    "            continue"
)
_SPIN_HELPER = (
    "def SPIN(x):\n"
    "    return _spin(x)\n"
    "\n"
    "\n"
    "def _spin(x):\n"
    "    while True:\n"
    "        pass"
)


def _user_function_on_stack(thread: threading.Thread) -> bool:
    """True while a frame of a custom function is on the thread's stack."""

    frame = sys._current_frames().get(thread.ident)
    while frame is not None:
        if frame.f_code.co_filename.startswith("<custom-function"):
            return True
        frame = frame.f_back
    return False


def _run_in_worker(code: str, cancel: threading.Event, holder: dict, tracer_before=None) -> threading.Thread:
    """Run ``code`` with ``cancel`` as its Stop flag in a daemon thread.

    The thread installs ``tracer_before`` first and records, once the run is
    over, the outcome and the trace function it has left in ``holder``.
    """

    def worker() -> None:
        sys.settrace(tracer_before)
        try:
            holder["outcome"] = run_python_script(_frame(), code, rules=MASTER, cancel_event=cancel).outcome
        finally:
            holder["trace"] = sys.gettrace()
            sys.settrace(None)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    return thread


def _stop_inside_custom_function(
    code: str, *, tracer_before=None
) -> tuple[PythonRunOutcome, object]:
    """Press Stop while ``code`` is inside a custom function that never returns.

    Stop is pressed once the function is on the worker's stack, so it always
    lands inside the function whatever the load on the machine. Returns the
    outcome and the trace function the worker has left after the run.
    """

    cancel = threading.Event()
    holder: dict = {}
    thread = _run_in_worker(code, cancel, holder, tracer_before)
    started = time.monotonic()
    while not _user_function_on_stack(thread):
        assert thread.is_alive(), f"the script ended before the custom function ran: {holder.get('outcome')}"
        assert time.monotonic() - started < _START_LIMIT, "the custom function did not start in time"
        time.sleep(0.02)
    cancel.set()
    thread.join(timeout=_STOP_LIMIT)
    assert not thread.is_alive(), f"the thread is still running {_STOP_LIMIT:.0f} s after Stop"
    return holder["outcome"], holder["trace"]


@pytest.mark.parametrize(
    ("source", "code"),
    [
        pytest.param(_SPIN_WHILE, "df['k'] = df['age'].map(SPIN)", id="while-true"),
        pytest.param(_SPIN_FOR, "df['k'] = df['age'].map(SPIN)", id="for-range"),
        pytest.param(_SPIN_EXCEPT, "df['k'] = df['age'].map(SPIN)", id="except-exception"),
        pytest.param(_SPIN_HELPER, "df['k'] = df['age'].map(SPIN)", id="helper-function"),
        pytest.param(_SPIN_WHILE, "SPIN(df['age'].iloc[0])", id="called-directly"),
    ],
)
def test_stop_interrupts_a_loop_inside_a_custom_function(source, code):
    custom_function_registry.install([compile_custom_function(source)])

    outcome, _trace = _stop_inside_custom_function(code)

    assert outcome.cancelled
    assert outcome.error == ""  # a Stop is not reported as an error of the user's code


def test_an_error_raised_by_a_custom_function_is_reported_as_before():
    custom_function_registry.install([compile_custom_function("def BOOM(x):\n    return 1 / 0")])

    without_stop = run_python_script(_frame(), "df['k'] = df['age'].map(BOOM)", rules=MASTER)
    # Stop available but never pressed: the custom function's frames are traced.
    with_stop = run_python_script(
        _frame(), "df['k'] = df['age'].map(BOOM)", rules=MASTER, cancel_event=threading.Event()
    )

    assert without_stop.outcome == replace(with_stop.outcome, elapsed=without_stop.outcome.elapsed)
    assert not with_stop.outcome.cancelled  # the user's own error is not taken for a Stop
    assert with_stop.outcome.error == (
        "Traceback (most recent call last):\n"
        '  File "<easyqc-python>", line 1, in <module>\n'
        '  File "<custom-function BOOM>", line 2, in BOOM\n'
        "ZeroDivisionError: division by zero"
    )
    assert not with_stop.applicable


def test_an_error_raised_while_stop_unwinds_a_custom_function_is_not_swallowed():
    source = (
        "def CLEAN(x):\n"
        "    try:\n"
        "        while True:\n"
        "            pass\n"
        "    finally:\n"
        "        raise RuntimeError('cleanup failed')"
    )
    custom_function_registry.install([compile_custom_function(source)])

    outcome, _trace = _stop_inside_custom_function("df['k'] = df['age'].map(CLEAN)")

    assert not outcome.cancelled  # the user's own error is shown, not a Stop
    assert outcome.error == (
        "Traceback (most recent call last):\n"
        '  File "<easyqc-python>", line 1, in <module>\n'
        '  File "<custom-function CLEAN>", line 6, in CLEAN\n'
        "RuntimeError: cleanup failed"
    )


def _other_tracer(frame, event, arg):  # noqa: ARG001
    return None


@pytest.mark.parametrize(
    "tracer_before",
    [pytest.param(None, id="no-tracer"), pytest.param(_other_tracer, id="another-tracer")],
)
def test_trace_function_is_restored_after_a_stop_inside_a_custom_function(tracer_before):
    custom_function_registry.install([compile_custom_function(_SPIN_WHILE)])

    outcome, trace_after = _stop_inside_custom_function(
        "df['k'] = df['age'].map(SPIN)", tracer_before=tracer_before
    )

    assert outcome.cancelled
    assert trace_after is tracer_before


@pytest.mark.parametrize(
    "tracer_before",
    [pytest.param(None, id="no-tracer"), pytest.param(_other_tracer, id="another-tracer")],
)
def test_trace_function_is_restored_after_a_run_that_traced_a_custom_function(tracer_before):
    custom_function_registry.install([compile_custom_function("def SITE(text):\n    return text[:2]")])
    holder: dict = {}

    thread = _run_in_worker("df['s'] = df['easyqcid'].map(SITE)", threading.Event(), holder, tracer_before)
    thread.join(timeout=_START_LIMIT)

    assert not thread.is_alive()
    assert holder["outcome"].ok
    assert holder["trace"] is tracer_before


def test_a_thread_runs_scripts_again_after_a_stop_inside_a_custom_function():
    custom_function_registry.install(
        [
            compile_custom_function(_SPIN_WHILE),
            compile_custom_function("def SITE(text):\n    return text[:2]"),
        ]
    )
    cancel = threading.Event()
    holder: dict = {}

    def worker() -> None:
        holder["first"] = run_python_script(
            _frame(), "df['k'] = df['age'].map(SPIN)", rules=MASTER, cancel_event=cancel
        )
        holder["trace_between"] = sys.gettrace()
        holder["second"] = run_python_script(_frame(), "df['s'] = df['easyqcid'].map(SITE)", rules=MASTER)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    started = time.monotonic()
    while not _user_function_on_stack(thread):
        assert thread.is_alive(), f"the first script ended before the custom function ran: {holder}"
        assert time.monotonic() - started < _START_LIMIT, "the custom function did not start in time"
        time.sleep(0.02)
    cancel.set()
    thread.join(timeout=_STOP_LIMIT)

    assert not thread.is_alive(), f"the thread is still running {_STOP_LIMIT:.0f} s after Stop"
    assert holder["first"].outcome.cancelled
    assert holder["trace_between"] is None
    assert holder["second"].outcome.ok
    assert holder["second"].frame["s"].tolist() == ["AB", "XY", "AB"]


@pytest.mark.parametrize(
    ("source", "mode", "code", "column", "values"),
    [
        pytest.param(
            "def SITE(text):\n    return text[:2]",
            "row",
            "df['s'] = df['easyqcid'].map(SITE)",
            "s",
            ["AB", "XY", "AB"],
            id="map",
        ),
        pytest.param(
            "def CODE(text):\n    return _prefix(text) + '!'\n\n\ndef _prefix(text):\n    return text[:1]",
            "row",
            "df['c'] = df['easyqcid'].map(CODE)",
            "c",
            ["A!", "X!", "A!"],
            id="helper-function",
        ),
        pytest.param(
            "def TOTAL(column):\n    return column + 1",
            "column",
            "df['age2'] = TOTAL(df['age'])",
            "age2",
            [30, 32, 28],
            id="column-mode",
        ),
        pytest.param(
            "def DIGITS(text):\n"
            "    total = 0\n"
            "    for ch in text:\n"
            "        if ch.isdigit():\n"
            "            total += int(ch)\n"
            "    return total",
            "row",
            "df['d'] = df['easyqcid'].map(DIGITS)",
            "d",
            [1, 2, 3],
            id="python-loop",
        ),
        pytest.param(
            "def SITE(text):\n    return text[:2]",
            "row",
            "df['s2'] = [SITE(v) for v in df['easyqcid']]",
            "s2",
            ["AB", "XY", "AB"],
            id="comprehension",
        ),
    ],
)
def test_custom_functions_give_the_same_result_with_stop_available(source, mode, code, column, values):
    custom_function_registry.install([compile_custom_function(source, mode=mode)])

    without = run_python_script(_frame(), code, rules=MASTER)
    # Stop available but never pressed: the custom function's frames are traced.
    with_stop = run_python_script(_frame(), code, rules=MASTER, cancel_event=threading.Event())

    assert without.outcome.ok and with_stop.outcome.ok
    assert replace(without.outcome, elapsed=0.0) == replace(with_stop.outcome, elapsed=0.0)
    assert without.changes == with_stop.changes
    assert with_stop.frame is not None and without.frame is not None
    assert with_stop.frame[column].tolist() == values
    assert with_stop.frame[column].dtype == without.frame[column].dtype


def _frame_of(filename: str):
    """A frame of code compiled under ``filename``; the tracer reads nothing else."""

    namespace: dict = {}
    exec(compile("import sys\nframe = sys._getframe()", filename, "exec"), namespace)  # noqa: S102
    return namespace["frame"]


@pytest.mark.parametrize(
    "filename",
    [
        pytest.param(pd.Series.map.__code__.co_filename, id="pandas"),
        pytest.param(__file__, id="this-file"),
        pytest.param("core/custom_functions.py", id="a-name-that-only-looks-similar"),
    ],
)
def test_cancel_tracer_does_not_trace_frames_that_are_not_user_code(filename):
    tracer = _cancel_tracer(threading.Event())

    assert tracer(_frame_of(filename), "call", None) is None


def test_without_a_cancel_event_no_trace_function_is_installed():
    seen: list = []

    run_python_script(
        _frame(),
        "import sys\nconst['seen'].append(sys.gettrace())",
        rules=MASTER,
        constants={"seen": seen},
    )

    assert seen == [None]
