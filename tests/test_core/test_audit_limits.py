"""Waits and sizes that had no end (audit of 2026-12-26)."""

from __future__ import annotations

import subprocess
import sys
import time

import pytest

from core.app_services import build_app_services
from core.code_executor import CodeExecutor
from core.configuration_service import ConfigurationError
from core.result_association import project_associations
from core.terminal_environment import TerminalEnvironment
from models.folder_match import FolderMatchRequest
from tests.test_core.test_result_association import _runs_rule, _runs_table


def test_saving_a_constant_leaves_the_module_files_alone(tmp_path):
    service = build_app_services(tmp_path / "projects.json").configuration_service
    service.create_project("A", tmp_path)
    folder = service.current_project.path / "modules"

    def files():
        return {path.name: path.stat().st_ino for path in folder.iterdir()}

    before = files()
    assert before
    service.add_constant("root", "/data")
    assert files() == before
    service.add_module("Second", "Second")
    assert len(files()) == len(before) + 1


def test_a_folder_pattern_that_could_hang_is_refused(tmp_path):
    service = build_app_services(tmp_path / "projects.json").configuration_service
    service.create_project("A", tmp_path)
    request = FolderMatchRequest("directory", "regex", "(a+)+$", "direct", 1, "easyqcid")
    with pytest.raises(ConfigurationError, match="卡住"):
        service.draft_from_folder_matches(tmp_path, request)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_stubborn_viewers_are_waited_for_together(tmp_path):
    executor = CodeExecutor()
    ignore = [
        sys.executable, "-c",
        "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)",
    ]
    for _ in range(3):
        process = subprocess.Popen(ignore, start_new_session=True)
        executor.current_processes.append(process)
    time.sleep(0.6)
    started = time.monotonic()
    processes = list(executor.current_processes)
    executor.close_current_processes(timeout=1)
    assert time.monotonic() - started < 2
    assert all(process.poll() is not None for process in processes)
    executor.close()


def test_a_hanging_environment_read_is_waited_for_once():
    environment = TerminalEnvironment()
    environment._finished.clear()
    environment._started_at = time.monotonic()
    started = time.monotonic()
    for _ in range(5):
        assert not environment.wait(0.2)
    assert time.monotonic() - started < 0.6


def test_a_rule_that_makes_too_many_columns_is_refused(monkeypatch):
    monkeypatch.setattr("core.result_association.MAX_GENERATED_COLUMNS", 1)
    with pytest.raises(ValueError, match="2 种取值，会生成 2 列"):
        project_associations(_runs_table(), [], (_runs_rule(),), strict=True)
