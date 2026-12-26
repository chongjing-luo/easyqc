"""How an import draft lines up with the current QC list before it is written.

Pure functions, no I/O: the import page uses them to preview matches and the
configuration service uses them to turn a draft into the table it writes.

Two ways to line rows up:

* by identity: one draft column holds each row's ``easyqcid``;
* by columns (``ImportMatchOptions.join``), like R's ``left_join``: one or
  more list columns paired with draft columns, e.g. ``subject = sub`` and
  ``session = ses``. A draft row may fill several list rows (one value per
  subject written to each of its sessions); draft rows that match no list row
  are skipped; draft rows whose key repeats, when that key matches the list,
  block the write because the list row would get two sets of values.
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
MAX_DUPLICATE_EXAMPLES = 5
KEY_JOINER = " + "


class SubjectImportError(ValueError):
    """The draft cannot be matched with the chosen options."""


@dataclass(frozen=True)
class ImportMatchOptions:
    """How draft rows find their QC-list entry and what is written.

    ``key_column`` holds each row's identity; matched rows keep the list's own
    spelling of it. ``columns`` are the other draft columns to write (``None``:
    every column except the key columns and any draft ``easyqcid`` column).
    ``unmatched`` decides, when merging columns, whether rows without a match
    become new entries (``add``) or are skipped (``ignore``).

    ``join`` matches by columns instead: ``(list column, draft column)``
    pairs, all equal for a match (merging columns only; rows without a match
    are always skipped). A single ``("easyqcid", column)`` pair is the same as
    ``key_column=column``.
    """

    key_column: str = IDENTITY_COLUMN
    trim: bool = True
    ignore_case: bool = True
    columns: tuple[str, ...] | None = None
    unmatched: str = "add"
    join: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        if self.unmatched not in UNMATCHED_POLICIES:
            raise SubjectImportError(f"未匹配行的处理方式无效：{self.unmatched}")
        if self.columns is not None:
            object.__setattr__(self, "columns", tuple(str(name) for name in self.columns))
        pairs = tuple(self.join or ())
        for pair in pairs:
            if (
                not isinstance(pair, (tuple, list))
                or len(pair) != 2
                or not all(isinstance(name, str) and name for name in pair)
            ):
                raise SubjectImportError("匹配列不能为空")
        pairs = tuple((str(left), str(right)) for left, right in pairs)
        for side in (0, 1):
            names = [pair[side] for pair in pairs]
            repeated = sorted({name for name in names if names.count(name) > 1})
            if repeated:
                raise SubjectImportError("匹配列重复：" + "、".join(repeated))
        if len(pairs) == 1 and pairs[0][0] == IDENTITY_COLUMN:
            object.__setattr__(self, "key_column", pairs[0][1])
            pairs = ()
        object.__setattr__(self, "join", pairs)
        if pairs:
            object.__setattr__(self, "key_column", pairs[0][1])
            object.__setattr__(self, "unmatched", "ignore")
        if not isinstance(self.key_column, str) or not self.key_column:
            raise SubjectImportError("匹配列不能为空")

    @property
    def joins_columns(self) -> bool:
        """Whether rows are matched by list columns rather than by easyqcid."""

        return bool(self.join)

    @property
    def draft_key_columns(self) -> tuple[str, ...]:
        """The draft columns that hold the match key."""

        if self.join:
            return tuple(draft for _list, draft in self.join)
        return (self.key_column,)

    @property
    def list_key_columns(self) -> tuple[str, ...]:
        """The list columns compared with :attr:`draft_key_columns`."""

        if self.join:
            return tuple(list_column for list_column, _draft in self.join)
        return (IDENTITY_COLUMN,)

    def write_columns(self, draft_columns: tuple[str, ...]) -> tuple[str, ...]:
        """The data columns written for a draft with ``draft_columns``."""

        excluded = {IDENTITY_COLUMN}
        if self.columns is None:
            excluded.update(self.draft_key_columns)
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
    """Where each draft row lands. Positions are draft row positions.

    By identity, ``identities`` is each row's easyqcid and ``new`` the rows
    that would become new entries. By columns, ``identities`` is each row's
    key as text (values joined by " + "), ``new`` the rows that match no list
    row (skipped), and ``targets`` the list easyqcids each row fills.
    """

    identities: tuple[str, ...]
    matched: tuple[int, ...]
    new: tuple[int, ...]
    duplicate: tuple[int, ...]
    blank: tuple[int, ...]
    only_in_list: tuple[str, ...]
    targets: tuple[tuple[str, ...], ...] = ()
    by_columns: bool = False

    @property
    def list_rows(self) -> int:
        """List rows that get values: one per matched row by identity."""

        if not self.by_columns:
            return len(self.matched)
        return sum(len(self.targets[position]) for position in self.matched)

    @property
    def skipped(self) -> tuple[int, ...]:
        """Draft rows a by-columns merge leaves out (no match, or a blank key)."""

        return tuple(sorted((*self.new, *self.blank))) if self.by_columns else ()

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
    *,
    list_table: pd.DataFrame | None = None,
) -> ImportMatch:
    """Line draft rows up with ``current_ids`` under ``options``.

    Matching by columns (``options.join``) also needs ``list_table``, the
    current list with the paired columns, in the order of ``current_ids``.
    """

    if options.joins_columns:
        return _match_by_columns(draft, current_ids, options, list_table)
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


def _key_values(
    frame: pd.DataFrame,
    columns: tuple[str, ...],
    options: ImportMatchOptions,
) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    """Each row's (folded key, key as written); a blank part gives ``()``."""

    fold = (lambda text: text.casefold()) if options.ignore_case else (lambda text: text)
    parts = [
        [key_text(value, trim=options.trim) for value in frame[column].tolist()]
        for column in columns
    ]
    keys: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    for row in zip(*parts) if parts else ():
        if any(not text for text in row):
            keys.append(((), ()))
        else:
            keys.append((tuple(fold(text) for text in row), tuple(row)))
    return keys


