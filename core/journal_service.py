"""Project work journal: one lean JSON file of manual and automatic entries.

Each project keeps ``journal.json`` next to its settings file::

    {"version": 1, "entries": [
    {"id":"a3f9c2e1","time":"2026-11-18 10:20:31","author":"lcj","tag":"column.add","title":"site","text":"…","auto":true},
    {"id":"c19e07f3","time":"2026-11-18 10:35:02","author":"lcj","tag":"issue","title":"…","text":"…","ids":["SUB001"]}
    ]}

One entry per line, appended in time order. ``auto`` is written only for
automatic entries; ``ids`` and ``module`` only when set. Automatic entries also
have ``easyqc``, the version that made the change, and are written in English
whatever the interface language: the title says what was done, the text how
(``core.journal_text``). They are read-only, but anyone may add comments to
them (``comments``, each with its time and author) and edit or delete those.
Manual entries may be edited or deleted by anyone.

Every write holds the shared project writer lock, re-reads the file, applies
one change and atomically replaces the file, so concurrent writers on a shared
project folder do not overwrite each other. A damaged file is reported and is
never overwritten. Automatic recording never raises: a failure is remembered in
:attr:`JournalService.last_auto_error` so the table operation itself succeeds,
and :attr:`JournalService.on_auto_error` is told its reason once.
"""

from __future__ import annotations

import getpass
import json
import os
import re
import secrets
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from core.journal_text import (
    Item,
    association_change_lines,
    change_lines,
    filter_formulas,
    filter_text,
    function_lines,
    indent,
    item_lines,
    module_items,
    names,
    result_column_lines,
    sort_text,
    value_change_lines,
    value_text,
)
from core.rating_write_lock import (
    RatingWriteBusyError,
    RatingWriteLockError,
    rating_write_lock,
)
from core.result_column import ResultColumn
from core.result_columns import ResultColumnState
from core.row_scope import SelectedRows
from models.project import Project
from models.result_association import ResultAssociationRule
from models.table_view_state import FilterExpression, SortRule
from utils import __version__
from utils.file_utils import FileUtils
from utils.logger import log_warning
from utils.record_text import english_text

JOURNAL_FILE_NAME = "journal.json"
JOURNAL_VERSION = 1
AUTO_TAGS: tuple[str, ...] = (
    "table.create",
    "table.merge",
    "table.replace",
    "column.add",
    "column.delete",
    "column.rename",
    "row.delete",
    "python.run",
    "constant.add",
    "constant.change",
    "constant.delete",
    "module.add",
    "module.change",
    "module.filter",
    "module.delete",
    "association.change",
    "result_column.add",
    "result_column.change",
    "result_column.delete",
    "table.export",
    "project.create",
    "project.import",
    "project.clone",
)
MANUAL_TAGS: tuple[str, ...] = ("note", "issue", "meeting", "change")
MAX_TITLE_LENGTH = 200
MAX_TEXT_LENGTH = 20_000
# Automatic entries hold complete code; a longer text is cut and says so.
MAX_AUTO_TEXT_LENGTH = 200_000
MAX_AUTHOR_LENGTH = 64
MAX_RELATED_IDS = 200
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

_TAG_RE = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)?")
_ID_RE = re.compile(r"[0-9a-f]{8}")
_TIME_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
_KNOWN_KEYS = ("id", "time", "author", "tag", "title", "text", "auto", "ids", "module")


_IMPORT_MODES = {"append": "append rows", "merge_columns": "merge columns"}
_IMPORT_POLICIES = {
    "deduplicate": "skip duplicates",
    "replace": "replace with imported rows",
    "preserve": "keep existing values",
    "update": "update with imported values",
}
_OVERWRITTEN = "Replaced the existing column of the same name"


class JournalError(ValueError):
    """Raised when a journal file or a journal change is invalid."""


class JournalConflictError(JournalError):
    """Raised when the entry being changed was changed or removed on disk."""


class JournalBusyError(JournalError):
    """Raised when another process holds the project writer lock too long."""


def default_author() -> str:
    """Return the operating-system login name, or a neutral fallback."""

    for candidate in (
        _safe_getuser(),
        os.environ.get("USERNAME", ""),
        os.environ.get("USER", ""),
    ):
        name = _single_line(candidate)[:MAX_AUTHOR_LENGTH].strip()
        if name:
            return name
    return "user"


def _safe_getuser() -> str:
    try:
        return getpass.getuser()
    except Exception:  # pragma: no cover - depends on the host account setup
        return ""


def _single_line(value: object) -> str:
    return " ".join(str(value or "").split())


@dataclass(frozen=True, slots=True)
class JournalComment:
    """A person's remark on an automatic entry."""

    time: str
    author: str
    text: str

    def to_json(self) -> dict[str, str]:
        return {"time": self.time, "author": self.author, "text": self.text}


