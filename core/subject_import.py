"""How an import draft lines up with the current QC list before it is written.

Pure functions, no I/O: the import page uses them to preview matches and the
configuration service uses them to turn a draft into the table it writes.
"""

from __future__ import annotations

import math
import numbers
from collections import Counter
from dataclasses import dataclass

import pandas as pd


IDENTITY_COLUMN = "easyqcid"
UNMATCHED_POLICIES = ("add", "ignore")
MATCH_CATEGORIES = ("matched", "new", "duplicate", "blank")
MAX_CHANGE_EXAMPLES = 3


class SubjectImportError(ValueError):
    """The draft cannot be matched with the chosen options."""


@dataclass(frozen=True)
class ImportMatchOptions:
    """How draft rows find their QC-list entry and what is written.

    ``key_column`` holds each row's identity; matched rows keep the list's own
    spelling of it. ``columns`` are the other draft columns to write (``None``:
    every column except the key column and any draft ``easyqcid`` column).
    ``unmatched`` decides, when merging columns, whether rows without a match
    become new entries (``add``) or are skipped (``ignore``).
    """

    key_column: str = IDENTITY_COLUMN
    trim: bool = True
    ignore_case: bool = True
    columns: tuple[str, ...] | None = None
    unmatched: str = "add"

    def __post_init__(self) -> None:
        if not isinstance(self.key_column, str) or not self.key_column:
            raise SubjectImportError("匹配列不能为空")
        if self.unmatched not in UNMATCHED_POLICIES:
            raise SubjectImportError(f"未匹配行的处理方式无效：{self.unmatched}")
        if self.columns is not None:
            object.__setattr__(self, "columns", tuple(str(name) for name in self.columns))

    def write_columns(self, draft_columns: tuple[str, ...]) -> tuple[str, ...]:
        """The data columns written for a draft with ``draft_columns``."""

        excluded = {IDENTITY_COLUMN}
        if self.columns is None:
            excluded.add(self.key_column)
            return tuple(name for name in draft_columns if name not in excluded)
        unknown = [name for name in self.columns if name not in draft_columns]
        if unknown:
            raise SubjectImportError("导入表中没有这些列：" + "、".join(unknown))
        wanted = set(self.columns)
        return tuple(
            name for name in draft_columns if name in wanted and name not in excluded
        )


@dataclass(frozen=True)
class ImportMatch:
    """Where each draft row lands. Positions are draft row positions."""

    identities: tuple[str, ...]
    matched: tuple[int, ...]
    new: tuple[int, ...]
    duplicate: tuple[int, ...]
    blank: tuple[int, ...]
    only_in_list: tuple[str, ...]

    def positions(self, category: str) -> tuple[int, ...]:
        if category not in MATCH_CATEGORIES:
            raise KeyError(category)
        return getattr(self, category)


@dataclass(frozen=True)
class ColumnChange:
    column: str
    count: int
    examples: tuple[tuple[str, object, object], ...]


@dataclass(frozen=True)
class ImportChanges:
    """Existing list values a write would change."""

    columns: tuple[ColumnChange, ...]
    table: pd.DataFrame

    @property
    def total(self) -> int:
        return sum(change.count for change in self.columns)


def key_text(value: object, *, trim: bool) -> str:
    """One draft key as text ("" for blank)."""

    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        text = str(int(value))
    else:
        text = str(value)
    return text.strip() if trim else text


def match_import(
    draft: pd.DataFrame,
    current_ids: list[str] | tuple[str, ...],
    options: ImportMatchOptions,
) -> ImportMatch:
    """Line draft rows up with ``current_ids`` under ``options``."""

    if options.key_column not in draft.columns:
        raise SubjectImportError(f"导入表中没有匹配列 {options.key_column}")
    fold = (lambda text: text.casefold()) if options.ignore_case else (lambda text: text)
    canonical: dict[str, str] = {}
    for identity in current_ids:
        canonical.setdefault(fold(str(identity)), str(identity))
    keys = [key_text(value, trim=options.trim) for value in draft[options.key_column].tolist()]
    counts = Counter(fold(key) for key in keys if key)
    identities: list[str] = []
    matched: list[int] = []
    new: list[int] = []
    duplicate: list[int] = []
    blank: list[int] = []
    seen: set[str] = set()
    for position, key in enumerate(keys):
        if not key:
            blank.append(position)
            identities.append("")
            continue
        folded = fold(key)
        identity = canonical.get(folded, key)
        identities.append(identity)
        if counts[folded] > 1:
            duplicate.append(position)
        elif folded in canonical:
            matched.append(position)
        else:
            new.append(position)
        seen.add(folded)
    only_in_list = tuple(
        str(identity) for identity in current_ids if fold(str(identity)) not in seen
    )
    return ImportMatch(
        identities=tuple(identities),
        matched=tuple(matched),
        new=tuple(new),
        duplicate=tuple(duplicate),
        blank=tuple(blank),
        only_in_list=only_in_list,
    )


