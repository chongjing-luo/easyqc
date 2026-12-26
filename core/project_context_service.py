"""Toolkit-neutral project context shared by Qt Table, QC and configuration."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
import os
import threading
from types import MappingProxyType
from typing import Any, Mapping

import pandas as pd
from pandas.api import types as ptypes

from core.code_executor import CodeExecutor
from core.command_output import ViewerExecutionContext
from core.configuration_service import (
    RESULT_COLUMNS,
    ConfigurationError,
    ConfigurationService,
)
from core.constant_values import PROJECT_DIR, find_circle, resolve_constants
from core.event_bus import EventBus
from core.module_progress import ModuleProgress, module_progress
from core.module_order import module_order
from core.module_filter import (
    normalize_module_filter,
    resolve_module_filter_identities,
)
from core.qc_workflow_service import QUEUE_TAG_SEPARATOR, QcWorkflowService
from core.rating_history import read_history
from core.rating_identity import (
    RatingIdentity,
    RatingIdentityError,
    canonical_rating_path,
    validate_easyqcid,
    validate_module_name,
    validate_rater,
    validate_rating_identity,
)
from core.rating_service import LoadedRatingsState, RatingRecordCache, RatingService
from core.project_service import PreparedProjectLoad, Project, ProjectService
from core.table_service import TABLE_ALL, TableServiceError
from core.table_view_service import TableViewService
from models.derived_formula import DerivedColumnFormula
from models.qcmodule import QCModule
from models.qc_row_context import (
    QcModuleMenuEntry,
    QcRecordMenuEntry,
    QcRowContext,
)
from models.rating import Rating
from models.result_association import AssociationSource, ResultAssociationRule
from core.result_column import PYTHON, ResultColumn, parse_result_columns
from core.result_columns import (
    RESULT_VALUES,
    ResultColumnState,
    ResultTable,
    add_result_columns,
)
from core.result_association import (
    CONFLICT_NAMES,
    RESULT_COLUMN,
    association_table,
    conflict_message,
    parse_association_rules,
    project_usable_associations,
)
from utils.logger import log_warning
from utils.record_text import english_text


class ProjectContextError(RuntimeError):
    """Raised when a cross-workspace project route is stale or ambiguous."""


@dataclass(frozen=True)
class ProjectContextSnapshot:
    """Detached rendering values for one accepted project identity/revision."""

    project_names: tuple[str, ...]
    project_name: str
    project_path: Path | None
    context_revision: int
    subjects: pd.DataFrame
    # As written in the settings; commands use ``constant_values``.
    constants: dict[str, Any]
    modules: tuple[QCModule, ...]
    ratings: tuple[Rating, ...]
    rating_positions_by_easyqcid: Mapping[str, tuple[int, ...]]
    table_view_service: TableViewService
    long_results_table_view_service: TableViewService
    association_rules: tuple[ResultAssociationRule, ...] = ()
    association_sources: Mapping[str, tuple[AssociationSource, ...]] = field(default_factory=dict)
    # The wide results table: ``table_view_service`` with the added columns.
    results_table_view_service: TableViewService | None = None
    result_columns: tuple[ResultColumnState, ...] = ()
    view_revision: int = 0
    load_warnings: tuple[str, ...] = ()
    # Columns "结果关联" brings onto the entries, by name, and the table module
    # code and module filters read: the list's columns plus them.
    association_columns: tuple[str, ...] = ()
    module_table: pd.DataFrame | None = None
    # Entries and rated entries of each module, for the project overview.
    module_progress: tuple[ModuleProgress, ...] = ()
    # The constants with their references worked out, and ``project_dir``.
    constant_values: dict[str, Any] = field(default_factory=dict)
    # Modules whose files are gone; the settings file still has a copy.
    missing_modules: tuple[str, ...] = ()
    # What to say when the list file is gone, which is not an empty list.
    missing_list_notice: str = ""

    def __post_init__(self) -> None:
        # Without associated columns the list itself is the module table.
        if self.module_table is None:
            object.__setattr__(self, "module_table", self.subjects)
        if self.results_table_view_service is None:
            object.__setattr__(self, "results_table_view_service", self.table_view_service)

    @property
    def association_values(self) -> pd.DataFrame:
        """Associated columns keyed by ``easyqcid``; no columns without rules."""

        if not self.association_columns:
            return pd.DataFrame(index=pd.Index([], name="easyqcid"))
        return self.module_table.set_index("easyqcid")[list(self.association_columns)]

    @property
    def has_project(self) -> bool:
        return self.project_path is not None


@dataclass(frozen=True)
class PreparedProjectContext:
    """Fully read candidate that can be accepted after a latest-request check."""

    project_load: PreparedProjectLoad | None
    project_names: tuple[str, ...]
    subjects: pd.DataFrame
    # As written in the settings; commands use ``constant_values``.
    constants: dict[str, Any]
    modules: tuple[QCModule, ...]
    ratings: tuple[Rating, ...]
    rating_positions_by_easyqcid: Mapping[str, tuple[int, ...]]
    table_view_service: TableViewService
    long_results_table_view_service: TableViewService
    association_rules: tuple[ResultAssociationRule, ...] = ()
    association_sources: Mapping[str, tuple[AssociationSource, ...]] = field(default_factory=dict)
    results_table_view_service: TableViewService | None = None
    result_columns: tuple[ResultColumnState, ...] = ()
    association_columns: tuple[str, ...] = ()
    module_table: pd.DataFrame | None = None
    module_progress: tuple[ModuleProgress, ...] = ()
    # The constants with their references worked out, and ``project_dir``.
    constant_values: dict[str, Any] = field(default_factory=dict)
    load_warnings: tuple[str, ...] = ()
    missing_modules: tuple[str, ...] = ()
    missing_list_notice: str = ""


def module_variable_table(
    subjects: pd.DataFrame,
    association_values: pd.DataFrame | None,
) -> pd.DataFrame:
    """The table module code and module filters read.

    The list's columns plus the associated columns of ``association_values``
    (keyed by ``easyqcid``, as ``ProjectContextSnapshot.association_values``),
    joined on ``easyqcid``; an entry without a value is empty. With no
    associated column this is ``subjects`` itself, not a copy.
    """

    columns = (
        () if association_values is None else tuple(map(str, association_values.columns))
    )
    if not columns:
        return subjects
    table = subjects.copy(deep=True)
    for column in columns:
        table[column] = table["easyqcid"].map(association_values[column])
    return table


class ProjectContextService:
    """Prepare project views and create identity-safe QC sessions.

    Purpose: compose existing project/configuration/rating/table/QC services for
    one active project without introducing a second persistence owner.
    Input: the current project or an explicit registry project name.
    Output: a detached snapshot or one bound ``QcWorkflowService``.
    Side effects: explicit project loads update ``ProjectService.current``;
    snapshots only read facts, while returned workflows own viewer/rating work.
    Errors: load, validation and aggregation errors propagate without an empty
    fallback; stale snapshots raise ``ProjectContextError``.
    Split trigger: configuration writes, cache persistence or GUI rendering stay
    in their existing owners.
    """

    def __init__(
        self,
        configuration_service: ConfigurationService,
        rating_service: RatingService,
        code_executor: CodeExecutor,
        event_bus: EventBus,
    ) -> None:
        self.configuration_service = configuration_service
        self.rating_service = rating_service
        self.code_executor = code_executor
        self._command_executor = None
        self.event_bus = event_bus
        self._identity: tuple[str, Path] | None = None
        self._rating_state_lock = threading.Lock()
        self._rating_state_cache: tuple[tuple, LoadedRatingsState] | None = None
        self._rating_record_cache = RatingRecordCache()
        self._context_revision = 0
        self._view_revision = 0

    @staticmethod
    def _canonical_path(path: Path) -> Path:
        return Path(path).resolve(strict=False)

    def open_initial(self) -> ProjectContextSnapshot:
        """Load the registered last project when needed, then prepare a view."""

        return self.activate(self.prepare_initial())

    def prepare_initial(self) -> PreparedProjectContext:
        """Read the current/last project without changing active service state."""

        project_service = self.configuration_service.project_service
        current = project_service.current_project
        if current is not None:
            prepared = PreparedProjectLoad(
                project=current,
                settings=deepcopy(dict(project_service.settings)),
            )
            return self._prepare_context(prepared)
        last = project_service.registry.last_project
        if last:
            return self.prepare_project(last)
        subjects = pd.DataFrame(columns=["easyqcid"])
        long_results = RatingService.professional_long_results(pd.DataFrame())
        return PreparedProjectContext(
            project_load=None,
            project_names=tuple(project_service.list_all()),
            subjects=subjects,
            constants={},
            modules=(),
            ratings=(),
            rating_positions_by_easyqcid=MappingProxyType({}),
            table_view_service=self._with_profiles(TableViewService(subjects)),
            long_results_table_view_service=self._with_profiles(
                TableViewService(long_results)
            ),
        )

    def prepare_refresh(self) -> PreparedProjectContext:
        """Re-read the open project from disk for a user-requested refresh.

        ``prepare_initial`` builds the candidate from the settings held in
        memory, so a module file or a constant edited outside the application
        would stay old in the window while ``activate`` hands the service the
        new ones. The automatic refreshes keep using ``prepare_initial``.
        """

        current = self.configuration_service.project_service.current_project
        if current is None:
            return self.prepare_initial()
        return self.prepare_project(current.name)

    def prepare_project(self, name: str) -> PreparedProjectContext:
        """Read settings, subjects, ratings and Table profiles before activation."""

        prepared = self.configuration_service.project_service.prepare_load(name)
        return self._prepare_context(prepared)

    def load_project(self, name: str) -> ProjectContextSnapshot:
        """Synchronously prepare and activate one named project."""

        return self.activate(self.prepare_project(name))

    def snapshot(self) -> ProjectContextSnapshot:
        """Build a copied configuration/rating/Table view of the current project."""

        return self.activate(self.prepare_initial())

    def activate(self, prepared: PreparedProjectContext) -> ProjectContextSnapshot:
        """Accept a fully read candidate; intended for the GUI completion thread."""

        if not isinstance(prepared, PreparedProjectContext):
            raise TypeError("activate requires PreparedProjectContext")
        if prepared.project_load is None:
            if self.configuration_service.current_project is not None:
                raise ProjectContextError("Cannot activate an empty context over a loaded project")
            if self._identity is not None:
                self._identity = None
                self._context_revision += 1
            self._view_revision += 1
            return ProjectContextSnapshot(
                project_names=prepared.project_names,
                project_name="",
                project_path=None,
                context_revision=self._context_revision,
                view_revision=self._view_revision,
                subjects=prepared.subjects.copy(deep=True),
                constants={},
                modules=(),
                ratings=(),
                rating_positions_by_easyqcid=MappingProxyType({}),
                table_view_service=prepared.table_view_service,
                long_results_table_view_service=(
                    prepared.long_results_table_view_service
                ),
            )

        project = self.configuration_service.project_service.commit_load(
            prepared.project_load,
            notify=False,
        )
        project_path = self._canonical_path(project.path)
        identity = (project.name, project_path)
        if identity != self._identity:
            self._identity = identity
            self._context_revision += 1
        self._view_revision += 1
        subjects = prepared.subjects.copy(deep=True)
        # A joined module table is detached like the list; the list alone is
        # the same object.
        module_table = (
            prepared.module_table.copy(deep=True)
            if prepared.module_table is not None
            and prepared.module_table is not prepared.subjects
            else subjects
        )
        return ProjectContextSnapshot(
            project_names=prepared.project_names,
            project_name=project.name,
            project_path=project_path,
            context_revision=self._context_revision,
            view_revision=self._view_revision,
            subjects=subjects,
            constants=deepcopy(prepared.constants),
            constant_values=deepcopy(prepared.constant_values),
            modules=tuple(deepcopy(prepared.modules)),
            ratings=prepared.ratings,
            rating_positions_by_easyqcid=prepared.rating_positions_by_easyqcid,
            table_view_service=prepared.table_view_service,
            long_results_table_view_service=(
                prepared.long_results_table_view_service
            ),
            association_rules=prepared.association_rules,
            association_sources=prepared.association_sources,
            results_table_view_service=prepared.results_table_view_service,
            result_columns=prepared.result_columns,
            association_columns=prepared.association_columns,
            module_table=module_table,
            module_progress=prepared.module_progress,
            load_warnings=prepared.load_warnings,
            missing_modules=prepared.missing_modules,
            missing_list_notice=prepared.missing_list_notice,
        )

    def _prepare_context(self, prepared: PreparedProjectLoad) -> PreparedProjectContext:
        project = prepared.project
        settings = deepcopy(prepared.settings)
        constants = settings.get("constants", {})
        modules = settings.get("qcmodule", {})
        if not isinstance(constants, dict):
            raise ConfigurationError("constants must be an object")
        if not isinstance(modules, dict):
            raise ConfigurationError("qcmodule must be an object")
        typed_modules = tuple(
            QCModule.from_legacy_dict(payload)
            for _, payload in sorted(modules.items(), key=lambda item: int(item[0]))
        )
        for module in typed_modules:
            self._validate_module_identity(module)
        table_service = self.configuration_service.table_service
        subjects = table_service.load_table(project, TABLE_ALL)
        no_list_file = subjects is None
        if no_list_file:
            subjects = pd.DataFrame(columns=["easyqcid"])
        subjects = self._validate_subjects(subjects, constants)
        loaded_ratings = self._load_rating_state(project, subjects)
        # Shared with the cached state, not copied: ratings are only read here
        # (a session on an old rating copies its payload), and copying all of
        # them took longer than loading them.
        ratings = tuple(loaded_ratings.ratings)
        # A new project has no list either; ratings or the list's type record
        # show that this one had a list.
        missing_list_notice = (
            f"质控总名单的文件不见了：{table_service.table_path(project, TABLE_ALL)}。"
            "请把备份放回去再点“刷新项目”，或重新导入名单。"
            "评分没有动，easyqcid 相同的会自动对上。"
            if no_list_file
            and (ratings or table_service.has_type_record(project, TABLE_ALL))
            else ""
        )
        table_source = self._professional_table_source(subjects, loaded_ratings.qctable)
        long_results = RatingService.attach_master_columns_to_long(
            RatingService.professional_long_results(
                loaded_ratings.original_table
            ),
            subjects,
        )
        rules = parse_association_rules(settings.get("result_associations", []))
        association_sources = MappingProxyType({})
        association_values: pd.DataFrame | None = None
        association_warnings: list[str] = []
        if rules:
            # Rules read the results table itself (list + result columns),
            # never another rule's output.
            projection, unusable = project_usable_associations(table_source, ratings, rules)
            if unusable and not missing_list_notice:
                association_warnings.extend(unusable)
                association_warnings.append(
                    "可以在质控总名单或质控结果的“结果关联”里修改这些关联，或取消勾选"
                )
            # What went wrong with the data since the rules were saved (a
            # target row now matching several sources, generated names that
            # clash) is shown, not hidden, and never stops the project from
            # opening: the rules can only be changed in an open project.
            association_warnings.extend(
                conflict_message(conflict)
                if conflict.kind == CONFLICT_NAMES
                else f"{conflict_message(conflict)}。这些目标行的关联列暂时留空"
                for conflict in projection.conflicts
            )
            values_by_identity = projection.columns.set_index("easyqcid")
            # A list column or a constant named like an associated column
            # (added after the rule, e.g. by an import or by hand): the list's
            # column and the constant win, the associated column is left out.
            hidden = sorted(
                column for column in map(str, values_by_identity.columns)
                if column in table_source.columns or column in long_results.columns
                or column in constants
            )
            if hidden:
                values_by_identity = values_by_identity.drop(columns=hidden)
                association_warnings.append(
                    f"这些关联列与名单中的列或常量重名，没有显示：{'、'.join(hidden)}。"
                    "请在结果关联里改新列名，或改掉名单中的列名、常量名"
                )
            for column in values_by_identity.columns:
                table_source[column] = table_source["easyqcid"].map(values_by_identity[column])
                long_results[column] = long_results["easyqcid"].map(values_by_identity[column])
            association_sources = MappingProxyType(dict(projection.sources_by_easyqcid))
            # Module code and module filters read these columns too: joined
            # onto the list once here, for every module that reads them.
            association_values = values_by_identity
        module_table = module_variable_table(subjects, association_values)
        constant_values = resolve_constants(constants, project.path)
        if PROJECT_DIR not in constants and PROJECT_DIR in module_table.columns:
            # The list's own column of that name is the one commands mean.
            del constant_values[PROJECT_DIR]
        circle = find_circle(constants)
        if circle:
            association_warnings.append(
                f"常量互相引用成了一圈，算不出值：{' → '.join(circle)}。"
                "用到它们的命令会出错，请在“常量设置”里改正"
            )
        missing_modules = prepared.missing_modules
        # Made columns are the results page's own: the list page, modules and
        # associations do not see them.
        results = self._with_result_columns(
            project, table_source, parse_result_columns(settings.get(RESULT_COLUMNS, [])),
            constants,
        )
        list_view = self._with_profiles(TableViewService(table_source))
        wide_view = list_view
        if results.names:
            wide_view = self._with_profiles(TableViewService(results.table))
            made = results.table.set_index("easyqcid")[list(results.names)]
            for column in made.columns:
                long_results[column] = long_results["easyqcid"].map(made[column])
        # The list page shows the list; the ratings are one tick away.
        rating_columns = [
            column for column in map(str, table_source.columns)
            if RESULT_COLUMN.fullmatch(column) and column not in subjects.columns
        ]
        return PreparedProjectContext(
            project_load=prepared,
            project_names=tuple(self.configuration_service.project_service.list_all()),
            subjects=subjects,
            constants=deepcopy(constants),
            constant_values=constant_values,
            modules=typed_modules,
            ratings=ratings,
            rating_positions_by_easyqcid=self._index_rating_positions(ratings),
            table_view_service=list_view.hiding(rating_columns),
            long_results_table_view_service=self._with_profiles(
                TableViewService(long_results)
            ),
            association_rules=rules,
            association_sources=association_sources,
            results_table_view_service=wide_view,
            result_columns=results.states,
            association_columns=(
                ()
                if association_values is None
                else tuple(map(str, association_values.columns))
            ),
            module_table=module_table,
            module_progress=module_progress(typed_modules, module_table, ratings),
            load_warnings=(
                self._missing_file_warnings(project, missing_modules, missing_list_notice)
                + tuple(association_warnings)
            ),
            missing_modules=missing_modules,
            missing_list_notice=missing_list_notice,
        )

    def _with_result_columns(
        self,
        project: Project,
        table: pd.DataFrame,
        columns: tuple[ResultColumn, ...],
        constants: Mapping[str, Any],
    ) -> ResultTable:
        """``table`` with the columns people added to the results table."""

        values = None
        if any(column.kind == PYTHON for column in columns):
            try:
                values = self.configuration_service.table_service.load_table(
                    project, RESULT_VALUES
                )
            except TableServiceError as exc:
                # They can be made again: no reason to keep the project shut.
                log_warning(f"The kept values of Python columns cannot be read: {english_text(str(exc))}")
        return add_result_columns(
            table, columns, values=values, constants=resolve_constants(constants, project.path)
        )

    def results_frame(self, before: ResultColumn | None = None) -> pd.DataFrame:
        """The wide results table now; only the added columns before ``before``."""

        configuration = self.configuration_service
        project = configuration.current_project
        if project is None:
            raise ProjectContextError("未打开项目")
        columns = configuration.result_columns()
        if before is not None:
            if before not in columns:
                raise ProjectContextError("新增的列已经变了，请重新打开窗口")
            columns = columns[: columns.index(before)]
        return self._with_result_columns(
            project,
            self._derive_table(project, configuration.subjects()),
            columns,
            configuration.constants(),
        ).table

    def _missing_file_warnings(
        self,
        project: Project,
        missing_modules: tuple[str, ...],
        missing_list_notice: str,
    ) -> tuple[str, ...]:
        """Say which files of the project are gone; what is left still opens."""

        warnings = []
        if not project.settings_path.exists():
            warnings.append(
                f"设置文件不见了：{project.settings_path}。名单、模块和评分都还在；常量、结果关联和本项目的代码模板请检查一遍。"
                "有备份就放回去，再点“刷新项目”；没有的话，下次保存设置时会重新写出这个文件。"
            )
        if missing_modules:
            warnings.append(ProjectService.missing_modules_message(project, missing_modules))
        if missing_list_notice:
            warnings.append(missing_list_notice)
        return tuple(warnings)

    @staticmethod
    def _with_profiles(service: TableViewService) -> TableViewService:
        """Return ``service`` with its column profiles computed.

        ``TableViewService.profiles`` is computed by its first reader. Every
        ``prepare_*`` reads it here, off the GUI thread, so activating the
        context and building its panels never profiles a table.
        """

        # Reading the property is the point: it computes and caches them.
        service.profiles
        return service

    @classmethod
    def _validate_subjects(
        cls,
        frame: pd.DataFrame,
        constants: dict[str, Any],
    ) -> pd.DataFrame:
        if not isinstance(frame, pd.DataFrame):
            raise TypeError("Subjects must be a pandas DataFrame")
        if frame.columns.has_duplicates:
            raise ConfigurationError("质控总名单有重复的列")
        if "easyqcid" not in frame.columns:
            raise ConfigurationError("名单里必须有 easyqcid 这一列。")
        result = frame.copy(deep=True)
        identities = tuple(cls._validated_easyqcid(value) for value in result["easyqcid"])
        duplicates = sorted(
            identity for identity, count in Counter(identities).items() if count > 1
        )
        if duplicates:
            raise ProjectContextError(f"质控总名单有重复的 easyqcid: {duplicates}")
        casefolded: dict[str, str] = {}
        case_collisions: set[tuple[str, str]] = set()
        for identity in identities:
            prior = casefolded.setdefault(identity.casefold(), identity)
            if prior != identity:
                case_collisions.add(tuple(sorted((prior, identity))))
        if case_collisions:
            raise ProjectContextError(
                f"质控总名单有只差大小写的 easyqcid: {sorted(case_collisions)}"
            )
        collisions = sorted(set(map(str, result.columns)) & set(constants))
        if collisions:
            raise ConfigurationError(f"质控总名单的列与常量重名: {collisions}")
        # An empty Python list infers float64, which cannot join the textual
        # identity column of an empty results table during first project load.
        result["easyqcid"] = pd.Series(identities, index=result.index, dtype=object)
        return result

    @staticmethod
    def _professional_table_source(
        subjects: pd.DataFrame,
        aggregated: pd.DataFrame,
    ) -> pd.DataFrame:
        """Project user-facing rating facts without serializing nested payloads.

        Full legacy module metadata remains authoritative in rating JSON.  The
        Table surface shows subject fields plus review values/status metadata;
        command templates, button dictionaries, schema labels and file paths
        are deliberately not rendered as JSON-like cells.
        """

        return association_table(subjects, aggregated)

    def _load_rating_state(
        self,
        project: Project,
        subjects: pd.DataFrame,
    ) -> LoadedRatingsState:
        """load_state guarded by a cheap on-disk fingerprint cache.

        Parsing every rating JSON dominates dialog-open and refresh latency;
        the fingerprint (project identity + subjects columns and content
        hash + per-file mtime_ns/size walk of RatingFiles) lets an unchanged
        state be reused.
        Rating writes replace files atomically, so any save invalidates it.
        Callers only consume copies of the cached frames (verified: preview,
        derive and prepare_initial all pass them through copy-producing
        projections), so the cached object is never handed out mutated.
        """

        # Hash the frame as loaded: astype(object) boxes every numeric cell
        # and slows this cache key by two orders of magnitude.
        subjects_hash = int(pd.util.hash_pandas_object(subjects, index=True).sum())
        entries: list[tuple] = []
        rating_dir = os.fspath(project.rating_dir)
        for root, _dirs, file_names in os.walk(rating_dir):
            for name in file_names:
                file_path = os.path.join(root, name)
                try:
                    info = os.stat(file_path)
                except OSError:
                    continue
                entries.append((file_path, info.st_mtime_ns, info.st_size))
        # The columns are part of the key: the value hash does not see them,
        # so two lists that differ only by columns (every header-only list
        # hashes to 0) would otherwise share one cached rating state.
        fingerprint = (
            str(project.path),
            subjects_hash,
            tuple(sorted(entries)),
            tuple(map(str, subjects.columns)),
        )
        with self._rating_state_lock:
            cache = self._rating_state_cache
            if cache is not None and cache[0] == fingerprint:
                return cache[1]
        loaded = RatingService(
            project, record_cache=self._rating_record_cache
        ).load_state(subjects)
        with self._rating_state_lock:
            self._rating_state_cache = (fingerprint, loaded)
        return loaded

    def derive_rating_aware_subject_column(
        self,
        request: DerivedColumnFormula,
        *,
        expected_context_revision: int | None = None,
        overwrite: bool = False,
        notify: bool = True,
        rows: tuple[str, ...] | None = None,
        from_results: bool = False,
    ) -> str:
        """Persist one master column derived from the current rating results.

        Purpose: extend the master list with a snapshot column whose EasyQC
        Formula may reference rating result columns (``module.rater.…``) and
        associated columns.
        Input: DerivedColumnFormula plus the context revision the caller
        previewed against; the evaluation frame is rebuilt from current
        subjects and ratings inside Core, never trusted from the GUI.
        ``rows`` (easyqcids a table filter showed) computes only those rows.
        ``from_results``: the formula may also use the columns added to the
        results table.
        Output: the persisted column name.
        Side effects: revision-checked write of the master list via
        ConfigurationService; optional subjects-changed publication.
        Errors: a stale expected revision raises ProjectContextError before
        any write; formula/validation failures raise ConfigurationError.
        Split trigger: formula evaluation and persistence stay in
        ConfigurationService; rating aggregation and revision guards stay here.
        """
        if expected_context_revision is not None:
            try:
                expected = int(expected_context_revision)
            except (TypeError, ValueError) as exc:
                raise ProjectContextError(
                    f"无效的项目数据版本号: {expected_context_revision!r}"
                ) from exc
            if expected != self._context_revision:
                raise ProjectContextError(
                    "项目数据已刷新(名单或评分已变化),请重开新增列窗口后重试"
                )
        project = self.configuration_service.current_project
        if project is None:
            raise ProjectContextError("未打开项目,无法按结果派生名单列")
        if from_results:
            aggregated = self.results_frame()
        else:
            aggregated = self._derive_table(project, self.configuration_service.subjects())
        return self.configuration_service.derive_subject_column_from_results(
            request,
            aggregated,
            overwrite=overwrite,
            notify=notify,
            rows=rows,
        )

    def _derive_table(self, project: Project, subjects: pd.DataFrame) -> pd.DataFrame:
        """The list, its rating results and its associated columns, now.

        The same columns the results table shows, so a formula can use what
        the user sees. An associated column named like a list column or a
        constant is left out here too.
        """

        loaded = self._load_rating_state(project, subjects)
        table = self._professional_table_source(subjects, loaded.qctable)
        settings = self.configuration_service.project_service.settings
        rules = parse_association_rules(settings.get("result_associations", []))
        if not rules:
            return table
        projection, _ = project_usable_associations(table, tuple(loaded.ratings), rules)
        values = projection.columns.set_index("easyqcid")
        taken = {*map(str, table.columns), *settings.get("constants", {})}
        for column in values.columns:
            if str(column) not in taken:
                table[column] = table["easyqcid"].map(values[column])
        return table

    def python_master_source(
        self, *, from_results: bool = False
    ) -> tuple[pd.DataFrame, frozenset[str], str | None]:
        """Return master list plus read-only result columns for a Python run.

        Output: the full frame, the names of the rating result and associated
        columns (read-only for the script) and the master-list revision a
        later write must match. ``from_results`` adds the columns made in the
        results table, read-only too.
        """
        project = self.configuration_service.current_project
        if project is None:
            raise ProjectContextError("未打开项目，无法运行 Python")
        subjects, revision = self.configuration_service.python_session_source()
        frame = self.results_frame() if from_results else self._derive_table(project, subjects)
        subject_columns = {str(column) for column in subjects.columns}
        readonly = frozenset(
            str(column) for column in frame.columns if str(column) not in subject_columns
        )
        return frame, readonly, revision

    def rating_aware_preview_frame(self, limit: int | None = 10) -> pd.DataFrame:
        """Return the columns a formula may use (``limit`` rows; None: all).

        List, rating result and associated columns, as the write reads them.

        Dialog preview source only: commits re-validate against the live
        context revision, so this frame is never an input of record.
        """
        subjects = self.configuration_service.subjects()
        project = self.configuration_service.current_project
        if project is None:
            frame = subjects
        else:
            frame = self._derive_table(project, subjects)
        if limit is not None:
            frame = frame.head(max(int(limit), 0))
        return frame.copy(deep=True)

    @staticmethod
    def _validated_easyqcid(value: Any) -> str:
        try:
            return validate_easyqcid(value)
        except RatingIdentityError as exc:
            raise ProjectContextError(str(exc)) from exc

    @classmethod
    def _normalize_identity(cls, value: Any) -> str:
        if value in (None, ""):
            return ""
        return cls._validated_easyqcid(value)

    @staticmethod
    def _validate_module_identity(module: QCModule) -> None:
        try:
            validate_module_name(module.name)
            if module.rater not in (None, ""):
                validate_rater(module.rater)
        except RatingIdentityError as exc:
            raise ProjectContextError(str(exc)) from exc

    @staticmethod
    def _validated_rating_identity(
        module_name: Any,
        rater: Any,
        easyqcid: Any,
    ) -> tuple[str, str, str]:
        try:
            identity = validate_rating_identity(module_name, rater, easyqcid)
        except RatingIdentityError as exc:
            raise ProjectContextError(str(exc)) from exc
        return identity.module_name, identity.rater, identity.easyqcid

    @classmethod
    def _index_rating_positions(
        cls,
        ratings: tuple[Rating, ...],
    ) -> Mapping[str, tuple[int, ...]]:
        positions: dict[str, list[int]] = {}
        for position, rating in enumerate(ratings):
            identity = cls._normalize_identity(rating.easyqcid)
            if not identity:
                raise ProjectContextError("Rating snapshot contains a blank easyqcid")
            positions.setdefault(identity, []).append(position)
        return MappingProxyType(
            {
                identity: tuple(identity_positions)
                for identity, identity_positions in positions.items()
            }
        )

    @classmethod
    def _ratings_for_identity(
        cls,
        snapshot: ProjectContextSnapshot,
        identity: str,
    ) -> tuple[Rating, ...]:
        positions = snapshot.rating_positions_by_easyqcid.get(identity, ())
        if any(
            position < 0 or position >= len(snapshot.ratings)
            for position in positions
        ):
            raise ProjectContextError("QC rating snapshot index is inconsistent")
        ratings = tuple(snapshot.ratings[position] for position in positions)
        if any(rating.easyqcid != identity for rating in ratings):
            raise ProjectContextError("QC rating snapshot index is inconsistent")
        return ratings

    def _validate_current_snapshot(self, snapshot: ProjectContextSnapshot) -> None:
        project = self.configuration_service.current_project
        current_identity = (
            (project.name, self._canonical_path(project.path))
            if project is not None
            else None
        )
        snapshot_identity = (
            (snapshot.project_name, snapshot.project_path)
            if snapshot.project_path is not None
            else None
        )
        if (
            snapshot.context_revision != self._context_revision
            or snapshot.view_revision != self._view_revision
            or snapshot_identity != self._identity
            or current_identity != self._identity
        ):
            raise ProjectContextError("项目内容已经更新，请刷新项目后再试")

    def qc_row_context(
        self,
        snapshot: ProjectContextSnapshot,
        easyqcid: str,
    ) -> QcRowContext:
        """Resolve snapshot-backed module and rating facts for one exact row."""

        self._validate_current_snapshot(snapshot)
        identity = self._normalize_identity(easyqcid)
        if not identity:
            raise ProjectContextError(
                f"当前项目里没有这一条: {identity}"
            )
        selected_subject = snapshot.module_table.loc[
            snapshot.module_table["easyqcid"].eq(identity)
        ].copy(deep=True)
        if selected_subject.empty:
            raise ProjectContextError(
                f"当前项目里没有这一条: {identity}"
            )
        if len(selected_subject) > 1:
            raise ProjectContextError(
                f"当前项目里有几条同名的: {identity}"
            )

        module_entries = []
        module_order = {
            module.name: index for index, module in enumerate(snapshot.modules)
        }
        module_labels = {
            module.name: str(module.label or module.name).strip()
            for module in snapshot.modules
        }
        for module in snapshot.modules:
            try:
                expression = normalize_module_filter(module.to_legacy_dict())
                enabled = identity in resolve_module_filter_identities(
                    selected_subject,
                    expression,
                )
            except (TypeError, ValueError) as exc:
                raise ProjectContextError(
                    f"质控模块 '{module.name}' 的筛选无效: {exc}"
                ) from exc
            module_entries.append(
                QcModuleMenuEntry(
                    module_name=module.name,
                    label=str(module.label or module.name),
                    enabled=enabled,
                    disabled_reason=(
                        ""
                        if enabled
                        else "该条目不在此模块的独立质控名单中"
                    ),
                    read_only=bool(module.watch_mode or module.rater in (None, "")),
                )
            )

        record_entries = []
        for rating in self._ratings_for_identity(snapshot, identity):
            payload = rating.to_legacy_dict()
            module_name = self._normalize_identity(rating.module_name)
            rater = self._normalize_identity(rating.rater)
            record_entries.append(
                QcRecordMenuEntry(
                    easyqcid=identity,
                    module_name=module_name,
                    module_label=str(
                        payload.get("label")
                        or module_labels.get(module_name)
                        or module_name
                    ),
                    rater=rater,
                    recorded_at=rating.time,
                )
            )
        record_entries.sort(
            key=lambda entry: (
                module_order.get(entry.module_name, len(module_order)),
                entry.module_name.casefold(),
                entry.rater.casefold(),
            )
        )
        linked_modules = []
        linked_records = []
        local_record_keys = {record.key for record in record_entries}
        seen = set()
        for source in snapshot.association_sources.get(identity, ()):
            key = (source.easyqcid, source.module_name, source.rater)
            if key in seen:
                continue
            seen.add(key)
            source_module = next((m for m in snapshot.modules if m.name == source.module_name), None)
            if source_module is not None and not (
                source.easyqcid == identity and source.rater == source_module.rater
            ):
                source_row = snapshot.module_table.loc[
                    snapshot.module_table["easyqcid"].eq(source.easyqcid)
                ]
                enabled = source.easyqcid in resolve_module_filter_identities(
                    source_row, normalize_module_filter(source_module.to_legacy_dict()),
                )
                linked_modules.append(QcModuleMenuEntry(
                    module_name=source.module_name, label=str(source_module.label or source.module_name),
                    enabled=enabled, disabled_reason="" if enabled else "该条目不在此模块的独立质控名单中",
                    read_only=True, easyqcid=source.easyqcid, rater=source.rater,
                ))
            for rating in self._ratings_for_identity(snapshot, source.easyqcid):
                if (rating.module_name == source.module_name and rating.rater == source.rater
                        and key not in local_record_keys):
                    linked_records.append(QcRecordMenuEntry(
                        easyqcid=source.easyqcid, module_name=source.module_name,
                        module_label=str((rating.module_payload or {}).get("label") or source.module_name),
                        rater=source.rater, recorded_at=rating.time,
                    ))
        try:
            return QcRowContext(
                easyqcid=identity,
                modules=tuple(module_entries),
                records=tuple(record_entries),
                linked_modules=tuple(linked_modules), linked_records=tuple(linked_records),
            )
        except (TypeError, ValueError) as exc:
            raise ProjectContextError(f"Invalid QC row context: {exc}") from exc

    def rating_history(
        self,
        snapshot: ProjectContextSnapshot,
        *,
        easyqcid: str,
        module_name: str,
        rater: str,
    ) -> list[Any]:
        """The history in one rating file as it is on disk now."""

        self._validate_current_snapshot(snapshot)
        if snapshot.project_path is None:
            return []
        module_key, rater_key, identity = self._validated_rating_identity(
            module_name, rater, easyqcid
        )
        return read_history(
            canonical_rating_path(
                snapshot.project_path / "RatingFiles",
                RatingIdentity(module_key, rater_key, identity),
            )
        )

    def create_qc_record_workflow(
        self,
        snapshot: ProjectContextSnapshot,
        *,
        easyqcid: str,
        module_name: str,
        rater: str,
        code_executor: CodeExecutor | None = None,
    ) -> QcWorkflowService:
        """Create a complete saved-schema workflow for one accepted rating."""

        self._validate_current_snapshot(snapshot)
        module_key, rater_key, identity = self._validated_rating_identity(
            module_name,
            rater,
            easyqcid,
        )
        matches = [
            rating
            for rating in self._ratings_for_identity(snapshot, identity)
            if (
                rating.easyqcid,
                rating.module_name,
                rating.rater,
            )
            == (identity, module_key, rater_key)
        ]
        if not matches:
            raise ProjectContextError(
                "找不到这条质控记录，请刷新结果后再试"
            )
        if len(matches) > 1:
            raise ProjectContextError(
                "Historical QC record is ambiguous in the current snapshot"
            )

        matching_rows = snapshot.module_table.loc[
            snapshot.module_table["easyqcid"].eq(identity)
        ]
        if len(matching_rows) != 1:
            raise ProjectContextError(
                f"当前项目里没有这一条: {identity}"
            )
        payload = deepcopy(matches[0].to_legacy_dict())
        if (
            payload.get("easyqcid") != identity
            or payload.get("name") != module_key
            or payload.get("rater") != rater_key
        ):
            raise ProjectContextError(
                "Historical QC payload does not match its snapshot identity"
            )
        saved_module = QCModule.from_legacy_dict(deepcopy(payload))
        try:
            expression = normalize_module_filter(payload)
            requested = resolve_module_filter_identities(
                snapshot.module_table,
                expression,
            )
        except (TypeError, ValueError) as exc:
            raise ProjectContextError(
                f"质控模块 '{module_key}' 的筛选无效: {exc}"
            ) from exc
        if not requested:
            raise ProjectContextError(
                f"模块筛选没有匹配的条目: {module_key}"
            )
        if identity not in requested:
            raise ProjectContextError(
                f"这一条不在模块的质控名单里: {identity}"
            )
        source_ids = tuple(
            self._normalize_identity(value) for value in snapshot.module_table["easyqcid"]
        )
        positions = {
            subject_identity: index
            for index, subject_identity in enumerate(source_ids)
        }
        ordered_subjects = snapshot.module_table.iloc[
            [positions[subject_identity] for subject_identity in requested]
        ].reset_index(drop=True)
        rating_dir = (
            snapshot.project_path / "RatingFiles" / module_key / rater_key
            if snapshot.project_path is not None and rater_key
            else None
        )
        return QcWorkflowService(
            saved_module,
            ordered_subjects,
            association_columns=snapshot.association_columns,
            rating_dir=rating_dir,
            constants=snapshot.constant_values,
            rating_service=self.rating_service,
            code_executor=code_executor if code_executor is not None else self.code_executor,
            initial_easyqcid=identity,
            event_bus=self.event_bus,
            event_context={
                "context_revision": snapshot.context_revision,
                "project_name": snapshot.project_name,
                "project_path": str(snapshot.project_path),
            },
            queue_summaries=self._qc_queue_summaries(
                snapshot,
                saved_module,
                requested,
            ),
            initial_read_only=True,
        )

    def create_qc_workflow(
        self,
        snapshot: ProjectContextSnapshot,
        *,
        module_name: str,
        initial_easyqcid: str,
        navigation_ids: tuple[str, ...] | None = None,
        rater_override: str | None = None,
        code_executor: CodeExecutor | None = None,
        initial_read_only: bool = False,
    ) -> QcWorkflowService:
        """Create one workflow from a validated snapshot and ordered identity queue."""

        self._validate_current_snapshot(snapshot)
        try:
            module_key = validate_module_name(module_name)
        except RatingIdentityError as exc:
            raise ProjectContextError(str(exc)) from exc
        configured_module = next(
            (item for item in snapshot.modules if item.name == module_key),
            None,
        )
        if configured_module is None:
            raise ProjectContextError(f"质控模块不存在: {module_name}")
        module = deepcopy(configured_module)
        if rater_override is not None:
            try:
                module.rater = validate_rater(rater_override)
            except RatingIdentityError as exc:
                raise ProjectContextError(str(exc)) from exc

        source_ids = tuple(
            self._normalize_identity(value) for value in snapshot.module_table["easyqcid"]
        )
        positions = {identity: index for index, identity in enumerate(source_ids)}
        if navigation_ids is None:
            requested = self.resolve_module_queue(snapshot, module_name)
            if not requested:
                raise ProjectContextError(
                    f"模块筛选没有匹配的条目: {module_name}"
                )
        else:
            requested = tuple(
                self._validated_easyqcid(value) for value in navigation_ids
            )
        if not requested:
            raise ProjectContextError("QC navigation requires at least one easyqcid")
        if any(not identity for identity in requested):
            raise ProjectContextError("QC navigation contains a blank easyqcid")
        duplicates = sorted(
            identity for identity, count in Counter(requested).items() if count > 1
        )
        if duplicates:
            raise ProjectContextError(f"QC navigation contains duplicate easyqcid: {duplicates}")
        foreign = [identity for identity in requested if identity not in positions]
        if foreign:
            raise ProjectContextError(
                f"QC navigation easyqcid is not in the current project: {foreign}"
            )
        initial = self._normalize_identity(initial_easyqcid)
        if initial not in requested:
            raise ProjectContextError(
                f"Initial easyqcid is not in the applied QC navigation queue: {initial}"
            )

        ordered_subjects = snapshot.module_table.iloc[
            [positions[identity] for identity in requested]
        ].reset_index(drop=True)
        rater = self._normalize_identity(module.rater)
        rating_dir = (
            snapshot.project_path / "RatingFiles" / module.name / rater
            if snapshot.project_path is not None and rater
            else None
        )
        queue_summaries = self._qc_queue_summaries(
            snapshot,
            module,
            requested,
        )
        return QcWorkflowService(
            module,
            ordered_subjects,
            association_columns=snapshot.association_columns,
            rating_dir=rating_dir,
            constants=snapshot.constant_values,
            rating_service=self.rating_service,
            code_executor=code_executor if code_executor is not None else self.code_executor,
            initial_easyqcid=initial,
            event_bus=self.event_bus,
            event_context={
                "context_revision": snapshot.context_revision,
                "project_name": snapshot.project_name,
                "project_path": str(snapshot.project_path),
            },
            queue_summaries=queue_summaries,
            initial_read_only=initial_read_only,
        )

    @property
    def command_executor(self):
        """Own command-only processes independently from the current QC session."""
        if self._command_executor is None:
            self._command_executor = CodeExecutor(
                shell_enabled=self.code_executor.shell_enabled,
                timeout=self.code_executor.timeout, system=self.code_executor.system,
            )
        return self._command_executor

    def launch_row_command(
        self, snapshot, easyqcid, module_name, *, rater_override=None, close_previous=False,
    ):
        """Execute one applicable source row; never save a rating or close QC.

        Viewers opened this way stay open by default, so several items can be
        compared; ``close_previous`` first closes the ones opened this way
        before. The module's "close before relaunch" switch applies to QC
        sessions, not here.
        """
        context = self.qc_row_context(snapshot, easyqcid)
        entry = next((m for m in context.modules if m.module_name == module_name), None)
        if entry is None or not entry.enabled:
            raise ProjectContextError("该条目不在此模块的独立质控名单中")
        executor = self.command_executor
        if isinstance(executor, CodeExecutor):
            executor.set_shell_enabled(self.code_executor.shell_enabled)
        workflow = self.create_qc_workflow(
            snapshot, module_name=module_name, initial_easyqcid=easyqcid,
            navigation_ids=(easyqcid,), rater_override=rater_override, code_executor=executor,
        )
        # Only the long-lived executor owns these processes. No ephemeral
        # window is created and workflow.close() must not terminate them here.
        plan = workflow.viewer_plan()
        # This independent executor may own earlier, uncontrolled commands.
        # A failed new launch must not call the QC session's broad cleanup.
        return executor.start_commands(
            plan.commands, control=bool(close_previous), shell=plan.shell,
            shells=plan.shells,
            output_contexts={
                key: ViewerExecutionContext(
                    module_name=module_name,
                    rater=workflow.current_module.rater or "",
                    easyqcid=easyqcid, command_index=key,
                )
                for key in plan.commands
            },
        )

    def close_row_commands(self) -> None:
        if self._command_executor is not None:
            self._command_executor.close()
            self._command_executor = None

    def resolve_module_queue(
        self,
        snapshot: ProjectContextSnapshot,
        module_name: str,
    ) -> tuple[str, ...]:
        """Resolve one saved module rule against the module table.

        That is the complete list plus the project's associated columns
        (``结果关联``); the list itself when the project has none.
        """

        self._validate_current_snapshot(snapshot)
        try:
            module_key = validate_module_name(module_name)
        except RatingIdentityError as exc:
            raise ProjectContextError(str(exc)) from exc
        module = next(
            (item for item in snapshot.modules if item.name == module_key),
            None,
        )
        if module is None:
            raise ProjectContextError(
                f"质控模块不存在: {module_name}"
            )
        try:
            payload = module.to_legacy_dict()
            return resolve_module_filter_identities(
                snapshot.module_table,
                normalize_module_filter(payload),
                module_order(payload),
            )
        except (TypeError, ValueError) as exc:
            raise ProjectContextError(
                f"质控模块 '{module_name}' 的筛选或排序无效: {exc}"
            ) from exc

    @classmethod
    def _qc_queue_summaries(
        cls,
        snapshot: ProjectContextSnapshot,
        module: QCModule,
        identities: tuple[str, ...],
    ) -> dict[str, tuple[str, str, tuple[bool, ...]]]:
        """Project accepted rating facts into compact queue display values.

        Per identity: score text, checked tag labels, and one bool per module
        tag (in the module's tag order) for the queue's tag column.
        """

        rater = cls._normalize_identity(module.rater)
        if not rater:
            return {}
        service = snapshot.table_view_service
        available = {profile.name for profile in service.profiles}
        prefix = f"{module.name}.{rater}."
        score_columns = tuple(
            column
            for key in module.scores
            for column in (f"{prefix}score{key}",)
            if column in available
        )
        tag_columns = tuple(
            (column, module.tags[key].label)
            for key in module.tags
            for column in (f"{prefix}tag{key}",)
            if column in available
        )
        if not score_columns and not tag_columns:
            return {}
        selected_columns = (
            "easyqcid",
            *score_columns,
            *(column for column, _label in tag_columns),
        )
        result = service.apply_state(
            service.default_state(page_size=max(1, service.source_total))
        )
        frame = service.get_window(
            result,
            0,
            max(1, service.source_total),
            selected_columns,
        ).dataframe
        normalized_ids = frame["easyqcid"].map(cls._normalize_identity)
        requested = set(identities)
        keep = normalized_ids.isin(requested)
        frame = frame.loc[keep].reset_index(drop=True)
        normalized_ids = normalized_ids.loc[keep].reset_index(drop=True)
        scores = pd.Series("", index=frame.index, dtype="string")
        for column in score_columns:
            values = frame[column].astype("string").fillna("").str.strip()
            scores = cls._join_summary_values(scores, values, " / ")
        tags = pd.Series("", index=frame.index, dtype="string")
        tag_masks = {}
        for column, label in tag_columns:
            mask = cls._summary_tag_mask(frame[column])
            tag_masks[column] = mask
            values = pd.Series("", index=frame.index, dtype="string")
            values.loc[mask] = str(label).strip()
            tags = cls._join_summary_values(tags, values, QUEUE_TAG_SEPARATOR)
        absent = pd.Series(False, index=frame.index)
        flag_columns = [
            tag_masks.get(f"{prefix}tag{key}", absent).tolist()
            for key in module.tags
        ]
        flags = (
            list(zip(*flag_columns))
            if flag_columns
            else [()] * len(frame.index)
        )
        return {
            identity: (str(score), str(tag), tuple(bool(state) for state in states))
            for identity, score, tag, states in zip(normalized_ids, scores, tags, flags)
        }

    @staticmethod
    def _join_summary_values(
        existing: pd.Series,
        values: pd.Series,
        separator: str,
    ) -> pd.Series:
        both = existing.ne("") & values.ne("")
        combined = existing.where(values.eq(""), values)
        combined.loc[both] = existing.loc[both] + separator + values.loc[both]
        return combined

    @staticmethod
    def _summary_tag_mask(series: pd.Series) -> pd.Series:
        if ptypes.is_bool_dtype(series.dtype):
            return series.fillna(False).astype(bool)
        if ptypes.is_numeric_dtype(series.dtype):
            return series.fillna(0).ne(0)
        return (
            series.astype("string")
            .fillna("")
            .str.strip()
            .str.casefold()
            .isin({"true", "1", "yes"})
        )


__all__ = [
    "ProjectContextError",
    "ProjectContextService",
    "ProjectContextSnapshot",
    "PreparedProjectContext",
    "module_variable_table",
]
