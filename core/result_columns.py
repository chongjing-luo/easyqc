"""Work out the columns that people added to the QC results table.

Each recipe (:class:`core.result_column.ResultColumn`) sees the list, the
ratings, the associated columns and the added columns before it. A formula is
evaluated here every time the table is built. Python is not run here: a script
can be slow, can fail, and may come with somebody else's project. The values of
its last run are shown, and it counts as out of date once the table it read is
no longer the same.

Nothing here stops a project from opening: a recipe that no longer works leaves
its column out or cells blank and says why.

Layer: core. Pure functions: no files and no Qt.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from core.formula_engine import FormulaEngine
from core.formula_parser import FormulaError, FormulaParser
from core.module_filter import resolve_module_filter_identities
from core.result_association import RESULT_COLUMN
from core.result_column import FORMULA, ResultColumn
from core.row_scope import merge_column
from core.table_view_service import TableViewError, filter_expression_columns
from models.result_association import is_reserved_output
from models.table_view_state import FilterExpression, filter_expression_to_json_object

IDENTITY = "easyqcid"
# The table of the project that keeps the values Python made.
RESULT_VALUES = "result_columns"


@dataclass(frozen=True)
class ResultColumnState:
    """One recipe, the columns it shows now, and what is wrong with them."""

    column: ResultColumn
    shown: tuple[str, ...] = ()
    # Python: the table has changed since the values were made.
    stale: bool = False
    problem: str = ""


@dataclass(frozen=True)
class ResultTable:
    """The results table with its added columns."""

    table: pd.DataFrame
    states: tuple[ResultColumnState, ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(name for state in self.states for name in state.shown)


def value_key(name: str, run: str) -> str:
    """The column of the values table that holds ``name`` as made by ``run``."""

    return f"{name}@{run}"


def add_result_columns(
    table: pd.DataFrame,
    columns: Sequence[ResultColumn],
    *,
    values: pd.DataFrame | None = None,
    constants: Mapping[str, Any] | None = None,
) -> ResultTable:
    """Return ``table`` (not changed) with the columns of ``columns``, in order.

    ``values`` is the table of kept Python values, by ``easyqcid``.
    """

    result = table.copy(deep=False)
    digests: dict[str, bytes] = {}
    states = []
    for column in columns:
        taken = [
            name for name in column.names
            if name in result.columns or is_reserved_output(name)
        ]
        shown = tuple(name for name in column.names if name not in taken)
        problem = f"与表里已有的列重名，没有显示：{', '.join(taken)}" if taken else ""
        stale = False
        if shown and column.kind == FORMULA:
            series, trouble = _formula_values(result, column)
            problem = trouble or problem
            if series is None:
                shown = ()
            else:
                result[shown[0]] = series.array
        elif shown:
            stale = column.run != python_run(result, column, constants, digests)
            kept = None if values is None else values.set_index(IDENTITY)
            identities = result[IDENTITY]
            for name in shown:
                key = value_key(name, column.run)
                if kept is not None and key in kept.columns:
                    result[name] = identities.map(kept[key])
                else:
                    stale = True
                    result[name] = pd.Series(None, index=result.index, dtype=object)
        states.append(ResultColumnState(column, shown, stale, problem))
    return ResultTable(result, tuple(states))


def chosen_rows(table: pd.DataFrame, expression: FilterExpression) -> tuple[str, ...]:
    """The easyqcids that meet a recipe's filter now."""

    return resolve_module_filter_identities(
        _with_unrated_columns(table, filter_expression_columns(expression)), expression
    )


def _with_unrated_columns(table: pd.DataFrame, needed: Sequence[str]) -> pd.DataFrame:
    """``table`` with blank stand-ins for result columns that nobody has rated yet."""

    missing = [
        name for name in needed if name not in table.columns and RESULT_COLUMN.fullmatch(name)
    ]
    if not missing:
        return table
    return table.assign(**{name: pd.Series(None, index=table.index, dtype=object) for name in missing})


def _formula_values(
    table: pd.DataFrame, column: ResultColumn
) -> tuple[pd.Series | None, str]:
    """The values of a formula (None: it cannot be used) and what is wrong."""

    try:
        parsed = FormulaParser().parse(column.source)
        table = _with_unrated_columns(table, parsed.referenced_columns)
        mask = np.ones(len(table), dtype=bool)
        if column.filter is not None:
            mask = table[IDENTITY].isin(chosen_rows(table, column.filter)).to_numpy(dtype=bool)
        evaluation = FormulaEngine().evaluate(table.loc[mask], parsed)
    except (ArithmeticError, FormulaError, TableViewError, TypeError, ValueError) as exc:
        return None, str(exc)
    failed = evaluation.errors.dropna()
    problem = (
        f"有 {len(failed)} 行算不出来，暂时留空：{failed.iloc[0]}" if len(failed) else ""
    )
    return merge_column(evaluation.values, mask), problem


def python_run(
    table: pd.DataFrame,
    column: ResultColumn,
    constants: Mapping[str, Any] | None = None,
    digests: dict[str, bytes] | None = None,
) -> str:
    """A name for running ``column`` on this very table.

    The same table, code, filter and (where the code reads them) constants give
    the same name, so a kept name that differs means the values are out of date.
    ``digests`` keeps the digest of each column between calls on one table.
    """

    digests = {} if digests is None else digests
    total = hashlib.sha256()
    for name in map(str, table.columns):
        if name not in digests:
            hashed = pd.util.hash_pandas_object(
                table[name].astype(str) if name == IDENTITY else table[name], index=False
            )
            digests[name] = hashlib.sha256(hashed.to_numpy().tobytes()).digest()
        total.update(name.encode("utf-8") + b"\0" + digests[name])
    recipe: list[object] = [column.source]
    if column.filter is not None:
        recipe.append(filter_expression_to_json_object(column.filter))
    if re.search(r"\bconst\b", column.source):
        recipe.append(dict(constants or {}))
    total.update(json.dumps(recipe, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8"))
    return total.hexdigest()[:16]


def formula_reads(column: ResultColumn) -> tuple[str, ...]:
    """The columns a formula recipe and its filter name (Python code: only the filter's)."""

    names = [] if column.filter is None else list(filter_expression_columns(column.filter))
    if column.kind == FORMULA:
        try:
            names.extend(FormulaParser().parse(column.source).referenced_columns)
        except FormulaError:
            pass  # a formula that does not parse reads nothing; its state says so
    return tuple(names)


__all__ = [
    "RESULT_VALUES",
    "ResultColumnState",
    "ResultTable",
    "add_result_columns",
    "chosen_rows",
    "formula_reads",
    "python_run",
    "value_key",
]
