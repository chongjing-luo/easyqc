from dataclasses import replace
from io import StringIO

import pandas as pd
import pytest

from core.table_view_service import QcIdentityError, TableViewError, TableViewService
from models.table_view_state import (
    ColumnKind,
    ColumnViewState,
    FilterCondition,
    FilterExpression,
    FilterGroup,
    MAX_FILTER_GROUPS,
    SortRule,
)


def _source() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003", "SUB004"],
            "age": [29, 31, 27, 31],
            "site": ["A", "B", "A", None],
            "passed": [True, False, True, False],
            "score": [3.0, 2.0, 5.0, None],
        }
    )


def _result_frame(service: TableViewService, result) -> pd.DataFrame:
    return service.get_window(result, offset=0, limit=max(1, result.matched_total)).dataframe


def test_default_state_places_easyqcid_first_without_mutating_source_order() -> None:
    source = pd.DataFrame(
        {
            "site": ["A", "B"],
            "easyqcid": ["SUB001", "SUB002"],
            "age": [29, 31],
        }
    )
    original_columns = tuple(source.columns)
    service = TableViewService(source)

    state = service.default_state(page_size=10)
    result = service.apply_state(state)
    window = service.get_window(
        result,
        0,
        10,
        columns=state.columns.visible_columns,
    )

    assert state.columns.order == ("easyqcid", "site", "age")
    assert state.columns.pinned == ("easyqcid",)
    assert tuple(window.dataframe.columns) == ("easyqcid", "site", "age")
    assert tuple(source.columns) == original_columns


def test_apply_filters_complete_source_before_taking_render_window() -> None:
    source = pd.DataFrame(
        {
            "easyqcid": [f"SUB{i:05d}" for i in range(10_001)],
            "marker": ["target" if i == 9_000 else "other" for i in range(10_001)],
        }
    )
    service = TableViewService(source)
    state = service.default_state().with_conditions(
        (FilterCondition(column="marker", operator="==", value="target"),)
    )

    result = service.apply_state(state)
    window = service.get_window(result, offset=0, limit=200)

    assert result.source_total == 10_001
    assert result.matched_total == 1
    assert window.dataframe["easyqcid"].tolist() == ["SUB09000"]


def test_type_aware_filters_and_missing_operators() -> None:
    service = TableViewService(_source())
    state = service.default_state().with_conditions(
        (
            FilterCondition(column="age", operator=">=", value="30"),
            FilterCondition(column="passed", operator="==", value="false"),
            FilterCondition(column="site", operator="notna"),
        )
    )

    result = service.apply_state(state)

    assert _result_frame(service, result)["easyqcid"].tolist() == ["SUB002"]


@pytest.mark.parametrize(
    ("operator", "value", "expected"),
    [
        ("==", True, ["A"]),
        ("==", "false", ["B"]),
        ("!=", True, ["B"]),
        ("!=", False, ["A"]),
        ("in", ("true",), ["A"]),
        ("in", (True, False), ["A", "B"]),
        ("not_in", ("false",), ["A"]),
        ("isna", None, ["C"]),
        ("notna", None, ["A", "B"]),
    ],
)
def test_nullable_csv_boolean_filter_preserves_rows_and_source(
    operator, value, expected,
) -> None:
    source = pd.read_csv(StringIO("easyqcid,flag\nA,True\nB,False\nC,\n"))
    original = source.copy(deep=True)
    assert source["flag"].dtype == object
    service = TableViewService(source)
    result = service.apply_state(service.default_state().with_conditions(
        (FilterCondition("flag", operator, value),)
    ))

    assert _result_frame(service, result)["easyqcid"].tolist() == expected
    assert service.profiles[1].kind == ColumnKind.BOOLEAN
    assert service.profiles[1].nullable
    pd.testing.assert_frame_equal(source, original)


@pytest.mark.parametrize("dtype", [bool, "boolean", object])
def test_boolean_filter_supports_native_nullable_and_object_scalars(dtype) -> None:
    values = [True, False] if dtype is bool else [True, False, pd.NA]
    source = pd.DataFrame({
        "easyqcid": [f"S{i}" for i in range(len(values))],
        "flag": pd.Series(values, dtype=dtype),
    })
    service = TableViewService(source)
    result = service.apply_state(service.default_state().with_conditions(
        (FilterCondition("flag", "==", "true"),)
    ))

    assert service.profiles[1].kind == ColumnKind.BOOLEAN
    assert _result_frame(service, result)["easyqcid"].tolist() == ["S0"]


@pytest.mark.parametrize(
    "values",
    [["True", "False", None], [True, "False", None], [True, 1, None],
     [None, pd.NA, float("nan")], []],
)
def test_object_text_mixed_and_empty_columns_are_not_misclassified_as_boolean(
    values,
) -> None:
    source = pd.DataFrame({
        "easyqcid": [f"S{i}" for i in range(len(values))],
        "flag": pd.Series(values, dtype=object),
    })

    assert TableViewService(source).profiles[1].kind == ColumnKind.TEXT


