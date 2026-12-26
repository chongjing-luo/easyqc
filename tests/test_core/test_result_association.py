"""Result links: two filtered groups of the results table, joined by column pairs.

One source may feed many targets; a target takes at most one source unless the
rule has a discriminator column; a row never matches itself; values are the
source's own.
"""

from copy import deepcopy
from dataclasses import replace
import re
from time import perf_counter
import tracemalloc

import pandas as pd
import pytest

from core.result_association import (
    CONFLICT_NAMES,
    association_table,
    conflict_message,
    match_association,
    parse_association_rules,
    project_associations,
    rule_columns,
)
from models.rating import Rating
from models.result_association import AssociationSource, ResultAssociationRule
from models.table_view_state import (
    FilterCondition,
    FilterExpression,
    FilterGroup,
    filter_expression_to_json_object,
)


def _filter(column, value):
    return filter_expression_to_json_object(FilterExpression(groups=(
        FilterGroup("group", "all", (FilterCondition(column, "==", value, "condition"),)),
    )))


def _rule(**changes):
    values = dict(
        rule_id="anat_to_func", name="Anatomical results",
        keys=(("participant", "participant"),),
        fields=(
            ("anat.r1.score1", "anat_score"),
            ("anat.r1.tag1", "anat_tag"),
            ("anat.r1.notes", "anat_notes"),
        ),
        source_filter=_filter("kind", "anat"), target_filter=_filter("kind", "func"),
    )
    values.update(changes)
    return ResultAssociationRule(**values)


def _table(**results):
    """A results table: one anatomical scan and two functional runs per participant."""

    table = pd.DataFrame({
        "easyqcid": ["F2", "A1", "F1", "A3", "F3", "Z"],
        "participant": ["01", "01", "01", "03", "03", "99"],
        "kind": ["func", "anat", "func", "anat", "func", "func"],
    }, index=[15, 7, 20, 4, 9, 1])
    for column, values in results.items():
        table[column.replace("__", ".")] = values
    return table


def _rating(identity="A1", *, module="anat", rater="r1"):
    return Rating(module, rater, identity, {"1": 2}, {}, "")


def _values(series):
    return [None if pd.isna(value) else value for value in series.tolist()]


# ---- rule contract ------------------------------------------------------------


def test_rule_json_round_trip_and_defensive_copies():
    source_filter = _filter("kind", "anat")
    fields = [["anat.r1.score1", "derived"]]
    rule = _rule(source_filter=source_filter, fields=fields)
    source_filter["groups"][0]["conditions"][0]["value"] = "changed"
    fields[0][1] = "changed"
    assert rule.fields == (("anat.r1.score1", "derived"),)
    assert rule.source_filter["groups"][0]["conditions"][0]["value"] == "anat"
    payload = rule.to_dict()
    assert payload["keys"] == [["participant", "participant"]]
    assert payload["fields"] == [["anat.r1.score1", "derived"]]
    assert (payload["trim"], payload["ignore_case"]) == (True, True)
    restored = ResultAssociationRule.from_dict(payload)
    assert restored == rule
    assert parse_association_rules([payload]) == (rule,)
    payload["source_filter"]["groups"][0]["conditions"][0]["value"] = "changed"
    assert restored.source_filter["groups"][0]["conditions"][0]["value"] == "anat"
    assert parse_association_rules([]) == ()


def test_earlier_rules_are_converted_to_result_columns_with_exact_keys():
    legacy = {
        "rule_id": "old", "name": "Old link", "source_module": "anat", "source_rater": "r1",
        "source_key": "participant", "target_key": "subject",
        "fields": [["score1", "a"], ["tag2", "b"], ["notes", "c"]],
        "source_filter": _filter("kind", "anat"), "target_filter": None,
    }
    (rule,) = parse_association_rules([legacy])
    assert rule.keys == (("participant", "subject"),)
    assert rule.fields == (
        ("anat.r1.score1", "a"), ("anat.r1.tag2", "b"), ("anat.r1.notes", "c"),
    )
    assert (rule.trim, rule.ignore_case) == (False, False)
    assert rule.source_filter == legacy["source_filter"]
    assert "source_module" not in rule.to_dict()
    assert ResultAssociationRule.from_dict(rule.to_dict()) == rule
    for bad in ({"fields": [["time", "x"]]}, {"source_rater": ""}, {"extra": 1}):
        with pytest.raises(ValueError):
            ResultAssociationRule.from_dict({**legacy, **bad})


@pytest.mark.parametrize("changes", [
    {"rule_id": ""}, {"name": " "}, {"keys": ()}, {"keys": (("participant", ""),)},
    {"keys": (("a", "b"), ("a", "c"))}, {"keys": (("a", "b"), ("c", "b"))},
    {"fields": ()}, {"fields": (("anat.r1.score1", " output "),)},
    {"fields": (("anat.r1.notes", ""),)},
    {"fields": (("anat.r1.score1", "duplicate"), ("anat.r1.score2", "duplicate"))},
    {"fields": (("x", "easyqcid"),)}, {"fields": (("x", "module_name"),)},
    {"fields": (("x", "rater"),)}, {"fields": (("x", "notes"),)},
    {"fields": (("x", "time"),)}, {"fields": (("x", "score9"),)},
    {"fields": (("x", "tag2"),)}, {"source_filter": "not JSON"}, {"trim": "yes"},
])
def test_rule_rejects_invalid_contract(changes):
    with pytest.raises((ValueError, TypeError)):
        _rule(**changes)


@pytest.mark.parametrize("output", [
    "FutureQC.future_rater.score1", "FutureQC.future_rater.score999",
    "FutureQC.future_rater.tag2", "FutureQC.future_rater.notes",
    "FutureQC.future_rater.time",
])
def test_rule_reserves_natural_result_namespace_for_future_modules_and_raters(output):
    with pytest.raises(ValueError, match="保留的名字"):
        _rule(fields=(("anat.r1.score1", output),))


@pytest.mark.parametrize("output", ["linked.anat", "关联.评分", "custom.result.text"])
def test_rule_allows_non_reserved_dotted_labels(output):
    assert _rule(fields=(("anat.r1.score1", output),)).fields == (("anat.r1.score1", output),)


