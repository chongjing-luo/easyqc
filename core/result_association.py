"""Read-only links between two filtered groups of the results table.

A rule picks a source group and a target group of the results table (the
master list plus ``Module.rater.field`` result columns) with two filters,
joins them by one or more column pairs, like the ``by`` of R's
``left_join``, and shows chosen source columns as new columns on the target
rows. Example: the structural scan's ``AnatQC.r1.score1`` shown on both
functional runs of the same subject and session.

One source may feed many targets, but a target takes at most one source,
unless the rule names one or more discriminator columns: then the source
rows matched to one target row are told apart by those columns and each gets
its own output columns. A row never matches itself.

Pure functions, no I/O. Outputs are derived display columns rebuilt on every
refresh; ratings and the master list are never changed.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import re
from types import MappingProxyType
from typing import Any

import pandas as pd
from pandas.api import types as ptypes
from pandas.api.types import is_scalar

from core.module_filter import resolve_module_filter_identities
from core.rating_identity import validate_easyqcid, validate_module_name, validate_rater
from core.subject_import import key_text
from core.table_view_service import filter_condition_columns
from models.rating import Rating
from models.result_association import (
    AssociationSource, DEFAULT_OUTPUT_SUFFIX, RANK_PLACEHOLDER, SUFFIX_PLACEHOLDER,
    ResultAssociationRule, is_reserved_output,
)
from models.table_view_state import filter_expression_from_json_object


# ``Module.rater.field``: a result column of the wide results table.
RESULT_COLUMN = re.compile(r"(?P<module>[^.]+)\.(?P<rater>[^.]+)\.(?:score\d+|tag\d+|notes|time)\Z")
_RATING_VALUE = re.compile(r"\.(?:score\d+|tag\d+|notes|time)$")
MAX_CONFLICT_EXAMPLES = 3
# New columns of one rule: a table of more is not something to look at, and
# building it takes minutes and gigabytes.
MAX_GENERATED_COLUMNS = 1000
# The kinds of AssociationConflict.
CONFLICT_MANY_TO_ONE = "many_to_one"
CONFLICT_REPEATED_DISCRIMINATOR = "repeated_discriminator"
# A discriminated rule whose generated names cannot be used this time (they
# repeat, or clash with a column); only reported when refreshing.
CONFLICT_NAMES = "names"
# Suggested discriminator columns making more column groups than this are
# left out: a column unique to every row tells the sources apart, but as one
# column group per row.
MAX_SUGGESTED_GROUPS = 12


class _GeneratedNameError(ValueError):
    """The names a discriminated rule expands to cannot be used.

    They depend on the data, so a refresh reports them instead of failing the
    whole project (see :func:`project_associations`).
    """


@dataclass(frozen=True)
class AssociationConflict:
    """Target rows of one rule that cannot take their sources.

    ``kind`` is ``CONFLICT_MANY_TO_ONE`` for target rows that match more than
    one source (not allowed unless the rule has a discriminator column), or
    ``CONFLICT_REPEATED_DISCRIMINATOR`` for target rows whose matched sources
    repeat a discriminator value (with several columns: the same value in every
    column, written joined by ``_``). ``examples`` (many-to-one) holds up to
    three (target easyqcid, source easyqcids); ``repeated`` (the other kind)
    up to three (target easyqcid, repeated value, source easyqcids).
    """

    rule_id: str
    rule_name: str
    targets: tuple[str, ...]
    examples: tuple[tuple[str, tuple[str, ...]], ...]
    kind: str = CONFLICT_MANY_TO_ONE
    repeated: tuple[tuple[str, str, tuple[str, ...]], ...] = ()
    # CONFLICT_NAMES only: why the rule made no columns this time.
    reason: str = ""


@dataclass(frozen=True)
class AssociationProjection:
    """Detached derived cells plus immutable exact references, in table order.

    ``conflicts`` lists, per rule, target rows left blank because they match
    several sources (or, with a discriminator, repeat a value), and
    discriminated rules that made no columns because their names clash.
    """

    columns: pd.DataFrame
    sources_by_easyqcid: Mapping[str, tuple[AssociationSource, ...]]
    conflicts: tuple[AssociationConflict, ...] = ()


@dataclass(frozen=True)
class AssociationMatch:
    """How one rule lines up, for the editor's summary."""

    source_rows: int
    target_rows: int
    matched_targets: int
    multiple_targets: int
    conflict: AssociationConflict | None = None
    # Rules with a discriminator column only: the source rows matched in all,
    # and the new columns the output names expand to.
    matched_sources: int = 0
    output_columns: tuple[str, ...] = ()
    # The most source rows one target row matches (1 when every target row
    # takes one source at most, 0 when none matched).
    max_sources: int = 0
    # Rules without a discriminator whose target rows match several sources:
    # columns that alone tell those sources apart, each with the number of
    # column groups it would make, fewest first (see suggest_discriminators).
    suggestions: tuple[tuple[str, int], ...] = ()
    # Rules with a discriminator: source rows that matched a target row but
    # are left out because a discriminator column is blank.
    blank_sources: int = 0
    # One-to-many: the most target rows one source row feeds, and how many
    # source rows feed more than one (both 0 or 1 for one-to-one).
    max_targets: int = 0
    shared_sources: int = 0


