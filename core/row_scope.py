"""Compute a new column over some rows only ("新增列 › 只计算筛选出的行").

The new-column window can limit a calculation to the rows that the table's
filter showed when the window was opened. The rows are named by
``easyqcid``, so the choice does not depend on the table's sort order and
survives a reload of the list.

What "only these rows" means, for every way of adding a column:

* the calculation sees only these rows — a formula is evaluated on them,
  a Python script gets them as ``df``, groups and rater assignments are
  drawn among them;
* rows outside the choice are not computed: a new column is blank there,
  an existing column (overwrite, or changed by Python) keeps its values.

Layer: core. Pure pandas/numpy; no GUI and no persistence.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import pandas as pd
from pandas.api import types as ptypes

from models.table_view_state import FilterExpression


IDENTITY_COLUMN = "easyqcid"


class RowScopeError(ValueError):
    """The rows to compute cannot be applied to this table."""


class SelectedRows(tuple[str, ...]):
    """The easyqcids an operation works on, and the filter that chose them.

    Used wherever a plain tuple of easyqcids is; the work journal reads
    ``filter`` to say which condition the rows met.
    """

    filter: FilterExpression | None

    def __new__(
        cls, easyqcids: Iterable[str], chosen_by: FilterExpression | None = None
    ) -> "SelectedRows":
        rows = super().__new__(cls, easyqcids)
        rows.filter = chosen_by
        return rows


@dataclass(frozen=True, slots=True)
class FilteredRows:
    """What the table's filter showed when the new-column window opened.

    ``active`` says whether a filter was applied at all. ``easyqcids`` are
    the rows it showed (unique, in table order). ``view_rows`` is how many
    table rows it showed: the same number for the master list and the wide
    results table, more for the long results table, where one easyqcid has
    one row per module and rater. ``filter`` is the filter itself.
    """

    active: bool
    easyqcids: tuple[str, ...] = ()
    view_rows: int = 0
    filter: FilterExpression | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "easyqcids", unique_rows(self.easyqcids, allow_empty=True))
        if not self.active and self.easyqcids:
            raise RowScopeError("没有筛选时不能指定要计算的行")
        object.__setattr__(self, "view_rows", max(int(self.view_rows), 0))


def unique_rows(rows: Iterable[object], *, allow_empty: bool = False) -> tuple[str, ...]:
    """Return the non-blank easyqcids of ``rows``, each once, in order."""

    if isinstance(rows, (str, bytes)):
        raise TypeError("要计算的行必须是 easyqcid 列表")
    result: list[str] = []
    seen: set[str] = set()
    for value in rows:
        text = "" if value is None or value is pd.NA else str(value).strip()
        if not text:
            raise RowScopeError("要计算的行里有空的 easyqcid")
        if text not in seen:
            seen.add(text)
            result.append(text)
    if not result and not allow_empty:
        raise RowScopeError("没有要计算的行")
    return tuple(result)


def row_mask(frame: pd.DataFrame, rows: Iterable[object]) -> np.ndarray:
    """Return one flag per row of ``frame``: True for the rows to compute.

    Rows named in ``rows`` but missing from ``frame`` are ignored (they may
    have been deleted since the filter was applied); if none is left the
    calculation cannot run.
    """

    if not isinstance(frame, pd.DataFrame):
        raise TypeError("表格必须是 DataFrame")
    if IDENTITY_COLUMN not in frame.columns:
        raise RowScopeError("表格缺少 easyqcid 列，不能只计算筛选出的行")
    wanted = set(unique_rows(rows))
    identities = frame[IDENTITY_COLUMN].astype("string").str.strip()
    mask = identities.isin(wanted).fillna(False).to_numpy(dtype=bool)
    if not mask.any():
        raise RowScopeError(
            "筛选出的行都已不在表格中（可能已被删除）；请重新筛选后再试"
        )
    return mask


def merge_column(
    values: pd.Series,
    mask: np.ndarray,
    *,
    base: pd.Series | None = None,
) -> pd.Series:
    """Return a whole column: ``values`` on the computed rows, the rest kept.

    ``values`` holds one value per True flag of ``mask``, in row order.
    Without ``base`` (a new column) the other rows are blank; with ``base``
    (an existing column) they keep its values. Integer and true/false
    results become nullable types so that blank rows do not turn whole
    numbers into decimals ("21" stays "21", not "21.0"). The result has a
    0..n-1 index.
    """

    flags = np.asarray(mask, dtype=bool)
    positions = np.flatnonzero(flags)
    if len(values) != len(positions):
        raise RowScopeError("计算结果的行数与要计算的行数不一致")
    scoped = _nullable(pd.Series(values.array, copy=True))
    scoped.index = pd.RangeIndex(len(positions)) if not len(positions) else positions
    full_index = pd.RangeIndex(len(flags))
    if base is None or flags.all():
        if base is not None and len(base) != len(flags):
            raise RowScopeError("原有列的行数与表格不一致")
        return scoped.reindex(full_index)
    if len(base) != len(flags):
        raise RowScopeError("原有列的行数与表格不一致")
    kept = pd.Series(base.array, copy=True)
    if ptypes.is_integer_dtype(kept.dtype) and ptypes.is_integer_dtype(scoped.dtype):
        kept = _nullable(kept)
    kept = kept[~flags]
    if not len(scoped):
        return kept.reindex(full_index)
    return pd.concat([kept, scoped]).sort_index().reindex(full_index)


def _nullable(series: pd.Series) -> pd.Series:
    dtype = series.dtype
    if isinstance(dtype, pd.api.extensions.ExtensionDtype):
        return series
    if ptypes.is_bool_dtype(dtype):
        return series.astype("boolean")
    if ptypes.is_integer_dtype(dtype):
        return series.astype("UInt64" if ptypes.is_unsigned_integer_dtype(dtype) else "Int64")
    return series


__all__ = [
    "FilteredRows",
    "IDENTITY_COLUMN",
    "RowScopeError",
    "SelectedRows",
    "merge_column",
    "row_mask",
    "unique_rows",
]