@dataclass(frozen=True)
class JournalEntry:
    """One detached journal entry."""

    id: str
    time: str
    author: str
    tag: str
    title: str
    text: str = ""
    auto: bool = False
    ids: tuple[str, ...] = ()
    module: str = ""
    version: str = ""
    comments: tuple[JournalComment, ...] = ()

    def to_json(self) -> dict[str, Any]:
        """Return the lean on-disk form: optional fields only when set."""

        payload: dict[str, Any] = {
            "id": self.id,
            "time": self.time,
            "author": self.author,
            "tag": self.tag,
            "title": self.title,
            "text": self.text,
        }
        if self.auto:
            payload["auto"] = True
        if self.ids:
            payload["ids"] = list(self.ids)
        if self.module:
            payload["module"] = self.module
        if self.version:
            payload["easyqc"] = self.version
        if self.comments:
            payload["comments"] = [comment.to_json() for comment in self.comments]
        return payload

    @classmethod
    def from_json(cls, payload: object, *, position: int) -> "JournalEntry":
        label = f"第 {position} 条记录"
        if not isinstance(payload, Mapping):
            raise JournalError(f"工作日志{label}不是对象")
        values: dict[str, str] = {}
        for key in ("id", "time", "author", "tag", "title"):
            value = payload.get(key)
            if not isinstance(value, str):
                raise JournalError(f"工作日志{label}缺少文本字段 {key}")
            values[key] = value
        if not _ID_RE.fullmatch(values["id"]):
            raise JournalError(f"工作日志{label}的 id 无效: {values['id']!r}")
        if not _TIME_RE.fullmatch(values["time"]):
            raise JournalError(f"工作日志{label}的 time 无效: {values['time']!r}")
        if not _TAG_RE.fullmatch(values["tag"]):
            raise JournalError(f"工作日志{label}的 tag 无效: {values['tag']!r}")
        text = payload.get("text", "")
        if not isinstance(text, str):
            raise JournalError(f"工作日志{label}的 text 必须是文本")
        auto = payload.get("auto", False)
        if not isinstance(auto, bool):
            raise JournalError(f"工作日志{label}的 auto 必须是 true 或 false")
        ids = payload.get("ids", [])
        if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
            raise JournalError(f"工作日志{label}的 ids 必须是文本列表")
        module = payload.get("module", "")
        if not isinstance(module, str):
            raise JournalError(f"工作日志{label}的 module 必须是文本")
        version = payload.get("easyqc", "")
        if not isinstance(version, str):
            raise JournalError(f"工作日志{label}的 easyqc 必须是文本")
        comments = payload.get("comments", [])
        if not isinstance(comments, list) or not all(
            isinstance(item, Mapping)
            and all(isinstance(item.get(key), str) for key in ("time", "author", "text"))
            for item in comments
        ):
            raise JournalError(f"工作日志{label}的 comments 必须是批注列表")
        return cls(
            id=values["id"],
            time=values["time"],
            author=values["author"],
            tag=values["tag"],
            title=values["title"],
            text=text,
            auto=auto,
            ids=tuple(ids),
            module=module,
            version=version,
            comments=tuple(
                JournalComment(item["time"], item["author"], item["text"]) for item in comments
            ),
        )

    def matches(self, query: str) -> bool:
        """Case-insensitive search over the visible fields."""

        needle = str(query or "").strip().casefold()
        if not needle:
            return True
        haystack = "\n".join(
            (
                self.title, self.text, self.author, self.module, *self.ids,
                *(part for item in self.comments for part in (item.author, item.text)),
            )
        ).casefold()
        return needle in haystack