@pytest.mark.parametrize("payload", [None, {}, "rules", [42], [{"rule_id": "incomplete"}]])
def test_parse_rejects_malformed_payload(payload):
    with pytest.raises((ValueError, TypeError)):
        parse_association_rules(payload)


def test_parse_rejects_unknown_fields_invalid_filter_and_cross_rule_duplicates():
    payload = _rule().to_dict()
    payload["unknown"] = True
    with pytest.raises(ValueError, match="unexpected"):
        parse_association_rules([payload])
    payload = _rule().to_dict()
    payload["source_filter"]["schema_version"] = 99
    with pytest.raises(ValueError, match="schema_version"):
        parse_association_rules([payload])
    with pytest.raises(ValueError, match="rule_id|duplicate"):
        parse_association_rules([_rule().to_dict(), _rule().to_dict()])
    with pytest.raises(ValueError, match="anat_score|output|duplicate"):
        parse_association_rules([_rule().to_dict(), _rule(rule_id="another").to_dict()])


def test_rule_columns_lists_every_column_a_rule_reads():
    rule = _rule(keys=(("participant", "subject"),), target_filter=_filter("site", "x"))
    assert rule_columns(rule) == {
        "participant", "subject", "kind", "site",
        "anat.r1.score1", "anat.r1.tag1", "anat.r1.notes",
    }


# ---- projection ---------------------------------------------------------------


def test_one_source_feeds_many_targets_with_its_own_values():
    table = _table(
        anat__r1__score1=[None, "01", None, 3, None, None],
        anat__r1__tag1=[None, True, None, False, None, None],
        anat__r1__notes=[None, "raw note", None, "", None, None],
    )
    original = table.copy(deep=True)
    ratings = [_rating("A1"), _rating("A3")]
    rule = _rule()
    result = project_associations(table, ratings, (rule,))
    assert result.columns.columns.tolist() == ["easyqcid", "anat_score", "anat_tag", "anat_notes"]
    assert result.columns.index.tolist() == table.index.tolist()
    # The values themselves, no source easyqcid in front.
    assert _values(result.columns["anat_score"]) == ["01", None, "01", None, 3, None]
    assert _values(result.columns["anat_tag"]) == [True, None, True, None, False, None]
    assert _values(result.columns["anat_notes"]) == ["raw note", None, "raw note", None, "", None]
    assert result.conflicts == ()
    assert result.sources_by_easyqcid["F2"] == (
        AssociationSource(rule.rule_id, rule.name, "A1", "anat", "r1", True),
    )
    assert result.sources_by_easyqcid["Z"] == ()
    assert result.sources_by_easyqcid["A1"] == ()
    pd.testing.assert_frame_equal(table, original)


def test_numbers_keep_their_type_and_text():
    table = _table(age=[0, 21, 0, 34, 0, 0], fd=[0.0, 0.25, 0.0, 0.5, 0.0, 0.0])
    rule = _rule(fields=(("age", "anat_age"), ("fd", "anat_fd")))
    columns = project_associations(table, [], (rule,)).columns
    # 21 stays 21 (not 21.0) even with empty rows; floats stay floats.
    assert str(columns["anat_age"].dtype) == "Int64"
    assert _values(columns["anat_age"]) == [21, None, 21, None, 34, None]
    assert [str(value) for value in columns["anat_age"].dropna()] == ["21", "21", "34"]
    assert _values(columns["anat_fd"]) == [0.25, None, 0.25, None, 0.5, None]


def test_a_target_matching_several_sources_is_a_conflict_not_a_list():
    # Mapping two functional runs back to one anatomical scan is many-to-one.
    table = _table(func__r1__score1=["Good", None, "Poor", None, "Fair", None])
    rule = _rule(
        fields=(("func.r1.score1", "func_score"),),
        source_filter=_filter("kind", "func"), target_filter=_filter("kind", "anat"),
    )
    result = project_associations(table, [], (rule,))
    # A1 has two sources (F2, F1): left empty; A3 has one (F3).
    assert _values(result.columns["func_score"]) == [None, None, None, "Fair", None, None]
    (conflict,) = result.conflicts
    assert conflict.targets == ("A1",)
    assert conflict.examples == (("A1", ("F2", "F1")),)
    message = conflict_message(conflict)
    assert "1 个目标行对上了多个来源（A1 ← F2, F1）" in message
    # The way out is named: a discriminator column, or a narrower source group.
    assert "选一个区分列把这些来源分开" in message
    with pytest.raises(ValueError, match="多个来源"):
        project_associations(table, [], (rule,), strict=True)
    match = match_association(table, rule)
    assert (match.matched_targets, match.multiple_targets) == (1, 1)
    assert match.conflict == conflict

    # Several rules, one source each: the supported way to do many-to-one.
    first = replace(rule, source_filter=_filter("easyqcid", "F1"), fields=(("func.r1.score1", "run1"),))
    second = replace(
        rule, rule_id="second", source_filter=_filter("easyqcid", "F2"),
        fields=(("func.r1.score1", "run2"),),
    )
    columns = project_associations(table, [], (first, second), strict=True).columns
    assert columns.at[7, "run1"] == "Poor" and columns.at[7, "run2"] == "Good"


def test_a_row_never_matches_itself():
    table = pd.DataFrame({
        "easyqcid": ["A", "B", "C"], "key": ["k", "k", "solo"], "value": [1, 2, 3],
    })
    rule = _rule(keys=(("key", "key"),), fields=(("value", "other"),), source_filter=None, target_filter=None)
    result = project_associations(table, [], (rule,), strict=True)
    # A and B are each other's only source; C has nobody but itself.
    assert _values(result.columns["other"]) == [2, 1, None]
    # A third row with the same key gives each target two sources.
    crowded = pd.concat([table, pd.DataFrame({"easyqcid": ["D"], "key": ["k"], "value": [4]})])
    conflicts = project_associations(crowded.reset_index(drop=True), [], (rule,)).conflicts
    assert conflicts[0].targets == ("A", "B", "D")


