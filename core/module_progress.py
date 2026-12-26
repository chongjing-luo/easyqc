"""How far each QC module of a project has got: entries to rate and rated."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import pandas as pd

from core.module_filter import (
    normalize_module_filter,
    resolve_module_filter_identities,
)
from models.qcmodule import QCModule
from models.rating import Rating


@dataclass(frozen=True)
class ModuleProgress:
    """One module's list and how much of it its rater has rated.

    ``entries`` is None when the module's filter cannot be applied to the
    list. Without a rater the ratings of everyone count.
    """

    name: str
    label: str
    rater: str
    entries: int | None
    rated: int


def module_progress(
    modules: Iterable[QCModule],
    table: pd.DataFrame,
    ratings: Iterable[Rating],
) -> tuple[ModuleProgress, ...]:
    """Count, per module, the entries of its filtered list that have a rating."""

    rated: dict[str, dict[str, set[str]]] = {}
    for rating in ratings:
        if rating.is_unrated:  # saved by versions that allowed an empty rating
            continue
        raters = rated.setdefault(str(rating.module_name).strip(), {})
        raters.setdefault(str(rating.rater).strip(), set()).add(
            str(rating.easyqcid).strip()
        )
    everything: tuple[str, ...] | None = None
    result = []
    for module in modules:
        rater = str(module.rater or "").strip()
        by_rater = rated.get(module.name, {})
        done = by_rater.get(rater, set()) if rater else set().union(*by_rater.values())
        try:
            expression = normalize_module_filter(module.to_legacy_dict())
            if expression.groups:
                identities = resolve_module_filter_identities(table, expression)
            else:
                if everything is None:
                    everything = resolve_module_filter_identities(table, expression)
                identities = everything
        except (TypeError, ValueError):
            # The module page says what is wrong with the filter; the overview
            # only has no number for it.
            entries, count = None, 0
        else:
            entries, count = len(identities), len(done.intersection(identities))
        result.append(ModuleProgress(module.name, module.label, rater, entries, count))
    return tuple(result)


__all__ = ["ModuleProgress", "module_progress"]