@dataclass(frozen=True)
class _DiscriminatedMatch:
    """One discriminated rule lined up on the table."""

    # Target row position -> (values joined by _, source row position), sorted by them.
    matched: Mapping[int, tuple[tuple[str, int], ...]]
    # Source row position -> the slot of its combination of values among the rule's.
    slots: Mapping[int, int]
    # output name + suffix: per field, then per value.
    names: tuple[str, ...]
    conflict: AssociationConflict | None
    source_rows: int
    target_rows: int
    # Source rows left out because a discriminator column is blank, though
    # their key matches some target row.
    blank_sources: int = 0


def association_table(subjects: pd.DataFrame, aggregated: pd.DataFrame) -> pd.DataFrame:
    """The results table rules read: master columns plus result columns.

    ``aggregated`` is the wide rating table (``RatingService`` ``qctable``);
    only ``Module.rater.scoreN/tagN/notes/time`` columns are kept from it.
    """

    subject_columns = [str(column) for column in subjects.columns]
    rating_columns = [
        str(column)
        for column in aggregated.columns
        if str(column) not in subject_columns and _RATING_VALUE.search(str(column))
    ]
    return aggregated.loc[:, subject_columns + rating_columns].copy(deep=True)


def _validate_rules(rules: Sequence[ResultAssociationRule]) -> None:
    if not isinstance(rules, (list, tuple)):
        raise ValueError("association rules must be a sequence of ResultAssociationRule")
    identifiers: set[str] = set()
    outputs: set[str] = set()
    for rule in rules:
        if not isinstance(rule, ResultAssociationRule):
            raise ValueError("association rules must contain ResultAssociationRule objects")
        if rule.rule_id in identifiers:
            raise ValueError(f"duplicate association rule_id: {rule.rule_id!r}")
        identifiers.add(rule.rule_id)
        # A rule that is off makes no columns: another may use its names.
        for _, output in rule.fields if rule.enabled else ():
            # A discriminated rule shows output + suffix, never the bare name.
            if not rule.discriminator and output in outputs:
                raise ValueError(f"新列名重复: {output!r}")
            outputs.add(output)
        filter_expression_from_json_object(rule.source_filter)
        filter_expression_from_json_object(rule.target_filter)


def parse_association_rules(payload: object) -> tuple[ResultAssociationRule, ...]:
    """Read a settings rule array without I/O or mutation; invalid input raises.

    Earlier-format rules are converted (see ``ResultAssociationRule.from_dict``).
    Column checks need the results table and belong to project_associations.
    """

    if not isinstance(payload, (list, tuple)):
        raise ValueError("result_associations must be an array")
    rules = tuple(ResultAssociationRule.from_dict(item) for item in payload)
    _validate_rules(rules)
    return rules


def filter_columns(payload: dict[str, Any] | None) -> set[str]:
    """Columns an enabled condition of a saved filter reads."""

    expression = filter_expression_from_json_object(payload)
    return {
        column
        for group in expression.groups
        for condition in group.conditions
        if condition.enabled
        for column in (filter_condition_columns(condition) or ())
    }


def rule_columns(rule: ResultAssociationRule) -> set[str]:
    """Every results-table column a rule reads (keys, copied columns, filters)."""

    columns = {column for pair in rule.keys for column in pair}
    columns.update(source for source, _output in rule.fields)
    columns.update(rule.discriminator)
    columns.update(filter_columns(rule.source_filter))
    columns.update(filter_columns(rule.target_filter))
    return columns


def missing_list_columns(rule: ResultAssociationRule, available: Iterable[object]) -> list[str]:
    """List columns a rule reads that are not among ``available``, sorted.

    Result columns (``Module.rater.field``) are never missing: they come from
    ratings, and are blank until somebody rates.
    """

    present = set(available)
    return sorted(
        column for column in rule_columns(rule)
        if column not in present and RESULT_COLUMN.fullmatch(column) is None
    )


def result_modules(rule: ResultAssociationRule) -> tuple[tuple[str, str], ...]:
    """(module, rater) of the result columns a rule copies, in field order."""

    found: dict[tuple[str, str], None] = {}
    for source, _output in rule.fields:
        match = RESULT_COLUMN.fullmatch(source)
        if match is not None:
            found[(match["module"], match["rater"])] = None
    return tuple(found)


