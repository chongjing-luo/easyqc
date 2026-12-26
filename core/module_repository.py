"""Schema-versioned, one-file-per-module JSON persistence."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
from typing import Any, Iterator, Literal, Mapping
from uuid import UUID, uuid4

from core.rating_identity import validate_module_name, validate_rater
from core.rating_write_lock import (
    RatingWriteLockError,
    rating_write_lock,
)
from models.qcmodule import QCModule
from utils.file_utils import FileUtils, UnparsableFileError


MODULE_FILE_SCHEMA_VERSION = 1
ModuleScope = Literal["template", "project"]


def _contents(records: tuple[ModuleRecord, ...]) -> list[tuple]:
    """What the files of these records say, to compare two catalogs."""

    return [
        (record.module_id, record.display_order, record.module.to_legacy_dict())
        for record in records
    ]


class ModuleRepositoryError(ValueError):
    """Raised when a module catalog or record violates its file contract."""


class _UnrecognizedCatalogEntryError(ModuleRepositoryError):
    """A catalog entry that is not a module file at all (a stray or backup file)."""


class _InvalidModuleContentError(ModuleRepositoryError):
    """A module file whose ``module`` object is not a valid module.

    The sentence does not name the file. The callers know the path and put it
    into the sentence with ``in_file``, so that the whole sentence stays one
    sentence (English mode translates a sentence that starts with a path only
    up to the path).
    """

    def __init__(self, reason: str) -> None:
        super().__init__(f"模块文件内容不合法：{reason}")
        self.reason = reason

    def in_file(self, path: object) -> str:
        return f"模块文件 {path} 内容不合法：{self.reason}"


_SYSTEM_STRAY_FILE_NAMES = frozenset({".DS_Store", "Thumbs.db", "desktop.ini"})
_SYSTEM_STRAY_FILE_PREFIXES = ("~$", "._")


def is_system_stray_file(path: Path) -> bool:
    """Tell an OS or office scratch file from anything a user may own.

    ``.DS_Store`` (macOS Finder), ``Thumbs.db`` (Windows Explorer), ``~$``
    prefixes (Microsoft Office lock files) and ``._`` prefixes (AppleDouble
    sidecars) are written by the system, hold no EasyQC data and come back
    on their own. Nothing here deletes or moves them; a caller that skips
    one only declines to read it.
    """

    name = path.name
    return name in _SYSTEM_STRAY_FILE_NAMES or name.startswith(
        _SYSTEM_STRAY_FILE_PREFIXES
    )


@dataclass(frozen=True)
class ModuleFileError:
    """One path-scoped read error that leaves valid sibling records visible."""

    path: Path
    message: str


@dataclass(frozen=True)
class ModuleCatalogSnapshot:
    """Detached records plus every path-scoped catalog error."""

    records: tuple["ModuleRecord", ...]
    errors: tuple[ModuleFileError, ...]


@dataclass(frozen=True)
class ModuleRecord:
    """One module's stable file identity and complete legacy-compatible value."""

    module_id: str
    scope: ModuleScope
    display_order: int
    module: QCModule

    @classmethod
    def create(
        cls,
        module: QCModule,
        *,
        scope: ModuleScope,
        display_order: int,
        module_id: str | None = None,
    ) -> "ModuleRecord":
        """Create one detached validated record without filesystem side effects."""

        if not isinstance(module, QCModule):
            raise TypeError("module must be QCModule")
        validate_module_name(module.name)
        if module.rater is not None and module.rater != "":
            validate_rater(module.rater)
        normalized_scope = _validate_scope(scope)
        normalized_id = _canonical_module_id(
            str(uuid4()) if module_id is None else module_id
        )
        normalized_order = _validate_display_order(display_order)
        return cls(
            module_id=normalized_id,
            scope=normalized_scope,
            display_order=normalized_order,
            module=deepcopy(module),
        )

    @classmethod
    def from_json_object(
        cls,
        payload: Mapping[str, Any],
        *,
        expected_scope: ModuleScope,
    ) -> "ModuleRecord":
        """Normalize one JSON object into a detached module record."""

        if not isinstance(payload, Mapping):
            raise ModuleRepositoryError("module file must contain one object")
        if payload.get("schema_version") != MODULE_FILE_SCHEMA_VERSION:
            raise ModuleRepositoryError(
                "unsupported module schema_version: "
                f"{payload.get('schema_version')!r}"
            )
        scope = _validate_scope(payload.get("scope"))
        if scope != expected_scope:
            raise ModuleRepositoryError(
                f"module scope {scope!r} does not match repository {expected_scope!r}"
            )
        raw_module = payload.get("module")
        if not isinstance(raw_module, dict):
            raise ModuleRepositoryError("module payload must be an object")
        try:
            module = QCModule.from_legacy_dict(deepcopy(raw_module))
        except (KeyError, TypeError, ValueError) as exc:
            raise _InvalidModuleContentError(str(exc)) from exc
        return cls.create(
            module,
            scope=scope,
            display_order=payload.get("display_order"),
            module_id=payload.get("module_id"),
        )

    def to_json_object(self) -> dict[str, Any]:
        """Return the complete JSON object written for this one module."""

        return {
            "schema_version": MODULE_FILE_SCHEMA_VERSION,
            "module_id": self.module_id,
            "scope": self.scope,
            "display_order": self.display_order,
            "module": deepcopy(self.module).to_legacy_dict(),
        }


