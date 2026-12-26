from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd
import pytest

from core.custom_functions import (
    CustomFunction,
    CustomFunctionError,
    compile_custom_function,
    custom_function_registry,
)
from core.formula_engine import FormulaEngine
from core.formula_parser import FormulaParser, FormulaValidationError
from core.template_service import TemplateService, TemplateServiceError


SITE = '''
def SITE(text):
    """从 easyqcid 开头取站点字母

    第二段说明不会显示。
    """
    m = re.match(r"^([A-Z]+)", text)
    if m is None:
        raise ValueError("没有站点字母")
    return m.group(1)
'''

ZSCORE = '''
def ZSCORE_BY(value, group):
    g = value.groupby(group)
    return (value - g.transform("mean")) / g.transform("std")
'''


@pytest.fixture(autouse=True)
def _clean_registry():
    custom_function_registry.clear()
    yield
    custom_function_registry.clear()


@pytest.fixture
def frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["ABC1", "XY2", "ABC3", "007", None],
            "fd": [0.1, 0.2, 0.3, 0.4, 0.5],
            "site": ["a", "b", "a", "b", "a"],
            "n": [1, 2, 3, 4, 5],
        }
    )


def _install(*definitions: tuple[str, str]) -> None:
    custom_function_registry.install(
        compile_custom_function(source, mode=mode) for source, mode in definitions
    )


# ---- compilation ---------------------------------------------------------


def test_compile_reads_name_parameters_and_docstring():
    function = compile_custom_function(SITE)
    assert function.name == "SITE"
    assert function.parameters == ("text",)
    assert (function.min_args, function.max_args) == (1, 1)
    assert function.description == "从 easyqcid 开头取站点字母"
    assert function.signature == "SITE(text)"
    spec = function.spec()
    assert spec.category == "custom" and spec.example == "SITE(text)"

    helper = compile_custom_function(
        "def _clean(x):\n    return x.strip()\n\n"
        "def PAD(text, width=3, *rest):\n    return _clean(text).zfill(width)\n"
    )
    assert helper.name == "PAD"
    assert (helper.min_args, helper.max_args, helper.variadic) == (1, 16, True)
    assert helper.signature == "PAD(text, [width], …)"
    assert helper.function(" 7 ") == "007"


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("def SITE(:\n    pass", "语法错误"),
        ("def site(x):\n    return x", "没有找到函数"),
        ("def A(x):\n    return x\ndef B(x):\n    return x", "只能有一个"),
        ("def UPPER(x):\n    return x", "重名"),
        ("def AND(x):\n    return x", "重名"),
        ("def F(x, **kw):\n    return x", "kwargs"),
        ("def F(x, *, y):\n    return x", "仅限关键字"),
        ("raise RuntimeError('boom')\ndef F(x):\n    return x", "定义 F 时出错: RuntimeError: boom"),
        ("def F(" + ", ".join(f"a{i}" for i in range(17)) + "):\n    return 1", "不能超过 16"),
        ("   ", "不能为空"),
    ],
)
def test_compile_rejects_unusable_definitions(source, message):
    with pytest.raises(CustomFunctionError, match=message):
        compile_custom_function(source)


def test_compile_rejects_unknown_mode():
    with pytest.raises(CustomFunctionError, match="计算方式"):
        compile_custom_function(SITE, mode="batch")


# ---- parser and catalog ----------------------------------------------------


def test_parser_accepts_custom_names_only_while_installed():
    parser = FormulaParser()
    with pytest.raises(FormulaValidationError, match="未知函数: SITE"):
        parser.parse("SITE([easyqcid])")
    _install((SITE, "row"))
    assert parser.parse("site([easyqcid])").root.value == "SITE"
    names = [spec.name for spec in FormulaEngine.function_catalog()]
    assert names[-1] == "SITE" and names.index("SITE") > names.index("VALUE")
    custom_function_registry.clear()
    with pytest.raises(FormulaValidationError, match="未知函数"):
        parser.parse("SITE([easyqcid])")


