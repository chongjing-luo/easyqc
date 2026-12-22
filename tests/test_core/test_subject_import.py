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
    assert entry.text.splitlines()[1:] == [
        "Matched by subject_id (ignoring surrounding spaces; ignoring case)",
        "Rows: 3 → 3 (imported 2, new 0, matched 2)",
        "Unmatched rows not written: 1",
        "Columns written: fd",
        "Existing values changed, by column: fd (1)",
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


# Matching by list columns, like R's left_join(list, draft, by = c(...)).

SCANS = pd.DataFrame(
    {
        "easyqcid": ["s1_a", "s1_b", "s2_a", "s3_a", "s4_a"],
        "subject": ["S1", "s1 ", "S2", "S3", None],
        "session": [1, 2, 1, 1, 1],
    }
)


def _ids() -> list[str]:
    return SCANS["easyqcid"].tolist()


def test_match_by_one_list_column_fills_every_row_of_a_key() -> None:
    draft = pd.DataFrame({"sub": ["s1", "S2", "S9", " ", "s3"], "age": [20, 30, 40, 50, 60]})
    options = ImportMatchOptions(join=(("subject", "sub"),))
    assert options.joins_columns and options.unmatched == "ignore"
    match = match_import(draft, _ids(), options, list_table=SCANS)
    assert match.by_columns
    # Case and surrounding spaces are ignored on both sides by default.
    assert (match.matched, match.new, match.duplicate, match.blank) == ((0, 1, 4), (2,), (), (3,))
    assert match.targets[0] == ("s1_a", "s1_b")
    assert match.list_rows == 4
    assert match.skipped == (2, 3)
    # A blank list key never matches; its row only gets blanks.
    assert match.only_in_list == ("s4_a",)

    frame, _match = prepare_import(draft, _ids(), options, mode="merge_columns", list_table=SCANS)
    assert frame.to_dict("list") == {
        "easyqcid": ["s1_a", "s1_b", "s2_a", "s3_a"],
        "age": [20, 20, 30, 60],
    }

    strict = ImportMatchOptions(join=(("subject", "sub"),), ignore_case=False, trim=False)
    exact = match_import(draft, _ids(), strict, list_table=SCANS)
    assert exact.targets[0] == () and exact.targets[1] == ("s2_a",)


def test_match_by_two_columns_needs_every_pair_equal() -> None:
    draft = pd.DataFrame(
        {"sub": ["S1", "S1", "S2"], "ses": ["2", 1.0, 2], "fd": [0.2, 0.1, 0.3]}
    )
    options = ImportMatchOptions(join=(("subject", "sub"), ("session", "ses")))
    frame, match = prepare_import(draft, _ids(), options, mode="merge_columns", list_table=SCANS)
    # "2" matches 2 and 1.0 matches 1; S2 has no session 2.
    assert frame.to_dict("list") == {"easyqcid": ["s1_a", "s1_b"], "fd": [0.1, 0.2]}
    assert match.identities == ("S1 + 2", "S1 + 1", "S2 + 2")
    assert match.new == (2,)
    # The key columns are not written unless chosen.
    chosen = ImportMatchOptions(join=options.join, columns=("ses", "fd"))
    frame, _match = prepare_import(draft, _ids(), chosen, mode="merge_columns", list_table=SCANS)
    assert list(frame.columns) == ["easyqcid", "ses", "fd"]


def test_repeated_keys_block_only_when_they_match_the_list() -> None:
    options = ImportMatchOptions(join=(("subject", "sub"),))
    draft = pd.DataFrame({"sub": ["S2", "s2", "S9", "S9"], "age": [30, 31, 1, 2]})
    match = match_import(draft, _ids(), options, list_table=SCANS)
    assert (match.duplicate, match.new) == ((0, 1), (2, 3))
    with pytest.raises(SubjectImportError, match=r"2 行的匹配值重复.*S2"):
        prepare_import(draft, _ids(), options, mode="merge_columns", list_table=SCANS)
    # Repeats that match nothing are simply skipped.
    frame, _match = prepare_import(
        draft.iloc[1:], _ids(), options, mode="merge_columns", list_table=SCANS
    )
    assert frame.to_dict("list") == {"easyqcid": ["s2_a"], "age": [31]}


def test_column_match_options_are_checked() -> None:
    single = ImportMatchOptions(join=(("easyqcid", "id"),))
    # One easyqcid pair is the usual identity match (new rows may be added).
    assert (single.join, single.key_column, single.joins_columns) == ((), "id", False)
    with pytest.raises(SubjectImportError, match="匹配列重复：subject"):
        ImportMatchOptions(join=(("subject", "a"), ("subject", "b")))
    with pytest.raises(SubjectImportError, match="匹配列重复：a"):
        ImportMatchOptions(join=(("subject", "a"), ("session", "a")))
    with pytest.raises(SubjectImportError, match="匹配列不能为空"):
        ImportMatchOptions(join=(("subject", ""),))
    options = ImportMatchOptions(join=(("subject", "sub"),))
    draft = pd.DataFrame({"sub": ["S1"], "age": [20]})
    with pytest.raises(SubjectImportError, match="只能用于「合并列」"):
        prepare_import(draft, _ids(), options, mode="append", list_table=SCANS)
    with pytest.raises(SubjectImportError, match="质控总名单中没有匹配列 site"):
        match_import(
            draft, _ids(), ImportMatchOptions(join=(("site", "sub"),)), list_table=SCANS
        )
    with pytest.raises(SubjectImportError, match="导入表中没有匹配列 ses"):
        match_import(
            draft,
            _ids(),
            ImportMatchOptions(join=(("subject", "sub"), ("session", "ses"))),
            list_table=SCANS,
        )


@pytest.fixture
def scan_service(tmp_path):
    journal = JournalService(author="rater")
    configuration = ConfigurationService(
        ProjectService(tmp_path / "projects.json"), TableService(), journal=journal
    )
    configuration.create_project("SAMPLE", tmp_path)
    configuration.import_subjects(
        SCANS.assign(age=[None, 99, None, None, None]),
        mode="replace",
        conflict_policy=None,
        notify=False,
    )
    return configuration, journal


def test_configuration_merges_by_list_columns_like_a_left_join(scan_service) -> None:
    configuration, journal = scan_service
    before = configuration.subjects()
    draft = pd.DataFrame(
        {"sub": ["s1", "S2", "S9", None], "age": [20, 30, 40, 50], "sex": ["F", "M", "F", "M"]}
    )
    options = ImportMatchOptions(join=(("subject", "sub"),))
    summary = configuration.preview_subject_import(
        draft, mode="merge_columns", conflict_policy="preserve", options=options
    )
    assert (summary.matching_identities, summary.new_identities, summary.ignored_rows) == (3, 0, 2)
    assert summary.result_rows == len(before)
    changes = configuration.preview_subject_import_changes(
        draft, mode="merge_columns", conflict_policy="update", options=options
    )
    # Blank-to-value counts as a change too, as when matching by easyqcid.
    assert [(change.column, change.count) for change in changes.columns] == [("age", 3)]

    configuration.import_subjects(
        draft, mode="merge_columns", conflict_policy="preserve", options=options, notify=False
    )
    result = configuration.subjects()
    assert result["easyqcid"].tolist() == before["easyqcid"].tolist()
    assert list(result.columns) == ["easyqcid", "subject", "session", "age", "sex"]
    # "preserve" leaves the existing age column alone; the new column is filled.
    assert result["age"].tolist()[1] == 99 and result["age"].isna().sum() == 4
    assert result["sex"].tolist()[:3] == ["F", "F", "M"]
    assert result["sex"].isna().tolist()[3:] == [True, True]
    assert result["subject"].tolist()[:2] == ["S1", "s1 "]
    entry = journal.load(configuration.current_project)[-1]
    assert (
        "Matched by subject = sub (list column = imported column; unmatched rows not written; "
        "ignoring surrounding spaces; ignoring case)"
    ) in entry.text
    assert "Unmatched rows not written: 2" in entry.text

    repeated = pd.DataFrame({"sub": ["S3", "s3"], "age": [1, 2]})
    with pytest.raises(ConfigurationError, match="匹配值重复"):
        configuration.import_subjects(
            repeated, mode="merge_columns", conflict_policy="update", options=options, notify=False
        )
    pd.testing.assert_frame_equal(configuration.subjects(), result)


def test_leading_zero_code_from_a_file_draft_matches_a_text_list_column(tmp_path) -> None:
    """M-15: ``0055`` read as 55 matched nothing in a list column saved as text."""
    configuration = ConfigurationService(ProjectService(tmp_path / "projects.json"), TableService())
    configuration.create_project("SAMPLE", tmp_path)
    configuration.replace_subjects(
        pd.DataFrame({"easyqcid": ["S1", "S2", "S3"], "code": ["0055", "0066", "007"]}),
        notify=False,
    )
    source = tmp_path / "scans.tsv"
    source.write_text(
        "easyqcid\tcode\tscore\nX1\t0055\t1\nX2\t0066\t2\nX3\t007\t3\n", encoding="utf-8"
    )
    draft = configuration.draft_from_file(source)
    current = configuration.subjects()
    options = ImportMatchOptions(join=(("code", "code"),))

    match = match_import(draft, current["easyqcid"].tolist(), options, list_table=current)

    assert (match.matched, match.new) == ((0, 1, 2), ())
    summary = configuration.import_subjects(
        draft, mode="merge_columns", conflict_policy="update", options=options, notify=False
    )
    assert summary.matching_identities == 3
    assert configuration.subjects()["score"].tolist() == [1, 2, 3]
