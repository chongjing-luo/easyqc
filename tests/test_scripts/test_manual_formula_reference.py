"""The function reference in the user manual (section 13.4) matches the code."""

from __future__ import annotations

import re

from scripts import generate_manual_formula_reference as generator


def test_manual_function_reference_is_up_to_date():
    text = generator.MANUAL.read_text(encoding="utf-8")
    assert generator.updated_manual(text) == text, (
        "docs/manual/13-formula.md section 13.4 is stale; run "
        "scripts/generate_manual_formula_reference.py"
    )


def test_manual_lists_every_builtin_function_once():
    text = generator.MANUAL.read_text(encoding="utf-8")
    start = text.index(generator.BEGIN)
    block = text[start : text.index(generator.END, start)]
    listed = re.findall(r"^\*\*`([A-Z]+)\(", block, flags=re.MULTILINE)
    expected = sorted(spec.name for spec in generator.builtin_specs())
    assert sorted(listed) == expected
    assert f"共 {len(expected)} 个内置函数" in block