@pytest.mark.parametrize("name", ["AND", "OR", "or"])
def test_and_or_written_as_in_excel_say_how_to_write_them(name):
    with pytest.raises(FormulaValidationError, match=f"{name.upper()} 写在两个条件中间"):
        FormulaParser().parse(f"{name}([a] = 1, [b] = 2)")
    FormulaParser().parse(f"([a] = 1) {name} [b] = 2")


def test_wrong_argument_count_is_reported(frame):
    _install((SITE, "row"))
    with pytest.raises(FormulaValidationError, match="SITE 参数数量必须是 1"):
        FormulaEngine().evaluate(frame, 'SITE([easyqcid], "x")')


# ---- row mode -------------------------------------------------------------


def test_row_mode_skips_empty_values_and_marks_row_errors(frame):
    _install((SITE, "row"))
    engine = FormulaEngine()
    result = engine.evaluate(frame, "SITE([easyqcid])")
    assert result.values.tolist()[:3] == ["ABC", "XY", "ABC"]
    assert result.values.isna().tolist() == [False, False, False, True, True]
    assert result.errors.tolist()[3] == "SITE: ValueError: 没有站点字母"
    assert pd.isna(result.errors.iloc[4])
    assert str(result.values.dtype) == "string"
    wrapped = engine.evaluate(frame, 'UPPER(IFERROR(SITE([easyqcid]), "none"))')
    assert wrapped.values.tolist()[:4] == ["ABC", "XY", "ABC", "NONE"]
    assert not wrapped.has_errors


def _record_calls(name: str, arity: int) -> list[tuple]:
    """Install a row-mode stand-in that notes each call and returns text."""

    calls: list[tuple] = []

    def stand_in(*values):
        calls.append(values)
        return str(values[0])

    custom_function_registry.install(
        [
            CustomFunction(
                name=name,
                source="",
                mode="row",
                parameters=tuple(f"a{number}" for number in range(arity)),
                min_args=arity,
                max_args=arity,
                variadic=False,
                description="",
                function=stand_in,
            )
        ]
    )
    return calls


@pytest.mark.parametrize(
    ("column", "expected_values"),
    (
        (
            pd.Series(
                [pd.Timestamp("2026-01-02"), pd.NaT, pd.Timestamp("2026-02-03")],
                index=[3, 5, 8],
                dtype="datetime64[ns]",
            ),
            ["2026-01-02 00:00:00", pd.NA, "2026-02-03 00:00:00"],
        ),
        (
            pd.Series(
                [pd.Timedelta("1D"), pd.NaT, pd.Timedelta("2D")],
                index=[3, 5, 8],
                dtype="timedelta64[ns]",
            ),
            ["1 days 00:00:00", pd.NA, "2 days 00:00:00"],
        ),
    ),
    ids=("datetime", "timedelta"),
)
def test_row_mode_skips_nat_without_calling_the_function(column, expected_values):
    calls = _record_calls("SEEN", 1)

    result = FormulaEngine().evaluate(pd.DataFrame({"value": column}), "SEEN([value])")

    assert calls == [(column.iloc[0],), (column.iloc[2],)]
    assert result.values.tolist() == expected_values
    assert result.values.index.tolist() == [3, 5, 8]
    assert str(result.values.dtype) == "string"
    assert result.errors.isna().all()
    assert not result.has_errors


def test_row_mode_leaves_an_all_nat_column_empty():
    calls = _record_calls("SEEN", 1)
    frame = pd.DataFrame({"day": pd.Series([pd.NaT, pd.NaT], dtype="datetime64[ns]")})

    result = FormulaEngine().evaluate(frame, "SEEN([day])")

    assert calls == []
    assert result.values.isna().tolist() == [True, True]
    assert str(result.values.dtype) == "string"
    assert result.errors.isna().all()