def test_several_key_pairs_must_all_match():
    table = pd.DataFrame({
        "easyqcid": ["S01_anat", "S01_rest01", "S01_rest02", "S02_rest01"],
        "subject": ["S01", "s01 ", "S01", "S01"],
        "session": [1, "1", 1.0, 2],
        "kind": ["anat", "func", "func", "func"],
        "AnatQC.r1.score1": ["Good", None, None, None],
    })
    rule = _rule(
        keys=(("subject", "subject"), ("session", "session")),
        fields=(("AnatQC.r1.score1", "anat_score"), ("easyqcid", "anat_id")),
    )
    result = project_associations(table, [], (rule,))
    # Case, surrounding spaces and 1 / "1" / 1.0 are the same by default.
    assert _values(result.columns["anat_score"]) == [None, "Good", "Good", None]
    assert _values(result.columns["anat_id"]) == [None, "S01_anat", "S01_anat", None]
    assert result.sources_by_easyqcid["S01_rest01"][0].has_rating is False
    exact = replace(rule, trim=False, ignore_case=False)
    assert _values(project_associations(table, [], (exact,)).columns["anat_score"]) == [
        None, None, "Good", None,
    ]
    match = match_association(table, rule)
    assert (match.source_rows, match.target_rows, match.matched_targets, match.multiple_targets) == (
        1, 3, 2, 0,
    )


def test_raters_stay_separate_rules():
    table = _table(anat__r1__score1=[None, "Good", None, None, None, None],
                   anat__r2__score1=[None, "Fair", None, None, None, None])
    first = _rule(fields=(("anat.r1.score1", "r1_score"),))
    second = _rule(rule_id="r2", fields=(("anat.r2.score1", "r2_score"),))
    result = project_associations(table, [_rating(), _rating(rater="r2")], (first, second))
    assert _values(result.columns["r1_score"])[:3] == ["Good", None, "Good"]
    assert _values(result.columns["r2_score"])[:3] == ["Fair", None, "Fair"]
    assert [(item.easyqcid, item.rater) for item in result.sources_by_easyqcid["F2"]] == [
        ("A1", "r1"), ("A1", "r2"),
    ]


def test_rules_read_only_the_table_not_each_other():
    table = _table(anat__r1__score1=[None, 2, None, None, None, None])
    forward = _rule(fields=(("anat.r1.score1", "anat_score"),))
    with pytest.raises(ValueError, match="anat_score"):
        project_associations(table, [], (forward, _rule(rule_id="b", keys=(("anat_score", "participant"),),
                                                         fields=(("kind", "x"),))))
    with pytest.raises(ValueError, match="anat_score"):
        project_associations(table, [], (forward, _rule(rule_id="b", source_filter=_filter("anat_score", "2"),
                                                         fields=(("kind", "x"),))))


def test_result_columns_nobody_rated_yet_are_blank_but_unknown_list_columns_fail():
    result = project_associations(_table(), [], (_rule(),))
    assert _values(result.columns["anat_score"]) == [None] * 6
    assert [source.has_rating for source in result.sources_by_easyqcid["F2"]] == [False]
    with pytest.raises(ValueError, match="absent"):
        project_associations(_table(), [], (_rule(keys=(("absent", "participant"),)),))
    with pytest.raises(ValueError, match="absent"):
        project_associations(_table().iloc[:0], [], (_rule(fields=(("absent", "x"),)),))


@pytest.mark.parametrize("side", ["source_filter", "target_filter"])
def test_unknown_filter_columns_fail_before_projection_is_returned(side):
    with pytest.raises(ValueError, match="missing_column"):
        project_associations(_table(), [], (_rule(**{side: _filter("missing_column", "x")}),))


def test_groups_can_be_filtered_on_result_columns():
    table = _table(anat__r1__score1=[None, "Good", None, "Poor", None, None])
    rule = _rule(source_filter=_filter("anat.r1.score1", "Good"), fields=(("easyqcid", "good_anat"),))
    result = project_associations(table, [], (rule,))
    assert _values(result.columns["good_anat"]) == ["A1", None, "A1", None, None, None]


def test_exact_keys_keep_leading_zeros_and_blanks_never_match():
    keys = ["01", "1", "", " ", None, float("nan"), pd.NA, " 01x"]
    table = pd.DataFrame({
        "easyqcid": [f"S{i}" for i in range(8)] + [f"T{i}" for i in range(8)],
        "key": keys * 2, "kind": ["anat"] * 8 + ["func"] * 8,
        "anat.r1.score1": ["a", "b", "c", "d", "e", "f", "g", "h"] + [None] * 8,
    })
    rule = _rule(keys=(("key", "key"),), fields=(("anat.r1.score1", "linked"),), trim=False)
    result = project_associations(table, [], (rule,))
    assert _values(result.columns["linked"])[8:] == ["a", "b", None, None, None, None, None, "h"]


def test_missing_and_duplicate_columns_or_identities_fail():
    with pytest.raises(ValueError, match="easyqcid"):
        project_associations(_table().drop(columns="easyqcid"), [], (_rule(),))
    duplicate_columns = _table().copy()
    duplicate_columns.columns = ["easyqcid", "participant", "participant"]
    with pytest.raises(ValueError, match="duplicate|重复"):
        project_associations(duplicate_columns, [], (_rule(),))
    duplicate_ids = _table().copy()
    duplicate_ids.at[7, "easyqcid"] = "F2"
    with pytest.raises(ValueError, match="duplicate|重复"):
        project_associations(duplicate_ids, [], (_rule(),))
    invalid_ids = _table().copy()
    invalid_ids.at[7, "easyqcid"] = " "
    with pytest.raises(ValueError, match="easyqcid"):
        project_associations(invalid_ids, [], (_rule(),))
    with pytest.raises(ValueError, match="duplicate|重复"):
        project_associations(_table(), [_rating(), _rating()], (_rule(),))


def test_output_collision_and_non_scalar_values_fail():
    with pytest.raises(ValueError, match="participant"):
        project_associations(_table(), [], (_rule(fields=(("kind", "participant"),)),))
    bad_keys = _table().copy()
    bad_keys.at[7, "participant"] = ["01"]
    with pytest.raises((ValueError, TypeError), match="participant|scalar"):
        project_associations(bad_keys, [], (_rule(),))
    bad_values = _table(anat__r1__score1=[None, [1, 2], None, None, None, None])
    original = bad_values.copy(deep=True)
    with pytest.raises(ValueError, match="scalar"):
        project_associations(bad_values, [], (_rule(),))
    pd.testing.assert_frame_equal(bad_values, original)