class ModuleRepository:
    """Own one directory whose JSON files each contain exactly one module."""

    def __init__(self, root: str | Path, *, scope: ModuleScope) -> None:
        self.root = Path(root)
        self.scope = _validate_scope(scope)

    @contextmanager
    def project_write_lock(self) -> Iterator[Path | None]:
        """Share the project rating-writer lease for module mutations."""

        if self.scope != "project":
            yield None
            return
        target = (
            self.root.parent
            / "RatingFiles"
            / ".module-lifecycle-transaction.json"
        )
        try:
            with rating_write_lock(target) as lock_path:
                yield lock_path
        except RatingWriteLockError as exc:
            raise ModuleRepositoryError(
                f"不能写入模块目录: {exc}"
            ) from exc

    def snapshot(
        self, *, missing: Literal["empty", "error"] = "empty"
    ) -> ModuleCatalogSnapshot:
        """Read a detached catalog while retaining path-scoped sibling errors.

        A catalog that does not exist yet reads as empty: a first publication
        has nothing to replace. ``missing="error"`` refuses it instead, for a
        caller that relies on the catalog still being there.
        """

        if not self.root.exists():
            if missing == "error":
                raise ModuleRepositoryError(
                    f"模块目录不见了: {self.root}"
                )
            return ModuleCatalogSnapshot(records=(), errors=())
        if not self.root.is_dir():
            error = ModuleFileError(
                self.root,
                f"module repository is not a directory: {self.root}",
            )
            return ModuleCatalogSnapshot(records=(), errors=(error,))

        records: list[ModuleRecord] = []
        errors: list[ModuleFileError] = []
        # Replacing a catalog owns the entire directory. Never omit an entry
        # from validation that a later directory replacement would discard,
        # except the system's own scratch files: they hold nothing of the
        # user's and are skipped without being read.
        for path in sorted(self.root.iterdir(), key=lambda item: item.name):
            try:
                if not path.is_symlink() and path.is_file() and is_system_stray_file(path):
                    continue
                if not _is_module_file_entry(path):
                    raise _UnrecognizedCatalogEntryError(
                        "模块目录里有不认识的文件："
                        f"{path.name}。EasyQC 只认文件名是模块编号的小写 .json 文件；"
                        "备份或副本请移出这个目录，改过名的模块文件请改回原名"
                    )
                record = self._read_path(path)
            except (OSError, ValueError, TypeError) as exc:
                # These sentences already name the file; no name prefix again.
                message = (
                    str(exc)
                    if isinstance(exc, (_UnrecognizedCatalogEntryError, UnparsableFileError))
                    else exc.in_file(path.name)
                    if isinstance(exc, _InvalidModuleContentError)
                    else f"{path.name}: {exc}"
                )
                errors.append(ModuleFileError(path, message))
                continue
            records.append(record)

        records.sort(
            key=lambda record: (
                record.display_order,
                record.module.name.casefold(),
                record.module_id,
            )
        )
        duplicate_names = (
            _case_insensitive_duplicates(record.module.name for record in records)
            if self.scope == "project"
            else _duplicates(record.module.name for record in records)
        )
        for name in duplicate_names:
            errors.append(
                ModuleFileError(
                    self.root,
                    f"duplicate module name in {self.root}: {name}",
                )
            )
        return ModuleCatalogSnapshot(tuple(records), tuple(errors))

    def load(self, module_id: str) -> ModuleRecord:
        """Read one module ID or raise a path-specific repository error."""

        normalized_id = _canonical_module_id(module_id)
        path = self.root / f"{normalized_id}.json"
        if not path.is_file():
            raise ModuleRepositoryError(f"unknown module: {normalized_id}")
        try:
            return self._read_path(path)
        except (OSError, ValueError, TypeError) as exc:
            # A file that cannot be parsed says so with its path already.
            message = (
                str(exc)
                if isinstance(exc, UnparsableFileError)
                else exc.in_file(path)
                if isinstance(exc, _InvalidModuleContentError)
                else f"{path}: {exc}"
            )
            raise ModuleRepositoryError(message) from exc

    def save(self, record: ModuleRecord) -> ModuleRecord:
        """Atomically persist one record and return a detached saved value."""

        with self.project_write_lock():
            return self._save_unlocked(record)

    def _save_unlocked(self, record: ModuleRecord) -> ModuleRecord:
        """Persist one record while the caller owns the project write lock."""

        normalized = self._validated_record(record)
        snapshot = self.snapshot()
        if snapshot.errors:
            raise ModuleRepositoryError(
                "模块目录有问题: "
                + "\n".join(error.message for error in snapshot.errors)
            )
        conflict = next(
            (
                item
                for item in snapshot.records
                if (
                    item.module.name.casefold() == normalized.module.name.casefold()
                    if self.scope == "project"
                    else item.module.name == normalized.module.name
                )
                and item.module_id != normalized.module_id
            ),
            None,
        )
        if conflict is not None:
            raise ModuleRepositoryError(
                f"模块已存在: {normalized.module.name}"
            )
        self._validate_project_rating_ownership(normalized, snapshot.records)
        return self._write_record(normalized)

    def delete(self, module_id: str) -> bool:
        """Delete one exact module file; unknown IDs leave the catalog unchanged."""

        with self.project_write_lock():
            return self._delete_unlocked(module_id)

    def _delete_unlocked(self, module_id: str) -> bool:
        """Delete one record while the caller owns the project write lock."""

        normalized_id = _canonical_module_id(module_id)
        path = self.root / f"{normalized_id}.json"
        if not path.exists():
            return False
        if not path.is_file():
            raise ModuleRepositoryError(f"module path is not a file: {path}")
        path.unlink()
        return True

    def initialize_settings(
        self,
        modules: Mapping[str, Mapping[str, Any]],
    ) -> tuple[ModuleRecord, ...]:
        """Publish one complete module directory from a legacy qcmodule mapping."""

        with self.project_write_lock():
            return self._initialize_settings_unlocked(modules)

    def _initialize_settings_unlocked(
        self,
        modules: Mapping[str, Mapping[str, Any]],
    ) -> tuple[ModuleRecord, ...]:
        if self.root.exists():
            return self._strict_records()
        records = self._records_from_settings(modules)
        self._validate_initial_rating_owners(records)
        self._replace_records(records, _trusted_rating_owners=records)
        return self._strict_records()

    def replace_settings(
        self,
        modules: Mapping[str, Mapping[str, Any]],
    ) -> tuple[ModuleRecord, ...]:
        """Atomically replace this catalog from one complete legacy mapping."""

        with self.project_write_lock():
            return self._replace_settings_unlocked(modules)

    def _replace_settings_unlocked(
        self,
        modules: Mapping[str, Mapping[str, Any]],
    ) -> tuple[ModuleRecord, ...]:
        records = tuple(self._records_from_settings(modules))
        if self.root.is_dir() and not self.root.is_symlink():
            current = self._strict_records()
            if _contents(current) == _contents(records):
                # Most saves change something else (a constant, a filter of the
                # page): the module files stay as they are.
                return current
        self._replace_records(records)
        return self._strict_records()

    def replace_records(
        self,
        records: tuple[ModuleRecord, ...] | list[ModuleRecord],
    ) -> tuple[ModuleRecord, ...]:
        """Atomically replace the complete directory with validated records."""

        with self.project_write_lock():
            return self._replace_records(records)

    def _replace_records(
        self,
        records: tuple[ModuleRecord, ...] | list[ModuleRecord],
        *,
        _trusted_rating_owners: tuple[ModuleRecord, ...] = (),
    ) -> tuple[ModuleRecord, ...]:
        """Atomically replace the complete directory with validated records."""

        normalized = tuple(self._validated_record(record) for record in records)
        current = self.snapshot()
        if current.errors:
            raise ModuleRepositoryError(
                "模块目录有问题: "
                + "\n".join(error.message for error in current.errors)
            )
        duplicate_names = (
            _case_insensitive_duplicates(
                record.module.name for record in normalized
            )
            if self.scope == "project"
            else _duplicates(record.module.name for record in normalized)
        )
        if duplicate_names:
            raise ModuleRepositoryError(
                "模块已存在: " + ", ".join(duplicate_names)
            )
        duplicate_ids = _duplicates(record.module_id for record in normalized)
        if duplicate_ids:
            raise ModuleRepositoryError(
                "module_id appears more than once: " + ", ".join(duplicate_ids)
            )
        ownership_records = current.records + _trusted_rating_owners
        for record in normalized:
            self._validate_project_rating_ownership(record, ownership_records)
        self.root.parent.mkdir(parents=True, exist_ok=True)
        transaction_id = str(uuid4())
        staging = self.root.parent / f".{self.root.name}.stage.{transaction_id}"
        backup = self.root.parent / (
            f"{self.backup_dir_prefix(self.root.name)}{transaction_id}"
        )
        staging_repository = ModuleRepository(staging, scope=self.scope)
        moved_original = False
        try:
            # A project may have no modules; the directory still exists.
            staging.mkdir(parents=True, exist_ok=False)
            for record in normalized:
                staging_repository._write_record(record)
            staged = staging_repository.snapshot()
            if staged.errors or len(staged.records) != len(normalized):
                raise ModuleRepositoryError(
                    "staged module replacement did not validate completely"
                )
            if self.root.exists():
                if not self.root.is_dir() or self.root.is_symlink():
                    raise ModuleRepositoryError(
                        f"module repository is not a regular directory: {self.root}"
                    )
                os.replace(self.root, backup)
                moved_original = True
            try:
                os.replace(staging, self.root)
            except Exception:
                if moved_original and backup.exists() and not self.root.exists():
                    os.replace(backup, self.root)
                    moved_original = False
                raise
            published = self.snapshot()
            if published.errors or len(published.records) != len(normalized):
                raise ModuleRepositoryError(
                    "published module replacement did not validate completely"
                )
            if backup.exists():
                shutil.rmtree(backup)
                moved_original = False
            return published.records
        except Exception:
            if moved_original and backup.exists():
                if self.root.exists():
                    shutil.rmtree(self.root)
                os.replace(backup, self.root)
                moved_original = False
            raise
        finally:
            if staging.exists():
                shutil.rmtree(staging)
            if backup.exists() and not moved_original:
                shutil.rmtree(backup)

    @staticmethod
    def backup_dir_prefix(directory_name: str) -> str:
        """Prefix of the backup ``_replace_records`` parks beside a catalog."""
        return f".{directory_name}.backup."

    def backup_directories(self) -> tuple[Path, ...]:
        """Return every backup parked beside this catalog; nothing is touched."""
        prefix = self.backup_dir_prefix(self.root.name)
        return tuple(
            sorted(
                path
                for path in self.root.parent.iterdir()
                if path.name.startswith(prefix) and path.is_dir()
            )
        )

    def remove_catalog(self) -> bool:
        """Remove this exact owned module directory for transaction rollback."""

        with self.project_write_lock():
            return self._remove_catalog_unlocked()

    def _remove_catalog_unlocked(self) -> bool:
        """Remove this catalog while the caller owns the project write lock."""

        if not self.root.exists():
            return False
        if not self.root.is_dir() or self.root.is_symlink():
            raise ModuleRepositoryError(
                f"module repository is not a regular directory: {self.root}"
            )
        shutil.rmtree(self.root)
        return True

    @staticmethod
    def settings_mapping(
        records: tuple[ModuleRecord, ...] | list[ModuleRecord],
    ) -> dict[str, dict[str, Any]]:
        """Return one ordered compatibility qcmodule mapping."""

        ordered = sorted(
            records,
            key=lambda record: (
                record.display_order,
                record.module.name.casefold(),
                record.module_id,
            ),
        )
        return {
            str(index): deepcopy(record.module).to_legacy_dict()
            for index, record in enumerate(ordered, start=1)
        }

    def _read_path(self, path: Path) -> ModuleRecord:
        payload = FileUtils.safe_json_load(path)
        record = ModuleRecord.from_json_object(
            payload,
            expected_scope=self.scope,
        )
        expected_name = f"{record.module_id}.json"
        if path.name != expected_name:
            raise ModuleRepositoryError(
                f"filename must match module_id: expected {expected_name}"
            )
        return record

    def _validated_record(self, record: ModuleRecord) -> ModuleRecord:
        if not isinstance(record, ModuleRecord):
            raise TypeError("record must be ModuleRecord")
        if record.scope != self.scope:
            raise ModuleRepositoryError(
                f"record scope {record.scope!r} does not match {self.scope!r}"
            )
        return ModuleRecord.create(
            record.module,
            scope=record.scope,
            display_order=record.display_order,
            module_id=record.module_id,
        )

    def _write_record(self, record: ModuleRecord) -> ModuleRecord:
        """Write one already-validated record without lifecycle revalidation."""

        target = self.root / f"{record.module_id}.json"
        FileUtils.safe_json_save(target, record.to_json_object())
        return self.load(record.module_id)

    def _validate_initial_rating_owners(
        self,
        records: tuple[ModuleRecord, ...],
    ) -> None:
        """Allow only exact-name ownership during first module-file migration."""

        if self.scope != "project":
            return
        for record in records:
            occupied = self._rated_module_directory(record.module.name)
            if occupied is not None and occupied.name != record.module.name:
                raise ModuleRepositoryError(
                    "legacy module/rating name has a case-only collision: "
                    f"{record.module.name} != {occupied.name}"
                )

    def _validate_project_rating_ownership(
        self,
        record: ModuleRecord,
        current_records: tuple[ModuleRecord, ...],
    ) -> None:
        """Protect rating ownership before a project module file is written."""

        if self.scope != "project":
            return
        previous = next(
            (
                item
                for item in current_records
                if item.module_id == record.module_id
            ),
            None,
        )
        if previous is not None:
            if (
                previous.module.name != record.module.name
                and self._rated_module_directory(previous.module.name) is not None
            ):
                raise ModuleRepositoryError(
                    f"模块已有评分，不能改名: {previous.module.name}"
                )
            return
        occupied = self._rated_module_directory(record.module.name)
        if occupied is not None:
            raise ModuleRepositoryError(
                f"模块名已被已有的评分文件占用: {record.module.name} ({occupied})"
            )

    def _rated_module_directory(self, module_name: str) -> Path | None:
        rating_root = self.root.parent / "RatingFiles"
        if not rating_root.exists():
            return None
        if not rating_root.is_dir():
            raise ModuleRepositoryError(
                f"rating root is not a directory: {rating_root}"
            )
        try:
            candidates = tuple(
                sorted(
                    rating_root.iterdir(),
                    key=lambda item: item.name,
                )
            )
        except OSError as exc:
            raise ModuleRepositoryError(
                f"cannot inspect rating root {rating_root}: {exc}"
            ) from exc
        rated_candidates: list[Path] = []
        for candidate in candidates:
            if candidate.name.casefold() != module_name.casefold():
                continue
            if candidate.is_symlink() or not candidate.is_dir():
                raise ModuleRepositoryError(
                    f"rating module path is not a regular directory: {candidate}"
                )
            try:
                if any(
                    path.is_file() and path.suffix.casefold() == ".json"
                    for path in candidate.rglob("*")
                ):
                    rated_candidates.append(candidate)
            except OSError as exc:
                raise ModuleRepositoryError(
                    f"cannot inspect rating module directory {candidate}: {exc}"
                ) from exc
        if len(rated_candidates) > 1:
            raise ModuleRepositoryError(
                "case-insensitive rating module directory collision: "
                + ", ".join(str(path) for path in rated_candidates)
            )
        return rated_candidates[0] if rated_candidates else None

    def _strict_records(self) -> tuple[ModuleRecord, ...]:
        snapshot = self.snapshot()
        if snapshot.errors:
            raise ModuleRepositoryError(
                "模块目录有问题: "
                + "\n".join(error.message for error in snapshot.errors)
            )
        return snapshot.records

    def _records_from_settings(
        self,
        modules: Mapping[str, Mapping[str, Any]],
    ) -> tuple[ModuleRecord, ...]:
        if not isinstance(modules, Mapping):
            raise ModuleRepositoryError("legacy qcmodule must be an object")
        try:
            ordered = sorted(modules.items(), key=lambda item: int(item[0]))
        except (TypeError, ValueError) as exc:
            raise ModuleRepositoryError("legacy module keys must be integers") from exc
        for key, _ in ordered:
            if str(int(key)) != str(key):
                raise ModuleRepositoryError(
                    f"legacy module key is not canonical: {key}"
                )

        existing = self._strict_records() if self.root.exists() else ()
        existing_by_name = {
            record.module.name: record
            for record in existing
        }
        used_ids: set[str] = set()
        records: list[ModuleRecord] = []
        for index, (_, payload) in enumerate(ordered, start=1):
            if not isinstance(payload, Mapping):
                raise ModuleRepositoryError(
                    f"legacy module {index} must be an object"
                )
            try:
                module = QCModule.from_legacy_dict(deepcopy(dict(payload)))
            except (KeyError, TypeError, ValueError) as exc:
                raise ModuleRepositoryError(
                    f"invalid legacy module {index}: {exc}"
                ) from exc
            matched = existing_by_name.get(module.name)
            if matched is None and len(existing) == len(ordered):
                positional = existing[index - 1]
                if positional.module_id not in used_ids:
                    matched = positional
            module_id = (
                matched.module_id
                if matched is not None and matched.module_id not in used_ids
                else None
            )
            record = ModuleRecord.create(
                module,
                scope=self.scope,
                display_order=index * 10,
                module_id=module_id,
            )
            used_ids.add(record.module_id)
            records.append(record)
        return tuple(records)


