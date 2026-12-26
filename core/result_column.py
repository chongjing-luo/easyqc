"""How a column that exists only in the QC results table is made.

The results table is put together from the list and the rating files each time,
so a column added to it is kept as a recipe, not as values: a formula is worked
out again with every refresh. Python code only runs when a person starts it;
its last values are kept beside the list (see ``core.result_columns``).

Layer: core. Data only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from models.table_view_state import (
    FilterExpression,
    filter_expression_from_json_object,
    filter_expression_to_json_object,
)

FORMULA = "formula"
PYTHON = "python"


@dataclass(frozen=True)
class ResultColumn:
    """One formula, or one Python script with the columns it makes."""

    names: tuple[str, ...]
    kind: str
    source: str
    # Only the entries that meet it are computed; the others stay blank.
    filter: FilterExpression | None = None
    # Python: names the run whose values are kept.
    run: str = ""

    def __post_init__(self) -> None:
        if self.kind not in (FORMULA, PYTHON):
            raise ValueError(f"unknown result column kind: {self.kind!r}")
        if not self.names or len(set(self.names)) != len(self.names):
            raise ValueError("a result column needs names, each once")
        if self.kind == FORMULA and len(self.names) != 1:
            raise ValueError("a formula makes one result column")
        for name in self.names:
            if not isinstance(name, str) or not name or name != name.strip() or "." in name:
                raise ValueError(f"invalid result column name: {name!r}")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("a result column needs a formula or code")

    def with_run(self, run: str) -> "ResultColumn":
        return replace(self, run=run)

    def to_dict(self) -> dict[str, object]:
        record: dict[str, object] = {
            "names": list(self.names), "kind": self.kind, "source": self.source,
        }
        if self.filter is not None:
            record["filter"] = filter_expression_to_json_object(self.filter)
        if self.run:
            record["run"] = self.run
        return record

    @classmethod
    def from_dict(cls, record: object) -> "ResultColumn":
        if not isinstance(record, Mapping) or not isinstance(record.get("names"), list):
            raise ValueError("result_columns entries must be objects with names")
        chosen = record.get("filter")
        return cls(
            tuple(record["names"]),
            str(record.get("kind")),
            record.get("source"),  # type: ignore[arg-type]
            None if chosen is None else filter_expression_from_json_object(chosen),
            str(record.get("run", "")),
        )


def parse_result_columns(payload: object) -> tuple[ResultColumn, ...]:
    """Read the ``result_columns`` setting; anything malformed raises ValueError."""

    if not isinstance(payload, (list, tuple)):
        raise ValueError("result_columns must be an array")
    columns = tuple(ResultColumn.from_dict(record) for record in payload)
    names = [name for column in columns for name in column.names]
    if len(set(names)) != len(names):
        raise ValueError("result_columns has a name twice")
    return columns


__all__ = ["FORMULA", "PYTHON", "ResultColumn", "parse_result_columns"]
