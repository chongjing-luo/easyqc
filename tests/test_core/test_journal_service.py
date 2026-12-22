"""Work journal: lean file format, manual edits, automatic entries, safety."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from core import journal_service as journal_module
from core.journal_service import (
    JournalConflictError,
    JournalEntry,
    JournalError,
    JournalService,
    default_author,
)
from models.project import Project


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 18, 10, 20, 31)

    def __call__(self) -> datetime:
        value = self.now
        self.now += timedelta(seconds=1)
        return value


@pytest.fixture
def project(tmp_path: Path) -> Project:
    root = tmp_path / "easyqc_Demo"
    (root / "RatingFiles").mkdir(parents=True)
    return Project(name="Demo", path=root)


@pytest.fixture
def journal() -> JournalService:
    return JournalService(author="lcj", clock=_Clock())


def _lines(project: Project) -> list[str]:
    return JournalService.path(project).read_text(encoding="utf-8").splitlines()


def test_missing_file_is_an_empty_journal(journal, project):
    assert journal.load(project) == ()
    assert not JournalService.path(project).exists()


def test_manual_entry_is_written_one_per_line_with_only_set_fields(journal, project):
    first = journal.add(project, tag="note", title="  第一条  ", text="内容\r\n第二行")
    second = journal.add(
        project,
        tag="issue",
        title="rest01 头动偏大",
        text="fd_mean 0.8",
        ids=["SUB001", "SUB001", " SUB002 "],
        module="AnatQC",
    )

    lines = _lines(project)
    assert lines[0] == '{"version": 1, "entries": ['
    assert lines[-1] == "]}"
    assert len(lines) == 4
    payload = json.loads(JournalService.path(project).read_text(encoding="utf-8"))
    assert payload["version"] == 1
    assert payload["entries"][0] == {
        "id": first.id,
        "time": "2026-11-18 10:20:31",
        "author": "lcj",
        "tag": "note",
        "title": "第一条",
        "text": "内容\n第二行",
    }
    assert payload["entries"][1]["ids"] == ["SUB001", "SUB002"]
    assert payload["entries"][1]["module"] == "AnatQC"
    assert "auto" not in payload["entries"][1]
    assert "第一条" in lines[1]  # readable UTF-8, not \\u escapes
    assert journal.load(project) == (first, second)
    assert len(first.id) == 8


def test_manual_entries_validate_title_tag_and_size(journal, project):
    with pytest.raises(JournalError, match="标题"):
        journal.add(project, tag="note", title="   ")
    with pytest.raises(JournalError, match="自动记录"):
        journal.add(project, tag="column.add", title="x")
    with pytest.raises(JournalError, match="类型"):
        journal.add(project, tag="Bad Tag", title="x")
    with pytest.raises(JournalError, match="内容"):
        journal.add(project, tag="note", title="x", text="a" * 20_001)
    assert not JournalService.path(project).exists()


def test_edit_and_delete_manual_entries_with_conflict_detection(journal, project):
    entry = journal.add(project, tag="note", title="原标题", text="原内容")
    other = JournalService(author="rf", clock=_Clock())

    updated = journal.update(
        project, entry, tag="issue", title="新标题", text="新内容", author="lcj"
    )
    assert updated.id == entry.id and updated.time == entry.time
    assert journal.load(project) == (updated,)

    with pytest.raises(JournalConflictError, match="修改"):
        other.update(project, entry, tag="note", title="stale", text="")
    with pytest.raises(JournalConflictError, match="修改"):
        other.delete(project, entry)

    journal.delete(project, updated)
    assert journal.load(project) == ()
    with pytest.raises(JournalConflictError, match="删除"):
        journal.delete(project, updated)


def test_unknown_fields_survive_an_edit(journal, project):
    entry = journal.add(project, tag="note", title="t")
    path = JournalService.path(project)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["entries"][0]["future"] = {"kept": True}
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    journal.update(project, entry, tag="note", title="t2", text="")

    saved = json.loads(path.read_text(encoding="utf-8"))["entries"][0]
    assert saved["future"] == {"kept": True}
    assert saved["title"] == "t2"


def test_automatic_entries_are_read_only(journal, project):
    entry = journal.record_column_rename(project, "old", "new")
    assert entry is not None and entry.auto
    assert entry.tag == "column.rename" and entry.title == "old → new"
    with pytest.raises(JournalError, match="不能修改"):
        journal.update(project, entry, tag="note", title="x")
    with pytest.raises(JournalError, match="不能删除"):
        journal.delete(project, entry)
    saved = json.loads(JournalService.path(project).read_text(encoding="utf-8"))
    assert saved["entries"][0]["auto"] is True


def test_damaged_file_is_reported_and_never_overwritten(journal, project):
    path = JournalService.path(project)
    path.write_text('{"version": 1, "entries": [\n{"id":', encoding="utf-8")
    before = path.read_bytes()

    with pytest.raises(JournalError, match="已损坏"):
        journal.load(project)
    with pytest.raises(JournalError, match="已损坏"):
        journal.add(project, tag="note", title="x")
    assert journal.record_column_rename(project, "a", "b") is None
    assert "已损坏" in journal.last_auto_error
    assert path.read_bytes() == before


def test_newer_versions_and_duplicate_ids_are_rejected(journal, project):
    path = JournalService.path(project)
    path.write_text('{"version": 2, "entries": []}', encoding="utf-8")
    with pytest.raises(JournalError, match="更新版本"):
        journal.load(project)
    row = {"id": "aaaaaaaa", "time": "2026-11-18 10:00:00", "author": "a", "tag": "note", "title": "t", "text": ""}
    path.write_text(json.dumps({"version": 1, "entries": [row, row]}), encoding="utf-8")
    with pytest.raises(JournalError, match="重复 id"):
        journal.load(project)


def test_concurrent_writers_do_not_lose_entries(project):
    services = [JournalService(author=f"u{index}") for index in range(4)]
    errors: list[BaseException] = []

    def write(service: JournalService) -> None:
        try:
            for index in range(10):
                service.add(project, tag="note", title=f"{service.author}-{index}")
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(service,)) for service in services]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    entries = JournalService().load(project)
    assert len(entries) == 40
    assert len({entry.id for entry in entries}) == 40


def test_busy_lock_times_out_with_a_clear_message(project, monkeypatch):
    service = JournalService(lock_timeout=0.05)

    def busy(_target, **_options):
        raise journal_module.RatingWriteBusyError("held elsewhere")

    monkeypatch.setattr(journal_module, "rating_write_lock", busy)
    with pytest.raises(journal_module.JournalBusyError, match="其他程序"):
        service.add(project, tag="note", title="x")
    assert service.record_row_delete(project, ("A",)) is None
    assert "其他程序" in service.last_auto_error


def test_import_entry_summarises_mode_counts_columns_and_steps(journal, project):
    entry = journal.record_import(
        project,
        created=False,
        mode="append",
        conflict_policy="deduplicate",
        source="batch2.csv",
        source_detail="/data/batch2.csv",
        before_rows=1164,
        incoming_rows=120,
        after_rows=1284,
        new_rows=120,
        matching_rows=0,
        new_columns=("site", "age"),
        steps=("Add column site", "  Delete 3 rows where [fd] > 1  "),
    )
    assert entry is not None
    assert (entry.tag, entry.title, entry.auto) == ("table.merge", "batch2.csv", True)
    assert entry.text.splitlines() == [
        "Source: /data/batch2.csv",
        "Changes made to the draft before writing:",
        "1. Add column site",
        "2. Delete 3 rows where [fd] > 1",
        "Mode: append rows; conflicts: skip duplicates",
        "Rows: 1,164 → 1,284 (imported 120, new 120, matched 0)",
        "New columns: site, age",
    ]


def test_import_tags_distinguish_create_replace_and_merge(journal, project):
    common = dict(
        conflict_policy=None,
        source="s",
        source_detail="",
        before_rows=0,
        incoming_rows=1,
        after_rows=1,
        new_rows=1,
        matching_rows=0,
    )
    assert journal.record_import(project, created=True, mode="replace", **common).tag == "table.create"
    assert journal.record_import(project, created=False, mode="replace", **common).tag == "table.replace"
    merged = journal.record_import(
        project, created=False, mode="merge_columns", **{**common, "conflict_policy": "update"}
    )
    assert merged.tag == "table.merge"
    assert "merge columns; conflicts: update with imported values" in merged.text


def test_column_and_row_entries(project):
    journal = JournalService(author="lcj", clock=_Clock())
    formula = journal.record_column_formula(project, "site", 'LEFT([easyqcid], 3)', uses_results=True, overwrite=True)
    assert formula.text == "Formula (uses rating results): LEFT([easyqcid], 3)\nReplaced the existing column of the same name"
    assigned = journal.record_rater_assignment(
        project, "rater", ["ra", "rb"], per_item=2, seed=7, strata="site"
    )
    assert assigned.text == "Rater assignment: ra, rb, 2 per row\nRandom seed: 7\nBalanced within: site"
    deleted = journal.record_column_delete(project, ("a", "b"))
    assert (deleted.title, deleted.text) == ("a, b", "Deleted 2 columns: a, b")

    rows = journal.record_row_delete(project, tuple(f"S{index:03d}" for index in range(25)))
    assert rows.title == "25 rows"
    assert rows.text == "easyqcid: " + ", ".join(f"S{index:03d}" for index in range(25))
    one = journal.record_row_delete(project, ("A",))
    assert (one.title, one.text) == ("1 row", "easyqcid: A")


def test_author_defaults_to_login_name_and_is_single_line():
    assert default_author()
    service = JournalService(author="  ")
    assert service.author == default_author()
    service.author = "  li\nchong  "
    assert service.author == "li chong"


def test_entry_search_covers_title_text_author_module_and_ids():
    entry = JournalEntry(
        id="aaaaaaaa",
        time="2026-11-18 10:00:00",
        author="RF",
        tag="issue",
        title="Motion",
        text="fd high",
        ids=("SUB001",),
        module="FuncQC",
    )
    for query in ("motion", "FD", "rf", "funcqc", "sub001", ""):
        assert entry.matches(query)
    assert not entry.matches("anat")


def test_failed_automatic_recording_is_reported_once_per_reason(tmp_path, monkeypatch):
    """A listener hears the reason of a failed automatic entry once, hears a
    changed reason, and hears an empty reason once an entry could be written
    again. The damaged file is left as it was; manual entries fail as before."""
    root = tmp_path / "easyqc_Demo"
    (root / "RatingFiles").mkdir(parents=True)
    project = Project(name="Demo", path=root)
    service = JournalService(author="lcj", clock=_Clock(), lock_timeout=0.05)
    reports: list[str] = []
    service.on_auto_error = reports.append
    path = JournalService.path(project)
    path.write_text('{"version": 1, "entries": [\n{"id":', encoding="utf-8")
    damaged = path.read_bytes()

    assert service.record_column_rename(project, "a", "b") is None
    assert service.record_row_delete(project, ("A", "B")) is None
    assert len(reports) == 1
    assert reports[0] == service.last_auto_error
    assert "已损坏" in reports[0] and str(path) in reports[0]
    assert path.read_bytes() == damaged
    # Reading and writing by hand fail as before and report nothing.
    with pytest.raises(JournalError, match="已损坏"):
        service.load(project)
    with pytest.raises(JournalError, match="已损坏"):
        service.add(project, tag="note", title="x")
    assert len(reports) == 1
    assert path.read_bytes() == damaged

    # Another program holds the project too long: another reason, told once.
    def busy(_target, **_options):
        raise journal_module.RatingWriteBusyError("held elsewhere")

    monkeypatch.setattr(journal_module, "rating_write_lock", busy)
    assert service.record_column_rename(project, "c", "d") is None
    assert service.record_column_rename(project, "e", "f") is None
    assert len(reports) == 2
    assert reports[1] == service.last_auto_error and "其他程序" in reports[1]
    monkeypatch.undo()

    # Repaired by hand: the next entry is written, and that is told once.
    path.write_text('{"version": 1, "entries": []}', encoding="utf-8")
    assert service.record_column_rename(project, "g", "h") is not None
    assert service.record_column_rename(project, "i", "j") is not None
    assert reports[2:] == [""]
    assert service.last_auto_error == ""

    # Failing again afterwards is a new reason again.
    path.write_text('{"version": 2, "entries": []}', encoding="utf-8")
    assert service.record_column_rename(project, "k", "l") is None
    assert len(reports) == 4 and "更新版本" in reports[3]


def test_a_raising_listener_does_not_fail_the_change_that_was_recorded(journal, project):
    """The listener belongs to the interface: if it raises, the automatic
    recording still ends without an exception and the failure is still kept."""

    def broken(_reason: str) -> None:
        raise RuntimeError("the listener is broken")

    JournalService.path(project).write_text("{", encoding="utf-8")
    journal.on_auto_error = broken

    assert journal.record_column_rename(project, "a", "b") is None
    assert "已损坏" in journal.last_auto_error