def test_literal_true_text_still_supports_text_filtering() -> None:
    source = pd.DataFrame({
        "easyqcid": ["A", "B", "C"],
        "flag": ["True", "False", None],
    })
    service = TableViewService(source)
    result = service.apply_state(service.default_state().with_conditions(
        (FilterCondition("flag", "contains", "ru"),)
    ))

    assert _result_frame(service, result)["easyqcid"].tolist() == ["A"]


def test_between_contains_membership_and_missing_are_supported() -> None:
    service = TableViewService(_source())

    between = service.apply_state(
        service.default_state().with_conditions(
            (FilterCondition(column="age", operator="between", value=(28, 31)),)
        )
    )
    contains = service.apply_state(
        service.default_state().with_conditions(
            (FilterCondition(column="easyqcid", operator="contains", value="003"),)
        )
    )
    membership = service.apply_state(
        service.default_state().with_conditions(
            (FilterCondition(column="site", operator="in", value=("A",)),)
        )
    )
    missing = service.apply_state(
        service.default_state().with_conditions(
            (FilterCondition(column="score", operator="isna"),)
        )
    )

    assert _result_frame(service, between)["easyqcid"].tolist() == ["SUB001", "SUB002", "SUB004"]
    assert _result_frame(service, contains)["easyqcid"].tolist() == ["SUB003"]
    assert _result_frame(service, membership)["easyqcid"].tolist() == ["SUB001", "SUB003"]
    assert _result_frame(service, missing)["easyqcid"].tolist() == ["SUB004"]


def test_sort_is_stable_and_window_preserves_source_positions() -> None:
    service = TableViewService(_source())
    state = service.default_state().with_sort_rules(
        (SortRule(column="age", ascending=True),)
    )

    result = service.apply_state(state)
    window = service.get_window(result, offset=1, limit=2)

    assert result.source_positions.tolist() == [2, 0, 1, 3]
    assert window.dataframe["easyqcid"].tolist() == ["SUB001", "SUB002"]
    assert window.source_positions == (0, 1)


def test_position_result_matches_full_frame_oracle_with_non_range_index_and_nulls() -> None:
    source = pd.DataFrame(
        {
            "easyqcid": ["S0", "S1", "S2", "S3", "S4", "S5"],
            "site": ["B", None, "A", "B", None, "B"],
            "score": [2.0, 1.0, 3.0, 2.0, 0.0, 2.0],
            "payload": [f"payload-{index}" for index in range(6)],
        },
        index=[101, 305, 900, 12, 77, 44],
    )
    service = TableViewService(source)
    state = service.default_state().with_sort_rules(
        (SortRule("site", ascending=True), SortRule("score", ascending=False))
    )

    result = service.apply_state(state)
    actual = service.get_window(result, 0, 20).dataframe
    expected = (
        source.assign(_source_position=range(len(source)))
        .sort_values(
            by=["site", "score"],
            ascending=[True, False],
            na_position="last",
            kind="mergesort",
        )
    )

    assert result.source_positions.tolist() == expected["_source_position"].tolist()
    pd.testing.assert_frame_equal(
        actual.reset_index(drop=True),
        expected.drop(columns="_source_position").reset_index(drop=True),
    )


def test_window_materializes_only_requested_columns_and_is_mutation_isolated() -> None:
    service = TableViewService(_source())
    result = service.apply_state(service.default_state())

    window = service.get_window(
        result,
        offset=1,
        limit=2,
        columns=("easyqcid", "score"),
    )

    assert window.dataframe.columns.tolist() == ["easyqcid", "score"]
    assert window.dataframe["easyqcid"].tolist() == ["SUB002", "SUB003"]
    window.dataframe.loc[0, "easyqcid"] = "MUTATED"
    fresh = service.get_window(result, offset=1, limit=2, columns=("easyqcid",))
    assert fresh.dataframe["easyqcid"].tolist() == ["SUB002", "SUB003"]

    with pytest.raises(TableViewError, match="列不存在"):
        service.get_window(result, 0, 2, columns=("missing",))
    with pytest.raises(TableViewError, match="不能重复"):
        service.get_window(result, 0, 2, columns=("easyqcid", "easyqcid"))


def test_result_position_lookup_and_identity_search_use_ordered_source_positions() -> None:
    service = TableViewService(_source())
    state = service.default_state().with_sort_rules((SortRule("age", ascending=True),))
    result = service.apply_state(state)

    assert service.find_result_position(result, source_position=1) == 2
    assert service.find_result_position(result, source_position=999) is None
    assert service.find_identity(result, "SUB002") == 2
    assert service.find_identity(result, "missing") is None
    assert service.validate_qc_identity(result, 2) == "SUB002"


def test_invalid_column_or_operator_fails_loud_without_partial_result() -> None:
    service = TableViewService(_source())

    with pytest.raises(TableViewError, match="列不存在"):
        service.apply_state(
            service.default_state().with_conditions(
                (FilterCondition(column="missing", operator="==", value=1),)
            )
        )
    with pytest.raises(TableViewError, match="不支持"):
        service.apply_state(
            service.default_state().with_conditions(
                (FilterCondition(column="age", operator="contains", value="3"),)
            )
        )