@pytest.mark.parametrize(
    ("formula", "expected_calls", "expected_values"),
    (
        (
            "PAIR([day], [label])",
            [(pd.Timestamp("2026-01-02"), "a"), (pd.Timestamp("2026-02-03"), "c")],
            ["2026-01-02 00:00:00", pd.NA, "2026-02-03 00:00:00"],
        ),
        (
            "PAIR([label], [day])",
            [("a", pd.Timestamp("2026-01-02")), ("c", pd.Timestamp("2026-02-03"))],
            ["a", pd.NA, "c"],
        ),
    ),
    ids=("day-first", "label-first"),
)
def test_row_mode_skips_the_row_when_only_one_argument_is_nat(
    formula, expected_calls, expected_values
):
    calls = _record_calls("PAIR", 2)
    frame = pd.DataFrame(
        {
            "day": pd.Series(
                [pd.Timestamp("2026-01-02"), pd.NaT, pd.Timestamp("2026-02-03")],
                index=[3, 5, 8],
                dtype="datetime64[ns]",
            ),
            "label": ["a", "b", "c"],
        },
        index=[3, 5, 8],
    )

    result = FormulaEngine().evaluate(frame, formula)

    assert calls == expected_calls
    assert result.values.tolist() == expected_values
    assert result.values.index.tolist() == [3, 5, 8]
    assert result.errors.isna().all()
    assert not result.has_errors


@pytest.mark.parametrize(
    "column",
    (
        pd.Series([1.5, np.nan, 2.5], dtype="float64"),
        pd.Series(["a", None, "c"], dtype=object),
        pd.Series(["a", pd.NA, "c"], dtype="string"),
        pd.Series([1, pd.NA, 3], dtype="Int64"),
    ),
    ids=("float-nan", "object-none", "string-na", "int64-na"),
)
def test_row_mode_still_skips_nan_none_and_nullable_na_cells(column):
    calls = _record_calls("SEEN", 1)

    result = FormulaEngine().evaluate(pd.DataFrame({"value": column}), "SEEN([value])")

    assert calls == [(column.iloc[0],), (column.iloc[2],)]
    assert result.values.tolist() == [str(column.iloc[0]), pd.NA, str(column.iloc[2])]
    assert str(result.values.dtype) == "string"
    assert result.errors.isna().all()


@pytest.mark.parametrize(
    "column",
    (
        pd.Series(["", "a", ""], dtype=object),
        pd.Series(["", "a", ""], dtype="string"),
        pd.Series([0, 1, 0], dtype="int64"),
        pd.Series([False, True, False], dtype="bool"),
    ),
    ids=("empty-text", "empty-string-dtype", "zero", "false"),
)
def test_row_mode_passes_empty_text_zero_and_false_to_the_function(column):
    calls = _record_calls("SEEN", 1)

    result = FormulaEngine().evaluate(pd.DataFrame({"value": column}), "SEEN([value])")

    assert calls == [(column.iloc[0],), (column.iloc[1],), (column.iloc[2],)]
    assert result.values.tolist() == [str(value) for value in column.tolist()]
    assert result.errors.isna().all()


def test_row_mode_result_types_and_literal_arguments(frame):
    _install(
        ("def TWICE(x, k=2):\n    return x * k", "row"),
        ("def BIG(x, limit):\n    return x > limit", "row"),
        ("def HALF(x):\n    return x / 2", "row"),
        ("def BAD(x):\n    return [x]", "row"),
    )
    engine = FormulaEngine()
    assert str(engine.evaluate(frame, "TWICE([n])").values.dtype) == "Int64"
    assert engine.evaluate(frame, "TWICE([n], 3)").values.tolist() == [3, 6, 9, 12, 15]
    big = engine.evaluate(frame, "BIG([n], 2)")
    assert str(big.values.dtype) == "boolean"
    assert big.values.tolist() == [False, False, True, True, True]
    half = engine.evaluate(frame, "HALF([n]) + 1")
    assert half.values.tolist() == [1.5, 2.0, 2.5, 3.0, 3.5]
    bad = engine.evaluate(frame, "BAD([n])")
    assert bad.errors.iloc[0] == "BAD: TypeError: 返回值类型不支持: list"


# ---- column mode ----------------------------------------------------------


