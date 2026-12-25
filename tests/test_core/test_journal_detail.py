"""Automatic journal entries say how a change was made, not only that it was:
complete commands, conditions and code; people can comment on them."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta

import pandas as pd
import pytest

import core.journal_service as journal_module
from core.configuration_service import ConfigurationService
from core.custom_functions import compile_custom_function, custom_function_registry
from core.journal_service import (
    JournalConflictError,
    JournalError,
    JournalService,
)
from core.journal_text import filter_text, module_items
from core.project_service import ProjectService
from core.result_column import FORMULA, PYTHON, ResultColumn
from core.result_columns import ResultColumnState
from core.row_scope import SelectedRows
from core.table_service import TableService
from models.derived_formula import DerivedColumnFormula
from models.qcmodule import CommandGroup, QCModule, Score, SoftwareVersion, Tag
from models.table_view_state import (
    FilterCondition,
    FilterExpression,
    FilterGroup,
    SortRule,
)
from utils import __version__


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 22, 9, 0, 0)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def setup(tmp_path):
    journal = JournalService(author="lcj", clock=_Clock())
    service = ConfigurationService(
        ProjectService(tmp_path / "projects.json"), TableService(), journal=journal
    )
    service.create_project("SAMPLE", tmp_path)
    service.replace_subjects(
        pd.DataFrame({"easyqcid": ["S1", "S2", "S3"], "fd": [0.1, 0.6, 0.7], "site": ["A", "B", "B"]}),
        notify=False,
    )
    return service, journal


@pytest.fixture
def my_function():
    source = "def MYFUNC(x):\n    return x * 2\n"
    custom_function_registry.install([compile_custom_function(source)])
    yield source
    custom_function_registry.clear()


def _last(setup):
    service, journal = setup
    return journal.load(service.current_project)[-1]


def _where(*conditions, join="all") -> FilterExpression:
    return FilterExpression("all", (FilterGroup("g", join, conditions),))


def _module(**changes) -> QCModule:
    module = QCModule(
        name="T1",
        label="T1",
        scores={"1": Score("1", "Quality", "1-3", "1,2,3")},
        tags={"1": Tag("1", "Motion")},
        commands={
            "1": CommandGroup("1", "fsleyes {t1} -dr 0 1000", "direct", (SoftwareVersion("FSLeyes", "1.12"),)),
            "2": CommandGroup("2", "cd /data\nfreeview -v {t1}\nexit", "shell"),
        },
    )
    return replace(module, **changes)


# --- Modules -----------------------------------------------------------------


def test_a_module_entry_holds_everything_needed_to_make_it_again(setup):
    setup[0].create_module(_module())
    entry = _last(setup)
    assert (entry.tag, entry.title, entry.version) == ("module.add", "T1", __version__)
    assert entry.text.splitlines() == [
        "Display name: T1",
        "Score 1: Quality (options: 1,2,3)",
        "Tag 1: Motion",
        "Command 1: fsleyes {t1} -dr 0 1000",
        "Command 1 mode: direct",
        "Command 1 software: FSLeyes 1.12",
        "Command 2:",
        "    cd /data",
        "    freeview -v {t1}",
        "    exit",
        "Command 2 mode: shell",
    ]
    setup[0].remove_module("T1")
    deleted = _last(setup)
    assert deleted.tag == "module.delete"
    assert deleted.text == "Deleted module:\n" + entry.text


def test_a_changed_command_shows_old_and_new(setup):
    service, _journal = setup
    service.create_module(_module())
    changed = _module(
        commands={
            "1": CommandGroup(
                "1", "fsleyes {t1} -dr 0 800", "direct", (SoftwareVersion("FSLeyes", "1.13"),)
            ),
            "2": CommandGroup("2", "cd /data\nfreeview -v {t1} -f {pial}\nexit", "shell"),
        },
        scores={"1": Score("1", "Quality", "1-4", "1,2,3,4")},
    )
    service.save_module(changed, original_name="T1")
    entry = _last(setup)
    assert entry.title == "T1: Score 1, Command 1, Command 1 software, Command 2"
    assert entry.text.splitlines() == [
        "Score 1: Quality (options: 1,2,3) → Quality (options: 1,2,3,4)",
        "Command 1: fsleyes {t1} -dr 0 1000 → fsleyes {t1} -dr 0 800",
        "Command 1 software: FSLeyes 1.12 → FSLeyes 1.13",
        "Command 2:",
        "    cd /data",
        "  - freeview -v {t1}",
        "  + freeview -v {t1} -f {pial}",
        "    exit",
    ]


def test_every_setting_of_a_module_is_covered():
    """A setting that no item knows by name must still show up."""

    empty = QCModule(name="m", label="m")
    other = {
        "watch_mode": True, "control": True, "showing": False, "notes": "n",
        "select_filter": "x", "button": {"color": "red"},
    }
    known = {item.key for item in module_items(empty.to_legacy_dict())}
    for key, value in other.items():
        items = {item.key: item.text for item in module_items(replace(empty, **{key: value}).to_legacy_dict())}
        assert key in known and items[key], key


# --- Conditions and custom functions -------------------------------------------


def test_filters_are_described_in_english():
    expression = FilterExpression(
        "any",
        (
            FilterGroup("a", "all", (
                FilterCondition("fd", ">=", 0.5), FilterCondition("site", "in", ["A", "B"]),
                FilterCondition("off", "==", 1, enabled=False),
            )),
            FilterGroup("b", "all", (FilterCondition("age", "between", [6.0, 18.5]),)),
            FilterGroup("c", "any", (
                FilterCondition("note", "isna"), FilterCondition("note", "contains", "x"),
            )),
        ),
    )
    assert filter_text(expression) == (
        '([fd] ≥ 0.5 and [site] is one of ("A", "B")) or [age] between 6 and 18.5'
        ' or ([note] is empty or [note] contains "x")'
    )
    assert filter_text(FilterExpression()) == "" == filter_text(None)


def test_deleted_rows_keep_their_condition(setup):
    service, _journal = setup
    rows = SelectedRows(("S2", "S3"), _where(FilterCondition("fd", ">", 0.5)))
    service.delete_subject_rows(rows, notify=False)
    entry = _last(setup)
    assert (entry.title, entry.text) == ("2 rows", "Condition: [fd] > 0.5\neasyqcid: S2, S3")


def test_custom_functions_used_by_a_formula_are_kept_with_it(setup, my_function):
    service, _journal = setup
    service.derive_subject_column(DerivedColumnFormula("fd2", "MYFUNC([fd])"), notify=False)
    code = ["Custom function MYFUNC (called once per row):", "    def MYFUNC(x):", "        return x * 2"]
    assert _last(setup).text.splitlines() == ["Formula: MYFUNC([fd])", *code]

    name = service.modules()[0].name
    formula = FilterCondition("", "formula", "MYFUNC([fd]) > 1", "c1")
    service.save_module_filter(name, _where(formula), notify=False)
    assert _last(setup).text.splitlines() == [
        "Filter: MYFUNC([fd]) > 1", *code, "Entries in the QC list: 2",
    ]


def test_a_formula_says_when_it_uses_ratings(setup):
    service, _journal = setup
    results = service.subjects().assign(**{"T1.ra.score1": [1, 2, 3]})
    for name, formula, start in (
        ("a", "[fd] + 1", "Formula: "),
        ("b", "[T1.ra.score1] + 1", "Formula (uses rating results): "),
    ):
        service.derive_subject_column_from_results(
            DerivedColumnFormula(name, formula), results, notify=False
        )
        assert _last(setup).text == start + formula


def test_an_export_says_what_the_file_holds(setup, tmp_path):
    service, journal = setup
    journal.record_table_export(
        service.current_project,
        table="QC results (wide table)",
        path=tmp_path / "out.csv",
        rows=2,
        columns=("easyqcid", "z"),
        expression=_where(FilterCondition("site", "==", "B")),
        sort_rules=(SortRule("fd", False),),
        made=(
            ResultColumnState(ResultColumn(("z",), PYTHON, "df['z'] = 1"), ("z",), stale=True),
            ResultColumnState(ResultColumn(("hidden",), FORMULA, "1"), ("hidden",)),
        ),
    )
    entry = _last(setup)
    assert (entry.tag, entry.title) == ("table.export", "out.csv")
    assert entry.text.splitlines() == [
        "Table: QC results (wide table)",
        f"File: {tmp_path / 'out.csv'}",
        "Rows: 2",
        'Filter: [site] = "B"',
        "Sorted by: [fd] descending",
        "Columns (2): easyqcid, z",
        "Added in the results table: z (values of an earlier run)",
        "Python code:",
        "    df['z'] = 1",
    ]


# --- Result associations and projects --------------------------------------------


def test_result_associations_are_recorded(setup):
    service, journal = setup
    rule = {
        "rule_id": "r1", "name": "Copy site", "keys": [["fd", "fd"]],
        "fields": [["site", "linked_site"]], "source_filter": None, "target_filter": None,
        "trim": True, "ignore_case": True, "discriminator": None, "output_suffix": None,
    }
    service.save_result_associations([rule], notify=False)
    added = _last(setup)
    assert (added.tag, added.title) == ("association.change", "Added Copy site")
    assert added.text.splitlines() == [
        "Added rule “Copy site”",
        "Name: Copy site",
        "Match (source column = target column): [fd] = [fd]",
        "Source rows: all",
        "Target rows: all",
        "Copied columns (source → new column): [site] → [linked_site]",
        "Ignore spaces around the matched values: yes",
        "Ignore letter case of the matched values: yes",
    ]
    count = len(journal.load(service.current_project))
    service.save_result_associations([rule], notify=False)
    assert len(journal.load(service.current_project)) == count  # nothing changed

    service.save_result_associations([{**rule, "trim": False}], notify=False)
    changed = _last(setup)
    assert changed.title == "Changed Copy site"
    assert changed.text.splitlines() == [
        "Changed rule “Copy site”", "Ignore spaces around the matched values: yes → no",
    ]
    service.save_result_associations([{**rule, "trim": False, "enabled": False}], notify=False)
    off = _last(setup)
    assert (off.title, off.text) == ("Turned off Copy site", "Turned off rule “Copy site”")
    service.save_result_associations([rule], notify=False)
    on = _last(setup)
    assert on.title == "Turned on Copy site"
    assert on.text.splitlines() == [
        "Turned on rule “Copy site”", "Ignore spaces around the matched values: no → yes",
    ]
    service.save_result_associations([], notify=False)
    deleted = _last(setup)
    assert deleted.title == "Deleted Copy site"
    assert "[site] → [linked_site]" in deleted.text


def test_creating_and_importing_a_project_are_recorded(setup, tmp_path):
    service, journal = setup
    project = service.current_project
    first = journal.load(project)[0]
    assert (first.tag, first.title, first.text) == (
        "project.create", "SAMPLE", f"Folder: {project.path}"
    )
    other = ConfigurationService(
        ProjectService(tmp_path / "elsewhere.json"), TableService(), journal=journal
    )
    imported = other.import_project(project.path)
    assert journal.load(imported)[-1].tag == "project.import"


# --- Long texts ----------------------------------------------------------------


def test_long_code_is_kept_and_an_extreme_one_is_cut_not_lost(setup, monkeypatch):
    service, journal = setup
    code = "\n".join(f"df['c{index}'] = {index}" for index in range(2_000))
    assert len(code) > journal_module.MAX_TEXT_LENGTH
    journal.record_python_run(service.current_project, code, added=("c0",))
    assert _last(setup).text.endswith(code)

    monkeypatch.setattr(journal_module, "MAX_AUTO_TEXT_LENGTH", 1_000)
    journal.record_python_run(service.current_project, code, added=("c0",))
    text = _last(setup).text
    assert len(text) <= 1_000
    assert "(cut here; the full text had " in text.splitlines()[-1]


# --- Comments ------------------------------------------------------------------


def test_comments_are_added_edited_and_deleted_without_touching_the_entry(setup):
    service, journal = setup
    project = service.current_project
    entry = _last(setup)
    commented = journal.add_comment(project, entry, "  重新扫描后调整  ")
    (comment,) = commented.comments
    assert (comment.author, comment.text) == ("lcj", "重新扫描后调整")
    # Someone who still sees the entry without the comment adds another one.
    both = journal.add_comment(project, entry, "second", author="ra")
    assert [item.text for item in both.comments] == ["重新扫描后调整", "second"]
    assert _last(setup) == both
    assert replace(both, comments=()) == entry

    edited = journal.update_comment(project, both, comment, "new text")
    assert [(item.author, item.time, item.text) for item in edited.comments] == [
        ("lcj", comment.time, "new text"), ("ra", both.comments[1].time, "second"),
    ]
    with pytest.raises(JournalConflictError, match="已被他人修改或删除"):
        journal.update_comment(project, edited, comment, "again")
    assert _last(setup).matches("SECOND") and _last(setup).matches("ra")

    markdown = journal.export_markdown([edited], project_name="P")
    assert f"Comment · {comment.time} · lcj\n\nnew text" in markdown
    exported = json.loads(journal.export_json([edited]))["entries"][0]
    assert exported["easyqc"] == __version__
    assert [item["text"] for item in exported["comments"]] == ["new text", "second"]

    left = journal.delete_comment(project, edited, edited.comments[0])
    left = journal.delete_comment(project, left, left.comments[0])
    assert left == entry
    raw = json.loads(JournalService.path(project).read_text(encoding="utf-8"))
    assert "comments" not in raw["entries"][-1]


def test_only_automatic_entries_take_comments(setup):
    service, journal = setup
    project = service.current_project
    note = journal.add(project, tag="note", title="x")
    with pytest.raises(JournalError, match="只有自动记录"):
        journal.add_comment(project, note, "text")
    with pytest.raises(JournalError, match="请填写批注"):
        journal.add_comment(project, journal.load(project)[0], "  \n ")


def test_entries_written_before_this_version_still_open(setup):
    """Old entries (Chinese text, no version, no comments) stay as they are."""

    service, journal = setup
    project = service.current_project
    old = {
        "id": "aaaaaaaa", "time": "2026-11-18 10:00:00", "author": "a", "tag": "module.change",
        "title": "T1", "text": "修改了：查看器命令", "auto": True, "module": "T1",
    }
    JournalService.path(project).write_text(
        json.dumps({"version": 1, "entries": [old]}, ensure_ascii=False), encoding="utf-8"
    )
    (entry,) = journal.load(project)
    assert entry.to_json() == old
    journal.add_comment(project, entry, "ok")
    assert journal.load(project)[0].text == old["text"]
