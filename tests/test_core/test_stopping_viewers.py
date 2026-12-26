"""Stopping a viewer ends the viewer, not only the script that started it.

A script around a viewer ends at once when it is told to; the viewer may not.
EasyQC then started the next one beside it, and each "Next" left one more.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from core.code_executor import CodeExecutor, group_has_live_members
from core.command_output import CommandOutputJournal


pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX process groups")

# "deaf" does not end on SIGTERM.
_VIEWER = """
import pathlib, signal, sys, time
if "deaf" in sys.argv:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
pathlib.Path(sys.argv[1]).touch()
while True:
    time.sleep(0.05)
"""


@pytest.fixture
def logged(monkeypatch) -> list[str]:
    messages: list[str] = []
    monkeypatch.setattr(
        "core.code_executor.log_error",
        lambda message, *_args, **_kwargs: messages.append(message),
    )
    return messages


@pytest.fixture
def start(tmp_path, logged):
    """Start a wrapped viewer; the fixture ends whatever is left."""

    (tmp_path / "viewer.py").write_text(_VIEWER, encoding="utf-8")
    wrapper = tmp_path / "wrapper"
    wrapper.write_text(
        f'#!/bin/bash\n"{sys.executable}" "{tmp_path}/viewer.py" "$@"\nexit $?\n',
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    executors = []

    def _start(name, *options, executor=None):
        if executor is None:
            executor = CodeExecutor(
                command_output_journal=CommandOutputJournal(log_root=tmp_path / name),
            )
            executors.append(executor)
        opened = tmp_path / f"opened-{name}"
        process = executor.start_command([str(wrapper), str(opened), *options])
        _wait_for(opened)
        return executor, process

    yield _start
    for executor in executors:
        executor.close_current_processes(timeout=0.5)


def _wait_for(path, timeout=20.0) -> None:
    deadline = time.monotonic() + timeout
    while not path.exists():
        assert time.monotonic() < deadline, f"{path.name} did not appear"
        time.sleep(0.02)


def _exit_events(executor):
    return [
        event
        for event in executor.command_output_since(0).events
        if event.kind == "exit"
    ]


def test_a_viewer_that_outlives_its_script_is_ended_too(start, logged) -> None:
    executor, process = start("deaf", "deaf")

    executor.close_current_processes(timeout=0.3)

    assert not group_has_live_members(process.pid)
    assert executor.current_processes == []
    assert logged == []


def test_viewers_stopped_together_all_end_and_are_no_failed_starts(
    start, logged
) -> None:
    executor, first = start("one", "deaf")
    _executor, second = start("two", executor=executor)
    _executor, third = start("three", "deaf", executor=executor)

    executor.close_current_processes(timeout=0.5)

    assert not any(group_has_live_members(p.pid) for p in (first, second, third))
    assert [event.stop_requested for event in _exit_events(executor)] == [True] * 3
    assert logged == []


def test_a_crashed_viewer_that_macos_cannot_remove_yet_is_given_up(
    tmp_path, monkeypatch, logged
) -> None:
    """It is "exiting" for long: no signal reaches it, no code comes."""

    class StuckViewer:
        pid = 7301
        returncode = None

        def wait(self, timeout=None):
            assert timeout is not None, "wait() without a timeout would block"
            raise subprocess.TimeoutExpired("viewer", timeout)

        def poll(self):
            return None

    def refuse(*_args):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr("core.code_executor.subprocess.Popen", lambda *_a, **_k: StuckViewer())
    monkeypatch.setattr("core.code_executor.os.getpgid", lambda pid: pid)
    monkeypatch.setattr("core.code_executor.os.killpg", refuse)
    monkeypatch.setattr("core.code_executor.sys.platform", "darwin")
    monkeypatch.setattr("core.code_executor.list_running_members", lambda _groups: {})
    executor = CodeExecutor(
        system="Darwin",
        command_output_journal=CommandOutputJournal(log_root=tmp_path / "journal"),
    )
    executor.start_command("viewer image.nii.gz")

    executor.close_current_processes()

    assert executor.current_processes == []
    [exit_event] = _exit_events(executor)
    assert exit_event.stop_requested
    [message] = logged
    assert "still exiting" in message
