from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

import pandas as pd

from core.module_repository import is_system_stray_file
from core.rating_history import HISTORY_KEY, merged_history, save_entry
from core.rating_identity import (
    RatingFilenameError,
    RatingIdentity,
    RatingIdentityError,
    build_rating_filename,
    canonical_rating_path,
    parse_rating_filename,
)
from core.rating_write_lock import rating_write_lock
from models.project import Project
from models.qcmodule import QCModule, Score
from models.rating import Rating
from utils.file_utils import FileUtils, unparsable_reason


def _fsync_directory(path: Path) -> None:
    if os.name != "posix":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    try:
        descriptor = os.open(path, flags)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError as exc:
        if exc.errno in {
            errno.EBADF,
            errno.EINVAL,
            getattr(errno, "ENOTSUP", errno.EINVAL),
        }:
            return
        raise


def _validate_score_domains(payload: dict[str, Any]) -> None:
    """Validate selected values against this persisted snapshot, not live config."""

    scores = payload.get("scores", {})
    if not isinstance(scores, dict):
        raise ValueError("评分文件的 scores 格式不对")
    for key, raw_score in scores.items():
        if not isinstance(raw_score, dict):
            raise ValueError(f"评分项 {key} 没有保存选项")
        score = Score.from_legacy_dict(str(key), raw_score)
        if score.value is not None and str(score.value) not in score.allowed_values:
            raise ValueError(
                f"评分项 {key} 的值 {score.value!r} 不在保存的选项里: {score.allowed_values}"
            )


# What this process last read or wrote for each rating file, by absolute path:
# a digest of the JSON content (formatting, key order and the history of visits
# do not count). A save refuses to overwrite a file whose content on disk no longer matches.
_LAST_SEEN_RATING_CONTENT: dict[str, str] = {}
# How long leaving an item may wait for another program's write to finish; what
# could not be written is tried again later.
VISIT_LOCK_WAIT_SECONDS = 0.5
# Project folders this process has seen on disk. A save into one that is gone
# would rebuild it at its old path.
_SEEN_PROJECT_FOLDERS: set[str] = set()


def _state_key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _rating_content_digest(payload: Any) -> str:
    if isinstance(payload, dict):
        # Another window that only opened and left the item changed no rating.
        payload = {key: value for key, value in payload.items() if key != HISTORY_KEY}
    canonical = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _load_rating_file(path: Path) -> Rating:
    payload = FileUtils.safe_json_load(path)
    _LAST_SEEN_RATING_CONTENT[_state_key(path)] = _rating_content_digest(payload)
    if not isinstance(payload, dict):
        raise ValueError("评分文件的格式不对")
    if payload.get("schema_version") != 3:
        raise ValueError("评分文件的 schema_version 不是 3")
    if "easyqcid" not in payload:
        raise ValueError("评分文件没有 easyqcid")
    _validate_score_domains(payload)
    return Rating.from_legacy_dict(payload)


def _rating_identity(rating: Rating) -> RatingIdentity:
    return RatingIdentity(
        module_name=rating.module_name,
        rater=rating.rater,
        easyqcid=rating.easyqcid,
    )


@dataclass
class SeenRating:
    """What one QC session last read, or wrote itself, in the rating file of
    its current item: a digest of the content, "" while there is no file.

    Several windows may rate the same module as the same rater. A save that
    passes this is refused when the file says something else by now, so that a
    window which still shows the old state never overwrites a newer rating.
    """

    content: str = ""

    @classmethod
    def of(cls, path: Path) -> "SeenRating":
        try:
            return cls(_rating_content_digest(FileUtils.safe_json_load(path)))
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError):
            # Reading the rating itself says what is wrong with the file.
            return cls("unreadable")


class RatingServiceError(RuntimeError):
    """Base class for rating persistence failures."""


class RatingIdentityConflictError(RatingServiceError):
    """An occupied canonical path declares another identity."""

    def __init__(
        self,
        path: Path,
        requested: RatingIdentity,
        actual: RatingIdentity | None,
        reason: str,
    ) -> None:
        self.path = path
        self.requested = requested
        self.actual = actual
        self.reason = reason
        super().__init__(f"没有覆盖评分文件 {path}：{reason}")


class RatingWriteRefusedError(RatingIdentityConflictError):
    """A save was refused and nothing was written; the message says why.

    Of the identity conflict's family, so every caller that already shows that
    refusal shows this one too. Its message stands alone, though.
    """

    def __init__(
        self,
        path: Path,
        requested: RatingIdentity,
        message: str,
    ) -> None:
        self.path = path
        self.requested = requested
        self.actual = None
        self.reason = message
        RuntimeError.__init__(self, message)


@dataclass(frozen=True)
class RatingScanIssue:
    path: Path
    code: str
    message: str


@dataclass(frozen=True)
class RatingScanRecord:
    rating: Rating
    path: Path
    identity: RatingIdentity


@dataclass
class RatingScanResult:
    records: list[RatingScanRecord]
    errors: list[RatingScanIssue]


class RatingScanError(RatingServiceError):
    """One or more rating files failed structural validation."""

    def __init__(self, result: RatingScanResult) -> None:
        self.result = result
        # Each issue is one "File <path> (<code>): <cause>" line. The path,
        # the code and the cause stay as they were; the wording is what lets
        # English mode translate a line inside the whole message. One issue
        # per line, because English mode translates each line of a
        # multi-line message on its own.
        details = "\n".join(
            f"文件 {issue.path}（{issue.code}）：{issue.message}"
            for issue in result.errors
        )
        message = "评分文件扫描失败"
        if details:
            message = f"评分文件扫描失败：{details}"
        super().__init__(message)


