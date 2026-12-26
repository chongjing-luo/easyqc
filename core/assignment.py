"""Balanced random rater assignment ("新增列 › 评分者分配").

``assign_rater_column`` gives every row ``per_item`` DISTINCT raters, drawn
at random with the totals kept balanced across raters (greedy least-count
pick with random tie-break). The result is ONE column: each cell holds the
row's raters in rater-list order, joined by "; " — for example
"rater1; rater3". Raters then filter the list on that column
("rater 包含 rater1").

Layer: core. Pure pandas + stdlib random. No GUI, no persistence.
"""

from __future__ import annotations

import random
import re
from collections.abc import Iterable, Mapping

import pandas as pd

from core.rating_identity import RatingIdentityError, validate_rater


ASSIGNMENT_SEPARATOR = "; "
_NAME_SEPARATORS = re.compile(r"[,，;；\s]+")


def parse_rater_names(text: str) -> list[str]:
    """Split typed rater names on commas, semicolons or spaces, keeping order."""

    names: list[str] = []
    for part in _NAME_SEPARATORS.split(str(text or "")):
        part = part.strip()
        if part and part not in names:
            names.append(part)
    return names


def check_rater_names(raters: Iterable[object]) -> list[str]:
    """Return the rater names, refusing ones a "包含" filter would mix up.

    A name must be a valid rater ID (the module's 质控员: 1-32 ASCII letters,
    digits or underscores), so that the column matches the rating results.
    Raters find their rows by filtering the assignment column with
    "包含 <名字>", which ignores case. Two names that are equal ignoring
    case, or one that is part of another (``r1`` and ``r10``), would each
    pick up the other's rows, so they are refused with a reason.
    """

    names = [str(r).strip() for r in raters or [] if r is not None and str(r).strip()]
    if not names:
        raise ValueError("评分者名单不能为空")
    for name in names:
        try:
            validate_rater(name)
        except RatingIdentityError:
            raise ValueError(
                "评分者名字要和模块里的质控员写法一致"
                f"（1–32 个英文字母、数字或下划线）：{name}"
            ) from None
    for index, name in enumerate(names):
        for other in names[index + 1:]:
            if name.casefold() == other.casefold():
                raise ValueError(f"评分者名字重复（不区分大小写）：{name} 与 {other}")
    for name in names:
        for other in names:
            if name != other and name.casefold() in other.casefold():
                raise ValueError(
                    f"评分者名字“{name}”是“{other}”的一部分：按“包含”筛选前者时，"
                    "分给后者的条目也会被选出来；请给其中一位换个名字"
                )
    return names


def count_assigned(values: Iterable[object], raters: Iterable[str]) -> dict[str, int]:
    """How many cells of an assignment column name each rater."""

    counts = {name: 0 for name in raters}
    for value in values:
        if value is None or (not isinstance(value, str) and pd.isna(value)):
            continue
        for part in str(value).split(";"):
            part = part.strip()
            if part in counts:
                counts[part] += 1
    return counts


def assign_rater_column(
    df: pd.DataFrame,
    raters: list[str],
    per_item: int = 1,
    *,
    seed: int | None = None,
    strata: str | None = None,
    prior_counts: Mapping[str, int] | None = None,
) -> pd.Series:
    """Return one cell per row of ``df``: the ``per_item`` raters it goes to.

    Balance: each row takes the ``per_item`` raters with the smallest running
    counts (random tie-break), so totals stay balanced (spread <= per_item)
    while remaining a random assignment; a row never gets the same rater
    twice. ``prior_counts`` starts the counts from work already assigned
    elsewhere (rows kept from an earlier assignment), so the new rows even
    out the grand total.

    ``strata`` (optional column name) processes rows stratum by stratum in
    first-appearance order with one SHARED counter, so each stratum stays
    balanced as well as the grand total; a blank stratum value raises (a
    silent "unknown" stratum would skew the design).

    Cells list the raters in the order of ``raters``, joined by
    :data:`ASSIGNMENT_SEPARATOR`. Non-mutating; deterministic with ``seed``.
    """

    names = check_rater_names(raters)
    if per_item is None or isinstance(per_item, bool) or int(per_item) < 1:
        raise ValueError(f"每条的评分人数必须 >= 1: {per_item!r}")
    per_item = int(per_item)
    if per_item > len(names):
        raise ValueError(f"每条的评分人数({per_item})不能超过评分者数({len(names)})")

    rng = random.Random(seed)
    counts = {name: int((prior_counts or {}).get(name, 0)) for name in names}
    order = {name: position for position, name in enumerate(names)}
    positions = list(range(len(df)))
    if strata is None:
        groups: list[list[int]] = [positions]
    else:
        if strata not in df.columns:
            raise ValueError(f"分层列不存在: {strata!r}")
        values = df[strata].tolist()
        blanks = sum(
            1 for value in values
            if value is None or pd.isna(value) or (isinstance(value, str) and not value.strip())
        )
        if blanks:
            raise ValueError(f"分层列 {strata!r} 存在 {blanks} 个空值，无法分层分配")
        by_stratum: dict[object, list[int]] = {}
        for position, value in zip(positions, values):
            by_stratum.setdefault(value, []).append(position)
        groups = list(by_stratum.values())

    cells: list[str] = [""] * len(df)
    for group in groups:
        here = dict.fromkeys(names, 0)
        for position in group:
            # Among raters level overall, those with fewer rows in this stratum
            # come first: a random pick alone lets a stratum drift apart.
            ranked = sorted(
                names,
                key=lambda name: (counts[name], here[name], rng.random()),
            )
            chosen = sorted(ranked[:per_item], key=order.__getitem__)
            for name in chosen:
                counts[name] += 1
                here[name] += 1
            cells[position] = ASSIGNMENT_SEPARATOR.join(chosen)
    return pd.Series(cells, index=df.index, dtype="object")


__all__ = [
    "ASSIGNMENT_SEPARATOR",
    "assign_rater_column",
    "check_rater_names",
    "count_assigned",
    "parse_rater_names",
]
