"""The order in which a module's QC list is gone through.

Stored with the module as ``qc_order``; without it the master list decides.

    {"schema_version": 1, "mode": "columns", "sort_rules": [{"column": "site", "ascending": true}]}
    {"schema_version": 1, "mode": "random", "seed": 482913}

A random place comes from the seed and the easyqcid alone. The order is therefore
the same in every session, on every computer and for every rater, and an entry
added to the list later leaves the others in their order.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from core.table_view_service import sort_rule_columns
from models.table_view_state import (
    SortRule,
    sort_rules_from_json_object,
    sort_rules_to_json_object,
)

ORDER_LIST = "list"
ORDER_COLUMNS = "columns"
ORDER_RANDOM = "random"


@dataclass(frozen=True)
class ModuleOrder:
    """List order, sorted by ``sort_rules``, or shuffled with ``seed``."""

    mode: str = ORDER_LIST
    sort_rules: tuple[SortRule, ...] = ()
    seed: int = 0

    def __post_init__(self) -> None:
        if self.mode not in (ORDER_LIST, ORDER_COLUMNS, ORDER_RANDOM):
            raise ValueError(f"不支持的质控顺序: {self.mode}")
        if (self.mode == ORDER_COLUMNS) != bool(self.sort_rules):
            raise ValueError("按列排序至少要有一条排序规则")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool) or self.seed < 0:
            raise ValueError("随机顺序的编号必须是非负整数")

    def columns(self) -> tuple[str, ...] | None:
        """The columns read; ``None`` when a formula does not parse."""

        names: list[str] = []
        for rule in self.sort_rules:
            columns = sort_rule_columns(rule)
            if columns is None:
                return None
            names.extend(column for column in columns if column not in names)
        return tuple(names)

    def to_json_object(self) -> dict[str, Any] | None:
        """What the module stores; ``None`` for the order of the list."""

        if self.mode == ORDER_COLUMNS:
            return {
                "schema_version": 1,
                "mode": self.mode,
                "sort_rules": sort_rules_to_json_object(self.sort_rules),
            }
        if self.mode == ORDER_RANDOM:
            return {"schema_version": 1, "mode": self.mode, "seed": self.seed}
        return None


def module_order(module: Mapping[str, Any]) -> ModuleOrder:
    """The order stored in one module payload; ``ValueError`` when it is damaged."""

    payload = module.get("qc_order")
    if payload is None:
        return ModuleOrder()
    if not isinstance(payload, Mapping) or payload.get("schema_version") != 1:
        raise ValueError("模块里保存的质控顺序无法读取")
    mode = payload.get("mode")
    if mode == ORDER_RANDOM:
        return ModuleOrder(ORDER_RANDOM, seed=payload.get("seed"))
    if mode == ORDER_COLUMNS:
        return ModuleOrder(
            ORDER_COLUMNS, sort_rules_from_json_object(payload.get("sort_rules"))
        )
    raise ValueError(f"不支持的质控顺序: {mode}")


def new_seed() -> int:
    """Six digits: short enough to write down."""

    return 100_000 + secrets.randbelow(900_000)


def shuffled(identities: Iterable[str], seed: int) -> tuple[str, ...]:
    """``identities`` in the random order that belongs to ``seed``."""

    return tuple(
        sorted(
            identities,
            key=lambda identity: (
                hashlib.sha256(f"{seed}:{identity}".encode("utf-8")).digest(),
                identity,
            ),
        )
    )


__all__ = [
    "ORDER_COLUMNS",
    "ORDER_LIST",
    "ORDER_RANDOM",
    "ModuleOrder",
    "module_order",
    "new_seed",
    "shuffled",
]