def _prepare_table(table: pd.DataFrame, rules: Sequence[ResultAssociationRule]) -> pd.DataFrame:
    """Validate the table and add blank stand-ins for result columns not rated yet."""

    if not isinstance(table, pd.DataFrame):
        raise TypeError("association table must be a pandas DataFrame")
    if table.columns.has_duplicates:
        raise ValueError("association table contains duplicate columns")
    if "easyqcid" not in table.columns:
        raise ValueError("association table requires easyqcid")
    _validate_rules(rules)
    seen: set[str] = set()
    for identity in table["easyqcid"].tolist():
        validate_easyqcid(identity)
        if identity in seen:
            raise ValueError(f"duplicate master easyqcid: {identity!r}")
        seen.add(identity)
    missing: list[str] = []
    for rule in rules:
        absent = missing_list_columns(rule, table.columns)
        if absent:
            raise ValueError(f"结果关联用到的列不在总表中：{', '.join(absent)}")
        # A result column nobody has rated yet: blank, not an error.
        missing.extend(
            column for column in sorted(rule_columns(rule))
            if column not in table.columns and column not in missing
        )
        for _, output in rule.fields:
            # A discriminated rule shows output + suffix, never the bare name.
            if not rule.discriminator and output in table.columns:
                raise ValueError(f"关联的新列名与总表中的列重名：{output}")
    if not missing:
        return table
    extra = pd.DataFrame({column: [None] * len(table) for column in missing}, index=table.index)
    return pd.concat([table, extra], axis=1)


def _keys(
    table: pd.DataFrame,
    columns: tuple[str, ...],
    rule: ResultAssociationRule,
) -> list[tuple[str, ...] | None]:
    """Each row's key under ``rule``; a blank part means no key."""

    parts = []
    for column in columns:
        texts = []
        for value in table[column].tolist():
            if not is_scalar(value):
                raise ValueError(f"association key column {column!r} must contain scalar values")
            text = key_text(value, trim=rule.trim)
            texts.append(text.casefold() if rule.ignore_case else text)
        parts.append(texts)
    # Blank or spaces-only parts never form a key, trimmed or not.
    return [None if any(not text.strip() for text in row) else tuple(row) for row in zip(*parts)]


def _check_scalars(table: pd.DataFrame, column: str) -> None:
    for value in table[column].tolist():
        if not is_scalar(value):
            raise ValueError("association source columns must contain scalar values")


def _match_rule(
    table: pd.DataFrame,
    rule: ResultAssociationRule,
) -> tuple[list[int], AssociationConflict | None, int, int]:
    """Each row's single source position (``-1``: none), plus any conflict.

    A target row never matches itself, even when it is in both groups.
    Also returns the sizes of the source and target groups.
    """

    identities = [str(identity) for identity in table["easyqcid"].tolist()]
    sources = set(resolve_module_filter_identities(
        table, filter_expression_from_json_object(rule.source_filter),
    ))
    targets = set(resolve_module_filter_identities(
        table, filter_expression_from_json_object(rule.target_filter),
    ))
    source_keys = _keys(table, tuple(source for source, _target in rule.keys), rule)
    target_keys = _keys(table, tuple(target for _source, target in rule.keys), rule)
    grouped: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for position, (identity, key) in enumerate(zip(identities, source_keys)):
        if identity in sources and key is not None:
            grouped[key].append(position)
    chosen = [-1] * len(identities)
    conflicted: list[int] = []
    for position, (identity, key) in enumerate(zip(identities, target_keys)):
        if identity not in targets or key is None or key not in grouped:
            continue
        members = grouped[key]
        own = identity in sources and source_keys[position] == key
        count = len(members) - (1 if own else 0)
        if count == 1:
            chosen[position] = members[0] if members[0] != position else members[1]
        elif count > 1:
            conflicted.append(position)
    conflict = None
    if conflicted:
        examples = tuple(
            (
                identities[position],
                tuple(
                    identities[member]
                    for member in grouped[target_keys[position]]
                    if member != position
                ),
            )
            for position in conflicted[:MAX_CONFLICT_EXAMPLES]
        )
        conflict = AssociationConflict(
            rule.rule_id, rule.name, tuple(identities[position] for position in conflicted), examples,
        )
    return chosen, conflict, len(sources), len(targets)


def _source_groups(
    table: pd.DataFrame,
    rule: ResultAssociationRule,
) -> dict[int, list[int]]:
    """Each matched target row's source rows (positions), the row itself left out.

    The same matching as :func:`_match_rule`, keeping every source instead of
    one; the discriminator columns are not looked at.
    """

    identities = [str(identity) for identity in table["easyqcid"].tolist()]
    sources = set(resolve_module_filter_identities(
        table, filter_expression_from_json_object(rule.source_filter),
    ))
    targets = set(resolve_module_filter_identities(
        table, filter_expression_from_json_object(rule.target_filter),
    ))
    source_keys = _keys(table, tuple(source for source, _target in rule.keys), rule)
    target_keys = _keys(table, tuple(target for _source, target in rule.keys), rule)
    grouped: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for position, (identity, key) in enumerate(zip(identities, source_keys)):
        if identity in sources and key is not None:
            grouped[key].append(position)
    groups: dict[int, list[int]] = {}
    for position, (identity, key) in enumerate(zip(identities, target_keys)):
        if identity not in targets or key is None or key not in grouped:
            continue
        members = [member for member in grouped[key] if member != position]
        if members:
            groups[position] = members
    return groups