class RatingChangedElsewhereError(RatingWriteRefusedError):
    """The file was saved by another window or program since it was read."""

    @classmethod
    def refusing(cls, path: Path, identity: RatingIdentity) -> "RatingChangedElsewhereError":
        return cls(
            path,
            identity,
            "这个评分文件在打开之后被改过（可能是在外部编辑，或另一个窗口保存的），"
            f"这次没有保存：{path}。请关闭并重新打开质控窗口，或先刷新项目。",
        )


@dataclass
class LoadedRatingsState:
    ratings: list[Rating]
    qctable: pd.DataFrame
    original_table: pd.DataFrame
    original_wide_table: pd.DataFrame

    @cached_property
    def rating_dict(self) -> dict[str, dict[str, dict[str, Any]]]:
        """The complete rating payloads by entry; made when first asked for."""

        return RatingService.build_rating_dict(self.ratings)


class RatingRaterDirectoryIndex:
    """Constant-time canonical lookup for one interactive module/rater session."""

    def __init__(
        self,
        target_dir: str | os.PathLike[str],
        *,
        module_name: str,
        rater: str,
    ) -> None:
        RatingIdentity(module_name, rater, "_index_probe_")
        self.target_dir = Path(target_dir)
        self.module_name = module_name
        self.rater = rater

    @classmethod
    def build(
        cls,
        target_dir: str | os.PathLike[str],
        *,
        module_name: str,
        rater: str,
    ) -> "RatingRaterDirectoryIndex":
        return cls(
            target_dir,
            module_name=module_name,
            rater=rater,
        )

    def _identity(self, easyqcid: str) -> RatingIdentity:
        return RatingIdentity(self.module_name, self.rater, easyqcid)

    def find(self, easyqcid: str) -> list[Path]:
        identity = self._identity(easyqcid)
        canonical = self.target_dir / build_rating_filename(identity)
        if not canonical.exists() and not canonical.is_symlink():
            return []
        return RatingService._validated_matching_paths(
            [canonical],
            rating_root=self.target_dir.parent.parent,
        )

    def note_canonical_write(self) -> None:
        """Canonical lookups are path-derived and need no mutable index update."""

    def owns(self, target_dir: Path, identity: RatingIdentity) -> bool:
        return (
            Path(target_dir) == self.target_dir
            and identity.module_name == self.module_name
            and identity.rater == self.rater
        )


@dataclass
class _ReadRating:
    signature: tuple[int, ...]
    record: RatingScanRecord
    state_key: str
    content: str
    flat: dict[str, Any] | None = None


class RatingRecordCache:
    """Rating files already read, so that loading again reads only changed ones.

    Every save of a rating loads the project's results again; with thousands
    of ratings nearly all of that was reading files that had not changed. A
    file counts as unchanged while its inode, times and size do; ratings are
    written by replacing the file, which changes the inode. The ratings kept
    here are handed out again and must not be modified.
    """

    def __init__(self) -> None:
        self._entries: dict[Path, _ReadRating] = {}

    @staticmethod
    def signature(path: Path) -> tuple[int, ...] | None:
        """What identifies the content of a regular file; None for others."""

        try:
            info = os.lstat(path)
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode):
            return None
        return (info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)

    def find(self, path: Path, signature: tuple[int, ...] | None) -> RatingScanRecord | None:
        entry = self._entries.get(path)
        if entry is None or entry.signature != signature:
            return None
        # As after reading the file: this is the content last seen in it.
        _LAST_SEEN_RATING_CONTENT[entry.state_key] = entry.content
        return entry.record

    def add(self, signature: tuple[int, ...] | None, record: RatingScanRecord) -> None:
        key = _state_key(record.path)
        content = _LAST_SEEN_RATING_CONTENT.get(key)
        if signature is not None and content is not None:
            self._entries[record.path] = _ReadRating(signature, record, key, content)

    def keep_only(self, paths: Iterable[Path]) -> None:
        """Forget files that are gone, and those of another project."""

        kept = self._entries
        self._entries = {path: kept[path] for path in paths if path in kept}

    def flat(
        self,
        rating: Rating,
        path: Path | None,
        flatten: Callable[[Rating, Path | None], dict[str, Any]],
    ) -> dict[str, Any]:
        entry = self._entries.get(path) if path is not None else None
        if entry is None or entry.record.rating is not rating:
            return flatten(rating, path)
        if entry.flat is None:
            entry.flat = flatten(rating, path)
        return entry.flat