def test_qc_identity_requires_nonblank_unique_easyqcid() -> None:
    valid = TableViewService(_source())
    valid_result = valid.apply_state(valid.default_state())
    assert valid.validate_qc_identity(valid_result, 1) == "SUB002"

    duplicate_source = pd.DataFrame({"easyqcid": ["SUB001", "SUB001"]})
    duplicate_service = TableViewService(duplicate_source)
    duplicate_result = duplicate_service.apply_state(duplicate_service.default_state())
    with pytest.raises(QcIdentityError, match="不唯一"):
        duplicate_service.validate_qc_identity(duplicate_result, 0)

    blank_source = pd.DataFrame({"easyqcid": ["  "]})
    blank_service = TableViewService(blank_source)
    blank_result = blank_service.apply_state(blank_service.default_state())
    with pytest.raises(QcIdentityError, match="为空"):
        blank_service.validate_qc_identity(blank_result, 0)


def test_batch_qc_identity_validation_preserves_order_and_errors() -> None:
    service = TableViewService(_source())
    result = service.apply_state(
        service.default_state().with_sort_rules(
            (SortRule(column="age", ascending=True),)
        )
    )

    assert service.validate_qc_identities(result) == (
        "SUB003",
        "SUB001",
        "SUB002",
        "SUB004",
    )

    duplicate_service = TableViewService(
        pd.DataFrame({"easyqcid": ["SUB001", "SUB001"]})
    )
    duplicate_result = duplicate_service.apply_state(
        duplicate_service.default_state()
    )
    with pytest.raises(QcIdentityError, match="不唯一"):
        duplicate_service.validate_qc_identities(duplicate_result)

    blank_service = TableViewService(pd.DataFrame({"easyqcid": ["SUB001", " "]}))
    blank_result = blank_service.apply_state(blank_service.default_state())
    with pytest.raises(QcIdentityError, match="为空"):
        blank_service.validate_qc_identities(blank_result)

    alternate_service = TableViewService(
        pd.DataFrame(
            {
                "easyqcid": ["SUB001", "SUB002"],
                "image_id": [" IMG001 ", "IMG002"],
            }
        )
    )
    alternate_result = alternate_service.apply_state(
        alternate_service.default_state()
    )
    assert alternate_service.validate_qc_identities(
        alternate_result,
        id_column="image_id",
    ) == ("IMG001", "IMG002")
    with pytest.raises(QcIdentityError, match="缺少"):
        alternate_service.validate_qc_identities(
            alternate_result,
            id_column="missing",
        )


def test_validate_row_key_accepts_unique_composite_and_normalizes_values() -> None:
    source = pd.DataFrame(
        {
            "easyqcid": [" SUB001 ", "SUB001", "SUB001"],
            "module_name": ["Anat", "Anat", "Dwi"],
            "rater": ["r1", "r2", "r1"],
            "score1": ["good", "fair", "pass"],
        }
    )
    service = TableViewService(source)
    result = service.apply_state(
        service.default_state().with_sort_rules((SortRule("rater", ascending=False),))
    )

    assert service.validate_row_key(
        result,
        1,
        ("easyqcid", "module_name", "rater"),
    ) == ("SUB001", "Anat", "r1")


@pytest.mark.parametrize(
    "key_columns, message",
    [
        ((), "不能为空"),
        (("easyqcid", "easyqcid"), "不能重复"),
        (("easyqcid", "missing"), "缺少.*missing"),
    ],
)
def test_validate_row_key_rejects_invalid_key_columns(
    key_columns: tuple[str, ...],
    message: str,
) -> None:
    service = TableViewService(_source())
    result = service.apply_state(service.default_state())

    with pytest.raises(QcIdentityError, match=message):
        service.validate_row_key(result, 0, key_columns)


def test_validate_row_key_rejects_blank_or_duplicate_source_tuple() -> None:
    blank_service = TableViewService(
        pd.DataFrame(
            {
                "easyqcid": ["SUB001"],
                "module_name": ["Anat"],
                "rater": [None],
            }
        )
    )
    blank_result = blank_service.apply_state(blank_service.default_state())
    with pytest.raises(QcIdentityError, match="rater.*为空"):
        blank_service.validate_row_key(
            blank_result,
            0,
            ("easyqcid", "module_name", "rater"),
        )

    duplicate_service = TableViewService(
        pd.DataFrame(
            {
                "easyqcid": ["SUB001", " SUB001 "],
                "module_name": ["Anat", "Anat"],
                "rater": ["r1", "r1"],
            }
        )
    )
    duplicate_result = duplicate_service.apply_state(
        duplicate_service.default_state()
    )
    with pytest.raises(QcIdentityError, match="不唯一"):
        duplicate_service.validate_row_key(
            duplicate_result,
            1,
            ("easyqcid", "module_name", "rater"),
        )