class JournalService:
    """Read and write one project's ``journal.json``."""

    def __init__(
        self,
        *,
        author: str | None = None,
        clock: Callable[[], datetime] | None = None,
        lock_timeout: float = 3.0,
        on_auto_error: Callable[[str], None] | None = None,
    ) -> None:
        self._author = default_author()
        self.author = author or ""
        self._clock = clock or datetime.now
        self._lock_timeout = max(float(lock_timeout), 0.0)
        self._state = threading.Lock()
        self._last_auto_error = ""
        self._reported_auto_error = ""
        # Told the reason of an automatic entry that could not be written, once
        # per reason, and "" once one is written again. Called on the thread
        # that made the change; it must not raise.
        self.on_auto_error: Callable[[str], None] | None = on_auto_error

    # ------------------------------------------------------------------ settings
    @property
    def author(self) -> str:
        return self._author

    @author.setter
    def author(self, value: str) -> None:
        name = _single_line(value)[:MAX_AUTHOR_LENGTH].strip()
        self._author = name or default_author()

    @property
    def last_auto_error(self) -> str:
        with self._state:
            return self._last_auto_error

    @staticmethod
    def path(project: Project) -> Path:
        return Path(project.path) / JOURNAL_FILE_NAME

    # ------------------------------------------------------------------- reading
    def load(self, project: Project) -> tuple[JournalEntry, ...]:
        """Return all entries in file (time) order; a missing file is empty."""

        return tuple(
            JournalEntry.from_json(raw, position=index)
            for index, raw in enumerate(self._read_raw(project), start=1)
        )

    def _read_raw(self, project: Project) -> list[dict[str, Any]]:
        path = self.path(project)
        try:
            content = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except (OSError, UnicodeDecodeError) as exc:
            raise JournalError(f"无法读取工作日志 {path}: {exc}") from exc
        if not content.strip():
            return []
        try:
            payload = json.loads(content)
        except json.JSONDecodeError as exc:
            raise JournalError(
                f"工作日志文件已损坏，未做任何修改: {path}（第 {exc.lineno} 行: {exc.msg}）"
            ) from exc
        if not isinstance(payload, dict):
            raise JournalError(f"工作日志文件格式无效: {path}")
        version = payload.get("version")
        if not isinstance(version, int) or isinstance(version, bool):
            raise JournalError(f"工作日志文件缺少版本号: {path}")
        if version > JOURNAL_VERSION:
            raise JournalError(
                f"工作日志由更新版本的 EasyQC 创建（版本 {version}），请升级后再打开"
            )
        entries = payload.get("entries")
        if not isinstance(entries, list):
            raise JournalError(f"工作日志文件缺少 entries 列表: {path}")
        seen: set[str] = set()
        raw_entries: list[dict[str, Any]] = []
        for index, raw in enumerate(entries, start=1):
            entry = JournalEntry.from_json(raw, position=index)
            if entry.id in seen:
                raise JournalError(f"工作日志包含重复 id: {entry.id}")
            seen.add(entry.id)
            raw_entries.append(dict(raw))
        return raw_entries

    # ------------------------------------------------------------------- writing
    def add(
        self,
        project: Project,
        *,
        tag: str,
        title: str,
        text: str = "",
        ids: Iterable[str] = (),
        module: str = "",
        author: str | None = None,
    ) -> JournalEntry:
        """Append one manual entry."""

        tag = self._manual_tag(tag)
        fields = self._manual_fields(title, text, ids, module, author)

        def change(raw: list[dict[str, Any]]) -> JournalEntry:
            entry = JournalEntry(
                id=self._new_id(raw),
                time=self._now(),
                tag=tag,
                **fields,
            )
            raw.append(entry.to_json())
            return entry

        return self._transaction(project, change)

    def update(
        self,
        project: Project,
        expected: JournalEntry,
        *,
        tag: str,
        title: str,
        text: str = "",
        ids: Iterable[str] = (),
        module: str = "",
        author: str | None = None,
    ) -> JournalEntry:
        """Replace one manual entry if nobody changed it since ``expected``."""

        if not isinstance(expected, JournalEntry):
            raise TypeError("expected must be a JournalEntry")
        if expected.auto:
            raise JournalError("自动记录不能修改，可以在下面加批注")
        tag = self._manual_tag(tag)
        fields = self._manual_fields(title, text, ids, module, author or expected.author)

        def change(raw: list[dict[str, Any]]) -> JournalEntry:
            index = self._locate(raw, expected)
            updated = JournalEntry(id=expected.id, time=expected.time, tag=tag, **fields)
            preserved = {
                key: value for key, value in raw[index].items() if key not in _KNOWN_KEYS
            }
            raw[index] = {**updated.to_json(), **preserved}
            return updated

        return self._transaction(project, change)

    def delete(self, project: Project, expected: JournalEntry) -> None:
        """Remove one manual entry if nobody changed it since ``expected``."""

        if not isinstance(expected, JournalEntry):
            raise TypeError("expected must be a JournalEntry")
        if expected.auto:
            raise JournalError("自动记录不能删除")

        def change(raw: list[dict[str, Any]]) -> None:
            del raw[self._locate(raw, expected)]

        self._transaction(project, change)

    # ------------------------------------------------------------------ comments
    def add_comment(
        self,
        project: Project,
        expected: JournalEntry,
        text: str,
        *,
        author: str | None = None,
    ) -> JournalEntry:
        """Add one comment to an automatic entry; its own text stays as it is.

        Comments added by others since ``expected`` was read are kept.
        """

        comment = JournalComment(self._now(), self._clean_author(author), self._comment_text(text))
        return self._change_comments(project, expected, lambda current: (*current, comment))

    def update_comment(
        self,
        project: Project,
        expected: JournalEntry,
        comment: JournalComment,
        text: str,
    ) -> JournalEntry:
        """Change one comment's text; its time and author stay."""

        updated = replace(comment, text=self._comment_text(text))
        return self._change_comments(
            project,
            expected,
            lambda current: _with_comment(current, comment, (updated,)),
        )

    def delete_comment(
        self, project: Project, expected: JournalEntry, comment: JournalComment
    ) -> JournalEntry:
        return self._change_comments(
            project, expected, lambda current: _with_comment(current, comment, ())
        )

    def _change_comments(
        self,
        project: Project,
        expected: JournalEntry,
        change_comments: Callable[
            [tuple[JournalComment, ...]], tuple[JournalComment, ...]
        ],
    ) -> JournalEntry:
        if not isinstance(expected, JournalEntry):
            raise TypeError("expected must be a JournalEntry")
        if not expected.auto:
            raise JournalError("只有自动记录可以加批注，手写记录请直接编辑")

        def change(raw: list[dict[str, Any]]) -> JournalEntry:
            index = next(
                (i for i, item in enumerate(raw) if item.get("id") == expected.id), None
            )
            if index is None:
                raise JournalConflictError("这条记录已被他人删除，本次修改未保存")
            current = JournalEntry.from_json(raw[index], position=index + 1)
            comments = change_comments(current.comments)
            raw[index].pop("comments", None)
            if comments:
                raw[index]["comments"] = [comment.to_json() for comment in comments]
            return replace(current, comments=comments)

        return self._transaction(project, change)

    def _comment_text(self, text: str) -> str:
        clean = self._clean_text(text).strip()
        if not clean:
            raise JournalError("请填写批注内容")
        return clean

    # --------------------------------------------------------- automatic entries
    def record(
        self,
        project: Project | None,
        tag: str,
        title: str,
        text: str = "",
        *,
        module: str = "",
    ) -> JournalEntry | None:
        """Append one automatic entry; never raises.

        A failure is logged and kept in :attr:`last_auto_error` so the caller's
        table operation, which has already succeeded, is not reported as failed.
        :attr:`on_auto_error` hears each failure reason once, and hears an empty
        reason once an entry is written again after a failure.
        """

        if project is None:
            return None
        try:
            if tag not in AUTO_TAGS:
                raise JournalError(f"不是自动记录标签: {tag}")
            clean_title = _single_line(title)[:MAX_TITLE_LENGTH] or tag
            clean_text = _auto_text(text)
            clean_module = _single_line(module)[:MAX_TITLE_LENGTH]
            author = self.author

            def change(raw: list[dict[str, Any]]) -> JournalEntry:
                entry = JournalEntry(
                    id=self._new_id(raw),
                    time=self._now(),
                    author=author,
                    tag=tag,
                    title=clean_title,
                    text=clean_text,
                    auto=True,
                    module=clean_module,
                    version=__version__,
                )
                raw.append(entry.to_json())
                return entry

            entry = self._transaction(project, change)
        except Exception as exc:  # noqa: BLE001 - recording must never break the caller
            message = str(exc).strip() or type(exc).__name__
            with self._state:
                self._last_auto_error = message
                # Said once per reason: again only when the reason changes.
                new_reason = message != self._reported_auto_error
                self._reported_auto_error = message
            try:
                log_warning(f"Journal entry was not recorded: {english_text(message)}", "JournalService")
            except Exception:  # pragma: no cover - logging must not raise either
                pass
            if new_reason:
                self._report_auto_error(message)
            return None
        with self._state:
            recorded_again = bool(self._reported_auto_error)
            self._last_auto_error = ""
            self._reported_auto_error = ""
        if recorded_again:
            self._report_auto_error("")
        return entry

    def _report_auto_error(self, message: str) -> None:
        """Hand the listener a failure reason it has not heard, or an empty
        reason once the journal can be written to again."""

        if self.on_auto_error is None:
            return
        try:
            self.on_auto_error(message)
        except Exception as exc:  # noqa: BLE001 - the listener must not fail the change that was made
            try:
                log_warning(f"The interface was not told that a journal entry failed: {english_text(exc)}", "JournalService")
            except Exception:  # pragma: no cover - logging must not raise either
                pass

    # One method per kind of change: the title says what, the lines say how.
    def record_project_create(self, project: Project) -> JournalEntry | None:
        return self.record(project, "project.create", project.name, f"Folder: {project.path}")

    def record_project_import(self, project: Project) -> JournalEntry | None:
        """An existing project folder was added to this computer's project list."""

        return self.record(project, "project.import", project.name, f"Folder: {project.path}")

    def record_import(
        self,
        project: Project | None,
        *,
        created: bool,
        mode: str,
        conflict_policy: str | None,
        source: str,
        source_detail: str,
        before_rows: int,
        incoming_rows: int,
        after_rows: int,
        new_rows: int,
        matching_rows: int,
        new_columns: Sequence[str] = (),
        steps: Sequence[str] = (),
        key_column: str | None = None,
        join: Sequence[tuple[str, str]] = (),
        trim: bool = False,
        ignore_case: bool = False,
        ignored_rows: int = 0,
        written_columns: Sequence[str] | None = None,
        changed: Sequence[tuple[str, int]] = (),
        removed_rows: Sequence[str] = (),
        removed_columns: Sequence[str] = (),
    ) -> JournalEntry | None:
        """One write of the import draft into the master list.

        ``source_detail`` says where the draft came from (code follows on
        further lines); ``steps`` are the changes made to it before writing.
        """

        tag = (
            "table.create"
            if created
            else "table.replace"
            if mode == "replace"
            else "table.merge"
        )
        lines: list[str] = []
        if source_detail:
            first, *rest = source_detail.strip().splitlines()
            lines.extend([f"Source: {first}", *indent("\n".join(rest))])
        steps = [str(step or "").strip() for step in steps if _single_line(step)]
        if steps:
            lines.append("Changes made to the draft before writing:")
            for index, step in enumerate(steps, 1):
                first, *rest = step.splitlines()
                lines.extend([f"{index}. {first}", *indent("\n".join(rest), "   ")])
        if mode == "replace" or conflict_policy is None:
            lines.append("Mode: replace the current list")
        else:
            lines.append(f"Mode: {_IMPORT_MODES[mode]}; conflicts: {_IMPORT_POLICIES[conflict_policy]}")
        if key_column is not None and mode != "replace" and not created:
            matched = names(f"{left} = {right}" for left, right in join) or key_column
            notes = [
                note
                for note, applies in (
                    ("list column = imported column", join),
                    ("unmatched rows not written", join),
                    ("ignoring surrounding spaces", trim),
                    ("ignoring case", ignore_case),
                )
                if applies
            ]
            lines.append(f"Matched by {matched}" + (f" ({'; '.join(notes)})" if notes else ""))
        lines.append(
            f"Rows: {before_rows:,} → {after_rows:,} "
            f"(imported {incoming_rows:,}, new {new_rows:,}, matched {matching_rows:,})"
        )
        if ignored_rows:
            lines.append(f"Unmatched rows not written: {ignored_rows:,}")
        if removed_rows:
            lines.append(f"Entries no longer in the list ({len(removed_rows):,}): {names(removed_rows)}")
        if written_columns is not None:
            lines.append(f"Columns written: {names(written_columns) or 'none'}")
        if new_columns:
            lines.append(f"New columns: {names(new_columns)}")
        if removed_columns:
            lines.append(f"Columns no longer in the list: {names(removed_columns)}")
        if changed:
            lines.append(
                "Existing values changed, by column: "
                + names(f"{name} ({count:,})" for name, count in changed)
            )
        return self.record(project, tag, source, "\n".join(lines))

    @staticmethod
    def _scope_lines(
        computed: str, others: str, scope: tuple[int, int] | None, rows: object
    ) -> list[str]:
        """Which rows an operation on the filtered rows used, and their filter.

        ``scope`` is (rows computed, all rows), None when every row was.
        """

        if scope is None:
            return []
        lines = [f"{computed} only the {scope[0]:,} filtered rows (of {scope[1]:,}); {others}"]
        chosen = rows.filter if isinstance(rows, SelectedRows) else None
        if filter_text(chosen):
            lines.append(f"Filter: {filter_text(chosen)}")
            lines.extend(function_lines(*filter_formulas(chosen)))
        return lines

    def record_column_formula(
        self,
        project: Project | None,
        name: str,
        expression: str,
        *,
        uses_results: bool = False,
        overwrite: bool = False,
        scope: tuple[int, int] | None = None,
        rows: Sequence[str] | None = None,
    ) -> JournalEntry | None:
        """Record one formula column; ``rows`` are the ones computed."""

        suffix = " (uses rating results)" if uses_results else ""
        lines = [f"Formula{suffix}: {expression}"]
        if overwrite:
            lines.append(_OVERWRITTEN)
        lines.extend(
            self._scope_lines(
                "Computed",
                "the other rows kept their values" if overwrite else "the other rows were left blank",
                scope, rows,
            )
        )
        lines.extend(function_lines(expression))
        return self.record(project, "column.add", name, "\n".join(lines))

    def record_python_run(
        self,
        project: Project | None,
        code: str,
        *,
        added: Sequence[str] = (),
        modified: Sequence[str] = (),
        scope: tuple[int, int] | None = None,
        rows: Sequence[str] | None = None,
    ) -> JournalEntry | None:
        """Record one Python-window write: which columns changed and the code."""

        lines: list[str] = []
        if added:
            lines.append(f"New columns: {names(added)}")
        if modified:
            lines.append(f"Changed columns: {names(modified)}")
        lines.extend(
            self._scope_lines(
                "Ran on",
                "other rows: new columns left blank, changed columns kept their values",
                scope, rows,
            )
        )
        lines.extend(["Code:", str(code).strip("\n")])
        return self.record(
            project, "python.run", f"Python: {names([*added, *modified])}", "\n".join(lines)
        )

    def record_result_column(
        self,
        project: Project | None,
        before: ResultColumn | None,
        after: ResultColumn | None,
    ) -> JournalEntry | None:
        """Record a column kept in the results table only: added, changed, run again, deleted."""

        shown = after or before
        if shown is None:
            return None
        action = "change" if before and after else "add" if after else "delete"
        lines = ["Shown in the QC results table only"]
        if before and after and before.with_run("") == after.with_run(""):
            lines.append("Run again on the present results")
        elif before and after and before.names != after.names:
            lines.append(f"Was: {names(before.names)}")
        lines.extend(result_column_lines(shown))
        return self.record(
            project, f"result_column.{action}", names(shown.names), "\n".join(lines)
        )

    def record_rater_assignment(
        self,
        project: Project | None,
        name: str,
        raters: Sequence[str],
        *,
        per_item: int,
        seed: int | None,
        strata: str | None,
        overwrite: bool = False,
        scope: tuple[int, int] | None = None,
        rows: Sequence[str] | None = None,
    ) -> JournalEntry | None:
        """Record a rater-assignment column with what is needed to repeat it."""

        lines = [
            f"Rater assignment: {names(raters)}, {per_item} per row",
            "Random without a seed: cannot be repeated"
            if seed is None
            else f"Random seed: {seed}",
        ]
        if strata:
            lines.append(f"Balanced within: {strata}")
        if overwrite:
            lines.append(_OVERWRITTEN)
        lines.extend(
            self._scope_lines(
                "Assigned",
                "the other rows kept their raters, and what they were given counted towards the balance"
                if overwrite
                else "the other rows were left blank",
                scope, rows,
            )
        )
        return self.record(project, "column.add", name, "\n".join(lines))

    def record_column_delete(
        self, project: Project | None, columns: Sequence[str]
    ) -> JournalEntry | None:
        return self.record(
            project, "column.delete", names(columns), f"Deleted {_count(columns, 'column')}: {names(columns)}"
        )

    def record_column_rename(self, project: Project | None, old: str, new: str) -> JournalEntry | None:
        return self.record(project, "column.rename", f"{old} → {new}")

    def record_row_delete(
        self, project: Project | None, identities: Sequence[str]
    ) -> JournalEntry | None:
        """Every deleted entry by name, and the condition that chose them."""

        chosen = identities.filter if isinstance(identities, SelectedRows) else None
        lines: list[str] = []
        if filter_text(chosen):
            lines.append(f"Condition: {filter_text(chosen)}")
            lines.extend(function_lines(*filter_formulas(chosen)))
        lines.append(f"easyqcid: {names(identities)}")
        return self.record(project, "row.delete", _count(identities, "row"), "\n".join(lines))

    def record_table_export(
        self,
        project: Project | None,
        *,
        table: str,
        path: str | Path,
        rows: int,
        columns: Sequence[str],
        expression: FilterExpression | None = None,
        sort_rules: Sequence[SortRule] = (),
        made: Sequence[ResultColumnState] = (),
    ) -> JournalEntry | None:
        """Record what an exported CSV file holds; ``table`` names its source.

        ``made`` are the columns added to the results table: the file has their
        values, the entry how they were made and whether they were up to date.
        """

        condition = filter_text(expression)
        lines = [
            f"Table: {table}",
            f"File: {path}",
            f"Rows: {rows:,}",
            f"Filter: {condition or 'none (all rows)'}",
            *function_lines(*filter_formulas(expression)),
        ]
        if sort_rules:
            lines.append(f"Sorted by: {sort_text(sort_rules)}")
            lines.extend(function_lines(*(rule.formula for rule in sort_rules if rule.is_formula)))
        lines.append(f"Columns ({len(columns):,}): {names(columns)}")
        for state in made:
            shown = [column for column in state.shown if column in columns]
            if shown:
                late = " (values of an earlier run)" if state.stale else ""
                lines.append(f"Added in the results table: {names(shown)}{late}")
                lines.extend(result_column_lines(state.column))
        return self.record(project, "table.export", Path(path).name, "\n".join(lines))

    # ------------------------------------------------------- settings changes
    def record_constant_add(self, project: Project | None, name: str, value: Any) -> JournalEntry | None:
        return self.record(
            project, "constant.add", name, "\n".join(item_lines([Item("", "Value", value_text(value))]))
        )

    def record_constant_change(
        self,
        project: Project | None,
        old_name: str,
        name: str,
        old_value: Any,
        value: Any,
    ) -> JournalEntry | None:
        """Record a constant edit; nothing is written when nothing changed."""

        lines: list[str] = []
        if old_name != name:
            lines.append(f"Renamed: {old_name} → {name}")
        if old_value != value or type(old_value) is not type(value):
            lines.extend(value_change_lines("Value", value_text(old_value), value_text(value)))
        if not lines:
            return None
        title = name if old_name == name else f"{old_name} → {name}"
        return self.record(project, "constant.change", title, "\n".join(lines))

    def record_constant_delete(self, project: Project | None, name: str, value: Any) -> JournalEntry | None:
        return self.record(
            project,
            "constant.delete",
            name,
            "\n".join(item_lines([Item("", "Previous value", value_text(value))])),
        )

    def record_module_add(
        self, project: Project | None, payload: Mapping[str, Any], *, source: str = ""
    ) -> JournalEntry | None:
        return self._record_module(
            project, "module.add", payload, [f"Source: {source}"] if source else []
        )

    def record_module_delete(
        self, project: Project | None, payload: Mapping[str, Any]
    ) -> JournalEntry | None:
        """The deleted module's settings, which are found nowhere else now."""

        return self._record_module(project, "module.delete", payload, ["Deleted module:"])

    def _record_module(
        self, project: Project | None, tag: str, payload: Mapping[str, Any], first: list[str]
    ) -> JournalEntry | None:
        name = str(payload.get("name", ""))
        return self.record(
            project, tag, name, _describe(lambda: [*first, *item_lines(module_items(payload))]), module=name
        )

    def record_module_change(
        self,
        project: Project | None,
        before: Mapping[str, Any],
        after: Mapping[str, Any],
    ) -> JournalEntry | None:
        """Record old and new of every changed setting; nothing when none did."""

        old_name = str(before.get("name", ""))
        name = str(after.get("name", ""))
        changed: list[str] = []

        def describe() -> list[str]:
            found, lines = change_lines(module_items(before), module_items(after))
            changed.extend(found)
            return lines

        text = _describe(describe)
        if old_name != name:
            text = f"Renamed: {old_name} → {name}\n{text}".rstrip()
        if not text:
            return None
        title = name if old_name == name else f"{old_name} → {name}"
        if changed:
            title += f": {names(changed)}"
        return self.record(project, "module.change", title, text, module=name)

    def record_module_filter(
        self,
        project: Project | None,
        name: str,
        *,
        before: FilterExpression | None,
        expression: FilterExpression,
        matches: int,
    ) -> JournalEntry | None:
        """Record the filter that chooses a module's QC list."""

        condition = filter_text(expression)
        if condition:
            lines = [f"Filter: {condition}", *function_lines(*filter_formulas(expression))]
        else:
            lines = ["Cleared the QC list filter"]
        if filter_text(before) and filter_text(before) != condition:
            lines.append(f"Previous filter: {filter_text(before)}")
        lines.append(f"Entries in the QC list: {matches:,}")
        return self.record(project, "module.filter", name, "\n".join(lines), module=name)

    def record_association_change(
        self,
        project: Project | None,
        before: Sequence[ResultAssociationRule],
        after: Sequence[ResultAssociationRule],
    ) -> JournalEntry | None:
        """Record added, changed and deleted result-association rules."""

        summary: list[str] = []

        def describe() -> list[str]:
            found, lines = association_change_lines(before, after)
            summary.extend(found)
            return lines

        text = _describe(describe)
        if not text:
            return None
        return self.record(project, "association.change", names(summary) or "Rules", text)

    def record_project_clone(
        self,
        project: Project | None,
        *,
        source: str,
        source_path: str = "",
        constants: Sequence[str] = (),
        modules: Sequence[str] = (),
        subjects_mode: str = "none",
        tables: Sequence[str] = (),
        rating_modules: Sequence[str] = (),
        settings: bool = False,
    ) -> JournalEntry | None:
        """Record, in the new project's journal, where it was copied from."""

        lines = [
            f"Copied from: {source_path or source}",
            f"Constants: {names(constants) or 'none'}",
            f"QC modules: {names(modules) or 'none'}",
        ]
        copied = {"none": "not copied", "columns": "columns only", "full": "full copy"}
        if subjects_mode in copied:
            lines.append(f"QC list: {copied[subjects_mode]}")
        if tables:
            lines.append(f"Other tables: {names(tables)}")
        if rating_modules:
            lines.append(f"Rating results: {names(rating_modules)}")
        if settings:
            lines.append("Other project settings: copied")
        return self.record(project, "project.clone", source, "\n".join(lines))

    # ------------------------------------------------------------------- export
    def export_json(
        self,
        entries: Sequence[JournalEntry],
        *,
        project_name: str = "",
    ) -> str:
        """Entries in the journal file format, plus where and when they came from."""

        lines = [
            json.dumps(entry.to_json(), ensure_ascii=False, separators=(",", ":"))
            for entry in entries
        ]
        body = ",\n".join(lines)
        header = {
            "version": JOURNAL_VERSION,
            "project": str(project_name),
            "exported": self._now(),
        }
        head = json.dumps(header, ensure_ascii=False)[:-1]
        return head + ', "entries": [\n' + (body + "\n" if body else "") + "]}\n"

    def export_markdown(
        self,
        entries: Sequence[JournalEntry],
        *,
        project_name: str = "",
        tag_label: Callable[[str], str] | None = None,
    ) -> str:
        """A readable Markdown document of ``entries`` in time order."""

        label = tag_label or (lambda tag: tag)
        out = [
            f"# Work journal · {_markdown_inline(project_name or 'EasyQC')}",
            "",
            f"Exported {self._now()} · {len(entries):,} entries",
        ]
        for entry in entries:
            out.extend(
                [
                    "",
                    f"## {entry.time} · {_markdown_inline(label(entry.tag))} · "
                    f"{_markdown_inline(entry.title)}",
                    "",
                ]
            )
            meta = [f"Author: {_markdown_inline(entry.author)}"]
            if entry.ids:
                meta.append(f"Related entries: {_markdown_inline(names(entry.ids))}")
            if entry.module:
                meta.append(f"Module: {_markdown_inline(entry.module)}")
            if entry.auto:
                version = f" by EasyQC {_markdown_inline(entry.version)}" if entry.version else ""
                meta.append(f"Automatic entry{version}")
            out.extend(f"- {item}" for item in meta)
            text = entry.text.strip("\n")
            if text.strip():
                out.append("")
                if entry.auto:
                    fence = "````" if "```" in text else "```"
                    out.extend([f"{fence}text", text, fence])
                else:
                    out.extend(_markdown_paragraphs(text))
            for comment in entry.comments:
                out.extend(
                    ["", f"Comment · {comment.time} · {_markdown_inline(comment.author)}", ""]
                )
                out.extend(_markdown_paragraphs(comment.text))
        return "\n".join(out) + "\n"

    @staticmethod
    def write_export(path: str | Path, content: str) -> Path:
        target = Path(path)
        FileUtils.atomic_write(target, content)
        return target

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self._clock().strftime(TIME_FORMAT)

    @staticmethod
    def _new_id(raw: Sequence[Mapping[str, Any]]) -> str:
        existing = {str(item.get("id")) for item in raw}
        while True:
            candidate = secrets.token_hex(4)
            if candidate not in existing:
                return candidate

    @staticmethod
    def _manual_tag(tag: str) -> str:
        if not isinstance(tag, str) or not _TAG_RE.fullmatch(tag):
            raise JournalError(f"无效的记录类型: {tag!r}")
        if tag in AUTO_TAGS:
            raise JournalError("手写记录不能使用自动记录的类型")
        return tag

    @staticmethod
    def _clean_text(text: str) -> str:
        if not isinstance(text, str):
            raise JournalError("内容必须是文本")
        clean = text.replace("\r\n", "\n").replace("\r", "\n").rstrip()
        if len(clean) > MAX_TEXT_LENGTH:
            raise JournalError(f"内容不能超过 {MAX_TEXT_LENGTH:,} 个字符")
        return clean

    def _clean_author(self, author: str | None) -> str:
        name = _single_line(author if author is not None else self.author)
        return name[:MAX_AUTHOR_LENGTH].strip() or self.author

    def _manual_fields(
        self,
        title: str,
        text: str,
        ids: Iterable[str],
        module: str,
        author: str | None,
    ) -> dict[str, Any]:
        if not isinstance(title, str):
            raise JournalError("标题必须是文本")
        clean_title = _single_line(title)
        if not clean_title:
            raise JournalError("请填写标题")
        if len(clean_title) > MAX_TITLE_LENGTH:
            raise JournalError(f"标题不能超过 {MAX_TITLE_LENGTH} 个字符")
        if isinstance(ids, str):
            raise JournalError("关联条目必须是列表")
        related: list[str] = []
        for value in ids:
            identity = _single_line(value)
            if identity and identity not in related:
                related.append(identity)
        if len(related) > MAX_RELATED_IDS:
            raise JournalError(f"关联条目不能超过 {MAX_RELATED_IDS} 个")
        return {
            "author": self._clean_author(author),
            "title": clean_title,
            "text": self._clean_text(text),
            "ids": tuple(related),
            "module": _single_line(module)[:MAX_TITLE_LENGTH],
        }

    @staticmethod
    def _locate(raw: Sequence[Mapping[str, Any]], expected: JournalEntry) -> int:
        for index, item in enumerate(raw):
            if item.get("id") != expected.id:
                continue
            current = JournalEntry.from_json(item, position=index + 1)
            if current != expected:
                raise JournalConflictError("这条记录已被他人修改，本次修改未保存")
            return index
        raise JournalConflictError("这条记录已被他人删除，本次修改未保存")

    def _transaction(self, project: Project, change: Callable[[list[dict[str, Any]]], Any]):
        if not isinstance(project, Project):
            raise JournalError("请先打开项目")
        with self._writer_lock(project):
            raw = self._read_raw(project)
            result = change(raw)
            try:
                FileUtils.atomic_write(self.path(project), _serialize(raw))
            except OSError as exc:
                raise JournalError(f"无法写入工作日志 {self.path(project)}: {exc}") from exc
        return result

    @contextmanager
    def _writer_lock(self, project: Project) -> Iterator[None]:
        target = Path(project.rating_dir) / ".journal-transaction.json"
        try:
            with rating_write_lock(target, wait_seconds=self._lock_timeout):
                yield
        except RatingWriteBusyError as exc:
            raise JournalBusyError(
                "项目正被其他程序写入，工作日志暂时无法保存，请稍后再试"
            ) from exc
        except RatingWriteLockError as exc:
            raise JournalError(f"无法获取项目写锁: {exc}") from exc


