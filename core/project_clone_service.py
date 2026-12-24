"""Clone one registered project into a new, independently editable project.

The source project is only read.  The clone is assembled in a private staging
directory next to its final location, validated with the same rules as a
normal project load, renamed into place, and only then registered.  A failure
at any step leaves no registered half-project and no foreign file removed.
"""

from __future__ import annotations

import errno
import fnmatch
import os
import re
import shutil
import stat
import uuid
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from core.constant_values import resolve_constants
from core.journal_service import JournalService
from core.module_order import module_order
from core.module_repository import ModuleRecord, ModuleRepository
from core.project_service import ProjectService
from core.result_association import missing_list_columns, parse_association_rules
from core.table_service import TableService
from core.table_view_service import filter_condition_columns
from models.project import Project
from utils.file_utils import FileUtils
from models.table_view_state import (
    FilterCondition,
    FilterGroup,
    filter_expression_from_json_object,
)
from utils.validators import validate_project_name

MASTER_LIST_TABLE = "easyqc_all"
MasterListMode = Literal["none", "structure", "full"]
MASTER_LIST_MODES: tuple[str, ...] = ("none", "structure", "full")
_DISK_SPACE_MARGIN_BYTES = 16 * 1024 * 1024
_OTHER_SETTINGS_DEFAULTS: dict[str, Any] = {
    "variables": {},
    "var_select_filter": None,
    "select_filter": None,
}
_RESERVED_SETTINGS_KEYS = frozenset({"schema_version", "constants", "qcmodule"})
# Errors meaning an entry is gone or cannot be resolved rather than an I/O
# failure to report; Path.is_file() treats exactly these as "not a file".
_UNRESOLVED_ENTRY_ERRNOS = frozenset({errno.ENOENT, errno.ENOTDIR, errno.EBADF, errno.ELOOP})
# Names the application uses in the rating root to guard its own writes.  They
# hold no rating data, so the census leaves them out: on their account the
# clone dialog must not offer to copy ratings.
#   .easyqc-rating-write.lock   core/rating_write_lock.py (_LOCK_FILENAME)
#   .journal-transaction.json   core/journal_service.py (JournalService._writer_lock)
_RATING_ROOT_LOCK_FILES = frozenset({".easyqc-rating-write.lock", ".journal-transaction.json"})


def _glob_name_matcher(pattern: str, *, ignore_case: bool):
    """Return the matcher ``Path.rglob(pattern)`` applies to entry names.

    pathlib compiles the glob with ``re.IGNORECASE`` in its Windows flavour and
    without it in its POSIX flavour; the names themselves are never normalized.
    """
    return re.compile(fnmatch.translate(pattern), re.IGNORECASE if ignore_case else 0).fullmatch


# Path picks its flavour by os.name (WindowsPath or PosixPath); so does this.
_JSON_NAME = _glob_name_matcher("*.json", ignore_case=os.name == "nt")


class ProjectCloneError(ValueError):
    """Raised when a clone request is invalid or cannot be completed."""

    def __init__(self, issues: tuple["CloneIssue", ...] | str) -> None:
        if isinstance(issues, str):
            issues = (CloneIssue("failed", {"error": issues}),)
        self.issues = tuple(issues)
        super().__init__(
            "; ".join(f"{issue.code}: {issue.params}" for issue in self.issues)
        )


@dataclass(frozen=True)
class CloneIssue:
    """One stable, translatable finding: a code plus display parameters."""

    code: str
    params: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CloneModuleInfo:
    module_id: str
    name: str
    label: str
    rater: str | None
    filter_columns: tuple[str, ...]
    rating_files: int
    rating_bytes: int = 0
    # Every regular file below the module's rating directory (``rating_files``
    # counts only ``*.json``).  plan() uses it for the file count of a clone
    # that copies ratings, so a preview need not walk the directory again.
    rating_dir_files: int = 0


@dataclass(frozen=True)
class CloneTableInfo:
    file_name: str
    size_bytes: int
    columns: tuple[str, ...] = ()


