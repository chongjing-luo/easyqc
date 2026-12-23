"""The project overview counts what each module's rater has rated of its list."""

from __future__ import annotations

import pandas as pd

from core.app_services import build_app_services
from core.module_progress import ModuleProgress, module_progress
from models.qcmodule import QCModule
from models.rating import Rating
from models.table_view_state import (
    FilterCondition,
    FilterExpression,
    FilterGroup,
    filter_expression_to_json_object,
)


def _module(name: str, rater: str | None, qc_filter=None) -> QCModule:
    module = QCModule(
        name=name, label=name.upper(), scores={}, tags={}
    )
    module.rater = rater
    if qc_filter is not None:
        module.qc_filter = filter_expression_to_json_object(qc_filter)
    return module


def _rating(module: str, rater: str, easyqcid: str) -> Rating:
    return Rating(
        module_name=module, rater=rater, easyqcid=easyqcid, scores={"1": "1"}, tags={}
    )


TABLE = pd.DataFrame(
    {"easyqcid": ["a", "b", "c", "d"], "mod": ["anat", "anat", "func", "func"]}
)


def _only(column: str, value: str) -> FilterExpression:
    return FilterExpression(
        groups=(
            FilterGroup(
                group_id="g",
                join="all",
                conditions=(
                    FilterCondition(column=column, operator="==", value=value, condition_id="c"),
                ),
            ),
        )
    )


def test_a_module_counts_its_own_rater_within_its_own_list():
    ratings = [
        _rating("anat", "r1", "a"),
        _rating("anat", "r1", "c"),  # rated before the filter left it out
        _rating("anat", "r2", "b"),  # someone else's
        _rating("rest", "r1", "d"),
    ]

    anat, rest, open_module = module_progress(
        (_module("anat", "r1", _only("mod", "anat")), _module("rest", "r1"), _module("look", None)),
        TABLE,
        ratings,
    )

    assert anat == ModuleProgress("anat", "ANAT", "r1", entries=2, rated=1)
    assert rest == ModuleProgress("rest", "REST", "r1", entries=4, rated=1)
    assert open_module == ModuleProgress("look", "LOOK", "", entries=4, rated=0)


def test_without_a_rater_everyones_ratings_count_once_per_entry():
    ratings = [_rating("m", "r1", "a"), _rating("m", "r2", "a"), _rating("m", "r2", "b")]

    (progress,) = module_progress((_module("m", None),), TABLE, ratings)

    assert (progress.entries, progress.rated) == (4, 2)


def test_a_filter_on_a_missing_column_gives_no_number_and_stops_nothing():
    broken, whole = module_progress(
        (_module("broken", "r1", _only("gone", "x")), _module("whole", "r1")), TABLE, ()
    )

    assert broken.entries is None
    assert whole.entries == 4


def test_the_opened_project_carries_the_progress_of_its_modules(tmp_path):
    services = build_app_services(tmp_path / "projects.json")
    config = services.configuration_service
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(TABLE)
    config.add_module("Anat", "Structural")

    context = services.project_context_service.snapshot()

    assert context.module_progress[-1] == ModuleProgress(
        "Anat", "Structural", "", entries=4, rated=0
    )