def test_column_mode_receives_series_and_returns_aligned_values(frame):
    _install((ZSCORE, "column"))
    result = FormulaEngine().evaluate(frame, "ZSCORE_BY([fd], [site])")
    assert str(result.values.dtype) == "Float64"
    values = [round(v, 4) for v in result.values.tolist()]
    assert values == [-1.0, -0.7071, 0.0, 0.7071, 1.0]


def test_column_mode_scalars_lengths_and_errors(frame):
    _install(
        ("def RANK_IN(value, ascending):\n    return value.rank(ascending=ascending)", "column"),
        ("def CONST(value):\n    return 'x'", "column"),
        ("def SHORT(value):\n    return value.iloc[:2]", "column"),
        ("def BOOM(value):\n    raise KeyError('nope')", "column"),
        ("def TABLE(value):\n    return value.to_frame()", "column"),
        ("def ARR(value):\n    return np.arange(len(value))", "column"),
    )
    engine = FormulaEngine()
    assert engine.evaluate(frame, "RANK_IN([n], FALSE)").values.tolist() == [5, 4, 3, 2, 1]
    assert engine.evaluate(frame, "CONST([n])").values.tolist() == ["x"] * 5
    assert engine.evaluate(frame, "ARR([n])").values.tolist() == [0, 1, 2, 3, 4]
    with pytest.raises(FormulaValidationError, match="返回了 2 行"):
        engine.evaluate(frame, "SHORT([n])")
    with pytest.raises(FormulaValidationError, match="BOOM: KeyError"):
        engine.evaluate(frame, "BOOM([n])")
    with pytest.raises(FormulaValidationError, match="不能返回表格"):
        engine.evaluate(frame, "TABLE([n])")


def test_column_mode_refuses_a_series_that_is_not_aligned_by_index(frame):
    # Same length but other labels: taking the values by position would put
    # them on the wrong rows without any sign. Both indexes here are
    # RangeIndex objects, but neither is a new 0..k-1 one.
    _install(
        ("def REVERSED(value):\n    return value.iloc[::-1]", "column"),
        ("def SHIFTED(value):\n    return value.set_axis(value.index + 100)", "column"),
        ("def HEAD(value):\n    return value.iloc[:2]", "column"),
        ("def DOUBLED(value):\n    return value * 2", "column"),
    )
    engine = FormulaEngine()
    for name in ("REVERSED", "SHIFTED"):
        with pytest.raises(FormulaValidationError) as raised:
            engine.evaluate(frame, f"{name}([n])")
        assert str(raised.value) == f"自定义函数 {name} 返回的序列要与输入的列一一对应（索引相同）"
    with pytest.raises(FormulaValidationError) as raised:
        engine.evaluate(frame, "HEAD([n])")
    assert str(raised.value) == "自定义函数 HEAD 返回了 2 行，表格有 5 行"
    assert engine.evaluate(frame, "DOUBLED([n])").values.tolist() == [2, 4, 6, 8, 10]


def test_column_mode_takes_a_rebuilt_range_index_by_position(frame):
    # Rows picked by a filter reach the function with their old labels
    # (frame.loc[mask]); a function that rebuilds its result cannot know them
    # and comes back with a new RangeIndex.
    _install(
        ("def RESET(value):\n    return value.reset_index(drop=True) * 2", "column"),
        ("def REVERSED(value):\n    return value.iloc[::-1]", "column"),
    )
    rows = frame.loc[[4, 1, 3]]
    engine = FormulaEngine()

    result = engine.evaluate(rows, "RESET([n])")

    assert result.values.index.tolist() == [4, 1, 3]
    assert result.values.tolist() == [10, 4, 8]
    # Labels that were moved around are no new RangeIndex and stay refused.
    assert not isinstance(rows["n"].iloc[::-1].index, pd.RangeIndex)
    with pytest.raises(FormulaValidationError) as raised:
        engine.evaluate(rows, "REVERSED([n])")
    assert str(raised.value) == "自定义函数 REVERSED 返回的序列要与输入的列一一对应（索引相同）"