def _count(items: Sequence[object], noun: str) -> str:
    return f"{len(items):,} {noun}{'' if len(items) == 1 else 's'}"


def _describe(build: Callable[[], list[str]]) -> str:
    """The lines of ``build``, or why there are none.

    The change itself is already saved: settings that cannot be read must not
    raise here, and the entry is still written.
    """

    try:
        return "\n".join(build())
    except Exception as exc:  # noqa: BLE001 - recording must never break the caller
        return f"(details could not be written: {type(exc).__name__}: {exc})"


def _with_comment(
    comments: tuple[JournalComment, ...],
    old: JournalComment,
    new: tuple[JournalComment, ...],
) -> tuple[JournalComment, ...]:
    """``comments`` with ``old`` replaced by ``new`` (nothing: removed)."""

    if old not in comments:
        raise JournalConflictError("这条批注已被他人修改或删除，本次修改未保存")
    index = comments.index(old)
    return (*comments[:index], *new, *comments[index + 1:])


def _auto_text(text: str) -> str:
    """The text of an automatic entry, cut only when it is extremely long."""

    clean = text.replace("\r\n", "\n").replace("\r", "\n").rstrip()
    if len(clean) <= MAX_AUTO_TEXT_LENGTH:
        return clean
    note = f"\n… (cut here; the full text had {len(clean):,} characters)"
    return clean[: MAX_AUTO_TEXT_LENGTH - len(note)].rstrip() + note