def test_no_rules_and_empty_table_are_well_formed():
    table = _table()
    no_rules = project_associations(table, [], ())
    pd.testing.assert_frame_equal(no_rules.columns, table[["easyqcid"]])
    assert no_rules.sources_by_easyqcid == {identity: () for identity in table.easyqcid}
    empty = project_associations(table.iloc[:0], [], (_rule(),))
    assert empty.columns.columns.tolist() == ["easyqcid", "anat_score", "anat_tag", "anat_notes"]
    assert empty.columns.empty
    assert empty.sources_by_easyqcid == {}


def test_duplicate_dataframe_index_is_preserved():
    table = pd.DataFrame(
        {"easyqcid": ["A", "B"], "key": ["01", "01"], "kind": ["anat", "func"], "anat.r1.score1": ["x", None]},
        index=[4, 4],
    )
    rule = _rule(keys=(("key", "key"),), fields=(("anat.r1.score1", "anat_score"),))
    result = project_associations(table, [_rating("A")], (rule,))
    assert result.columns.index.tolist() == [4, 4]
    assert _values(result.columns["anat_score"]) == [None, "x"]
    with pytest.raises(TypeError):
        result.sources_by_easyqcid["A"] = ()


def test_list_columns_can_be_copied_and_give_no_navigation_entries():
    rule = _rule(fields=(("easyqcid", "anat_id"), ("kind", "anat_kind")))
    result = project_associations(_table(), [], (rule,))
    assert result.columns.at[15, "anat_id"] == "A1"
    assert result.columns.at[15, "anat_kind"] == "anat"
    assert result.sources_by_easyqcid["F2"] == ()


def test_same_source_column_can_be_shown_as_distinct_new_columns():
    table = _table(anat__r1__score1=[None, "Good", None, None, None, None])
    rule = _rule(fields=(("anat.r1.score1", "first"), ("anat.r1.score1", "second")))
    result = project_associations(table, [], (rule,))
    assert _values(result.columns["first"]) == _values(result.columns["second"])


def test_association_table_keeps_list_columns_and_result_values_only():
    subjects = pd.DataFrame({"easyqcid": ["A"], "kind": ["anat"]})
    aggregated = pd.DataFrame({
        "easyqcid": ["A"], "kind": ["anat"], "anat.r1.score1": [2], "anat.r1.notes": ["n"],
        "anat.r1.module_payload": ["{...}"], "anat.r1.time": ["t"],
    })
    assert association_table(subjects, aggregated).columns.tolist() == [
        "easyqcid", "kind", "anat.r1.score1", "anat.r1.notes", "anat.r1.time",
    ]


def test_ten_thousand_row_indexed_projection_sanity():
    count = 5000
    table = pd.DataFrame({
        "easyqcid": [f"A{i}" for i in range(count)] + [f"F{i}" for i in range(count)],
        "participant": [f"{i:05d}" for i in range(count)] * 2,
        "kind": ["anat"] * count + ["func"] * count,
        "anat.r1.score1": list(range(count)) + [None] * count,
    })
    started = perf_counter()
    result = project_associations(
        table, [_rating(f"A{i}") for i in range(count)], (_rule(fields=(("anat.r1.score1", "anat_score"),)),),
    )
    elapsed = perf_counter() - started
    assert len(result.columns) == 10000
    assert result.columns.iloc[-1].anat_score == 4999
    assert result.sources_by_easyqcid["F4999"][0].easyqcid == "A4999"
    assert elapsed < 10, f"indexed 10k projection unexpectedly took {elapsed:.2f}s"


def test_large_many_to_one_conflicts_stay_cheap():
    count = 1000
    table = pd.DataFrame({
        "easyqcid": [f"A{i}" for i in range(count)] + [f"F{i}" for i in range(count)],
        "participant": ["same-key"] * (count * 2),
        "kind": ["anat"] * count + ["func"] * count,
    })
    rules = (
        _rule(fields=(("anat.r1.score1", "first"),)),
        _rule(rule_id="second", fields=(("anat.r2.score1", "second"),)),
    )
    tracemalloc.start()
    try:
        projection = project_associations(table, [], rules)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert len(projection.columns) == 2000
    assert [len(conflict.targets) for conflict in projection.conflicts] == [1000, 1000]
    assert len(projection.conflicts[0].examples) == 3
    assert projection.sources_by_easyqcid["F0"] == ()
    assert peak < 16 * 1024 * 1024, f"conflicting projection used {peak / 1024**2:.2f} MiB"


def test_inputs_are_not_mutated():
    table = _table(anat__r1__score1=[None, 2, None, None, None, None])
    ratings = [_rating()]
    original_table, original_ratings, rule = table.copy(deep=True), deepcopy(ratings), _rule()
    original_rule = rule.to_dict()
    result = project_associations(table, ratings, (rule,))
    result.columns.at[15, "easyqcid"] = "detached"
    pd.testing.assert_frame_equal(table, original_table)
    assert ratings == original_ratings
    assert rule.to_dict() == original_rule


# ---- many-to-one with a discriminator column --------------------------------


def _runs_table(**columns):
    """Session 01 has runs 1 and 2, session 02 only run 2; ``val`` is what is shown."""

    table = pd.DataFrame({
        "easyqcid": ["T1", "S11", "S12", "T2", "S22", "Z"],
        "subses": ["01", "01", "01", "02", "02", "99"],
        "kind": ["anat", "func", "func", "anat", "func", "func"],
        "run": [None, 1, 2, None, 2, 1],
        "val": [None, "a", "b", None, "c", "zz"],
    }, index=[10, 3, 7, 2, 5, 1])
    # Values of any type can then be written into ``run`` without a warning.
    table["run"] = table["run"].astype(object)
    for column, values in columns.items():
        table[column] = values
    return table


def _runs_rule(**changes):
    values = dict(
        rule_id="runs", name="Runs", keys=(("subses", "subses"),), fields=(("val", "x"),),
        source_filter=_filter("kind", "func"), target_filter=_filter("kind", "anat"),
        discriminator="run",
    )
    values.update(changes)
    return ResultAssociationRule(**values)


def _shown(result):
    """The new columns by easyqcid; cells that were not filled read as None."""

    return result.columns.astype(object).where(result.columns.notna(), None).set_index("easyqcid")


