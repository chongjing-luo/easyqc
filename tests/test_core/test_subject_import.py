"""Matching an import draft with the QC list: key column, rules, columns, changes."""

from __future__ import annotations

import pandas as pd
import pytest

from core.configuration_service import ConfigurationError, ConfigurationService
from core.journal_service import JournalService
from core.project_service import ProjectService
from core.subject_import import (
    ImportMatchOptions,
    SubjectImportError,
    import_changes,
    key_text,
    match_import,
    prepare_import,
)
from core.table_service import TableService


CURRENT = ["SUB001", "SUB002", "SUB003"]


def _draft() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "subject_id": [" sub001", "SUB002 ", "sub005", "sub006", "SUB006", None],
            "easyqcid": ["x1", "x2", "x3", "x4", "x5", "x6"],
            "fd": [0.15, 0.2, 0.5, 0.6, 0.61, 0.7],
            "age": [20, 21, 22, 23, 24, 25],
        }
    )


def test_key_text() -> None:
    assert key_text(" a ", trim=True) == "a"
    assert key_text(" a ", trim=False) == " a "
    assert key_text(1001.0, trim=True) == "1001"
    assert key_text(1.5, trim=True) == "1.5"
    assert key_text(None, trim=True) == ""
    assert key_text(float("nan"), trim=True) == ""
    assert key_text(pd.NA, trim=True) == ""


def test_match_categories_follow_the_rules() -> None:
    match = match_import(_draft(), CURRENT, ImportMatchOptions(key_column="subject_id"))
    assert match.matched == (0, 1)
    assert match.new == (2,)
    assert match.duplicate == (3, 4)
    assert match.blank == (5,)
    assert match.only_in_list == ("SUB003",)
    # Matched rows take the list's spelling.
    assert match.identities[:3] == ("SUB001", "SUB002", "sub005")

    strict = match_import(
        _draft(), CURRENT, ImportMatchOptions(key_column="subject_id", ignore_case=False)
    )
    assert strict.matched == (1,)
    assert strict.new == (0, 2, 3, 4)
    assert strict.duplicate == ()
    untrimmed = match_import(
        _draft(), CURRENT, ImportMatchOptions(key_column="subject_id", trim=False)
    )
    assert untrimmed.matched == ()
    with pytest.raises(SubjectImportError, match="没有匹配列 nope"):
        match_import(_draft(), CURRENT, ImportMatchOptions(key_column="nope"))
    with pytest.raises(KeyError):
        match.positions("only_in_list")


def test_prepare_import_builds_the_written_table() -> None:
    options = ImportMatchOptions(key_column="subject_id")
    frame, _match = prepare_import(_draft(), CURRENT, options, mode="append")
    # The draft's own easyqcid column and the key column are not data columns.
    assert frame.columns.tolist() == ["easyqcid", "fd", "age"]
    assert frame["easyqcid"].tolist()[:5] == ["SUB001", "SUB002", "sub005", "sub006", "SUB006"]
    assert frame["easyqcid"].iloc[5] is None

    chosen = ImportMatchOptions(
        key_column="subject_id", columns=("fd", "subject_id"), unmatched="ignore"
    )
    frame, _match = prepare_import(_draft(), CURRENT, chosen, mode="merge_columns")
    # Only sub005 (no list entry) is skipped; duplicate and blank keys stay so
    # that validation reports them exactly as with "add".
    assert frame.to_dict("list") == {
        "easyqcid": ["SUB001", "SUB002", "sub006", "SUB006", None],
        "subject_id": [" sub001", "SUB002 ", "sub006", "SUB006", None],
        "fd": [0.15, 0.2, 0.6, 0.61, 0.7],
    }
    # "ignore" only applies when merging columns.
    frame, _match = prepare_import(_draft(), CURRENT, chosen, mode="append")
    assert len(frame) == 6
    with pytest.raises(SubjectImportError, match="nope"):
        prepare_import(
            _draft(), CURRENT, ImportMatchOptions(key_column="subject_id", columns=("nope",)), mode="append"
        )
    with pytest.raises(SubjectImportError):
        ImportMatchOptions(unmatched="sometimes")


def test_import_changes_compare_values_not_types() -> None:
    current = pd.DataFrame(
        {"easyqcid": ["A", "B", "C"], "n": [1, 2, None], "t": ["x", "y", "z"]}
    )
    candidate = pd.DataFrame(
        {
            "easyqcid": ["A", "B", "C", "D"],
            "n": [1.0, 3, None, 4],
            "t": ["x", None, "z2", "w"],
            "extra": [1, 2, 3, 4],
        }
    )
    changes = import_changes(current, candidate)
    assert [(change.column, change.count) for change in changes.columns] == [("n", 1), ("t", 2)]
    assert changes.total == 3
    assert changes.columns[1].examples[0] == ("B", "y", None)
    assert changes.table["easyqcid"].tolist() == ["B", "B", "C"]
    assert import_changes(current.iloc[0:0], candidate).total == 0