@dataclass(frozen=True)
class CloneSourceSummary:
    """Everything the clone dialog needs to present choices for one source."""

    project_name: str
    project_path: Path
    constants: Mapping[str, Any]
    other_settings: Mapping[str, Any]
    modules: tuple[CloneModuleInfo, ...]
    master_list: CloneTableInfo | None
    other_tables: tuple[CloneTableInfo, ...]
    rating_bytes: int
    # Rating directories the census could not read; plan() reports each one.
    unreadable_rating_dirs: tuple[Path, ...] = ()


@dataclass(frozen=True)
class ProjectCloneOptions:
    """One explicit clone request.  ``constants`` is the final mapping."""

    new_name: str
    location: Path
    constants: Mapping[str, Any] = field(default_factory=dict)
    copy_other_settings: bool = True
    module_ids: tuple[str, ...] = ()
    keep_raters: bool = True
    keep_module_filters: bool = True
    master_list: MasterListMode = "full"
    other_tables: tuple[str, ...] = ()
    copy_ratings: bool = False


@dataclass(frozen=True)
class ProjectClonePlan:
    """Validated preview of one clone request; nothing has been written."""

    target_path: Path
    file_count: int
    total_bytes: int
    errors: tuple[CloneIssue, ...]
    warnings: tuple[CloneIssue, ...]

    @property
    def can_clone(self) -> bool:
        return not self.errors


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


@dataclass
class _RatingDirCounts:
    """Regular files below one top-level rating directory, counted in one pass."""

    json_files: int = 0
    files: int = 0
    size: int = 0


_NO_RATING_FILES = _RatingDirCounts()


def _census_ratings(
    rating_root: Path,
) -> tuple[dict[str, _RatingDirCounts], int, tuple[Path, ...]]:
    """Count the regular files below ``rating_root`` in a single pass.

    Returns the counts of every top-level directory, keyed by its casefolded
    name like :func:`_rating_directories`, the size of the whole tree, and the
    directories that could not be read.  Files are attributed to the top-level
    directory holding them; when two top-level names casefold alike, the later
    one in directory order owns the key.  Files directly in the root count
    towards the total only, the application's lock files
    (:data:`_RATING_ROOT_LOCK_FILES`) not at all.  A link to a directory is
    not entered; any other entry counts if it is (or points to) a regular
    file.  An unreadable directory is skipped, as ``Path.rglob`` did, and
    returned last; the root itself must be readable.
    """
    top_level: dict[str, str] = {}
    counted: dict[str, _RatingDirCounts] = {}
    unreadable: list[Path] = []
    total = 0
    if not rating_root.is_dir():
        return {}, 0, ()
    # (directory to read, top-level directory owning its entries; None = the root)
    pending = [(os.fspath(rating_root), None)]
    while pending:
        directory, owner = pending.pop()
        try:
            entries = os.scandir(directory)
        except PermissionError:
            if owner is None:
                raise  # the root: fail loudly, as Path.iterdir() did
            unreadable.append(Path(directory))
            continue
        with entries:
            for entry in entries:
                if owner is None and entry.name in _RATING_ROOT_LOCK_FILES:
                    continue  # the application's own guard, not rating data
                try:
                    info = entry.stat(follow_symlinks=False)  # the one stat every entry gets
                    is_link = stat.S_ISLNK(info.st_mode)
                    if is_link:
                        info = entry.stat()  # a link counts as its target, as is_file() did
                except OSError as exc:
                    if exc.errno not in _UNRESOLVED_ENTRY_ERRNOS:
                        raise
                    continue  # gone, dangling or looping link: neither file nor directory
                if not is_link and stat.S_ISDIR(info.st_mode):
                    bucket = entry.path
                    if owner is None:
                        top_level[entry.name.casefold()] = bucket
                        counted.setdefault(bucket, _RatingDirCounts())
                    pending.append((bucket, owner if owner is not None else bucket))
                elif stat.S_ISREG(info.st_mode):
                    total += info.st_size
                    if owner is not None:
                        counts = counted[owner]
                        counts.files += 1
                        counts.json_files += _JSON_NAME(entry.name) is not None
                        counts.size += info.st_size
    return (
        {key: counted[bucket] for key, bucket in top_level.items()},
        total,
        tuple(sorted(unreadable)),
    )