@pytest.mark.parametrize("suffix", [None, "_{value}", "_{index}"])
def test_a_discriminator_gives_one_column_per_matched_source_row(suffix):
    rule = _runs_rule(output_suffix=suffix)
    for strict in (False, True):
        result = project_associations(_runs_table(), [], (rule,), strict=strict)
        assert result.conflicts == ()
        assert list(result.columns.columns) == ["easyqcid", "x_1", "x_2"]
        assert list(result.columns.index) == [10, 3, 7, 2, 5, 1]
        shown = _shown(result)
        # One target row matched runs 1 and 2. The other matched run 2 only,
        # which stays in x_2: the value itself, or its rank among all matched
        # values of the rule.
        assert shown.loc["T1", ["x_1", "x_2"]].tolist() == ["a", "b"]
        assert shown.loc["T2", ["x_1", "x_2"]].tolist() == [None, "c"]


def test_the_rank_suffix_gives_a_value_one_rank_on_every_target_row():
    table = _runs_table()
    table.loc[9] = ["S23", "02", "func", 3, "d"]
    result = project_associations(table, [], (_runs_rule(output_suffix="_{index}"),))
    assert list(result.columns.columns) == ["easyqcid", "x_1", "x_2", "x_3"]
    shown = _shown(result)
    assert shown.loc["T1", ["x_1", "x_2", "x_3"]].tolist() == ["a", "b", None]
    assert shown.loc["T2", ["x_1", "x_2", "x_3"]].tolist() == [None, "c", "d"]


def test_sources_that_repeat_a_discriminator_value_are_a_named_conflict():
    # Session 03 has two runs that are both numbered 1.
    table = _runs_table()
    table.loc[20] = ["T3", "03", "anat", None, None]
    table.loc[21] = ["S31", "03", "func", 1, "p"]
    table.loc[22] = ["S32", "03", "func", "1", "q"]
    rule = _runs_rule()
    match = match_association(table, rule)
    assert (match.matched_targets, match.multiple_targets) == (2, 1)
    message = conflict_message(match.conflict)
    assert "Runs" in message
    assert "T3 ← 1: S31, S32" in message
    # Not strict: the target row is left empty and reported.
    result = project_associations(table, [], (rule,))
    assert [conflict.targets for conflict in result.conflicts] == [("T3",)]
    assert result.columns.loc[[20], ["x_1", "x_2"]].isna().all().all()
    assert result.sources_by_easyqcid["T3"] == ()
    with pytest.raises(ValueError, match="T3 ← 1: S31, S32"):
        project_associations(table, [], (rule,), strict=True)


def test_source_rows_with_a_blank_discriminator_take_no_part():
    table = _runs_table()
    table.loc[5, "run"] = "  "             # S22: session 02's only run
    table.loc[8] = ["S13", "01", "func", None, "r"]
    result = project_associations(table, [], (_runs_rule(trim=False),))
    assert result.conflicts == ()
    assert list(result.columns.columns) == ["easyqcid", "x_1", "x_2"]
    shown = _shown(result)
    assert shown.loc["T1", ["x_1", "x_2"]].tolist() == ["a", "b"]
    assert shown.loc["T2", ["x_1", "x_2"]].tolist() == [None, None]


def test_a_row_never_matches_itself_even_with_a_discriminator():
    rule = _runs_rule(source_filter=None, target_filter=None)
    shown = _shown(project_associations(_runs_table(), [], (rule,)))
    assert shown.loc["S11", ["x_1", "x_2"]].tolist() == [None, "b"]
    assert shown.loc["S12", ["x_1", "x_2"]].tolist() == ["a", None]
    assert shown.loc["T1", ["x_1", "x_2"]].tolist() == ["a", "b"]
    assert shown.loc["Z", ["x_1", "x_2"]].tolist() == [None, None]


def test_every_matched_source_row_is_listed_for_its_target():
    table = _runs_table(**{"Rest.r1.score1": [None, 1, 2, None, 3, None]})
    rule = _runs_rule(fields=(("Rest.r1.score1", "x"), ("val", "v")))
    result = project_associations(table, [_rating("S11", module="Rest", rater="r1")], (rule,))
    assert list(result.columns.columns) == ["easyqcid", "x_1", "x_2", "v_1", "v_2"]
    sources = result.sources_by_easyqcid
    assert [(source.easyqcid, source.has_rating) for source in sources["T1"]] == [
        ("S11", True), ("S12", False),
    ]
    assert [source.easyqcid for source in sources["T2"]] == ["S22"]
    assert sources["S11"] == () and sources["Z"] == ()


def test_discriminated_columns_keep_integer_values_whole():
    result = project_associations(_runs_table(val=[0, 21, 22, 0, 23, 24]), [], (_runs_rule(),))
    assert str(result.columns["x_1"].dtype) == "Int64"
    assert _values(result.columns["x_1"]) == [21, None, None, None, None, None]
    assert _values(result.columns["x_2"]) == [22, None, None, 23, None, None]


def test_discriminated_columns_keep_a_duplicate_table_index():
    table = _runs_table(val=[0, 21, 22, 0, 23, 24])
    table.index = [10, 3, 3, 2, 5, 5]
    result = project_associations(table, [], (_runs_rule(),))
    assert list(result.columns.index) == [10, 3, 3, 2, 5, 5]
    assert str(result.columns["x_2"].dtype) == "Int64"
    assert _values(result.columns["x_2"]) == [22, None, None, 23, None, None]
    empty = project_associations(_runs_table().iloc[0:0], [], (_runs_rule(),))
    assert list(empty.columns.columns) == ["easyqcid"]