def test_column_mode_still_refuses_a_range_index_of_another_length(frame):
    _install(
        ("def HEAD(value):\n    return value.iloc[:2].reset_index(drop=True)", "column"),
    )

    with pytest.raises(FormulaValidationError) as raised:
        FormulaEngine().evaluate(frame, "HEAD([n])")

    assert str(raised.value) == "自定义函数 HEAD 返回了 2 行，表格有 5 行"


def test_column_mode_sees_blank_for_rows_with_upstream_errors(frame):
    _install(
        (SITE, "row"),
        ("def FILLED(value):\n    return value.fillna('?')", "column"),
    )
    result = FormulaEngine().evaluate(frame, "FILLED(SITE([easyqcid]))")
    assert result.values.tolist()[:3] == ["ABC", "XY", "ABC"]
    assert result.errors.iloc[3] == "SITE: ValueError: 没有站点字母"
    assert result.values.iloc[4] == "?"


def test_row_mode_is_fast_enough_for_large_tables():
    _install((SITE, "row"))
    big = pd.DataFrame({"easyqcid": [f"AB{i:06d}" for i in range(100_000)]})
    started = time.perf_counter()
    result = FormulaEngine().evaluate(big, "SITE([easyqcid])")
    assert time.perf_counter() - started < 3.0
    assert result.values.iloc[-1] == "AB" and not result.has_errors


# ---- storage --------------------------------------------------------------


def test_template_service_stores_edits_and_activates_functions(tmp_path):
    service = TemplateService(tmp_path)
    assert service.custom_function_entries() == ()
    saved = service.save_custom_function(SITE)
    assert saved.name == "SITE"
    service.save_custom_function(ZSCORE, mode="column")
    payload = json.loads((tmp_path / "custom_functions.json").read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert [(f["name"], f["mode"]) for f in payload["functions"]] == [("SITE", "row"), ("ZSCORE_BY", "column")]

    with pytest.raises(TemplateServiceError, match="已存在"):
        service.save_custom_function(SITE)
    with pytest.raises(TemplateServiceError, match="没有找到函数"):
        service.save_custom_function("def lower(x):\n    return x")

    renamed = service.save_custom_function(SITE.replace("def SITE", "def SITE_CODE"), old_name="SITE")
    assert renamed.name == "SITE_CODE"
    assert [e.name for e in service.custom_function_entries()] == ["SITE_CODE", "ZSCORE_BY"]

    assert service.activate_custom_functions() == {}
    assert custom_function_registry.names() == {"SITE_CODE", "ZSCORE_BY"}
    assert service.delete_custom_function("SITE_CODE") is True
    assert service.delete_custom_function("SITE_CODE") is False
    assert service.activate_custom_functions() == {}
    assert custom_function_registry.names() == {"ZSCORE_BY"}


def test_activation_reports_broken_definitions_and_keeps_the_rest(tmp_path):
    (tmp_path / "custom_functions.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "functions": [
                    {"name": "GOOD", "mode": "row", "source": "def GOOD(x):\n    return x"},
                    {"name": "BROKEN", "mode": "row", "source": "import not_a_module\ndef BROKEN(x):\n    return x"},
                    {"name": "OTHER", "mode": "row", "source": "def RENAMED(x):\n    return x"},
                ],
            }
        ),
        encoding="utf-8",
    )
    failures = TemplateService(tmp_path).activate_custom_functions()
    assert set(failures) == {"BROKEN", "OTHER"}
    assert "ModuleNotFoundError" in failures["BROKEN"]
    assert custom_function_registry.names() == {"GOOD"}


def test_corrupt_library_clears_registry_and_is_reported(tmp_path):
    _install((SITE, "row"))
    (tmp_path / "custom_functions.json").write_text('{"schema_version": 1, "functions": {}}', encoding="utf-8")
    failures = TemplateService(tmp_path).activate_custom_functions()
    assert "must be a list" in failures[""]
    assert custom_function_registry.names() == frozenset()