def _csv_header(path: Path) -> tuple[str, ...]:
    """Return column names without loading the table."""

    import csv

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            row = next(csv.reader(handle), [])
    except (OSError, UnicodeError, csv.Error):
        return ()
    return tuple(str(column) for column in row)


def _companion_files(table_dir: Path, file_name: str) -> tuple[Path, ...]:
    """Return one CSV plus its ``<file>.*`` sidecars (types, provenance)."""

    files = [table_dir / file_name]
    prefix = f"{file_name}."
    for path in sorted(table_dir.iterdir()):
        if path.is_file() and path.name.startswith(prefix):
            files.append(path)
    return tuple(path for path in files if path.is_file())


def _filter_columns(module: Mapping[str, Any]) -> tuple[str, ...]:
    """Columns the module's list is chosen and sorted by."""

    try:
        columns = list(module_order(module).columns() or ())
    except ValueError:
        columns = []
    payload = module.get("qc_filter")
    if payload is None:
        return tuple(columns)
    try:
        expression = filter_expression_from_json_object(payload)
    except Exception:
        return tuple(columns)
    for group in expression.groups:
        if not isinstance(group, FilterGroup):
            continue
        for condition in group.conditions:
            if not isinstance(condition, FilterCondition) or not condition.enabled:
                continue
            for column in filter_condition_columns(condition) or ():
                if isinstance(column, str) and column and column not in columns:
                    columns.append(column)
    return tuple(columns)


def _association_rules(settings: Mapping[str, Any]) -> tuple[Any, ...]:
    """The result links a clone would copy; unreadable ones are not reported here."""

    try:
        return parse_association_rules(settings.get("result_associations") or [])
    except (TypeError, ValueError):
        return ()