def test_generated_names_must_be_distinct_dot_free_and_not_reserved():
    # "x" + "_1_2" (run 1_2) meets "x_1" + "_2" (run 2).
    table = _runs_table()
    table.loc[[3, 7], "run"] = ["1_2", "2"]
    clashing = _runs_rule(fields=(("val", "x"), ("val", "x_1")))
    with pytest.raises(ValueError, match="Runs.*新列名重复.*x_1_2"):
        project_associations(table, [], (clashing,), strict=True)
    # Refreshing: the names come from data that changed after saving. The
    # rule makes no columns and says why; the table still loads.
    result = project_associations(table, [], (clashing,))
    assert list(result.columns.columns) == ["easyqcid"]
    (conflict,) = result.conflicts
    assert conflict.kind == CONFLICT_NAMES and conflict.targets == ()
    assert re.search("Runs.*这次没有生成新列.*新列名重复.*x_1_2", conflict_message(conflict))
    # A dot in a value is written as "_": "1.5" gives x_1_5, not an error.
    table.loc[[3, 7], "run"] = ["1.5", "2"]
    made = project_associations(table, [], (_runs_rule(),), strict=True)
    assert "x_1_5" in made.columns.columns
    with pytest.raises(ValueError, match="Runs.*保留名字.*score1"):
        project_associations(
            _runs_table(), [], (_runs_rule(fields=(("val", "score"),), output_suffix="{index}"),),
            strict=True,
        )


def test_a_generated_name_cannot_be_another_rules_output_whatever_the_order():
    plain = ResultAssociationRule(
        "plain", "Plain", (("easyqcid", "easyqcid"),), (("val", "x_1"),), None, None,
    )
    for rules in ((plain, _runs_rule()), (_runs_rule(), plain)):
        with pytest.raises(ValueError, match="Runs.*新列名重复.*x_1"):
            project_associations(_runs_table(), [], rules, strict=True)
    # Two discriminated rules may share a bare output name; their made names not.
    other = _runs_rule(rule_id="back", name="Back", target_filter=_filter("kind", "func"))
    with pytest.raises(ValueError, match="Back.*新列名重复.*x_1, x_2"):
        project_associations(_runs_table(), [], (_runs_rule(), other), strict=True)
    # The bare output name of a discriminated rule is never a column.
    result = project_associations(_runs_table(), [], (_runs_rule(fields=(("val", "val"),)),))
    assert list(result.columns.columns) == ["easyqcid", "val_1", "val_2"]


def test_the_discriminator_is_a_column_the_rule_reads():
    assert "run" in rule_columns(_runs_rule())
    assert "run" not in rule_columns(_runs_rule(discriminator=None))
    with pytest.raises(ValueError, match="结果关联用到的列不在总表中：nope"):
        project_associations(_runs_table(), [], (_runs_rule(discriminator="nope"),))
    # A result column nobody has rated yet is blank, so nothing is matched.
    result = project_associations(_runs_table(), [], (_runs_rule(discriminator="Rest.r1.tag1"),))
    assert list(result.columns.columns) == ["easyqcid"]
    table = _runs_table()
    runs = table["run"].tolist()
    runs[1] = ["not", "scalar"]
    table["run"] = pd.Series(runs, index=table.index, dtype=object)
    with pytest.raises(ValueError, match="scalar"):
        project_associations(table, [], (_runs_rule(),))


def test_the_editor_summary_counts_sources_and_new_columns():
    match = match_association(_runs_table(), _runs_rule())
    assert (match.source_rows, match.target_rows) == (4, 2)
    assert (match.matched_targets, match.matched_sources, match.multiple_targets) == (2, 3, 0)
    assert (match.conflict, match.output_columns) == (None, ("x_1", "x_2"))
    # Rules without a discriminator keep the summary they had.
    plain = match_association(_runs_table(), _runs_rule(discriminator=None))
    assert (plain.matched_targets, plain.multiple_targets) == (1, 1)
    assert (plain.matched_sources, plain.output_columns) == (0, ())


def _append_rows(table, rows):
    """Add (easyqcid, subses, kind, run, val) rows after the table's own rows."""
    extra = pd.DataFrame(rows, columns=["easyqcid", "subses", "kind", "run", "val"],
                         index=range(100, 100 + len(rows)))
    extra["run"] = extra["run"].astype(object)
    return pd.concat([table, extra])


def test_the_rank_orders_numbers_by_value_not_as_text():
    """`{index}` 是按（对接列、区分列）排序后的位次。区分列是 1、10、2 时，10 要排在 2
    之后：run 的编号到两位数很常见，按文本排会把它排到 2 的前面。"""
    table = _append_rows(_runs_table(), [
        ["S23", "02", "func", 10, "d"],     # session 02: runs 2 (c) and 10 (d)
        ["T3", "03", "anat", None, None],
        ["S31", "03", "func", 1, "p"],
        ["S32", "03", "func", 2, "q"],
    ])
    result = project_associations(table, [], (_runs_rule(output_suffix="_{index}"),))
    assert list(result.columns.columns) == ["easyqcid", "x_1", "x_2", "x_3"]
    shown = _shown(result)
    assert shown.loc["T1", ["x_1", "x_2", "x_3"]].tolist() == ["a", "b", None]
    assert shown.loc["T2", ["x_1", "x_2", "x_3"]].tolist() == [None, "c", "d"]
    assert shown.loc["T3", ["x_1", "x_2", "x_3"]].tolist() == ["p", "q", None]


def test_the_rank_puts_numbers_before_other_text_and_keeps_text_order():
    """区分列里既有数字又有别的文字时：数字按数值排在前面，其余按文本排在后面；
    位次在各个目标行之间一致。"""
    table = _append_rows(_runs_table(), [
        ["S21", "02", "func", 10, "e"],     # session 02: runs 2 (c), 10 (e) and acq (f)
        ["S24", "02", "func", "acq", "f"],
    ])
    result = project_associations(table, [], (_runs_rule(output_suffix="_{index}"),))
    assert list(result.columns.columns) == ["easyqcid", "x_1", "x_2", "x_3", "x_4"]
    shown = _shown(result)
    assert shown.loc["T1", ["x_1", "x_2", "x_3", "x_4"]].tolist() == ["a", "b", None, None]
    assert shown.loc["T2", ["x_1", "x_2", "x_3", "x_4"]].tolist() == [None, "c", "e", "f"]


# ---- several discriminator columns ------------------------------------------


