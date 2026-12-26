"""scripts/check_viewer_command.py: what EasyQC sees when it starts a command."""

from __future__ import annotations

import importlib.util
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from core.command_output import CommandOutputJournal

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_viewer_command.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_viewer_command", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def checker(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "core.code_executor.CommandOutputJournal",
        lambda: CommandOutputJournal(log_root=tmp_path / "journal"),
    )
    return _load()


def _python(code: str) -> str:
    args = [sys.executable, "-c", code]
    return subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)


def test_a_program_that_keeps_running_is_reported_and_closed(checker) -> None:
    result = checker.check_command(
        _python("import time; time.sleep(60)"),
        shell=False,
        seconds=0.5,
    )
    assert result["status"] == "running"
    assert result["closed_by_easyqc"] is True


def test_a_program_that_fails_at_once_is_reported_with_its_error(checker, monkeypatch) -> None:
    monkeypatch.setattr("core.code_executor._VIEWER_STARTUP_TIMEOUT", 10.0)
    result = checker.check_command(
        _python("import sys; print('cannot open the image', file=sys.stderr); sys.exit(4)"),
        shell=False,
        seconds=0.5,
    )
    assert result["status"] == "failed_at_start"
    assert "exit=4" in result["error"]
    assert "cannot open the image" in result["error"]
    assert result["error"].startswith("The viewer exited right after starting")


def test_several_commands_are_started_as_easyqc_starts_them(checker) -> None:
    result = checker.check_command(
        f"MULTICMD {_python('print(111)')};|{_python('print(222)')}", shell=False, seconds=2
    )
    assert result["status"] == "exited"
    assert {"stdout: 111", "stdout: 222"} <= set(result["output"])


def test_a_program_that_ends_without_error_is_reported(checker) -> None:
    result = checker.check_command(_python("pass"), shell=False, seconds=2)
    assert result["status"] == "exited"
    assert result["exit_code"] == 0


@pytest.mark.skipif(os.name == "nt", reason="POSIX Shell background jobs")
def test_a_shell_launcher_with_a_background_viewer(checker) -> None:
    result = checker.check_command(
        _python("import time; time.sleep(60)") + " &",
        shell=True,
        seconds=0.5,
    )
    assert result["status"] == "launcher_exited_viewer_running"
    assert result["closed_by_easyqc"] is True


def test_command_line_prints_a_report_and_writes_the_summary(checker, tmp_path, capsys) -> None:
    summary = tmp_path / "summary.json"
    assert checker.main(
        [_python("import time; time.sleep(60)"), "--seconds", "0.3", "--json", str(summary)]
    ) == 0
    printed = capsys.readouterr().out
    assert "Status  : running" in printed
    data = json.loads(summary.read_text(encoding="utf-8"))
    assert data["mode"] == "direct" and data["status"] == "running"
