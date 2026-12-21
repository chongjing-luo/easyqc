"""Data-only contracts for read-only, explicitly configured result links."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
import re
from typing import Any


_RATING_FIELD = re.compile(r"(?:score|tag)[0-9]+\Z")
_WIDE_RATING_FIELD = re.compile(
    r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+\.(?:score[0-9]+|tag[0-9]+|notes|time)\Z"
)
_LONG_MASTER_FIELD = re.compile(
    r"(?:master\.)+(?:easyqcid|module_name|rater|score[0-9]+|tag[0-9]+|notes|time)\Z"
)
_RESERVED_OUTPUTS = frozenset({"easyqcid", "module_name", "rater", "notes", "time"})

# Placeholders a discriminated rule's output suffix may hold: the values of
# the discriminator columns, the value of one of them, or the rank of that
# combination among those the rule matches. The English spellings are
# accepted and stored as the canonical ones.
VALUE_PLACEHOLDER = "{值}"
VALUE_PLACEHOLDER_EN = "{value}"
VALUE_COLUMN_PREFIX = "{值:"
VALUE_COLUMN_PREFIX_EN = "{value:"
RANK_PLACEHOLDER = "{序号}"
RANK_PLACEHOLDER_EN = "{index}"
# Every placeholder of a stored suffix; its first group holds the column a
# value placeholder names, None for the plain value and for the rank.
SUFFIX_PLACEHOLDER = re.compile(
    re.escape(VALUE_PLACEHOLDER[:-1]) + r"(?::([^{}]*))?\}"
    "|" + re.escape(RANK_PLACEHOLDER)
)
PLACEHOLDER_SPELLINGS: tuple[tuple[str, str], ...] = (
    (VALUE_PLACEHOLDER, VALUE_PLACEHOLDER_EN),
    (RANK_PLACEHOLDER, RANK_PLACEHOLDER_EN),
)
DEFAULT_OUTPUT_SUFFIX = "_{值}"


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{label} must be nonblank text without surrounding whitespace")
    return value


def is_reserved_output(name: str) -> bool:
    """Whether an output name would pass for a built-in or rating column."""

    return (
        name in _RESERVED_OUTPUTS
        or _RATING_FIELD.fullmatch(name) is not None
        or _WIDE_RATING_FIELD.fullmatch(name) is not None
        or _LONG_MASTER_FIELD.fullmatch(name) is not None
    )


def _discriminators(value: object) -> tuple[str, ...]:
    """The discriminator columns in order: null (none), a text (that one column) or a list."""

    if value is None:
        return ()
    if isinstance(value, str):
        value = (value,)
    if not isinstance(value, (list, tuple)):
        raise ValueError("discriminator must be a column, a list of columns or null")
    columns: list[str] = []
    for column in value:
        if column == "easyqcid":
            raise ValueError("discriminator cannot be easyqcid")
        column = _text(column, "discriminator")
        if column in columns:
            raise ValueError(f"duplicate discriminator column: {column!r}")
        columns.append(column)
    return tuple(columns)


def _output_suffix(suffix: str, discriminators: tuple[str, ...]) -> str:
    """The suffix in canonical spelling; anything else about it raises ValueError."""

    for canonical, english in PLACEHOLDER_SPELLINGS:
        suffix = suffix.replace(english, canonical)
    suffix = suffix.replace(VALUE_COLUMN_PREFIX_EN, VALUE_COLUMN_PREFIX)
    # What is left once every placeholder is taken out.
    literal = SUFFIX_PLACEHOLDER.sub("", suffix)
    if "{" in literal or "}" in literal:
        raise ValueError(
            "output_suffix has an unknown placeholder; "
            "only the value and the rank placeholders are allowed"
        )
    holds_value = holds_rank = False
    for match in SUFFIX_PLACEHOLDER.finditer(suffix):
        if match[0] == RANK_PLACEHOLDER:
            holds_rank = True
            continue
        holds_value = True
        column = match[1]
        if column is not None:
            column = column.strip()
            if not column:
                raise ValueError("output_suffix value placeholder names no column")
            if column not in discriminators:
                raise ValueError(
                    "output_suffix value placeholder names a column that is not a discriminator "
                    f"of the rule: {column!r}"
                )
    if holds_value and holds_rank:
        raise ValueError("output_suffix cannot hold both the value and the rank placeholders")
    if any(character.isspace() for character in literal) or "." in literal:
        raise ValueError("output_suffix cannot contain whitespace or a dot")
    if not (holds_value or holds_rank):
        # Without a placeholder two sources of one target row would get the
        # same name; refuse it when the rule is written, not once data collide.
        raise ValueError("output_suffix must hold the value or the rank placeholder")

    def canonical(match: "re.Match[str]") -> str:
        # Stored without the spaces around a column name.
        column = match[1]
        return match[0] if column is None else VALUE_COLUMN_PREFIX + column.strip() + "}"

    return SUFFIX_PLACEHOLDER.sub(canonical, suffix)


@dataclass(frozen=True, slots=True)
class ResultAssociationRule:
    """Two filtered groups of the results table, joined by column pairs.

    ``source_filter`` and ``target_filter`` pick the two groups (``None``:
    every row). ``keys`` pairs a source column with a target column; a target
    row matches source rows whose values are equal in every pair (like the
    ``by`` of R's ``left_join``). ``fields`` copies source columns (list or
    result columns such as ``Module.rater.score1``) to new read-only output
    columns. ``trim``/``ignore_case`` normalize key text before comparing.

    Without ``discriminator`` a target row takes one source at most. With it
    (one or more columns of the source rows, in the order given) the source
    rows matched to one target row are told apart by those columns, and each
    gets its own output columns, named output name + ``output_suffix`` (blank:
    ``_{值}``). The suffix holds ``{值}`` (the values of every discriminator
    column, joined by ``_``), ``{值:列名}`` (the value of one of them) or
    ``{序号}`` (the rank of that combination among those the rule matches),
    spelled ``{value}``/``{value:column}``/``{index}`` in English. Which rows
    match is checked against the table by Core.

    ``discriminator`` is kept as a tuple, ``()`` for none. A text (a rule
    saved with one column) is that one column; :meth:`to_dict` writes a list,
    or ``null`` for none.

    Construction and JSON conversion are side-effect free. Invalid structure
    or names raise ValueError; Core checks columns and filter semantics.
    Rules saved before this format (one module, one rater, one key column)
    are converted by :meth:`from_dict`.
    """

    rule_id: str
    name: str
    keys: tuple[tuple[str, str], ...]
    fields: tuple[tuple[str, str], ...]
    source_filter: dict[str, Any] | None = None
    target_filter: dict[str, Any] | None = None
    trim: bool = True
    ignore_case: bool = True
    discriminator: str | list[str] | tuple[str, ...] | None = None
    output_suffix: str | None = None

    def __post_init__(self) -> None:
        for label in ("rule_id", "name"):
            _text(getattr(self, label), label)
        object.__setattr__(self, "keys", _pairs(self.keys, "keys", "key column"))
        for side in (0, 1):
            names = [pair[side] for pair in self.keys]
            repeated = sorted({name for name in names if names.count(name) > 1})
            if repeated:
                raise ValueError(f"duplicate key column: {repeated[0]!r}")
        fields = _pairs(self.fields, "fields", "field")
        outputs: set[str] = set()
        for _source, output in fields:
            if is_reserved_output(output):
                raise ValueError(f"reserved output name: {output!r}")
            if output in outputs:
                raise ValueError(f"duplicate output name: {output!r}")
            outputs.add(output)
        object.__setattr__(self, "fields", fields)
        for label in ("trim", "ignore_case"):
            if not isinstance(getattr(self, label), bool):
                raise ValueError(f"{label} must be true or false")
        for label in ("source_filter", "target_filter"):
            value = getattr(self, label)
            if value is not None and not isinstance(value, dict):
                raise ValueError(f"{label} must be a filter JSON object or null")
            object.__setattr__(self, label, deepcopy(value))
        # A text (one column) and None read the same as a list: a tuple.
        discriminator = _discriminators(self.discriminator)
        object.__setattr__(self, "discriminator", discriminator)
        suffix = self.output_suffix
        if suffix is not None and not isinstance(suffix, str):
            raise ValueError("output_suffix must be text or null")
        if suffix is None or not suffix.strip():
            # Blank means the default suffix; kept as None so equal rules
            # compare equal.
            object.__setattr__(self, "output_suffix", None)
        else:
            if not discriminator:
                raise ValueError("output_suffix needs a discriminator column")
            object.__setattr__(self, "output_suffix", _output_suffix(suffix, discriminator))

    def to_dict(self) -> dict[str, Any]:
        """Return a detached settings JSON object without changing this rule."""

        return {
            "rule_id": self.rule_id,
            "name": self.name,
            "keys": [list(pair) for pair in self.keys],
            "fields": [list(pair) for pair in self.fields],
            "source_filter": deepcopy(self.source_filter),
            "target_filter": deepcopy(self.target_filter),
            "trim": self.trim,
            "ignore_case": self.ignore_case,
            "discriminator": list(self.discriminator) or None,
            "output_suffix": self.output_suffix,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> ResultAssociationRule:
        """Read one rule object, rejecting unknown/missing fields; no mutation.

        A rule in the earlier format (``source_module``/``source_rater``/
        ``source_key``/``target_key``, fields ``scoreN``/``tagN``/``notes``)
        becomes the same link over ``Module.rater.field`` result columns,
        compared exactly as before (no trimming or case folding).
        """

        if not isinstance(payload, Mapping):
            raise ValueError("association rule must be an object")
        if "source_module" in payload:
            return cls._from_legacy(payload)
        required = {"rule_id", "name", "keys", "fields"}
        allowed = required | {
            "source_filter", "target_filter", "trim", "ignore_case",
            "discriminator", "output_suffix",
        }
        if required - payload.keys():
            raise ValueError(f"association rule missing fields: {sorted(required - payload.keys())}")
        if payload.keys() - allowed:
            raise ValueError(f"association rule has unexpected fields: {sorted(payload.keys() - allowed)}")
        return cls(**dict(payload))

    @classmethod
    def _from_legacy(cls, payload: Mapping[str, Any]) -> ResultAssociationRule:
        required = {"rule_id", "name", "source_module", "source_rater", "source_key", "target_key", "fields"}
        allowed = required | {"source_filter", "target_filter"}
        if required - payload.keys():
            raise ValueError(f"association rule missing fields: {sorted(required - payload.keys())}")
        if payload.keys() - allowed:
            raise ValueError(f"association rule has unexpected fields: {sorted(payload.keys() - allowed)}")
        module = _text(payload["source_module"], "source_module")
        rater = _text(payload["source_rater"], "source_rater")
        fields = _pairs(payload["fields"], "fields", "field")
        for source, _output in fields:
            if source != "notes" and _RATING_FIELD.fullmatch(source) is None:
                raise ValueError(f"unsupported source field: {source!r}; use scoreN, tagN or notes")
        return cls(
            rule_id=payload["rule_id"],
            name=payload["name"],
            keys=((payload["source_key"], payload["target_key"]),),
            fields=tuple((f"{module}.{rater}.{source}", output) for source, output in fields),
            source_filter=payload.get("source_filter"),
            target_filter=payload.get("target_filter"),
            trim=False,
            ignore_case=False,
        )


def _pairs(value: object, label: str, item: str) -> tuple[tuple[str, str], ...]:
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError(f"{label} must contain at least one pair")
    pairs = []
    for pair in value:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError(f"{label} must contain pairs")
        left, right = pair
        pairs.append((_text(left, f"source {item}"), _text(right, f"target {item}" if label == "keys" else "output name")))
    return tuple(pairs)


@dataclass(frozen=True, slots=True)
class AssociationSource:
    """Exact source identity retained for deliberate read-only navigation.

    One per matched source row and per module/rater whose result columns the
    rule copies; rules copying only list columns give no navigation entries.
    """

    rule_id: str
    rule_name: str
    easyqcid: str
    module_name: str
    rater: str
    has_rating: bool


__all__ = [
    "AssociationSource",
    "DEFAULT_OUTPUT_SUFFIX",
    "PLACEHOLDER_SPELLINGS",
    "RANK_PLACEHOLDER",
    "RANK_PLACEHOLDER_EN",
    "ResultAssociationRule",
    "SUFFIX_PLACEHOLDER",
    "VALUE_COLUMN_PREFIX",
    "VALUE_COLUMN_PREFIX_EN",
    "VALUE_PLACEHOLDER",
    "VALUE_PLACEHOLDER_EN",
    "is_reserved_output",
]