def _session_run_table():
    """Targets TA (sources (02, 1) and (02, 2)) and TB (sources (02, 2) and (03, 1))."""

    table = pd.DataFrame({
        "easyqcid": ["TA", "A1", "A2", "TB", "B1", "B2", "Z"],
        "subses": ["01", "01", "01", "02", "02", "02", "99"],
        "kind": ["anat", "func", "func", "anat", "func", "func", "func"],
        "session": [None, "02", "02", None, "02", "03", "02"],
        "run": [None, 1, 2, None, 2, 1, 9],
        "val": [None, "a", "b", None, "c", "d", "zz"],
        "Rest.r1.score1": [None, 1, 2, None, 2, 1, None],
    }, index=[10, 3, 7, 2, 5, 8, 1])
    # Values of any type can then be written into ``run`` without a warning.
    table["run"] = table["run"].astype(object)
    return table


def test_two_discriminator_columns_write_their_values_joined():
    rule = _runs_rule(discriminator=("session", "run"))
    assert {"session", "run"} <= rule_columns(rule)
    for strict in (False, True):
        result = project_associations(_session_run_table(), [], (rule,), strict=strict)
        assert result.conflicts == ()
        assert list(result.columns.columns) == ["easyqcid", "x_02_1", "x_02_2", "x_03_1"]
        shown = _shown(result)
        assert shown.loc["TA", ["x_02_1", "x_02_2", "x_03_1"]].tolist() == ["a", "b", None]
        assert shown.loc["TB", ["x_02_1", "x_02_2", "x_03_1"]].tolist() == [None, "c", "d"]
    # Every source row matched is still listed for its target.
    rated = _runs_rule(fields=(("Rest.r1.score1", "x"),), discriminator=("session", "run"))
    sources = project_associations(_session_run_table(), [], (rated,)).sources_by_easyqcid
    assert [source.easyqcid for source in sources["TA"]] == ["A1", "A2"]
    assert [source.easyqcid for source in sources["TB"]] == ["B1", "B2"]
    assert sources["Z"] == ()


def test_the_rank_orders_combinations_by_the_first_column_then_the_next():
    table = _session_run_table()
    rule = _runs_rule(discriminator=("session", "run"), output_suffix="_{index}")
    result = project_associations(table, [], (rule,), strict=True)
    assert list(result.columns.columns) == ["easyqcid", "x_1", "x_2", "x_3"]
    shown = _shown(result)
    assert shown.loc["TA", ["x_1", "x_2", "x_3"]].tolist() == ["a", "b", None]
    assert shown.loc["TB", ["x_1", "x_2", "x_3"]].tolist() == [None, "c", "d"]
    match = match_association(table, rule)
    assert (match.matched_targets, match.matched_sources) == (2, 4)
    assert match.output_columns == ("x_1", "x_2", "x_3")
    # The other order ranks by run first: (1, 02), (1, 03), (2, 02).
    result = project_associations(
        table, [], (_runs_rule(discriminator=("run", "session"), output_suffix="_{index}"),),
    )
    shown = _shown(result)
    assert shown.loc["TA", ["x_1", "x_2", "x_3"]].tolist() == ["a", None, "b"]
    assert shown.loc["TB", ["x_1", "x_2", "x_3"]].tolist() == [None, "d", "c"]


def test_a_suffix_may_write_one_discriminator_column():
    rule = _runs_rule(discriminator=("session", "run"), output_suffix="_s{value:session}_r{value:run}")
    result = project_associations(_session_run_table(), [], (rule,), strict=True)
    assert list(result.columns.columns) == ["easyqcid", "x_s02_r1", "x_s02_r2", "x_s03_r1"]
    shown = _shown(result)
    assert shown.loc["TA", ["x_s02_r1", "x_s02_r2", "x_s03_r1"]].tolist() == ["a", "b", None]
    assert shown.loc["TB", ["x_s02_r1", "x_s02_r2", "x_s03_r1"]].tolist() == [None, "c", "d"]
    with pytest.raises(ValueError, match="不是这条规则的区分列"):
        _runs_rule(discriminator=("session", "run"), output_suffix="_{value:val}")
    # A column the suffix leaves out still tells the rows apart: two of them
    # then write the same name, which is refused like any repeated name.
    with pytest.raises(ValueError, match="Runs.*新列名重复.*x_02"):
        project_associations(
            _session_run_table(), [],
            (_runs_rule(discriminator=("session", "run"), output_suffix="_{value:session}"),),
            strict=True,
        )


def test_sources_repeating_every_discriminator_value_are_a_named_conflict():
    table = _session_run_table()
    table.loc[9] = ["B3", "02", "func", "02", 2, "e", 3]       # session 02's run 2 twice
    rule = _runs_rule(discriminator=("session", "run"))
    match = match_association(table, rule)
    assert (match.matched_targets, match.multiple_targets) == (1, 1)
    assert "TB ← 02_2: B1, B3" in conflict_message(match.conflict)
    # Not strict: the target row is left empty and reported.
    result = project_associations(table, [], (rule,))
    assert [conflict.targets for conflict in result.conflicts] == [("TB",)]
    # Only names used on some target row are made: the repeated combination has none.
    assert list(result.columns.columns) == ["easyqcid", "x_02_1", "x_02_2"]
    assert result.columns.loc[[2], ["x_02_1", "x_02_2"]].isna().all().all()
    assert result.sources_by_easyqcid["TB"] == ()
    with pytest.raises(ValueError, match="TB ← 02_2: B1, B3"):
        project_associations(table, [], (rule,), strict=True)
    # Differing in one of the columns is enough to tell the rows apart.
    table.loc[9, "run"] = 3
    assert project_associations(table, [], (rule,), strict=True).conflicts == ()


def test_a_source_row_blank_in_any_discriminator_column_takes_no_part():
    table = _session_run_table()
    table.loc[3, "session"] = None        # A1: session 01's run 1 has no session
    table.loc[5, "session"] = "  "        # B1: session 02's run 2 is spaces only
    table.loc[8, "run"] = None            # B2: session 03's only run has no number
    rule = _runs_rule(discriminator=("session", "run"), trim=False)
    result = project_associations(table, [], (rule,), strict=True)
    assert result.conflicts == ()
    assert list(result.columns.columns) == ["easyqcid", "x_02_2"]
    shown = _shown(result)
    assert shown.loc["TA", ["x_02_2"]].tolist() == ["b"]
    assert shown.loc["TB", ["x_02_2"]].tolist() == [None]
    # Trimmed, a session written with spaces around it is a value again.
    table.loc[5, "session"] = " 02 "
    trimmed = project_associations(table, [], (_runs_rule(discriminator=("session", "run")),))
    assert _shown(trimmed).loc["TB", ["x_02_2"]].tolist() == ["c"]


