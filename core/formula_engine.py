"""Vectorized evaluator for closed EasyQC Formula AST nodes."""

from __future__ import annotations

import datetime as _dt
import operator as scalar_operator
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Final, NamedTuple

import numpy as np
import pandas as pd

from core.custom_functions import (
    CustomFunction,
    custom_function_registry,
    normalize_result_value,
    row_error_text,
    typed_result_series,
)
from core.formula_parser import (
    FormulaError,
    FormulaNode,
    FormulaParser,
    FormulaValidationError,
    ParsedFormula,
)
from models.formula_function import (
    FORMULA_FUNCTION_ARITY,
    FORMULA_FUNCTION_CATALOG,
    FormulaFunctionSpec,
)


class FormulaEvaluationError(FormulaError):
    """Raised when strict materialization sees unresolved row errors."""


@dataclass(frozen=True, slots=True)
class FormulaEvaluation:
    """One row-aligned formula value plus explicit per-row errors."""

    values: pd.Series
    errors: pd.Series

    def __post_init__(self) -> None:
        if not isinstance(self.values, pd.Series):
            raise TypeError("公式结果必须是 Series")
        if not isinstance(self.errors, pd.Series):
            raise TypeError("公式错误必须是 Series")
        if not self.values.index.equals(self.errors.index):
            raise ValueError("公式结果与错误索引不一致")

    @property
    def has_errors(self) -> bool:
        return bool(self.errors.notna().any())

    def raise_for_errors(self, *, max_examples: int = 3) -> None:
        """Raise one bounded summary when unresolved row errors remain."""

        if type(max_examples) is not int or not 1 <= max_examples <= 10:
            raise ValueError("错误示例数量必须是 1 到 10 的整数")
        unresolved = self.errors.dropna()
        if unresolved.empty:
            return
        examples = "; ".join(
            f"索引 {index}: {message}"
            for index, message in unresolved.iloc[:max_examples].items()
        )
        raise FormulaEvaluationError(
            f"公式有 {len(unresolved)} 行无法处理（{examples}）"
        )


def _blank_errors(index: pd.Index) -> pd.Series:
    return pd.Series(pd.NA, index=index, dtype="string")


def _broadcast(value: object, index: pd.Index) -> pd.Series:
    return pd.Series([value] * len(index), index=index)


def _combine_errors(*error_series: pd.Series) -> pd.Series:
    """Keep the first row error while preserving the common index."""

    if not error_series:
        raise ValueError("至少需要一个错误序列")
    combined = _blank_errors(error_series[0].index)
    for errors in error_series:
        combined = combined.combine_first(errors.astype("string"))
    return combined


# Beyond this numpy answers NaN or infinity instead of an error.
MAX_ROUND_DIGITS: Final = 15


def _text_value_mask(values: pd.Series) -> pd.Series:
    """Identify actual text cells without a Python callback per row."""

    if isinstance(values.dtype, pd.StringDtype):
        return values.notna()
    if not pd.api.types.is_object_dtype(values.dtype):
        return pd.Series(False, index=values.index, dtype=bool)
    try:
        return values.str.startswith("", na=False).astype(bool)
    except (AttributeError, TypeError):
        return pd.Series(False, index=values.index, dtype=bool)


def _numeric_operand(
    operand: FormulaEvaluation,
    *,
    error_message: str,
    allow_text: bool = False,
) -> tuple[pd.Series, pd.Series]:
    """Return nullable numbers plus row errors for invalid values."""

    values = operand.values
    text_values = _text_value_mask(values)
    rejected_type = pd.Series(False, index=values.index, dtype=bool)
    if (
        pd.api.types.is_bool_dtype(values.dtype)
        or pd.api.types.is_datetime64_any_dtype(values.dtype)
        or pd.api.types.is_timedelta64_dtype(values.dtype)
    ):
        rejected_type = values.notna()
    elif pd.api.types.is_object_dtype(values.dtype) and pd.api.types.infer_dtype(
        values, skipna=True
    ) not in {"string", "integer", "floating", "mixed-integer-float", "decimal", "empty"}:
        # Cell by cell what the typed columns above refuse as a whole.
        rejected_type = values.map(
            lambda value: isinstance(
                value, (bool, np.bool_, _dt.date, _dt.timedelta, np.datetime64, np.timedelta64)
            )
        ).astype(bool) & values.notna()

    numeric = pd.to_numeric(values.mask(rejected_type), errors="coerce")
    numeric = pd.Series(numeric, index=values.index, dtype="Float64")
    # NaT would come through as the integer it is stored as.
    numeric = numeric.mask(values.isna(), pd.NA)
    invalid = values.notna() & numeric.isna()
    invalid |= text_values & numeric.isin([np.inf, -np.inf]).fillna(False)
    if not allow_text:
        invalid |= text_values
    invalid |= rejected_type

    errors = operand.errors.copy()
    errors = errors.mask(invalid & errors.isna(), error_message)
    numeric = numeric.mask(errors.notna(), pd.NA)
    return numeric, errors


def _boolean_operand(
    operand: FormulaEvaluation,
    *,
    error_message: str,
) -> tuple[pd.Series, pd.Series]:
    """Return nullable booleans with deterministic whole-column typing.

    An empty cell is neither an error nor true: it stays empty, and a condition
    that comes out empty counts as not met.
    """

    values = operand.values
    inferred = pd.api.types.infer_dtype(values, skipna=True)
    is_boolean = pd.api.types.is_bool_dtype(values.dtype) or inferred == "boolean"
    if is_boolean:
        boolean_values = values.astype("boolean")
        invalid = pd.Series(False, index=values.index, dtype=bool)
    else:
        boolean_values = pd.Series(
            pd.NA,
            index=values.index,
            dtype="boolean",
        )
        invalid = values.notna()

    errors = operand.errors.copy()
    errors = errors.mask(invalid & errors.isna(), error_message)
    boolean_values = boolean_values.mask(errors.notna(), pd.NA)
    return boolean_values, errors


def _string_operand(operand: FormulaEvaluation) -> tuple[pd.Series, pd.Series]:
    """Return nullable deterministic text while preserving prior row errors."""

    errors = operand.errors.copy()
    values = operand.values.astype("string").mask(errors.notna(), pd.NA)
    return values, errors


def _is_missing_cell(value: object) -> bool:
    """Whether one row-mode argument cell is empty.

    ``to_numpy(na_value=None)`` turns most missing cells into ``None``, but a
    ``NaT`` in a numpy datetime64 / timedelta64 column stays ``NaT``.
    """

    if value is None or value is pd.NaT or value is pd.NA:
        return True
    return isinstance(value, float) and value != value


# ---- catastrophic backtracking guard for user regexes (M-24) ---------------
#
# ``re`` cannot interrupt a match, so a pattern whose structure lets one piece
# of text be split in exponentially many ways freezes the window for good. The
# guard reads the parser tree of a pattern and refuses the structures that
# create such a split inside an endless repetition: a round that can end with a
# character the next round starts with, two neighbours inside a round that can
# take the same character, and two alternatives that match the same text. It
# never runs the pattern. Whatever it cannot reason about is let through, so it
# narrows the hazard instead of removing it.


class _CharClass(NamedTuple):
    """One single-character matcher and the code points worth trying on it."""

    text: str
    flags: int
    hints: tuple[int, ...]
    exact: int | None


