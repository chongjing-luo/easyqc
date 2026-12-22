"""Project work journal: one lean JSON file of manual and automatic entries.

Each project keeps ``journal.json`` next to its settings file::

    {"version": 1, "entries": [
    {"id":"a3f9c2e1","time":"2026-11-18 10:20:31","author":"lcj","tag":"column.add","title":"site","text":"…","auto":true},
    {"id":"c19e07f3","time":"2026-11-18 10:35:02","author":"lcj","tag":"issue","title":"…","text":"…","ids":["SUB001"]}
    ]}

One entry per line, appended in time order. ``auto`` is written only for
automatic entries; ``ids`` and ``module`` only when set. Automatic entries are
read-only; manual entries may be edited or deleted by anyone.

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
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from core.rating_write_lock import (
    RatingWriteBusyError,
    RatingWriteLockError,
    rating_write_lock,
)
from models.project import Project
from utils.file_utils import FileUtils
from utils.logger import log_warning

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
    "project.clone",
)
# Module settings shown by name when a module changes; other keys are grouped
# as "other settings". ``time`` is bookkeeping and never reported.
_MODULE_FIELDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("label", ("label",)),
    ("rater", ("rater",)),
    ("scores", ("scores",)),
    ("tags", ("tags",)),
    ("commands", ("code", "interper", "commands", "code_exe", "software")),
    ("control", ("control",)),
    ("filter", ("qc_filter", "select_filter")),
)
_MODULE_IGNORED_KEYS = frozenset({"name", "time"})
MAX_VALUE_LENGTH = 500
MANUAL_TAGS: tuple[str, ...] = ("note", "issue", "meeting", "change")
MAX_TITLE_LENGTH = 200
MAX_TEXT_LENGTH = 20_000
MAX_AUTHOR_LENGTH = 64
MAX_RELATED_IDS = 200
MAX_LISTED_IDENTITIES = 20
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"

_TAG_RE = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)?")
_ID_RE = re.compile(r"[0-9a-f]{8}")
_TIME_RE = re.compile(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}")
_KNOWN_KEYS = ("id", "time", "author", "tag", "title", "text", "auto", "ids", "module")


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
        )

    def matches(self, query: str) -> bool:
        """Case-insensitive search over the visible fields."""

        needle = str(query or "").strip().casefold()
        if not needle:
            return True
        haystack = "\n".join(
            (self.title, self.text, self.author, self.module, *self.ids)
        ).casefold()
        return needle in haystack


# Automatic entries are written in the interface language active at the time,
# exactly as a person would have written them. Core keeps its own small
# catalogue so it stays independent of the Qt translation layer.
_AUTO_TEXT: Mapping[str, Mapping[str, str]] = {
    "zh_CN": {
        "sep": "、",
        "import.source": "来源：{source}",
        "import.mode.replace": "方式：替换现有名单",
        "import.mode.append": "方式：追加行；冲突处理：{policy}",
        "import.mode.merge_columns": "方式：合并列；冲突处理：{policy}",
        "policy.deduplicate": "去除重复",
        "policy.replace": "用导入行替换",
        "policy.preserve": "保留已有值",
        "policy.update": "用导入值更新",
        "import.rows": "行数：{before} → {after}（导入 {incoming}，新增 {new}，匹配 {matching}）",
        "import.new_columns": "新增列：{names}",
        "import.steps": "临时区步骤：",
        "import.match": "匹配：按 {column}",
        "import.match_join": "匹配：按 {pairs}（名单列 = 导入表列；没对上的行不写入）",
        "import.match_pair": "{list} = {draft}",
        "import.match_rules": "（{rules}）",
        "import.rule.trim": "忽略首尾空格",
        "import.rule.case": "忽略大小写",
        "import.ignored": "没匹配上的 {count} 行未写入",
        "import.written_columns": "写入的列：{names}",
        "import.changed": "更新了已有值：{columns}",
        "import.changed_column": "{column} {count} 处",
        "column.formula": "公式：{expression}",
        "column.formula_results": "公式（引用评分结果）：{expression}",
        "column.overwrite": "覆盖了已有的同名列",
        "scope.blank": "只计算了筛选出的 {count} 行（共 {total} 行），其余行留空",
        "scope.kept": "只重新计算了筛选出的 {count} 行（共 {total} 行），其余行保留原值",
        "scope.python": "只对筛选出的 {count} 行运行（共 {total} 行）；其余行：新增的列留空，修改的列保留原值",
        "scope.assign_blank": "只分配了筛选出的 {count} 行（共 {total} 行），其余行留空",
        "scope.assign_kept": "只重新分配了筛选出的 {count} 行（共 {total} 行），其余行保留原来的分配，均衡时计入了它们已分到的数量",
        "assign.raters": "评分者分配：{names}，每条 {per_item} 人",
        "assign.seed": "随机种子 {seed}",
        "assign.no_seed": "随机（未设种子，不能重现）",
        "assign.strata": "按 {column} 分层",
        "assign.join": "；",
        "column.delete": "删除 {count} 列：{names}",
        "row.title": "{count} 行",
        "row.list": "easyqcid：{names}",
        "row.list_more": "easyqcid（前 {shown} 个）：{names} …",
        "python.title": "Python：{names}",
        "python.added": "新增列：{names}",
        "python.modified": "修改列：{names}",
        "python.code": "代码：",
        "constant.value": "值：{value}",
        "constant.change": "值：{old} → {new}",
        "constant.rename": "改名：{old} → {new}",
        "constant.deleted": "原来的值：{value}",
        "module.label": "显示名称：{label}",
        "module.scores": "评分项：{names}",
        "module.source": "来源：{source}",
        "module.rename": "改名：{old} → {new}",
        "module.changed": "修改了：{fields}",
        "module.field.label": "显示名称",
        "module.field.rater": "质控员",
        "module.field.scores": "评分项",
        "module.field.tags": "标签",
        "module.field.commands": "查看器命令",
        "module.field.control": "查看器设置",
        "module.field.filter": "质控名单筛选",
        "module.field.other": "其他设置",
        "module.filter": "筛选：{description}",
        "module.filter_matches": "匹配 {count} 条",
        "module.filter_cleared": "清除了质控名单筛选，名单包含全部 {count} 条",
        "clone.source": "复制自：{source}",
        "clone.constants": "常量：{names}",
        "clone.modules": "质控模块：{names}",
        "clone.subjects.none": "质控总名单：不复制",
        "clone.subjects.columns": "质控总名单：只复制列结构",
        "clone.subjects.full": "质控总名单：完整复制",
        "clone.tables": "其他表格：{names}",
        "clone.ratings": "评分结果：{names}",
        "clone.settings": "其他项目设置：复制",
        "none": "无",
        "export.title": "工作日志 · {project}",
        "export.meta": "导出时间：{time} · 共 {count} 条",
        "export.author": "记录人：{author}",
        "export.ids": "关联条目：{ids}",
        "export.module": "模块：{module}",
        "export.auto": "自动记录",
    },
    "en": {
        "sep": ", ",
        "import.source": "Source: {source}",
        "import.mode.replace": "Mode: replace the current list",
        "import.mode.append": "Mode: append rows; conflicts: {policy}",
        "import.mode.merge_columns": "Mode: merge columns; conflicts: {policy}",
        "policy.deduplicate": "skip duplicates",
        "policy.replace": "replace with imported rows",
        "policy.preserve": "keep existing values",
        "policy.update": "update with imported values",
        "import.rows": "Rows: {before} → {after} (imported {incoming}, new {new}, matched {matching})",
        "import.new_columns": "New columns: {names}",
        "import.steps": "Staging steps:",
        "import.match": "Matched by {column}",
        "import.match_join": "Matched by {pairs} (list column = imported column; unmatched rows not written)",
        "import.match_pair": "{list} = {draft}",
        "import.match_rules": " ({rules})",
        "import.rule.trim": "ignoring surrounding spaces",
        "import.rule.case": "ignoring case",
        "import.ignored": "{count} unmatched rows not written",
        "import.written_columns": "Columns written: {names}",
        "import.changed": "Updated existing values: {columns}",
        "import.changed_column": "{column} {count} cells",
        "column.formula": "Formula: {expression}",
        "column.formula_results": "Formula (uses rating results): {expression}",
        "column.overwrite": "Replaced the existing column of the same name",
        "scope.blank": "Computed only the {count} filtered rows (of {total}); the other rows were left blank",
        "scope.kept": "Recomputed only the {count} filtered rows (of {total}); the other rows kept their values",
        "scope.python": "Ran on the {count} filtered rows only (of {total}); other rows: new columns left blank, changed columns kept their values",
        "scope.assign_blank": "Assigned only the {count} filtered rows (of {total}); the other rows were left blank",
        "scope.assign_kept": "Reassigned only the {count} filtered rows (of {total}); the other rows kept their raters, and what they were given counted towards the balance",
        "assign.raters": "Rater assignment: {names}, {per_item} per row",
        "assign.seed": "random seed {seed}",
        "assign.no_seed": "random (no seed, cannot be repeated)",
        "assign.strata": "balanced within {column}",
        "assign.join": "; ",
        "column.delete": "Deleted {count} columns: {names}",
        "row.title": "{count} rows",
        "row.list": "easyqcid: {names}",
        "row.list_more": "easyqcid (first {shown}): {names} …",
        "python.title": "Python: {names}",
        "python.added": "New columns: {names}",
        "python.modified": "Changed columns: {names}",
        "python.code": "Code:",
        "constant.value": "Value: {value}",
        "constant.change": "Value: {old} → {new}",
        "constant.rename": "Renamed: {old} → {new}",
        "constant.deleted": "Previous value: {value}",
        "module.label": "Display name: {label}",
        "module.scores": "Scores: {names}",
        "module.source": "Source: {source}",
        "module.rename": "Renamed: {old} → {new}",
        "module.changed": "Changed: {fields}",
        "module.field.label": "display name",
        "module.field.rater": "raters",
        "module.field.scores": "scores",
        "module.field.tags": "tags",
        "module.field.commands": "viewer commands",
        "module.field.control": "viewer settings",
        "module.field.filter": "QC list filter",
        "module.field.other": "other settings",
        "module.filter": "Filter: {description}",
        "module.filter_matches": "{count} matches",
        "module.filter_cleared": "Cleared the QC list filter; the list has all {count} entries",
        "clone.source": "Copied from: {source}",
        "clone.constants": "Constants: {names}",
        "clone.modules": "QC modules: {names}",
        "clone.subjects.none": "QC list: not copied",
        "clone.subjects.columns": "QC list: columns only",
        "clone.subjects.full": "QC list: full copy",
        "clone.tables": "Other tables: {names}",
        "clone.ratings": "Rating results: {names}",
        "clone.settings": "Other project settings: copied",
        "none": "none",
        "export.title": "Work journal · {project}",
        "export.meta": "Exported {time} · {count} entries",
        "export.author": "Author: {author}",
        "export.ids": "Related entries: {ids}",
        "export.module": "Module: {module}",
        "export.auto": "Automatic entry",
    },
}


class JournalService:
    """Read and write one project's ``journal.json``."""

    def __init__(
        self,
        *,
        author: str | None = None,
        language: str = "zh_CN",
        clock: Callable[[], datetime] | None = None,
        lock_timeout: float = 3.0,
        on_auto_error: Callable[[str], None] | None = None,
    ) -> None:
        self._author = default_author()
        self.author = author or ""
        self._language = "zh_CN"
        self.language = language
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
    def language(self) -> str:
        return self._language

    @language.setter
    def language(self, value: str) -> None:
        self._language = value if value in _AUTO_TEXT else "zh_CN"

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
        except OSError as exc:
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
            raise JournalError("自动记录不能修改，可以另写一条记录补充说明")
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
            clean_text = self._clean_text(text)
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
                log_warning(f"工作日志自动记录失败: {message}", "JournalService")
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
                log_warning(f"工作日志自动记录失败的情况没有报给界面: {exc}", "JournalService")
            except Exception:  # pragma: no cover - logging must not raise either
                pass

    # ---------------------------------------------------------- automatic texts
    def _t(self, key: str, **values: Any) -> str:
        return _AUTO_TEXT[self._language][key].format(**values)

    def _names(self, names: Sequence[str]) -> str:
        return self._t("sep").join(str(name) for name in names)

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
    ) -> JournalEntry | None:
        tag = (
            "table.create"
            if created
            else "table.replace"
            if mode == "replace"
            else "table.merge"
        )
        lines: list[str] = []
        if source_detail:
            lines.append(self._t("import.source", source=source_detail))
        if mode == "replace" or conflict_policy is None:
            lines.append(self._t("import.mode.replace"))
        else:
            lines.append(
                self._t(
                    f"import.mode.{mode}",
                    policy=self._t(f"policy.{conflict_policy}"),
                )
            )
        lines.append(
            self._t(
                "import.rows",
                before=f"{before_rows:,}",
                after=f"{after_rows:,}",
                incoming=f"{incoming_rows:,}",
                new=f"{new_rows:,}",
                matching=f"{matching_rows:,}",
            )
        )
        if key_column is not None and mode != "replace" and not created:
            rules = [
                self._t(name)
                for name, enabled in (("import.rule.trim", trim), ("import.rule.case", ignore_case))
                if enabled
            ]
            text = (
                self._t(
                    "import.match_join",
                    pairs=self._names(
                        [self._t("import.match_pair", list=left, draft=right) for left, right in join]
                    ),
                )
                if join
                else self._t("import.match", column=key_column)
            )
            if rules:
                text += self._t("import.match_rules", rules=self._names(rules))
            lines.append(text)
        if ignored_rows:
            lines.append(self._t("import.ignored", count=f"{ignored_rows:,}"))
        if written_columns is not None:
            lines.append(
                self._t(
                    "import.written_columns",
                    names=self._names(written_columns) or self._t("none"),
                )
            )
        if new_columns:
            lines.append(self._t("import.new_columns", names=self._names(new_columns)))
        if changed:
            lines.append(
                self._t(
                    "import.changed",
                    columns=self._names(
                        [self._t("import.changed_column", column=name, count=f"{count:,}")
                         for name, count in changed]
                    ),
                )
            )
        clean_steps = [str(step or "").strip() for step in steps if _single_line(step)]
        if clean_steps:
            lines.append(self._t("import.steps"))
            for index, step in enumerate(clean_steps, 1):
                first, *rest = step.splitlines()
                lines.append(f"{index}. {_single_line(first)}")
                lines.extend(f"   {line.rstrip()}" for line in rest if line.strip())
        return self.record(project, tag, source, "\n".join(lines))

    def record_column_formula(
        self,
        project: Project | None,
        name: str,
        expression: str,
        *,
        uses_results: bool = False,
        overwrite: bool = False,
        scope: tuple[int, int] | None = None,
    ) -> JournalEntry | None:
        """Record one formula column; ``scope`` is (computed rows, all rows)."""

        key = "column.formula_results" if uses_results else "column.formula"
        lines = [self._t(key, expression=expression)]
        if overwrite:
            lines.append(self._t("column.overwrite"))
        if scope is not None:
            lines.append(self._scope_text("scope.kept" if overwrite else "scope.blank", scope))
        return self.record(project, "column.add", name, "\n".join(lines))

    def _scope_text(self, key: str, scope: tuple[int, int]) -> str:
        count, total = scope
        return self._t(key, count=f"{int(count):,}", total=f"{int(total):,}")

    def record_python_run(
        self,
        project: Project | None,
        code: str,
        *,
        added: Sequence[str] = (),
        modified: Sequence[str] = (),
        scope: tuple[int, int] | None = None,
    ) -> JournalEntry | None:
        """Record one Python-window write: which columns changed and the code.

        ``scope`` is (rows the script saw, all rows) when only the filtered
        rows were run.
        """

        names = [*added, *modified]
        lines: list[str] = []
        if added:
            lines.append(self._t("python.added", names=self._names(added)))
        if modified:
            lines.append(self._t("python.modified", names=self._names(modified)))
        if scope is not None:
            lines.append(self._scope_text("scope.python", scope))
        lines.append(self._t("python.code"))
        body = str(code).strip()
        room = MAX_TEXT_LENGTH - len("\n".join(lines)) - 2
        if len(body) > room:
            body = body[: max(room - 2, 0)].rstrip() + " …"
        lines.append(body)
        return self.record(
            project,
            "python.run",
            self._t("python.title", names=self._names(names)),
            "\n".join(lines),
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
    ) -> JournalEntry | None:
        """Record a rater-assignment column with what is needed to repeat it."""

        lines = [self._t("assign.raters", names=self._names(raters), per_item=per_item)]
        details = [
            self._t("assign.no_seed") if seed is None else self._t("assign.seed", seed=seed)
        ]
        if strata:
            details.append(self._t("assign.strata", column=strata))
        lines.append(self._t("assign.join").join(details))
        if overwrite:
            lines.append(self._t("column.overwrite"))
        if scope is not None:
            key = "scope.assign_kept" if overwrite else "scope.assign_blank"
            lines.append(self._scope_text(key, scope))
        return self.record(project, "column.add", name, "\n".join(lines))

    def record_column_delete(
        self,
        project: Project | None,
        names: Sequence[str],
    ) -> JournalEntry | None:
        text = self._t("column.delete", count=f"{len(names):,}", names=self._names(names))
        return self.record(project, "column.delete", self._names(names), text)

    def record_column_rename(
        self,
        project: Project | None,
        old: str,
        new: str,
    ) -> JournalEntry | None:
        return self.record(project, "column.rename", f"{old} → {new}", "")

    def record_row_delete(
        self,
        project: Project | None,
        identities: Sequence[str],
    ) -> JournalEntry | None:
        count = len(identities)
        if count <= MAX_LISTED_IDENTITIES:
            text = self._t("row.list", names=self._names(identities))
        else:
            text = self._t(
                "row.list_more",
                shown=MAX_LISTED_IDENTITIES,
                names=self._names(identities[:MAX_LISTED_IDENTITIES]),
            )
        return self.record(project, "row.delete", self._t("row.title", count=f"{count:,}"), text)

    # ------------------------------------------------------- settings changes
    @staticmethod
    def _value(value: Any) -> str:
        """One readable line for a constant value (text unquoted, rest JSON)."""

        if isinstance(value, str):
            text = value
        else:
            try:
                text = json.dumps(value, ensure_ascii=False, sort_keys=True)
            except (TypeError, ValueError):
                text = repr(value)
        text = _single_line(text)
        if len(text) > MAX_VALUE_LENGTH:
            text = text[: MAX_VALUE_LENGTH - 1] + "…"
        return text

    def record_constant_add(self, project: Project | None, name: str, value: Any) -> JournalEntry | None:
        return self.record(project, "constant.add", name, self._t("constant.value", value=self._value(value)))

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
            lines.append(self._t("constant.rename", old=old_name, new=name))
        if old_value != value or type(old_value) is not type(value):
            lines.append(
                self._t("constant.change", old=self._value(old_value), new=self._value(value))
            )
        if not lines:
            return None
        title = name if old_name == name else f"{old_name} → {name}"
        return self.record(project, "constant.change", title, "\n".join(lines))

    def record_constant_delete(self, project: Project | None, name: str, value: Any) -> JournalEntry | None:
        return self.record(
            project, "constant.delete", name, self._t("constant.deleted", value=self._value(value))
        )

    def record_module_add(
        self,
        project: Project | None,
        payload: Mapping[str, Any],
        *,
        source: str = "",
    ) -> JournalEntry | None:
        name = str(payload.get("name", ""))
        lines = [self._t("module.label", label=str(payload.get("label") or name))]
        scores = payload.get("scores")
        if isinstance(scores, Mapping) and scores:
            labels = [
                str(item.get("label") or key) if isinstance(item, Mapping) else str(key)
                for key, item in scores.items()
            ]
            lines.append(self._t("module.scores", names=self._names(labels)))
        if source:
            lines.append(self._t("module.source", source=source))
        return self.record(project, "module.add", name, "\n".join(lines), module=name)

    def record_module_change(
        self,
        project: Project | None,
        before: Mapping[str, Any],
        after: Mapping[str, Any],
    ) -> JournalEntry | None:
        """Record which parts of a module changed; nothing when nothing did."""

        old_name = str(before.get("name", ""))
        name = str(after.get("name", ""))
        changed = {
            key
            for key in set(before) | set(after)
            if key not in _MODULE_IGNORED_KEYS and before.get(key) != after.get(key)
        }
        fields: list[str] = []
        for field, keys in _MODULE_FIELDS:
            if changed & set(keys):
                fields.append(self._t(f"module.field.{field}"))
                changed -= set(keys)
        if changed:
            fields.append(self._t("module.field.other"))
        lines: list[str] = []
        if old_name != name:
            lines.append(self._t("module.rename", old=old_name, new=name))
        if fields:
            lines.append(self._t("module.changed", fields=self._names(fields)))
        if not lines:
            return None
        title = name if old_name == name else f"{old_name} → {name}"
        return self.record(project, "module.change", title, "\n".join(lines), module=name)

    def record_module_filter(
        self,
        project: Project | None,
        name: str,
        *,
        description: str,
        matches: int,
        cleared: bool,
    ) -> JournalEntry | None:
        if cleared:
            text = self._t("module.filter_cleared", count=f"{matches:,}")
        else:
            lines = []
            if _single_line(description):
                lines.append(self._t("module.filter", description=_single_line(description)))
            lines.append(self._t("module.filter_matches", count=f"{matches:,}"))
            text = "\n".join(lines)
        return self.record(project, "module.filter", name, text, module=name)

    def record_module_delete(self, project: Project | None, name: str) -> JournalEntry | None:
        return self.record(project, "module.delete", name, "", module=name)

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

        none = self._t("none")
        lines = [self._t("clone.source", source=source_path or source)]
        lines.append(self._t("clone.constants", names=self._names(constants) or none))
        lines.append(self._t("clone.modules", names=self._names(modules) or none))
        subjects_key = f"clone.subjects.{subjects_mode}"
        if subjects_key in _AUTO_TEXT[self._language]:
            lines.append(self._t(subjects_key))
        if tables:
            lines.append(self._t("clone.tables", names=self._names(tables)))
        if rating_modules:
            lines.append(self._t("clone.ratings", names=self._names(rating_modules)))
        if settings:
            lines.append(self._t("clone.settings"))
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
            "# " + self._t("export.title", project=_markdown_inline(project_name or "EasyQC")),
            "",
            self._t("export.meta", time=self._now(), count=f"{len(entries):,}"),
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
            meta = [self._t("export.author", author=_markdown_inline(entry.author))]
            if entry.ids:
                meta.append(self._t("export.ids", ids=_markdown_inline(self._names(entry.ids))))
            if entry.module:
                meta.append(self._t("export.module", module=_markdown_inline(entry.module)))
            if entry.auto:
                meta.append(self._t("export.auto"))
            out.extend(f"- {item}" for item in meta)
            text = entry.text.strip("\n")
            if not text.strip():
                continue
            out.append("")
            if entry.auto:
                fence = "````" if "```" in text else "```"
                out.extend([f"{fence}text", text, fence])
            else:
                out.extend(_markdown_paragraphs(text))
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
        clean_author = _single_line(author if author is not None else self.author)
        clean_author = clean_author[:MAX_AUTHOR_LENGTH].strip() or self.author
        return {
            "author": clean_author,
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
            FileUtils.atomic_write(self.path(project), _serialize(raw))
        return result

    def _writer_lock(self, project: Project):
        target = Path(project.rating_dir) / ".journal-transaction.json"
        deadline = time.monotonic() + self._lock_timeout
        delay = 0.05
        while True:
            try:
                lock = rating_write_lock(target)
                lock.__enter__()
            except RatingWriteBusyError as exc:
                if time.monotonic() >= deadline:
                    raise JournalBusyError(
                        "项目正被其他程序写入，工作日志暂时无法保存，请稍后再试"
                    ) from exc
                time.sleep(delay)
                delay = min(delay * 2, 0.4)
                continue
            except RatingWriteLockError as exc:
                raise JournalError(f"无法获取项目写锁: {exc}") from exc
            return _HeldLock(lock)


class _HeldLock:
    """Context wrapper around an already-entered lock context manager."""

    def __init__(self, lock) -> None:
        self._lock = lock

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type, exc, traceback) -> bool:
        return bool(self._lock.__exit__(exc_type, exc, traceback))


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
    "JournalConflictError",
    "JournalEntry",
    "JournalError",
    "JournalService",
    "MANUAL_TAGS",
    "default_author",
]
