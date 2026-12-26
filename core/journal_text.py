"""What automatic work-journal entries say, as plain English text.

An entry's title says what was done; its text says how, in enough detail to do
it again: complete commands and code, filter conditions, matching columns.
The journal is always written in English, whatever the interface language.

The functions here only turn settings into text. A module, a result
association or any other settings object is flattened into named items
(:class:`Item`); :func:`change_lines` compares two such lists, so every kind
of settings change is described by the same few lines of code.

Layer: core. Pure functions: no file access and no Qt.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, NamedTuple

from core.custom_functions import custom_function_registry
from core.formula_parser import FormulaError, FormulaParser
from core.module_order import ORDER_RANDOM, module_order
from core.result_column import FORMULA, ResultColumn
from core.script_command import parse_script
from models.qcmodule import QCModule, ordered_command_groups
from models.result_association import ResultAssociationRule
from models.table_view_state import (
    FORMULA_FILTER_OPERATOR,
    FilterCondition,
    FilterExpression,
    SortRule,
    filter_expression_from_json_object,
)

# Old and new value on one line ("Name: old → new") up to this length together.
MAX_INLINE_CHANGE = 90
# Markers of a line that was taken out of, or put into, a longer text. The
# journal window colors the lines that start with them.
REMOVED = "  - "
ADDED = "  + "
_UNCHANGED = "    "

_OPERATORS = {
    "==": "=",
    "!=": "≠",
    ">": ">",
    ">=": "≥",
    "<": "<",
    "<=": "≤",
    "contains": "contains",
    "startswith": "starts with",
    "endswith": "ends with",
    "in": "is one of",
    "not_in": "is not one of",
}


class Item(NamedTuple):
    """One setting: ``key`` finds its counterpart, ``name`` is shown."""

    key: str
    name: str
    text: str


# ------------------------------------------------------------------ building
def names(values: Iterable[object]) -> str:
    return ", ".join(str(value) for value in values)


def indent(text: str, prefix: str = _UNCHANGED) -> list[str]:
    return [(prefix + line).rstrip() for line in str(text).splitlines()]


def value_text(value: Any) -> str:
    """A stored value as text: text as it is, anything else as JSON."""

    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return repr(value)


def item_lines(items: Iterable[Item]) -> list[str]:
    """Every item that has a value; a text of several lines goes below its name."""

    lines: list[str] = []
    for item in items:
        if not item.text.strip():
            continue
        if "\n" in item.text:
            lines.extend([f"{item.name}:", *indent(item.text)])
        else:
            lines.append(f"{item.name}: {item.text}")
    return lines


def value_change_lines(name: str, old: str, new: str) -> list[str]:
    """``old → new`` for short values, marked lines for long ones."""

    if "\n" not in old + new and len(old) + len(new) <= MAX_INLINE_CHANGE:
        return [f"{name}: {old or '(none)'} → {new or '(none)'}"]
    before, after = old.splitlines(), new.splitlines()
    lines = [f"{name}:"]
    for tag, a1, a2, b1, b2 in SequenceMatcher(None, before, after, False).get_opcodes():
        if tag == "equal":
            lines.extend((_UNCHANGED + line).rstrip() for line in before[a1:a2])
            continue
        lines.extend((REMOVED + line).rstrip() for line in before[a1:a2])
        lines.extend((ADDED + line).rstrip() for line in after[b1:b2])
    return lines


def change_lines(
    before: Iterable[Item], after: Iterable[Item]
) -> tuple[list[str], list[str]]:
    """(names of the changed items, lines saying old and new of each)."""

    old = {item.key: item for item in before}
    new = {item.key: item for item in after}
    changed: list[str] = []
    lines: list[str] = []
    for key in dict.fromkeys((*new, *old)):
        shown = new.get(key) or old[key]
        old_text = old[key].text if key in old else ""
        new_text = new[key].text if key in new else ""
        if old_text != new_text:
            changed.append(shown.name)
            lines.extend(value_change_lines(shown.name, old_text, new_text))
    return changed, lines


# ------------------------------------------------------------ filter and sort
def _operand(value: object) -> str:
    if isinstance(value, str):
        return f'"{value}"'
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _condition_text(condition: FilterCondition) -> str:
    operator, value = condition.operator, condition.value
    if operator == FORMULA_FILTER_OPERATOR:
        return str(value)
    column = f"[{condition.column}]"
    if operator == "isna":
        return f"{column} is empty"
    if operator == "notna":
        return f"{column} is not empty"
    if operator == "between" and isinstance(value, (list, tuple)) and len(value) == 2:
        return f"{column} between {_operand(value[0])} and {_operand(value[1])}"
    if operator in ("in", "not_in") and isinstance(value, (list, tuple)):
        return f"{column} {_OPERATORS[operator]} ({', '.join(map(_operand, value))})"
    return f"{column} {_OPERATORS.get(operator, operator)} {_operand(value)}"


def filter_text(expression: FilterExpression | None) -> str:
    """The enabled conditions on one line, e.g. ``[fd] > 0.5 and [site] = "A"``."""

    if expression is None:
        return ""
    words = {"all": " and ", "any": " or "}
    groups: list[tuple[int, str]] = []
    for group in expression.groups:
        parts = [_condition_text(item) for item in group.conditions if item.enabled]
        if parts:
            groups.append((len(parts), words.get(group.join, " or ").join(parts)))
    if len(groups) == 1:
        return groups[0][1]
    return words.get(expression.group_join, " or ").join(
        f"({text})" if count > 1 else text for count, text in groups
    )


def filter_formulas(expression: FilterExpression | None) -> tuple[str, ...]:
    if expression is None:
        return ()
    return tuple(
        str(condition.value)
        for group in expression.groups
        for condition in group.conditions
        if condition.enabled and condition.operator == FORMULA_FILTER_OPERATOR
    )


def sort_text(rules: Iterable[SortRule]) -> str:
    return ", ".join(
        f"{rule.formula if rule.is_formula else f'[{rule.column}]'} "
        f"{'ascending' if rule.ascending else 'descending'}"
        for rule in rules
    )


def function_lines(*formulas: str) -> list[str]:
    """The code of the custom functions the formulas use.

    Custom functions are kept on each computer, not in the project, so the
    journal is the only place in the project where their code is found.
    """

    used: set[str] = set()
    for formula in formulas:
        try:
            used |= FormulaParser().parse(formula).functions
        except (FormulaError, TypeError, ValueError):
            continue
    lines: list[str] = []
    for name in sorted(used):
        function = custom_function_registry.get(name)
        if function is not None:
            lines.append(f"Custom function {name} (called once per {function.mode}):")
            lines.extend(indent(function.source.strip("\n")))
    return lines


def _stored_filter(payload: Any) -> FilterExpression | None:
    if not isinstance(payload, Mapping):
        return None
    return filter_expression_from_json_object(dict(payload))


def _filter_item_text(expression: FilterExpression | None) -> str:
    text = filter_text(expression)
    return "\n".join([text, *function_lines(*filter_formulas(expression))]) if text else ""


# -------------------------------------------------------------------- modules
# Not settings of the module: its name is reported by itself, the rest is
# bookkeeping or belongs to a rating.
_MODULE_SKIPPED = frozenset({
    "name", "label", "rater", "scores", "tags", "code", "interper", "commands",
    "software", "qc_filter", "qc_order", "time", "easyqcid", "value", "code_exe",
})
_MODULE_OTHER_NAMES = {
    "control": "Close running viewers before opening the next",
    "watch_mode": "Read-only",
    "select_filter": "Old-format list filter",
    "notes": "Notes",
    "button": "Button style",
    "showing": "Shown",
}


def _order_text(payload: Mapping[str, Any]) -> str:
    order = module_order(payload)
    if order.mode == ORDER_RANDOM:
        return f"random (seed {order.seed})"
    keys = [
        f"{rule.formula or f'[{rule.column}]'} {'ascending' if rule.ascending else 'descending'}"
        for rule in order.sort_rules
    ]
    formulas = [rule.formula for rule in order.sort_rules if rule.formula]
    return "\n".join([", ".join(keys), *function_lines(*formulas)]) if keys else ""


def module_items(payload: Mapping[str, Any]) -> list[Item]:
    """Every setting of one module that decides what raters see and record."""

    module = QCModule.from_legacy_dict(dict(payload))
    items = [
        Item("label", "Display name", str(module.label or "")),
        Item("rater", "Rater", str(module.rater or "")),
    ]
    for number, (key, score) in enumerate(module.scores.items(), 1):
        options = score.num_ or score.num
        items.append(Item(f"score.{key}", f"Score {number}", f"{score.label} (options: {options})"))
    for number, (key, tag) in enumerate(module.tags.items(), 1):
        checked = " (checked by default)" if tag.value else ""
        items.append(Item(f"tag.{key}", f"Tag {number}", f"{tag.label}{checked}"))
    groups = ordered_command_groups(module.commands)
    commands = (
        [(group.code, group.interper, group.software) for group in groups]
        if groups
        else [(module.code, module.interper, module.software)]
    )
    for number, (code, mode, software) in enumerate(commands, 1):
        if not str(code or "").strip():
            continue
        script = parse_script(str(code))
        if script is not None:
            code = script.body
            mode = script.description
        items.append(Item(f"command.{number}", f"Command {number}", str(code).strip()))
        items.append(Item(f"mode.{number}", f"Command {number} mode", str(mode)))
        items.append(
            Item(f"software.{number}", f"Command {number} software", names(software))
        )
    items.append(Item("filter", "QC list filter", _filter_item_text(_stored_filter(module.qc_filter))))
    items.append(Item("order", "QC order", _order_text(payload)))
    # Whatever else a module has, now or in a later format, is not left out.
    defaults = QCModule(name=module.name, label=module.label).to_legacy_dict()
    stored = module.to_legacy_dict()
    for key in stored:
        if key in _MODULE_SKIPPED:
            continue
        value = stored[key]
        if value == defaults.get(key):
            value = ""
        elif isinstance(value, bool):
            value = "yes" if value else "no"
        items.append(Item(key, _MODULE_OTHER_NAMES.get(key, key), value_text(value)))
    return items


# --------------------------------------------------------- result associations
def association_items(rule: ResultAssociationRule) -> list[Item]:
    return [
        Item("name", "Name", rule.name),
        Item("keys", "Match (source column = target column)",
             names(f"[{source}] = [{target}]" for source, target in rule.keys)),
        Item("source", "Source rows", _filter_item_text(_stored_filter(rule.source_filter)) or "all"),
        Item("target", "Target rows", _filter_item_text(_stored_filter(rule.target_filter)) or "all"),
        Item("fields", "Copied columns (source → new column)",
             names(f"[{source}] → [{output}]" for source, output in rule.fields)),
        Item("discriminator", "Several sources told apart by",
             names(f"[{column}]" for column in rule.discriminator)),
        Item("suffix", "Suffix of their column names", rule.output_suffix or ""),
        Item("trim", "Ignore spaces around the matched values", "yes" if rule.trim else "no"),
        Item("case", "Ignore letter case of the matched values", "yes" if rule.ignore_case else "no"),
    ]


def association_change_lines(
    before: Sequence[ResultAssociationRule], after: Sequence[ResultAssociationRule]
) -> tuple[list[str], list[str]]:
    """(what happened to which rule, how): empty when the rules are the same."""

    old = {rule.rule_id: rule for rule in before}
    new = {rule.rule_id: rule for rule in after}
    summary: list[str] = []
    lines: list[str] = []
    for rule_id in dict.fromkeys((*new, *old)):
        if rule_id not in old:
            word, body = "Added", item_lines(association_items(new[rule_id]))
        elif rule_id not in new:
            word, body = "Deleted", item_lines(association_items(old[rule_id]))
        else:
            word = "Changed"
            _names, body = change_lines(
                association_items(old[rule_id]), association_items(new[rule_id])
            )
            if old[rule_id].enabled != new[rule_id].enabled:
                word = "Turned on" if new[rule_id].enabled else "Turned off"
            elif not body:
                continue
        rule = new.get(rule_id) or old[rule_id]
        if word in ("Added", "Deleted") and not rule.enabled:
            body.append("Applied: no")
        summary.append(f"{word} {rule.name}")
        lines.extend([f"{word} rule “{rule.name}”", *body])
    return summary, lines


def result_column_lines(column: ResultColumn) -> list[str]:
    """How a column of the results table is made: formula or code, and its rows."""

    lines = (
        [f"Formula: {column.source}", *function_lines(column.source)]
        if column.kind == FORMULA
        else ["Python code:", *indent(column.source.strip("\n"))]
    )
    if filter_text(column.filter):
        lines.append(f"Only rows that meet: {filter_text(column.filter)}")
        lines.extend(function_lines(*filter_formulas(column.filter)))
    return lines


# ---------------------------------------------------------------------- files
def file_text(path: str | Path) -> str:
    """Size and time of a file, to tell later whether it is still the same one."""

    try:
        status = Path(path).stat()
    except OSError:
        return ""
    modified = datetime.fromtimestamp(status.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    return f"{status.st_size:,} bytes, modified {modified}"


__all__ = [
    "ADDED",
    "Item",
    "REMOVED",
    "association_change_lines",
    "change_lines",
    "file_text",
    "filter_formulas",
    "filter_text",
    "function_lines",
    "indent",
    "item_lines",
    "module_items",
    "names",
    "result_column_lines",
    "sort_text",
    "value_change_lines",
    "value_text",
]