@dataclass(frozen=True, slots=True)
class _Part:
    """What one sub-expression can match, in terms of character classes.

    ``head`` is what a match can start with, ``cont_any`` what it can still
    consume at any complete state and ``cont_ne`` the same at a complete state
    reached after consuming at least one character. A set is None when the
    structure is unknown; an unknown set never matches anything.
    """

    text: str
    kind: str  # seq | alt | cond | rep | group | atomic | look | single | ref | zero | opaque
    children: tuple[_Part, ...]
    minimum: int = 0
    maximum: int = 0
    unbounded: bool = False
    possessive: bool = False
    single: frozenset[_CharClass] | None = None
    head: frozenset[_CharClass] | None = None
    nullable_plain: bool = False
    can_nonempty: bool = False
    cont_any: frozenset[_CharClass] | None = None
    cont_ne: frozenset[_CharClass] | None = None
    shape: tuple = ()
    alternatives: tuple[str, ...] | None = None
    fixed: bool = False


@dataclass(frozen=True, slots=True)
class _RegexHazard:
    kind: str  # loop | adjacent | branches
    unit: str
    left: str
    right: str
    witness: str


# Trial characters for the intersection of two class sets, one for every
# region of the \d / \w / \s partition and a few non-ASCII ones. No CJK: ranges
# and literals of the pattern themselves supply their own code points.
_PROBE_CHARS: Final = (
    "0123456789"
    "abcdefgzABCDFGZ_"
    " .,;:!?@#$%^&*()-+=[]{}<>|/\\\"'`~"
    "\n\t\r\f\v\x1c\x85\xa0"
    "éÉñÑß"
    "あア۰۹²"
    "\u0301\U0001F600\x00\x7f"
)
_MAX_REPEAT: Final = 2**32 - 1
_NO_CLASSES: Final = frozenset()
_CATEGORY_LETTERS: Final = {
    "DIGIT": "d",
    "NOT_DIGIT": "D",
    "WORD": "w",
    "NOT_WORD": "W",
    "SPACE": "s",
    "NOT_SPACE": "S",
}
_ANCHOR_TEXT: Final = {
    "AT_BEGINNING": "^",
    "AT_BEGINNING_STRING": r"\A",
    "AT_BOUNDARY": r"\b",
    "AT_END": "$",
    "AT_END_STRING": r"\Z",
    "AT_NON_BOUNDARY": r"\B",
}


def _class_member(code: int) -> str:
    char = chr(code)
    if char.isascii() and char.isalnum():
        return char
    return "\\U%08x" % code