def test_validate_row_key_rejects_invalid_position_and_stale_result() -> None:
    service = TableViewService(_source())
    result = service.apply_state(service.default_state())

    with pytest.raises(QcIdentityError, match="位置已失效"):
        service.validate_row_key(result, result.matched_total, ("easyqcid",))

    stale_result = replace(result, source_total=result.source_total + 1)
    with pytest.raises(TableViewError, match="不匹配"):
        service.validate_row_key(stale_result, 0, ("easyqcid",))


def test_source_dataframe_is_not_mutated_by_view_operations() -> None:
    source = _source()
    original = source.copy(deep=True)
    service = TableViewService(source)
    service.apply_state(
        service.default_state()
        .with_conditions((FilterCondition(column="age", operator=">", value=28),))
        .with_sort_rules((SortRule(column="score", ascending=False),))
    )

    pd.testing.assert_frame_equal(source, original)


def test_easyqcid_layout_must_remain_visible_first_and_pinned() -> None:
    service = TableViewService(_source())
    default = service.default_state()

    for columns in (
        replace(default.columns, hidden=("easyqcid",)),
        replace(default.columns, pinned=()),
        ColumnViewState(
            order=("age", "easyqcid", "site", "passed", "score"),
            pinned=("easyqcid",),
        ),
    ):
        with pytest.raises(TableViewError, match="easyqcid"):
            service.apply_state(replace(default, columns=columns))


def _group(
    group_id: str,
    join: str,
    *conditions: FilterCondition,
) -> FilterGroup:
    return FilterGroup(group_id=group_id, join=join, conditions=conditions)


@pytest.mark.parametrize(
    ("group_join", "expected"),
    [
        ("all", ["SUB002"]),
        ("any", ["SUB001", "SUB002", "SUB003", "SUB004"]),
    ],
)
def test_grouped_filters_apply_join_within_and_across_groups(
    group_join: str, expected: list[str]
) -> None:
    service = TableViewService(_source())
    state = service.default_state().with_filter(
        FilterExpression(
            group_join=group_join,
            groups=(
                _group(
                    "site-or-age",
                    "any",
                    FilterCondition("site", "==", "A", "site-a"),
                    FilterCondition("age", ">=", "31", "age-31"),
                ),
                _group(
                    "failed-with-score",
                    "all",
                    FilterCondition("passed", "==", False, "failed"),
                    FilterCondition("score", "notna", None, "score-present"),
                ),
            ),
        )
    )

    result = service.apply_state(state)

    assert _result_frame(service, result)["easyqcid"].tolist() == expected


def test_grouped_filters_preserve_null_disabled_and_stable_sort_semantics() -> None:
    service = TableViewService(_source())
    state = (
        service.default_state()
        .with_filter(
            FilterExpression(
                group_join="any",
                groups=(
                    _group(
                        "missing",
                        "any",
                        FilterCondition("score", "isna", None, "score-null"),
                        FilterCondition(
                            "age", ">", 100, "disabled-age", enabled=False
                        ),
                    ),
                    _group(
                        "young-known-site",
                        "all",
                        FilterCondition("age", "<", 30, "young"),
                        FilterCondition("site", "notna", None, "site-present"),
                    ),
                ),
            )
        )
        .with_sort_rules((SortRule("age", ascending=True),))
    )

    result = service.apply_state(state)

    assert result.source_positions.tolist() == [2, 0, 3]
    assert _result_frame(service, result)["easyqcid"].tolist() == [
        "SUB003",
        "SUB001",
        "SUB004",
    ]


def test_flat_and_single_all_group_are_semantically_equivalent() -> None:
    service = TableViewService(_source())
    conditions = (
        FilterCondition("age", ">=", "29", "age-29"),
        FilterCondition("site", "notna", None, "known-site"),
    )
    sort_rules = (SortRule("score", ascending=False),)
    flat = service.default_state().with_conditions(conditions).with_sort_rules(sort_rules)
    grouped = (
        service.default_state()
        .with_filter(FilterExpression("all", (_group("legacy", "all", *conditions),)))
        .with_sort_rules(sort_rules)
    )

    flat_result = service.apply_state(flat)
    grouped_result = service.apply_state(grouped)

    assert grouped_result.source_positions.tolist() == flat_result.source_positions.tolist()
    assert grouped_result.state.conditions == flat_result.state.conditions


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        (
            FilterExpression(
                "all",
                (_group("broken-group", "xor", FilterCondition("site", "==", "A", "site-a")),),
            ),
            "broken-group",
        ),
        (
            FilterExpression(
                "all",
                (
                    _group("duplicate-group", "all", FilterCondition("site", "==", "A", "site-a")),
                    _group("duplicate-group", "all", FilterCondition("age", ">", 20, "age-20")),
                ),
            ),
            "duplicate-group",
        ),
        (
            FilterExpression(
                "all",
                (
                    _group(
                        "duplicate-condition-owner",
                        "all",
                        FilterCondition("site", "==", "A", "same-condition"),
                        FilterCondition("age", ">", 20, "same-condition"),
                    ),
                ),
            ),
            "same-condition",
        ),
        (
            FilterExpression(
                "all",
                (FilterGroup(group_id=None, join="all"),),
            ),
            "group_id",
        ),
        (
            FilterExpression(
                "all",
                (
                    _group(
                        "typed-identities",
                        "all",
                        FilterCondition("site", "==", "A", None),
                    ),
                ),
            ),
            "typed-identities.*condition_id",
        ),
    ],
)
def test_invalid_group_state_names_id_and_preserves_prior_result_and_source(
    expression: FilterExpression, message: str
) -> None:
    source = _source()
    original = source.copy(deep=True)
    service = TableViewService(source)
    prior = service.apply_state(service.default_state())
    prior_positions = prior.source_positions.copy()
    candidate = service.default_state().with_filter(expression)

    with pytest.raises(TableViewError, match=message):
        service.apply_state(candidate)

    assert prior.source_positions.tolist() == prior_positions.tolist()
    pd.testing.assert_frame_equal(source, original)
    assert service.apply_state(service.default_state()).source_positions.tolist() == [
        0,
        1,
        2,
        3,
    ]