def _markdown_inline(text: object) -> str:
    """One line of user text that cannot start Markdown structure or HTML."""

    value = _single_line(text)
    return re.sub(r"([\\`*_\[\]<>#|])", r"\\\1", value)


def _markdown_paragraphs(text: str) -> list[str]:
    """Hand-written text with its line breaks kept and no accidental structure."""

    lines: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            lines.append("")
            continue
        escaped = line.replace("<", "&lt;").lstrip()
        numbered = re.match(r"(\d+)([.)])(\s)", escaped)
        if numbered is not None:
            escaped = numbered.group(1) + "\\" + escaped[len(numbered.group(1)):]
        elif re.match(r"(#|>|```|~~~|[-+*]\s|[-*_]{3,}\s*$|=+\s*$)", escaped):
            escaped = "\\" + escaped
        lines.append(escaped.rstrip() + "  ")
    if lines:
        lines[-1] = lines[-1].rstrip()
    return lines


def _serialize(raw: Sequence[Mapping[str, Any]]) -> str:
    lines = [
        json.dumps(dict(item), ensure_ascii=False, separators=(",", ":"))
        for item in raw
    ]
    body = ",\n".join(lines)
    return (
        f'{{"version": {JOURNAL_VERSION}, "entries": [\n'
        + (body + "\n" if body else "")
        + "]}\n"
    )


__all__ = [
    "AUTO_TAGS",
    "JOURNAL_FILE_NAME",
    "JOURNAL_VERSION",
    "JournalBusyError",
    "JournalComment",
    "JournalConflictError",
    "JournalEntry",
    "JournalError",
    "JournalService",
    "MANUAL_TAGS",
    "default_author",
]
