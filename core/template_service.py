"""Installation-scoped constant, module, and command-setting templates."""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.module_repository import (
    ModuleCatalogSnapshot,
    ModuleRecord,
    ModuleRepository,
    ModuleRepositoryError,
)
from core.custom_functions import (
    CUSTOM_FUNCTION_MODES,
    CustomFunction,
    CustomFunctionError,
    compile_custom_function,
    custom_function_registry,
    normalize_function_note,
)
from core.list_generator import (
    CODE_KINDS,
    LIST_CODE,
    ListGeneratorError,
    ListGeneratorScript,
    edit_template,
    remove_template,
    templates_from_list,
    upsert_template,
)
from models.formula_function import FORMULA_FUNCTION_NAMES
from models.qcmodule import (
    QCModule, SoftwareVersion, software_from_list, software_to_list, unique_software,
    with_software,
)
from utils.file_utils import FileUtils, UnparsableFileError


TEMPLATE_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class CustomFunctionEntry:
    """One stored custom-function definition (not yet executed)."""

    name: str
    mode: str
    source: str
    note: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("自定义函数缺少名称")
        if self.mode not in CUSTOM_FUNCTION_MODES:
            raise ValueError(f"未知的计算方式: {self.mode!r}")
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError(f"自定义函数 {self.name} 没有代码")
        try:
            object.__setattr__(self, "note", normalize_function_note(self.note))
        except CustomFunctionError as exc:
            raise ValueError(str(exc)) from exc

    def to_dict(self) -> dict[str, str]:
        payload = {"name": self.name, "mode": self.mode, "source": self.source}
        if self.note:
            payload["note"] = self.note
        return payload

    @classmethod
    def from_dict(cls, payload: object) -> "CustomFunctionEntry":
        if not isinstance(payload, dict):
            raise TypeError("自定义函数必须是对象")
        unknown = set(payload) - {"name", "mode", "source", "note"}
        if unknown:
            raise ValueError("包含未知字段: " + ", ".join(sorted(map(str, unknown))))
        return cls(
            name=payload.get("name", ""),
            mode=payload.get("mode", "row"),
            source=payload.get("source", ""),
            note=payload.get("note", ""),
        )


class TemplateServiceError(ValueError):
    """Raised when installation template state is invalid or conflicts."""


def _load_error_text(path: Path, error: BaseException) -> str:
    """The text of a read that failed: a file that cannot be parsed says so
    with its path already; anything else gets the path in front."""

    return str(error) if isinstance(error, UnparsableFileError) else f"{path}: {error}"


