"""What the values of a table column are: numbers, categories, yes/no or text.

Scores are stored as text (``"3"``), so the table alone cannot tell a rating
of 0 to 4 from a code such as ``"001"``. The module does: a score whose
options are all numbers (written ``4``, ``0-4`` or ``1,2,3``) is a number,
any other score (``Poor,Fair,Good``) is a category.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import pandas as pd

from models.qcmodule import QCModule
from models.result_association import ResultAssociationRule

NUMBER = "number"
CATEGORY = "category"
BOOLEAN = "boolean"
TEXT = "text"
OTHER = "other"

_TAG_COLUMN = re.compile(r"\.tag\d+$")


@dataclass(frozen=True)
class ColumnType:
    """``options`` are the choices of a score; ``as_text``: numbers kept as text."""

    kind: str
    options: tuple[str, ...] = ()
    as_text: bool = False


def score_column_options(
    columns: Iterable[str],
    modules: Iterable[QCModule],
    rules: Iterable[ResultAssociationRule] = (),
) -> dict[str, tuple[str, ...]]:
    """The options of every column in ``columns`` that holds a score.

    Score columns are ``Module.rater.scoreN``, and what a result association
    brings over from one of them under a new name.
    """

    # Longest name first: a module may be called like the start of another.
    known = sorted(modules, key=lambda module: len(module.name), reverse=True)

    def of(column: str) -> tuple[str, ...]:
        for module in known:
            if not column.startswith(f"{module.name}."):
                continue
            for key, score in module.scores.items():
                if column.endswith(f".score{key}"):
                    return tuple(score.allowed_values)
        return ()

    # A rule that separates several sources writes a suffix after the name.
    brought = [
        (output, bool(rule.discriminator), of(source))
        for rule in rules
        if rule.enabled
        for source, output in rule.fields
    ]
    result: dict[str, tuple[str, ...]] = {}
    for column in columns:
        options = of(column) or next(
            (
                found
                for output, separated, found in brought
                if column == output or (separated and column.startswith(output))
            ),
            (),
        )
        if options:
            result[column] = options
    return result


def column_types(
    frame: pd.DataFrame,
    score_options: Mapping[str, tuple[str, ...]] | None = None,
) -> dict[str, ColumnType]:
    """The type of every column, read off its dtype and the scores' options."""

    scores = score_options or {}
    result: dict[str, ColumnType] = {}
    for name, dtype in frame.dtypes.items():
        column = str(name)
        options = tuple(scores.get(column, ()))
        if dtype.kind in "iuf":
            result[column] = ColumnType(NUMBER, options)
        elif options:
            result[column] = (
                ColumnType(NUMBER, options, as_text=True)
                if all(map(is_number_text, options))
                else ColumnType(CATEGORY, options)
            )
        elif dtype.kind == "b" or _TAG_COLUMN.search(column):
            result[column] = ColumnType(BOOLEAN)
        elif dtype.kind == "O":
            result[column] = ColumnType(TEXT)
        else:
            result[column] = ColumnType(OTHER)
    return result


def is_number_text(text: str) -> bool:
    """Whether a text is a number as written, not a code such as ``007``."""

    return re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", text.strip()) is not None


__all__ = [
    "BOOLEAN",
    "CATEGORY",
    "ColumnType",
    "NUMBER",
    "OTHER",
    "TEXT",
    "column_types",
    "is_number_text",
    "score_column_options",
]