def suggest_discriminators(
    table: pd.DataFrame,
    rule: ResultAssociationRule,
    groups: Mapping[int, Sequence[int]] | None = None,
) -> tuple[tuple[str, int], ...]:
    """Columns that alone tell apart the sources of every many-to-one target row.

    A column qualifies when, for each target row matching several source rows,
    those rows all have a value in it and no two share one (compared like the
    keys: trimmed and case-folded as the rule says). Each comes with the number
    of distinct values over all matched sources, which is the number of column
    groups it would make; columns making more than ``MAX_SUGGESTED_GROUPS``
    are left out. Fewest groups first, then table order. The key columns,
    easyqcid and rating result columns are never suggested. Empty when no
    target row matches several sources.
    """

    if groups is None:
        groups = _source_groups(_prepare_table(table, (rule,)), rule)
    several = [members for members in groups.values() if len(members) > 1]
    if not several:
        return ()
    matched = sorted({member for members in groups.values() for member in members})
    excluded = {"easyqcid", *(column for pair in rule.keys for column in pair)}
    found: list[tuple[int, int, str]] = []
    for order, column in enumerate(map(str, table.columns)):
        if column in excluded or RESULT_COLUMN.fullmatch(column) is not None:
            continue
        values = table[column].tolist()
        if not all(is_scalar(values[member]) for member in matched):
            continue

        def compared(position: int) -> str:
            text = key_text(values[position], trim=rule.trim)
            return text.casefold() if rule.ignore_case else text

        apart = True
        for members in several:
            texts = [compared(member) for member in members]
            if any(not text.strip() for text in texts) or len(set(texts)) < len(texts):
                apart = False
                break
        if not apart:
            continue
        kinds = {compared(member) for member in matched} - {""}
        if len(kinds) <= MAX_SUGGESTED_GROUPS:
            found.append((len(kinds), order, column))
    return tuple((column, count) for count, _order, column in sorted(found))


def _clashing_names_message(rule: ResultAssociationRule, names: Sequence[str]) -> str:
    return f"关联“{rule.name}”：新列名重复：{', '.join(sorted(names))}"


def _check_generated_names(rule: ResultAssociationRule, names: Sequence[str]) -> None:
    """output + suffix must stay distinct, dot-free and not a built-in column."""

    counts = Counter(names)
    repeats = sorted(name for name, count in counts.items() if count > 1)
    if repeats:
        raise _GeneratedNameError(_clashing_names_message(rule, repeats))
    # Values are written with "_" for ".", and a suffix cannot hold a dot, so
    # this only guards the rule: "Module.rater.field" names are ratings'.
    dotted = sorted(name for name in names if "." in name)
    if dotted:
        raise _GeneratedNameError(f"关联“{rule.name}”：新列名里不能有点：{', '.join(dotted)}")
    reserved = sorted(name for name in names if is_reserved_output(name))
    if reserved:
        raise _GeneratedNameError(f"关联“{rule.name}”：新列名是保留名字：{', '.join(reserved)}")


_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\Z")


def _rank_order_key(shown: str, normalized: str) -> tuple[int, float | str, str]:
    """Sort key for ``{index}``: numbers by value first, then other texts.

    ``shown`` is the value as written (trimmed); ``normalized`` as compared
    (trimmed, case-folded when the rule says so). A value that reads as a
    number sorts at its numeric value, ahead of every text that does not.
    """

    text = shown.strip()
    if _NUMBER.fullmatch(text):
        return (0, float(text), normalized)
    return (1, 0.0, normalized)


def _rank_key(shown: Sequence[str], compared: Sequence[str]) -> tuple[tuple[int, float | str, str], ...]:
    """Sort key of one combination of discriminator values: column by column."""

    return tuple(_rank_order_key(text, fold) for text, fold in zip(shown, compared))


def _name_part(value: str) -> str:
    """A discriminator value as written in a column name: "." becomes "_"."""

    return value.replace(".", "_")


def _expand_suffix(suffix: str, shown: Sequence[str], rank: str, columns: Sequence[str]) -> str:
    """The suffix as written for one combination of discriminator values.

    ``{value}`` is every column's value joined by ``_``, ``{value:column}`` one
    column's value and ``{index}`` the rank. A dot in a value is written as
    ``_`` (``1.5`` gives ``_1_5``): a dot in a column name would read as a
    rating column. One pass over the suffix, so a value that itself reads like
    a placeholder stays as written.
    """

    def fill(match: re.Match[str]) -> str:
        if match[0] == RANK_PLACEHOLDER:
            return rank
        if match[1] is None:
            return "_".join(map(_name_part, shown))
        return _name_part(shown[columns.index(match[1])])

    return SUFFIX_PLACEHOLDER.sub(fill, suffix)