def _looks_like_absolute_path(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    text = value.strip()
    if "${" in text or "{" in text:
        return False
    return Path(text).is_absolute() or (
        len(text) > 2 and text[1] == ":" and text[2] in "\\/"
    )


def _rating_directories(rating_root: Path) -> dict[str, Path]:
    if not rating_root.is_dir():
        return {}
    return {
        path.name.casefold(): path
        for path in rating_root.iterdir()
        if path.is_dir() and not path.is_symlink()
    }


class ProjectCloneService:
    """Read a source project, preview a clone request and publish it."""

    def __init__(
        self,
        project_service: ProjectService,
        table_service: TableService | None = None,
        journal: JournalService | None = None,
    ) -> None:
        if not isinstance(project_service, ProjectService):
            raise TypeError("project_service must be ProjectService")
        self.project_service = project_service
        self.table_service = table_service or TableService()
        # Optional: the new project's journal starts with where it came from.
        self.journal = journal

    # ------------------------------------------------------------------ read
    def _source(self, source_name: str) -> tuple[Project, dict[str, Any], tuple[ModuleRecord, ...]]:
        registry = self.project_service.registry.projects
        if source_name not in registry:
            raise ProjectCloneError((CloneIssue("source_missing", {"name": source_name}),))
        project = registry[source_name]
        prepared = self.project_service._prepare_project(project)
        repository = ModuleRepository(Path(project.path) / "modules", scope="project")
        records = self.project_service._strict_project_module_records(repository)
        return project, deepcopy(prepared.settings), records

    def inspect(self, source_name: str) -> CloneSourceSummary:
        """Summarize one source project for the clone dialog (read-only)."""

        project, settings, records = self._source(source_name)
        rating_counts, rating_bytes, unreadable_dirs = _census_ratings(project.rating_dir)
        modules = []
        for record in sorted(records, key=lambda item: item.display_order):
            payload = record.module.to_legacy_dict()
            counts = rating_counts.get(record.module.name.casefold(), _NO_RATING_FILES)
            modules.append(
                CloneModuleInfo(
                    module_id=record.module_id,
                    name=record.module.name,
                    label=str(record.module.label or record.module.name),
                    rater=record.module.rater,
                    filter_columns=_filter_columns(payload),
                    rating_files=counts.json_files,
                    rating_bytes=counts.size,
                    rating_dir_files=counts.files,
                )
            )
        master: CloneTableInfo | None = None
        others: list[CloneTableInfo] = []
        if project.table_dir.is_dir():
            for path in sorted(project.table_dir.glob("*.csv")):
                info = CloneTableInfo(
                    file_name=path.name,
                    size_bytes=sum(
                        _file_size(item)
                        for item in _companion_files(project.table_dir, path.name)
                    ),
                    columns=_csv_header(path),
                )
                if path.name == f"{MASTER_LIST_TABLE}.csv":
                    master = info
                else:
                    others.append(info)
        other_settings = {
            key: value
            for key, value in settings.items()
            if key not in _RESERVED_SETTINGS_KEYS
        }
        return CloneSourceSummary(
            project_name=project.name,
            project_path=Path(project.path),
            constants=dict(settings.get("constants") or {}),
            other_settings=other_settings,
            modules=tuple(modules),
            master_list=master,
            other_tables=tuple(others),
            rating_bytes=rating_bytes,
            unreadable_rating_dirs=unreadable_dirs,
        )

    @staticmethod
    def target_path(options: ProjectCloneOptions) -> Path:
        return Path(options.location) / f"easyqc_{options.new_name}"

    # --------------------------------------------------------------- preview
    def plan(
        self,
        source_name: str,
        options: ProjectCloneOptions,
        *,
        summary: CloneSourceSummary | None = None,
    ) -> ProjectClonePlan:
        """Validate one request and estimate its size without writing.

        ``summary`` may be a recent :meth:`inspect` result so an interactive
        preview does not rescan the source on every edit; :meth:`clone`
        always re-inspects.
        """

        if summary is None or summary.project_name != source_name:
            summary = self.inspect(source_name)
        errors: list[CloneIssue] = []
        warnings: list[CloneIssue] = []
        target = self.target_path(options)

        name = str(options.new_name)
        if not validate_project_name(name):
            errors.append(CloneIssue("name_invalid", {"name": name}))
        elif name in self.project_service.registry.projects:
            errors.append(CloneIssue("name_exists", {"name": name}))
        location = Path(options.location)
        if not location.is_dir():
            errors.append(CloneIssue("location_missing", {"path": str(location)}))
        elif target.exists():
            if not target.is_dir():
                errors.append(CloneIssue("target_is_file", {"path": str(target)}))
            elif next(target.iterdir(), None) is not None:
                errors.append(CloneIssue("target_not_empty", {"path": str(target)}))
        resolved_target = target.resolve() if location.is_dir() else target
        for registered in self.project_service.registry.projects.values():
            try:
                if Path(registered.path).resolve() == resolved_target:
                    errors.append(CloneIssue("path_registered", {"path": str(target)}))
                    break
            except OSError:
                continue

        if options.master_list not in MASTER_LIST_MODES:
            errors.append(CloneIssue("master_list_mode", {"mode": options.master_list}))
        if options.master_list != "none" and summary.master_list is None:
            errors.append(CloneIssue("master_list_missing", {}))
        known_tables = {table.file_name: table for table in summary.other_tables}
        for file_name in options.other_tables:
            if file_name not in known_tables:
                errors.append(CloneIssue("table_missing", {"file": file_name}))
        modules_by_id = {module.module_id: module for module in summary.modules}
        for module_id in options.module_ids:
            if module_id not in modules_by_id:
                errors.append(CloneIssue("module_missing", {"module_id": module_id}))
        for constant_name in options.constants:
            if not isinstance(constant_name, str) or not constant_name.isidentifier():
                errors.append(CloneIssue("constant_invalid", {"name": str(constant_name)}))

        # Size estimate: settings + modules are tiny; tables and ratings dominate.
        file_count = 2 + len(options.module_ids)
        total_bytes = 64 * 1024
        if options.master_list == "full" and summary.master_list is not None:
            file_count += 2
            total_bytes += summary.master_list.size_bytes
        elif options.master_list == "structure" and summary.master_list is not None:
            file_count += 2
        for file_name in options.other_tables:
            table = known_tables.get(file_name)
            if table is not None:
                file_count += 1
                total_bytes += table.size_bytes
        if options.copy_ratings:
            for module_id in options.module_ids:
                module = modules_by_id.get(module_id)
                if module is not None:
                    file_count += module.rating_dir_files
                    total_bytes += module.rating_bytes

        if location.is_dir():
            try:
                free = shutil.disk_usage(location).free
            except OSError:
                free = None
            if free is not None and free < total_bytes + _DISK_SPACE_MARGIN_BYTES:
                errors.append(
                    CloneIssue(
                        "disk_space",
                        {"required": total_bytes, "available": free},
                    )
                )

        available_columns: set[str] = set()
        if options.master_list != "none" and summary.master_list is not None:
            available_columns = set(summary.master_list.columns)
        if options.keep_module_filters:
            for module_id in options.module_ids:
                module = modules_by_id.get(module_id)
                if module is None:
                    continue
                missing = [
                    column
                    for column in module.filter_columns
                    if column not in available_columns
                ]
                if missing:
                    warnings.append(
                        CloneIssue(
                            "filter_columns_missing",
                            {"module": module.name, "columns": ", ".join(missing)},
                        )
                    )
        if options.copy_other_settings:
            for rule in _association_rules(summary.other_settings):
                if not rule.enabled:
                    continue
                missing = missing_list_columns(rule, available_columns | {"easyqcid"})
                if missing:
                    warnings.append(
                        CloneIssue(
                            "association_columns_missing",
                            {"name": rule.name, "columns": ", ".join(missing)},
                        )
                    )
        for constant_name, value in resolve_constants(options.constants, target).items():
            if constant_name not in options.constants:
                continue
            if _looks_like_absolute_path(value) and not Path(str(value).strip()).exists():
                warnings.append(
                    CloneIssue(
                        "constant_path_missing",
                        {"name": constant_name, "path": str(value)},
                    )
                )
        # The census left these directories out, so the numbers above are short
        # of them; copying would stop on the first one.
        for directory in summary.unreadable_rating_dirs:
            if options.copy_ratings:
                errors.append(
                    CloneIssue("rating_dir_unreadable", {"path": str(directory)})
                )
            else:
                warnings.append(
                    CloneIssue("rating_preview_undercounted", {"path": str(directory)})
                )
        return ProjectClonePlan(
            target_path=target,
            file_count=file_count,
            total_bytes=total_bytes,
            errors=tuple(errors),
            warnings=tuple(warnings),
        )

    # ---------------------------------------------------------------- publish
    def clone(self, source_name: str, options: ProjectCloneOptions) -> Project:
        """Create and register the clone; the source project is never written."""

        plan = self.plan(source_name, options)
        if plan.errors:
            raise ProjectCloneError(plan.errors)
        source, settings, records = self._source(source_name)
        target = plan.target_path
        location = target.parent
        staging = location / f".easyqc_clone_{options.new_name}_{uuid.uuid4().hex[:8]}"
        staging.mkdir()
        try:
            self._assemble(staging, source, settings, records, options)
            staged_project = Project(name=options.new_name, path=staging)
            # The same validation a normal project load applies.
            self.project_service._prepare_project(staged_project)
            if target.exists():
                target.rmdir()  # plan() guaranteed it is an empty directory
            staging.rename(target)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        try:
            project = self._register(options.new_name, target)
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)
            raise
        if self.journal is not None:
            self._record_clone(project, source, records, options)
        return project

    def _record_clone(
        self,
        project: Project,
        source: Project,
        records: tuple[ModuleRecord, ...],
        options: ProjectCloneOptions,
    ) -> None:
        wanted = set(options.module_ids)
        modules = [
            record.module.name
            for record in sorted(records, key=lambda item: item.display_order)
            if record.module_id in wanted
        ]
        rated: list[str] = []
        if options.copy_ratings:
            directories = _rating_directories(source.rating_dir)
            rated = [name for name in modules if name.casefold() in directories]
        self.journal.record_project_clone(
            project,
            source=source.name,
            source_path=str(source.path),
            constants=tuple(str(name) for name in options.constants),
            modules=tuple(modules),
            subjects_mode={"structure": "columns"}.get(options.master_list, options.master_list),
            tables=tuple(options.other_tables),
            rating_modules=tuple(rated),
            settings=options.copy_other_settings,
        )

    def _assemble(
        self,
        staging: Path,
        source: Project,
        settings: dict[str, Any],
        records: tuple[ModuleRecord, ...],
        options: ProjectCloneOptions,
    ) -> None:
        staged_project = Project(name=options.new_name, path=staging)
        staged_project.table_dir.mkdir()
        staged_project.rating_dir.mkdir()

        selected = [
            record
            for record in sorted(records, key=lambda item: item.display_order)
            if record.module_id in set(options.module_ids)
        ]
        # Ratings first: module names that own copied rating JSON are accepted
        # by the repository's first-publication rule (exact-name ownership).
        if options.copy_ratings:
            rating_dirs = _rating_directories(source.rating_dir)
            for record in selected:
                directory = rating_dirs.get(record.module.name.casefold())
                if directory is not None:
                    shutil.copytree(
                        directory,
                        staged_project.rating_dir / directory.name,
                    )

        modules: dict[str, dict[str, Any]] = {}
        for position, record in enumerate(selected, start=1):
            module = record.module.to_legacy_dict()
            if not options.keep_raters:
                module["rater"] = None
            if not options.keep_module_filters:
                module["qc_filter"] = None
                module["select_filter"] = None
                module.pop("qc_order", None)
            modules[str(position)] = module
        repository = ModuleRepository(staging / "modules", scope="project")
        published = repository.initialize_settings(modules)

        new_settings: dict[str, Any] = {"schema_version": 3}
        new_settings["constants"] = {
            str(name): deepcopy(value) for name, value in options.constants.items()
        }
        for key, value in settings.items():
            if key in _RESERVED_SETTINGS_KEYS:
                continue
            if options.copy_other_settings:
                new_settings[key] = deepcopy(value)
        for key, default in _OTHER_SETTINGS_DEFAULTS.items():
            new_settings.setdefault(key, deepcopy(default))
        new_settings["qcmodule"] = repository.settings_mapping(published)
        FileUtils.safe_json_save(staged_project.settings_path, new_settings)

        master_name = f"{MASTER_LIST_TABLE}.csv"
        if options.master_list == "full":
            for path in _companion_files(source.table_dir, master_name):
                shutil.copy2(path, staged_project.table_dir / path.name)
        elif options.master_list == "structure":
            frame = self.table_service.read_csv(source.table_dir / master_name)
            self.table_service.save_table(
                staged_project,
                MASTER_LIST_TABLE,
                frame.iloc[0:0].copy(),
            )
        for file_name in options.other_tables:
            for path in _companion_files(source.table_dir, file_name):
                shutil.copy2(path, staged_project.table_dir / path.name)

    def _register(self, name: str, target: Path) -> Project:
        service = self.project_service
        project = Project(name=name, path=target)
        with service._state_lock:
            if name in service.registry.projects:
                raise ProjectCloneError((CloneIssue("name_exists", {"name": name}),))
            previous_projects = dict(service.registry.projects)
            previous_bytes = (
                service.registry_path.read_bytes()
                if service.registry_path.exists()
                else None
            )
            service.registry.projects[name] = project
            try:
                service._save_registry()
            except BaseException:
                service.registry.projects.clear()
                service.registry.projects.update(previous_projects)
                service._restore_registry_bytes(previous_bytes)
                raise
        return project


__all__ = [
    "CloneIssue",
    "CloneModuleInfo",
    "CloneSourceSummary",
    "CloneTableInfo",
    "MASTER_LIST_MODES",
    "MASTER_LIST_TABLE",
    "ProjectCloneError",
    "ProjectCloneOptions",
    "ProjectClonePlan",
    "ProjectCloneService",
]