def _canonical_module_id(value: Any) -> str:
    try:
        parsed = UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ModuleRepositoryError(f"invalid module_id: {value!r}") from exc
    canonical = str(parsed)
    if str(value) != canonical:
        raise ModuleRepositoryError(
            f"module_id must be canonical lowercase UUID: {value!r}"
        )
    return canonical


def _validate_scope(value: Any) -> ModuleScope:
    if value not in {"template", "project"}:
        raise ModuleRepositoryError(f"invalid module scope: {value!r}")
    return value


def _validate_display_order(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ModuleRepositoryError(
            f"display_order must be a non-negative integer: {value!r}"
        )
    return value


def _duplicates(values) -> tuple[str, ...]:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for value in values:
        if value in seen:
            duplicates.add(value)
        seen.add(value)
    return tuple(sorted(duplicates))


def _case_insensitive_duplicates(values) -> tuple[str, ...]:
    seen: dict[str, str] = {}
    duplicates: set[str] = set()
    for value in values:
        key = value.casefold()
        if key in seen:
            duplicates.add(seen[key])
        else:
            seen[key] = value
    return tuple(sorted(duplicates, key=str.casefold))


def _is_module_file_entry(path: Path) -> bool:
    """Tell a ``<module_id>.json`` regular file from every other entry.

    The stem is held to the canonical lowercase UUID that ``_read_path``
    derives from the record, so no entry this rejects was ever accepted:
    ``_read_path`` refuses any other file name. The check only comes before
    the file is read, so a stray ``.json`` (a backup copy, a renamed file) is
    reported as unrecognized instead of as a JSON or file-name failure.
    """

    if path.suffix != ".json" or path.is_symlink() or not path.is_file():
        return False
    try:
        _canonical_module_id(path.stem)
    except ModuleRepositoryError:
        return False
    return True


__all__ = [
    "MODULE_FILE_SCHEMA_VERSION",
    "ModuleCatalogSnapshot",
    "ModuleFileError",
    "ModuleRecord",
    "ModuleRepository",
    "ModuleRepositoryError",
    "is_system_stray_file",
]