def test_zero_groups_and_groups_with_only_disabled_conditions_are_no_filter() -> None:
    service = TableViewService(_source())
    empty = service.default_state().with_filter(FilterExpression("all", ()))
    disabled = service.default_state().with_filter(
        FilterExpression(
            "all",
            (
                _group(
                    "disabled-only",
                    "any",
                    FilterCondition("site", "==", "A", "off", enabled=False),
                ),
            ),
        )
    )

    assert service.apply_state(empty).source_positions.tolist() == [0, 1, 2, 3]
    assert service.apply_state(disabled).source_positions.tolist() == [0, 1, 2, 3]


def test_typed_group_collection_is_bounded_before_mask_evaluation() -> None:
    service = TableViewService(_source())
    state = service.default_state().with_filter(
        FilterExpression(
            "all",
            tuple(
                FilterGroup(group_id=f"group-{index}", join="all")
                for index in range(MAX_FILTER_GROUPS + 1)
            ),
        )
    )

    with pytest.raises(TableViewError, match=f"最多包含 {MAX_FILTER_GROUPS}"):
        service.apply_state(state)


# ---- formula conditions (G2) -------------------------------------------------

from core.custom_functions import compile_custom_function, custom_function_registry
from core.table_view_service import (
    filter_condition_columns,
    filter_expression_columns,
    filter_expression_custom_functions,
)
from models.table_view_state import FORMULA_FILTER_OPERATOR


def _formula_expression(*texts: str, enabled: bool = True, extra=()) -> FilterExpression:
    conditions = tuple(
        FilterCondition("", FORMULA_FILTER_OPERATOR, text, f"formula-{index}", enabled)
        for index, text in enumerate(texts, start=1)
    )
    return FilterExpression("all", (FilterGroup("g1", "all", conditions + tuple(extra)),))


def _formula_ids(service: TableViewService, expression: FilterExpression) -> list[str]:
    result = service.apply_state(service.default_state().with_filter(expression))
    return _result_frame(service, result)["easyqcid"].tolist()


def test_formula_condition_keeps_rows_where_the_formula_is_true() -> None:
    service = TableViewService(_source())
    assert _formula_ids(service, _formula_expression('[age] > 28 AND [site] = "A"')) == ["SUB001"]
    # An empty result (missing score) is not a match and not an error.
    assert _formula_ids(service, _formula_expression("[score] > 2")) == ["SUB001", "SUB003"]
    # Formula and ordinary conditions combine like any other conditions.
    extra = (FilterCondition("passed", "==", True, "plain"),)
    assert _formula_ids(service, _formula_expression("[age] < 30", extra=extra)) == ["SUB001", "SUB003"]
    any_groups = FilterExpression(
        "any",
        (
            FilterGroup("g1", "all", (FilterCondition("", "formula", "[age] = 27", "a"),)),
            FilterGroup("g2", "all", (FilterCondition("site", "==", "B", "b"),)),
        ),
    )
    assert _formula_ids(service, any_groups) == ["SUB002", "SUB003"]


def test_formula_condition_is_normalized_to_its_text() -> None:
    service = TableViewService(_source())
    state = service.validate_state(
        service.default_state().with_filter(_formula_expression("  [age] > 28  "))
    )
    (condition,) = state.conditions
    assert (condition.column, condition.operator, condition.value) == ("", "formula", "[age] > 28")


@pytest.mark.parametrize(
    ("formula", "message"),
    [
        ("[age] +", "公式条件无效：公式语法错误"),
        ("[nope] > 1", "公式条件无效：未知列: nope"),
        ("[age]", "公式条件必须得到真或假"),
        ("   ", "公式条件不能为空"),
    ],
)
def test_invalid_formula_conditions_are_reported(formula: str, message: str) -> None:
    service = TableViewService(_source())
    with pytest.raises(TableViewError, match=message.replace("[", r"\[").replace("]", r"\]")):
        service.apply_state(service.default_state().with_filter(_formula_expression(formula)))


