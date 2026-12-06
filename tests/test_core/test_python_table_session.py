from __future__ import annotations

import threading
import time

import numpy as np
import pandas as pd
import pytest

from core.custom_functions import compile_custom_function, custom_function_registry
from core.python_table_session import PythonTableRules, run_python_script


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