def prepare_import(
    draft: pd.DataFrame,
    current_ids: list[str] | tuple[str, ...],
    options: ImportMatchOptions,
    *,
    mode: str,
) -> tuple[pd.DataFrame, ImportMatch]:
    """The table to write: ``easyqcid`` from the key column, then the chosen columns.

    Matched rows use the list's spelling of the identity; with ``unmatched ==
    "ignore"`` and ``mode == "merge_columns"`` only rows that match no list
    entry (``match.new``) are left out. Blank and duplicate keys are always
    kept so that validation reports them, whichever ``unmatched`` is chosen.
    """

    match = match_import(draft, current_ids, options)
    columns = options.write_columns(tuple(str(name) for name in draft.columns))
    frame = draft.loc[:, list(columns)].copy(deep=True).reset_index(drop=True)
    keys = [
        identity if identity else key_text(value, trim=options.trim) or None
        for identity, value in zip(match.identities, draft[options.key_column].tolist())
    ]
    frame.insert(0, IDENTITY_COLUMN, pd.Series(keys, dtype="object"))
    if ignores_unmatched(options, mode) and match.new:
        dropped = set(match.new)
        keep = [position for position in range(len(frame)) if position not in dropped]
        frame = frame.iloc[keep].reset_index(drop=True)
    return frame, match


def ignores_unmatched(options: ImportMatchOptions, mode: str) -> bool:
    """Whether rows that match no list entry are skipped for this write."""

    return mode == "merge_columns" and options.unmatched == "ignore"


def _same(left: object, right: object) -> bool:
    left_missing = _missing(left)
    right_missing = _missing(right)
    if left_missing or right_missing:
        return left_missing and right_missing
    if _number(left) and _number(right):
        return float(left) == float(right)  # type: ignore[arg-type]
    return str(left) == str(right)


def _missing(value: object) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _number(value: object) -> bool:
    return isinstance(value, numbers.Number) and not isinstance(value, bool)


def import_changes(current: pd.DataFrame, candidate: pd.DataFrame) -> ImportChanges:
    """Existing (row, column) values in ``current`` that ``candidate`` changes."""

    rows: list[tuple[str, str, object, object]] = []
    columns: list[ColumnChange] = []
    if current.empty or IDENTITY_COLUMN not in candidate.columns:
        return ImportChanges((), pd.DataFrame(columns=[IDENTITY_COLUMN, "column", "old", "new"]))
    by_id = candidate.set_index(IDENTITY_COLUMN, drop=False)
    ids = [identity for identity in current[IDENTITY_COLUMN].tolist() if identity in by_id.index]
    old_frame = current.set_index(IDENTITY_COLUMN, drop=False).loc[ids]
    new_frame = by_id.loc[ids]
    for column in current.columns:
        if column == IDENTITY_COLUMN or column not in candidate.columns:
            continue
        changed: list[tuple[str, object, object]] = []
        for identity, old, new in zip(ids, old_frame[column].tolist(), new_frame[column].tolist()):
            if not _same(old, new):
                changed.append((str(identity), old, new))
        if changed:
            columns.append(
                ColumnChange(str(column), len(changed), tuple(changed[:MAX_CHANGE_EXAMPLES]))
            )
            rows.extend((identity, str(column), old, new) for identity, old, new in changed)
    table = pd.DataFrame(rows, columns=[IDENTITY_COLUMN, "column", "old", "new"])
    return ImportChanges(tuple(columns), table)


__all__ = [
    "ColumnChange",
    "IDENTITY_COLUMN",
    "ImportChanges",
    "ImportMatch",
    "ImportMatchOptions",
    "MATCH_CATEGORIES",
    "SubjectImportError",
    "UNMATCHED_POLICIES",
    "ignores_unmatched",
    "import_changes",
    "key_text",
    "match_import",
    "prepare_import",
]