def test_formula_row_errors_block_the_filter_and_name_rows() -> None:
    source = _source().assign(raw=["1.5", "x", "2", "y"])
    service = TableViewService(source)
    with pytest.raises(TableViewError) as excinfo:
        service.apply_state(service.default_state().with_filter(_formula_expression("VALUE([raw]) > 1")))
    message = str(excinfo.value)
    assert message.startswith("公式条件有 2 行出错，例如 SUB002：")
    assert "SUB004：" in message and message.endswith("可以用 IFERROR 给出错的行一个结果")
    assert _formula_ids(
        service, _formula_expression("IFERROR(VALUE([raw]) > 1, FALSE)")
    ) == ["SUB001", "SUB003"]


def test_disabled_formula_condition_only_needs_valid_syntax_and_columns() -> None:
    service = TableViewService(_source())
    assert _formula_ids(service, _formula_expression("[age]", enabled=False)) == [
        "SUB001",
        "SUB002",
        "SUB003",
        "SUB004",
    ]
    with pytest.raises(TableViewError, match="nope"):
        service.validate_state(
            service.default_state().with_filter(_formula_expression("[nope] > 1", enabled=False))
        )


def test_formula_condition_uses_custom_functions_and_cache_follows_the_library() -> None:
    custom_function_registry.clear()
    try:
        service = TableViewService(_source())
        custom_function_registry.install(
            [compile_custom_function("def EVEN_AGE(age):\n    return int(age) % 2 == 0")]
        )
        expression = _formula_expression("EVEN_AGE([age]) = FALSE")
        assert _formula_ids(service, expression) == ["SUB001", "SUB002", "SUB003", "SUB004"]
        custom_function_registry.install(
            [compile_custom_function("def EVEN_AGE(age):\n    return int(age) > 30")]
        )
        assert _formula_ids(service, expression) == ["SUB001", "SUB003"]
        assert filter_expression_custom_functions(expression) == ("EVEN_AGE",)
        custom_function_registry.clear()
        with pytest.raises(TableViewError, match="公式条件无效"):
            _formula_ids(service, expression)
        assert filter_expression_custom_functions(expression) == ()
    finally:
        custom_function_registry.clear()


def test_filter_columns_include_formula_references() -> None:
    expression = _formula_expression(
        '[age] > 28 AND [site] = "A"',
        extra=(FilterCondition("score", ">", 1, "plain"),),
    )
    assert filter_expression_columns(expression) == ("age", "site", "score")
    broken = FilterCondition("", "formula", "[age] +", "broken")
    assert filter_condition_columns(broken) is None
    assert filter_condition_columns(FilterCondition("age", ">", 1, "x")) == ("age",)
    assert filter_expression_columns(_formula_expression("[age] +")) == ()


# ---- formula sort (G2) -------------------------------------------------------

from core.table_view_service import sort_rule_columns


def _sorted_ids(service: TableViewService, *rules: SortRule) -> list[str]:
    result = service.apply_state(service.default_state().with_sort_rules(rules))
    return _result_frame(service, result)["easyqcid"].tolist()


def test_formula_sort_orders_by_the_formula_result() -> None:
    source = _source().assign(fd=[0.1, 0.45, None, 0.32])
    service = TableViewService(source)
    assert _sorted_ids(service, SortRule("", True, "ABS([fd] - 0.3)")) == [
        "SUB004",
        "SUB002",
        "SUB001",
        "SUB003",
    ]
    # Formula keys mix with column keys; blanks sort last either way.
    assert _sorted_ids(
        service, SortRule("", False, "[age] > 30"), SortRule("fd", False)
    ) == ["SUB002", "SUB004", "SUB001", "SUB003"]
    state = service.validate_state(
        service.default_state().with_sort_rules((SortRule("", True, "  LEN([site])  "),))
    )
    assert state.sort_rules == (SortRule("", True, "LEN([site])"),)


@pytest.mark.parametrize(
    ("rules", "message"),
    [
        ((SortRule("", True, "   "),), "排序公式不能为空"),
        ((SortRule("", True, "[nope]"),), "排序公式无效：未知列: nope"),
        ((SortRule("", True, "VALUE([site])"),), "排序公式有 3 行出错，例如 SUB001："),
        ((SortRule("", True, 'IF([age] > 30, "old", 1)'),), "排序公式的结果类型不一致（数字、文本）"),
        ((SortRule("", True, "[age]"), SortRule("", False, "[age]")), "多列排序不能重复使用同一个公式"),
    ],
)
def test_invalid_formula_sorts_are_reported(rules, message: str) -> None:
    service = TableViewService(_source())
    with pytest.raises(TableViewError) as excinfo:
        service.apply_state(service.default_state().with_sort_rules(rules))
    assert str(excinfo.value).startswith(message)


