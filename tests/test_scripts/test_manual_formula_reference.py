"""The function reference in the user manual (section 13.4) matches the code."""

from __future__ import annotations

import re

import pytest

from scripts import generate_manual_formula_reference as generator


@pytest.mark.parametrize("language", generator.MANUALS)
def test_manual_function_reference_is_up_to_date(language):
    text = generator.MANUALS[language].read_text(encoding="utf-8")
    assert generator.updated_manual(text, language) == text, (
        "13-formula.md section 13.4 is stale; run "
        "scripts/generate_manual_formula_reference.py"
    )


@pytest.mark.parametrize("language", generator.MANUALS)
def test_manual_lists_every_builtin_function_once(language):
    text = generator.MANUALS[language].read_text(encoding="utf-8")
    start = text.index(generator.BEGIN)
    block = text[start : text.index(generator.END, start)]
    listed = re.findall(r"^\*\*`([A-Z]+)\(", block, flags=re.MULTILINE)
    expected = sorted(spec.name for spec in generator.builtin_specs())
    assert sorted(listed) == expected
    assert re.search(rf"\b{len(expected)}\b", block)