@pytest.fixture
def service(tmp_path):
    journal = JournalService(author="lcj")
    configuration = ConfigurationService(
        ProjectService(tmp_path / "projects.json"), TableService(), journal=journal
    )
    configuration.create_project("SAMPLE", tmp_path)
    configuration.import_subjects(
        pd.DataFrame({"easyqcid": CURRENT, "fd": [0.1, 0.2, 0.3], "site": ["A", "B", "C"]}),
        mode="replace",
        conflict_policy=None,
        notify=False,
    )
    return configuration, journal


def test_configuration_imports_with_match_options(service) -> None:
    configuration, journal = service
    draft = _draft().iloc[:3]
    options = ImportMatchOptions(key_column="subject_id", unmatched="ignore", columns=("fd",))
    changes = configuration.preview_subject_import_changes(
        draft, mode="merge_columns", conflict_policy="update", options=options
    )
    assert [(change.column, change.count) for change in changes.columns] == [("fd", 1)]
    summary = configuration.import_subjects(
        draft, mode="merge_columns", conflict_policy="update", options=options, notify=False
    )
    assert (summary.ignored_rows, summary.written_columns) == (1, ("fd",))
    assert configuration.subjects().to_dict("list") == {
        "easyqcid": CURRENT,
        "fd": [0.15, 0.2, 0.3],
        "site": ["A", "B", "C"],
    }
    entry = journal.load(configuration.current_project)[-1]
    assert entry.text.splitlines()[2:] == [
        "匹配：按 subject_id（忽略首尾空格、忽略大小写）",
        "没匹配上的 1 行未写入",
        "写入的列：fd",
        "更新了已有值：fd 1 处",
    ]

    # Adding unmatched rows (the default) and a case-only spelling.
    configuration.import_subjects(
        pd.DataFrame({"id": ["sub003", "SUB009"], "site": ["C2", "Z"]}),
        mode="merge_columns",
        conflict_policy="update",
        options=ImportMatchOptions(key_column="id"),
        notify=False,
    )
    result = configuration.subjects()
    assert result["easyqcid"].tolist() == [*CURRENT, "SUB009"]
    assert result["site"].tolist() == ["A", "B", "C2", "Z"]

    with pytest.raises(ConfigurationError, match="没有匹配列"):
        configuration.import_subjects(
            draft,
            mode="append",
            conflict_policy="deduplicate",
            options=ImportMatchOptions(key_column="missing"),
            notify=False,
        )
    duplicate = _draft().iloc[3:5]
    # Duplicate keys (here differing only in case) are reported by validation.
    with pytest.raises(ConfigurationError, match="冲突"):
        configuration.import_subjects(
            duplicate,
            mode="append",
            conflict_policy="deduplicate",
            options=ImportMatchOptions(key_column="subject_id"),
            notify=False,
        )


def test_ignoring_unmatched_rows_still_reports_duplicate_keys(service) -> None:
    configuration, _journal = service
    before = configuration.subjects()
    draft = pd.DataFrame({"id": ["SUB001", "sub001", "SUB002", "SUB777"], "fd": [0.9, 0.5, 0.7, 1.0]})
    for unmatched in ("add", "ignore"):
        options = ImportMatchOptions(key_column="id", unmatched=unmatched)
        with pytest.raises(ConfigurationError, match="SUB001"):
            configuration.import_subjects(
                draft, mode="merge_columns", conflict_policy="update", options=options, notify=False
            )
    pd.testing.assert_frame_equal(configuration.subjects(), before)

    blank = pd.DataFrame({"id": ["SUB001", None, "SUB777"], "fd": [0.9, 0.5, 1.0]})
    with pytest.raises(ConfigurationError, match="空白"):
        configuration.preview_subject_import(
            blank,
            mode="merge_columns",
            conflict_policy="update",
            options=ImportMatchOptions(key_column="id", unmatched="ignore"),
        )

    clean = pd.DataFrame({"id": ["sub001", "SUB777", "SUB888"], "fd": [0.9, 1.0, 2.0]})
    summary = configuration.preview_subject_import(
        clean,
        mode="merge_columns",
        conflict_policy="update",
        options=ImportMatchOptions(key_column="id", unmatched="ignore"),
    )
    assert (summary.ignored_rows, summary.result_rows) == (2, 3)
