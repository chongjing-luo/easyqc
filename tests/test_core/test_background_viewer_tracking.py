"""Shell launchers that background a viewer are tracked by process group.

A Shell command such as ``freeview a.mgz &`` exits 0 at once while the
viewer keeps running in the same (new) session/process group.  EasyQC keeps
tracking it while that group has live members and notices on its own when
the user closes the viewer; earlier versions kept it "running" forever.
"""

from __future__ import annotations

import os
import sys
import time

import pytest

from core.command_output import CommandOutputJournal, ViewerExecutionContext
from core.code_executor import CodeExecutor, group_has_live_members


pytestmark = pytest.mark.skipif(os.name == "nt", reason="POSIX process groups")


@pytest.fixture
def executor(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "core.code_executor.CommandOutputJournal",
        lambda: CommandOutputJournal(log_root=tmp_path / "journal"),
    )
    executor = CodeExecutor(shell_enabled=True)
    yield executor
    executor.close_current_processes(timeout=1)


def _context(easyqcid: str) -> ViewerExecutionContext:
    return ViewerExecutionContext("AnatQC", "rater1", easyqcid, 0)


def _exit_events(executor):
    return [
        event
        for event in executor.command_output_since(0).events
        if event.kind == "exit"
    ]


def _wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


def test_backgrounded_viewer_counts_until_it_ends_then_is_detected(executor):
    process = executor.start_command(
        "sleep 0.6 &",
        output_context=_context("SUB001"),
    )

    # The launcher shell already exited 0; the viewer still runs.
    assert process.poll() == 0
    assert _exit_events(executor) == []
    assert process in executor.current_processes
    assert group_has_live_members(process.pid)

    assert _wait_until(lambda: _exit_events(executor) != [])
    [exit_event] = _exit_events(executor)
    assert exit_event.returncode == 0
    assert not exit_event.stop_requested
    assert executor.current_processes == []


def test_shell_command_without_background_work_is_finished_at_once(executor):
    executor.start_command("true", output_context=_context("SUB001"))

    assert [event.returncode for event in _exit_events(executor)] == [0]
    assert executor.current_processes == []


def test_closing_also_stops_a_backgrounded_viewer(executor):
    process = executor.start_command(
        "sleep 30 &",
        output_context=_context("SUB001"),
    )
    assert process.poll() == 0
    assert group_has_live_members(process.pid)

    executor.close_current_processes(timeout=2)

    assert _wait_until(lambda: not group_has_live_members(process.pid))
    [exit_event] = _exit_events(executor)
    assert exit_event.stop_requested
    assert executor.current_processes == []


def test_running_commands_list_and_stop_only_the_selected_ones(executor):
    first = executor.start_command("sleep 30", output_context=_context("SUB001"))
    second = executor.start_command("sleep 30 &", output_context=_context("SUB002"))

    running = executor.running_commands()
    assert [item.context.easyqcid for item in running] == ["SUB001", "SUB002"]
    assert [item.pid for item in running] == [first.pid, second.pid]
    assert [item.launcher_exited for item in running] == [False, True]
    assert all(item.label for item in running)
    assert all(item.started_at is not None for item in running)

    stopped = executor.stop_commands([running[1].execution_id, "already-gone"])

    assert stopped == 1
    assert [item.context.easyqcid for item in executor.running_commands()] == [
        "SUB001"
    ]
    assert _wait_until(lambda: not group_has_live_members(second.pid))
    assert first.poll() is None
    exit_events = _exit_events(executor)
    assert [event.stop_requested for event in exit_events] == [True]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
def test_group_liveness_ignores_unreaped_zombies():
    # A group whose only member exited is not alive even if nothing reaped it.
    import subprocess

    # A leader-only group is only found by the full /proc scan, whose duration
    # grows with the machine's process count, so the leader must not expire
    # while that scan runs.
    leader = subprocess.Popen(["sleep", "60"], start_new_session=True)
    assert group_has_live_members(leader.pid)
    leader.kill()
    os.waitid(os.P_PID, leader.pid, os.WEXITED | os.WNOWAIT)
    assert not group_has_live_members(leader.pid)
    leader.wait()
