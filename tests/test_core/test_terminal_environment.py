"""External commands get the variables of the user's terminal, file and code."""

from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

import pytest

from core import terminal_environment as module
from core.code_executor import CodeExecutor, CodeExecutorError, external_command_environment
from core.command_output import CommandOutputJournal
from core.list_generator import shell_environment
from core.terminal_environment import (
    FAILED,
    OFF,
    READY,
    STAGE_CODE,
    STAGE_FILE,
    CustomChanges,
    EnvironmentOptions,
    Reading,
    TerminalEnvironment,
    TerminalEnvironmentState,
    apply_custom_changes,
    merge_variables,
    parse_variables,
    parse_windows_variables,
    read_environment,
    shell_arguments,
    terminal_environment,
    user_shell,
    windows_saved_variables,
)

posix_only = pytest.mark.skipif(os.name == "nt", reason="runs a POSIX shell")
windows_only = pytest.mark.skipif(os.name != "nt", reason="runs cmd.exe")
BASH = shutil.which("bash") or "/bin/bash"
AUTOMATIC = EnvironmentOptions()


def _home(tmp_path: Path, **files: str) -> dict[str, str]:
    """A home folder; ``bashrc="..."`` writes ``~/.bashrc``."""

    home = tmp_path / "home"
    home.mkdir()
    for name, text in files.items():
        (home / f".{name}").write_text(text, encoding="utf-8")
    return {"HOME": str(home), "PATH": "/usr/bin:/bin", "SHELL": BASH}