class RatingService:
    def __init__(
        self,
        project_or_service: Project | Any,
        *,
        record_cache: RatingRecordCache | None = None,
    ) -> None:
        self.project_or_service = project_or_service
        self._record_cache = record_cache

    @property
    def project(self) -> Project:
        if isinstance(self.project_or_service, Project):
            return self.project_or_service
        current = getattr(self.project_or_service, "current_project", None)
        if current is None:
            raise ValueError("当前项目未加载")
        return current

    def scan_rating_files(self) -> list[Path]:
        rating_dir = self.project.rating_dir
        project_folder = rating_dir.parent
        if project_folder.is_dir():
            _SEEN_PROJECT_FOLDERS.add(_state_key(project_folder))
        if rating_dir.is_symlink():
            return [rating_dir]
        if not rating_dir.exists():
            return []
        candidates: list[Path] = []
        for root, directory_names, file_names in os.walk(
            rating_dir,
            followlinks=False,
        ):
            root_path = Path(root)
            linked_directories = [
                root_path / name
                for name in directory_names
                if (root_path / name).is_symlink()
            ]
            candidates.extend(linked_directories)
            directory_names[:] = [
                name
                for name in directory_names
                if not (root_path / name).is_symlink()
            ]
            # The system's own scratch files (.DS_Store, Thumbs.db, ~$a.json,
            # ._a.json) are not ratings and are skipped unread. A symlink is
            # still reported, whatever its name.
            for name in file_names:
                path = root_path / name
                json_file = path.suffix.casefold() == ".json"
                # An ordinary rating needs no look at the disk here.
                if (json_file and not is_system_stray_file(path)) or path.is_symlink() or (
                    json_file and not path.is_file()
                ):
                    candidates.append(path)
        return sorted(candidates)

    @staticmethod
    def _path_safety_issue(
        path: Path,
        rating_root: Path,
    ) -> RatingScanIssue | None:
        absolute_root = Path(os.path.abspath(rating_root))
        absolute_path = Path(os.path.abspath(path))
        try:
            relative = absolute_path.relative_to(absolute_root)
        except ValueError:
            return RatingScanIssue(
                path,
                "path_escape",
                "评分路径不在 RatingFiles 目录里",
            )

        current = absolute_root
        for component in (None, *relative.parts):
            if component is not None:
                current = current / component
            if current.is_symlink():
                return RatingScanIssue(
                    path,
                    "symlink",
                    f"评分路径里有符号链接：{current}",
                )
        return None

    @staticmethod
    def _scan_one(
        path: Path,
        *,
        rating_root: Path | None = None,
        folder_checked: bool = False,
    ) -> tuple[RatingScanRecord | None, RatingScanIssue | None]:
        """Read and check one rating file.

        ``folder_checked``: the folder of ``path`` was found to be a plain
        one below ``rating_root`` in the same scan, so only the file itself
        is looked at again.
        """

        if rating_root is not None:
            if folder_checked and not path.is_symlink():
                safety_issue = None
            else:
                safety_issue = RatingService._path_safety_issue(path, rating_root)
            if safety_issue is not None:
                return None, safety_issue
            try:
                relative_parts = path.relative_to(rating_root).parts
            except ValueError:
                relative_parts = ()
            if len(relative_parts) != 3:
                return None, RatingScanIssue(
                    path,
                    "path_depth",
                    f"评分目录里有不认识的文件：{path}。请把它移出 RatingFiles（备份请放到别处）",
                )
        elif path.is_symlink():
            return None, RatingScanIssue(
                path,
                "symlink",
                f"评分路径是符号链接：{path}",
            )

        try:
            canonical_identity = parse_rating_filename(path.name)
        except RatingFilenameError as exc:
            # The codec's own reason is kept, after the sentence that says
            # what to do.
            return None, RatingScanIssue(
                path,
                "filename",
                "评分目录里有不认识的文件："
                f"{path}。请把它移出 RatingFiles（备份请放到别处）。原因：{exc}",
            )

        try:
            rating = _load_rating_file(path)
        except Exception as exc:
            # The line this issue becomes names the file already.
            return None, RatingScanIssue(path, "json_load", unparsable_reason(exc))

        try:
            body_identity = _rating_identity(rating)
        except RatingIdentityError as exc:
            return None, RatingScanIssue(path, "body_identity", str(exc))

        path_identity = canonical_identity

        if (
            path.parent.parent.name != path_identity.module_name
            or path.parent.name != path_identity.rater
        ):
            return None, RatingScanIssue(
                path,
                "path_identity_mismatch",
                "目录里的模块或评分者与文件名不一致",
            )
        if body_identity != path_identity:
            return None, RatingScanIssue(
                path,
                "path_identity_mismatch",
                "JSON 内容里的模块、评分者、easyqcid 与目录和文件名不一致",
            )

        return (
            RatingScanRecord(
                rating=rating,
                path=path,
                identity=path_identity,
            ),
            None,
        )

    @staticmethod
    def _validated_record(
        path: Path,
        *,
        rating_root: Path | None = None,
    ) -> RatingScanRecord:
        record, issue = RatingService._scan_one(path, rating_root=rating_root)
        if issue is not None:
            raise RatingScanError(RatingScanResult(records=[], errors=[issue]))
        if record is None:
            raise AssertionError("rating validation produced neither a record nor an issue")
        return record

    def validate_rating_file(self, path: Path) -> bool:
        record, issue = self._scan_one(
            path,
            rating_root=self.project.rating_dir,
)
        return record is not None and issue is None

    def load_rating(self, path: Path) -> Rating:
        return self._validated_record(
            path,
            rating_root=self.project.rating_dir,
        ).rating

    @staticmethod
    def find_rating_files_in_rater_dir(
        target_dir: Path,
        module_name: str,
        easyqcid: str,
        rater: str,
    ) -> list[Path]:
        index = RatingRaterDirectoryIndex.build(
            target_dir,
            module_name=module_name,
            rater=rater,
        )
        return index.find(easyqcid)

    @staticmethod
    def _validated_matching_paths(
        matches: list[Path],
        *,
        rating_root: Path | None = None,
    ) -> list[Path]:
        records: list[RatingScanRecord] = []
        errors: list[RatingScanIssue] = []
        for path in sorted(set(matches)):
            record, issue = RatingService._scan_one(
                path,
                rating_root=rating_root,
            )
            if issue is not None:
                errors.append(issue)
            elif record is None:
                raise AssertionError(
                    "rating validation produced neither a record nor an issue"
                )
            else:
                records.append(record)
        if errors:
            raise RatingScanError(RatingScanResult(records=records, errors=errors))
        return [record.path for record in records]

    @staticmethod
    def load_rating_payload(path: Path) -> dict[str, Any]:
        return RatingService._validated_record(
            path,
            rating_root=path.parents[2],
        ).rating.to_legacy_dict()

    @staticmethod
    def _casefold_sibling(
        parent: Path,
        requested_name: str,
    ) -> Path | None:
        if not parent.exists():
            return None
        try:
            for candidate in parent.iterdir():
                if (
                    candidate.name != requested_name
                    and candidate.name.casefold() == requested_name.casefold()
                ):
                    return candidate
        except OSError as exc:
            raise RatingServiceError(
                f"不能读取评分文件夹 {parent}: {exc}"
            ) from exc
        return None

    @staticmethod
    def _reject_casefold_write_conflicts(
        target_path: Path,
        identity: RatingIdentity,
    ) -> None:
        rating_root = target_path.parents[2]
        module_conflict = RatingService._casefold_sibling(
            rating_root,
            identity.module_name,
        )
        if module_conflict is not None:
            raise RatingIdentityConflictError(
                target_path,
                identity,
                None,
                f"模块名与已有的 {module_conflict} 只差大小写",
            )

        module_dir = rating_root / identity.module_name
        rater_conflict = RatingService._casefold_sibling(
            module_dir,
            identity.rater,
        )
        if rater_conflict is not None:
            raise RatingIdentityConflictError(
                target_path,
                identity,
                None,
                f"评分者与已有的 {rater_conflict} 只差大小写",
            )

        if not target_path.parent.exists():
            return
        # Runs inside the project write lock on every save, so compare names
        # only: one stat per directory entry made this linear in the number of
        # ratings a rater has saved. A name that differs from the target by
        # case alone is the only kind that can collide, and is inspected as
        # before (regular file, .json suffix) to keep the verdict unchanged.
        try:
            names = os.listdir(target_path.parent)
        except OSError as exc:
            raise RatingServiceError(
                f"不能读取评分文件夹 {target_path.parent}: {exc}"
            ) from exc
        target_name = target_path.name
        target_casefold = target_name.casefold()
        for name in names:
            if name == target_name or name.casefold() != target_casefold:
                continue
            candidate = target_path.parent / name
            if not candidate.is_file() or candidate.suffix.casefold() != ".json":
                continue
            raise RatingIdentityConflictError(
                target_path,
                identity,
                None,
                f"评分身份与已有文件 {candidate} 只差大小写",
            )

    def save_rating(
        self,
        rating: Rating,
        module_snapshot: QCModule | dict[str, Any] | None = None,
    ) -> Path:
        identity = _rating_identity(rating)
        target_path = canonical_rating_path(self.project.rating_dir, identity)
        return self._save_rating_to_path(target_path, identity, rating, module_snapshot)

    @staticmethod
    def save_rating_to_rater_dir(
        target_dir: Path,
        rating: Rating,
        module_snapshot: QCModule | dict[str, Any] | None = None,
        *,
        directory_index: RatingRaterDirectoryIndex | None = None,
        seen: SeenRating | None = None,
        visits: list[dict[str, Any]] | None = None,
    ) -> Path:
        """Save into one rater's folder; ``seen`` is what the caller last saw
        in this file (see :class:`SeenRating`) and is brought up to date.

        ``visits`` go into the file's history (:mod:`core.rating_history`);
        this save and what it changed are added to the last one. Without
        them the history stays as it is."""

        identity = _rating_identity(rating)
        target_path = canonical_rating_path(target_dir.parent.parent, identity)
        if target_path.parent != target_dir:
            raise RatingIdentityConflictError(
                target_path,
                identity,
                None,
                "目标文件夹与所请求的模块和评分者对不上",
            )
        return RatingService._save_rating_to_path(
            target_path,
            identity,
            rating,
            module_snapshot,
            directory_index,
            seen,
            visits,
        )

    @staticmethod
    def _save_rating_to_path(
        target_path: Path,
        identity: RatingIdentity,
        rating: Rating,
        module_snapshot: QCModule | dict[str, Any] | None,
        directory_index: RatingRaterDirectoryIndex | None = None,
        seen: SeenRating | None = None,
        visits: list[dict[str, Any]] | None = None,
    ) -> Path:
        if module_snapshot is None and rating.module_payload is None:
            raise ValueError("保存评分 JSON 需要完整质控模块快照")

        payload = rating.to_legacy_dict(module_snapshot)
        payload["schema_version"] = 3
        _validate_score_domains(payload)
        rating_root = target_path.parents[2]
        safety_issue = RatingService._path_safety_issue(
            target_path,
            rating_root,
        )
        if safety_issue is not None:
            raise RatingServiceError(safety_issue.message)

        # The writer lock and the save below would rebuild RatingFiles under a
        # project folder that moved away; refuse before anything is created.
        project_folder = rating_root.parent
        if (
            not project_folder.is_dir()
            and _state_key(project_folder) in _SEEN_PROJECT_FOLDERS
        ):
            raise RatingWriteRefusedError(
                target_path,
                identity,
                f"项目文件夹不在原来的位置：{project_folder}。"
                "请在“项目管理”里重新导入，或把文件夹改回去",
            )

        directory_parents_to_sync: list[Path] = []
        current = target_path.parent
        while not current.exists():
            directory_parents_to_sync.append(current.parent)
            current = current.parent

        with rating_write_lock(target_path):
            safety_issue = RatingService._path_safety_issue(
                target_path,
                rating_root,
            )
            if safety_issue is not None:
                raise RatingServiceError(safety_issue.message)
            RatingService._reject_casefold_write_conflicts(target_path, identity)
            if directory_index is not None:
                if not directory_index.owns(target_path.parent, identity):
                    raise RatingIdentityConflictError(
                        target_path,
                        identity,
                        None,
                        "评分文件夹的归属索引不认这个评分身份",
                    )

            # Taken before the file is read, checked before it is replaced.
            signature = RatingRecordCache.signature(target_path)
            stored: dict[str, Any] | None = None
            if target_path.exists():
                state_key = _state_key(target_path)
                seen_content = _LAST_SEEN_RATING_CONTENT.get(state_key)
                try:
                    on_disk_rating = _load_rating_file(target_path)
                    actual = _rating_identity(on_disk_rating)
                except Exception as exc:
                    raise RatingIdentityConflictError(
                        target_path,
                        identity,
                        None,
                        f"现有的评分文件无法校验：{exc}",
                    ) from exc
                if actual != identity:
                    raise RatingIdentityConflictError(
                        target_path,
                        identity,
                        actual,
                        "现有评分文件的内容声明的是另一个评分身份",
                    )
                # The load above recorded what is on disk now. If this process
                # last saw something else, the file was changed outside; put
                # that back, so the next attempt is refused the same way until
                # the file is read again.
                on_disk = _LAST_SEEN_RATING_CONTENT.get(state_key)
                if seen is not None:
                    changed = on_disk != seen.content
                else:
                    changed = seen_content is not None and on_disk != seen_content
                if changed:
                    if seen_content is not None:
                        _LAST_SEEN_RATING_CONTENT[state_key] = seen_content
                    raise RatingChangedElsewhereError.refusing(target_path, identity)
                stored = on_disk_rating.module_payload

            # The history is the file's own: what the caller's copy of the
            # rating or module says about it may be old.
            payload.pop(HISTORY_KEY, None)
            if visits:
                visits[-1].setdefault("saves", []).append(save_entry(stored, payload))
            history = merged_history((stored or {}).get(HISTORY_KEY), visits or [])
            if history:
                payload[HISTORY_KEY] = history
            target_path.parent.mkdir(parents=True, exist_ok=True)
            # JSON turns any other key type into text on the way to disk.
            written_content = _rating_content_digest(json.loads(json.dumps(payload)))
            FileUtils.safe_json_save(
                target_path,
                payload,
                before_replace=RatingService._unchanged_check(
                    target_path, identity, signature, stored
                ),
            )
            _LAST_SEEN_RATING_CONTENT[_state_key(target_path)] = written_content
            if seen is not None:
                seen.content = written_content
            _SEEN_PROJECT_FOLDERS.add(_state_key(project_folder))
            for directory in dict.fromkeys(
                [target_path.parent, *directory_parents_to_sync]
            ):
                _fsync_directory(directory)
            if directory_index is not None:
                directory_index.note_canonical_write()
        return target_path

    @staticmethod
    def _unchanged_check(
        path: Path,
        identity: RatingIdentity,
        signature: tuple[int, ...] | None,
        content: dict[str, Any] | None,
    ) -> Callable[[], None]:
        """Refuse to replace a file that no longer has the ``content`` read from it.

        The write lock keeps every EasyQC out in between, but some network
        drives do not pass locks on to other computers. ``signature`` was
        taken before reading; such drives may also report other times for the
        same file, so it only decides whether to read again.
        """

        def check() -> None:
            now = RatingRecordCache.signature(path)
            if now == signature or (
                None not in (now, content) and FileUtils.safe_json_load(path) == content
            ):
                return
            raise RatingChangedElsewhereError.refusing(path, identity)

        return check

    @staticmethod
    def add_visits(
        target_path: Path,
        identity: RatingIdentity,
        visits: list[dict[str, Any]],
    ) -> bool:
        """Write visits that saved nothing into an item's rating file.

        Everything else in the file is written back as it was read. False
        when the item has no rating: none is made. Raises when the file
        cannot be read or written, or is not the rating it should be; it is
        left as it was then.
        """

        if not os.path.lexists(target_path):
            return False
        safety_issue = RatingService._path_safety_issue(
            target_path, target_path.parents[2]
        )
        if safety_issue is not None:
            raise RatingServiceError(safety_issue.message)
        with rating_write_lock(
            target_path,
            create_lock_root=False,
            wait_seconds=VISIT_LOCK_WAIT_SECONDS,
        ):
            signature = RatingRecordCache.signature(target_path)
            if signature is None:  # deleted while waiting
                return False
            # Not _load_rating_file: what is read here is not shown to anyone.
            payload = FileUtils.safe_json_load(target_path)
            if (
                not isinstance(payload, dict)
                or payload.get("schema_version") != 3
                or (payload.get("name"), payload.get("rater"), payload.get("easyqcid"))
                != (identity.module_name, identity.rater, identity.easyqcid)
            ):
                raise RatingServiceError(
                    f"评分文件的内容和文件名对不上：{target_path}"
                )
            history = merged_history(payload.get(HISTORY_KEY), visits)
            FileUtils.safe_json_save(
                target_path,
                {**payload, HISTORY_KEY: history},
                before_replace=RatingService._unchanged_check(
                    target_path, identity, signature, payload
                ),
            )
        return True

    def scan_rating_records(self) -> RatingScanResult:
        records: list[RatingScanRecord] = []
        errors: list[RatingScanIssue] = []
        by_identity: dict[RatingIdentity, list[RatingScanRecord]] = {}
        module_casefold: dict[str, RatingScanRecord] = {}
        rater_casefold: dict[tuple[str, str], RatingScanRecord] = {}
        easyqcid_casefold: dict[str, RatingScanRecord] = {}

        rating_root = self.project.rating_dir
        cache = self._record_cache
        paths = self.scan_rating_files()
        if cache is not None:
            cache.keep_only(paths)
        checked_folders: set[Path] = set()
        for path in paths:
            issue = None
            # Taken before the file is read: a file replaced in between is
            # read again next time.
            signature = None if cache is None else cache.signature(path)
            record = None if cache is None else cache.find(path, signature)
            if record is None:
                record, issue = self._scan_one(
                    path, rating_root=rating_root,
                    folder_checked=path.parent in checked_folders,
                )
                if record is not None:
                    checked_folders.add(path.parent)
                    if cache is not None:
                        cache.add(signature, record)
            if issue is not None:
                errors.append(issue)
                continue
            if record is None:
                raise AssertionError("rating scan produced neither a record nor an issue")
            records.append(record)
            by_identity.setdefault(record.identity, []).append(record)

            identity = record.identity
            collision_fields: list[str] = []
            collision_paths: set[Path] = set()

            module_key = identity.module_name.casefold()
            prior_module = module_casefold.setdefault(module_key, record)
            if prior_module.identity.module_name != identity.module_name:
                collision_fields.append("module_name")
                collision_paths.add(prior_module.path)

            rater_key = (module_key, identity.rater.casefold())
            prior_rater = rater_casefold.setdefault(rater_key, record)
            if prior_rater.identity.rater != identity.rater:
                collision_fields.append("rater")
                collision_paths.add(prior_rater.path)

            easyqcid_key = identity.easyqcid.casefold()
            prior_easyqcid = easyqcid_casefold.setdefault(easyqcid_key, record)
            if prior_easyqcid.identity.easyqcid != identity.easyqcid:
                collision_fields.append("easyqcid")
                collision_paths.add(prior_easyqcid.path)

            if collision_fields:
                all_paths = sorted({record.path, *collision_paths})
                errors.append(
                    RatingScanIssue(
                        record.path,
                        "casefold_identity_collision",
                        (
                            f"只差大小写的评分身份冲突（{', '.join(collision_fields)}）："
                            + ", ".join(str(item) for item in all_paths)
                        ),
                    )
                )

        for identity, duplicate_records in by_identity.items():
            if len(duplicate_records) > 1:
                errors.append(
                    RatingScanIssue(
                        duplicate_records[1].path,
                        "duplicate_identity",
                        (
                            "评分身份重复 "
                            f"{identity.module_name}/{identity.rater}/{identity.easyqcid}："
                            + ", ".join(str(item.path) for item in duplicate_records)
                        ),
                    )
                )

        return RatingScanResult(records=records, errors=errors)

    def load_all_ratings(self) -> list[Rating]:
        return [rating for rating, _ in self.load_all_rating_records()]

    def load_all_rating_records(self) -> list[tuple[Rating, Path]]:
        result = self.scan_rating_records()
        if result.errors:
            raise RatingScanError(result)
        return [(record.rating, record.path) for record in result.records]

    def load_state(self, subjects: pd.DataFrame) -> LoadedRatingsState:
        """Load current ratings and their derived table state."""
        records = self.load_all_rating_records()
        ratings = [rating for rating, _ in records]
        original_table = self.rating_records_to_long_dataframe(records)
        original_wide_table = self.long_table_to_wide(original_table)
        return LoadedRatingsState(
            ratings=ratings,
            qctable=self.merge_subjects_with_rating_wide(original_wide_table, subjects),
            original_table=original_table,
            original_wide_table=original_wide_table,
        )

    @staticmethod
    def build_rating_dict(ratings: list[Rating]) -> dict[str, dict[str, dict[str, Any]]]:
        rating_dict: dict[str, dict[str, dict[str, Any]]] = {}
        for rating in ratings:
            rating_dict.setdefault(rating.easyqcid, {})
            rating_dict[rating.easyqcid][f"{rating.module_name}-{rating.rater}"] = rating.to_legacy_dict()
        return rating_dict

    def aggregate_to_wide(self, ratings: list[Rating], subjects: pd.DataFrame) -> pd.DataFrame:
        original_table = self.rating_records_to_long_dataframe([(rating, None) for rating in ratings])
        original_wide_table = self.long_table_to_wide(original_table)
        return self.merge_subjects_with_rating_wide(original_wide_table, subjects)

    def rating_records_to_long_dataframe(self, records: list[tuple[Rating, Path | None]]) -> pd.DataFrame:
        if not records:
            return pd.DataFrame()
        flatten = self._rating_to_flat_record
        if self._record_cache is not None:
            cache = self._record_cache
            rows = [cache.flat(rating, path, flatten) for rating, path in records]
        else:
            rows = [flatten(rating, path) for rating, path in records]
        return pd.DataFrame.from_records(rows)

    @staticmethod
    def professional_long_results(long_df: pd.DataFrame) -> pd.DataFrame:
        """Return a detached, display-safe projection of loaded rating facts.

        The source is the raw flattened frame produced by
        :meth:`rating_records_to_long_dataframe`. Only rating identity,
        naturally numbered score/tag values, notes, and time cross this
        boundary. The method performs no scan or persistence.
        """

        if not isinstance(long_df, pd.DataFrame):
            raise TypeError("professional long results input must be a pandas DataFrame")

        structural_columns = (
            "easyqcid",
            "module_name",
            "rater",
            "notes",
            "time",
        )
        if long_df.empty:
            return pd.DataFrame(
                {
                    column: pd.Series(dtype="string")
                    for column in structural_columns
                }
            )

        if long_df.columns.has_duplicates:
            duplicates = long_df.columns[long_df.columns.duplicated()].tolist()
            raise ValueError(f"评分长表包含重复列名: {duplicates}")

        identity_columns = ("easyqcid", "module_name", "rater")
        missing_identity = [
            column for column in identity_columns if column not in long_df.columns
        ]
        if missing_identity:
            raise ValueError(f"评分长表缺少身份列: {missing_identity}")

        normalized_identity = long_df.loc[:, list(identity_columns)].apply(
            lambda series: series.map(RatingService._normalize_long_identity)
        )
        for column in identity_columns:
            if normalized_identity[column].eq("").any():
                raise ValueError(f"评分长表身份列 {column} 为空")

        duplicate_mask = normalized_identity.duplicated(
            subset=list(identity_columns),
            keep=False,
        )
        if duplicate_mask.any():
            offenders = (
                normalized_identity.loc[duplicate_mask, list(identity_columns)]
                .drop_duplicates()
                .agg("/".join, axis=1)
                .tolist()
            )
            raise ValueError(
                "重复的评分身份(easyqcid/module_name/rater): "
                f"{offenders[:5]}"
            )

        numbered_pattern = re.compile(r"^(score|tag)(\d+)$")

        def numbered_columns(prefix: str) -> list[str]:
            columns: list[tuple[int, str]] = []
            for column in long_df.columns:
                if not isinstance(column, str):
                    continue
                match = numbered_pattern.fullmatch(column)
                if match is not None and match.group(1) == prefix:
                    columns.append((int(match.group(2)), column))
            return [column for _, column in sorted(columns)]

        score_columns = numbered_columns("score")
        tag_columns = numbered_columns("tag")
        selected = [
            *identity_columns,
            *score_columns,
            *tag_columns,
            *(column for column in ("notes", "time") if column in long_df.columns),
        ]
        result = long_df.loc[:, selected].copy(deep=True)
        result.loc[:, list(identity_columns)] = normalized_identity
        for column in ("notes", "time"):
            if column not in result.columns:
                result[column] = pd.Series(pd.NA, index=result.index, dtype="string")
        return result.loc[
            :,
            [
                *identity_columns,
                *score_columns,
                *tag_columns,
                "notes",
                "time",
            ],
        ].copy(deep=True)

    @staticmethod
    def attach_master_columns_to_long(
        long_df: pd.DataFrame,
        master_df: pd.DataFrame,
    ) -> pd.DataFrame:
        """Attach Master QC-list fields to sanitized long rating facts.

        Input: one professional-long rating frame and one Master QC-list frame.
        Output: one detached current-Master intersection ordered as Master
        identity/context followed by rating facts. Ratings outside the current
        Master list remain untouched in storage and are absent from this
        derived frame. The method performs no scan or persistence.
        """

        if not isinstance(long_df, pd.DataFrame):
            raise TypeError("professional long input must be a pandas DataFrame")
        if not isinstance(master_df, pd.DataFrame):
            raise TypeError("Master QC list must be a pandas DataFrame")
        if long_df.columns.has_duplicates:
            duplicates = long_df.columns[long_df.columns.duplicated()].tolist()
            raise ValueError(f"评分长表包含重复列名: {duplicates}")
        if master_df.columns.has_duplicates:
            duplicates = master_df.columns[master_df.columns.duplicated()].tolist()
            raise ValueError(f"Master QC list 包含重复列名: {duplicates}")
        if "easyqcid" not in long_df.columns or "easyqcid" not in master_df.columns:
            raise ValueError("Both long results and Master QC list require easyqcid")

        def normalized_easyqcid(frame: pd.DataFrame, source_name: str) -> pd.Series:
            try:
                normalized = frame["easyqcid"].map(
                    RatingService._normalize_long_identity
                )
            except ValueError as exc:
                raise ValueError(f"{source_name} easyqcid 必须是标量") from exc
            if normalized.eq("").any():
                raise ValueError(f"{source_name} easyqcid 为空")
            return normalized

        normalized_long_ids = normalized_easyqcid(long_df, "评分长表")
        normalized_master_ids = normalized_easyqcid(master_df, "Master QC list")
        duplicate_master_mask = normalized_master_ids.duplicated(keep=False)
        if duplicate_master_mask.any():
            offenders = (
                normalized_master_ids.loc[duplicate_master_mask]
                .drop_duplicates()
                .tolist()
            )
            raise ValueError(
                "Master QC list 包含重复 easyqcid: "
                f"{offenders[:5]}"
            )

        rating_columns = [
            column for column in long_df.columns if column != "easyqcid"
        ]
        reserved_columns = set(long_df.columns)
        master_renames: dict[Any, Any] = {}
        master_columns: list[Any] = []
        for column in master_df.columns:
            if column == "easyqcid":
                continue
            candidate = column
            while candidate in reserved_columns:
                candidate = f"master.{candidate}"
            master_renames[column] = candidate
            master_columns.append(candidate)
            reserved_columns.add(candidate)

        prepared_long = long_df.copy(deep=False)
        prepared_long["easyqcid"] = normalized_long_ids
        prepared_master = master_df.rename(
            columns=master_renames,
            copy=False,
        ).copy(deep=False)
        prepared_master["easyqcid"] = normalized_master_ids
        result = prepared_long.merge(
            prepared_master,
            on="easyqcid",
            how="inner",
            sort=False,
            validate="many_to_one",
            copy=False,
        )
        return result.loc[
            :,
            ["easyqcid", *master_columns, *rating_columns],
        ].copy(deep=True)

    @staticmethod
    def _normalize_long_identity(value: Any) -> str:
        if not pd.api.types.is_scalar(value):
            raise ValueError("评分长表身份值必须是标量")
        if bool(pd.isna(value)):
            return ""
        return str(value).strip()

    def long_table_to_wide(self, long_df: pd.DataFrame) -> pd.DataFrame:
        if long_df.empty:
            return pd.DataFrame()

        dup_keys = ["easyqcid", "module_name", "rater"]
        duplicates = long_df[long_df.duplicated(subset=dup_keys, keep=False)]
        if not duplicates.empty:
            offenders = (
                duplicates[dup_keys].drop_duplicates()
                .astype(str)
                .agg("/".join, axis=1)
                .tolist()
            )
            raise ValueError(
                f"重复的评分身份(easyqcid/module/rater),F-RAT-3 不变量被破坏: {offenders[:5]}"
            )

        wide = long_df.pivot_table(index="easyqcid", columns=["module_name", "rater"], aggfunc="first").reset_index()
        new_columns = []
        for col in wide.columns:
            if col == "easyqcid" or (isinstance(col, tuple) and col[0] == "easyqcid"):
                new_columns.append("easyqcid")
            else:
                new_columns.append(f"{col[1]}.{col[2]}.{col[0]}")
        wide.columns = new_columns
        wide["easyqcid"] = wide["easyqcid"].astype(str)
        return wide

    def merge_subjects_with_rating_wide(self, rating_wide: pd.DataFrame, subjects: pd.DataFrame) -> pd.DataFrame:
        if rating_wide.empty:
            return subjects.copy()

        overlapping = sorted(
            str(column)
            for column in rating_wide.columns
            if str(column) != "easyqcid" and column in set(subjects.columns)
        )
        if overlapping:
            raise ValueError(
                "质控名单列与评分结果列同名，无法合并（请移除名单中的点号列）: "
                f"{overlapping}"
            )

        subjects = subjects.copy()
        if "easyqcid" in subjects.columns:
            subjects["easyqcid"] = subjects["easyqcid"].astype(str)
        if "easyqcid" in rating_wide.columns:
            rating_wide = rating_wide.copy()
            rating_wide["easyqcid"] = rating_wide["easyqcid"].astype(str)

        result = pd.merge(subjects, rating_wide, on="easyqcid", how="left")
        # 只丢评分宽表带来的查看器命令列，按列名最后一段判断；名单里名字带 .code 的列
        # （如 visit.code）不再被误删。
        rating_columns = set(rating_wide.columns) - {"easyqcid"}
        result = result.drop(
            columns=[
                col
                for col in result.columns
                if col in rating_columns
                and col.rsplit(".", 1)[-1] in ("code", "code_exe")
            ]
        )

        score_cols = [col for col in result.columns if re.search(r"\.score\d+$", col) and col != "easyqcid"]
        tag_cols = [col for col in result.columns if re.search(r"\.tag\d+$", col) and col != "easyqcid"]
        notes_cols = [col for col in result.columns if re.search(r"\.notes\d+$", col) and col != "easyqcid"]
        other_cols = [
            col
            for col in result.columns
            if col != "easyqcid"
            and not re.search(r"\.score\d+$", col)
            and not re.search(r"\.tag\d+$", col)
            and not re.search(r"\.notes\d+$", col)
        ]

        return result[["easyqcid"] + score_cols + tag_cols + notes_cols + other_cols]

    def _rating_to_flat_record(self, rating: Rating, path: Path | None = None) -> dict[str, Any]:
        """Flatten one rating without allocating an intermediate DataFrame."""
        data = rating.to_legacy_dict()
        flattened: dict[str, Any] = {}

        for key, value in data.items():
            # The viewer commands, how they were run and the order of the list stay in the rating
            # files; the results table lists ratings.
            if key not in (
                "scores", "tags", "code_exe", "commands", "qc_order",
                "software", "viewer_record", "easyqc_version", HISTORY_KEY,
            ):
                flattened[key] = value

        if isinstance(data.get("code_exe"), dict):
            flattened["code_exe"] = ""
            for code_value in data["code_exe"].values():
                if isinstance(code_value, dict):
                    for sub_value in code_value.values():
                        flattened["code_exe"] = f"{flattened['code_exe']}; {sub_value};"
                else:
                    flattened["code_exe"] = code_value

        for score_key, score_value in data.get("scores", {}).items():
            if isinstance(score_value, dict):
                for sub_key, sub_value in score_value.items():
                    suffix = "" if sub_key == "value" else sub_key
                    flattened[f"score{score_key}{suffix}"] = sub_value
            else:
                flattened[f"score{score_key}"] = score_value

        for tag_key, tag_value in data.get("tags", {}).items():
            if isinstance(tag_value, dict):
                for sub_key, sub_value in tag_value.items():
                    suffix = "" if sub_key == "value" else sub_key
                    flattened[f"tag{tag_key}{suffix}"] = sub_value
            else:
                flattened[f"tag{tag_key}"] = tag_value

        if path is not None:
            flattened["filename"] = path.name
            flattened["filepath"] = str(path)

        flattened["module_name"] = flattened.pop("name")
        return flattened

    def rating_to_flat_dataframe(
        self,
        rating: Rating,
        path: Path | None = None,
    ) -> pd.DataFrame:
        return pd.DataFrame([self._rating_to_flat_record(rating, path)])


__all__ = [
    "LoadedRatingsState",
    "RatingIdentityConflictError",
    "RatingRaterDirectoryIndex",
    "RatingScanError",
    "RatingScanIssue",
    "RatingScanRecord",
    "RatingScanResult",
    "RatingService",
    "RatingServiceError",
    "RatingChangedElsewhereError",
    "RatingWriteRefusedError",
    "SeenRating",
]
