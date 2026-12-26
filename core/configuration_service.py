"""Transactional project and configuration operations for GUI adapters."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from pathlib import Path
import os
import re
import threading
from typing import Any

import numpy as np
import pandas as pd

from core.assignment import assign_rater_column, check_rater_names, count_assigned
from core.code_executor import CodeExecutorError, validate_module_command_template
from core.command_values import placeholder_names
from core.constant_values import (
    PROJECT_DIR,
    constants_using,
    find_circle,
    rename_reference,
    resolve_constants,
)
from core.event_bus import Event, EventType
from core.formula_parser import FormulaParser
from core.journal_service import JournalService
from core.list_generator import (
    LIST_CODE,
    DEFAULT_SINGLE_COLUMN,
    ListGeneratorError,
    ListGeneratorResult,
    ListGeneratorScript,
    edit_template,
    remove_template,
    run_list_generator,
    templates_from_list,
    upsert_template,
)
from core.module_filter import normalize_module_filter, resolve_module_filter_identities
from core.module_order import ModuleOrder, module_order
from core.module_progress import ModuleProgress
from core.result_column import ResultColumn, parse_result_columns
from core.project_service import (
    ProjectDiskStateConflictError,
    ProjectService,
    ProjectSettingsState,
    ProjectStateConflictError,
)
from core.row_scope import SelectedRows, merge_column, row_mask
from core.rating_identity import (
    RatingIdentityError,
    validate_easyqcid,
    validate_module_name,
    validate_rater,
)
from core.table_service import (
    TABLE_ALL,
    TableService,
    TableSnapshot,
    TableStateConflictError,
)
from core.table_transform import TableTransformEngine, TableTransformError
from core.formula_engine import regex_backtracking_detail
from core.table_type_metadata import (
    decode_table_text,
    keep_integers_with_gaps,
    leading_zero_text_columns,
    require_header_for_every_column,
    table_text_encoding,
)
from core.subject_import import (
    ImportChanges,
    ImportMatchOptions,
    SubjectImportError,
    ignores_unmatched,
    import_changes,
    prepare_import,
    same_value,
)
from core.table_view_service import TableViewError
from models.derived_formula import DerivedColumnFormula
from models.folder_match import FolderMatchRequest
from models.project import Project
from models.qcmodule import (
    QCModule,
    normalize_module_commands,
    ordered_command_groups,
)
from models.table_view_state import (
    FilterExpression,
    TableViewStateContractError,
    filter_expression_from_json_object,
    filter_expression_to_json_object,
)
from utils.file_utils import FileUtils


# The project setting that keeps the columns added to the results table.
RESULT_COLUMNS = "result_columns"


class ConfigurationError(ValueError):
    """Raised when a project configuration candidate is unsafe."""


class ConfigurationDiskConflictError(ConfigurationError):
    """Disk settings diverged before commit; additive flows may reload+retry."""


_CAPTURE_CURRENT_TABLE_REVISION = object()

# Project settings key holding the saved list-generating code (a list of
# {"name", "language", "code", "description"?} objects).


@dataclass(frozen=True)
class ConfigurationSnapshot:
    """Detached values safe to hand from a Core worker to a GUI adapter."""

    projects: tuple[str, ...]
    current_project_name: str
    subjects: pd.DataFrame
    constants: dict[str, Any]
    modules: tuple[QCModule, ...]
    # The associated columns ("结果关联") keyed by ``easyqcid``, which only a
    # context snapshot knows (``ProjectContextSnapshot.association_values``);
    # None when the view was read from settings alone.
    association_values: pd.DataFrame | None = None
    # Entries and ratings per module and the number of ratings; only a context
    # snapshot reads the ratings (``ProjectContextSnapshot.module_progress``).
    module_progress: tuple[ModuleProgress, ...] = ()
    rating_count: int | None = None


@dataclass(frozen=True)
class ProjectListEntry:
    """Detached registered-project metadata for non-mutating GUI previews."""

    name: str
    path: Path
    is_current: bool
    is_most_recent: bool


@dataclass(frozen=True)
class SubjectImportSummary:
    """Stable counts describing one validated subject-list import candidate."""

    mode: str
    conflict_policy: str | None
    current_rows: int
    incoming_rows: int
    result_rows: int
    matching_identities: int
    new_identities: int
    overlapping_columns: tuple[str, ...]
    # Rows left out because they matched no entry (merge, "ignore").
    ignored_rows: int = 0
    # The data columns written when only some were chosen; None means all.
    written_columns: tuple[str, ...] | None = None


def _whole_number_as_integer(value: object) -> object:
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return int(value)
    return value


def _file_text_encoding(path: Path) -> str:
    """The encoding that the byte order mark at the start of ``path`` names.

    Only the first four bytes, the longest mark, are read.
    """

    with path.open("rb") as handle:
        return table_text_encoding(handle.read(4))


class ConfigurationService:
    """Provide typed, atomic operations for project configuration pages."""

    def __init__(
        self,
        project_service: ProjectService,
        table_service: TableService,
        *,
        journal: JournalService | None = None,
    ) -> None:
        self.project_service = project_service
        self.table_service = table_service
        # Optional work journal; master-list changes append automatic entries
        # after the table write succeeds. Recording never raises.
        self.journal = journal

    def projects(self) -> tuple[str, ...]:
        return tuple(self.project_service.list_all())

    def project_entries(self) -> tuple[ProjectListEntry, ...]:
        """Return registered paths and open state without exposing the registry."""

        current_name = (
            self.current_project.name if self.current_project is not None else None
        )
        recent_name = self.project_service.registry.last_project
        return tuple(
            ProjectListEntry(
                name=name,
                path=Path(project.path),
                is_current=name == current_name,
                is_most_recent=name == recent_name,
            )
            for name, project in self.project_service.registry.projects.items()
        )

    @property
    def current_project(self) -> Project | None:
        return self.project_service.current_project

    def create_project(self, name: str, path: str | Path) -> Project:
        project = self.project_service.create(name.strip(), Path(path))
        if self.journal is not None:
            self.journal.record_project_create(project)
        return project

    def import_project(self, path: str | Path, *, notify: bool = True) -> Project:
        self.project_service.import_project_from_dir(path, notify=notify)
        project = self.current_project
        if project is None:
            raise ConfigurationError("Imported project did not become current")
        # A project folder that can only be read is used without a journal entry.
        if self.journal is not None and os.access(project.path, os.W_OK):
            self.journal.record_project_import(project)
        return project

    def load_project(self, name: str, *, notify: bool = True) -> Project:
        return self.project_service.load(name, notify=notify)

    def remove_project(self, name: str) -> None:
        self.project_service.remove(name)

    @staticmethod
    def _import_column_name(value: str) -> str:
        name = str(value).strip()
        if not name or not name.isidentifier():
            raise ConfigurationError(
                f"单列字段名不合法: {name!r}"
                "（只能包含字母、数字和下划线，且不能以数字开头）"
            )
        return name

    @classmethod
    def _normalize_import_frame(
        cls,
        frame: pd.DataFrame,
        *,
        single_column_name: str | None = None,
    ) -> pd.DataFrame:
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("导入草稿必须是 pandas DataFrame")
        if frame.empty:
            raise ConfigurationError("导入数据为空")
        columns = tuple(str(column).strip() for column in frame.columns)
        if any(not column for column in columns):
            raise ConfigurationError("导入数据包含空白字段名")
        if len(set(columns)) != len(columns):
            raise ConfigurationError("导入数据包含重复字段名")
        result = frame.copy(deep=True)
        result.columns = columns
        if len(columns) == 1 and single_column_name is not None:
            result.columns = (cls._import_column_name(single_column_name),)
        return result.reset_index(drop=True)

    def draft_from_folder(
        self,
        path: str | Path,
        column_name: str,
    ) -> pd.DataFrame:
        """Read immediate child-directory names into one detached draft."""

        directory = Path(path)
        if not directory.is_dir():
            raise ConfigurationError(f"导入目录不存在: {directory}")
        name = self._import_column_name(column_name)
        values = sorted(entry.name for entry in directory.iterdir() if entry.is_dir())
        return self._normalize_import_frame(pd.DataFrame({name: values}))

    def draft_from_folder_matches(
        self,
        path: str | Path,
        request: FolderMatchRequest,
    ) -> pd.DataFrame:
        """Discover safe basename matches as a deterministic detached draft."""

        directory = Path(path)
        if not directory.is_dir() or directory.is_symlink():
            raise ConfigurationError(f"导入目录不存在或不可用: {directory}")
        if not isinstance(request, FolderMatchRequest):
            raise ConfigurationError("文件夹匹配请求必须是 FolderMatchRequest")

        compiled_regex: re.Pattern[str] | None = None
        if request.match_kind == "regex":
            try:
                compiled_regex = re.compile(request.pattern)
            except re.error as exc:
                raise ConfigurationError(f"正则表达式无效: {exc}") from exc
            detail = regex_backtracking_detail(request.pattern, compiled_regex.flags)
            if detail:
                raise ConfigurationError(
                    f"正则表达式“{request.pattern}”可能让程序长时间卡住，已拒绝执行：{detail}"
                )

        def name_matches(name: str) -> bool:
            if request.match_kind == "starts_with":
                return name.startswith(request.pattern)
            if request.match_kind == "ends_with":
                return name.endswith(request.pattern)
            if request.match_kind == "contains":
                return request.pattern in name
            if request.match_kind == "wildcard":
                return fnmatchcase(name, request.pattern)
            assert compiled_regex is not None
            return compiled_regex.search(name) is not None

        matches: list[tuple[str, str, str]] = []
        pending: list[tuple[Path, int]] = [(directory, 0)]
        while pending:
            parent, parent_depth = pending.pop()
            try:
                entries = sorted(parent.iterdir(), key=lambda entry: entry.name)
            except OSError as exc:
                raise ConfigurationError(f"无法读取目录 {parent}: {exc}") from exc

            for entry in entries:
                try:
                    if entry.is_symlink():
                        continue
                    is_directory = entry.is_dir()
                    is_file = entry.is_file()
                except OSError as exc:
                    raise ConfigurationError(f"无法读取路径 {entry}: {exc}") from exc

                depth = parent_depth + 1
                in_scope = (
                    request.scope == "all"
                    or (request.scope == "direct" and depth == 1)
                    or (
                        request.scope == "exact"
                        and depth == request.exact_depth
                    )
                )
                target_matches = (
                    request.target_kind == "both"
                    or (request.target_kind == "directory" and is_directory)
                    or (request.target_kind == "file" and is_file)
                )
                relative = entry.relative_to(directory)
                relative_posix = relative.as_posix()
                if in_scope and target_matches and name_matches(entry.name):
                    parent_value = (
                        ""
                        if relative.parent == Path(".")
                        else relative.parent.as_posix()
                    )
                    matches.append((relative_posix, parent_value, entry.name))

                should_descend = is_directory and (
                    request.scope == "all"
                    or (
                        request.scope == "exact"
                        and depth < request.exact_depth
                    )
                )
                if should_descend:
                    pending.append((entry, depth))

        if not matches:
            raise ConfigurationError("没有找到符合条件的匹配项")
        matches.sort(key=lambda item: item[0])
        if request.parent_column is None:
            frame = pd.DataFrame(
                {request.item_column: [item_name for _, _, item_name in matches]}
            )
        else:
            frame = pd.DataFrame(
                {
                    request.parent_column: [
                        parent_value for _, parent_value, _ in matches
                    ],
                    request.item_column: [
                        item_name for _, _, item_name in matches
                    ],
                }
            )
        return self._normalize_import_frame(frame)

    def draft_from_file(
        self,
        path: str | Path,
        single_column_name: str | None = None,
    ) -> pd.DataFrame:
        """Read one supported table/list file into a detached draft."""

        source = Path(path)
        if not source.is_file():
            raise ConfigurationError(f"导入文件不存在: {source}")
        suffix = source.suffix.casefold()
        try:
            if suffix == ".csv":
                frame = self.table_service.read_csv(source)
            elif suffix == ".tsv":
                encoding = _file_text_encoding(source)
                try:
                    frame = pd.read_csv(
                        source,
                        sep="\t",
                        encoding=encoding,
                        converters={"easyqcid": lambda value: value},
                    )
                except UnicodeDecodeError:
                    # Name the first byte that does not decode: pandas reports
                    # a position relative to its chunk, or 0.
                    decode_table_text(source.read_bytes())
                    raise
                require_header_for_every_column(frame)
            elif suffix in {".xlsx", ".xls"}:
                frame = pd.read_excel(
                    source,
                    converters={"easyqcid": lambda value: value},
                )
            elif suffix in {".txt", ".list"}:
                name = self._import_column_name(single_column_name or "")
                _encoding, text = decode_table_text(source.read_bytes())
                if "\t" in text:
                    # A tab means a table saved as text (Excel's “Unicode
                    # text”); it would be read as one column, silently.
                    raise ConfigurationError(
                        "这个文本文件里有制表符，像是一张表；"
                        "请把扩展名改成 .tsv，或另存为 CSV"
                    )
                values = [
                    line.strip()
                    for line in text.splitlines()
                    if line.strip()
                ]
                frame = pd.DataFrame({name: values})
                single_column_name = None
            else:
                raise ConfigurationError(
                    f"不支持的导入文件格式: {suffix or '<none>'}"
                )
            if suffix in {".csv", ".tsv", ".xlsx", ".xls"}:
                frame = self._keep_leading_zero_text(frame, source, suffix)
        except ConfigurationError:
            raise
        except Exception as exc:
            raise ConfigurationError(f"读取导入文件失败: {exc}") from exc
        return self._normalize_import_frame(
            frame,
            single_column_name=(
                single_column_name.strip()
                if single_column_name is not None and single_column_name.strip()
                else None
            ),
        )

    @staticmethod
    def _keep_leading_zero_text(
        frame: pd.DataFrame,
        source: Path,
        suffix: str,
    ) -> pd.DataFrame:
        """Swap number columns written as ``0055``/``007`` for their text.

        Wherever pandas infers a number column it turns ``0055`` into 55. The
        file is read a second time as text to see the written cells: a number
        column with any leading-zero integer in it (an optional sign, ``0``
        and more digits, ``-007`` and ``+007`` included) is replaced whole by
        that text. Missing cells take no part in the decision. Columns pandas
        kept as text or mixed (``1,007,x``) already hold the written zeros
        and are left alone, like every other column.
        """

        numeric = [
            name for name in frame.columns
            if pd.api.types.is_numeric_dtype(frame[name].dtype)
        ]
        if not numeric:
            return frame
        # The first read settled the encoding from the byte order mark; the
        # same mark decides here.
        encoding = _file_text_encoding(source)
        if suffix == ".csv":
            text = pd.read_csv(source, encoding=encoding, dtype=str)
        elif suffix == ".tsv":
            text = pd.read_csv(source, sep="\t", encoding=encoding, dtype=str)
        else:
            # A converter is applied instead of read_excel's own inference,
            # so text cells arrive as written.
            text = pd.read_excel(
                source,
                converters={name: lambda value: value for name in frame.columns},
            )
        for name in leading_zero_text_columns(text.loc[:, numeric]):
            frame[name] = text[name].to_numpy()
        return keep_integers_with_gaps(frame, text)

    def draft_from_text(self, text: str, column_name: str) -> pd.DataFrame:
        """Split direct comma/whitespace text into one detached draft column."""

        name = self._import_column_name(column_name)
        values = [value for value in re.split(r"[,\s]+", str(text).strip()) if value]
        return self._normalize_import_frame(pd.DataFrame({name: values}))

    def draft_from_code(
        self,
        script: ListGeneratorScript,
        single_column_name: str = DEFAULT_SINGLE_COLUMN,
        *,
        constants: dict[str, Any] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> ListGeneratorResult:
        """Run list-generating code and return its result with a checked draft.

        Input: a Python or Shell script, the column name for one-value-per-line
        Shell output and optionally the constants to pass (default: the current
        project's). The code runs in the project folder. Output: the run result;
        when it produced a table, ``result.frame`` is the normalized draft,
        otherwise ``result.error`` says why. Nothing in the project changes.
        """

        if not isinstance(script, ListGeneratorScript):
            raise TypeError("script must be a ListGeneratorScript")
        column = self._import_column_name(single_column_name)
        project = self.current_project
        result = run_list_generator(
            script,
            self.constant_values() if constants is None else constants,
            cwd=project.path if project is not None else None,
            single_column=column,
            cancel_event=cancel_event,
        )
        if not result.ok:
            return result
        try:
            # Merging tables in the code turns integers with gaps into decimals.
            frame = keep_integers_with_gaps(self._normalize_import_frame(result.frame))
        except ConfigurationError as exc:
            return replace(result, error=str(exc), frame=None)
        return replace(result, frame=frame)

    def code_templates(self, kind: str = LIST_CODE) -> tuple[ListGeneratorScript, ...]:
        """The current project's saved code of one kind, e.g. ``LIST_CODE`` (may be empty)."""

        if self.current_project is None:
            return ()
        try:
            return templates_from_list(
                self.project_service.settings.get(kind)
            )
        except ListGeneratorError as exc:
            raise ConfigurationError(f"项目代码模板无效: {exc}") from exc

    def save_code_template(
        self,
        script: ListGeneratorScript,
        *,
        overwrite: bool = False,
        kind: str = LIST_CODE,
    ) -> None:
        """Store ``script`` (named) in project settings; replaces only with ``overwrite``."""

        if not script.name:
            raise ConfigurationError("模板名称不能为空")
        expected, candidate = self._settings_candidate_with_state()
        try:
            stored = upsert_template(
                templates_from_list(candidate.get(kind)),
                script,
                overwrite=overwrite,
            )
        except ListGeneratorError as exc:
            raise ConfigurationError(str(exc)) from exc
        candidate[kind] = stored
        self._commit_settings_candidate(
            candidate, expected, change_event="settings_saved"
        )

    def edit_code_template(
        self, name: str, *, new_name: str, description: str, kind: str = LIST_CODE,
    ) -> None:
        """Change one project template's name and description, not its code."""

        expected, candidate = self._settings_candidate_with_state()
        try:
            candidate[kind] = edit_template(
                templates_from_list(candidate.get(kind)),
                name,
                new_name=new_name,
                description=description,
            )
        except ListGeneratorError as exc:
            raise ConfigurationError(str(exc)) from exc
        self._commit_settings_candidate(
            candidate, expected, change_event="settings_saved"
        )

    def delete_code_template(self, name: str, *, kind: str = LIST_CODE) -> bool:
        """Remove one project template by name; ``False`` when it is not there."""

        expected, candidate = self._settings_candidate_with_state()
        try:
            stored = remove_template(
                templates_from_list(candidate.get(kind)),
                name,
            )
        except ListGeneratorError as exc:
            raise ConfigurationError(str(exc)) from exc
        if stored is None:
            return False
        if stored:
            candidate[kind] = stored
        else:
            candidate.pop(kind, None)
        self._commit_settings_candidate(
            candidate, expected, change_event="settings_saved"
        )
        return True

    def _require_project(self) -> Project:
        project = self.current_project
        if project is None:
            raise ConfigurationError("当前项目未加载")
        return project

    def subjects(self) -> pd.DataFrame:
        table = self.table_service.load_table(self._require_project(), TABLE_ALL)
        return table.copy(deep=True) if table is not None else pd.DataFrame(columns=["easyqcid"])

    def _subjects_snapshot(self) -> TableSnapshot:
        snapshot = self.table_service.load_table_snapshot(
            self._require_project(),
            TABLE_ALL,
        )
        if snapshot.dataframe is not None:
            return snapshot
        return TableSnapshot(
            dataframe=pd.DataFrame(columns=["easyqcid"]),
            revision=snapshot.revision,
        )

    def snapshot(self) -> ConfigurationSnapshot:
        """Read one detached configuration view for UI-thread rendering."""
        project = self.current_project
        subjects = (
            self.validate_subjects(self.subjects())
            if project is not None
            else pd.DataFrame(columns=["easyqcid"])
        )
        return ConfigurationSnapshot(
            projects=self.projects(),
            current_project_name=project.name if project is not None else "",
            subjects=subjects,
            # As written: the pages show and edit this text.
            constants=self.constants(),
            modules=self.modules(),
        )

    def validate_subjects(self, frame: pd.DataFrame) -> pd.DataFrame:
        """Return a detached, identity-safe QC-list candidate.

        All GUI implementations use this public boundary before a candidate
        reaches either session state or durable table storage.
        """

        if not isinstance(frame, pd.DataFrame):
            raise TypeError("质控名单必须是 pandas DataFrame")
        if frame.columns.has_duplicates:
            raise ConfigurationError("质控名单包含重复字段")
        if "easyqcid" not in frame.columns:
            raise ConfigurationError("质控名单缺少 easyqcid")
        result = frame.copy(deep=True)
        if any(
            value is None or (isinstance(value, str) and value == "")
            for value in result["easyqcid"]
        ):
            raise ConfigurationError("质控名单包含空白 easyqcid")
        try:
            identities = tuple(
                validate_easyqcid(value)
                for value in result["easyqcid"]
            )
        except RatingIdentityError as exc:
            raise ConfigurationError(str(exc)) from exc

        duplicates = sorted(
            identity
            for identity, count in Counter(identities).items()
            if count > 1
        )
        if duplicates:
            raise ConfigurationError(f"质控名单包含重复 easyqcid: {duplicates}")

        casefolded: dict[str, str] = {}
        case_collisions: set[tuple[str, str]] = set()
        for identity in identities:
            prior = casefolded.setdefault(identity.casefold(), identity)
            if prior != identity:
                case_collisions.add(tuple(sorted((prior, identity))))
        if case_collisions:
            raise ConfigurationError(
                "质控名单包含 case-only easyqcid 冲突: "
                f"{sorted(case_collisions)}"
            )

        result["easyqcid"] = identities
        dotted = sorted(
            str(column)
            for column in result.columns
            if str(column) != "easyqcid" and "." in str(column)
        )
        if dotted:
            raise ConfigurationError(
                "质控名单普通列名不能包含点号「.」：评分结果列使用 "
                f"模块.评分者.字段 命名，同名列会在结果合并时冲突: {dotted}"
            )
        constant_collisions = sorted(set(map(str, result.columns)) & set(self.constants()))
        if constant_collisions:
            raise ConfigurationError(
                f"质控名单字段与常量冲突: {constant_collisions}"
            )
        return result

    def replace_subjects(
        self,
        frame: pd.DataFrame,
        *,
        notify: bool = True,
        expected_revision: str | None | object = _CAPTURE_CURRENT_TABLE_REVISION,
    ) -> None:
        if expected_revision is _CAPTURE_CURRENT_TABLE_REVISION:
            expected_revision = self._subjects_snapshot().revision
        elif expected_revision is not None and not isinstance(
            expected_revision,
            str,
        ):
            raise TypeError("expected_revision must be a revision string or None")
        validated = self.validate_subjects(frame)
        self._validate_association_list_candidate(validated)
        project = self._require_project()
        self.table_service.save_table(
            project,
            TABLE_ALL,
            validated,
            expected_revision=expected_revision,
        )
        if notify:
            self.publish_subjects_changed()


    def python_session_source(self) -> tuple[pd.DataFrame, str | None]:
        """Return a detached master list plus the revision a write must match."""

        snapshot = self._subjects_snapshot()
        assert snapshot.dataframe is not None
        return snapshot.dataframe.copy(deep=True), snapshot.revision

    def apply_python_changes(
        self,
        frame: pd.DataFrame,
        *,
        code: str,
        added: tuple[str, ...],
        modified: tuple[str, ...],
        expected_revision: str | None,
        notify: bool = True,
        rows: tuple[str, ...] | None = None,
    ) -> tuple[pd.DataFrame, str | None]:
        """Persist one Python-window candidate and journal the code.

        The caller (PythonTableSession) has already limited the candidate to
        added and changed columns; this boundary re-validates identities and
        names and refuses to write over a table that changed since the run.
        ``rows`` are the easyqcids the script saw when it ran on the filtered
        rows only; they are written to the journal.
        """

        if not isinstance(frame, pd.DataFrame):
            raise ConfigurationError("Python 写回内容必须是表格")
        if not added and not modified:
            raise ConfigurationError("没有需要写入的列变化")
        try:
            validated = self.validate_subjects(frame)
            self._validate_association_list_candidate(validated)
        except (TypeError, ValueError) as exc:
            if isinstance(exc, ConfigurationError):
                raise
            raise ConfigurationError(str(exc)) from exc
        project = self._require_project()
        try:
            self.table_service.save_table(
                project,
                TABLE_ALL,
                validated,
                expected_revision=expected_revision,
            )
        except TableStateConflictError as exc:
            raise ConfigurationError(
                "质控总名单在运行后已被修改（例如其他窗口或其他电脑的操作）；"
                "请重新运行 Python 代码后再应用"
            ) from exc
        if self.journal is not None:
            self.journal.record_python_run(
                project,
                code,
                added=tuple(added),
                modified=tuple(modified),
                scope=None if rows is None else (len(rows), len(validated)),
                rows=rows,
            )
        if notify:
            self.publish_subjects_changed()
        return self.python_session_source()

    def delete_subject_rows(
        self,
        easyqcids: tuple[str, ...],
        *,
        notify: bool = True,
    ) -> int:
        """Atomically remove exact identities from the authoritative QC list.

        Input is one nonempty tuple of unique, nonblank ``easyqcid`` strings.
        Output is the number of rows removed. The only side effect is replacing
        ``TABLE_ALL`` and publishing after that save succeeds; rating storage is
        intentionally outside this contract. ``SelectedRows`` also carries the
        condition that chose the rows, for the work journal.
        """

        if not isinstance(easyqcids, tuple):
            raise TypeError("删除名单行必须提供 easyqcid 元组")
        normalized = tuple(
            value.strip() if isinstance(value, str) else ""
            for value in easyqcids
        )
        if not normalized or any(not value for value in normalized):
            raise ConfigurationError("删除名单行必须提供非空 easyqcid")
        if len(set(normalized)) != len(normalized):
            raise ConfigurationError("删除名单行包含重复 easyqcid")
        snapshot = self._subjects_snapshot()
        assert snapshot.dataframe is not None
        frame = self.validate_subjects(snapshot.dataframe)
        available = set(frame["easyqcid"])
        missing = tuple(value for value in normalized if value not in available)
        if missing:
            raise ConfigurationError(f"质控前名单行不存在或已变化: {missing}")
        candidate = frame.loc[~frame["easyqcid"].isin(normalized)].reset_index(
            drop=True
        )
        self.replace_subjects(
            candidate,
            notify=False,
            expected_revision=snapshot.revision,
        )
        if self.journal is not None:
            self.journal.record_row_delete(
                self.current_project,
                SelectedRows(normalized, getattr(easyqcids, "filter", None)),
            )
        if notify:
            self.publish_subjects_changed()
        return len(normalized)

    def delete_subject_columns(
        self,
        columns: tuple[str, ...],
        *,
        notify: bool = True,
    ) -> int:
        """Atomically remove exact ordinary columns from the authoritative list.

        ``easyqcid`` is always protected. The only persistent side effect is the
        validated ``TABLE_ALL`` replacement; no formula or rating data is read
        or changed.
        """

        if not isinstance(columns, tuple):
            raise TypeError("删除名单列必须提供列名元组")
        normalized = tuple(
            value if isinstance(value, str) else ""
            for value in columns
        )
        if not normalized or any(not value for value in normalized):
            raise ConfigurationError("删除名单列必须提供非空列名")
        if len(set(normalized)) != len(normalized):
            raise ConfigurationError("删除名单列包含重复列名")
        if "easyqcid" in normalized:
            raise ConfigurationError("质控前名单不能删除 easyqcid")
        snapshot = self._subjects_snapshot()
        assert snapshot.dataframe is not None
        frame = self.validate_subjects(snapshot.dataframe)
        missing = tuple(value for value in normalized if value not in frame.columns)
        if missing:
            raise ConfigurationError(f"质控前名单列不存在或已变化: {missing}")
        try:
            candidate = TableTransformEngine().drop_columns(
                frame,
                list(normalized),
            )
        except TableTransformError as exc:
            raise ConfigurationError(str(exc)) from exc
        self.replace_subjects(
            candidate,
            notify=False,
            expected_revision=snapshot.revision,
        )
        if self.journal is not None:
            self.journal.record_column_delete(self.current_project, normalized)
        if notify:
            self.publish_subjects_changed()
        return len(normalized)

    def rename_subject_column(
        self, old_name: str, new_name: str, *, notify: bool = True,
    ) -> int:
        """Rename an ordinary master column; never rewrite modules or ratings.

        Preserve values/types/order. Invalid/conflicting names fail before the
        existing revision-checked atomic table write. Return one on success.
        """

        if not isinstance(old_name, str) or not isinstance(new_name, str):
            raise ConfigurationError("列名必须是文本")
        new_name = new_name.strip()
        if not new_name or old_name == new_name:
            raise ConfigurationError("请输入不同的非空新列名")
        if old_name == "easyqcid":
            raise ConfigurationError("质控前名单不能重命名 easyqcid")
        if "." in new_name:
            raise ConfigurationError(
                f"列名不能包含点号「.」（与评分结果列 模块.评分者.字段 命名冲突）: {new_name}"
            )
        snapshot = self._subjects_snapshot()
        assert snapshot.dataframe is not None
        frame = snapshot.dataframe
        if old_name not in frame.columns:
            raise ConfigurationError(f"质控前名单列不存在或已变化: {old_name}")
        if new_name in frame.columns or new_name in self.constants():
            raise ConfigurationError(f"列名与已有列或常量冲突: {new_name}")
        candidate = TableTransformEngine().rename_columns(frame, {old_name: new_name})
        self.replace_subjects(candidate, notify=False, expected_revision=snapshot.revision)
        if self.journal is not None:
            self.journal.record_column_rename(self.current_project, old_name, new_name)
        if notify:
            self.publish_subjects_changed()
        return 1

    def derive_subject_column(
        self,
        request: DerivedColumnFormula,
        *,
        notify: bool = True,
    ) -> str:
        """Calculate and atomically persist one ordinary derived column."""

        if not isinstance(request, DerivedColumnFormula):
            raise ConfigurationError("新增列请求必须是 DerivedColumnFormula")
        column_name = request.name
        snapshot = self._subjects_snapshot()
        assert snapshot.dataframe is not None
        frame = snapshot.dataframe
        if column_name in frame.columns:
            raise ConfigurationError(f"列已存在: {column_name}")
        try:
            frame = TableTransformEngine().derive_column_from_formula(
                frame,
                request,
            )
            frame = self.validate_subjects(frame)
            self._validate_association_list_candidate(frame)
        except (ArithmeticError, TypeError, ValueError) as exc:
            raise ConfigurationError(str(exc)) from exc
        self.table_service.save_table(
            self._require_project(),
            TABLE_ALL,
            frame,
            expected_revision=snapshot.revision,
        )
        if self.journal is not None:
            self.journal.record_column_formula(
                self.current_project,
                column_name,
                request.expression,
            )
        if notify:
            self.publish_subjects_changed()
        return column_name

    def derive_subject_column_from_results(
        self,
        request: DerivedColumnFormula,
        aggregated: pd.DataFrame,
        *,
        overwrite: bool = False,
        notify: bool = True,
        rows: tuple[str, ...] | None = None,
    ) -> str:
        """Persist one derived column whose formula may reference result columns.

        Purpose: extend the master list with a rating-derived snapshot column;
        ``aggregated`` is the wide results frame (one row per subject) rebuilt
        by Core, and only the new column is written back, keyed by ``easyqcid``.
        Input contract: DerivedColumnFormula + aggregated DataFrame containing
        a unique ``easyqcid`` and at least one rating column. ``rows`` (the
        easyqcids a table filter showed) limits the calculation to those
        rows: the formula is evaluated on them only, and the other rows are
        blank in a new column or keep their values in an overwritten one.
        Output contract: the persisted column name.
        Side effects: revision-checked write of ``Table/easyqc_all.csv``.
        Errors: dotted column names, missing rating columns, an existing
        column without ``overwrite``, or formula failures raise
        ConfigurationError without writing.
        Split trigger: rating aggregation and context-revision guards belong
        to ProjectContextService.
        """
        if not isinstance(request, DerivedColumnFormula):
            raise ConfigurationError("新增列请求必须是 DerivedColumnFormula")
        if not isinstance(aggregated, pd.DataFrame):
            raise ConfigurationError("聚合结果帧必须是表格")
        if "easyqcid" not in aggregated.columns:
            raise ConfigurationError("聚合结果帧缺少 easyqcid")
        column_name = request.name
        if "." in column_name:
            raise ConfigurationError(
                f"结果派生列名不能包含点号(.): {column_name!r};点号保留给评分结果列"
            )
        snapshot = self._subjects_snapshot()
        assert snapshot.dataframe is not None
        frame = snapshot.dataframe
        if aggregated["easyqcid"].duplicated().any():
            raise ConfigurationError("聚合结果帧包含重复 easyqcid")
        rating_columns = [
            str(column)
            for column in aggregated.columns
            if str(column) not in frame.columns and str(column) != "easyqcid"
        ]
        if column_name in rating_columns:
            # Replaced here, it would be in the table twice.
            raise ConfigurationError(f"结果表里已有同名的列: {column_name}")
        if column_name in frame.columns and not overwrite:
            raise ConfigurationError(
                f"列已存在: {column_name}(如需以当前评分重新计算并覆盖,请勾选覆盖同名列)"
            )
        merged = frame.merge(
            aggregated.loc[:, ["easyqcid", *rating_columns]],
            on="easyqcid",
            how="left",
            validate="one_to_one",
        )
        if column_name in merged.columns:
            merged = merged.drop(columns=[column_name])
        mask = None
        try:
            if rows is not None:
                mask = row_mask(merged, rows)
                merged = merged.loc[mask]
            derived = TableTransformEngine().derive_column_from_formula(
                merged,
                request,
            )
        except (ArithmeticError, TypeError, ValueError) as exc:
            raise ConfigurationError(str(exc)) from exc
        replaced_existing = column_name in frame.columns
        candidate = frame.copy()
        if mask is None:
            values = derived[column_name].to_numpy()
        else:
            values = merge_column(
                derived[column_name],
                mask,
                base=frame[column_name] if replaced_existing else None,
            ).array
        if column_name in candidate.columns:
            candidate = candidate.drop(columns=[column_name])
        candidate[column_name] = values
        try:
            candidate = self.validate_subjects(candidate)
            self._validate_association_list_candidate(candidate)
        except (ArithmeticError, TypeError, ValueError) as exc:
            raise ConfigurationError(str(exc)) from exc
        self.table_service.save_table(
            self._require_project(),
            TABLE_ALL,
            candidate,
            expected_revision=snapshot.revision,
        )
        if self.journal is not None:
            self.journal.record_column_formula(
                self.current_project,
                column_name,
                request.expression,
                uses_results=bool(
                    set(rating_columns)
                    & set(FormulaParser().parse(request.expression).referenced_columns)
                ),
                overwrite=replaced_existing,
                scope=None if mask is None else (int(mask.sum()), len(frame)),
                rows=rows,
            )
        if notify:
            self.publish_subjects_changed()
        return column_name

    def add_rater_assignment_column(
        self,
        column: str,
        raters: list[str],
        *,
        per_item: int,
        seed: int | None = None,
        strata: str | None = None,
        overwrite: bool = False,
        notify: bool = True,
        rows: tuple[str, ...] | None = None,
    ) -> str:
        """Write one column that names the raters of every list row.

        Each row gets ``per_item`` distinct raters, drawn at random with the
        totals balanced across raters (``core.assignment.assign_rater_column``);
        the cell lists them in rater-list order, e.g. "甲; 乙". Raters then
        filter the list on this column. ``strata`` balances within each value
        of that column as well.

        ``rows`` (the easyqcids a table filter showed) assigns only those
        rows: in a new column the other rows are blank; when ``overwrite``
        replaces an existing column, the other rows keep their raters and
        what they were given counts towards the balance. Persisted through
        the standard subjects chain (validate + revision-checked save) and
        journalled with the settings needed to repeat it.
        """
        name = column.strip() if isinstance(column, str) else ""
        if not name:
            raise ConfigurationError("请输入非空列名")
        if "." in name:
            raise ConfigurationError(
                f"列名不能包含点号「.」（与评分结果列 模块.评分者.字段 命名冲突）: {name}"
            )
        if name == "easyqcid":
            raise ConfigurationError("不能把评分者分配写进 easyqcid")
        try:
            names = check_rater_names(raters)
        except ValueError as exc:
            raise ConfigurationError(str(exc)) from exc
        if not isinstance(per_item, int) or isinstance(per_item, bool) or per_item < 1:
            raise ConfigurationError(f"每条的评分人数必须为不小于1的整数: {per_item!r}")
        if per_item > len(names):
            raise ConfigurationError(
                f"每条的评分人数({per_item})不能超过评分者数({len(names)})"
            )
        snapshot = self._subjects_snapshot()
        frame = snapshot.dataframe
        if frame is None or len(frame) == 0:
            raise ConfigurationError("质控前名单为空，无法分配评分者")
        replaced = name in frame.columns
        if replaced and not overwrite:
            raise ConfigurationError(
                f"列已存在: {name}(勾选“覆盖同名列”可重新分配)"
            )
        mask = None
        try:
            if rows is None:
                values = assign_rater_column(
                    frame, names, per_item, seed=seed, strata=strata
                ).array
            else:
                mask = row_mask(frame, rows)
                prior = (
                    count_assigned(frame.loc[~mask, name], names) if replaced else None
                )
                scoped = assign_rater_column(
                    frame.loc[mask], names, per_item,
                    seed=seed, strata=strata, prior_counts=prior,
                )
                values = merge_column(
                    scoped, mask, base=frame[name] if replaced else None
                ).array
            candidate = frame.copy()
            if replaced:
                candidate = candidate.drop(columns=[name])
            candidate[name] = values
            candidate = self.validate_subjects(candidate)
            self._validate_association_list_candidate(candidate)
        except (ArithmeticError, TypeError, ValueError) as exc:
            if isinstance(exc, ConfigurationError):
                raise
            raise ConfigurationError(str(exc)) from exc
        self.table_service.save_table(
            self._require_project(),
            TABLE_ALL,
            candidate,
            expected_revision=snapshot.revision,
        )
        if self.journal is not None:
            self.journal.record_rater_assignment(
                self.current_project,
                name,
                names,
                per_item=per_item,
                seed=seed,
                strata=strata,
                overwrite=replaced,
                scope=None if mask is None else (int(mask.sum()), len(frame)),
                rows=rows,
            )
        if notify:
            self.publish_subjects_changed()
        return name

    def import_subject_csv(
        self,
        path: str | Path,
        *,
        mode: str = "replace",
        notify: bool = True,
    ) -> None:
        frame = self.table_service.read_csv(path)
        if mode == "replace":
            self.replace_subjects(frame, notify=notify)
        else:
            self.merge_subjects(frame, mode=mode, notify=notify)

    def preview_subject_import(
        self,
        incoming: pd.DataFrame,
        *,
        mode: str,
        conflict_policy: str | None,
        options: ImportMatchOptions | None = None,
    ) -> SubjectImportSummary:
        """Validate one explicit import policy without changing project data."""

        _candidate, summary = self._subject_import_candidate(
            incoming,
            mode=mode,
            conflict_policy=conflict_policy,
            options=options,
        )
        return summary

    def preview_subject_import_changes(
        self,
        incoming: pd.DataFrame,
        *,
        mode: str,
        conflict_policy: str | None,
        options: ImportMatchOptions | None = None,
    ) -> ImportChanges:
        """Existing list values the import would change (nothing is written)."""

        current = self.validate_subjects(self.subjects())
        candidate, _summary = self._subject_import_candidate(
            incoming,
            mode=mode,
            conflict_policy=conflict_policy,
            current=current,
            options=options,
        )
        if mode == "replace":
            return import_changes(current.iloc[0:0], candidate)
        return import_changes(current, candidate)

    def import_subjects(
        self,
        incoming: pd.DataFrame,
        *,
        mode: str,
        conflict_policy: str | None,
        notify: bool = True,
        journal_source: str = "",
        journal_source_detail: str = "",
        journal_steps: tuple[str, ...] = (),
        options: ImportMatchOptions | None = None,
    ) -> SubjectImportSummary:
        """Atomically apply one explicit subject-list import policy.

        Input is one detached table plus a compatible mode/policy pair. Output
        is the validated impact summary. The persistent side effects are one
        ``TABLE_ALL`` replacement, then one automatic work-journal entry that
        carries the optional source description and staging steps (English
        text, like the rest of the journal), then an optional success event.
        """

        snapshot = self._subjects_snapshot()
        assert snapshot.dataframe is not None
        current = snapshot.dataframe
        candidate, summary = self._subject_import_candidate(
            incoming,
            mode=mode,
            conflict_policy=conflict_policy,
            current=current,
            options=options,
        )
        changes = (
            import_changes(current, candidate)
            if mode != "replace" and len(current)
            else None
        )
        self.replace_subjects(
            candidate,
            notify=False,
            expected_revision=snapshot.revision,
        )
        if self.journal is not None:
            kept = set(candidate["easyqcid"].astype("string"))
            self.journal.record_import(
                self.current_project,
                created=len(current) == 0,
                mode=mode,
                conflict_policy=conflict_policy,
                source=journal_source or TABLE_ALL,
                source_detail=journal_source_detail,
                before_rows=summary.current_rows,
                incoming_rows=summary.incoming_rows,
                after_rows=summary.result_rows,
                new_rows=summary.new_identities,
                matching_rows=summary.matching_identities,
                new_columns=tuple(
                    str(column)
                    for column in candidate.columns
                    if column not in current.columns
                ),
                steps=tuple(journal_steps),
                key_column=options.key_column if options is not None else None,
                join=options.join if options is not None else (),
                trim=options.trim if options is not None else False,
                ignore_case=options.ignore_case if options is not None else False,
                ignored_rows=summary.ignored_rows,
                written_columns=summary.written_columns,
                removed_rows=tuple(
                    identity
                    for identity in current["easyqcid"].astype("string")
                    if identity not in kept
                ),
                removed_columns=tuple(
                    str(column)
                    for column in current.columns
                    if column not in candidate.columns
                ),
                changed=tuple(
                    (change.column, change.count) for change in changes.columns
                ) if changes is not None else (),
            )
        if notify:
            self.publish_subjects_changed()
        return summary

    def _subject_import_candidate(
        self,
        incoming: pd.DataFrame,
        *,
        mode: str,
        conflict_policy: str | None,
        current: pd.DataFrame | None = None,
        options: ImportMatchOptions | None = None,
    ) -> tuple[pd.DataFrame, SubjectImportSummary]:
        policies = {
            "replace": {None},
            "append": {"deduplicate", "replace"},
            "merge_columns": {"preserve", "update"},
        }
        if mode not in policies:
            raise ConfigurationError(f"不支持的质控名单导入方式: {mode}")
        if conflict_policy not in policies[mode]:
            raise ConfigurationError(
                f"质控名单导入方式 {mode} 不支持冲突策略: {conflict_policy}"
            )
        current = self.validate_subjects(
            self.subjects() if current is None else current
        )
        ignored_rows = 0
        written_columns: tuple[str, ...] | None = None
        if options is not None:
            try:
                prepared, match = prepare_import(
                    incoming,
                    current["easyqcid"].tolist(),
                    options,
                    mode=mode,
                    list_table=current,
                )
            except SubjectImportError as exc:
                raise ConfigurationError(str(exc)) from exc
            if options.joins_columns:
                # Like a left join: draft rows without a match (or with a
                # blank key) are left out; one row may fill several entries.
                ignored_rows = len(match.skipped)
            elif ignores_unmatched(options, mode):
                ignored_rows = len(match.new)
            if options.columns is not None:
                written_columns = tuple(
                    str(column) for column in prepared.columns if column != "easyqcid"
                )
            incoming = prepared
        incoming = self.validate_subjects(incoming)
        current_ids = current["easyqcid"].tolist()
        incoming_ids = incoming["easyqcid"].tolist()
        current_id_set = set(current_ids)
        matching = tuple(
            identity for identity in incoming_ids if identity in current_id_set
        )
        new_ids = tuple(
            identity for identity in incoming_ids if identity not in current_id_set
        )
        overlapping = tuple(
            str(column)
            for column in incoming.columns
            if column != "easyqcid" and column in current.columns
        )

        if mode == "replace" or (
            current.empty and tuple(current.columns) == ("easyqcid",)
        ):
            candidate = incoming.copy(deep=True)
        elif mode == "append":
            candidate = self._append_subject_import(
                current,
                incoming,
                conflict_policy=str(conflict_policy),
            )
        else:
            candidate = self._merge_subject_import_columns(
                current,
                incoming,
                conflict_policy=str(conflict_policy),
            )
        candidate = self.validate_subjects(candidate)
        summary = SubjectImportSummary(
            mode=mode,
            conflict_policy=conflict_policy,
            current_rows=len(current),
            incoming_rows=len(incoming),
            result_rows=len(candidate),
            matching_identities=len(matching),
            new_identities=len(new_ids),
            overlapping_columns=overlapping,
            ignored_rows=ignored_rows,
            written_columns=written_columns,
        )
        return candidate, summary

    def _append_subject_import(
        self,
        current: pd.DataFrame,
        incoming: pd.DataFrame,
        *,
        conflict_policy: str,
    ) -> pd.DataFrame:
        """Append a column union; replacements touch only supplied columns.

        Inputs are validated lists. Return a detached candidate, without I/O;
        omitted fields retain their values, while explicit nulls replace them.
        """

        columns = [*current.columns, *(c for c in incoming.columns if c not in current.columns)]
        # Object alignment avoids integer-to-float coercion from absent columns,
        # and supports replacing numeric cells with explicit text or nulls.
        aligned = current.reindex(columns=columns, fill_value=pd.NA).astype(object)
        ordered = incoming.reindex(columns=columns, fill_value=pd.NA).astype(object)
        current_ids = current["easyqcid"].tolist()
        current_id_set = set(current_ids)
        new_rows = ordered.loc[~ordered["easyqcid"].isin(current_id_set)]
        if conflict_policy == "deduplicate":
            base = aligned
        else:
            base = aligned.set_index("easyqcid", drop=False)
            replacements = ordered.set_index("easyqcid", drop=False)
            matching = [
                identity
                for identity in current_ids
                if identity in replacements.index
            ]
            if matching:
                base.loc[matching, incoming.columns] = replacements.loc[
                    matching,
                    incoming.columns,
                ].to_numpy()
            base = base.reset_index(drop=True)
        return pd.concat([base, new_rows], ignore_index=True)

    @staticmethod
    def _incoming_value_is_present(value: object) -> bool:
        if value is None or pd.isna(value):
            return False
        return not (isinstance(value, str) and not value.strip())

    def _merge_subject_import_columns(
        self,
        current: pd.DataFrame,
        incoming: pd.DataFrame,
        *,
        conflict_policy: str,
    ) -> pd.DataFrame:
        """Merge columns by identity without ambiguous suffix columns."""

        current_ids = current["easyqcid"].tolist()
        incoming_ids = incoming["easyqcid"].tolist()
        current_id_set = set(current_ids)
        new_ids = [
            identity for identity in incoming_ids if identity not in current_id_set
        ]
        result_ids = [*current_ids, *new_ids]
        current_by_id = current.set_index("easyqcid", drop=False)
        incoming_by_id = incoming.set_index("easyqcid", drop=False)
        output_columns = [
            *current.columns,
            *(
                column
                for column in incoming.columns
                if column not in current.columns
            ),
        ]
        candidate = pd.DataFrame({"easyqcid": result_ids})
        for column in output_columns:
            if column == "easyqcid":
                continue
            values = pd.Series(pd.NA, index=result_ids, dtype="object")
            if column in current_by_id.columns:
                values.loc[current_ids] = current_by_id[column].tolist()
            if column in incoming_by_id.columns:
                if column not in current_by_id.columns:
                    values.loc[incoming_ids] = incoming_by_id[column].tolist()
                else:
                    if new_ids:
                        values.loc[new_ids] = incoming_by_id.loc[
                            new_ids,
                            column,
                        ].tolist()
                    if conflict_policy == "update":
                        matching = [
                            identity
                            for identity in incoming_ids
                            if identity in current_id_set
                        ]
                        updates = incoming_by_id.loc[matching, column]
                        old = current_by_id.loc[matching, column]
                        if pd.api.types.is_integer_dtype(old.dtype):
                            # 5.0 read beside a blank cell is the integer 5.
                            updates = updates.map(_whole_number_as_integer)
                        # A value that is the same but for its type stays as
                        # the list has it, as the preview says.
                        accepted = updates.map(
                            self._incoming_value_is_present
                        ).to_numpy(dtype=bool) & np.fromiter(
                            (
                                not same_value(before, after)
                                for before, after in zip(old.tolist(), updates.tolist())
                            ),
                            dtype=bool,
                            count=len(updates),
                        )
                        accepted_ids = updates.index[accepted].tolist()
                        if accepted_ids:
                            values.loc[accepted_ids] = updates.loc[
                                accepted_ids
                            ].tolist()
            candidate[column] = values.tolist()
        return candidate.loc[:, output_columns]

    def merge_subjects(
        self,
        incoming: pd.DataFrame,
        *,
        mode: str,
        notify: bool = True,
    ) -> None:
        incoming = self.validate_subjects(incoming)
        snapshot = self._subjects_snapshot()
        assert snapshot.dataframe is not None
        current = snapshot.dataframe
        if current.empty and tuple(current.columns) == ("easyqcid",):
            self.replace_subjects(
                incoming,
                notify=notify,
                expected_revision=snapshot.revision,
            )
            return
        if mode == "rows":
            duplicates = set(current["easyqcid"]) & set(incoming["easyqcid"])
            if duplicates:
                raise ConfigurationError(f"质控名单包含重复 easyqcid: {sorted(duplicates)}")
            candidate = self._append_subject_import(current, incoming, conflict_policy="deduplicate")
        elif mode == "columns":
            overlap = sorted((set(current.columns) & set(incoming.columns)) - {"easyqcid"})
            if overlap:
                raise ConfigurationError(f"合并的列与名单中的列重名: {'、'.join(overlap)}")
            candidate = current.merge(incoming, on="easyqcid", how="outer", validate="one_to_one")
        else:
            raise ConfigurationError(f"Unsupported list merge mode: {mode}")
        self.replace_subjects(
            candidate,
            notify=notify,
            expected_revision=snapshot.revision,
        )

    def constants(self) -> dict[str, Any]:
        if self.current_project is None:
            return {}
        return deepcopy(dict(self.project_service.settings.get("constants", {})))

    def constant_values(self) -> dict[str, Any]:
        """What the constants stand for: references worked out, ``project_dir`` included.

        :meth:`constants` is the text as written, for showing and editing it.
        """

        project = self.current_project
        return {} if project is None else resolve_constants(self.constants(), project.path)

    def result_associations(self):
        """Read detached rules; ordinary lists and rating files stay authoritative."""
        from core.result_association import parse_association_rules

        return parse_association_rules(self.project_service.settings.get("result_associations", []))

    def result_columns(self) -> tuple[ResultColumn, ...]:
        """The columns people added to the results table, in order."""

        return parse_result_columns(self.project_service.settings.get(RESULT_COLUMNS, []))

    def save_result_column(
        self, column: ResultColumn | None, *, replacing: ResultColumn | None = None
    ) -> None:
        """Add ``column``, put it in the place of ``replacing``, or (None) remove that.

        One settings write; the caller has checked the column and refreshes the
        pages. ``replacing`` must still be there as it was read.
        """

        expected, candidate = self._settings_candidate_with_state()
        columns = list(parse_result_columns(candidate.get(RESULT_COLUMNS, [])))
        made = () if column is None else (column,)
        if replacing is None:
            columns.extend(made)
        elif replacing in columns:
            place = columns.index(replacing)
            columns[place:place + 1] = made
        else:
            raise ConfigurationError("新增的列已经变了，请重新打开窗口")
        candidate[RESULT_COLUMNS] = [item.to_dict() for item in columns]
        try:
            parse_result_columns(candidate[RESULT_COLUMNS])
        except ValueError as exc:
            raise ConfigurationError(str(exc)) from exc
        self._commit_settings_candidate(
            candidate, expected, change_event="settings_saved", notify=False
        )
        if self.journal is not None:
            self.journal.record_result_column(self.current_project, replacing, column)

    def _validate_association_list_candidate(self, frame: pd.DataFrame) -> None:
        """Protect rule dependencies before a list write, without reading ratings.

        Result columns (``Module.rater.field``) come from ratings, not the
        list, so only the list columns a rule reads must stay. A column that
        is not in the present list either (a project cloned without its list)
        is not lost by this write and does not stop it. A rule that is off
        protects nothing.
        """
        from core.result_association import missing_list_columns

        columns = set(frame.columns)
        for rule in self.result_associations():
            if not rule.enabled:
                continue
            missing = set(missing_list_columns(rule, columns))
            if missing:
                missing &= set(self._subjects_snapshot().dataframe.columns)
            # A discriminated rule makes output + suffix, never the bare name.
            collisions = (
                {name for _, name in rule.fields} & columns
                if not rule.discriminator else set()
            )
            if missing or collisions:
                raise ConfigurationError(
                    f"请先修改结果关联 {rule.name!r}；缺少关联列 {sorted(missing)}，重名列 {sorted(collisions)}"
                )

    def save_result_associations(self, payload, *, expected_state=None, notify=True) -> None:
        """Validate one complete rule set before an optimistic atomic settings write.

        Input is rule JSON or typed rules. Output is a persisted rule set; no
        ordinary columns or rating files are changed. Invalid/stale candidates
        raise and preserve previous settings.
        """
        from core.rating_service import RatingService
        from core.result_association import (
            association_table,
            parse_association_rules,
            project_associations,
        )

        self._require_project()
        expected = expected_state or self.capture_settings_state()
        candidate = deepcopy(expected.settings)
        serialized = [item.to_dict() if hasattr(item, "to_dict") else item for item in payload]
        rules = parse_association_rules(serialized)
        project = self.current_project
        if project.name != expected.project_name or project.path != expected.project_path:
            raise ConfigurationError("项目内容在保存关联之前变了，请刷新后再保存")
        subjects = self.subjects()
        state = RatingService(project).load_state(subjects)
        # Unknown list columns, filters, output collisions and targets that
        # would take several sources (many-to-one) fail here.
        try:
            projection = project_associations(
                association_table(subjects, state.qctable), state.ratings, rules, strict=True,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(str(exc)) from exc
        reserved = set(state.qctable.columns) | {"module_name", "rater", "notes", "time"}
        collision = (set(projection.columns.columns) - {"easyqcid"}) & reserved
        if collision:
            raise ConfigurationError(f"关联列与现有结果列重名: {sorted(collision)}")
        # Module code reads associated columns and constants as one set of
        # names: a name on both sides would stop every viewer launch.
        with_constants = (set(projection.columns.columns) - {"easyqcid"}) & set(
            expected.settings.get("constants") or {}
        )
        if with_constants:
            raise ConfigurationError(f"关联列与常量重名: {sorted(with_constants)}")
        candidate["result_associations"] = [rule.to_dict() for rule in rules]
        self.project_service.commit_settings(
            candidate, expected_state=expected, change_event="settings_saved", notify=notify,
        )
        if self.journal is not None:
            try:
                previous = parse_association_rules(
                    expected.settings.get("result_associations") or []
                )
            except (TypeError, ValueError):
                previous = ()  # unreadable old rules: every rule is reported as added
            self.journal.record_association_change(project, previous, rules)

    def _settings_candidate_with_state(
        self,
    ) -> tuple[ProjectSettingsState, dict[str, Any]]:
        """One settings candidate together with the state it was copied from.

        候选与状态取自同一时刻。提交时把这份状态作为 ``expected_state`` 传给
        ``commit_settings``：候选构建之后才在内存里落地的别的写入，不会被这次
        提交写回旧值，而是报错，由用户重试。
        """

        self._require_project()
        expected = self.capture_settings_state()
        return expected, deepcopy(expected.settings)

    def _commit_settings_candidate(
        self,
        candidate: dict[str, Any],
        expected: ProjectSettingsState,
        *,
        change_event: str = "modules_changed",
        notify: bool = True,
    ) -> None:
        """Commit ``candidate`` against the ``expected`` state it was copied from.

        内存里的设置在候选构建之后变过时报 ``ConfigurationError``，与
        ``save_module_filter`` 一致；磁盘冲突原样抛出，由各调用方按自己的
        重试约定处理。
        """

        try:
            self.project_service.commit_settings(
                candidate,
                change_event=change_event,
                notify=notify,
                expected_state=expected,
            )
        except ProjectDiskStateConflictError:
            raise
        except ProjectStateConflictError as exc:
            raise ConfigurationError(str(exc)) from exc

    def capture_settings_state(self) -> ProjectSettingsState:
        """Capture the project/settings authority for one background write."""

        try:
            return self.project_service.capture_settings_state()
        except ValueError as exc:
            raise ConfigurationError(str(exc)) from exc

    @staticmethod
    def _constant_name(name: str) -> str:
        normalized = name.strip()
        if not normalized or not normalized.isidentifier():
            raise ConfigurationError(f"常量名不合法: {normalized!r}")
        return normalized

    @staticmethod
    def _refuse_reserved_constant(name: str) -> None:
        if name == PROJECT_DIR:
            raise ConfigurationError(
                f"{PROJECT_DIR} 是软件自带的名字，代表项目所在的文件夹，不能再添加"
            )

    @staticmethod
    def _refuse_constant_circle(constants: Mapping[str, Any], name: str) -> None:
        """Refuse a constant that, directly or not, is built on itself."""

        circle = find_circle(constants)
        if name in circle:
            raise ConfigurationError(f"常量互相引用成了一圈，算不出值：{' → '.join(circle)}")

    def add_constant(self, name: str, value: Any) -> None:
        """Add one absent project constant through the settings transaction.

        ``name`` must be a Python identifier not already owned by either the
        project constants or current master-list columns. The only side effect
        is one settings commit; rejected candidates do not mutate the project.
        External disk writes are healed once via reload+retry, same as modules.
        """

        normalized = self._constant_name(name)
        self._refuse_reserved_constant(normalized)
        for retried in (False, True):
            expected, candidate = self._settings_candidate_with_state()
            constants = candidate.setdefault("constants", {})
            if normalized in constants:
                raise ConfigurationError(
                    f"常量已存在: {normalized}"
                )
            if normalized in set(map(str, self.subjects().columns)):
                raise ConfigurationError(
                    f"常量与名单中的列重名: {normalized}"
                )
            constants[normalized] = value
            self._refuse_constant_circle(constants, normalized)
            try:
                self._commit_settings_candidate(candidate, expected)
            except ProjectDiskStateConflictError as exc:
                if retried:
                    raise ConfigurationDiskConflictError(str(exc)) from exc
                self.project_service.reload_settings()
                continue
            if self.journal is not None:
                self.journal.record_constant_add(self.current_project, normalized, value)
            return

    def update_constant(
        self,
        old_name: str,
        name: str,
        value: Any,
    ) -> None:
        """Update or rename one existing project constant atomically.

        Renaming also renames it in the text of the other constants.
        """

        source_name = old_name.strip()
        normalized = self._constant_name(name)
        expected, candidate = self._settings_candidate_with_state()
        constants = candidate.setdefault("constants", {})
        if source_name not in constants:
            raise ConfigurationError(f"常量不存在: {source_name}")
        old_value = deepcopy(constants[source_name])
        renamed: list[tuple[str, Any, Any]] = []
        if normalized != source_name:
            self._refuse_reserved_constant(normalized)
            if normalized in constants:
                raise ConfigurationError(
                    f"常量已存在: {normalized}"
                )
            if normalized in set(map(str, self.subjects().columns)):
                raise ConfigurationError(
                    f"常量与名单中的列重名: {normalized}"
                )
            for other in constants_using(source_name, constants):
                before = constants[other]
                constants[other] = rename_reference(before, source_name, normalized)
                renamed.append((other, before, constants[other]))
            # In the same place, so that the page keeps its order.
            items = [
                (normalized if key == source_name else key, item)
                for key, item in constants.items()
            ]
            constants.clear()
            constants.update(items)
        constants[normalized] = value
        self._refuse_constant_circle(constants, normalized)
        self._commit_settings_candidate(candidate, expected)
        if self.journal is not None:
            self.journal.record_constant_change(
                self.current_project, source_name, normalized, old_value, value
            )
            for other, before, after in renamed:
                self.journal.record_constant_change(
                    self.current_project, other, other, before, after
                )

    def set_constant(
        self,
        name: str,
        value: Any,
        *,
        old_name: str | None = None,
    ) -> None:
        """Compatibility upsert; new callers should choose add or update."""

        normalized = self._constant_name(name)
        source_name = old_name.strip() if old_name is not None else normalized
        if source_name in self.constants():
            self.update_constant(source_name, normalized, value)
        else:
            self.add_constant(normalized, value)

    def move_constant(self, name: str, position: int) -> bool:
        """Put one constant at ``position`` (0 is first); ``False`` if it is there.

        Only the order on the page and in menus changes, never a value, so
        nothing else has to be read again and the work journal has no entry.
        """

        expected, candidate = self._settings_candidate_with_state()
        constants = candidate.setdefault("constants", {})
        if name not in constants:
            raise ConfigurationError(f"常量不存在: {name}")
        items = list(constants.items())
        index = list(constants).index(name)
        target = max(0, min(len(items) - 1, int(position)))
        if target == index:
            return False
        items.insert(target, items.pop(index))
        constants.clear()
        constants.update(items)
        self._commit_settings_candidate(
            candidate, expected, change_event="settings_saved"
        )
        return True

    def delete_constant(self, name: str) -> bool:
        expected, candidate = self._settings_candidate_with_state()
        constants = candidate.setdefault("constants", {})
        if name not in constants:
            return False
        old_value = constants.pop(name)
        self._commit_settings_candidate(candidate, expected)
        if self.journal is not None:
            self.journal.record_constant_delete(self.current_project, name, old_value)
        return True

    def modules(self) -> tuple[QCModule, ...]:
        if self.current_project is None:
            return ()
        modules = self.project_service.settings.get("qcmodule", {})
        return tuple(
            QCModule.from_legacy_dict(payload)
            for _, payload in sorted(modules.items(), key=lambda item: int(item[0]))
        )

    def modules_that_lose_columns(self, columns) -> dict[str, tuple[str, ...]]:
        """What a new list with only ``columns`` would take away from modules.

        For every module, the columns of the present list that its filter, its
        order or its commands use and the new list does not have.
        """

        from core.result_association import filter_columns

        lost = {str(name) for name in self._subjects_snapshot().dataframe.columns}
        lost -= {str(name) for name in columns}
        losing = {}
        for module in self.modules():
            used = filter_columns(module.qc_filter)
            used.update(module_order({"qc_order": module.qc_order}).columns() or ())
            groups = module.commands or {}
            for code in (module.code, *(group.code for group in groups.values())):
                used.update(placeholder_names(code or ""))
            if used & lost:
                losing[module.name] = tuple(sorted(used & lost))
        return losing

    @staticmethod
    def _normalized_module_payload(
        module: QCModule | dict[str, Any],
        *,
        allow_shell_separators: bool = False,
    ) -> dict[str, Any]:
        """Validate one module candidate and return its canonical payload.

        多命令组在此归一：空白组丢弃；单组折叠回 code/interper（与旧格式
        字节级同构，不写新键）；≥2 组保留原键 commands 并以首组模式回填
        interper。命令校验逐组进行，失败信息带「命令组 N」序号。
        """

        try:
            typed = (
                deepcopy(module)
                if isinstance(module, QCModule)
                else QCModule.from_legacy_dict(deepcopy(module))
            )
            validate_module_name(typed.name)
            if typed.rater is not None and typed.rater != "":
                validate_rater(typed.rater)
        except (RatingIdentityError, ValueError) as exc:
            raise ConfigurationError(str(exc)) from exc
        if typed.commands:
            for group in ordered_command_groups(typed.commands):
                if not isinstance(group.code, str):
                    raise ConfigurationError(
                        "module command group code must be a string"
                    )
        normalize_module_commands(typed)
        try:
            if typed.commands:
                for index, group in enumerate(
                    ordered_command_groups(typed.commands), start=1
                ):
                    try:
                        validate_module_command_template(
                            group.code,
                            group.interper,
                            allow_shell_separators=allow_shell_separators,
                        )
                    except CodeExecutorError as exc:
                        raise ConfigurationError(
                            f"命令组 {index}: {exc}"
                        ) from exc
            else:
                validate_module_command_template(
                    typed.code or "",
                    typed.interper,
                    allow_shell_separators=allow_shell_separators,
                )
        except (RatingIdentityError, CodeExecutorError) as exc:
            raise ConfigurationError(str(exc)) from exc
        typed.easyqcid = None
        typed.time = None
        typed.notes = None
        typed.code_exe = None
        for score in typed.scores.values():
            score.value = None
        for tag in typed.tags.values():
            tag.value = False
        return typed.to_legacy_dict()

    def _commit_module_payloads(
        self,
        payloads: list[dict[str, Any]],
        *,
        notify: bool = True,
        expected_state: ProjectSettingsState,
    ) -> None:
        """Replace the module catalog in a candidate copied from ``expected_state``.

        调用方必须在读取模块列表之前抓这份状态：候选是在它的基础上构建的，
        提交时内存比对才会发现“读完列表之后才落地的别的写入”。
        """

        names = [str(payload.get("name", "")) for payload in payloads]
        if len({name.casefold() for name in names}) != len(names):
            raise ConfigurationError("模块名重复")
        candidate = deepcopy(expected_state.settings)
        candidate["qcmodule"] = {
            str(index): deepcopy(payload)
            for index, payload in enumerate(payloads, start=1)
        }
        try:
            self.project_service.commit_settings(
                candidate, notify=notify, expected_state=expected_state
            )
        except ProjectDiskStateConflictError as exc:
            raise ConfigurationDiskConflictError(str(exc)) from exc
        except ValueError as exc:
            raise ConfigurationError(str(exc)) from exc

    def _append_module_with_disk_reload(
        self,
        normalized: dict[str, Any],
        *,
        index: int | None,
        notify: bool,
        journal_source: str = "",
    ) -> None:
        """Append one normalized module; heal one external disk write and retry.

        外部进程改写项目设置后，追加类写入（新建/导入/从模板添加/另存为
        新模块）先重读磁盘再重试一次：重复名检查与乐观锁都在最新状态上
        重跑，外部改动原样保留；第二次仍冲突则保持响亮报错。
        """

        for retried in (False, True):
            expected = self.capture_settings_state()
            modules = self.modules()
            name = str(normalized["name"])
            if any(
                module.name.casefold() == name.casefold()
                for module in modules
            ):
                raise ConfigurationError(f"模块已存在: {name}")
            payloads = [module.to_legacy_dict() for module in modules]
            position = (
                len(payloads)
                if index is None
                else max(0, min(len(payloads), int(index)))
            )
            payloads.insert(position, normalized)
            try:
                self._commit_module_payloads(
                    payloads, notify=notify, expected_state=expected
                )
            except ConfigurationDiskConflictError:
                if retried:
                    raise
                self.project_service.reload_settings()
                continue
            if self.journal is not None:
                self.journal.record_module_add(
                    self.current_project, normalized, source=journal_source
                )
            return
        raise AssertionError("module append must return or raise within retries")

    def add_module(self, name: str, label: str, *, index: int | None = None) -> None:
        name = name.strip()
        module = self.project_service.default_module(name, label.strip() or name)
        self._append_module_with_disk_reload(
            self._normalized_module_payload(module),
            index=index,
            notify=True,
        )

    def create_module(
        self,
        module: QCModule,
        *,
        allow_shell_separators: bool = False,
    ) -> None:
        """Commit a complete new module once; failed validation/writes add nothing."""

        payload = self._normalized_module_payload(
            module,
            allow_shell_separators=allow_shell_separators,
        )
        self._append_module_with_disk_reload(payload, index=None, notify=True)

    def suggest_module_name(self, base: str) -> str | None:
        """Return the first free ``<base>_N`` copy name for duplication."""

        stem = re.sub(r"_\d+$", "", str(base).strip())
        if not stem:
            return None
        taken = {module.name.casefold() for module in self.modules()}
        for index in range(2, 1000):
            suggested = f"{stem}_{index}"
            if suggested.casefold() not in taken:
                return suggested
        return None

    def save_module(
        self,
        module: QCModule | dict[str, Any],
        *,
        original_name: str,
        allow_shell_separators: bool = False,
        notify: bool = True,
        expected_state: ProjectSettingsState | None = None,
    ) -> None:
        """Replace one module. ``notify=False`` skips the change events, for a
        caller that refreshes the views itself (keeping open QC windows).

        调用方若先用 ``self.modules()`` 读过模块、再把读到的那份（或它的改写）
        提交回来，必须把读取之前用 ``capture_settings_state()`` 抓到的状态传成
        ``expected_state``。不传时这里在被调用时才抓状态，读取之后才落地的别的
        写入（例如后台的模块筛选保存）会被这次提交写回旧值。
        """

        payload = self._normalized_module_payload(
            module,
            allow_shell_separators=allow_shell_separators,
        )
        expected = (
            expected_state
            if expected_state is not None
            else self.capture_settings_state()
        )
        payloads = [item.to_legacy_dict() for item in self.modules()]
        index = next(
            (position for position, item in enumerate(payloads) if item.get("name") == original_name),
            None,
        )
        if index is None:
            raise ConfigurationError(f"质控模块不存在: {original_name}")
        before = payloads[index]
        payloads[index] = payload
        self._commit_module_payloads(payloads, notify=notify, expected_state=expected)
        if self.journal is not None:
            self.journal.record_module_change(self.current_project, before, payload)

    def save_module_filter(
        self,
        module_name: str,
        expression: FilterExpression,
        *,
        notify: bool = True,
        filter_subjects: pd.DataFrame | None = None,
        expected_identities: tuple[str, ...] | None = None,
        expected_state: ProjectSettingsState | None = None,
    ) -> tuple[str, ...]:
        """Validate and atomically save only one module's structured filter.

        ``filter_subjects`` is the table the rule is resolved against: the
        complete list plus the project's associated columns
        (``ProjectContextSnapshot.module_table``). The complete list alone when
        omitted, so a rule on an associated column is then refused like any
        unknown column.
        When ``expected_identities`` is supplied, the current complete list
        must still resolve to that exact ordered tuple before settings commit.
        """

        if not isinstance(module_name, str) or not module_name.strip():
            raise ConfigurationError("模块名不能为空")
        name = module_name.strip()
        state = expected_state or self.capture_settings_state()
        if not isinstance(state, ProjectSettingsState):
            raise ConfigurationError(
                "Expected module filter state must be ProjectSettingsState"
            )
        candidate = deepcopy(state.settings)
        modules = candidate.get("qcmodule")
        if not isinstance(modules, dict):
            raise ConfigurationError("qcmodule must be an object")
        matches = [
            payload
            for payload in modules.values()
            if isinstance(payload, dict) and payload.get("name") == name
        ]
        if not matches:
            raise ConfigurationError(f"质控模块不存在: {name}")
        if len(matches) != 1:
            raise ConfigurationError(f"Module name is ambiguous: {name}")

        try:
            identities = resolve_module_filter_identities(
                self.subjects() if filter_subjects is None else filter_subjects,
                expression,
            )
            serialized = filter_expression_to_json_object(expression)
        except (TableViewError, TableViewStateContractError) as exc:
            raise ConfigurationError(str(exc)) from exc
        if expected_identities is not None:
            if not isinstance(expected_identities, tuple) or not all(
                isinstance(identity, str) for identity in expected_identities
            ):
                raise ConfigurationError(
                    "Expected module filter identities must be a tuple of strings"
                )
            if identities != expected_identities:
                raise ConfigurationError(
                    "名单在保存模块筛选之前变了，请重新筛选"
                )

        selected = matches[0]
        before = filter_expression_from_json_object(selected.get("qc_filter"))
        selected["qc_filter"] = serialized
        selected["select_filter"] = None
        try:
            self.project_service.commit_settings(
                candidate,
                notify=notify,
                expected_state=state,
            )
        except ProjectStateConflictError as exc:
            raise ConfigurationError(str(exc)) from exc
        if self.journal is not None:
            self.journal.record_module_filter(
                self.current_project,
                name,
                before=before,
                expression=expression,
                matches=len(identities),
            )
        return identities

    def save_module_order(
        self,
        module_name: str,
        order: ModuleOrder,
        *,
        filter_subjects: pd.DataFrame | None = None,
    ) -> int:
        """Save the order of one module's QC list; the number of its entries.

        The list is worked out first, so an order that cannot be used (a column
        that is gone, a formula that fails) is refused. ``filter_subjects`` is
        the same table as in :meth:`save_module_filter`.
        """

        if not isinstance(order, ModuleOrder):
            raise TypeError("save_module_order requires a ModuleOrder")
        expected, candidate = self._settings_candidate_with_state()
        selected = next(
            (
                payload
                for payload in (candidate.get("qcmodule") or {}).values()
                if isinstance(payload, dict) and payload.get("name") == module_name
            ),
            None,
        )
        if selected is None:
            raise ConfigurationError(f"质控模块不存在: {module_name}")
        try:
            identities = resolve_module_filter_identities(
                self.subjects() if filter_subjects is None else filter_subjects,
                normalize_module_filter(selected),
                order,
            )
        except (TypeError, ValueError) as exc:
            raise ConfigurationError(str(exc)) from exc
        before = deepcopy(selected)
        stored = order.to_json_object()
        if stored is None:
            selected.pop("qc_order", None)
        else:
            selected["qc_order"] = stored
        if selected == before:
            return len(identities)
        self._commit_settings_candidate(candidate, expected)
        if self.journal is not None:
            self.journal.record_module_change(self.current_project, before, selected)
        return len(identities)

    def remove_module(self, name: str) -> None:
        expected = self.capture_settings_state()
        modules = self.modules()
        payloads = [module.to_legacy_dict() for module in modules if module.name != name]
        removed = [module.to_legacy_dict() for module in modules if module.name == name]
        if not removed:
            raise ConfigurationError(f"质控模块不存在: {name}")
        self._commit_module_payloads(payloads, expected_state=expected)
        if self.journal is not None:
            self.journal.record_module_delete(self.current_project, removed[0])

    def settle_missing_modules(self, *, restore: bool) -> None:
        """Restore the modules whose files are gone, or take them off the project.

        The settings of those taken off stay in the work journal, like those
        of a module deleted in EasyQC.
        """

        for payload in self.project_service.settle_missing_modules(restore=restore):
            if self.journal is None:
                continue
            if restore:
                self.journal.record_module_add(
                    self.current_project, payload, source="the settings file; the module file was missing"
                )
            else:
                self.journal.record_module_delete(self.current_project, payload)
        self.publish_modules_changed()

    def move_module(self, name: str, delta: int) -> bool:
        expected = self.capture_settings_state()
        payloads = [module.to_legacy_dict() for module in self.modules()]
        index = next((i for i, payload in enumerate(payloads) if payload.get("name") == name), None)
        if index is None:
            raise ConfigurationError(f"质控模块不存在: {name}")
        target = max(0, min(len(payloads) - 1, index + int(delta)))
        if target == index:
            return False
        payloads.insert(target, payloads.pop(index))
        self._commit_module_payloads(payloads, expected_state=expected)
        return True

    def import_module_payload(
        self,
        payload: dict[str, Any],
        *,
        index: int | None = None,
        notify: bool = True,
        journal_source: str = "",
        allow_shell_separators: bool = False,
    ) -> None:
        normalized = self._normalized_module_payload(
            payload,
            allow_shell_separators=allow_shell_separators,
        )
        self._append_module_with_disk_reload(
            normalized,
            index=index,
            notify=notify,
            journal_source=journal_source,
        )

    def import_module_file(
        self,
        path: str | Path,
        *,
        index: int | None = None,
        notify: bool = True,
        allow_shell_separators: bool = False,
    ) -> None:
        payload = self.read_module_file(path)
        self.import_module_payload(
            payload,
            index=index,
            notify=notify,
            journal_source=str(path),
            allow_shell_separators=allow_shell_separators,
        )

    def read_module_file(self, path: str | Path) -> dict[str, Any]:
        """Read one module file for import; nothing is validated or written.

        界面导入前先用它读出文件、确认直接模式的 Shell 语法；读取失败的报错
        与导入相同。确认之后的写入仍走 import_module_file（会再读一次文件）。
        """

        payload = FileUtils.safe_json_load(path)
        if isinstance(payload, dict) and "name" not in payload:
            # A file from a project's modules/ folder: the module sits inside.
            payload = payload.get("module")
        if not isinstance(payload, dict) or "name" not in payload:
            raise ConfigurationError("这个文件不是模块文件")
        return payload

    def export_module(self, name: str, path: str | Path) -> None:
        self.project_service.export_module(name, path)

    def publish_project_changed(self) -> None:
        self.project_service.publish_change("project_changed")

    def publish_subjects_changed(self) -> None:
        self.project_service.event_bus.emit(
            Event(type=EventType.SUBJECTS_CHANGED, source="ConfigurationService")
        )

    def publish_modules_changed(self) -> None:
        self.project_service.publish_change("settings_saved")
        self.project_service.publish_change("modules_changed")


__all__ = [
    "ConfigurationDiskConflictError",
    "ConfigurationError",
    "ConfigurationService",
    "ConfigurationSnapshot",
    "ProjectListEntry",
    "SubjectImportSummary",
]
