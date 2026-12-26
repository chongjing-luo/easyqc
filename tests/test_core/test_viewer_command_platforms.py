"""Viewer commands on the operating system the tests run on.

Each case starts real processes through ``CodeExecutor`` in both execution
modes, the way a module's command is started during QC: the command text is
expanded from a template with quoted placeholders, then started directly or
through the system Shell (``/bin/sh`` on Linux and macOS, ``cmd.exe`` on
Windows). The "viewer" is a small Python script, so the same cases run
unchanged on every row of the CI matrix (Ubuntu, Windows, macOS); together
they are the automated part of the compatibility matrix in
``scripts/check_viewer_command.py``.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

import pytest

from core.code_executor import CodeExecutor, CodeExecutorError
from core.command_output import CommandOutputJournal

MODES = ("direct", "shell")

VIEWER = """\
import json, sys, time
out, mode = sys.argv[1], sys.argv[2]
args = sys.argv[3:]
with open(out, "w", encoding="utf-8") as handle:
    json.dump(args, handle)
if mode == "fail":
    print("viewer could not open " + (args[0] if args else ""), file=sys.stderr)
    sys.exit(3)
if mode == "stay":
    time.sleep(60)
"""

# A launcher that starts another program and passes its arguments through,
# as ``conda run -n ENV program ...`` does.
WRAPPER = """\
import subprocess, sys
sys.exit(subprocess.call([sys.executable] + sys.argv[1:]))
"""

# A "viewer" that reports its own PID, then stays up as a GUI viewer does.
PID_VIEWER = """\
import os, sys, time
with open(sys.argv[1], "w", encoding="utf-8") as handle:
    handle.write(str(os.getpid()))