def _match_discriminated_rule(
    table: pd.DataFrame,
    rule: ResultAssociationRule,
) -> _DiscriminatedMatch:
    """Line up the source rows of every target row by the discriminator columns.

    A target never matches itself, and source rows where any discriminator
    column is blank take no part. The sources of one target are told apart by
    the normalized values of the discriminator columns (like keys); a target
    whose sources repeat a combination of values is left out and reported.
    ``{index}`` is the rank of the combination among all those matched in the
    rule, ordered by the first column, then the next, so one combination keeps
    one suffix on every target row.
    """

    identities = [str(identity) for identity in table["easyqcid"].tolist()]
    sources = set(resolve_module_filter_identities(
        table, filter_expression_from_json_object(rule.source_filter),
    ))
    targets = set(resolve_module_filter_identities(
        table, filter_expression_from_json_object(rule.target_filter),
    ))
    source_keys = _keys(table, tuple(source for source, _target in rule.keys), rule)
    target_keys = _keys(table, tuple(target for _source, target in rule.keys), rule)
    compared_columns: list[list[str]] = []
    shown_columns: list[list[str]] = []
    for column in rule.discriminator:
        values = table[column].tolist()
        for value in values:
            if not is_scalar(value):
                raise ValueError(
                    f"association discriminator column {column!r} must contain scalar values"
                )
        texts = [key_text(value, trim=rule.trim) for value in values]
        compared_columns.append([
            text.casefold() if rule.ignore_case else text for text in texts
        ])
        shown_columns.append([key_text(value, trim=True) for value in values])
    # Row -> its value in every discriminator column, as compared and as shown.
    compared = list(zip(*compared_columns))
    shown = list(zip(*shown_columns))
    grouped: dict[tuple[str, ...], list[int]] = defaultdict(list)
    target_key_set = {
        key for identity, key in zip(identities, target_keys)
        if identity in targets and key is not None
    }
    blank_sources = 0
    for position, (identity, key) in enumerate(zip(identities, source_keys)):
        if identity not in sources or key is None:
            continue
        # Blank or spaces-only values (in any column) never tell rows apart,
        # trimmed or not. Such rows are counted when a target row would have
        # taken them, so the editor can say they were left out.
        if all(text.strip() for text in compared[position]):
            grouped[key].append(position)
        elif key in target_key_set:
            blank_sources += 1
    matched: dict[int, list[tuple[str, int]]] = {}
    repeated: list[tuple[str, str, tuple[str, ...]]] = []
    conflicted: list[int] = []
    for position, (identity, key) in enumerate(zip(identities, target_keys)):
        if identity not in targets or key is None or key not in grouped:
            continue
        by_value: dict[tuple[str, ...], list[int]] = defaultdict(list)
        for member in grouped[key]:
            if member != position:
                by_value[compared[member]].append(member)
        if not by_value:
            continue
        again = [members for members in by_value.values() if len(members) > 1]
        if again:
            conflicted.append(position)
            if len(repeated) < MAX_CONFLICT_EXAMPLES:
                members = again[0]
                repeated.append((
                    identity, "_".join(shown[members[0]]),
                    tuple(identities[member] for member in members),
                ))
            continue
        # Same order as the ranks: every target row lists its sources by it.
        matched[position] = sorted(
            (("_".join(shown[members[0]]), members[0]) for members in by_value.values()),
            key=lambda pair: _rank_key(shown[pair[1]], compared[pair[1]]),
        )
    conflict = None
    if conflicted:
        conflict = AssociationConflict(
            rule.rule_id, rule.name, tuple(identities[position] for position in conflicted), (),
            kind=CONFLICT_REPEATED_DISCRIMINATOR, repeated=tuple(repeated),
        )
    # One slot per distinct combination, and the shown text of each.
    # Combinations order by the first column, then the next; a column orders
    # as numbers when its values all read as numbers ("run" 10 after 2, not
    # before), otherwise numbers first and the other texts after them.
    first: dict[tuple[str, ...], tuple[str, ...]] = {}
    for pairs in matched.values():
        for _text, member in pairs:
            first.setdefault(compared[member], shown[member])
    ordered = sorted(first, key=lambda value: _rank_key(first[value], value))
    slot_of = {value: slot for slot, value in enumerate(ordered)}
    ranks = {value: str(slot + 1) for slot, value in enumerate(ordered)}
    count = len(ordered) * len(rule.fields)
    if count > MAX_GENERATED_COLUMNS:
        raise _GeneratedNameError(
            f"关联“{rule.name}”：区分列有 {len(ordered):,} 种取值，会生成 {count:,} 列，"
            f"超过上限 {MAX_GENERATED_COLUMNS:,} 列。请换一列取值较少的列来区分"
        )
    suffix = DEFAULT_OUTPUT_SUFFIX if rule.output_suffix is None else rule.output_suffix
    expansions = [
        _expand_suffix(suffix, first[value], ranks[value], rule.discriminator)
        for value in ordered
    ]
    # Values that hold "_" can join into the same text as other values:
    # ("a_b", "c") and ("a", "b_c") both give "a_b_c". That is not the usual
    # "the same name twice" (a suffix that leaves a column out); it gets its
    # own message, because the way out is to keep the columns apart.
    alike: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    for expansion, value in zip(expansions, ordered):
        alike[expansion].append(first[value])
    joined_alike = {
        expansion: values
        for expansion, values in alike.items()
        if len(values) > 1 and all(
            any("_" in value for value in values_one) for values_one in values
        )
    }
    if joined_alike:
        examples = "; ".join(
            f"{expansion} ← " + " / ".join(" + ".join(values_one) for values_one in values)
            for expansion, values in list(joined_alike.items())[:MAX_CONFLICT_EXAMPLES]
        )
        # The placeholders are named like the two real slots ({name}, {examples});
        # the spelled suffixes stay single-braced like the dot message below.
        raise _GeneratedNameError(
            f"关联“{rule.name}”：几个不同的区分列组合展开成了同一个后缀（{examples}）。"
            "区分列的值里含有下划线时，用值写的后缀会把它们连混："
            "后缀改用 {index}，或者把各列的值分开写"
        )
    names = tuple(
        output + expansion for _source, output in rule.fields for expansion in expansions
    )
    _check_generated_names(rule, names)
    return _DiscriminatedMatch(
        matched={position: tuple(pairs) for position, pairs in matched.items()},
        slots={
            member: slot_of[compared[member]]
            for pairs in matched.values()
            for _text, member in pairs
        },
        names=names,
        conflict=conflict,
        source_rows=len(sources),
        target_rows=len(targets),
        blank_sources=blank_sources,
    )


