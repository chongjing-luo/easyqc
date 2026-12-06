#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文件工具模块
提供文件操作相关的实用函数
"""

import json
import os
import shutil
import stat
import tempfile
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
            log_error(f"文件未找到: {file_path}", "FileUtils", show_popup=False)
            return None
        except Exception as e:
            log_error(f"读取文件时出错: {e}", "FileUtils", show_popup=False)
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
                    log_error(f"源文件不存在: {source_file}", "FileUtils", show_popup=False)
                    continue
                shutil.copy2(source_file, target_file)
                copied_files.append(str(target_file))
                log_info(f"复制文件: {source_file} -> {target_file}", "FileUtils")

        return copied_files

    @staticmethod
    def atomic_write(file_path: str | os.PathLike[str], content: str, encoding: str = 'utf-8') -> None:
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
            os.replace(temp_path, path)
        finally:
            try:
                if descriptor >= 0:
                    os.close(descriptor)
            finally:
                temp_path.unlink(missing_ok=True)

    @staticmethod
    def safe_json_load(file_path: str | os.PathLike[str]) -> Any:
        with open(file_path, 'r', encoding='utf-8') as f:
            return json.load(f)

    @staticmethod
    def safe_json_save(file_path: str | os.PathLike[str], data: Any, indent: int = 4) -> None:
        content = json.dumps(data, indent=indent, ensure_ascii=False)
        FileUtils.atomic_write(file_path, content)
