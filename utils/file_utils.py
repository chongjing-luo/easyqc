#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文件工具模块
提供文件操作相关的实用函数
"""

import errno
import json
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional

from utils.logger import log_error, log_info


def _read_process_umask() -> int:
    # Read once at import (the main thread, before any worker starts): os.umask
    # can only be read by setting it, which is not safe while threads create files.
    current = os.umask(0)
    os.umask(current)
    return current


_PROCESS_UMASK = _read_process_umask()


def replacement_file_mode(target: str | os.PathLike[str]) -> int:
    """Permission bits a file written over ``target`` should keep.

    An existing file keeps its own bits; a new file gets the ordinary default
    for this process (``0o666`` minus the umask), exactly as ``open()`` would.
    """

    try:
        return stat.S_IMODE(os.stat(target).st_mode)
    except OSError:
        return 0o666 & ~_PROCESS_UMASK


def match_replacement_mode(temporary: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
    """Give a private temporary file the permissions ``target`` should have.

    ``tempfile`` creates files readable only by their owner; renaming one over
    a shared project file would otherwise lock other accounts out of it.
    """

    if os.name != "posix":
        return
    try:
        os.chmod(temporary, replacement_file_mode(target))
    except OSError:
        # Some network file systems refuse chmod; the write itself still counts.
        pass


def _fsync_directory(path: Path) -> None:
    """Make a rename inside ``path`` reach the disk.

    ``os.replace`` only rewrites an entry of the parent directory, and that
    entry stays in memory until the directory itself is fsynced; without this
    step a crash after the write can lose the new file.
    """
    if os.name != "posix":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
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
            getattr(errno, "EOPNOTSUPP", errno.EINVAL),
        }:
            # The file system cannot fsync a directory here. The file itself is
            # complete and in place, so the write still counts.
            return
        raise


# Windows refuses to replace a file while any program has it open (another
# EasyQC reading it, a virus scanner, a sync client); they do for milliseconds.
_REPLACES_WAIT_FOR_READERS = os.name == "nt"
_REPLACE_WAIT_SECONDS = 1.0


def _replace_file(source: Path, target: Path) -> None:
    deadline = time.monotonic() + _REPLACE_WAIT_SECONDS
    while True:
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if not _REPLACES_WAIT_FOR_READERS or time.monotonic() >= deadline:
                raise
        time.sleep(0.02)


class UnparsableFileError(ValueError):
    """A file that could not be read as data; its path and the reason are apart.

    ``str()`` names the file, for callers that show the text as it is:
    ``无法解析 <路径>：<原因>``. A caller that names the file in a sentence of
    its own uses ``reason`` (see ``unparsable_reason``), so the path is not
    said twice.
    """

    def __init__(self, path: object, reason: str) -> None:
        super().__init__(f"无法解析 {os.fspath(path)}：{reason}")
        self.path = os.fspath(path)
        self.reason = reason


class UnparsableJsonFileError(UnparsableFileError, json.JSONDecodeError):
    """The JSON in a file is broken: still the parser's own error, same position."""

    def __init__(self, path: object, error: json.JSONDecodeError) -> None:
        # Same error at the same position; only the path is put in front.
        json.JSONDecodeError.__init__(
            self, f"无法解析 {os.fspath(path)}：{error.msg}", error.doc, error.pos
        )
        self.path = os.fspath(path)
        self.reason = str(error)


def unparsable_reason(error: BaseException) -> str:
    """The reason alone when ``error`` comes from ``FileUtils.safe_json_load``
    (the caller names the file itself); its text as it is otherwise."""

    if isinstance(error, UnparsableFileError):
        return error.reason
    return str(error)


class FileUtils:
    """文件操作工具类"""
    
    def __init__(self):
        self.supported_formats = ['.csv', '.json']

    def read_file(self, file_path: str) -> Optional[str]:
        """读取文件内容"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return f.read()
        except FileNotFoundError:
            log_error(f"File not found: {file_path}", "FileUtils", show_popup=False)
            return None
        except Exception as e:
            log_error(f"File not read: {e}", "FileUtils", show_popup=False)
            return None


    def copy_file(self, dir_from: str, dir_to: str, files: str, subdir_list: list=None):
        source_root = Path(dir_from)
        target_root = Path(dir_to)
        filenames = [files] if isinstance(files, str) else list(files)
        subdirs = subdir_list or [None]
        copied_files = []

        for subdir in subdirs:
            source_dir = source_root / subdir if subdir else source_root
            target_dir = target_root / subdir if subdir else target_root
            target_dir.mkdir(parents=True, exist_ok=True)

            for filename in filenames:
                source_file = source_dir / filename
                target_file = target_dir / filename
                if not source_file.exists():
                    log_error(f"Source file not found: {source_file}", "FileUtils", show_popup=False)
                    continue
                shutil.copy2(source_file, target_file)
                copied_files.append(str(target_file))
                log_info(f"File copied: {source_file} -> {target_file}", "FileUtils")

        return copied_files

    @staticmethod
    def atomic_write(
        file_path: str | os.PathLike[str],
        content: str,
        encoding: str = 'utf-8',
        *,
        before_replace: Callable[[], None] | None = None,
    ) -> None:
        """Write a whole file or nothing.

        ``before_replace`` is called when the new content is complete on disk;
        if it raises, the file stays as it was.
        """
        path = Path(file_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=".eqc-",
            suffix=".tmp",
            dir=path.parent,
        )
        temp_path = Path(temp_name)

        try:
            with os.fdopen(descriptor, 'w', encoding=encoding, newline='') as f:
                descriptor = -1
                f.write(content)
                f.flush()
                os.fsync(f.fileno())
            match_replacement_mode(temp_path, path)
            if before_replace is not None:
                before_replace()
            _replace_file(temp_path, path)
            _fsync_directory(path.parent)
        finally:
            try:
                if descriptor >= 0:
                    os.close(descriptor)
            finally:
                temp_path.unlink(missing_ok=True)

    @staticmethod
    def safe_json_load(file_path: str | os.PathLike[str]) -> Any:
        # A file that cannot be read is reported with its path: callers show
        # this text as it is, and "Expecting value: line 1 column 1" alone
        # does not say which settings, rating, module or project list is
        # broken. Both stay ``ValueError``, which the callers catch.
        try:
            # Some editors on Windows put a byte order mark first.
            with open(file_path, 'r', encoding='utf-8-sig') as f:
                return json.load(f)
        except json.JSONDecodeError as exc:
            raise UnparsableJsonFileError(file_path, exc) from exc
        except UnicodeDecodeError as exc:
            raise UnparsableFileError(file_path, str(exc)) from exc

    @staticmethod
    def safe_json_save(
        file_path: str | os.PathLike[str],
        data: Any,
        indent: int = 4,
        *,
        before_replace: Callable[[], None] | None = None,
    ) -> None:
        content = json.dumps(data, indent=indent, ensure_ascii=False)
        FileUtils.atomic_write(file_path, content, before_replace=before_replace)