def _match_by_columns(
    draft: pd.DataFrame,
    current_ids: list[str] | tuple[str, ...],
    options: ImportMatchOptions,
    list_table: pd.DataFrame | None,
) -> ImportMatch:
    for column in options.draft_key_columns:
        if column not in draft.columns:
            raise SubjectImportError(f"导入表中没有匹配列 {column}")
    if list_table is None:
        list_table = pd.DataFrame({IDENTITY_COLUMN: list(current_ids)})
    for column in options.list_key_columns:
        if column not in list_table.columns:
            raise SubjectImportError(f"质控总名单中没有匹配列 {column}")
    if len(list_table) != len(current_ids):
        raise SubjectImportError("质控总名单与编号数量不一致")
    rows_by_key: dict[tuple[str, ...], list[str]] = {}
    for identity, (key, _written) in zip(
        current_ids, _key_values(list_table, options.list_key_columns, options)
    ):
        if key:
            rows_by_key.setdefault(key, []).append(str(identity))
    draft_keys = _key_values(draft, options.draft_key_columns, options)
    counts = Counter(key for key, _written in draft_keys if key)
    identities: list[str] = []
    targets: list[tuple[str, ...]] = []
    matched: list[int] = []
    new: list[int] = []
    duplicate: list[int] = []
    blank: list[int] = []
    filled: set[str] = set()
    for position, (key, written) in enumerate(draft_keys):
        identities.append(KEY_JOINER.join(written))
        found = tuple(rows_by_key.get(key, ())) if key else ()
        targets.append(found)
        if not key:
            blank.append(position)
        elif not found:
            new.append(position)
        elif counts[key] > 1:
            duplicate.append(position)
        else:
            matched.append(position)
            filled.update(found)
    only_in_list = tuple(
        str(identity) for identity in current_ids if str(identity) not in filled
    )
    return ImportMatch(
        identities=tuple(identities),
        matched=tuple(matched),
        new=tuple(new),
        duplicate=tuple(duplicate),
        blank=tuple(blank),
        only_in_list=only_in_list,
        targets=tuple(targets),
        by_columns=True,
    )


def duplicate_key_message(match: ImportMatch) -> str:
    """Why a by-columns merge cannot be written: keys that repeat in the draft.

    The rows themselves are shown by the page's "repeated" match tag.
    """

    keys = list(dict.fromkeys(match.identities[position] for position in match.duplicate))
    shown = "、".join(keys[:MAX_DUPLICATE_EXAMPLES]) + (
        "…" if len(keys) > MAX_DUPLICATE_EXAMPLES else ""
    )
    return (
        f"导入表中有 {len(match.duplicate)} 行的匹配值重复，名单里对应的条目不知道用哪一行：{shown}。"
        "请先在导入草稿里去重或改正再写入"
    )


def _prepare_by_columns(
    draft: pd.DataFrame,
    current_ids: list[str] | tuple[str, ...],
    options: ImportMatchOptions,
    *,
    mode: str,
    list_table: pd.DataFrame | None,
) -> tuple[pd.DataFrame, ImportMatch]:
    if mode != "merge_columns":
        raise SubjectImportError("按名单的其他列匹配只能用于「合并列」写入")
    match = _match_by_columns(draft, current_ids, options, list_table)
    if match.duplicate:
        raise SubjectImportError(duplicate_key_message(match))
    columns = options.write_columns(tuple(str(name) for name in draft.columns))
    source_of = {
        identity: position
        for position in match.matched
        for identity in match.targets[position]
    }
    order = [str(identity) for identity in current_ids if str(identity) in source_of]
    positions = [source_of[identity] for identity in order]
    frame = draft.iloc[positions].loc[:, list(columns)].copy(deep=True)
    frame = frame.reset_index(drop=True)
    frame.insert(0, IDENTITY_COLUMN, pd.Series(order, dtype="object"))
    return frame, match


def prepare_import(
    draft: pd.DataFrame,
    current_ids: list[str] | tuple[str, ...],
    options: ImportMatchOptions,
    *,
    mode: str,
    list_table: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, ImportMatch]:
    """The table to write: ``easyqcid`` from the key column, then the chosen columns.

    Matched rows use the list's spelling of the identity; with ``unmatched ==
    "ignore"`` and ``mode == "merge_columns"`` only rows that match no list
    entry (``match.new``) are left out. Blank and duplicate keys are always
    kept so that validation reports them, whichever ``unmatched`` is chosen.

    By columns, each matched draft row gives one row per list entry it fills
    (in list order); rows without a match or with a blank key are left out,
    and repeated keys that match the list raise :class:`SubjectImportError`.
    """

    if options.joins_columns:
        return _prepare_by_columns(
            draft, current_ids, options, mode=mode, list_table=list_table
        )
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

    return mode == "merge_columns" and (options.unmatched == "ignore" or options.joins_columns)


def same_value(left: object, right: object) -> bool:
    """Whether an import leaves a cell as it is: ``10`` and ``"10"`` are the same."""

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
            if not same_value(old, new):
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
    "KEY_JOINER",
    "ImportChanges",
    "ImportMatch",
    "ImportMatchOptions",
    "MATCH_CATEGORIES",
    "SubjectImportError",
    "UNMATCHED_POLICIES",
    "duplicate_key_message",
    "ignores_unmatched",
    "import_changes",
    "key_text",
    "match_import",
    "prepare_import",
]