time.sleep(60)
"""


@pytest.fixture(autouse=True)
def journal_in_tmp(tmp_path, monkeypatch):
    # Each test's command output goes to its own folder.
    monkeypatch.setattr(
        "core.code_executor.CommandOutputJournal",
        lambda: CommandOutputJournal(log_root=tmp_path / "journal"),
    )


@pytest.fixture
def viewer(tmp_path: Path) -> dict[str, str]:
    script = tmp_path / "viewer script.py"
    script.write_text(VIEWER, encoding="utf-8")
    wrapper = tmp_path / "env wrapper.py"
    wrapper.write_text(WRAPPER, encoding="utf-8")
    pid_viewer = tmp_path / "pid viewer.py"
    pid_viewer.write_text(PID_VIEWER, encoding="utf-8")
    image_dir = tmp_path / "scan dir"
    image_dir.mkdir()
    return {
        "python": sys.executable,
        "script": str(script),
        "wrapper": str(wrapper),
        "out": str(tmp_path / "argv.json"),
        "image": str(image_dir / "T1 w.nii.gz"),
        "pid_script": str(pid_viewer),
        "pid_out": str(tmp_path / "viewer.pid"),
    }


def _start(executor: CodeExecutor, template: str, values: dict, mode: str):
    _text, commands = executor.render_command_plan(template, values)
    return executor.start_commands(commands, shell=mode == "shell")


def _received(values: dict, timeout: float = 20) -> list[str]:
    out = Path(values["out"])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if out.exists():
            try:
                return json.loads(out.read_text(encoding="utf-8"))
            except ValueError:
                pass  # still being written
        time.sleep(0.05)
    raise AssertionError("the viewer never ran")


def _reported_pid(values: dict, timeout: float = 20) -> int:
    """The PID the viewer wrote down, once the whole number is on disk."""
    out = Path(values["pid_out"])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if out.exists():
            try:
                return int(out.read_text(encoding="utf-8").strip())
            except ValueError:
                pass  # still being written
        time.sleep(0.05)
    raise AssertionError("the viewer never ran")


@pytest.mark.parametrize("mode", MODES)
def test_paths_with_spaces_reach_the_viewer_unchanged(viewer, mode) -> None:
    executor = CodeExecutor()
    try:
        _start(
            executor,
            '"{python}" "{script}" "{out}" ok "{image}" --view axial',
            viewer,
            mode,
        )
        assert _received(viewer) == [viewer["image"], "--view", "axial"]
    finally:
        executor.close_current_processes()


@pytest.mark.parametrize("mode", MODES)
def test_a_command_over_several_lines_runs_whole(viewer, mode) -> None:
    # In a batch file a line that goes on ends with ^.
    goes_on = "^" if mode == "shell" and os.name == "nt" else "\\"
    executor = CodeExecutor()
    try:
        _start(
            executor,
            f'"{{python}}" "{{script}}" "{{out}}" ok {goes_on}\n  "{{image}}" {goes_on}\n  --view axial',
            viewer,
            mode,
        )
        assert _received(viewer) == [viewer["image"], "--view", "axial"]
    finally:
        executor.close_current_processes()


def test_every_line_of_a_shell_command_runs(viewer) -> None:
    executor = CodeExecutor()
    try:
        _start(
            executor,
            'cd "{folder}"\n"{python}" -c "print(1)"\n"{python}" "{script}" "{out}" ok "{image}"',
            {**viewer, "folder": str(Path(viewer["image"]).parent)},
            "shell",
        )
        assert _received(viewer) == [viewer["image"]]
    finally:
        executor.close_current_processes()


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("value", ["100%", "头动 大", "it's (1) & more", "folder" + os.sep])
def test_a_list_value_reaches_the_viewer_unchanged(viewer, mode, value) -> None:
    executor = CodeExecutor()
    template = '"{python}" "{script}" "{out}" ok "{value}" --view axial'
    try:
        # Expanded for the mode it is started in, as a module's command is.
        _text, commands = executor.render_command_plan(
            template, {**viewer, "value": value}, data={"value"}, shell=mode == "shell"
        )
        executor.start_commands(commands, shell=mode == "shell")
        assert _received(viewer) == [value, "--view", "axial"]
    finally:
        executor.close_current_processes()


# The ways a path is written in Python; with backslashes only on Windows.
WINDOWS_PATH = pytest.mark.skipif(os.name != "nt", reason="a path with backslashes")


@pytest.mark.parametrize("path", [
    '"{folder}/{name}"',
    'r"{folder}/{name}"',
    pytest.param('r"{folder}\\{name}"', marks=WINDOWS_PATH),
    pytest.param('"{folder}\\\\{name}"', marks=WINDOWS_PATH),
])
def test_a_script_opens_the_file_its_path_names(viewer, path) -> None:
    image = Path(viewer["image"]).with_name("001.nii")
    image.write_bytes(b"image")
    values = {**viewer, "folder": str(image.parent), "name": image.name}
    template = (
        'SCRIPT "{python}"\n'
        "import json, os\n"
        f"image = {path}\n"
        'with open("{out}", "w", encoding="utf-8") as handle:\n'
        "    json.dump([os.path.isfile(image)], handle)\n"
    )
    executor = CodeExecutor()
    try:
        _start(executor, template, values, "direct")
        assert _received(values) == [True]
    finally:
        executor.close_current_processes()


@pytest.mark.parametrize("mode", MODES)
def test_a_program_started_through_a_launcher_gets_its_arguments(viewer, mode) -> None:
    """As with ``conda run -n ENV viewer ...``: the launcher's own arguments
    come first, the viewer's arguments pass through unchanged."""

    executor = CodeExecutor()
    try:
        _start(
            executor,
            '"{python}" "{wrapper}" "{script}" "{out}" ok "{image}"',
            viewer,
            mode,
        )
        assert _received(viewer) == [viewer["image"]]
    finally:
        executor.close_current_processes()


