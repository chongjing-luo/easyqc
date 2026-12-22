"""Master-list changes write automatic work-journal entries."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import pytest

from core.configuration_service import ConfigurationError, ConfigurationService
from core.event_bus import EventType
from core.journal_service import JournalService
from core.project_service import ProjectService
from core.table_service import TableService
from models.derived_formula import DerivedColumnFormula


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 18, 9, 0, 0)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def setup(tmp_path):
    projects = ProjectService(tmp_path / "projects.json")
    journal = JournalService(author="lcj", clock=_Clock())
    service = ConfigurationService(projects, TableService(), journal=journal)
    service.create_project("SAMPLE", tmp_path)
    return service, journal, projects


def _entries(service, journal):
    """The entries after the one about creating the project."""

    created, *entries = journal.load(service.current_project)
    assert (created.tag, created.title) == ("project.create", "SAMPLE")
    return tuple(entries)


def test_first_import_creates_then_merges_and_replaces(setup):
    service, journal, _projects = setup
    first = pd.DataFrame({"easyqcid": ["S1", "S2"], "site": ["A", "B"]})
    service.import_subjects(
        first,
        mode="append",
        conflict_policy="deduplicate",
        notify=False,
        journal_source="batch1.csv",
        journal_source_detail="/data/batch1.csv",
        journal_steps=("Add column site = \"A\"",),
    )
    second = pd.DataFrame({"easyqcid": ["S2", "S3"], "age": [30, 40]})
    service.import_subjects(
        second,
        mode="merge_columns",
        conflict_policy="preserve",
        notify=False,
        journal_source="batch2.csv",
    )
    service.import_subjects(first, mode="replace", conflict_policy=None, notify=False)

    created, merged, replaced = _entries(service, journal)
    assert (created.tag, created.title, created.author, created.auto) == (
        "table.create",
        "batch1.csv",
        "lcj",
        True,
    )
    assert created.text.splitlines() == [
        "Source: /data/batch1.csv",
        "Changes made to the draft before writing:",
        "1. Add column site = \"A\"",
        "Mode: append rows; conflicts: skip duplicates",
        "Rows: 0 → 2 (imported 2, new 2, matched 0)",
        "New columns: site",
    ]
    assert merged.tag == "table.merge"
    assert "Rows: 2 → 3 (imported 2, new 1, matched 1)" in merged.text
    assert "New columns: age" in merged.text
    assert replaced.tag == "table.replace"
    assert replaced.title == "easyqc_all"
    assert replaced.text.splitlines() == [
        "Mode: replace the current list",
        "Rows: 3 → 2 (imported 2, new 0, matched 2)",
        "Entries no longer in the list (1): S3",
        "Columns no longer in the list: age",
    ]


def test_column_and_row_operations_are_recorded(setup):
    service, journal, _projects = setup
    service.replace_subjects(
        pd.DataFrame({"easyqcid": ["S1", "S2", "S3"], "age": [10, 20, 30], "tmp": [1, 2, 3]}),
        notify=False,
    )
    service.derive_subject_column(
        DerivedColumnFormula("adult", 'IF([age] >= 18, "yes", "no")'),
        notify=False,
    )
    service.add_rater_assignment_column("rater", ["ra", "rb"], per_item=1, seed=3, notify=False)
    service.rename_subject_column("tmp", "temp", notify=False)
    service.delete_subject_columns(("temp",), notify=False)
    service.delete_subject_rows(("S1", "S3"), notify=False)

    entries = _entries(service, journal)
    assert [(entry.tag, entry.title) for entry in entries] == [
        ("column.add", "adult"),
        ("column.add", "rater"),
        ("column.rename", "tmp → temp"),
        ("column.delete", "temp"),
        ("row.delete", "2 rows"),
    ]
    assert entries[0].text == 'Formula: IF([age] >= 18, "yes", "no")'
    assert entries[1].text == "Rater assignment: ra, rb, 1 per row\nRandom seed: 3"
    assert entries[3].text == "Deleted 1 column: temp"
    assert entries[4].text == "easyqcid: S1, S3"
    assert all(entry.auto for entry in entries)


def test_failed_operations_write_no_entry(setup):
    service, journal, _projects = setup
    service.replace_subjects(pd.DataFrame({"easyqcid": ["S1"], "age": [1]}), notify=False)
    with pytest.raises(ConfigurationError):
        service.delete_subject_columns(("missing",), notify=False)
    with pytest.raises(ConfigurationError):
        service.rename_subject_column("age", "", notify=False)
    with pytest.raises(ConfigurationError):
        service.derive_subject_column(DerivedColumnFormula("age", "[age] + 1"), notify=False)
    assert _entries(service, journal) == ()


def test_journal_failure_never_breaks_the_table_write(setup):
    service, journal, _projects = setup
    service.replace_subjects(pd.DataFrame({"easyqcid": ["S1"], "age": [1]}), notify=False)
    path = JournalService.path(service.current_project)
    path.write_text("{broken", encoding="utf-8")

    service.rename_subject_column("age", "years", notify=False)

    assert list(service.subjects().columns) == ["easyqcid", "years"]
    assert "已损坏" in journal.last_auto_error
    assert path.read_text(encoding="utf-8") == "{broken"


def test_subjects_event_is_published_after_the_entry_exists(setup):
    service, journal, projects = setup
    service.replace_subjects(pd.DataFrame({"easyqcid": ["S1", "S2"]}), notify=False)
    seen: list[int] = []
    projects.event_bus.subscribe(
        EventType.SUBJECTS_CHANGED,
        lambda _event: seen.append(len(journal.load(service.current_project))),
    )

    service.delete_subject_rows(("S1",))

    assert seen == [2]  # creating the project, deleting the row


def test_services_without_a_journal_write_no_file(tmp_path):
    projects = ProjectService(tmp_path / "projects.json")
    service = ConfigurationService(projects, TableService())
    service.create_project("SAMPLE", tmp_path)
    service.import_subjects(
        pd.DataFrame({"easyqcid": ["S1"]}),
        mode="replace",
        conflict_policy=None,
        notify=False,
    )
    assert not JournalService.path(service.current_project).exists()


def test_python_write_back_saves_columns_and_journals_code(setup):
    from core.python_table_session import PythonTableRules, run_python_script

    service, journal, _projects = setup
    service.import_subjects(
        pd.DataFrame({"easyqcid": ["ABC1", "XY2"], "age": [30, 40]}),
        mode="append",
        conflict_policy="deduplicate",
        notify=False,
    )
    frame, revision = service.python_session_source()
    code = "df['site'] = df['easyqcid'].str[:2]\ndf['age'] = df['age'] + 1"
    result = run_python_script(frame, code, rules=PythonTableRules.master())
    assert result.applicable
    candidate, changes = result.frame, result.changes
    saved, new_revision = service.apply_python_changes(
        candidate,
        code=code,
        added=changes.added,
        modified=changes.modified_names,
        expected_revision=revision,
        notify=False,
    )
    assert new_revision != revision
    assert service.subjects()["site"].tolist() == ["AB", "XY"]
    assert service.subjects()["age"].tolist() == [31, 41]
    assert saved["site"].tolist() == ["AB", "XY"]
    entry = _entries(service, journal)[-1]
    assert entry.tag == "python.run" and entry.auto
    assert entry.title == "Python: site, age"
    assert "New columns: site" in entry.text and "Changed columns: age" in entry.text
    assert entry.text.endswith(code)

    # A stale revision is refused with a hint; nothing is written.
    with pytest.raises(ConfigurationError, match="重新运行"):
        service.apply_python_changes(
            candidate.assign(age=[1, 2]),
            code="x",
            added=(),
            modified=("age",),
            expected_revision=revision,
            notify=False,
        )
    assert service.subjects()["age"].tolist() == [31, 41]
    with pytest.raises(ConfigurationError, match="没有需要写入"):
        service.apply_python_changes(candidate, code="", added=(), modified=(), expected_revision=new_revision)