def _discriminated_values(
    positional: pd.DataFrame,
    index: pd.Index,
    rule: ResultAssociationRule,
    found: _DiscriminatedMatch,
) -> dict[str, pd.Series]:
    """The new columns of one discriminated rule, on the table's rows."""

    width = len(found.names) // len(rule.fields)
    columns: dict[str, pd.Series] = {}
    for field, (source, _output) in enumerate(rule.fields):
        _check_scalars(positional, source)
        # The source's own values, as in the single-source branch: integers
        # use the nullable type so 21 does not become 21.0.
        series = positional[source]
        if ptypes.is_integer_dtype(series.dtype) and not isinstance(
            series.dtype, pd.api.extensions.ExtensionDtype
        ):
            series = series.astype("UInt64" if ptypes.is_unsigned_integer_dtype(series.dtype) else "Int64")
        choosers = [[-1] * len(positional) for _ in range(width)]
        for position, pairs in found.matched.items():
            for _text, member in pairs:
                choosers[found.slots[member]][position] = member
        for slot, chooser in enumerate(choosers):
            values = series.reindex(chooser)
            columns[found.names[field * width + slot]] = pd.Series(values.array, index=index)
    return columns


def conflict_message(conflict: AssociationConflict) -> str:
    """Why a rule cannot be saved: targets that cannot take their sources."""

    if conflict.kind == CONFLICT_NAMES:
        return conflict.reason
    if conflict.kind == CONFLICT_REPEATED_DISCRIMINATOR:
        # Value and IDs only, with ASCII separators: the same in both languages.
        examples = "; ".join(
            f"{target} ← {value}: {', '.join(sources)}"
            for target, value, sources in conflict.repeated
        ) + ("…" if len(conflict.targets) > len(conflict.repeated) else "")
        return (
            f"关联“{conflict.rule_name}”：{len(conflict.targets)} 个目标行对上的来源行在区分列上重复（{examples}）。"
            "同一个目标行对上的来源行，区分列的值必须互不相同；换一列区分，或用来源筛选把重复的行分开"
        )
    # IDs only, with ASCII separators: the same in both languages.
    examples = "; ".join(
        f"{target} ← {', '.join(sources)}" for target, sources in conflict.examples
    ) + ("…" if len(conflict.targets) > len(conflict.examples) else "")
    return (
        f"关联“{conflict.rule_name}”：{len(conflict.targets)} 个目标行对上了多个来源（{examples}）。"
        "不设区分列时，一个目标行只能对上一个来源；选一个区分列把这些来源分开（每个来源一组新列），"
        "或用来源筛选只留一个"
    )


