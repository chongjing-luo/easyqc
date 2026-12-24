"""Which columns hold numbers, categories, yes/no or text."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest

from core.column_types import (
    BOOLEAN,
    CATEGORY,
    NUMBER,
    TEXT,
    ColumnType,
    column_types,
    is_number_text,
    score_column_options,
)
from models.qcmodule import QCModule, Score
from models.result_association import ResultAssociationRule


def _module(name: str, *options: str) -> QCModule:
    return QCModule(
        name=name,
        label=name,
        scores={str(i): Score(str(i), f"s{i}", text, text) for i, text in enumerate(options, start=1)},
    )


def test_scores_take_their_type_from_the_module() -> None:
    modules = [_module("recon", "0,1,2", "Poor,Good"), _module("recon.v2", "A,B")]
    columns = ["easyqcid", "recon.r1.score1", "recon.r1.score2", "recon.v2.r1.score1", "recon.r1.notes", "old.r1.score1"]

    options = score_column_options(columns, modules)

    assert options == {
        "recon.r1.score1": ("0", "1", "2"),
        "recon.r1.score2": ("Poor", "Good"),
        "recon.v2.r1.score1": ("A", "B"),
    }


@pytest.mark.parametrize(
    ("discriminator", "column"), [(None, "anat_white"), (("run",), "anat_white_01")]
)
def test_a_score_brought_over_by_an_association_keeps_its_type(discriminator, column) -> None:
    rule = ResultAssociationRule(
        rule_id="a",
        name="anat",
        keys=(("sub", "sub"),),
        fields=(("recon.r1.score1", "anat_white"), ("sub", "anat_sub")),
        discriminator=discriminator,
    )

    options = score_column_options([column, "anat_sub", "other"], [_module("recon", "0,1,2")], [rule])
    # The name means nothing special while the rule is off.
    off = replace(rule, enabled=False)
    assert score_column_options([column], [_module("recon", "0,1,2")], [off]) == {}

    assert options == {column: ("0", "1", "2")}


@pytest.mark.parametrize(
    ("values", "options", "expected"),
    [
        ([1, 2], (), ColumnType(NUMBER)),
        (["3", None], ("0", "3"), ColumnType(NUMBER, ("0", "3"), as_text=True)),
        (["Good", None], ("Poor", "Good"), ColumnType(CATEGORY, ("Poor", "Good"))),
        (["001", "002"], (), ColumnType(TEXT)),
        ([True, False], (), ColumnType(BOOLEAN)),
    ],
)
def test_column_types(values, options, expected) -> None:
    frame = pd.DataFrame({"c": values})

    assert column_types(frame, {"c": options}) == {"c": expected}


def test_numbers_as_written() -> None:
    assert all(map(is_number_text, ("0", "3", "-1", "2.5", " 4 ")))
    assert not any(map(is_number_text, ("", "007", "1e3", "a", "1.", "+1", "1,2")))