@pytest.mark.parametrize("mode", MODES)
def test_a_running_viewer_stays_open_until_easyqc_closes_it(viewer, mode) -> None:
    executor = CodeExecutor()
    processes = _start(
        executor,
        '"{python}" "{script}" "{out}" stay "{image}"',
        viewer,
        mode,
    )
    try:
        _received(viewer)
        assert [process.poll() for process in processes] == [None]
        assert executor.current_processes == processes
    finally:
        executor.close_current_processes()
    assert processes[0].poll() is not None
    assert executor.current_processes == []


@pytest.mark.parametrize("mode", MODES)
def test_a_viewer_that_fails_at_once_is_reported_with_its_error(
    viewer,
    mode,
    monkeypatch,
) -> None:
    # Room for a slow interpreter start on a busy CI machine.
    monkeypatch.setattr("core.code_executor._VIEWER_STARTUP_TIMEOUT", 10.0)
    executor = CodeExecutor()
    try:
        with pytest.raises(CodeExecutorError) as raised:
            _start(
                executor,
                '"{python}" "{script}" "{out}" fail "{image}"',
                viewer,
                mode,
            )
        message = str(raised.value)
        assert "exit=3" in message
        assert "viewer could not open" in message
        assert executor.current_processes == []
    finally:
        executor.close_current_processes()


@pytest.mark.parametrize("mode", MODES)
def test_a_program_that_does_not_exist_is_reported(viewer, tmp_path, mode, monkeypatch) -> None:
    monkeypatch.setattr("core.code_executor._VIEWER_STARTUP_TIMEOUT", 10.0)
    executor = CodeExecutor()
    values = {**viewer, "missing": str(tmp_path / "no such viewer" / "viewer")}
    try:
        with pytest.raises(CodeExecutorError):
            _start(executor, '"{missing}" "{image}"', values, mode)
        assert executor.current_processes == []
    finally:
        executor.close_current_processes()


@pytest.mark.skipif(os.name == "nt", reason="POSIX Shell background jobs")
def test_a_viewer_put_in_the_background_by_the_shell_is_closed_too(viewer) -> None:
    """``viewer file &``: the Shell exits at once, the viewer keeps running."""

    executor = CodeExecutor()
    _start(
        executor,
        '"{python}" "{script}" "{out}" stay "{image}" &',
        viewer,
        "shell",
    )
    _received(viewer)
    assert len(executor.running_commands()) == 1
    executor.close_current_processes()
    assert executor.current_processes == []


def _windows_process_is_alive(pid: int) -> bool:
    """Windows only: does a process with this PID still run?

    ``OpenProcess`` + ``WaitForSingleObject`` through ctypes. ``os.kill(pid, 0)``
    is not used: its meaning on Windows is not relied on.
    """

    synchronize = 0x00100000
    wait_timeout = 0x00000102
    error_invalid_parameter = 87
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel32.OpenProcess(synchronize, False, pid)
    if not handle:
        # Read as "no process has this PID any more": ERROR_INVALID_PARAMETER.
        # Not confirmed on a real Windows yet; any other error fails the
        # check instead of passing silently.
        error = ctypes.get_last_error()
        assert error == error_invalid_parameter, f"OpenProcess({pid}) failed: {error}"
        return False
    try:
        return kernel32.WaitForSingleObject(handle, 0) == wait_timeout
    finally:
        kernel32.CloseHandle(handle)


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="ends the whole process tree with taskkill, Windows only",
)
def test_a_viewer_started_by_the_shell_is_ended_with_its_launcher_on_windows(
    viewer,
) -> None:
    """``cmd.exe /c python viewer.py``: the viewer is a grandchild of EasyQC.
    Stopping the command must end it too, not only the Shell launcher."""

    executor = CodeExecutor()
    processes = _start(
        executor,
        '"{python}" "{pid_script}" "{pid_out}"',
        viewer,
        "shell",
    )
    try:
        viewer_pid = _reported_pid(viewer)
    finally:
        executor.close_current_processes()
    assert processes[0].poll() is not None
    assert executor.current_processes == []
    assert not _windows_process_is_alive(viewer_pid)
