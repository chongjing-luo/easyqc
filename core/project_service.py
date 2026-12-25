from __future__ import annotations

import os
import re
from copy import deepcopy
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from types import MappingProxyType
from typing import Any

from core.event_bus import EventBus, Event, EventType
from core.module_repository import (
    ModuleRecord,
    ModuleRepository,
    ModuleRepositoryError,
)
from models.project import Project, ProjectRegistry
from core.rating_identity import validate_module_name, validate_rater
from models.qcmodule import QCModule, Score, Tag
from utils.file_utils import FileUtils, unparsable_reason
from utils.validators import validate_project_name


MODULE_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{1,32}$")


@dataclass(frozen=True)
class PreparedProjectLoad:
    """Parsed candidate that has not changed the active project/settings pair."""

    project: Project
    settings: dict[str, Any]
    # Modules whose files are gone while the settings file still has a copy.
    missing_modules: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProjectSettingsState:
    """Detached project/settings authority captured before background work."""

    project_name: str
    project_path: Path
    settings: dict[str, Any]


class ProjectStateConflictError(ValueError):
    """Raised when an optimistic settings write no longer owns current state."""


class ProjectDiskStateConflictError(ProjectStateConflictError):
    """Disk settings diverged from memory; additive flows may reload+retry."""


def _without_module_mirror(settings: object) -> object:
    """``settings`` without ``qcmodule``, the section that only mirrors ``modules/``."""

    if not isinstance(settings, dict):
        return settings
    return {key: value for key, value in settings.items() if key != "qcmodule"}