def match_association(table: pd.DataFrame, rule: ResultAssociationRule) -> AssociationMatch:
    """Counts for the editor: group sizes, matched targets and conflicts.

    Also how the rule lines up: the most sources one target row matches, and,
    for a rule without a discriminator whose target rows match several
    sources, the columns that could tell them apart.
    """

    table = _prepare_table(table, (rule,))
    if rule.discriminator:
        found = _match_discriminated_rule(table, rule)
        return AssociationMatch(
            source_rows=found.source_rows,
            target_rows=found.target_rows,
            matched_targets=len(found.matched),
            multiple_targets=0 if found.conflict is None else len(found.conflict.targets),
            conflict=found.conflict,
            matched_sources=sum(len(pairs) for pairs in found.matched.values()),
            output_columns=found.names,
            max_sources=max((len(pairs) for pairs in found.matched.values()), default=0),
            blank_sources=found.blank_sources,
            **_fan_out(
                member for pairs in found.matched.values() for _text, member in pairs
            ),
        )
    chosen, conflict, source_rows, target_rows = _match_rule(table, rule)
    groups = _source_groups(table, rule)
    most = max((len(members) for members in groups.values()), default=0)
    return AssociationMatch(
        source_rows=source_rows,
        target_rows=target_rows,
        matched_targets=sum(1 for position in chosen if position >= 0),
        multiple_targets=0 if conflict is None else len(conflict.targets),
        conflict=conflict,
        max_sources=most,
        suggestions=suggest_discriminators(table, rule, groups) if most > 1 else (),
        **_fan_out(position for position in chosen if position >= 0),
    )


def _fan_out(sources_taken: Iterable[int]) -> dict[str, int]:
    """``max_targets``/``shared_sources`` from the source row each target took."""

    counts = Counter(sources_taken)
    return {
        "max_targets": max(counts.values(), default=0),
        "shared_sources": sum(1 for count in counts.values() if count > 1),
    }