class TemplateService:
    """Own reusable templates for exactly one EasyQC installation root."""

    def __init__(self, application_root: str | Path) -> None:
        self.application_root = Path(application_root)
        self.constant_path = self.application_root / "constant_templates.json"
        self.settings_path = self.application_root / "app_settings.json"
        self.function_path = self.application_root / "custom_functions.json"
        self.software_path = self.application_root / "software_versions.json"
        self.module_repository = ModuleRepository(
            self.application_root / "modules",
            scope="template",
        )

    def constants(self) -> dict[str, Any]:
        """Return a detached constant-template mapping."""

        if not self.constant_path.exists():
            return {}
        payload = self._load_object(self.constant_path)
        constants = payload.get("constants")
        if not isinstance(constants, dict):
            raise TemplateServiceError(
                f"constants must be an object: {self.constant_path}"
            )
        return deepcopy(constants)

    def constant(self, name: str) -> Any:
        """Return one detached constant-template value by exact name."""

        normalized = self._constant_name(name)
        constants = self.constants()
        if normalized not in constants:
            raise TemplateServiceError(
                f"常量模板不存在: {normalized}"
            )
        return deepcopy(constants[normalized])

    def set_constant(
        self,
        name: str,
        value: Any,
        *,
        old_name: str | None = None,
    ) -> None:
        """Atomically add or edit one installation constant template."""

        normalized = self._constant_name(name)
        constants = self.constants()
        if old_name is None and normalized in constants:
            raise TemplateServiceError(
                f"常量模板已存在: {normalized}"
            )
        if old_name is not None:
            normalized_old = self._constant_name(old_name)
            if normalized_old not in constants:
                raise TemplateServiceError(
                    f"常量模板不存在: {normalized_old}"
                )
            if normalized_old != normalized and normalized in constants:
                raise TemplateServiceError(
                    f"常量模板已存在: {normalized}"
                )
            del constants[normalized_old]
        constants[normalized] = deepcopy(value)
        FileUtils.safe_json_save(
            self.constant_path,
            {
                "schema_version": TEMPLATE_SCHEMA_VERSION,
                "constants": constants,
            },
        )

    def delete_constant(self, name: str) -> bool:
        """Delete one constant template without touching any project copy."""

        normalized = self._constant_name(name)
        constants = self.constants()
        if normalized not in constants:
            return False
        del constants[normalized]
        FileUtils.safe_json_save(
            self.constant_path,
            {
                "schema_version": TEMPLATE_SCHEMA_VERSION,
                "constants": constants,
            },
        )
        return True

    # ---- saved code (list-making and column code) -------------------------

    def code_template_path(self, kind: str) -> Path:
        """Each kind of code is a file of its own, e.g. ``list_generators.json``."""

        if kind not in CODE_KINDS:
            raise ValueError(f"unknown kind of code: {kind!r}")
        return self.application_root / f"{kind}.json"

    def code_templates(self, kind: str = LIST_CODE) -> tuple[ListGeneratorScript, ...]:
        """Return the installation's saved code of one kind."""

        path = self.code_template_path(kind)
        if not path.exists():
            return ()
        payload = self._load_object(path)
        try:
            return templates_from_list(payload.get(kind, []))
        except ListGeneratorError as exc:
            raise TemplateServiceError(f"{path}: {exc}") from exc

    def save_code_template(
        self,
        script: ListGeneratorScript,
        *,
        overwrite: bool = False,
        kind: str = LIST_CODE,
    ) -> None:
        """Add one named script, or replace the same name with ``overwrite``."""

        try:
            stored = upsert_template(self.code_templates(kind), script, overwrite=overwrite)
        except ListGeneratorError as exc:
            raise TemplateServiceError(str(exc)) from exc
        self._write_code_templates(kind, stored)

    def edit_code_template(
        self, name: str, *, new_name: str, description: str, kind: str = LIST_CODE,
    ) -> None:
        """Change one saved script's name and description, not its code."""

        try:
            stored = edit_template(
                self.code_templates(kind), name, new_name=new_name, description=description,
            )
        except ListGeneratorError as exc:
            raise TemplateServiceError(str(exc)) from exc
        self._write_code_templates(kind, stored)

    def delete_code_template(self, name: str, *, kind: str = LIST_CODE) -> bool:
        """Delete one saved script by name; ``False`` when it is not there."""

        stored = remove_template(self.code_templates(kind), name)
        if stored is None:
            return False
        self._write_code_templates(kind, stored)
        return True

    def _write_code_templates(self, kind: str, stored: list[dict[str, str]]) -> None:
        FileUtils.safe_json_save(
            self.code_template_path(kind),
            {"schema_version": TEMPLATE_SCHEMA_VERSION, kind: stored},
        )

    # ---- software versions to choose from --------------------------------

    def software_versions(self) -> tuple[SoftwareVersion, ...]:
        """The programs and versions used on this computer, by name.

        Only a list to choose from: modules and ratings keep the text itself.
        """

        return self._read_software()[0]

    def add_software_versions(
        self, items: Iterable[SoftwareVersion], *, found: bool = False
    ) -> bool:
        """Remember versions; ``False`` when the list stays as it is.

        An entry without an operating system is there when the same version is
        listed with one, and is replaced once it is given with one. ``found``:
        the versions were found in modules, not entered, so those the user
        took off the list or corrected stay off it.
        """

        stored, dropped = self._read_software()
        known = stored
        for item in items:
            if found and any(gone.key == item.key for gone in dropped):
                continue
            if not any(have.key == item.key or have.completes(item) for have in known):
                known = with_software(known, item)
        if known == stored:
            return False
        self._write_software(known, dropped)
        return True

    def replace_software_version(self, old: SoftwareVersion, new: SoftwareVersion) -> None:
        """Correct one entry of the list; modules and ratings keep the old text."""

        stored, dropped = self._read_software()
        kept = (item for item in stored if item.key != old.key)
        self._write_software(with_software(kept, new), (*dropped, old))

    def remove_software_version(self, item: SoftwareVersion) -> bool:
        """Forget one version; modules and ratings that name it keep it."""

        stored, dropped = self._read_software()
        kept = [known for known in stored if known.key != item.key]
        if len(kept) == len(stored):
            return False
        self._write_software(kept, (*dropped, item))
        return True

    def _read_software(self) -> tuple[tuple[SoftwareVersion, ...], tuple[SoftwareVersion, ...]]:
        """The list, and what was taken off it."""

        if not self.software_path.exists():
            return (), ()
        payload = self._load_object(self.software_path)
        try:
            stored, dropped = (
                software_from_list(payload.get(key)) for key in ("software", "removed")
            )
        except ValueError as exc:
            raise TemplateServiceError(f"{self.software_path}: {exc}") from exc
        return tuple(sorted(stored, key=lambda item: item.key)), dropped

    def _write_software(
        self, items: Iterable[SoftwareVersion], dropped: Iterable[SoftwareVersion]
    ) -> None:
        listed = sorted(items, key=lambda item: item.key)
        keys = {item.key for item in listed}
        payload = {
            "schema_version": TEMPLATE_SCHEMA_VERSION,
            "software": software_to_list(listed),
        }
        removed = [item for item in unique_software(dropped) if item.key not in keys]
        if removed:
            payload["removed"] = software_to_list(removed)
        FileUtils.safe_json_save(self.software_path, payload)

    # ---- custom formula functions (Python) ------------------------------

    def custom_function_entries(self) -> tuple[CustomFunctionEntry, ...]:
        """Return stored definitions without executing them."""

        return self._read_function_entries(self.function_path)

    def load_custom_functions(
        self,
    ) -> tuple[tuple[CustomFunction, ...], dict[str, str]]:
        """Compile every stored definition; failures are reported per name."""

        compiled: list[CustomFunction] = []
        failures: dict[str, str] = {}
        for entry in self.custom_function_entries():
            try:
                function = compile_custom_function(
                    entry.source, mode=entry.mode, note=entry.note
                )
            except CustomFunctionError as exc:
                failures[entry.name] = str(exc)
                continue
            if function.name != entry.name:
                failures[entry.name] = f"代码中的函数名是 {function.name}，与保存的名称不一致"
                continue
            compiled.append(function)
        return tuple(compiled), failures

    def builtin_function_notes(self) -> dict[str, str]:
        """Return the user's notes on built-in functions (name → note)."""

        return dict(self._read_library(self.function_path)[1])

    def set_builtin_function_note(self, name: str, note: str) -> str:
        """Save (or with an empty note, remove) the note on one built-in function."""

        if name not in FORMULA_FUNCTION_NAMES:
            raise TemplateServiceError(f"不是内置函数: {name}")
        try:
            text = normalize_function_note(note)
        except CustomFunctionError as exc:
            raise TemplateServiceError(str(exc)) from exc
        entries, notes = self._read_library(self.function_path)
        notes = dict(notes)
        if text:
            notes[name] = text
        else:
            notes.pop(name, None)
        self._write_library(self.function_path, list(entries), notes)
        return text

    def activate_custom_functions(self) -> dict[str, str]:
        """Install every valid stored function for formulas; return failures."""

        try:
            functions, failures = self.load_custom_functions()
            notes = self.builtin_function_notes()
        except TemplateServiceError as exc:
            custom_function_registry.clear()
            return {"": str(exc)}
        custom_function_registry.install(functions, builtin_notes=notes)
        return failures

    def save_custom_function(
        self,
        source: str,
        *,
        mode: str = "row",
        note: str = "",
        old_name: str | None = None,
        replace: bool = False,
    ) -> CustomFunction:
        """Compile, then atomically add, edit/rename, or overwrite one function."""

        try:
            function = compile_custom_function(source, mode=mode, note=note)
        except CustomFunctionError as exc:
            raise TemplateServiceError(str(exc)) from exc
        stored, notes = self._read_library(self.function_path)
        entries = list(stored)
        positions = {entry.name: index for index, entry in enumerate(entries)}
        entry = CustomFunctionEntry(
            function.name, function.mode, function.source, function.note
        )
        if old_name is not None:
            if old_name not in positions:
                raise TemplateServiceError(f"自定义函数不存在: {old_name}")
            if function.name != old_name and function.name in positions:
                raise TemplateServiceError(f"自定义函数已存在: {function.name}")
            entries[positions[old_name]] = entry
        elif function.name in positions:
            if not replace:
                raise TemplateServiceError(f"自定义函数已存在: {function.name}")
            entries[positions[function.name]] = entry
        else:
            entries.append(entry)
        self._write_library(self.function_path, entries, notes)
        return function

    def delete_custom_function(self, name: str) -> bool:
        entries, notes = self._read_library(self.function_path)
        remaining = [entry for entry in entries if entry.name != name]
        if len(remaining) == len(entries):
            return False
        self._write_library(self.function_path, remaining, notes)
        return True

    def export_custom_functions(
        self,
        path: str | Path,
        names: tuple[str, ...] | None = None,
    ) -> Path:
        """Write selected (default: all) definitions to a shareable JSON file."""

        entries = self.custom_function_entries()
        if names is not None:
            wanted = set(names)
            entries = tuple(entry for entry in entries if entry.name in wanted)
        if not entries:
            raise TemplateServiceError("没有可导出的自定义函数")
        target = Path(path)
        self._write_library(target, list(entries), {})
        return target

    def read_custom_function_file(self, path: str | Path) -> tuple[CustomFunctionEntry, ...]:
        """Read and compile-check a shared file without changing the library."""

        entries = self._read_function_entries(Path(path))
        for entry in entries:
            try:
                function = compile_custom_function(
                    entry.source, mode=entry.mode, note=entry.note
                )
            except CustomFunctionError as exc:
                raise TemplateServiceError(f"{entry.name}: {exc}") from exc
            if function.name != entry.name:
                raise TemplateServiceError(
                    f"{entry.name}: 代码中的函数名是 {function.name}"
                )
        return entries

    def import_custom_functions(
        self,
        path: str | Path,
        *,
        replace: bool = False,
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Add functions from a shared file; return (imported, skipped names)."""

        incoming = self.read_custom_function_file(path)
        stored, notes = self._read_library(self.function_path)
        entries = list(stored)
        positions = {entry.name: index for index, entry in enumerate(entries)}
        imported: list[str] = []
        skipped: list[str] = []
        for entry in incoming:
            if entry.name in positions:
                if not replace:
                    skipped.append(entry.name)
                    continue
                entries[positions[entry.name]] = entry
            else:
                positions[entry.name] = len(entries)
                entries.append(entry)
            imported.append(entry.name)
        if imported:
            self._write_library(self.function_path, entries, notes)
        return tuple(imported), tuple(skipped)

    def _read_function_entries(self, path: Path) -> tuple[CustomFunctionEntry, ...]:
        return self._read_library(path)[0]

    def _read_library(
        self,
        path: Path,
    ) -> tuple[tuple[CustomFunctionEntry, ...], dict[str, str]]:
        if not path.exists():
            return (), {}
        payload = self._load_object(path)
        raw_notes = payload.get("builtin_notes", {})
        if not isinstance(raw_notes, dict) or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in raw_notes.items()
        ):
            raise TemplateServiceError(f"builtin_notes must map names to text: {path}")
        notes = {
            key: value
            for key, value in raw_notes.items()
            if key in FORMULA_FUNCTION_NAMES and value.strip()
        }
        items = payload.get("functions")
        if not isinstance(items, list):
            raise TemplateServiceError(f"functions must be a list: {path}")
        entries: list[CustomFunctionEntry] = []
        seen: set[str] = set()
        for index, item in enumerate(items):
            try:
                entry = CustomFunctionEntry.from_dict(item)
            except (TypeError, ValueError) as exc:
                raise TemplateServiceError(f"{path}: functions[{index}]: {exc}") from exc
            if entry.name in seen:
                raise TemplateServiceError(f"{path}: 自定义函数重名: {entry.name}")
            seen.add(entry.name)
            entries.append(entry)
        return tuple(entries), notes

    @staticmethod
    def _write_library(
        path: Path,
        entries: list[CustomFunctionEntry],
        notes: dict[str, str],
    ) -> None:
        payload: dict[str, Any] = {
            "schema_version": TEMPLATE_SCHEMA_VERSION,
            "functions": [entry.to_dict() for entry in entries],
        }
        if notes:
            payload["builtin_notes"] = dict(sorted(notes.items()))
        FileUtils.safe_json_save(path, payload)

    def modules(self) -> ModuleCatalogSnapshot:
        """Return valid module templates plus path-scoped catalog errors."""

        return self.module_repository.snapshot()

    def module(self, module_id: str) -> ModuleRecord:
        """Return one detached module template by stable ID."""

        try:
            return self.module_repository.load(module_id)
        except ModuleRepositoryError as exc:
            raise TemplateServiceError(str(exc)) from exc

    def add_module(
        self,
        module: QCModule,
        *,
        display_order: int,
    ) -> ModuleRecord:
        """Create and atomically persist one new module template."""

        snapshot = self.modules()
        self._require_clean_modules(snapshot)
        if any(record.module.name == module.name for record in snapshot.records):
            raise TemplateServiceError(
                f"模块模板已存在: {module.name}"
            )
        record = ModuleRecord.create(
            module,
            scope="template",
            display_order=display_order,
        )
        try:
            return self.module_repository.save(record)
        except ModuleRepositoryError as exc:
            raise TemplateServiceError(str(exc)) from exc

    def save_module(self, record: ModuleRecord) -> ModuleRecord:
        """Atomically save one existing or detached template record."""

        if record.scope != "template":
            raise TemplateServiceError("template module scope must be 'template'")
        try:
            return self.module_repository.save(record)
        except ModuleRepositoryError as exc:
            raise TemplateServiceError(str(exc)) from exc

    def delete_module(self, module_id: str) -> bool:
        """Delete one template module without touching copied project modules."""

        try:
            return self.module_repository.delete(module_id)
        except ModuleRepositoryError as exc:
            raise TemplateServiceError(str(exc)) from exc

    def import_module(self, path: str | Path) -> ModuleRecord:
        """Import one legacy or schema-versioned module as a detached template."""

        source_path = Path(path)
        try:
            payload = FileUtils.safe_json_load(source_path)
        except (OSError, ValueError, TypeError) as exc:
            raise TemplateServiceError(_load_error_text(source_path, exc)) from exc
        if not isinstance(payload, dict):
            raise TemplateServiceError(
                f"这个文件不是模块文件: {source_path}"
            )
        try:
            if "schema_version" in payload or "module" in payload:
                source = ModuleRecord.from_json_object(
                    payload,
                    expected_scope="template",
                )
                module = source.module
                display_order = source.display_order
            else:
                module = QCModule.from_legacy_dict(deepcopy(payload))
                snapshot = self.modules()
                self._require_clean_modules(snapshot)
                display_order = (
                    max(
                        (
                            record.display_order
                            for record in snapshot.records
                        ),
                        default=0,
                    )
                    + 10
                )
            return self.add_module(module, display_order=display_order)
        except (KeyError, TypeError, ValueError, ModuleRepositoryError) as exc:
            if isinstance(exc, TemplateServiceError):
                raise
            raise TemplateServiceError(f"{source_path}: {exc}") from exc

    def export_module(self, module_id: str, path: str | Path) -> Path:
        """Atomically export one complete schema-versioned template record."""

        target = Path(path)
        record = self.module(module_id)
        try:
            FileUtils.safe_json_save(target, record.to_json_object())
        except (OSError, ValueError, TypeError) as exc:
            raise TemplateServiceError(f"{target}: {exc}") from exc
        return target

    def shell_enabled(self) -> bool:
        """Return this installation's viewer Shell choice; default is false."""

        if not self.settings_path.exists():
            return False
        payload = self._load_object(self.settings_path)
        viewer = payload.get("viewer_execution")
        if not isinstance(viewer, dict) or not isinstance(viewer.get("shell"), bool):
            raise TemplateServiceError(
                f"viewer_execution.shell must be boolean: {self.settings_path}"
            )
        return viewer["shell"]

    def set_shell_enabled(self, enabled: bool) -> None:
        """Atomically persist this installation's viewer Shell choice."""

        if not isinstance(enabled, bool):
            raise TypeError("enabled must be bool")
        FileUtils.safe_json_save(
            self.settings_path,
            {
                "schema_version": TEMPLATE_SCHEMA_VERSION,
                "viewer_execution": {"shell": enabled},
            },
        )

    def _load_object(self, path: Path) -> dict[str, Any]:
        try:
            payload = FileUtils.safe_json_load(path)
        except (OSError, ValueError, TypeError) as exc:
            raise TemplateServiceError(_load_error_text(path, exc)) from exc
        if not isinstance(payload, dict):
            raise TemplateServiceError(f"template file must be an object: {path}")
        if payload.get("schema_version") != TEMPLATE_SCHEMA_VERSION:
            raise TemplateServiceError(
                f"unsupported schema_version in {path}: "
                f"{payload.get('schema_version')!r}"
            )
        return payload

    @staticmethod
    def _constant_name(value: str) -> str:
        if not isinstance(value, str):
            raise TypeError("constant template name must be str")
        name = value.strip()
        if not name or not name.isidentifier():
            raise TemplateServiceError(
                f"常量名不合法: {name!r}"
            )
        return name

    @staticmethod
    def _require_clean_modules(snapshot: ModuleCatalogSnapshot) -> None:
        if snapshot.errors:
            raise TemplateServiceError(
                "模块模板目录有问题: "
                + "\n".join(error.message for error in snapshot.errors)
            )


__all__ = [
    "TEMPLATE_SCHEMA_VERSION",
    "TemplateService",
    "TemplateServiceError",
]