def test_every_discriminator_column_is_read_and_must_hold_scalars():
    table = _session_run_table()
    table["run"] = pd.Series([None, 1, ["not", "scalar"], None, 2, 1, 9], index=table.index, dtype=object)
    with pytest.raises(ValueError, match="discriminator column 'run' must contain scalar"):
        project_associations(table, [], (_runs_rule(discriminator=("session", "run")),))
    with pytest.raises(ValueError, match="结果关联用到的列不在总表中：run"):
        project_associations(
            table.drop(columns=["run"]), [], (_runs_rule(discriminator=("session", "run")),),
        )


def test_one_discriminator_column_written_as_text_or_as_a_list_projects_the_same():
    table = _runs_table()
    as_text = _runs_rule(discriminator="run")
    as_list = _runs_rule(discriminator=["run"])
    assert as_text == as_list
    for strict in (False, True):
        left = project_associations(table, [], (as_text,), strict=strict)
        right = project_associations(table, [], (as_list,), strict=strict)
        assert left.columns.equals(right.columns)
        assert left.sources_by_easyqcid == right.sources_by_easyqcid
        assert left.conflicts == right.conflicts


def test_values_with_underscores_that_join_alike_are_told_apart_in_the_message():
    """多列的值用 `_` 连接时，`("a_b", "c")` 和 `("a", "b_c")` 连起来都是 `a_b_c`。
    这不是“新列名重复”那种错法：消息要说清是哪几列的值连到了一起，并指出改用
    `{index}` 或 `{value:column}`。"""
    table = pd.DataFrame({
        "easyqcid": ["T1", "S1", "S2"],
        "subses": ["01", "01", "01"],
        "kind": ["anat", "func", "func"],
        "sess": ["", "a_b", "a"],
        "run": ["", "c", "b_c"],
        "val": [None, "x", "y"],
    })
    rule = _runs_rule(discriminator=("sess", "run"), keys=(("subses", "subses"),))

    with pytest.raises(ValueError) as refused:
        project_associations(table, [], (rule,), strict=True)

    message = str(refused.value)
    assert "a_b_c" in message
    assert "a_b + c" in message and "a + b_c" in message
    # The engine writes the spelled suffix with single braces (it is no template).
    assert "{index}" in message and "连混" in message
    assert "新列名重复" not in message


def test_values_with_underscores_do_not_clash_with_the_rank_or_one_column():
    """同一个数据用 `{index}` 或 `{value:column}` 写就没有这个问题。"""
    table = pd.DataFrame({
        "easyqcid": ["T1", "S1", "S2"],
        "subses": ["01", "01", "01"],
        "kind": ["anat", "func", "func"],
        "sess": ["", "a_b", "a"],
        "run": ["", "c", "b_c"],
        "val": [None, "x", "y"],
    })
    keys = (("subses", "subses"),)
    by_rank = project_associations(table, [], (_runs_rule(discriminator=("sess", "run"), keys=keys, output_suffix="_{index}"),))
    # "a" sorts before "a_b": S2 (y) is rank 1 and S1 (x) rank 2.
    assert _shown(by_rank).loc["T1", ["x_1", "x_2"]].tolist() == ["y", "x"]
    by_column = project_associations(
        table, [], (_runs_rule(discriminator=("sess", "run"), keys=keys, output_suffix="_s{value:sess}_r{value:run}"),),
    )
    assert _shown(by_column).loc["T1", ["x_sa_b_rc", "x_sa_rb_c"]].tolist() == ["x", "y"]


def test_the_editor_learns_how_a_rule_lines_up_and_which_column_tells_sources_apart():
    """不设区分列时，编辑器要知道一个目标行最多对上几个来源，并推荐能把来源分开的列：
    run 能分开（2 组新列），val 也能但每行都不同、组数更多，排在后面；对接列和 easyqcid 不推荐。"""
    plain = _runs_rule(discriminator=None)
    match = match_association(_runs_table(), plain)
    assert (match.max_sources, match.multiple_targets) == (2, 1)
    assert match.suggestions == (("run", 2), ("val", 3))
    # One source per target row: nothing to tell apart, nothing suggested.
    single = match_association(
        _runs_table(), _runs_rule(discriminator=None, source_filter=_filter("val", "b")),
    )
    assert (single.max_sources, single.multiple_targets, single.suggestions) == (1, 0, ())
    # A column blank on one of the sources cannot tell them apart.
    holes = _runs_table(site=[None, "x", None, None, "y", "z"])
    assert "site" not in dict(match_association(holes, plain).suggestions)
    # Too many groups (a column unique to every row) is not worth suggesting.
    many = _runs_table()
    rows = [many.iloc[[1]].assign(easyqcid=f"S1{n}", run=n, val=str(n)) for n in range(3, 16)]
    many = pd.concat([many, *rows])
    assert dict(match_association(many, plain).suggestions).get("run") is None


def test_a_discriminated_rule_counts_matched_sources_left_out_for_a_blank_value():
    table = _runs_table()
    table.loc[7, "run"] = None              # S12 has no run: T1 keeps only S11
    match = match_association(table, _runs_rule())
    assert match.blank_sources == 1
    assert match.max_sources == 1
    assert match.output_columns == ("x_1", "x_2")
    # Z has no run problem and no target: it is not counted.
    assert match_association(_runs_table(), _runs_rule()).blank_sources == 0


def test_the_editor_learns_whether_a_rule_is_one_to_one_or_one_to_many():
    """一个来源带到几个目标行：max_targets 是最多带到几行，shared_sources 是这样的来源有几个。"""
    one_to_many = _runs_rule(
        discriminator=None, source_filter=_filter("kind", "anat"), target_filter=_filter("kind", "func"),
    )
    match = match_association(_runs_table(), one_to_many)
    # T1 feeds S11 and S12, T2 feeds S22; Z (subses 99) has no source.
    assert (match.max_sources, match.max_targets, match.shared_sources) == (1, 2, 1)
    one_to_one = match_association(
        _runs_table(), _runs_rule(discriminator=None, source_filter=_filter("val", "b")),
    )
    assert (one_to_one.max_targets, one_to_one.shared_sources) == (1, 0)