def project_associations(
    table: pd.DataFrame,
    ratings: Sequence[Rating],
    rules: Sequence[ResultAssociationRule],
    *,
    strict: bool = False,
) -> AssociationProjection:
    """Show source columns on matched target rows without adding rows.

    Input: the results table (see :func:`association_table`), raw ratings
    (only to mark which source entries have a saved rating) and validated
    rules. Output: easyqcid plus one column per field, in the table's order
    and index, and the source entry behind every target row.

    A target row with one source shows that source's value unchanged (same
    type; blank stays blank); with none it is empty. A target row matching
    several sources is left empty and reported in ``conflicts``; with
    ``strict`` (used when saving) it raises ValueError instead. Rules read
    only the table, never another rule's output. Rules that are off are
    skipped: no columns, and no check of the columns they read.

    A rule with one or more discriminator columns gives every source row
    matched to a target row its own columns (output name + suffix); only
    names used on some target row are made. Those names must be distinct from
    each other and from every other rule's outputs: with ``strict`` a clash
    raises ValueError; otherwise the rule makes no columns and the clash is
    reported in ``conflicts`` (kind ``CONFLICT_NAMES``), as is a generated
    name that is already a column of the table.
    """

    _validate_rules(rules)
    rules = tuple(rule for rule in rules if rule.enabled)
    table = _prepare_table(table, rules)
    rating_index: set[tuple[str, str, str]] = set()
    for rating in ratings:
        if not isinstance(rating, Rating):
            raise TypeError("association ratings must contain Rating objects")
        identity = (
            validate_easyqcid(rating.easyqcid),
            validate_module_name(rating.module_name),
            validate_rater(rating.rater),
        )
        if identity in rating_index:
            raise ValueError(f"duplicate rating identity: {identity!r}")
        rating_index.add(identity)

    identities = [str(identity) for identity in table["easyqcid"].tolist()]
    positional = table.reset_index(drop=True)
    columns = table.loc[:, ["easyqcid"]].copy(deep=True)
    conflicts: list[AssociationConflict] = []
    source_groups: list[tuple[AssociationSource, ...]] = []
    matched_groups: dict[str, list[int]] = {identity: [] for identity in identities}
    # A discriminated rule makes output + suffix; whatever the rule order,
    # none of those names may be a plain rule's output name.
    plain_outputs = {
        output for rule in rules if not rule.discriminator for _source, output in rule.fields
    }
    for rule in rules:
        if rule.discriminator:
            # The names come from the data: values that appear after the rule
            # was saved can make them repeat or clash. Saving refuses that;
            # a refresh leaves this rule's columns out and reports it, so the
            # project still opens and the rule can be changed.
            try:
                found = _match_discriminated_rule(table, rule)
                clashes = sorted(
                    name for name in found.names
                    if name in columns.columns or name in plain_outputs
                    or (not strict and name in table.columns)
                )
                if clashes:
                    raise _GeneratedNameError(_clashing_names_message(rule, clashes))
            except _GeneratedNameError as exc:
                if strict:
                    raise
                conflicts.append(AssociationConflict(
                    rule.rule_id, rule.name, (), (), kind=CONFLICT_NAMES,
                    reason=f"关联“{rule.name}”这次没有生成新列：{exc}",
                ))
                continue
            if found.conflict is not None:
                if strict:
                    raise ValueError(conflict_message(found.conflict))
                conflicts.append(found.conflict)
            # Many columns at once: one concatenation, not one insertion each.
            made = pd.DataFrame(
                _discriminated_values(positional, table.index, rule, found), copy=False,
            )
            if not made.empty:
                columns = pd.concat([columns, made], axis=1)
            modules = result_modules(rule)
            if not modules:
                continue
            # Every matched source row is a navigation entry of its target,
            # as the single source of the branch below.
            group_of: dict[int, int] = {}
            for position, pairs in found.matched.items():
                identity = identities[position]
                for _text, member in pairs:
                    if member not in group_of:
                        group_of[member] = len(source_groups)
                        source_groups.append(tuple(
                            AssociationSource(
                                rule.rule_id, rule.name, identities[member], module, rater,
                                (identities[member], module, rater) in rating_index,
                            )
                            for module, rater in modules
                        ))
                    matched_groups[identity].append(group_of[member])
            continue
        chosen, conflict, _source_rows, _target_rows = _match_rule(table, rule)
        if conflict is not None:
            if strict:
                raise ValueError(conflict_message(conflict))
            conflicts.append(conflict)
        for source, output in rule.fields:
            _check_scalars(table, source)
            # The source's own values; unmatched rows get missing values.
            # Integers use the nullable type so 21 does not become 21.0.
            series = positional[source]
            if ptypes.is_integer_dtype(series.dtype) and not isinstance(
                series.dtype, pd.api.extensions.ExtensionDtype
            ):
                series = series.astype("UInt64" if ptypes.is_unsigned_integer_dtype(series.dtype) else "Int64")
            values = series.reindex(chosen)
            columns[output] = pd.Series(values.array, index=table.index)
        modules = result_modules(rule)
        if not modules:
            continue
        group_of: dict[int, int] = {}
        for identity, member in zip(identities, chosen):
            if member < 0:
                continue
            if member not in group_of:
                group_of[member] = len(source_groups)
                source_groups.append(tuple(
                    AssociationSource(
                        rule.rule_id, rule.name, identities[member], module, rater,
                        (identities[member], module, rater) in rating_index,
                    )
                    for module, rater in modules
                ))
            matched_groups[identity].append(group_of[member])

    # Identical target matches share one immutable tuple of references.
    combinations: dict[tuple[int, ...], tuple[AssociationSource, ...]] = {(): ()}
    sources: dict[str, tuple[AssociationSource, ...]] = {}
    for identity, group_indices in matched_groups.items():
        signature = tuple(group_indices)
        if signature not in combinations:
            combinations[signature] = (
                source_groups[signature[0]]
                if len(signature) == 1
                else tuple(source for index in signature for source in source_groups[index])
            )
        sources[identity] = combinations[signature]
    return AssociationProjection(
        columns=columns,
        sources_by_easyqcid=MappingProxyType(sources),
        conflicts=tuple(conflicts),
    )


def project_usable_associations(
    table: pd.DataFrame,
    ratings: Sequence[Rating],
    rules: Sequence[ResultAssociationRule],
) -> tuple[AssociationProjection, tuple[str, ...]]:
    """:func:`project_associations` for a project being read.

    A saved rule the table no longer fits (a list column it reads is gone, as
    in a project cloned without its list, or a new column name is now a list
    column) is left out, with one message saying why, so the project still
    opens and the rule can be changed there. The other rules work as usual.
    """

    try:
        return project_associations(table, ratings, rules), ()
    except (TypeError, ValueError):
        pass
    usable: list[ResultAssociationRule] = []
    messages: list[str] = []
    projection = project_associations(table, ratings, ())
    for rule in rules:
        try:
            projection = project_associations(table, ratings, (*usable, rule))
        except (TypeError, ValueError) as exc:
            messages.append(f"关联“{rule.name}”这次没有生成新列：{exc}")
        else:
            usable.append(rule)
    return projection, tuple(messages)


__all__ = [
    "AssociationConflict",
    "AssociationMatch",
    "AssociationProjection",
    "CONFLICT_MANY_TO_ONE",
    "CONFLICT_NAMES",
    "CONFLICT_REPEATED_DISCRIMINATOR",
    "MAX_SUGGESTED_GROUPS",
    "RESULT_COLUMN",
    "association_table",
    "conflict_message",
    "filter_columns",
    "match_association",
    "missing_list_columns",
    "parse_association_rules",
    "project_associations",
    "project_usable_associations",
    "result_modules",
    "rule_columns",
    "suggest_discriminators",
]