def test_export_and_import_share_functions_between_installations(tmp_path):
    source = TemplateService(tmp_path / "a")
    source.save_custom_function(SITE)
    source.save_custom_function(ZSCORE, mode="column")
    exported = source.export_custom_functions(tmp_path / "share.json", ("ZSCORE_BY",))
    assert [e.name for e in source.read_custom_function_file(exported)] == ["ZSCORE_BY"]
    source.export_custom_functions(tmp_path / "all.json")

    target = TemplateService(tmp_path / "b")
    target.save_custom_function(SITE.replace("站点", "旧"))
    imported, skipped = target.import_custom_functions(tmp_path / "all.json")
    assert imported == ("ZSCORE_BY",) and skipped == ("SITE",)
    assert "旧" in target.custom_function_entries()[0].source
    imported, skipped = target.import_custom_functions(tmp_path / "all.json", replace=True)
    assert imported == ("SITE", "ZSCORE_BY") and skipped == ()
    assert "站点" in target.custom_function_entries()[0].source

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schema_version": 1, "functions": [{"name": "X", "mode": "row", "source": "def X(:"}]}), encoding="utf-8")
    with pytest.raises(TemplateServiceError, match="X: Python 语法错误"):
        target.import_custom_functions(bad)
    with pytest.raises(TemplateServiceError, match="没有可导出"):
        TemplateService(tmp_path / "empty").export_custom_functions(tmp_path / "none.json")


# ---- notes ----------------------------------------------------------------


def test_custom_function_note_overrides_docstring_in_formula_help(tmp_path):
    service = TemplateService(tmp_path)
    saved = service.save_custom_function(SITE, note="  我们项目的站点编码规则  ")
    assert saved.note == "我们项目的站点编码规则"
    assert saved.spec().description_zh == "我们项目的站点编码规则"
    assert service.custom_function_entries()[0].note == "我们项目的站点编码规则"
    plain = service.save_custom_function(ZSCORE, mode="column")
    assert plain.note == "" and plain.spec().description_zh == "自定义函数"
    service.activate_custom_functions()
    site = [s for s in FormulaEngine.function_catalog() if s.name == "SITE"][0]
    assert site.description_zh == "我们项目的站点编码规则"


def test_builtin_notes_are_saved_installed_and_preserved(tmp_path):
    service = TemplateService(tmp_path)
    assert service.set_builtin_function_note("VALUE", " 带单位的请用 TONUMBER ") == "带单位的请用 TONUMBER"
    service.save_custom_function(SITE, note="站点")
    assert service.builtin_function_notes() == {"VALUE": "带单位的请用 TONUMBER"}
    service.set_builtin_function_note("UPPER", "统一大写")
    assert [e.note for e in service.custom_function_entries()] == ["站点"]
    service.activate_custom_functions()
    assert custom_function_registry.builtin_note("VALUE") == "带单位的请用 TONUMBER"
    assert custom_function_registry.builtin_note("LOWER") == ""

    service.set_builtin_function_note("UPPER", "  ")
    assert service.builtin_function_notes() == {"VALUE": "带单位的请用 TONUMBER"}
    with pytest.raises(TemplateServiceError, match="不是内置函数"):
        service.set_builtin_function_note("SITE", "x")
    with pytest.raises(TemplateServiceError, match="不超过|不能超过"):
        service.set_builtin_function_note("VALUE", "x" * 1001)

    service.delete_custom_function("SITE")
    assert service.builtin_function_notes() == {"VALUE": "带单位的请用 TONUMBER"}
    payload = json.loads((tmp_path / "custom_functions.json").read_text(encoding="utf-8"))
    assert payload["builtin_notes"] == {"VALUE": "带单位的请用 TONUMBER"}


def test_export_carries_custom_notes_but_not_builtin_notes(tmp_path):
    source = TemplateService(tmp_path / "a")
    source.save_custom_function(SITE, note="站点")
    source.set_builtin_function_note("VALUE", "本机备注")
    exported = source.export_custom_functions(tmp_path / "share.json")
    payload = json.loads(exported.read_text(encoding="utf-8"))
    assert "builtin_notes" not in payload
    target = TemplateService(tmp_path / "b")
    target.import_custom_functions(exported)
    assert target.custom_function_entries()[0].note == "站点"
    assert target.builtin_function_notes() == {}
