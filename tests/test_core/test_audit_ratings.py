"""Ratings: what is refused, counted, and said in time (audit of 2026-12-26)."""

from __future__ import annotations

import json

import pandas as pd
import pytest

import core.rating_identity as rating_identity
from core.module_progress import module_progress
from core.qc_workflow_service import (
    PATH_TOO_LONG_REASON,
    QcReadOnlyError,
    QcSessionError,
    QcWorkflowService,
)
from models.qcmodule import QCModule
from models.rating import Rating
from tests.test_core.test_qc_workflow_service import _FakeExecutor, _module, _subjects


def _workflow(tmp_path, module=None):
    return QcWorkflowService(
        module or _module(),
        _subjects(),
        rating_dir=tmp_path / "RatingFiles" / "AnatQC" / "rater1",
        code_executor=_FakeExecutor(),
    )


def test_an_item_nobody_rated_is_not_saved(tmp_path):
    workflow = _workflow(tmp_path)
    with pytest.raises(QcSessionError, match="还没有评分"):
        workflow.save()
    assert not list(tmp_path.rglob("*.json"))

    workflow.set_notes("look again")
    path = workflow.save()
    # A rating that exists may be cleared.
    workflow.set_notes("")
    assert workflow.save() == path


def test_a_module_of_tags_only_is_saved_with_none_ticked(tmp_path):
    module = _module()
    module["scores"] = {}
    assert _workflow(tmp_path, module).save().is_file()


def test_edits_taken_back_are_no_unsaved_changes(tmp_path):
    workflow = _workflow(tmp_path)
    workflow.set_score("1", "Good")
    workflow.set_tag("1", True)
    assert workflow.dirty
    workflow.set_score("1", None)
    workflow.set_tag("1", False)
    assert not workflow.dirty
    workflow.set_score("1", "Good")
    workflow.save()
    workflow.set_notes("x")
    workflow.set_notes("")
    assert not workflow.dirty


def test_empty_files_of_older_versions_are_not_counted_as_rated(tmp_path):
    module = QCModule.from_legacy_dict(_module())
    empty = Rating("AnatQC", "rater1", "SUB001", {"1": None}, {"1": False}, notes="")
    rated = Rating("AnatQC", "rater1", "SUB002", {"1": "Good"}, {"1": False})
    (progress,) = module_progress([module], _subjects(), [empty, rated])
    assert (progress.entries, progress.rated) == (3, 1)


def test_a_path_too_long_to_save_is_said_when_the_item_opens(tmp_path, monkeypatch):
    limit = len(str(tmp_path / "RatingFiles" / "AnatQC" / "rater1")) + 5
    monkeypatch.setattr(rating_identity, "PORTABLE_PATH_MAX_UTF16_UNITS", limit)
    workflow = _workflow(tmp_path)
    assert PATH_TOO_LONG_REASON in workflow.read_only_reasons
    with pytest.raises(QcReadOnlyError):
        workflow.set_score("1", "Good")


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"tags": []}, "tags"), ({"notes": ["a"]}, "notes"), ({"time": 5}, "time"),
        ({"name": None}, "name"),
    ],
)
def test_a_damaged_rating_file_names_the_field(change, reason):
    data = {"name": "AnatQC", "rater": "r", "easyqcid": "S", "scores": {}, "tags": {}}
    data.update(change)
    if change.get("name", "") is None:
        del data["name"]
    with pytest.raises(ValueError, match=reason):
        Rating.from_legacy_dict(json.loads(json.dumps(data)))


def test_blank_texts_are_no_stratum():
    from core.assignment import assign_rater_column

    with pytest.raises(ValueError, match="空值"):
        assign_rater_column(pd.DataFrame({"site": [" ", "x"]}), ["a", "b"], strata="site")