def _range_hints(low: int, high: int) -> list[int]:
    """Code points of a range worth trying: both ends, a spread, all of Latin-1."""

    if high - low <= 64:
        return list(range(low, high + 1))
    hints = {low, high}
    hints.update(range(low, high + 1, max(1, (high - low) // 16)))
    if low <= 0xFF:
        hints.update(range(low, min(high, 0xFF) + 1))
    return sorted(hints)


def _category_text(name: str) -> str | None:
    for prefix in ("CATEGORY_UNI_", "CATEGORY_"):
        if name.startswith(prefix):
            letter = _CATEGORY_LETTERS.get(name[len(prefix):])
            return None if letter is None else "\\" + letter
    return None


def _in_classes(items: list, flags: int) -> tuple[frozenset[_CharClass] | None, str]:
    """The classes of a ``[...]`` node; ``(None, "")`` when it is not understood."""

    members: list[str] = []
    hints: list[int] = []
    negated = False
    for op, value in items:
        name = op.name
        if name == "NEGATE":
            negated = True
        elif name == "LITERAL":
            members.append(_class_member(value))
            hints.append(value)
        elif name == "RANGE":
            low, high = value
            members.append(f"{_class_member(low)}-{_class_member(high)}")
            hints.extend(_range_hints(low, high))
        elif name == "CATEGORY":
            letter = _category_text(value.name)
            if letter is None:
                return None, ""
            members.append(letter)
        else:
            return None, ""
    exact = None
    if negated:
        text = "[^" + "".join(members) + "]"
    elif len(members) == 1:
        text = members[0]
        if items[0][0].name == "LITERAL" and not flags & re.IGNORECASE:
            exact = items[0][1]
    else:
        text = "[" + "".join(members) + "]"
    return frozenset({_CharClass(text, flags, tuple(hints), exact)}), text


def _single_part(classes: frozenset[_CharClass] | None, text: str) -> _Part:
    return _Part(
        text=text,
        kind="single",
        children=(),
        single=classes,
        head=classes,
        can_nonempty=True,
        cont_any=_NO_CLASSES,
        cont_ne=_NO_CLASSES,
        shape=(
            "single",
            None if classes is None else frozenset((c.text, c.flags) for c in classes),
        ),
        fixed=True,
    )


def _zero_part(text: str, kind: str = "zero", children: tuple[_Part, ...] = ()) -> _Part:
    return _Part(
        text=text,
        kind=kind,
        children=children,
        head=_NO_CLASSES,
        cont_any=_NO_CLASSES,
        cont_ne=_NO_CLASSES,
        shape=(kind, text),
        fixed=True,
    )


def _opaque_part() -> _Part:
    return _Part(
        text="",
        kind="opaque",
        children=(),
        head=None,
        can_nonempty=True,
        cont_any=None,
        cont_ne=None,
        shape=("opaque",),
    )


@lru_cache(maxsize=1024)
def _class_matcher(text: str, flags: int):
    """``fullmatch`` of one character class, compiled once per class."""

    return re.compile(text, flags).fullmatch


def _classes_match(classes: frozenset[_CharClass], char: str) -> bool:
    # A set holds the alternatives of a union: one matching class is enough.
    return any(_class_matcher(item.text, item.flags)(char) for item in classes)


def _common_char(left, right) -> str | None:
    """A character both class sets match, or None when there is none."""

    if not left or not right:
        return None
    if len(left) == len(right) == 1:
        first, second = next(iter(left)).exact, next(iter(right)).exact
        if first is not None and second is not None and first != second:
            return None
    seen: set[str] = set()
    candidates = [chr(code) for item in (*left, *right) for code in item.hints]
    candidates.extend(_PROBE_CHARS)
    for char in candidates:
        if char not in seen:
            seen.add(char)
            if _classes_match(left, char) and _classes_match(right, char):
                return char
    return None


def _union(*sets):
    result: frozenset = _NO_CLASSES
    for item in sets:
        if item is None:
            return None
        result = result | item
    return result


def _seq_alternatives(parts: tuple[_Part, ...]) -> tuple[str, ...] | None:
    """What each alternative matches when a sequence ends with an alternation.

    The parser hoists a common prefix out of the alternatives (``(a|a)`` is
    parsed as ``a(?:|)``); when one alternative is empty the prefix is put
    back, so the text still names what each alternative matches.
    """

    if not parts or parts[-1].kind != "alt":
        return None
    if not any(branch.nullable_plain for branch in parts[-1].children):
        return None
    prefix = "".join(child.text for child in parts[:-1])
    return tuple(prefix + branch.text for branch in parts[-1].children)


def _seq(parts: tuple[_Part, ...]) -> _Part:
    head: frozenset = _NO_CLASSES
    cont_any: frozenset = _NO_CLASSES
    cont_ne: frozenset = _NO_CLASSES
    nonempty_before = False
    nullable = True
    leading = True
    for part in parts:
        if leading:
            head = _union(head, part.head)
            leading = part.nullable_plain
        cont_any = _union(
            part.cont_any,
            (cont_any | part.head) if part.nullable_plain else _NO_CLASSES,
        )
        if part.nullable_plain and not nonempty_before and not part.can_nonempty:
            cont_ne = _NO_CLASSES
        else:
            cont_ne = _union(
                part.cont_ne,
                (part.cont_any | part.head | cont_ne) if part.nullable_plain else _NO_CLASSES,
            )
        nonempty_before = nonempty_before or part.can_nonempty
        nullable = nullable and part.nullable_plain
    alternatives = _seq_alternatives(parts)
    if alternatives is None:
        text = "".join(part.text for part in parts)
    else:
        text = "(?:" + "|".join(alternatives) + ")"
    return _Part(
        text=text,
        kind="seq",
        children=parts,
        head=head,
        nullable_plain=nullable,
        can_nonempty=nonempty_before,
        cont_any=cont_any,
        cont_ne=cont_ne,
        shape=("seq", tuple(part.shape for part in parts)),
        alternatives=alternatives,
        fixed=all(part.fixed for part in parts),
    )


def _alt(branches: tuple[_Part, ...], text: str, kind: str = "alt") -> _Part:
    head: frozenset = _NO_CLASSES
    cont_any: frozenset = _NO_CLASSES
    cont_ne: frozenset = _NO_CLASSES
    for index, branch in enumerate(branches):
        head = _union(head, branch.head)
        cont_any = _union(cont_any, branch.cont_any)
        cont_ne = _union(cont_ne, branch.cont_ne)
        if branch.nullable_plain:
            # Having matched nothing, a branch can give way to a later one.
            for later in branches[index + 1:]:
                cont_any = _union(cont_any, later.head)
    return _Part(
        text=text,
        kind=kind,
        children=branches,
        head=head,
        nullable_plain=any(branch.nullable_plain for branch in branches),
        can_nonempty=any(branch.can_nonempty for branch in branches),
        cont_any=cont_any,
        cont_ne=cont_ne,
        shape=(kind, tuple(branch.shape for branch in branches)),
        alternatives=tuple(branch.text for branch in branches),
    )


def _repeat(child: _Part, low: int, high: int, lazy: bool, possessive: bool) -> _Part:
    unbounded = high >= _MAX_REPEAT
    if unbounded:
        suffix = {0: "*", 1: "+"}.get(low, "{%d,}" % low)
    elif high == low:
        suffix = "{%d}" % low
    else:
        suffix = "{%d,%d}" % (low, high)
    if lazy:
        suffix += "?"
    elif possessive:
        suffix += "+"
    if child.kind in {"seq", "alt", "cond"}:
        body = "(?:%s)" % child.text
    else:
        body = child.text
    # A round that has consumed something can still grow when another inner
    # round may follow (two or more are needed for the growth to be visible).
    extendable = high > low and (unbounded or high >= 2)
    if possessive:
        cont_any = cont_ne = _NO_CLASSES
    else:
        cont_any = _union(child.cont_any, child.head if high > low else _NO_CLASSES)
        cont_ne = _union(child.cont_ne, child.head if extendable else _NO_CLASSES)
    return _Part(
        text=body + suffix,
        kind="rep",
        children=(child,),
        minimum=low,
        maximum=high,
        unbounded=unbounded,
        possessive=possessive,
        single=child.single if high == 1 else None,
        head=child.head,
        nullable_plain=low == 0 or child.nullable_plain,
        can_nonempty=child.can_nonempty and high >= 1,
        cont_any=cont_any,
        cont_ne=cont_ne,
        shape=("rep", low, unbounded, child.shape),
        fixed=low == high and child.fixed,
    )


def _class_part(op, value: int, flags: int) -> _Part:
    name = op.name
    if name == "LITERAL":
        text = re.escape(chr(value))
        exact = None if flags & re.IGNORECASE else value
        return _single_part(frozenset({_CharClass(text, flags, (value,), exact)}), text)
    if name == "NOT_LITERAL":
        text = "[^%s]" % _class_member(value)
        return _single_part(
            frozenset({_CharClass(text, flags, (value,), None)}),
            text,
        )
    if name == "ANY":
        return _single_part(
            frozenset({_CharClass(".", flags, (97, 10), None)}),
            ".",
        )
    if name == "CATEGORY":
        text = _category_text(value.name)
        if text is None:
            return _single_part(None, "")
        return _single_part(frozenset({_CharClass(text, flags, (), None)}), text)
    classes, text = _in_classes(value, flags)
    return _single_part(classes, text)


def _item(op, value, flags: int, groups: dict) -> _Part:
    name = op.name
    if name in {"LITERAL", "NOT_LITERAL", "ANY", "IN", "CATEGORY"}:
        return _class_part(op, value, flags)
    if name == "BRANCH":
        branches = tuple(_sequence(body, flags, groups) for body in value[1])
        return _alt(branches, "(?:" + "|".join(branch.text for branch in branches) + ")")
    if name == "SUBPATTERN":
        if len(value) == 4:
            group, add, drop, body = value
            inner = (flags | add) & ~drop
        else:
            group, body = value
            inner = flags
        child = _sequence(body, inner, groups)
        if group is not None:
            groups[group] = child
        inner_text = (
            "|".join(child.alternatives) if child.alternatives else child.text
        )
        text = "(" + inner_text + ")"
        if group is None:
            text = "(?:" + inner_text + ")"
        return _Part(
            text=text,
            kind="group",
            children=(child,),
            single=child.single,
            head=child.head,
            nullable_plain=child.nullable_plain,
            can_nonempty=child.can_nonempty,
            cont_any=child.cont_any,
            cont_ne=child.cont_ne,
            shape=("group", child.shape),
            fixed=child.fixed,
        )
    if name in {"MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT"}:
        low, high, body = value
        return _repeat(
            _sequence(body, flags, groups),
            low,
            high,
            name == "MIN_REPEAT",
            name == "POSSESSIVE_REPEAT",
        )
    if name == "ATOMIC_GROUP":
        child = _sequence(value, flags, groups)
        return _Part(
            text="(?>" + child.text + ")",
            kind="atomic",
            children=(child,),
            head=child.head,
            nullable_plain=child.nullable_plain,
            can_nonempty=child.can_nonempty,
            cont_any=_NO_CLASSES,
            cont_ne=_NO_CLASSES,
            shape=("atomic", child.shape),
        )
    if name in {"ASSERT", "ASSERT_NOT"}:
        direction, body = value
        child = _sequence(body, flags, groups)
        if direction >= 0:
            opener = "(?=" if name == "ASSERT" else "(?!"
        else:
            opener = "(?<=" if name == "ASSERT" else "(?<!"
        return _zero_part(opener + child.text + ")", "look", (child,))
    if name == "GROUPREF":
        target = groups.get(value)
        if target is None:
            return _opaque_part()
        return _Part(
            text="\\%d" % value,
            kind="ref",
            children=(),
            head=target.head,
            nullable_plain=target.nullable_plain,
            can_nonempty=target.can_nonempty,
            cont_any=_NO_CLASSES,
            cont_ne=_NO_CLASSES,
            shape=("ref",),
        )
    if name == "GROUPREF_EXISTS":
        # The branch is picked by whether a group matched, not by backtracking.
        group, yes, no = value
        branches = [_sequence(yes, flags, groups)]
        if no is not None:
            branches.append(_sequence(no, flags, groups))
        return _alt(
            tuple(branches),
            "(?(%d)%s)" % (group, "|".join(branch.text for branch in branches)),
            "cond",
        )
    if name == "AT":
        return _zero_part(_ANCHOR_TEXT.get(value.name, ""))
    if name == "FAILURE":
        return _zero_part("")
    return _opaque_part()


def _sequence(items, flags: int, groups: dict) -> _Part:
    # An explicit loop, not a comprehension: one frame less per nesting level,
    # so a pattern is never refused as too deep while ``re`` still accepts it.
    parts = []
    for op, value in items:
        parts.append(_item(op, value, flags, groups))
    if len(parts) == 1:
        return parts[0]
    return _seq(tuple(parts))


def _single_steps(part: _Part) -> tuple[tuple[frozenset, ...], bool] | None:
    """The class of each character ``part`` matches, and whether it looks around.

    None when it is not a plain run of single characters.
    """

    if part.single is not None:
        return (part.single,), False
    if part.kind == "look":
        return (), True
    if part.kind in {"seq", "group"}:
        steps: tuple[frozenset, ...] = ()
        looks = False
        for child in part.children:
            found = _single_steps(child)
            if found is None:
                return None
            steps, looks = steps + found[0], looks or found[1]
        return steps, looks
    return None


def _branches_meet(left: _Part, right: _Part) -> str | None:
    """A text two alternatives of the same length both match, or None."""

    first, second = _single_steps(left), _single_steps(right)
    if first is None or second is None or (first[1] and second[1]):
        # Two lookarounds may exclude each other: not certain, so not refused.
        return None
    if not first[0] and not second[0]:
        # ``a(?=b)|a``: whatever the lookaround lets through, the other takes too.
        return "" if first[1] or second[1] else None
    if len(first[0]) != len(second[0]):
        return None
    shared = [_common_char(a, b) for a, b in zip(first[0], second[0])]
    return None if None in shared else "".join(shared)


def _branch_hazard(alternation: _Part, prefix: str) -> _RegexHazard | None:
    """Two alternatives that certainly can match the same text."""

    branches = alternation.children
    for first in range(len(branches)):
        for second in range(first + 1, len(branches)):
            left, right = branches[first], branches[second]
            char = "" if left.shape == right.shape else _branches_meet(left, right)
            if char is not None:
                return _RegexHazard("branches", "", prefix + left.text, prefix + right.text, char)
    return None


def _ambiguity(node: _Part, follow, open_end: bool) -> _RegexHazard | None:
    """Ambiguity inside one repeated unit.

    ``follow`` is what may come right after ``node`` (None: anything) and
    ``open_end`` says whether the end of ``node`` may also be the end of the
    whole repeated unit. Endless repetitions are not entered: each is checked
    as a loop of its own. Neither are possessive repetitions, atomic groups and
    lookarounds: once matched, the engine never backtracks into them.
    """

    if node.kind == "seq":
        items = node.children
        running: frozenset = _NO_CLASSES
        prefix = ""
        for index, part in enumerate(items):
            heads: frozenset = _NO_CLASSES
            rest_nullable = True
            for later in items[index + 1:]:
                heads = _union(heads, later.head)
                if not later.nullable_plain:
                    rest_nullable = False
                    break
            if rest_nullable:
                item_follow, item_open = _union(heads, follow), open_end
            else:
                item_follow, item_open = heads, False
            if index:
                char = _common_char(running, part.head)
                # A fixed-length neighbour moves what follows it along by one
                # character; when nothing there can start with what the
                # neighbour matches, the other split dies at once.
                if char is not None and (
                    not part.fixed
                    or item_open
                    or _common_char(part.head, item_follow) is not None
                    or _common_char(running, item_follow) is not None
                ):
                    return _RegexHazard(
                        "adjacent", "", items[index - 1].text, part.text, char
                    )
            if part.kind == "alt":
                found = _branch_hazard(part, prefix)
                if found is not None:
                    return found
            found = _ambiguity(part, item_follow, item_open)
            if found is not None:
                return found
            running = _union(
                part.cont_any,
                (running | part.head) if part.nullable_plain else _NO_CLASSES,
            )
            prefix += part.text
        return None
    if node.kind == "alt":
        found = _branch_hazard(node, "")
        if found is not None:
            return found
    if node.kind == "rep":
        if node.unbounded or node.possessive:
            return None
        child = node.children[0]
        again = child.head if node.maximum >= 2 else _NO_CLASSES
        return _ambiguity(child, _union(follow, again), open_end)
    if node.kind in {"group", "cond"}:
        return _ambiguity(node.children[0], follow, open_end)
    return None


def _find_hazard(part: _Part) -> _RegexHazard | None:
    if part.kind == "rep" and part.unbounded and not part.possessive:
        unit = part.children[0]
        char = _common_char(unit.cont_ne, unit.head)
        if char is not None:
            return _RegexHazard("loop", unit.text, "", "", char)
        found = _ambiguity(unit, None, True)
        if found is not None:
            return _RegexHazard(found.kind, unit.text, found.left, found.right, found.witness)
    for child in part.children:
        found = _find_hazard(child)
        if found is not None:
            return found
    return None


def _pattern_parser():
    """The module ``re`` parses patterns with (``re._parser`` since 3.11)."""

    try:
        from re import _parser
    except ImportError:
        try:
            import sre_parse as _parser  # Python 3.10
        except ImportError:
            return None
    return None if _parser is None else _parser


def _regex_backtracking_hazard(name: str, pattern_text: str, flags: int) -> _RegexHazard | None:
    """The structure of an endless repetition that splits text in too many ways.

    A pattern that could not be examined is never run: the failure is loud
    and in the same channel as every other formula error.
    """

    parser = _pattern_parser()
    if parser is None:
        raise FormulaValidationError(
            f"无法检查函数 {name} 的正则表达式的结构，已拒绝执行"
        )
    try:
        tree = list(parser.parse(pattern_text))
        return _find_hazard(_sequence(tree, flags, {}))
    except re.error as exc:  # cannot happen once re.compile accepted it
        raise FormulaValidationError(
            f"函数 {name} 的正则表达式无效: {exc}"
        ) from exc
    except RecursionError as exc:
        raise FormulaValidationError(
            f"无法检查函数 {name} 的正则表达式的结构，已拒绝执行"
        ) from exc


def _shown_char(char: str) -> str:
    return char.encode("unicode_escape").decode("ascii")


def regex_backtracking_detail(pattern_text: str, flags: int = 0) -> str:
    """Why matching a pattern could take for ever, or ""."""

    hazard = _regex_backtracking_hazard("REGEX", pattern_text, flags)
    return "" if hazard is None else _regex_hazard_detail(hazard)


def _regex_hazard_detail(hazard: _RegexHazard) -> str:
    if hazard.kind == "loop":
        detail = (
            f"可无限重复的部分“{hazard.unit}”的结尾与下一轮的开头能匹配同样的字符"
            f"（如“{_shown_char(hazard.witness)}”），同一段文本有很多种切法"
        )
    elif hazard.kind == "adjacent":
        detail = (
            f"可无限重复的部分“{hazard.unit}”里，“{hazard.left}”与紧随其后的“{hazard.right}”"
            f"能匹配同样的字符（如“{_shown_char(hazard.witness)}”），同一段文本有很多种切法"
        )
    else:
        detail = (
            f"可无限重复的部分“{hazard.unit}”里有两个分支能匹配同样的文本："
            f"“{hazard.left}”与“{hazard.right}”"
        )
    return detail


def _regex_hazard_message(name: str, pattern_text: str, hazard: _RegexHazard) -> str:
    detail = _regex_hazard_detail(hazard)
    return (
        f"函数 {name} 的正则表达式“{pattern_text}”可能让程序长时间卡住，已拒绝执行：{detail}。"
        f"请改写这个正则后再试，例如把重复的字符合并进一个字符类（如把“(a+)+”写成“a+”）、"
        f"去掉外层的重复，或合并能匹配同样文本的分支。"
    )


class FormulaEngine:
    """Evaluate whitelisted functions through row-aligned pandas operations."""

    _ARITY: Final = FORMULA_FUNCTION_ARITY
    _AGGREGATIONS: Final = frozenset(
        {"SUM", "AVERAGE", "MIN", "MAX", "MEDIAN", "STDEV"}
    )

    def __init__(self, parser: FormulaParser | None = None) -> None:
        self.parser = parser or FormulaParser()

    @staticmethod
    def function_catalog() -> tuple[FormulaFunctionSpec, ...]:
        """Return built-in function metadata followed by installed custom ones."""

        return FORMULA_FUNCTION_CATALOG + custom_function_registry.specs()

    def evaluate(
        self,
        frame: pd.DataFrame,
        formula: str | ParsedFormula,
    ) -> FormulaEvaluation:
        """Evaluate one formula without mutating its source DataFrame."""

        if not isinstance(frame, pd.DataFrame):
            raise TypeError("公式来源必须是 DataFrame")
        parsed = (
            self.parser.parse(formula)
            if isinstance(formula, str)
            else formula
        )
        if not isinstance(parsed, ParsedFormula):
            raise TypeError("公式必须是文本或 ParsedFormula")
        missing = [
            column
            for column in parsed.referenced_columns
            if column not in frame.columns
        ]
        if missing:
            raise FormulaValidationError(f"未知列: {missing[0]}")
        return self._evaluate_node(parsed.root, frame)

    def _evaluate_node(
        self,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        if node.kind == "literal":
            return FormulaEvaluation(
                _broadcast(node.value, frame.index),
                _blank_errors(frame.index),
            )
        if node.kind == "column":
            return FormulaEvaluation(
                frame[str(node.value)].copy(),
                _blank_errors(frame.index),
            )
        if node.kind == "unary":
            return self._evaluate_unary(node, frame)
        if node.kind == "binary":
            return self._evaluate_binary(node, frame)
        if node.kind == "call":
            return self._evaluate_call(node, frame)
        raise FormulaValidationError(f"不支持的公式节点: {node.kind}")

    def _evaluate_unary(
        self,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        operand = self._evaluate_node(node.children[0], frame)
        operator = str(node.value)
        if operator == "NOT":
            values, errors = _boolean_operand(
                operand,
                error_message="NOT 需要布尔值",
            )
            return FormulaEvaluation((~values).mask(errors.notna(), pd.NA), errors)
        if operator in {"+", "-"}:
            values, errors = _numeric_operand(
                operand,
                error_message=f"{operator} 需要数值",
            )
            result = values if operator == "+" else -values
            return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)
        raise FormulaValidationError(f"不支持的一元运算符: {operator}")

    def _evaluate_binary(
        self,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        left = self._evaluate_node(node.children[0], frame)
        right = self._evaluate_node(node.children[1], frame)
        operator = str(node.value)
        if operator in {"+", "-", "*", "/"}:
            return self._evaluate_arithmetic(operator, left, right)
        if operator in {"=", "<>", "<", "<=", ">", ">="}:
            return self._evaluate_comparison(operator, left, right)
        if operator in {"AND", "OR"}:
            return self._evaluate_logical(operator, left, right)
        errors = _combine_errors(left.errors, right.errors)
        if operator == "&":
            values = (
                left.values.astype("string").fillna("")
                + right.values.astype("string").fillna("")
            )
        else:
            raise FormulaValidationError(f"不支持的运算符: {operator}")
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _evaluate_arithmetic(
        operator: str,
        left: FormulaEvaluation,
        right: FormulaEvaluation,
    ) -> FormulaEvaluation:
        left_values, left_errors = _numeric_operand(
            left,
            error_message=f"{operator} 需要数值",
        )
        right_values, right_errors = _numeric_operand(
            right,
            error_message=f"{operator} 需要数值",
        )
        errors = _combine_errors(left_errors, right_errors)

        if operator == "+":
            values = left_values + right_values
        elif operator == "-":
            values = left_values - right_values
        elif operator == "*":
            values = left_values * right_values
        else:
            zero_divisor = right_values.eq(0).fillna(False)
            errors = errors.mask(
                zero_divisor & errors.isna(),
                "除数不能为零",
            )
            safe_divisor = right_values.mask(zero_divisor, pd.NA)
            values = left_values / safe_divisor
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _evaluate_comparison(
        operator: str,
        left: FormulaEvaluation,
        right: FormulaEvaluation,
    ) -> FormulaEvaluation:
        errors = _combine_errors(left.errors, right.errors)
        usable = errors.isna()
        left_blank = left.values.isna()
        right_blank = right.values.isna()
        both_present = usable & ~left_blank & ~right_blank
        compared_values = pd.Series(
            False,
            index=left.values.index,
            dtype=bool,
        )
        method = {
            "=": "eq",
            "<>": "eq",
            "<": "lt",
            "<=": "le",
            ">": "gt",
            ">=": "ge",
        }[operator]
        comparator = {
            "=": scalar_operator.eq,
            "<>": scalar_operator.eq,
            "<": scalar_operator.lt,
            "<=": scalar_operator.le,
            ">": scalar_operator.gt,
            ">=": scalar_operator.ge,
        }[operator]
        try:
            compared = getattr(
                left.values.loc[both_present],
                method,
            )(right.values.loc[both_present])
            compared_values.loc[both_present] = compared.fillna(False).astype(bool)
        except (TypeError, ValueError):
            positions = [
                position
                for position, present in enumerate(both_present.to_numpy())
                if bool(present)
            ]
            for position in positions:
                try:
                    scalar_result = comparator(
                        left.values.iloc[position],
                        right.values.iloc[position],
                    )
                    compared_values.iloc[position] = bool(scalar_result)
                except (TypeError, ValueError):
                    errors.iloc[position] = f"{operator} 无法比较"

        if operator in {"=", "<>"}:
            equal = compared_values
            equal.loc[usable & left_blank & right_blank] = True
            values = equal if operator == "=" else (~equal & usable)
        else:
            values = compared_values
        return FormulaEvaluation(values.mask(errors.notna(), False), errors)

    @staticmethod
    def _evaluate_logical(
        operator: str,
        left: FormulaEvaluation,
        right: FormulaEvaluation,
    ) -> FormulaEvaluation:
        left_values, left_errors = _boolean_operand(
            left,
            error_message=f"{operator} 需要布尔值",
        )
        right_values, right_errors = _boolean_operand(
            right,
            error_message=f"{operator} 需要布尔值",
        )
        errors = _combine_errors(left_errors, right_errors)
        if operator == "AND":
            values = left_values & right_values
        else:
            values = left_values | right_values
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    def _evaluate_call(
        self,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        name = str(node.value)
        arity = self._ARITY.get(name)
        custom: CustomFunction | None = None
        if arity is None:
            custom = custom_function_registry.get(name)
            if custom is None:
                raise FormulaValidationError(f"不支持的函数: {name}")
            arity = (custom.min_args, custom.max_args)
        if not arity[0] <= len(node.children) <= arity[1]:
            expected = (
                str(arity[0])
                if arity[0] == arity[1]
                else f"{arity[0]} 到 {arity[1]}"
            )
            raise FormulaValidationError(
                f"函数 {name} 参数数量必须是 {expected}"
            )
        if name == "RANDOM":
            return self._random(node, frame)
        args = [self._evaluate_node(child, frame) for child in node.children]
        if custom is not None:
            return self._custom(custom, node, args, frame.index)
        if name == "IF":
            return self._if(args)
        if name == "IFERROR":
            return self._iferror(args)
        if name == "ISBLANK":
            values = args[0].values.isna()
            return FormulaEvaluation(
                values.mask(args[0].errors.notna(), False),
                args[0].errors.copy(),
            )
        if name == "COALESCE":
            return self._coalesce(args)
        if name == "BLANK":
            return FormulaEvaluation(
                _broadcast(pd.NA, frame.index),
                _blank_errors(frame.index),
            )
        if name in {"TRIM", "UPPER", "LOWER", "LEN"}:
            return self._text_unary(name, args[0])
        if name in {"LEFT", "RIGHT", "MID"}:
            return self._text_slice(name, node, args)
        if name == "FIND":
            return self._find(node, args)
        if name in {"TEXTBEFORE", "TEXTAFTER"}:
            return self._partition(name, node, args)
        if name == "SUBSTITUTE":
            return self._substitute(node, args)
        if name in {"REGEXMATCH", "REGEXEXTRACT", "REGEXREPLACE"}:
            return self._regex(name, node, args)
        if name == "VALUE":
            values, errors = _numeric_operand(
                args[0],
                error_message="VALUE 无法转换为数值",
                allow_text=True,
            )
            return FormulaEvaluation(values, errors)
        if name == "TEXT":
            return self._text_format(args[0])
        if name in {"ABS", "ROUND"}:
            return self._numeric_function(name, node, args)
        if name in self._AGGREGATIONS:
            return self._aggregate(name, args)
        if name == "COUNT":
            return self._count_values(args)
        if name == "CONTAINS":
            return self._contains(node, args)
        if name == "SPLITPART":
            return self._splitpart(node, args)
        if name == "BETWEEN":
            return self._between(args)
        if name == "MOD":
            return self._modulo(node, args)
        if name == "INT":
            return self._truncate(args[0])
        if name == "IFS":
            return self._ifs(node, args)
        if name in {"PATHNAME", "PARENTPATH", "EXTENSION", "STEM"}:
            return self._path_function(name, args[0])
        raise FormulaValidationError(f"函数尚未实现: {name}")

    @classmethod
    def _random(
        cls,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        """Generate one deterministic row-aligned sequence from a local RNG."""

        seed = cls._scalar_integer(
            node.children[0],
            "RANDOM",
            "seed",
            minimum=0,
        )
        if seed > 4_294_967_295:
            raise FormulaValidationError(
                "函数 RANDOM 的参数 seed 不能大于 4294967295"
            )
        values = pd.Series(
            np.random.default_rng(seed).random(len(frame)),
            index=frame.index,
            dtype="float64",
        )
        return FormulaEvaluation(values, _blank_errors(frame.index))

    @staticmethod
    def _text_format(argument: FormulaEvaluation) -> FormulaEvaluation:
        """Convert values to text; whole-number floats drop the trailing .0.

        TEXT(3.0) -> "3", TEXT(2.5) -> "2.5"; NaN stays NA (blank in, blank
        out); prior row errors propagate as NA like the other text functions.
        """

        def _format(value):
            if pd.isna(value):
                return pd.NA
            if isinstance(value, float) and value.is_integer():
                return str(int(value))
            return str(value)

        values = argument.values.map(_format).astype("string")
        errors = argument.errors.copy()
        return FormulaEvaluation(
            values.mask(errors.notna(), pd.NA), errors
        )

    @staticmethod
    def _text_unary(
        name: str,
        argument: FormulaEvaluation,
    ) -> FormulaEvaluation:
        values, errors = _string_operand(argument)
        if name == "TRIM":
            result = values.str.strip()
        elif name == "UPPER":
            result = values.str.upper()
        elif name == "LOWER":
            result = values.str.lower()
        else:
            result = values.str.len()
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _text_slice(
        cls,
        name: str,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        values, errors = _string_operand(args[0])
        if name == "MID":
            start = cls._scalar_integer(
                node.children[1],
                name,
                "start",
                minimum=1,
            )
            count = cls._scalar_integer(
                node.children[2],
                name,
                "count",
                minimum=0,
            )
            result = values.str.slice(start=start - 1, stop=start - 1 + count)
        else:
            count = cls._scalar_integer(
                node.children[1],
                name,
                "count",
                minimum=0,
            )
            if name == "LEFT":
                result = values.str.slice(stop=count)
            elif count == 0:
                result = pd.Series("", index=values.index, dtype="string")
                result = result.mask(values.isna(), pd.NA)
            else:
                result = values.str.slice(start=-count)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _find(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        find_text = cls._scalar_text(
            node.children[0],
            "FIND",
            "find_text",
            allow_empty=False,
        )
        within_text, text_errors = _string_operand(args[1])
        errors = _combine_errors(args[0].errors, text_errors)
        zero_based = within_text.str.find(find_text)
        found = zero_based.ge(0) | within_text.isna()
        errors = errors.mask(
            ~found & errors.isna(),
            "FIND 未找到文本",
        )
        positions = (zero_based + 1).astype("Int64")
        return FormulaEvaluation(
            positions.mask(errors.notna(), pd.NA),
            errors,
        )

    @classmethod
    def _partition(
        cls,
        name: str,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        delimiter = cls._scalar_text(
            node.children[1],
            name,
            "delimiter",
            allow_empty=False,
        )
        values, text_errors = _string_operand(args[0])
        errors = _combine_errors(text_errors, args[1].errors)
        if values.empty:
            return FormulaEvaluation(values.copy(), errors)
        partitions = values.str.partition(delimiter)
        found = partitions[1].eq(delimiter) | values.isna()
        errors = errors.mask(
            ~found & errors.isna(),
            f"{name} 未找到分隔符",
        )
        selected = partitions[0] if name == "TEXTBEFORE" else partitions[2]
        return FormulaEvaluation(
            selected.mask(errors.notna(), pd.NA),
            errors,
        )

    @classmethod
    def _substitute(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        old_text = cls._scalar_text(
            node.children[1],
            "SUBSTITUTE",
            "old_text",
            allow_empty=False,
        )
        new_text = cls._scalar_text(
            node.children[2],
            "SUBSTITUTE",
            "new_text",
            allow_empty=True,
        )
        values, text_errors = _string_operand(args[0])
        errors = _combine_errors(
            text_errors,
            args[1].errors,
            args[2].errors,
        )
        result = values.str.replace(old_text, new_text, regex=False)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _custom(
        function: CustomFunction,
        node: FormulaNode,
        args: list[FormulaEvaluation],
        index: pd.Index,
    ) -> FormulaEvaluation:
        """Call one user-defined Python function (row or column convention)."""

        errors = (
            _combine_errors(*(arg.errors for arg in args))
            if args
            else _blank_errors(index)
        )
        if function.mode == "column":
            call_args: list[object] = []
            for child, arg in zip(node.children, args):
                if child.kind == "literal":
                    call_args.append(child.value)
                else:
                    call_args.append(arg.values.mask(errors.notna(), pd.NA))
            try:
                raw = function.function(*call_args)
            except Exception as exc:  # noqa: BLE001 - user code
                raise FormulaValidationError(
                    f"自定义函数出错 — {row_error_text(function.name, exc)}"
                ) from exc
            if isinstance(raw, pd.DataFrame):
                raise FormulaValidationError(
                    f"自定义函数 {function.name} 必须返回一列，不能返回表格"
                )
            if isinstance(raw, pd.Series):
                if raw.index.equals(index):
                    cells = raw.to_numpy(dtype=object, na_value=None)
                elif len(raw) != len(index):
                    raise FormulaValidationError(
                        f"自定义函数 {function.name} 返回了 {len(raw)} 行，表格有 {len(index)} 行"
                    )
                elif not (
                    isinstance(raw.index, pd.RangeIndex)
                    and raw.index.equals(pd.RangeIndex(len(raw)))
                ):
                    # Same length but other labels: taking the values by
                    # position would silently put them on the wrong rows.
                    raise FormulaValidationError(
                        f"自定义函数 {function.name} 返回的序列要与输入的列一一对应（索引相同）"
                    )
                else:
                    # A result rebuilt inside the function carries a new
                    # RangeIndex whatever labels the table has (rows picked by
                    # a filter keep theirs): it was made position by position,
                    # so it is taken that way and no label can be misplaced.
                    cells = raw.to_numpy(dtype=object, na_value=None)
            elif isinstance(
                raw, (list, tuple, np.ndarray, pd.Index, pd.api.extensions.ExtensionArray)
            ):
                if len(raw) != len(index):
                    raise FormulaValidationError(
                        f"自定义函数 {function.name} 返回了 {len(raw)} 个值，表格有 {len(index)} 行"
                    )
                # Through a series: numpy turns dates into bare nanoseconds.
                cells = (
                    pd.Series(raw).to_numpy(dtype=object, na_value=None)
                    if getattr(getattr(raw, "dtype", None), "kind", "") in {"M", "m"}
                    else np.asarray(raw, dtype=object)
                )
            else:
                cells = np.full(len(index), raw, dtype=object)
            normalized = np.empty(len(index), dtype=object)
            try:
                for position, value in enumerate(cells):
                    normalized[position] = normalize_result_value(value)
            except TypeError as exc:
                raise FormulaValidationError(
                    f"自定义函数 {function.name} 的{exc}"
                ) from exc
            result = typed_result_series(normalized, index)
            return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

        columns = [
            arg.values.to_numpy(dtype=object, na_value=None) for arg in args
        ]
        error_cells = errors.to_numpy(dtype=object, na_value=None).copy()
        normalized = np.full(len(index), None, dtype=object)
        call = function.function
        for position in range(len(index)):
            if error_cells[position] is not None:
                continue
            values = [column[position] for column in columns]
            if any(_is_missing_cell(value) for value in values):
                continue
            try:
                normalized[position] = normalize_result_value(call(*values))
            except Exception as exc:  # noqa: BLE001 - one row's failure
                error_cells[position] = row_error_text(function.name, exc)
        row_errors = pd.Series(
            pd.array(error_cells, dtype="string"),
            index=index,
        )
        result = typed_result_series(normalized, index)
        return FormulaEvaluation(result.mask(row_errors.notna(), pd.NA), row_errors)

    @classmethod
    def _regex(
        cls,
        name: str,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        """Regular expressions with a fixed pattern (Python ``re`` syntax)."""

        pattern_text = cls._scalar_text(
            node.children[1],
            name,
            "pattern",
            allow_empty=False,
        )
        try:
            pattern = re.compile(pattern_text)
        except re.error as exc:
            raise FormulaValidationError(
                f"函数 {name} 的正则表达式无效: {exc}"
            ) from exc
        hazard = _regex_backtracking_hazard(name, pattern_text, pattern.flags)
        if hazard is not None:
            raise FormulaValidationError(_regex_hazard_message(name, pattern_text, hazard))
        values, text_errors = _string_operand(args[0])
        errors = _combine_errors(text_errors, *(arg.errors for arg in args[1:]))
        mask = (values.notna() & errors.isna()).to_numpy()
        texts = values.to_numpy(dtype=object, na_value=None)[mask].tolist()
        if name == "REGEXMATCH":
            matched = np.full(len(values), None, dtype=object)
            matched[mask] = [pattern.search(text) is not None for text in texts]
            result = pd.Series(pd.array(matched, dtype="boolean"), index=values.index)
            return FormulaEvaluation(result, errors)
        if name == "REGEXREPLACE":
            replacement = cls._scalar_text(
                node.children[2],
                name,
                "replacement",
                allow_empty=True,
            )
            replaced = values.to_numpy(dtype=object, na_value=None).copy()
            try:
                replaced[mask] = [pattern.sub(replacement, text) for text in texts]
            except (re.error, IndexError) as exc:
                raise FormulaValidationError(
                    f"函数 REGEXREPLACE 的替换文本无效: {exc}"
                ) from exc
            result = pd.Series(pd.array(replaced, dtype="string"), index=values.index)
            return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)
        group = 1 if pattern.groups else 0
        if len(node.children) == 3:
            group = cls._scalar_integer(
                node.children[2],
                name,
                "group",
                minimum=0,
            )
        if group > pattern.groups:
            raise FormulaValidationError(
                f"函数 REGEXEXTRACT 的参数 group 超出分组数量（共 {pattern.groups} 组）"
            )
        extracted = np.full(len(values), None, dtype=object)
        missed = np.zeros(len(values), dtype=bool)
        matches = [pattern.search(text) for text in texts]
        extracted[mask] = [None if match is None else match.group(group) for match in matches]
        missed[mask] = [match is None for match in matches]
        errors = errors.mask(pd.Series(missed, index=values.index), "REGEXEXTRACT 未匹配")
        result = pd.Series(pd.array(extracted, dtype="string"), index=values.index)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _numeric_function(
        cls,
        name: str,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        values, errors = _numeric_operand(
            args[0],
            error_message=f"{name} 需要数值",
        )
        if name == "ABS":
            result = values.abs()
        else:
            digits = cls._scalar_integer(
                node.children[1],
                "ROUND",
                "digits",
            )
            if not -MAX_ROUND_DIGITS <= digits <= MAX_ROUND_DIGITS:
                raise FormulaValidationError(
                    f"函数 ROUND 的参数 digits 必须在 -{MAX_ROUND_DIGITS} 到 {MAX_ROUND_DIGITS} 之间"
                )
            errors = _combine_errors(errors, args[1].errors)
            result = values.round(digits)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _aggregate(
        name: str,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        """Reduce nonblank numbers across columns; all-blank rows stay blank."""

        columns: list[pd.Series] = []
        error_series: list[pd.Series] = []
        for argument in args:
            values, errors = _numeric_operand(
                argument,
                error_message=f"{name} 需要数值",
            )
            columns.append(values)
            error_series.append(errors)
        errors = _combine_errors(*error_series)
        stacked = pd.concat(columns, axis=1)
        if name == "SUM":
            result = stacked.sum(axis=1, min_count=1)
        elif name == "AVERAGE":
            result = stacked.mean(axis=1)
        elif name == "MIN":
            result = stacked.min(axis=1)
        elif name == "MAX":
            result = stacked.max(axis=1)
        elif name == "MEDIAN":
            result = stacked.median(axis=1)
        else:
            result = stacked.std(axis=1, ddof=1)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _count_values(args: list[FormulaEvaluation]) -> FormulaEvaluation:
        """Count nonblank values of any type; row errors still block the row."""

        errors = _combine_errors(
            *(argument.errors.copy() for argument in args)
        )
        stacked = pd.concat(
            [argument.values for argument in args],
            axis=1,
        )
        result = stacked.notna().sum(axis=1).astype("Int64")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _contains(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        find_text = cls._scalar_text(
            node.children[0],
            "CONTAINS",
            "find_text",
            allow_empty=False,
        )
        values, text_errors = _string_operand(args[1])
        errors = _combine_errors(args[0].errors, text_errors)
        result = values.str.contains(find_text, regex=False).astype("boolean")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _splitpart(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        delimiter = cls._scalar_text(
            node.children[1],
            "SPLITPART",
            "delimiter",
            allow_empty=False,
        )
        index = cls._scalar_integer(
            node.children[2],
            "SPLITPART",
            "index",
        )
        if index == 0:
            raise FormulaValidationError("函数 SPLITPART 的参数 index 不能为零")
        values, text_errors = _string_operand(args[0])
        errors = _combine_errors(text_errors, args[1].errors, args[2].errors)

        missing = object()

        def _pick(parts: object) -> object:
            if not isinstance(parts, list):
                return pd.NA
            segments = parts
            position = index - 1 if index > 0 else len(segments) + index
            if 0 <= position < len(segments):
                return segments[position]
            return missing

        selected = values.str.split(delimiter, regex=False).map(_pick)
        out_of_range = selected.map(lambda item: item is missing)
        errors = errors.mask(
            out_of_range & errors.isna(),
            "SPLITPART 段序号超出范围",
        )
        result = selected.mask(out_of_range, pd.NA).astype("string")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _between(args: list[FormulaEvaluation]) -> FormulaEvaluation:
        operands = [
            _numeric_operand(argument, error_message="BETWEEN 需要数值")
            for argument in args
        ]
        errors = _combine_errors(*(item[1] for item in operands))
        values, lows, highs = (item[0] for item in operands)
        result = (values.ge(lows) & values.le(highs)).astype("boolean")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _modulo(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        values, errors = _numeric_operand(
            args[0],
            error_message="MOD 需要数值",
        )
        divisors, divisor_errors = _numeric_operand(
            args[1],
            error_message="MOD 需要数值",
        )
        errors = _combine_errors(errors, divisor_errors)
        zero_divisor = divisors.eq(0).fillna(False)
        errors = errors.mask(
            zero_divisor & errors.isna(),
            "除数不能为零",
        )
        safe_divisor = divisors.mask(zero_divisor, pd.NA)
        result = values % safe_divisor
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _truncate(argument: FormulaEvaluation) -> FormulaEvaluation:
        values, errors = _numeric_operand(
            argument,
            error_message="INT 需要数值",
        )
        result = pd.Series(np.trunc(values), index=values.index, dtype="Float64")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _ifs(
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        """First-true-wins lazy selection; only consulted conditions can error."""

        if len(args) % 2 == 0:
            raise FormulaValidationError(
                "函数 IFS 的参数必须是 条件/值 成对再加一个默认值"
            )
        index = args[-1].values.index
        values = args[-1].values.astype("object").copy()
        errors = args[-1].errors.copy()
        unresolved = pd.Series(True, index=index, dtype=bool)
        for position in range(0, len(args) - 1, 2):
            condition = args[position]
            choice = args[position + 1]
            condition_values, condition_errors = _boolean_operand(
                condition,
                error_message="IFS 条件需要布尔值",
            )
            blocked = unresolved & condition_errors.notna()
            errors.loc[blocked] = condition_errors.loc[blocked]
            taken = (
                unresolved
                & ~blocked
                & condition_values.fillna(False).astype(bool)
            )
            values.loc[taken] = choice.values.astype("object").loc[taken]
            errors.loc[taken] = choice.errors.loc[taken]
            unresolved &= ~taken & ~blocked
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _path_function(
        name: str,
        argument: FormulaEvaluation,
    ) -> FormulaEvaluation:
        values, errors = _string_operand(argument)
        normalized = values.str.replace("\\", "/", regex=False)
        path_name = normalized.str.rsplit("/", n=1).str[-1]
        if name == "PATHNAME":
            result = path_name
        elif name == "PARENTPATH":
            has_parent = normalized.str.contains("/", regex=False, na=False)
            result = normalized.str.rsplit("/", n=1).str[0].where(
                has_parent,
                "",
            )
            result = result.mask(normalized.isna(), pd.NA)
        else:
            if path_name.isna().all():  # rpartition then makes one column, not three
                return FormulaEvaluation(path_name.copy(), errors)
            parts = path_name.str.rpartition(".")
            has_suffix = (
                parts[0].ne("")
                & parts[1].eq(".")
                & parts[2].ne("")
            ).fillna(False)
            if name == "EXTENSION":
                result = ("." + parts[2]).where(has_suffix, "")
                result = result.mask(path_name.isna(), pd.NA)
            else:
                result = path_name.where(~has_suffix, parts[0])
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _if(cls, args: list[FormulaEvaluation]) -> FormulaEvaluation:
        condition, when_true, when_false = args
        condition_values, condition_errors = _boolean_operand(
            condition,
            error_message="IF 条件需要布尔值",
        )
        mask = condition_values.fillna(False).astype(bool)
        values = when_false.values.astype("object").copy()
        values.loc[mask] = when_true.values.astype("object").loc[mask]
        selected_errors = when_false.errors.copy()
        selected_errors.loc[mask] = when_true.errors.loc[mask]
        errors = _combine_errors(condition_errors, selected_errors)
        return FormulaEvaluation(
            values.mask(errors.notna(), pd.NA),
            errors,
        )

    @staticmethod
    def _iferror(args: list[FormulaEvaluation]) -> FormulaEvaluation:
        expression, fallback = args
        use_fallback = expression.errors.notna()
        values = expression.values.astype("object").copy()
        values.loc[use_fallback] = fallback.values.astype("object").loc[
            use_fallback
        ]
        errors = _blank_errors(expression.values.index)
        errors.loc[use_fallback] = fallback.errors.loc[use_fallback]
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _coalesce(args: list[FormulaEvaluation]) -> FormulaEvaluation:
        index = args[0].values.index
        values = _broadcast(pd.NA, index).astype("object")
        errors = _blank_errors(index)
        unresolved = pd.Series(True, index=index, dtype=bool)
        for argument in args:
            has_result = argument.errors.notna() | argument.values.notna()
            selected = unresolved & has_result
            values.loc[selected] = argument.values.astype("object").loc[selected]
            errors.loc[selected] = argument.errors.loc[selected]
            unresolved &= ~selected
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _scalar_integer(
        cls,
        node: FormulaNode,
        function_name: str,
        parameter_name: str,
        *,
        minimum: int | None = None,
    ) -> int:
        value = cls._fixed_literal(node)
        if type(value) is not int:
            raise FormulaValidationError(
                f"函数 {function_name} 的参数 {parameter_name} 必须是固定整数"
            )
        if minimum is not None and value < minimum:
            raise FormulaValidationError(
                f"函数 {function_name} 的参数 {parameter_name} "
                f"不能小于 {minimum}"
            )
        return value

    @staticmethod
    def _fixed_literal(node: FormulaNode) -> object:
        if node.kind == "literal":
            return node.value
        if (
            node.kind == "unary"
            and node.value in {"+", "-"}
            and len(node.children) == 1
            and node.children[0].kind == "literal"
            and type(node.children[0].value) in {int, float}
        ):
            value = node.children[0].value
            return value if node.value == "+" else -value
        return None

    @staticmethod
    def _scalar_text(
        node: FormulaNode,
        function_name: str,
        parameter_name: str,
        *,
        allow_empty: bool,
    ) -> str:
        if node.kind != "literal" or not isinstance(node.value, str):
            raise FormulaValidationError(
                f"函数 {function_name} 的参数 {parameter_name} 必须是固定文本"
            )
        if not allow_empty and not node.value:
            raise FormulaValidationError(
                f"函数 {function_name} 的参数 {parameter_name} 不能为空"
            )
        return node.value


__all__ = [
    "FormulaEngine",
    "FormulaEvaluation",
    "FormulaEvaluationError",
    "FormulaFunctionSpec",
]