def test_sort_rule_columns() -> None:
    assert sort_rule_columns(SortRule("age")) == ("age",)
    assert sort_rule_columns(SortRule("", True, "[age] + LEN([site])")) == ("age", "site")
    assert sort_rule_columns(SortRule("", True, "[age] +")) is None


# --- Lazy column profiles ---------------------------------------------------
# The constructor no longer profiles the columns. ``.profiles`` is computed by
# its first reader (under a lock); ``validate_state`` only needs the kind of
# the columns a condition names.


import threading
import time

from core.module_filter import normalize_module_filter, resolve_module_filter_identities
from models.table_view_state import ColumnProfile


def _profile_frame() -> pd.DataFrame:
    """One column per kind the profiler tells apart; 150 rows (above the limit)."""

    csv = "easyqcid,flag\n" + "".join(
        f"SUB{i:03d},{('True', 'False', '')[i % 3]}\n" for i in range(150)
    )
    return pd.DataFrame(
        {
            "easyqcid": [f"SUB{i:03d}" for i in range(150)],
            "number": pd.Series([1.5, 2.5, None] * 50),
            "flag": pd.array([True, False, None] * 50, dtype="boolean"),
            "text": ["b", "A", None] * 50,
            "csv_flag": pd.read_csv(StringIO(csv))["flag"],
            "date": pd.to_datetime(["2024-01-02", "2024-01-01", None] * 50),
            "category": pd.Categorical(["red", "Blue", None] * 50),
            "many": list(range(150)),
        }
    )


def _one_group(*conditions: FilterCondition) -> FilterExpression:
    return FilterExpression(
        group_join="all",
        groups=(FilterGroup(group_id="g", join="all", conditions=conditions),),
    )


def _count_nunique(monkeypatch) -> list[str]:
    """Record the column of every ``Series.nunique`` call (the costly half of profiling)."""

    calls: list[str] = []
    real = pd.Series.nunique

    def counted(self, *args, **kwargs):
        calls.append(str(self.name))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pd.Series, "nunique", counted)
    return calls


def _park_nunique(monkeypatch) -> tuple[list[str], threading.Event, threading.Event]:
    """Make every ``Series.nunique`` call wait on an event; return calls, entered, release.

    The first profiling call parks while it holds the profile lock, so a
    second reader can be started while the first computation is still running.
    """

    calls: list[str] = []
    entered = threading.Event()
    release = threading.Event()
    real = pd.Series.nunique

    def parked(self, *args, **kwargs):
        calls.append(str(self.name))
        entered.set()
        assert release.wait(5), "the parked profiling call was never released"
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pd.Series, "nunique", parked)
    return calls, entered, release


def test_construction_does_not_profile_columns(monkeypatch) -> None:
    source = _source()
    original = source.copy(deep=True)
    calls = _count_nunique(monkeypatch)
    other_profiling_calls: list[str] = []
    for name in ("isna", "dropna", "drop_duplicates"):
        real = getattr(pd.Series, name)

        def counted(self, _real=real, _name=name, *args, **kwargs):
            other_profiling_calls.append(f"{_name}:{self.name}")
            return _real(self, *args, **kwargs)

        monkeypatch.setattr(pd.Series, name, counted)

    service = TableViewService(source)

    assert calls == []
    assert other_profiling_calls == []
    # Everything else the constructor owns is still built from a detached copy.
    assert service.source_total == 4
    source.loc[0, "age"] = 999
    pd.testing.assert_frame_equal(service.source_frame(), original)
    result = service.apply_state(service.default_state())
    assert service.validate_qc_identity(result, 1) == "SUB002"
    # The first reader pays for the profiles, once; later readers reuse them.
    assert service.profiles[1].kind == ColumnKind.NUMBER
    assert calls == list(original.columns)
    assert service.profiles is service.profiles
    assert calls == list(original.columns)