def _program(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _use(monkeypatch, variables, *, keep_own_values=False, custom=None) -> None:
    monkeypatch.setattr(
        terminal_environment, "_state",
        TerminalEnvironmentState(
            shell=BASH, keep_own_values=keep_own_values,
            result=Reading(status=READY, variables=variables, custom=custom),
        ),
    )


def _applied(environ, options, *, system="Linux", keep_own_values=False, **limits):
    """What an external command gets, and the reading behind it."""

    result = read_environment(environ, options, system=system, **limits)
    merged = merge_variables(environ, result.variables, keep_own_values=keep_own_values)
    if result.custom is not None:
        merged = apply_custom_changes(merged, result.custom)
    return merged, result


# --- The automatic step -----------------------------------------------------


@posix_only
def test_bashrc_is_read_as_a_terminal_reads_it(tmp_path):
    environ = _home(tmp_path, bashrc=(
        # Ubuntu's ~/.bashrc stops here for a shell that is not interactive.
        "case $- in *i*) ;; *) return;; esac\n"
        "echo a greeting; echo FAKE=printed\n"
        "export FREESURFER_HOME='/opt/fs 7'\n"
        "export PATH=\"$FREESURFER_HOME/bin:$PATH\"\n"
        "export NOTE=$'two\\nlines'\n"
        "NOT_EXPORTED=1\nalias freeview=/somewhere\nsleep 30 &\n"
    ))
    started = time.monotonic()
    merged, result = _applied(environ, AUTOMATIC, system="Linux")
    # The background program does not hold the read up.
    assert time.monotonic() - started < 12
    assert result.status == READY and merged["FREESURFER_HOME"] == "/opt/fs 7"
    # The system-wide bashrc may add folders of its own in between.
    assert merged["PATH"].startswith("/opt/fs 7/bin:")
    assert merged["PATH"].split(":").count("/opt/fs 7/bin") == 1
    assert merged["NOTE"] == "two\nlines"
    assert not {"FAKE", "NOT_EXPORTED", "SHLVL", "_", module._FOLDER_VARIABLE} & set(result.variables)


@posix_only
@pytest.mark.parametrize(("system", "decides"), [("Linux", "window"), ("Darwin", "login")])
def test_login_and_window_settings_are_both_read(tmp_path, system, decides):
    """只写在 ~/.profile 里的设置也要读到；两处都写了时，以该系统终端的习惯为准。"""
    environ = _home(
        tmp_path,
        profile="export ONLY_LOGIN=1 BOTH=login\n",
        bashrc="export ONLY_WINDOW=1 BOTH=window\n",
    )
    variables = read_environment(environ, AUTOMATIC, system=system).variables
    assert variables["ONLY_LOGIN"] == variables["ONLY_WINDOW"] == "1"
    assert variables["BOTH"] == decides


@posix_only
def test_one_broken_way_does_not_lose_the_other(tmp_path):
    environ = _home(tmp_path, profile="exit 3\n", bashrc="export A=1\n")
    result = read_environment(environ, AUTOMATIC, system="Linux")
    assert (result.status, result.reason, result.variables["A"]) == (READY, "", "1")
    (tmp_path / "home" / ".profile").write_text("export B=2\n", encoding="utf-8")
    (tmp_path / "home" / ".bashrc").write_text("exit 3\n", encoding="utf-8")
    result = read_environment(
        environ, EnvironmentOptions(code="export C=$B$B"), system="Linux",
    )
    assert (result.status, result.variables["B"], result.custom.after["C"]) == (READY, "2", "22")


@posix_only
@pytest.mark.parametrize(
    ("startup", "limit", "reason"),
    [("sleep 60\n", 0.5, module.REASON_TIMEOUT), ("exit 0\n", 10, module.REASON_NO_RESULT)],
)
def test_startup_files_that_hang_or_exit_are_reported(tmp_path, startup, limit, reason):
    environ = _home(tmp_path, bashrc=startup, profile=startup)
    result = read_environment(environ, AUTOMATIC, system="Linux", start_timeout=limit)
    assert (result.status, result.reason, dict(result.variables)) == (FAILED, reason, {})


@pytest.mark.parametrize("name", ["tcsh", "zsh", "fish"])
def test_other_shells_and_code_in_the_usual_syntax(tmp_path, name):
    shell = shutil.which(name)
    if shell is None:
        pytest.skip(f"{name} is not installed")
    home = tmp_path / "home"
    (home / ".config" / "fish").mkdir(parents=True)
    (home / ".tcshrc").write_text("setenv FSLDIR /opt/fsl\n", encoding="utf-8")
    (home / ".login").write_text("setenv LOGIN_ONLY 1\n", encoding="utf-8")
    (home / ".zshrc").write_text("export FSLDIR=/opt/fsl\n", encoding="utf-8")
    (home / ".zprofile").write_text("export LOGIN_ONLY=1\n", encoding="utf-8")
    (home / ".config" / "fish" / "config.fish").write_text(
        "set -gx FSLDIR /opt/fsl\nstatus is-login; and set -gx LOGIN_ONLY 1\n", encoding="utf-8")
    merged, result = _applied(
        {"HOME": str(home), "PATH": "/usr/bin:/bin", "SHELL": shell},
        EnvironmentOptions(code='export PATH="$FSLDIR/bin:$PATH"'), system="Linux",
    )
    assert result.status == READY and merged["FSLDIR"] == "/opt/fsl"
    assert merged["LOGIN_ONLY"] == "1"
    assert merged["PATH"].startswith("/opt/fsl/bin:")


def test_how_the_shell_is_started():
    assert shell_arguments("/bin/bash", login=False, command="x") == ["/bin/bash", "-i", "-c", "x"]
    assert shell_arguments("/bin/zsh", login=True, command="x") == ["/bin/zsh", "-i", "-l", "-c", "x"]
    assert shell_arguments("/bin/tcsh", login=True, command="x") == ["-tcsh", "-c", "x"]


@posix_only
def test_an_unusable_shell_setting_falls_back():
    assert user_shell({"SHELL": BASH}) == BASH
    assert user_shell({"SHELL": "/no/such/shell"}) not in (None, "/no/such/shell")


def test_env_without_nul_separators_is_read_too():
    assert parse_variables(b"A=1\nB=x=y\nBASH_FUNC_f%%=() { :\n}\n") == {"A": "1", "B": "x=y"}


def test_from_an_icon_the_terminal_wins_but_not_over_the_display():
    environ = {"PATH": "/usr/bin", "DISPLAY": ":3", "FSLDIR": "/old", "HOME": "/h", "PWD": "/w"}
    variables = {"PATH": "/opt/bin:/usr/bin", "DISPLAY": ":0", "FSLDIR": "/new", "NEW": "1", "PWD": "/x"}
    assert merge_variables(environ, variables, keep_own_values=False, separator=":") == {
        "PATH": "/opt/bin:/usr/bin", "DISPLAY": ":3", "FSLDIR": "/new", "HOME": "/h", "PWD": "/w", "NEW": "1",
    }


def test_from_a_terminal_only_missing_variables_are_added():
    """``module load fsl/new`` 之后从这个终端启动：以终端里的版本为准。"""
    environ = {"PATH": "/new/bin:/usr/bin", "FSLDIR": "/new"}
    variables = {"PATH": "/old/bin:/usr/bin", "FSLDIR": "/old", "FREESURFER_HOME": "/fs"}
    assert merge_variables(environ, variables, keep_own_values=True, separator=":") == {
        "PATH": "/new/bin:/usr/bin:/old/bin", "FSLDIR": "/new", "FREESURFER_HOME": "/fs",
    }


# --- The environment file and the code --------------------------------------


@posix_only
def test_file_then_code_after_the_startup_files(tmp_path):
    """后面的覆盖前面的；~/.bashrc 里定义的函数（如 module）在代码里能用。"""
    environ = _home(tmp_path, bashrc=(
        "export A=bashrc B=bashrc C=bashrc GONE=1\n"
        "module() { export LOADED=$2; }\n"
    ))
    file = tmp_path / "my env.sh"
    file.write_text("export B=file C=file\n", encoding="utf-8")
    merged, result = _applied(environ, EnvironmentOptions(
        file=str(file), code="export C=code\r\nmodule load fsl\nunset GONE",
    ))
    assert result.custom_reason == ""
    assert [merged[name] for name in ("A", "B", "C", "LOADED")] == ["bashrc", "file", "code", "fsl"]
    assert "GONE" not in merged
    assert result.custom.changed() == {"B", "C", "LOADED", "GONE"}


@posix_only
def test_file_and_code_without_the_automatic_step(tmp_path):
    environ = _home(tmp_path, bashrc="export A=bashrc\n", profile="export A=profile\n")
    merged, result = _applied(environ, EnvironmentOptions(automatic=False, code="export B=1"))
    assert result.status == OFF and "A" not in merged and merged["B"] == "1"


@posix_only
def test_file_and_code_win_over_the_terminal_easyqc_was_started_in(tmp_path):
    environ = {**_home(tmp_path, bashrc="export V=bashrc\n"), "V": "terminal", "PATH": "/term/bin:/usr/bin:/bin"}
    merged, _result = _applied(environ, AUTOMATIC, keep_own_values=True)
    assert merged["V"] == "terminal"
    merged, _result = _applied(environ, EnvironmentOptions(
        code='export V=code PATH="/mine/bin:$PATH:/last/bin"',
    ), keep_own_values=True)
    assert merged["V"] == "code"
    folders = merged["PATH"].split(":")
    assert folders.index("/mine/bin") < folders.index("/term/bin") < folders.index("/last/bin")


@pytest.mark.parametrize(("after", "expected"), [
    ("/x:/a:/b", "/x:/own:/a"),       # PATH=/x:$PATH
    ("/a:/b:/x", "/own:/a:/x"),       # PATH=$PATH:/x
    ("/x", "/x"),                     # PATH=/x
])
def test_folders_are_added_to_the_path_the_command_really_has(after, expected):
    changes = CustomChanges({"PATH": "/a:/b"}, {"PATH": after})
    assert apply_custom_changes({"PATH": "/own:/a"}, changes, separator=":") == {"PATH": expected}


@posix_only
@pytest.mark.parametrize(("file", "code", "reason", "stage", "said"), [
    ("", "export A=1\nmodul load fsl", module.REASON_ERROR, STAGE_CODE, "modul"),
    ("", "export A=1\nexit 0", module.REASON_NO_RESULT, STAGE_CODE, ""),
    ("", "export A=1\nsleep 60", module.REASON_TIMEOUT, STAGE_CODE, ""),
    ("echo loading\nsleep 60\n", "export A=1", module.REASON_TIMEOUT, STAGE_FILE, "loading"),
    (None, "export A=1", module.REASON_NO_FILE, STAGE_FILE, ""),
])
def test_what_went_wrong_is_reported(tmp_path, file, code, reason, stage, said):
    path = tmp_path / "env.sh"
    if file:
        path.write_text(file, encoding="utf-8")
    result = read_environment(
        _home(tmp_path, bashrc="export RC=1\n"),
        EnvironmentOptions(file="" if file == "" else str(path), code=code),
        system="Linux", custom_timeout=1.0,
    )
    assert (result.custom_reason, result.custom_stage) == (reason, stage)
    assert said in result.custom_output and "easyqc-environment-" not in result.custom_output
    # The automatic step is not lost with it.
    assert result.custom is None and result.status == READY and result.variables["RC"] == "1"


@posix_only
@pytest.mark.parametrize("last", ["[ -d /no/such/folder ] && export B=1", "false"])
def test_a_script_that_ends_with_a_false_condition_is_no_error(tmp_path, last):
    """安装脚本常打印欢迎信息，最后一行又常是不成立的判断。"""
    result = read_environment(
        _home(tmp_path), EnvironmentOptions(code=f"echo Welcome\nexport A=1\n{last}"), system="Linux",
    )
    assert result.custom_reason == "" and result.custom.after["A"] == "1"
    assert result.custom_output == "Welcome"


# --- Windows ----------------------------------------------------------------


def test_windows_variables_saved_after_easyqc_started_are_added():
    environ = {"PATH": r"C:\Windows;C:\conda", "SYSTEMROOT": r"C:\Windows", "OLD": "kept"}
    saved = windows_saved_variables(environ, [
        [("Path", r"%SystemRoot%;D:\tools"), ("OLD", "changed")],
        [("Path", r"%FSLDIR%\bin"), ("FSLDIR", r"D:\fsl"), ("X", "%NOT_SET%")],
    ])
    assert saved["PATH"] == r"C:\Windows;D:\tools;D:\fsl\bin"
    assert saved["X"] == "%NOT_SET%"
    merged = merge_variables(environ, saved, keep_own_values=True, separator=";")
    assert merged["PATH"] == r"C:\Windows;C:\conda;D:\tools;D:\fsl\bin"
    assert merged["OLD"] == "kept" and merged["FSLDIR"] == r"D:\fsl"


def test_output_of_the_windows_set_command():
    text = "=C:=C:\\x\r\nPath=C:\\a;D:\\数据\r\nProgramFiles(x86)=C:\\P=1\r\nPROMPT=$P$G\r\n"
    assert parse_windows_variables(text.encode("utf-16-le")) == {
        "PATH": "C:\\a;D:\\数据", "PROGRAMFILES(X86)": "C:\\P=1",
    }


@windows_only
def test_windows_file_and_code(tmp_path):
    file = tmp_path / "my env.bat"
    file.write_text('@echo off\nset "A=file"\nset "B=file"\n', encoding="ascii")
    merged, result = _applied(
        dict(os.environ),
        EnvironmentOptions(file=str(file), code='set "B=数据"\nset "PATH=D:\\viewer;%PATH%"'),
        system="Windows", keep_own_values=True,
    )
    assert (result.status, result.custom_reason) == (READY, "")
    assert (merged["A"], merged["B"]) == ("file", "数据")
    assert merged["PATH"].startswith("D:\\viewer;")


@windows_only
@pytest.mark.parametrize(("code", "reason"), [
    ("no-such-program-for-easyqc", module.REASON_ERROR),
    ("exit", module.REASON_NO_RESULT),
])
def test_windows_errors_are_reported(code, reason):
    result = read_environment(dict(os.environ), EnvironmentOptions(code=code), system="Windows")
    assert (result.custom_reason, result.custom_stage) == (reason, STAGE_CODE)


# --- Reading in the background ----------------------------------------------


def _wait_for(reader: TerminalEnvironment) -> TerminalEnvironmentState:
    assert reader.wait(10)
    return reader.state


def _reader(read) -> TerminalEnvironment:
    return TerminalEnvironment(reader=read, system="Linux")


def test_reading_runs_in_the_background_and_never_changes_easyqc_itself():
    release = threading.Event()

    def slow(environ, options, *, system):
        assert release.wait(10)
        return Reading(status=READY, variables={"FSLDIR": "/opt/fsl"})

    before = dict(os.environ)
    reader = _reader(slow)
    assert reader.state.result.status == OFF and reader.wait(0)
    reader.start({"SHELL": BASH})
    assert reader.state.reading and not reader.wait(0)
    assert reader.apply({"A": "1"}) == {"A": "1"}
    release.set()
    assert _wait_for(reader).result.status == READY
    assert reader.apply({"A": "1"}) == {"A": "1", "FSLDIR": "/opt/fsl"}
    assert dict(os.environ) == before
    reader.start({}, EnvironmentOptions(automatic=False))
    assert reader.apply({"A": "1"}) == {"A": "1"}


def test_a_read_that_was_switched_off_does_not_come_back():
    release, done = threading.Event(), threading.Event()

    def slow(environ, options, *, system):
        release.wait(10)
        done.set()
        return Reading(status=READY, variables={"FSLDIR": "/opt/fsl"})

    reader = _reader(slow)
    reader.start({"SHELL": BASH})
    reader.turn_off()
    release.set()
    assert done.wait(10)
    time.sleep(0.1)
    assert reader.state.result.status == OFF and not reader.state.reading


def test_the_last_file_and_code_that_worked_stay_in_use():
    def read(environ, options, *, system):
        if options.code == "bad":
            return Reading(custom_reason=module.REASON_ERROR, custom_stage=STAGE_CODE)
        if options.code == "crash":
            raise OSError("no space")
        return Reading(custom=CustomChanges({}, {"A": options.code}) if options.custom else None)

    reader = _reader(read)
    reader.start({}, EnvironmentOptions(automatic=False, code="good"))
    assert _wait_for(reader).result.custom_reason == ""
    for code in ("bad", "crash"):
        reader.start({}, EnvironmentOptions(automatic=False, code=code))
        assert _wait_for(reader).result.custom_reason
        assert reader.apply({}) == {"A": "good"}
    reader.start({}, EnvironmentOptions())
    _wait_for(reader)
    assert reader.apply({}) == {}


@posix_only
@pytest.mark.parametrize("shell", [False, True])
def test_a_viewer_that_needs_the_terminals_path_and_home_starts(tmp_path, monkeypatch, shell):
    """FreeSurfer 6.0 的 freeview 是脚本，再按名字调用 freeview.bin：两者都要在 PATH 里。"""
    monkeypatch.setattr(
        "core.code_executor.CommandOutputJournal",
        lambda: CommandOutputJournal(log_root=tmp_path / "journal"),
    )
    fs, out = tmp_path / "fs", tmp_path / "seen"
    _program(fs / "bin" / "freeview", '#!/bin/sh\nexec freeview.bin "$@"\n')
    _program(fs / "bin" / "freeview.bin", '#!/bin/sh\necho "$FREESURFER_HOME" > "$1"\n')
    environ = _home(tmp_path, bashrc=f"export FREESURFER_HOME={fs}\nexport PATH=$FREESURFER_HOME/bin:$PATH\n")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.delenv("FREESURFER_HOME", raising=False)

    def start():
        executor = CodeExecutor()
        try:
            (process,) = executor.start_commands({"1": f"freeview {out}"}, shell=shell)
            return process.wait(timeout=10)
        finally:
            executor.close()

    with pytest.raises(CodeExecutorError):
        start()
    _use(monkeypatch, read_environment(environ, AUTOMATIC, system="Linux").variables)
    assert start() == 0
    assert out.read_text(encoding="utf-8").strip() == str(fs)


def test_a_command_waits_for_a_read_that_is_still_running(monkeypatch):
    waited = []
    monkeypatch.setattr(terminal_environment, "wait", lambda timeout: waited.append(timeout))
    external_command_environment()
    assert waited == [module.COMMAND_WAIT]


def test_a_project_constant_goes_before_the_terminals_variable(monkeypatch):
    monkeypatch.delenv("FSLDIR", raising=False)
    _use(monkeypatch, {"FSLDIR": "/terminal", "FREESURFER_HOME": "/fs"})
    environment, skipped = shell_environment({"FSLDIR": "/constant"})
    assert environment["FSLDIR"] == "/constant" and skipped == ()
    assert environment["FREESURFER_HOME"] == "/fs"