class ProjectService:
    def __init__(self, registry_path: Path, event_bus: EventBus | None = None) -> None:
        self.registry_path = Path(registry_path)
        # ``projects.json`` as this process last read or wrote it, ``None`` when
        # there was none. Every registry write is reconciled against it.
        self._registry_on_disk: dict[str, Any] | None = None
        self.registry = self._load_registry()
        self.current: Project | None = None
        self._settings: dict[str, Any] = {}
        self._state_lock = RLock()
        # Typed event bus (P1-C, AC-10). Created internally if not injected so
        # CLI/tests that do not supply one still work; GUI injects a shared bus.
        self.event_bus = event_bus or EventBus()

    @property
    def current_project(self) -> Project | None:
        return self.current

    @property
    def settings(self) -> Mapping[str, Any]:
        return MappingProxyType(self._settings)

    def create(self, name: str, path: Path) -> Project:
        if not validate_project_name(name):
            raise ValueError(f"项目名不合法: {name}")

        project_path = Path(path)
        if project_path.name != f"easyqc_{name}":
            project_path = project_path / f"easyqc_{name}"
        project = Project(name=name, path=project_path)
        with self._state_lock:
            if name in self.registry.projects:
                raise ValueError(f"项目已存在: {name}")
            target_existed = project_path.exists()
            if target_existed:
                if not project_path.is_dir():
                    raise ValueError(f"项目目标不是目录: {project_path}")
                if next(project_path.iterdir(), None) is not None:
                    raise ValueError(f"项目目标目录非空: {project_path}")

            previous_current = self.current
            previous_settings = self._settings
            previous_projects = dict(self.registry.projects)
            previous_last = self.registry.last_project
            previous_registry_bytes = (
                self.registry_path.read_bytes() if self.registry_path.exists() else None
            )
            registry_attempted = False
            created_files: list[Path] = []
            created_dirs: list[Path] = []
            repository = self._module_repository(project)
            try:
                if not target_existed:
                    project_path.mkdir(parents=True)
                    created_dirs.append(project_path)
                for directory in (project.table_dir, project.rating_dir):
                    directory.mkdir()
                    created_dirs.append(directory)
                self.current = project
                self._settings = self.new_settings()
                with repository.project_write_lock() as lock_path:
                    if lock_path is not None:
                        created_files.append(lock_path)
                    records = self._save_project_locked(repository)
                    created_files.append(project.settings_path)
                    created_files.extend(
                        repository.root / f"{record.module_id}.json"
                        for record in records
                    )
                # Do not register a project until its complete contents exist.
                self.registry.projects[name] = project
                self.registry.last_project = name
                registry_attempted = True
                self._save_registry()
            except Exception:
                self.current = previous_current
                self._settings = previous_settings
                self.registry.projects.clear()
                self.registry.projects.update(previous_projects)
                self.registry.last_project = previous_last
                try:
                    if registry_attempted:
                        self._restore_registry_bytes(previous_registry_bytes)
                    # Never recursively delete a project directory. Unknown
                    # entries must survive and make incomplete rollback visible.
                    for created_file in reversed(created_files):
                        created_file.unlink(missing_ok=True)
                    if repository.root.exists():
                        repository.root.rmdir()
                    for directory in reversed(created_dirs):
                        directory.rmdir()
                except OSError as rollback_exc:
                    raise RuntimeError(
                        f"Project creation rollback incomplete: {project_path}: "
                        f"{rollback_exc}"
                    ) from rollback_exc
                raise
        self.publish_change("settings_saved")
        self._notify("project_changed")
        return project

    def load(self, name: str, *, notify: bool = True) -> Project:
        return self.commit_load(self.prepare_load(name), notify=notify)

    def prepare_load(self, name: str) -> PreparedProjectLoad:
        """Read one project candidate without mutating active service state."""

        if name not in self.registry.projects:
            raise ValueError(
                f"项目列表里没有项目“{name}”。projects.json 可能被手动改过，"
                "请到“项目管理”里重新导入。"
            )
        return self._prepare_project(self.registry.projects[name], allow_missing=True)

    def _prepare_project(
        self, project: Project, *, allow_missing: bool = False
    ) -> PreparedProjectLoad:
        """Validate one project directory without registry or active-state writes.

        With ``allow_missing`` a project opens although its settings file or
        its modules folder is gone: what is left can still be used, and the
        context says what is missing. Without both, nothing says that this is
        a project (an unmounted disk leaves an empty folder), so it is refused.
        """

        if not project.path.is_dir():
            # The whole folder is gone (moved or renamed): say so with the
            # sentence a missing modules folder gets.
            raise FileNotFoundError(
                f"项目文件夹不在原来的位置：{project.path}。"
                "请在“项目管理”里重新导入，或把文件夹改回去"
            )
        repository = self._module_repository(project)
        settings_exist = project.settings_path.exists()
        if not settings_exist and not (allow_missing and repository.root.is_dir()):
            raise FileNotFoundError(
                f"找不到项目的设置文件：{project.settings_path}。"
                "文件可能被移走了，或磁盘没有挂上。放回去以后再打开项目。"
            )

        # Read and validate the candidate before changing the active pair.  A
        # damaged settings file must never leave ``current`` pointing at the
        # new project while ``_settings`` still belongs to the previous one.
        candidate_settings = (
            FileUtils.safe_json_load(project.settings_path)
            if settings_exist
            else self._settings_without_file(project)
        )
        if not isinstance(candidate_settings, dict):
            raise ValueError(f"项目设置必须是对象: {project.settings_path}")
        if candidate_settings.get("schema_version") != 3:
            raise ValueError(
                f"项目设置必须使用 schema_version 3: {project.settings_path}"
            )
        if not repository.root.is_dir() and not (
            allow_missing and self._module_dir_is_gone(repository)
        ):
            raise ValueError(self._missing_module_dir_message(repository))
        records = self._current_module_records(repository, {})
        recorded = self._recorded_modules(candidate_settings) if settings_exist else {}
        candidate_settings["qcmodule"] = repository.settings_mapping(records)
        present = {record.module.name.casefold() for record in records}
        return PreparedProjectLoad(
            project=project,
            settings=deepcopy(candidate_settings),
            missing_modules=tuple(name for name in recorded if name.casefold() not in present),
        )

    def _settings_without_file(self, project: Project) -> dict[str, Any]:
        """Settings of a project whose settings file is gone.

        The open project's are still in memory and the next save writes them
        again, like a registry deleted by hand. Otherwise a new project's.
        """

        with self._state_lock:
            if self.current is not None and self.current.path == project.path:
                return deepcopy(self._settings)
        return self.new_settings()

    def commit_load(
        self,
        prepared: PreparedProjectLoad,
        *,
        notify: bool = True,
    ) -> Project:
        """Atomically accept a previously parsed project candidate."""

        if not isinstance(prepared, PreparedProjectLoad):
            raise TypeError("commit_load requires PreparedProjectLoad")
        registered = self.registry.projects.get(prepared.project.name)
        if registered is None or registered.path != prepared.project.path:
            raise ValueError("Prepared project is no longer registered")
        repository = self._module_repository(prepared.project)
        accepted_settings = deepcopy(prepared.settings)
        module_records = self._current_module_records(repository, prepared.settings)
        accepted_settings["qcmodule"] = repository.settings_mapping(module_records)
        with self._state_lock:
            registered = self.registry.projects.get(prepared.project.name)
            if registered is None or registered.path != prepared.project.path:
                raise ValueError("Prepared project is no longer registered")
            project = prepared.project
            previous_current = self.current
            previous_last_project = self.registry.last_project
            previous_settings = self._settings
            self.current = project
            self.registry.last_project = project.name
            self._settings = accepted_settings
            try:
                if previous_last_project != project.name:
                    self._save_registry()
            except Exception:
                self.current = previous_current
                self.registry.last_project = previous_last_project
                self._settings = previous_settings
                raise
        if notify:
            self._notify("project_changed")
        return project

    def capture_settings_state(self) -> ProjectSettingsState:
        """Return one detached state token for an optimistic settings write."""

        with self._state_lock:
            self._require_current_project()
            project = self.current
            assert project is not None
            return ProjectSettingsState(
                project_name=project.name,
                project_path=Path(project.path),
                settings=deepcopy(self._settings),
            )

    def remove(self, name: str) -> None:
        with self._state_lock:
            if name not in self.registry.projects:
                raise KeyError(name)
            previous_current = self.current
            previous_settings = self._settings
            previous_projects = dict(self.registry.projects)
            previous_last = self.registry.last_project
            previous_registry_bytes = (
                self.registry_path.read_bytes() if self.registry_path.exists() else None
            )
            del self.registry.projects[name]
            if self.registry.last_project == name:
                self.registry.last_project = next(iter(self.registry.projects), None)
            if self.current and self.current.name == name:
                self.current = None
                self._settings = {}
            try:
                self._save_registry()
            except Exception:
                self.current = previous_current
                self._settings = previous_settings
                self.registry.projects.clear()
                self.registry.projects.update(previous_projects)
                self.registry.last_project = previous_last
                try:
                    self._restore_registry_bytes(previous_registry_bytes)
                except OSError as rollback_exc:
                    raise RuntimeError(
                        f"Project removal rollback incomplete: {self.registry_path}: "
                        f"{rollback_exc}"
                    ) from rollback_exc
                raise
        self._notify("project_changed")

    def list_all(self) -> list[str]:
        return list(self.registry.projects.keys())

    def reload_registry(self) -> ProjectRegistry:
        self.registry = self._load_registry()
        if self.current is not None and self.current.name not in self.registry.projects:
            self.current = None
            self._settings = {}
        return self.registry

    def get_modules(self) -> dict[str, QCModule]:
        return {
            key: QCModule.from_legacy_dict(module)
            for key, module in self._settings.get("qcmodule", {}).items()
        }

    def add_module(self, name: str, label: str, index: int | None = None) -> QCModule:
        self._require_current_project()
        self._validate_module_name(name)
        if any(
            str(module.get("name", "")).casefold() == name.casefold()
            for module in self._settings.get("qcmodule", {}).values()
        ):
            raise ValueError(f"模块已存在: {name}")

        module = self.default_module(name, label)
        modules = self._settings.setdefault("qcmodule", {})
        insert_index = (
            index
            if index is not None
            else (max([int(key) for key in modules.keys()] or [0]) + 1)
        )
        self._settings["qcmodule"] = self.add_key(modules, insert_index, module.to_legacy_dict())
        self._notify("modules_changed")
        return module

    def remove_module(self, name: str) -> None:
        self._require_current_project()
        modules = self._settings.get("qcmodule", {})
        index = next((key for key, module in modules.items() if module.get("name") == name), None)
        if index is None:
            raise KeyError(name)
        self._settings["qcmodule"] = self.add_key(modules, int(index))
        self._notify("modules_changed")

    # ---- P2-A1: score / tag / constant CRUD (F-MOD-4 sanctioned paths) ----
    # These let the GUI edit module config without back-door dict mutation
    # (ADR-002). They mirror the legacy adapter semantics: empty shells on
    # add, reindex on delete, no validation here (validation is the GUI's
    # job via validate_score, same as before). Module identity = name.

    def _module_index_by_name(self, name: str) -> str:
        modules = self._settings.get("qcmodule", {})
        index = next((k for k, m in modules.items() if m.get("name") == name), None)
        if index is None:
            raise KeyError(name)
        return index

    def add_score(self, name: str, index: int) -> None:
        """Insert an empty score at position ``index``; existing keys reindex."""
        self._require_current_project()
        qcidx = self._module_index_by_name(name)
        scores = self._settings["qcmodule"][qcidx].setdefault("scores", {})
        self._settings["qcmodule"][qcidx]["scores"] = self.add_key(
            scores, index, {"label": None, "num": None, "num_": None, "value": None}
        )
        self._notify("modules_changed")

    def delete_score(self, name: str, index: int) -> None:
        self._require_current_project()
        qcidx = self._module_index_by_name(name)
        scores = self._settings["qcmodule"][qcidx].get("scores", {})
        self._settings["qcmodule"][qcidx]["scores"] = self.add_key(scores, index)
        self._notify("modules_changed")

    def update_score_fields(self, name: str, score_key: str, **fields: Any) -> None:
        self._require_current_project()
        qcidx = self._module_index_by_name(name)
        self._settings["qcmodule"][qcidx].setdefault("scores", {}).setdefault(score_key, {}).update(fields)
        self._notify("modules_changed")

    def add_tag(self, name: str, index: int) -> None:
        self._require_current_project()
        qcidx = self._module_index_by_name(name)
        tags = self._settings["qcmodule"][qcidx].setdefault("tags", {})
        self._settings["qcmodule"][qcidx]["tags"] = self.add_key(
            tags, index, {"label": None, "value": False}
        )
        self._notify("modules_changed")

    def delete_tag(self, name: str, index: int) -> None:
        self._require_current_project()
        qcidx = self._module_index_by_name(name)
        tags = self._settings["qcmodule"][qcidx].get("tags", {})
        self._settings["qcmodule"][qcidx]["tags"] = self.add_key(tags, index)
        self._notify("modules_changed")

    def update_tag_fields(self, name: str, tag_key: str, **fields: Any) -> None:
        self._require_current_project()
        qcidx = self._module_index_by_name(name)
        self._settings["qcmodule"][qcidx].setdefault("tags", {}).setdefault(tag_key, {}).update(fields)
        self._notify("modules_changed")

    def has_constant(self, name: str) -> bool:
        self._require_current_project()
        return name in self._settings.setdefault("constants", {})

    def constant_items(self):
        self._require_current_project()
        return self._settings.setdefault("constants", {}).items()

    def set_constant(self, name: str, value: Any) -> None:
        self._require_current_project()
        self._settings.setdefault("constants", {})[name] = value
        self._notify("modules_changed")

    def rename_constant(self, old_name: str, new_name: str, value: Any) -> None:
        self._require_current_project()
        constants = self._settings.setdefault("constants", {})
        if old_name != new_name and old_name in constants:
            del constants[old_name]
        constants[new_name] = value
        self._notify("modules_changed")

    def delete_constant(self, name: str) -> None:
        self._require_current_project()
        constants = self._settings.setdefault("constants", {})
        if name in constants:
            del constants[name]
        self._notify("modules_changed")

    def update_module(self, name: str, **kwargs: Any) -> None:
        """Update module CONFIG fields.

        Only durable module configuration keys are sanctioned here. Rating /
        runtime / view state (easyqcid, notes, time, code_exe, scores values, tags
        values, button, showing) is NOT module config — it is per-subject rating
        state or GUI view state and must go through RatingService / the QC page
        controller. Routing it here would persist transient state into the
        settings schema (ADR-002 violation).
        """
        self._require_current_project()
        # Module-config keys: label, rater, code, control, select_filter (existed)
        # + interper (viewer interpreter type — P1-A, F-MOD-4).
        allowed = {"label", "rater", "code", "control", "select_filter", "interper"}
        invalid = set(kwargs) - allowed
        if invalid:
            raise ValueError(f"不允许更新字段: {sorted(invalid)}")
        rater = kwargs.get("rater")
        if rater is not None and rater != "":
            validate_rater(rater)

        for module in self._settings.get("qcmodule", {}).values():
            if module.get("name") == name:
                module.update(kwargs)
                self._notify("modules_changed")
                return
        raise KeyError(name)

    # ---- P2-A gap: project lifecycle + module CRUD helpers (for dialogs migration) ----

    def current_project_name(self) -> str | None:
        current = self.current_project
        return current.name if current is not None else None

    def has_project(self, name: str) -> bool:
        return name in self.registry.projects

    def project_display_rows(self) -> list:
        """Rows for the project combo/list: (name,) tuples."""
        return [(name,) for name in self.registry.projects]

    def import_project_from_dir(
        self,
        output_dir,
        *,
        notify: bool = True,
    ) -> Project:
        """Validate and register exactly one existing schema-v3 project."""

        output_dir = Path(output_dir)
        if not output_dir.is_dir():
            raise FileNotFoundError(f"项目目录不存在: {output_dir}")
        settings_files = sorted(
            path
            for path in output_dir.iterdir()
            if path.is_file()
            and path.name.startswith("settings_")
            and path.name.endswith(".json")
        )
        if not settings_files:
            raise FileNotFoundError(
                f"目录 {output_dir} 不是合法项目路径（缺少 settings_*.json）"
            )
        if len(settings_files) != 1:
            raise ValueError(
                f"项目目录必须包含唯一的 settings_*.json: {output_dir}"
            )
        settings_file = settings_files[0]
        project_name = settings_file.name[9:-5]
        if not validate_project_name(project_name):
            raise ValueError(f"项目名不合法: {project_name}")
        if project_name in self.registry.projects:
            raise ValueError(f"项目已存在: {project_name}")
        resolved_candidate = output_dir.resolve()
        if any(
            existing.path.resolve() == resolved_candidate
            for existing in self.registry.projects.values()
        ):
            raise ValueError(f"项目路径已登记: {output_dir}")

        project = Project(name=project_name, path=output_dir)
        prepared = self._prepare_project(project, allow_missing=True)
        previous_registry = deepcopy(self.registry)
        self.registry.projects[project_name] = project
        try:
            loaded = self.commit_load(prepared, notify=False)
        except Exception:
            self.registry = previous_registry
            raise
        if notify:
            self._notify("project_changed")
        return loaded

    def constants(self) -> dict[str, Any]:
        """Return the constants dict (mutable view for read checks)."""
        return self._settings.setdefault("constants", {})

    def module_name_exists(self, name: str, exclude_name: str | None = None) -> bool:
        modules = self._settings.get("qcmodule", {})
        requested = name.casefold()
        excluded = exclude_name.casefold() if exclude_name is not None else None
        return any(
            str(m.get("name", "")).casefold() == requested
            and requested != excluded
            for m in modules.values()
        )

    def module_index_by_name(self, name: str) -> str | None:
        """Public lookup; returns None if absent (does NOT raise)."""
        modules = self._settings.get("qcmodule", {})
        return next((k for k, m in modules.items() if m.get("name") == name), None)

    def next_module_index(self) -> int:
        modules = self._settings.get("qcmodule", {})
        return max([int(k) for k in modules.keys()] or [0]) + 1

    def module_table_rows(self) -> list[tuple]:
        """Rows for the module list: (index, name, label) tuples."""
        modules = self._settings.get("qcmodule", {})
        return [
            (int(k), m.get("name", ""), m.get("label", ""))
            for k, m in sorted(modules.items(), key=lambda x: int(x[0]))
        ]

    def can_delete_module(self) -> bool:
        return bool(self._settings.get("qcmodule", {}))

    def delete_module(self, index: int) -> None:
        """Delete by numeric index (dialogs passes index). Reindexes remaining."""
        self._require_current_project()
        modules = self._settings.get("qcmodule", {})
        key = str(index)
        if key not in modules:
            raise KeyError(index)
        self._settings["qcmodule"] = self.add_key(modules, int(index))
        self._notify("modules_changed")

    def insert_module(self, index: int, module: dict) -> None:
        """Insert an external module dict at position index (import path)."""
        self._require_current_project()
        modules = self._settings.setdefault("qcmodule", {})
        self._settings["qcmodule"] = self.add_key(modules, int(index), module)
        self._notify("modules_changed")

    def export_module(self, module_name: str, path) -> None:
        """Write a sanitized module copy (rater/easyqcid=None) to path."""
        idx = self._module_index_by_name(module_name)
        module = self._settings["qcmodule"][idx]
        export_copy = deepcopy(module)
        export_copy["rater"] = None
        export_copy["easyqcid"] = None
        FileUtils.safe_json_save(path, export_copy)

    def commit_settings(
        self,
        candidate: Mapping[str, Any],
        *,
        change_event: str = "modules_changed",
        notify: bool = True,
        expected_state: ProjectSettingsState | None = None,
    ) -> None:
        """Atomically persist a copied settings candidate or restore memory."""

        if change_event not in {"modules_changed", "settings_saved"}:
            raise ValueError(f"不支持的设置变更事件: {change_event}")
        if expected_state is not None and not isinstance(
            expected_state,
            ProjectSettingsState,
        ):
            raise TypeError("expected_state must be ProjectSettingsState or None")
        prepared = deepcopy(dict(candidate))
        constants = prepared.get("constants")
        modules = prepared.get("qcmodule")
        if not isinstance(constants, dict):
            raise ValueError("constants 必须是对象")
        if not isinstance(modules, dict):
            raise ValueError("qcmodule 必须是对象")
        names: list[str] = []
        for key, payload in sorted(modules.items(), key=lambda item: int(item[0])):
            if str(int(key)) != str(key):
                raise ValueError(f"模块索引不合法: {key}")
            if not isinstance(payload, dict):
                raise ValueError(f"模块 {key} 必须是对象")
            module = QCModule.from_legacy_dict(payload)
            self._validate_module_name(module.name)
            if module.rater is not None and module.rater != "":
                validate_rater(module.rater)
            names.append(module.name)
        if len({name.casefold() for name in names}) != len(names):
            raise ValueError("模块名称不能重复")

        with self._state_lock:
            self._require_current_project()
            current = self.current
            assert current is not None
            expected = (
                expected_state
                if expected_state is not None
                else ProjectSettingsState(
                    project_name=current.name,
                    project_path=Path(current.path),
                    settings=deepcopy(self._settings),
                )
            )
            if (
                current.name != expected.project_name
                or Path(current.path) != expected.project_path
            ):
                raise ProjectStateConflictError(
                    "project context changed before settings commit"
                )
            if self._settings != expected.settings:
                raise ProjectStateConflictError(
                    "项目设置在这次保存开始之后被另一个操作改过，这次没有保存。请再保存一次。"
                )

            repository = self._module_repository(current)
            # Saving republishes the whole catalog. One that is gone must be
            # reported as missing, not rebuilt from memory or blamed on rating
            # ownership. A project opened without the folder has no modules to
            # lose: its next save makes the folder.
            self._current_module_records(repository, expected.settings)
            with repository.project_write_lock():
                # A settings file deleted while the project is open is written
                # again from memory.
                disk_settings = (
                    FileUtils.safe_json_load(current.settings_path)
                    if current.settings_path.exists()
                    else expected.settings
                )
                # ``qcmodule`` is left out: it only mirrors the modules folder,
                # which the next comparison checks against the catalog itself.
                # A mirror that a module file added or deleted by hand leaves
                # behind would otherwise refuse every save, for good.
                if _without_module_mirror(disk_settings) != _without_module_mirror(
                    expected.settings
                ):
                    raise ProjectDiskStateConflictError(
                        "项目设置在这次保存开始之前被改过（可能是在 EasyQC 之外编辑的，"
                        "或另一个窗口保存的），这次没有保存。请先点“刷新项目”，再保存。"
                    )
                disk_modules = repository.settings_mapping(
                    self._current_module_records(repository, expected.settings)
                )
                if disk_modules != expected.settings.get("qcmodule"):
                    raise ProjectDiskStateConflictError(
                        "项目的模块目录在这次保存开始之前被改过"
                        "（可能是在 EasyQC 之外添加、删除或改动了模块文件），"
                        "这次没有保存。请先点“刷新项目”，再保存。"
                    )

                previous = self._settings
                self._settings = prepared
                try:
                    self._save_project_locked(repository)
                except Exception:
                    self._settings = previous
                    raise
        if notify:
            self.publish_change("settings_saved")
            if change_event != "settings_saved":
                self._notify(change_event)

    def reload_settings(self) -> None:
        """Re-read the current project's settings from disk in place.

        External processes may legitimately rewrite the settings JSON while
        this service still holds an older in-memory copy. Additive flows call
        this before one guarded retry instead of dead-ending the action; the
        current project, registry, and notifications are left untouched.

        The ``qcmodule`` section of the settings JSON is only a mirror of the
        authoritative ``modules/`` catalog. When an external half-write (or a
        git checkout that rewrites one side only) leaves the mirror
        disagreeing with the catalog, every commit would keep failing with
        "项目设置在这次保存开始之前被改过…"; the mirror is
        rewritten from the catalog so the guarded retry can converge.
        """

        with self._state_lock:
            self._require_current_project()
            current = self.current
            assert current is not None
            repository = self._module_repository(current)
            # Taking the writer lease would recreate the rating root under a
            # project folder that is gone: refuse before that.
            self._current_module_records(repository, self._settings)
            with repository.project_write_lock():
                raw_settings = (
                    FileUtils.safe_json_load(current.settings_path)
                    if current.settings_path.exists()
                    else None
                )
                prepared = self._prepare_project(current, allow_missing=True)
                if prepared.missing_modules:
                    # Rewriting the mirror would drop their last copy; the
                    # refresh asks what to do with them.
                    raise ProjectDiskStateConflictError(
                        f"{self.missing_modules_message(current, prepared.missing_modules)}\n"
                        "请先点“刷新项目”，再保存。"
                    )
                self._settings = deepcopy(prepared.settings)
                if (
                    isinstance(raw_settings, dict)
                    and raw_settings.get("qcmodule")
                    != self._settings.get("qcmodule")
                ):
                    self._save_project_locked(repository)

    def save(self, *, notify: bool = True) -> None:
        self._save_registry()
        saved = False
        with self._state_lock:
            current = self.current
            if current is not None:
                repository = self._module_repository(current)
                with repository.project_write_lock():
                    self._save_project_locked(repository)
                saved = True
        if saved and notify:
            self.publish_change("settings_saved")

    def _save_project_locked(
        self, repository: ModuleRepository,
    ) -> tuple[ModuleRecord, ...]:
        """Publish modules and settings while owning the project write lock."""

        current = self.current
        if current is None:
            raise ProjectStateConflictError(
                "Project context changed during settings save"
            )
        self._ensure_schema_version(self._settings)
        repository_existed = repository.root.exists()
        prior_records = (
            self._strict_project_module_records(repository)
            if repository_existed
            else ()
        )
        modules = self._settings.get("qcmodule")
        if not isinstance(modules, dict):
            raise ValueError("qcmodule must be an object")
        try:
            published = repository._replace_settings_unlocked(modules)
        except ModuleRepositoryError as exc:
            raise ValueError(
                f"项目模块写入失败 {repository.root}: {exc}"
            ) from exc
        self._settings["qcmodule"] = repository.settings_mapping(published)
        try:
            FileUtils.safe_json_save(
                current.settings_path,
                self._settings,
            )
        except Exception:
            try:
                if repository_existed:
                    repository._replace_records(
                        prior_records,
                        _trusted_rating_owners=prior_records,
                    )
                else:
                    # Only these UUID files were published by this attempt.
                    # A foreign sibling must survive a failed settings write.
                    for record in published:
                        (repository.root / f"{record.module_id}.json").unlink()
                    repository.root.rmdir()
            except Exception as rollback_exc:
                raise RuntimeError(
                    "项目设置写入失败，且模块目录回滚失败: "
                    f"{rollback_exc}"
                ) from rollback_exc
            raise
        return published

    def publish_change(self, event: str, data: dict[str, Any] | None = None) -> None:
        """Publish a validated service change on the caller's thread."""
        if event == "settings_saved":
            self.event_bus.emit(
                Event(type=EventType.SETTINGS_SAVED, source="ProjectService", data=data)
            )
            return
        if event not in {"project_changed", "modules_changed"}:
            raise ValueError(f"不支持的项目变更事件: {event}")
        self._notify(event, data)

    @staticmethod
    def _ensure_schema_version(payload: dict[str, Any]) -> None:
        """Require the only storage schema implemented by this application."""
        current = payload.get("schema_version")
        if current != 3:
            raise ValueError("项目设置必须使用 schema_version 3")

    # Internal service event name -> public typed EventType.
    _EVENT_TYPE_MAP = {
        "project_changed": EventType.PROJECT_CHANGED,
        "modules_changed": EventType.MODULES_CHANGED,
        "settings_saved": EventType.SETTINGS_SAVED,
    }

    def new_settings(self) -> dict[str, Any]:
        """Seed settings for a freshly-created project.

        Schema version 3 is the only accepted settings contract.
        """
        return {
            "schema_version": 3,
            "constants": {},
            "variables": {},
            "var_select_filter": None,
            "select_filter": None,
            # A new project starts without modules; "新建模块" or "从模板添加"
            # creates the first one.
            "qcmodule": {},
        }

    def default_module(self, name: str, label: str) -> QCModule:
        return QCModule(
            name=name,
            label=label,
            scores={"1": Score(key="1", label=None, num=None, num_=None, value=None)},
            tags={"1": Tag(key="1", label=None, value=False)},
            # New modules close their earlier viewers before opening the next
            # item's; saved modules keep their own value.
            control=True,
        )

    def add_key(self, values: dict[str, Any], index: int, value: Any | None = None) -> dict[str, Any]:
        result = {str(key): item for key, item in values.items()}
        if value is None:
            if str(index) not in result:
                return result
            del result[str(index)]
            return {
                str(new_index): result[str(old_index)]
                for new_index, old_index in enumerate(sorted(int(key) for key in result), 1)
            }

        keys = [int(key) for key in result.keys()] if result else []
        if not keys:
            return {"1": value}
        if str(index) in result:
            for key in range(max(keys), index - 1, -1):
                if str(key) in result:
                    result[str(key + 1)] = result[str(key)]
        result[str(index)] = value
        return {
            str(new_index): result[str(old_index)]
            for new_index, old_index in enumerate(sorted(int(key) for key in result), 1)
        }

    def _load_registry(self) -> ProjectRegistry:
        if not self.registry_path.exists():
            self._registry_on_disk = None
            return ProjectRegistry()
        data = FileUtils.safe_json_load(self.registry_path)
        # Remember the file as read: the next registry write compares with it.
        self._registry_on_disk = data
        return ProjectRegistry.from_legacy_dict(data)

    @staticmethod
    def _module_repository(project: Project) -> ModuleRepository:
        return ModuleRepository(Path(project.path) / "modules", scope="project")

    @staticmethod
    def _missing_module_dir_message(repository: ModuleRepository) -> str:
        """Name the backups beside a missing catalog and say how to recover."""

        message = f"schema-v3 项目缺少模块目录: {repository.root}"
        if not repository.root.parent.is_dir():
            # The whole project folder is gone (moved or renamed): nothing can
            # be parked beside a folder that does not exist, and the modules
            # folder is not what went missing.
            return (
                f"项目文件夹不在原来的位置：{repository.root.parent}。"
                "请在“项目管理”里重新导入，或把文件夹改回去"
            )
        # Something else occupies the path. The recovery step would rename a
        # backup onto it, so do not look for one.
        if repository.root.exists():
            return message
        backups = repository.backup_directories()
        if not backups:
            return message
        if len(backups) == 1:
            recover = f"请先关闭所有 EasyQC 窗口，再把 {backups[0]} 改名为 {repository.root.name}"
        else:
            recover = f"请先关闭所有 EasyQC 窗口，再把其中一个备份目录改名为 {repository.root.name}"
        return "\n".join(
            [
                message,
                "上次保存模块目录没有做完，原来的模块目录留在了备份里:",
                *(f"  {path}" for path in backups),
                recover,
            ]
        )

    @staticmethod
    def _module_dir_is_gone(repository: ModuleRepository) -> bool:
        """Whether ``modules/`` was simply deleted from a project that is there.

        Not when something else is in its place, or when an interrupted save
        parked the catalog beside it: that one is to be put back first.
        """

        return (
            repository.root.parent.is_dir()
            and not os.path.lexists(repository.root)
            and not repository.backup_directories()
        )

    def _current_module_records(
        self, repository: ModuleRepository, settings: Mapping[str, Any]
    ) -> tuple[ModuleRecord, ...]:
        """The catalog behind ``settings``; one that is gone since then is an error."""

        if repository.root.is_dir():
            return self._strict_project_module_records(repository)
        message = self._missing_module_dir_message(repository)
        if self._module_dir_is_gone(repository):
            if not settings.get("qcmodule"):
                return ()
            message += "\n请先点“刷新项目”，再保存。"
        raise ValueError(message)

    @staticmethod
    def _recorded_modules(settings: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        """The copy of every module that a settings file keeps, by name."""

        mirror = settings.get("qcmodule")
        if not isinstance(mirror, dict):
            return {}
        return {
            str(payload["name"]): payload
            for payload in mirror.values()
            if isinstance(payload, dict) and payload.get("name")
        }

    @classmethod
    def missing_modules_message(cls, project: Project, names: tuple[str, ...]) -> str:
        """Name modules whose files are gone, and the folder they were in."""

        return f"模块文件不见了：{'、'.join(names)}（{cls._module_repository(project).root}）。"

    def settle_missing_modules(self, *, restore: bool) -> tuple[dict[str, Any], ...]:
        """Write missing modules back from the settings file, or drop its copy.

        That copy is the last one, and the next save would replace it. A
        restored module keeps its ratings, although their name is otherwise
        reserved: the record shows that they are its own. Returns the modules.
        """

        with self._state_lock:
            self._require_current_project()
            current = self.current
            assert current is not None
            repository = self._module_repository(current)
            with repository.project_write_lock():
                prepared = self._prepare_project(current, allow_missing=True)
                if not prepared.missing_modules:
                    return ()
                recorded = self._recorded_modules(
                    FileUtils.safe_json_load(current.settings_path)
                )
                missing = tuple(recorded[name] for name in prepared.missing_modules)
                modules = list(prepared.settings["qcmodule"].values())
                if restore:
                    order = {name: place for place, name in enumerate(recorded)}
                    modules = sorted(
                        [*modules, *missing],
                        key=lambda payload: order.get(payload["name"], len(order)),
                    )
                    records = repository._records_from_settings(
                        {str(index): payload for index, payload in enumerate(modules, start=1)}
                    )
                    repository._replace_records(records, _trusted_rating_owners=records)
                previous = self._settings
                self._settings = {
                    **prepared.settings,
                    "qcmodule": {
                        str(index): payload for index, payload in enumerate(modules, start=1)
                    },
                }
                try:
                    self._save_project_locked(repository)
                except Exception:
                    self._settings = previous
                    raise
        return deepcopy(missing)

    @staticmethod
    def _strict_project_module_records(
        repository: ModuleRepository,
    ) -> tuple[ModuleRecord, ...]:
        # Every caller has just seen this catalog. If it is gone by now, an
        # empty reading must not pass for a project without modules.
        try:
            snapshot = repository.snapshot(missing="error")
        except ModuleRepositoryError as exc:
            raise ValueError(
                ProjectService._missing_module_dir_message(repository)
            ) from exc
        if snapshot.errors:
            raise ValueError(
                "项目模块目录包含错误: "
                # One error per line: English mode translates each line of a
                # multi-line message as one whole message.
                + "\n".join(error.message for error in snapshot.errors)
            )
        return snapshot.records

    def _save_registry(self) -> None:
        """Write the registry after reconciling it with the file on disk.

        The file may have been edited by hand since this process last read or
        wrote it. Unchanged, it is written whole as before. Changed, each
        project is merged against the version this process remembers: entries
        added or retargeted on disk are kept, and so are this session's own
        changes; ``last_project`` is this session's. The same project changed
        differently on both sides, or a file that cannot be read, refuses the
        write and leaves the file as it is. A file deleted by hand while
        EasyQC ran is written again from memory: nothing is left on disk to
        keep, and the in-memory list is the only record of the user's projects.
        """
        on_disk = self._read_registry_file()
        if on_disk is None and self._registry_on_disk is not None:
            on_disk = self._registry_on_disk
        merged = (
            None
            if on_disk == self._registry_on_disk
            else self._merged_registry(on_disk)
        )
        payload = self.registry.to_legacy_dict() if merged is None else merged
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        FileUtils.safe_json_save(self.registry_path, payload)
        self._registry_on_disk = payload
        if merged is not None:
            # The in-memory registry now says what the file says. Projects it
            # already holds keep their objects.
            kept = merged["projects"]
            for name in [name for name in self.registry.projects if name not in kept]:
                del self.registry.projects[name]
            for name, path in kept.items():
                registered = self.registry.projects.get(name)
                if registered is None or str(registered.path) != path:
                    self.registry.projects[name] = Project.from_legacy_dict(name, path)

    def _read_registry_file(self) -> dict[str, Any] | None:
        """Return ``projects.json`` as it is now; ``None`` when there is none.

        A file that cannot be read as a registry raises ``ValueError`` and is
        left for the user to repair: the in-memory copy must not replace it.
        """
        if not self.registry_path.exists():
            return None
        try:
            data = FileUtils.safe_json_load(self.registry_path)
        except ValueError as exc:
            raise ValueError(
                self._damaged_registry_message(f"不是合法的 JSON：{unparsable_reason(exc)}")
            ) from exc
        projects = data.get("projects", {}) if isinstance(data, dict) else None
        if not isinstance(projects, dict) or not all(
            isinstance(path, str) for path in projects.values()
        ):
            raise ValueError(
                self._damaged_registry_message(
                    "结构不对：顶层必须是对象，projects 必须是“项目名: 路径”的对象"
                )
            )
        return data

    def _damaged_registry_message(self, reason: str) -> str:
        return (
            f"项目列表文件 {self.registry_path} 被改坏了，读不出来（{reason}），"
            "这次没有保存，该文件没有被改。请手工修复它；"
            "EasyQC 不会用内存里的项目列表覆盖它。"
        )

    def _merged_registry(self, on_disk: dict[str, Any] | None) -> dict[str, Any]:
        """Three-way merge of the registry file with this session's registry.

        ``_registry_on_disk`` is the common ancestor: what this process last
        read or wrote. An entry changed on one side only follows that side. An
        entry changed on both sides, differently, is a conflict.
        """
        ancestor = (self._registry_on_disk or {}).get("projects", {})
        theirs = (on_disk or {}).get("projects", {})
        ours = self.registry.to_legacy_dict()
        merged: dict[str, str] = {}
        conflicts: list[str] = []
        names = [*ours["projects"], *(n for n in theirs if n not in ours["projects"])]
        for name in names:
            before = ancestor.get(name)
            on_disk_path = theirs.get(name)
            session_path = ours["projects"].get(name)
            if on_disk_path == session_path or on_disk_path == before:
                chosen = session_path
            elif session_path == before:
                chosen = on_disk_path
            else:
                conflicts.append(name)
                continue
            if chosen is not None:
                merged[name] = chosen
        if conflicts:
            raise ValueError(
                f"项目列表文件 {self.registry_path} 在 EasyQC 运行期间被外部改过："
                f"项目 {'、'.join(conflicts)} 在文件里的登记和 EasyQC 里的不一样，无法合并。"
                "这次操作已撤销，该文件没有被改；请重新打开 EasyQC 后再试。"
            )
        return {"projects": merged, "last_project": ours["last_project"]}

    def _restore_registry_bytes(self, previous: bytes | None) -> None:
        """Undo a failed lifecycle write even if it already replaced the file."""

        actual = self.registry_path.read_bytes() if self.registry_path.exists() else None
        if actual == previous:
            return
        if previous is None:
            self.registry_path.unlink()
        else:
            FileUtils.atomic_write(self.registry_path, previous.decode("utf-8"))

    def _notify(self, event: str, data: dict[str, Any] | None = None) -> None:
        """Emit one typed project event on the caller's thread."""

        event_type = self._EVENT_TYPE_MAP.get(event)
        if event_type is None:
            raise ValueError(f"不支持的项目变更事件: {event}")
        self.event_bus.emit(Event(type=event_type, source="ProjectService", data=data))

    def _require_current_project(self) -> None:
        if self.current is None:
            raise ValueError("当前项目未加载")

    def _validate_module_name(self, name: str) -> None:
        validate_module_name(name)


__all__ = [
    "PreparedProjectLoad",
    "ProjectDiskStateConflictError",
    "ProjectService",
    "ProjectSettingsState",
    "ProjectStateConflictError",
]