def test_profiles_keep_kind_nullability_counts_and_value_order() -> None:
    # Pinned from the eager implementation before profiling became lazy.
    profiles = TableViewService(_profile_frame()).profiles

    assert profiles == (
        ColumnProfile("easyqcid", ColumnKind.TEXT, False, 150, ()),
        ColumnProfile("number", ColumnKind.NUMBER, True, 2, (1.5, 2.5)),
        ColumnProfile("flag", ColumnKind.BOOLEAN, True, 2, (False, True)),
        ColumnProfile("text", ColumnKind.TEXT, True, 2, ("A", "b")),
        ColumnProfile("csv_flag", ColumnKind.BOOLEAN, True, 2, (False, True)),
        ColumnProfile(
            "date",
            ColumnKind.DATETIME,
            True,
            2,
            (pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-02")),
        ),
        ColumnProfile("category", ColumnKind.TEXT, True, 2, ("Blue", "red")),
        ColumnProfile("many", ColumnKind.NUMBER, False, 150, ()),
    )


def test_column_conditions_validate_without_profiling_the_table(monkeypatch) -> None:
    source = _profile_frame()
    service = TableViewService(source)
    calls = _count_nunique(monkeypatch)
    state = service.default_state().with_conditions(
        (
            FilterCondition("number", ">=", "1.5"),
            FilterCondition("flag", "==", "false"),
            FilterCondition("category", "in", "Blue,red"),
        )
    )

    normalized = service.validate_state(state)
    assert [(c.operator, c.value) for c in normalized.conditions] == [
        (">=", 1.5),
        ("==", False),
        ("in", ("Blue", "red")),
    ]
    # Only every third row (1, 4, 7, ...) passes all three conditions.
    result = service.apply_state(normalized)
    assert _result_frame(service, result)["easyqcid"].tolist() == [
        f"SUB{i:03d}" for i in range(150) if i % 3 == 1
    ]
    with pytest.raises(TableViewError, match="不支持筛选操作符"):
        service.validate_state(
            service.default_state().with_conditions(
                (FilterCondition("number", "contains", "5"),)
            )
        )
    # No reader asked for the profiles, so nobody computed them: the next
    # ``.profiles`` read still profiles every column exactly once.
    assert calls == []
    assert service.profiles[6].values == ("Blue", "red")
    assert calls == list(source.columns)


def test_simultaneous_first_profile_reads_compute_the_profiles_once(monkeypatch) -> None:
    source = _profile_frame()
    service = TableViewService(source)
    calls, computing, release = _park_nunique(monkeypatch)
    start = threading.Barrier(2)
    results: dict[str, object] = {}
    failures: list[Exception] = []

    def read(reader: str) -> None:
        try:
            start.wait(5)
            results[reader] = service.profiles
        except Exception as exc:
            failures.append(exc)

    # One reader stands for a background ``prepare_*`` warming the profiles,
    # the other for the GUI thread reading them at the same moment.
    background = threading.Thread(target=read, args=("background",))
    gui = threading.Thread(target=read, args=("gui",))
    background.start()
    gui.start()
    assert computing.wait(5)
    # A check-then-compute implementation starts a second computation here.
    deadline = time.monotonic() + 0.2
    while len(calls) < 2 and time.monotonic() < deadline:
        time.sleep(0.001)
    release.set()
    background.join(5)
    gui.join(5)

    assert not background.is_alive() and not gui.is_alive()
    assert failures == []
    assert calls == list(source.columns)
    assert results["gui"] is results["background"]
    assert [profile.name for profile in results["gui"]] == list(source.columns)


def test_module_filter_resolution_keeps_its_results_and_errors(monkeypatch) -> None:
    subjects = pd.DataFrame(
        {
            "easyqcid": ["S1", "S2", "S3", "S4"],
            "site": ["A", "B", "A", None],
            "score": pd.Series([4, 2, 3, None], dtype="Float64"),
            "flag": pd.array([True, False, None, True], dtype="boolean"),
        }
    )
    calls = _count_nunique(monkeypatch)
    legacy = normalize_module_filter(
        {"select_filter": "SELECT * FROM df WHERE site = 'A' and score >= 3"}
    )
    grouped = FilterExpression(
        group_join="any",
        groups=(
            FilterGroup(
                group_id="flag-or-score",
                join="any",
                conditions=(
                    FilterCondition("flag", "==", "false", "c1", True),
                    FilterCondition("score", "<", "3", "c2", True),
                ),
            ),
        ),
    )

    assert resolve_module_filter_identities(subjects, legacy) == ("S1", "S3")
    assert resolve_module_filter_identities(subjects, grouped) == ("S2",)
    assert resolve_module_filter_identities(subjects, FilterExpression()) == (
        "S1",
        "S2",
        "S3",
        "S4",
    )
    with pytest.raises(TableViewError, match="列不存在: nope"):
        resolve_module_filter_identities(
            subjects, _one_group(FilterCondition("nope", "==", "x", "c1", True))
        )
    with pytest.raises(TableViewError, match="不支持筛选操作符"):
        resolve_module_filter_identities(
            subjects, _one_group(FilterCondition("site", ">", "1", "c1", True))
        )
    with pytest.raises(QcIdentityError, match="不唯一"):
        resolve_module_filter_identities(
            subjects.assign(easyqcid=["S1", "S1", "S3", "S4"]), FilterExpression()
        )
    # Resolving a module queue never profiles the projected list.
    assert calls == []


def test_unhashable_column_is_reported_by_every_profile_read() -> None:
    # Profiling left the constructor, so a column that cannot be profiled no
    # longer fails construction. Every ``.profiles`` read still raises and
    # nothing is cached; the rest of the service keeps working.
    source = pd.DataFrame(
        {"easyqcid": ["A", "B", "C"], "site": ["x", "y", "z"], "payload": [[1], [2], [3]]}
    )

    service = TableViewService(source)

    for _ in range(2):
        with pytest.raises(TypeError, match="unhashable"):
            service.profiles
    result = service.apply_state(
        service.default_state().with_conditions((FilterCondition("site", "==", "y"),))
    )
    assert _result_frame(service, result)["easyqcid"].tolist() == ["B"]
