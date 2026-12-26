"""The environment variables of the user's terminal, for external commands.

A program inherits the environment of whatever started it. EasyQC opened from
a desktop icon therefore misses what the user's shell startup files set
(``PATH``, ``FREESURFER_HOME``, ``FSLDIR``, ``module load``), and a viewer that
works in a terminal is not found. This module collects those variables in the
background, in three steps, each going over the one before:

1. **Automatic.** The user's shell is started the two ways a session starts
   it, one after the other, and asked for its variables: as a login shell
   (``~/.profile``, ``~/.bash_profile``, ``~/.zprofile``) and as a terminal
   window (``~/.bashrc``, ``~/.zshrc``). Which files that means is left to the
   shell. The way terminals of the system do it comes last and so decides:
   the window on Linux, the login shell on macOS. On Windows, where icons and
   terminals share their variables, the system's and the user's are read
   again from the registry.
2. **An environment file** the user names (``.sh``; ``.bat``/``.cmd``).
3. **Code** the user typed (``export ...``, ``source ...``, ``module load``).

The file and the code run in the shell of step 1, after its startup files, so
functions such as ``module`` are there.

Only the environment given to external commands uses the result
(``core.code_executor.external_command_environment``); EasyQC's own
``os.environ`` is never changed, so a ``LD_LIBRARY_PATH`` or ``PYTHONPATH``
meant for other software cannot break EasyQC itself.

Which value wins:

- What the file and the code set always applies.
- Automatic, EasyQC opened without a terminal (icon, menu): the shell's value.
- Automatic, EasyQC started in a terminal, and on Windows: the value EasyQC
  already has, since the user may have loaded another version there; only
  missing variables are added, and missing ``PATH`` folders at the end.
- Variables of the session, and an existing ``DISPLAY``, are not replaced by
  the automatic step: viewers must open on the screen EasyQC is on.

Aliases, functions and variables that are not exported do not reach other
programs and are not read.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from contextlib import suppress
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from utils.logger import log_info, log_warning

OFF = "off"
READING = "reading"
READY = "ready"
FAILED = "failed"

# Why the automatic step gave nothing, or the file or code was not applied.
REASON_TIMEOUT = "timeout"
REASON_NO_SHELL = "no_shell"
REASON_NO_RESULT = "no_result"
REASON_NO_FILE = "no_file"
REASON_ERROR = "error"

STAGE_FILE = "file"
STAGE_CODE = "code"

# Seconds one shell gets for its startup files, and the file and code together.
READ_TIMEOUT = 10.0
CUSTOM_TIMEOUT = 30.0
# Seconds one command waits for a read that is still running.
COMMAND_WAIT = 5.0
# Characters kept of what the file and the code printed.
OUTPUT_LIMIT = 4000

_WINDOWS = "Windows"
_FOLDER_VARIABLE = "EASYQC_ENVIRONMENT_FOLDER"
_FILE_VARIABLE = "EASYQC_ENVIRONMENT_FILE"
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_SESSION_VARIABLES = frozenset(
    {"PWD", "OLDPWD", "SHLVL", "_", "TERM", "COLUMNS", "LINES", "ERRORLEVEL", "PROMPT",
     _FOLDER_VARIABLE, _FILE_VARIABLE}
)
_DISPLAY_VARIABLES = frozenset({"DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY"})
# Shells the file and the code can run in; for others (tcsh, fish) bash is
# started with the variables they gave.
_SH_LIKE = frozenset({"bash", "zsh", "ksh", "mksh", "dash", "sh"})

# The variables are written to files, not to standard output: startup files
# may print, and a program they leave in the background would keep a pipe
# open. A script of /bin/sh, so that every shell calls it the same way; ``env``
# without ``-0`` is for systems whose ``env`` does not know the option.
_WRITE_SCRIPT = f"""\
umask 077
f="${_FOLDER_VARIABLE}/$1"
/usr/bin/env -0 > "$f.part" 2>/dev/null || /usr/bin/env > "$f.part"
/bin/mv "$f.part" "$f"
"""
_WRITE = f'/bin/sh "${_FOLDER_VARIABLE}/write.sh"'


def _stage_command(stage: str, source: str) -> str:
    return (
        f'. "{source}" > "${_FOLDER_VARIABLE}/{stage}.out" 2> "${_FOLDER_VARIABLE}/{stage}.err"; '
        f'printf %s "$?" > "${_FOLDER_VARIABLE}/{stage}.status"; '
    )


# cmd.exe: ``/u`` makes ``set`` write UTF-16, whatever the code page; the code
# is written in UTF-8, the user's own file is read in the system's code page.
_WINDOWS_SCRIPT = f"""\
@echo off
cd /d "%USERPROFILE%"
"%ComSpec%" /d /u /c set > "%{_FOLDER_VARIABLE}%\\start"
if not defined {_FILE_VARIABLE} goto code
call "%{_FILE_VARIABLE}%" > "%{_FOLDER_VARIABLE}%\\file.out" 2> "%{_FOLDER_VARIABLE}%\\file.err"
> "%{_FOLDER_VARIABLE}%\\file.status" echo %errorlevel%
:code
if not exist "%{_FOLDER_VARIABLE}%\\code.bat" goto end
"%SystemRoot%\\System32\\chcp.com" 65001 > nul
call "%{_FOLDER_VARIABLE}%\\code.bat" > "%{_FOLDER_VARIABLE}%\\code.out" 2> "%{_FOLDER_VARIABLE}%\\code.err"
> "%{_FOLDER_VARIABLE}%\\code.status" echo %errorlevel%
:end
"%ComSpec%" /d /u /c set > "%{_FOLDER_VARIABLE}%\\end"
"""


class TerminalEnvironmentError(RuntimeError):
    """A step gave no variables; ``reason`` is one of the REASON_ codes."""

    def __init__(self, reason: str, *, stage: str = "", output: str = "") -> None:
        super().__init__(reason)
        self.reason = reason
        self.stage = stage
        self.output = output


@dataclass(frozen=True)
class EnvironmentOptions:
    """What the user chose: automatic reading, a file, and code."""

    automatic: bool = True
    file: str = ""
    code: str = ""

    @property
    def custom(self) -> bool:
        return bool(self.file.strip() or self.code.strip())

    @property
    def active(self) -> bool:
        return self.automatic or self.custom


@dataclass(frozen=True)
class CustomChanges:
    """The variables before and after the user's file and code ran."""

    before: Mapping[str, str] = field(default_factory=dict)
    after: Mapping[str, str] = field(default_factory=dict)

    def changed(self) -> set[str]:
        return {
            name for name in {*self.before, *self.after}
            if self.before.get(name) != self.after.get(name)
        } - _SESSION_VARIABLES


@dataclass(frozen=True)
class Reading:
    """The outcome of one read: the automatic step, then the file and code."""

    status: str = OFF
    reason: str = ""
    variables: Mapping[str, str] = field(default_factory=dict)
    custom: CustomChanges | None = None
    custom_reason: str = ""
    custom_stage: str = ""
    custom_output: str = ""


@dataclass(frozen=True)
class TerminalEnvironmentState:
    """One moment of the reader. ``reading`` is about the outcome to come."""

    reading: bool = False
    shell: str = ""
    keep_own_values: bool = False
    options: EnvironmentOptions = EnvironmentOptions(automatic=False)
    result: Reading = Reading()
    # Counts finished reads, so that the interface can tell a new outcome.
    finished: int = 0


# --- Merging ----------------------------------------------------------------


def _unique_folders(value: str, separator: str) -> str:
    return separator.join(dict.fromkeys(value.split(separator)))


def merge_variables(
    environ: Mapping[str, str],
    variables: Mapping[str, str],
    *,
    keep_own_values: bool,
    separator: str = os.pathsep,
) -> dict[str, str]:
    """``environ`` with the automatic step's ``variables``."""

    merged = dict(environ)
    for name, value in variables.items():
        if name in _SESSION_VARIABLES or (name in _DISPLAY_VARIABLES and name in merged):
            continue
        if not keep_own_values or name not in merged:
            # The startup files ran twice, so lists may name a folder twice.
            merged[name] = _unique_folders(value, separator) if name.endswith("PATH") else value
        elif name == "PATH":
            merged[name] = _unique_folders(merged[name] + separator + value, separator)
    return merged


def apply_custom_changes(
    environ: Mapping[str, str],
    changes: CustomChanges,
    *,
    separator: str = os.pathsep,
) -> dict[str, str]:
    """``environ`` with what the user's file and code changed.

    ``PATH=/new:$PATH`` puts ``/new`` before the folders of ``environ``, which
    need not be the ones the code saw; the same for other ``...PATH`` lists.
    """

    merged = dict(environ)
    for name in changes.changed():
        value = changes.after.get(name)
        if value is None:
            merged.pop(name, None)
            continue
        old, current = changes.before.get(name), merged.get(name)
        if name.endswith("PATH") and old and current:
            if value.endswith(separator + old):
                value = value[: -len(old)] + current
            elif value.startswith(old + separator):
                value = current + value[len(old):]
            value = _unique_folders(value, separator)
        merged[name] = value
    return merged


# --- Reading: macOS and Linux -----------------------------------------------


def user_shell(environ: Mapping[str, str]) -> str | None:
    """The user's shell: ``$SHELL``, else the account's, else bash."""

    candidates = [environ.get("SHELL", "")]
    try:
        import pwd

        candidates.append(pwd.getpwuid(os.getuid()).pw_shell)
    except (ImportError, KeyError):
        pass
    candidates.append("/bin/bash")
    return _first_program(candidates)


def _first_program(candidates) -> str | None:
    for candidate in candidates:
        if candidate and os.path.isabs(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def shell_arguments(shell: str, *, login: bool, command: str) -> list[str]:
    """Run ``command`` in ``shell`` started as a login shell or a window."""

    if Path(shell).name in {"csh", "tcsh"}:
        # Reads ~/.cshrc / ~/.tcshrc by itself; a leading "-" makes it a login
        # shell, since its -l does not go with -c.
        name = Path(shell).name
        return ["-" + name if login else name, "-c", command]
    return [shell, "-i", *(["-l"] if login else []), "-c", command]


def parse_variables(data: bytes) -> dict[str, str]:
    """``env`` output, NUL- or newline-separated; odd names are left out."""

    entries = data.split(b"\0") if b"\0" in data else data.split(b"\n")
    variables: dict[str, str] = {}
    for entry in entries:
        name, separator, value = os.fsdecode(entry).partition("=")
        if separator and _NAME.match(name) and name not in _SESSION_VARIABLES:
            variables[name] = value
    return variables


_FOLDER_PREFIX = "easyqc-environment-"


class _Folder:
    """A private folder one shell writes its results to."""

    def __init__(self) -> None:
        # EasyQC closed during a read leaves its folder, which holds the
        # variables of the shell. A read never takes as long as an hour.
        for old in Path(tempfile.gettempdir()).glob(f"{_FOLDER_PREFIX}*"):
            with suppress(OSError):
                if time.time() - old.stat().st_mtime > 3600:
                    shutil.rmtree(old, ignore_errors=True)
        self.path = Path(tempfile.mkdtemp(prefix=_FOLDER_PREFIX))

    def __enter__(self) -> "_Folder":
        return self

    def __exit__(self, *_exc) -> None:
        shutil.rmtree(self.path, ignore_errors=True)

    def text(self, name: str, encoding: str = "utf-8") -> str:
        try:
            return (self.path / name).read_bytes().decode(encoding, errors="replace")
        except OSError:
            return ""

    def output(self, encodings: Mapping[str, str] | None = None) -> str:
        """What the file and the code printed, without this folder's path."""

        parts = [
            self.text(f"{stage}.{stream}", (encodings or {}).get(stage, "utf-8")).strip()
            for stage in (STAGE_FILE, STAGE_CODE)
            for stream in ("out", "err")
        ]
        text = "\n".join(part for part in parts if part).replace("\r\n", "\n")
        return text.replace(f"{self.path}{os.sep}", "")[-OUTPUT_LIMIT:]


def _end(process: subprocess.Popen) -> None:
    """End a shell that took too long, with the programs it started."""

    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    process.kill()
    process.wait()


def _run(
    arguments: list[str],
    environ: Mapping[str, str],
    folder: _Folder,
    *,
    executable: str | None = None,
    start_timeout: float,
    custom_timeout: float,
) -> bool:
    """Run one shell; False when it had to be ended.

    The startup files get ``start_timeout`` seconds, until ``start`` is
    written; the user's file and code get ``custom_timeout`` more.
    """

    options: dict = (
        {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        if os.name == "nt"
        # Its own session: no terminal to stop on, and one group to end.
        else {"start_new_session": True}
    )
    home = os.path.expanduser("~")
    try:
        process = subprocess.Popen(
            arguments,
            executable=executable,
            env={**environ, _FOLDER_VARIABLE: str(folder.path)},
            cwd=folder.path if os.name == "nt" else (home if os.path.isdir(home) else None),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **options,
        )
    except OSError as exc:
        raise TerminalEnvironmentError(REASON_NO_SHELL) from exc
    deadline = time.monotonic() + start_timeout
    started = False
    while True:
        try:
            process.wait(timeout=0.02 if not started else 0.05)
            return True
        except subprocess.TimeoutExpired:
            pass
        if not started and (folder.path / "start").exists():
            started = True
            deadline = time.monotonic() + custom_timeout
        if time.monotonic() > deadline:
            _end(process)
            return False


def _custom_result(
    folder: _Folder,
    before: dict[str, str],
    after: dict[str, str] | None,
    options: EnvironmentOptions,
    *,
    in_time: bool,
    output: str,
) -> Reading:
    """The part of a :class:`Reading` about the user's file and code."""

    stages = [
        stage for stage, text in ((STAGE_FILE, options.file), (STAGE_CODE, options.code))
        if text.strip()
    ]
    for stage in stages:
        status = folder.text(f"{stage}.status").strip()
        if not status:  # never came back: too slow, or it ended the shell
            return Reading(
                custom_reason=REASON_NO_RESULT if in_time else REASON_TIMEOUT,
                custom_stage=stage, custom_output=output,
            )
        # A last line such as "[ -d x ] && export A=1" also ends with a
        # status; it is an error only when a message came with it.
        if status != "0" and folder.text(f"{stage}.err").strip():
            return Reading(custom_reason=REASON_ERROR, custom_stage=stage, custom_output=output)
    if after is None:
        return Reading(
            custom_reason=REASON_NO_RESULT if in_time else REASON_TIMEOUT,
            custom_stage=stages[-1], custom_output=output,
        )
    return Reading(custom=CustomChanges(before, after), custom_output=output)


def _run_posix_shell(
    shell: str,
    environ: Mapping[str, str],
    options: EnvironmentOptions,
    *,
    login: bool,
    startup: bool = True,
    start_timeout: float,
    custom_timeout: float,
) -> tuple[dict[str, str], Reading]:
    """One shell: its variables, and what the file and code of ``options`` did."""

    with _Folder() as folder:
        (folder.path / "write.sh").write_text(_WRITE_SCRIPT, encoding="utf-8")
        command = f"{_WRITE} start"
        environ = dict(environ)
        if options.custom:
            command += "; "
            if options.file.strip():
                environ[_FILE_VARIABLE] = os.path.expanduser(options.file.strip())
                command += _stage_command(STAGE_FILE, f"${_FILE_VARIABLE}")
            if options.code.strip():
                (folder.path / "code.sh").write_text(
                    options.code.replace("\r\n", "\n") + "\n", encoding="utf-8"
                )
                command += _stage_command(STAGE_CODE, f"${_FOLDER_VARIABLE}/code.sh")
            command += f"{_WRITE} end"
        arguments = (
            shell_arguments(shell, login=login, command=command) if startup
            else [shell, "-c", command]
        )
        in_time = _run(
            arguments, environ, folder, executable=shell,
            start_timeout=start_timeout, custom_timeout=custom_timeout,
        )
        try:
            before = parse_variables((folder.path / "start").read_bytes())
        except OSError as exc:
            raise TerminalEnvironmentError(
                REASON_NO_RESULT if in_time else REASON_TIMEOUT
            ) from exc
        if not options.custom:
            return before, Reading()
        end = folder.path / "end"
        after = parse_variables(end.read_bytes()) if end.exists() else None
        return before, _custom_result(
            folder, before, after, options, in_time=in_time, output=folder.output(),
        )


def _read_posix(
    environ: Mapping[str, str],
    options: EnvironmentOptions,
    system: str,
    start_timeout: float,
    custom_timeout: float,
) -> Reading:
    timeouts = {"start_timeout": start_timeout, "custom_timeout": custom_timeout}
    only_automatic = EnvironmentOptions()
    shell = user_shell(environ)
    status, reason = OFF, ""
    variables: dict[str, str] = {}
    current = dict(environ)
    if options.automatic:
        reason = REASON_NO_SHELL
        if shell is not None:
            decides_by_login = system == "Darwin"
            sh_like = Path(shell).name in _SH_LIKE
            # The other way first, then the way this system's terminals use,
            # starting from what the first gave, as in a real session.
            for login in (not decides_by_login, decides_by_login):
                last = login == decides_by_login
                run_here = last and sh_like and options.custom
                try:
                    variables, custom = _run_posix_shell(
                        shell, current, options if run_here else only_automatic,
                        login=login, **timeouts,
                    )
                except TerminalEnvironmentError as exc:
                    reason = exc.reason
                    continue
                status, current = READY, {**current, **variables}
                if run_here:
                    return replace(custom, status=READY, variables=variables)
        if status != READY:
            status = FAILED
        else:
            reason = ""
    outcome = Reading(status=status, reason=reason, variables=variables)
    if not options.custom:
        return outcome
    # No startup files wanted, a shell with another syntax, or one that failed.
    plain = _first_program([
        shell if shell and Path(shell).name in {"bash", "zsh"} else "",
        shutil.which("bash", path=current.get("PATH")) or "", "/bin/bash", "/bin/sh",
    ])
    try:
        if plain is None:
            raise TerminalEnvironmentError(REASON_NO_SHELL)
        _before, custom = _run_posix_shell(
            plain, current, options, login=False, startup=False, **timeouts,
        )
    except TerminalEnvironmentError as exc:
        return replace(outcome, custom_reason=exc.reason)
    return replace(custom, status=status, reason=reason, variables=variables)


# --- Reading: Windows -------------------------------------------------------


def parse_windows_variables(data: bytes) -> dict[str, str]:
    """UTF-16 output of ``set``; names in capitals, as ``os.environ`` has them."""

    variables: dict[str, str] = {}
    for line in data.decode("utf-16-le", errors="replace").lstrip("\ufeff").splitlines():
        name, separator, value = line.partition("=")
        if separator and name and name.upper() not in _SESSION_VARIABLES:
            variables[name.upper()] = value
    return variables


def _registry_values() -> list[list[tuple[str, str]]]:  # pragma: no cover - Windows
    """The system's variables, then the user's, as stored."""

    import winreg

    keys = (
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, "Environment"),
    )
    scopes = []
    for root, path in keys:
        values = []
        try:
            with winreg.OpenKey(root, path) as key:
                for index in range(winreg.QueryInfoKey(key)[1]):
                    name, value, kind = winreg.EnumValue(key, index)
                    if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        values.append((name, str(value)))
        except OSError:
            pass
        scopes.append(values)
    return scopes


def windows_saved_variables(
    environ: Mapping[str, str],
    scopes: list[list[tuple[str, str]]],
) -> dict[str, str]:
    """The registry's variables as a new session would get them.

    The user's value goes before the system's, except ``PATH``, where the
    user's folders follow. ``%NAME%`` is filled in from the other variables.
    """

    stored: dict[str, str] = {}
    for scope in scopes:
        for name, value in scope:
            key = name.upper()
            if key == "PATH" and stored.get(key):
                value = stored[key].rstrip(";") + ";" + value
            stored[key] = value
    known = {**{name.upper(): value for name, value in environ.items()}}

    def fill(value: str, depth: int = 0) -> str:
        def one(match: re.Match) -> str:
            key = match.group(1).upper()
            if key in stored and depth < 5 and key != "PATH":
                return fill(stored[key], depth + 1)
            return known.get(key, match.group(0))

        return re.sub(r"%([^%]+)%", one, value)

    return {name: fill(value) for name, value in stored.items()}


def _read_windows(
    environ: Mapping[str, str],
    options: EnvironmentOptions,
    custom_timeout: float,
) -> Reading:
    environ = {name.upper(): value for name, value in environ.items()}
    outcome = Reading()
    current = environ
    if options.automatic:
        saved = windows_saved_variables(environ, _registry_values())
        outcome = Reading(status=READY, variables=saved)
        current = merge_variables(environ, saved, keep_own_values=True, separator=";")
    if not options.custom:
        return outcome
    with _Folder() as folder:
        (folder.path / "run.bat").write_bytes(_WINDOWS_SCRIPT.replace("\n", "\r\n").encode("ascii"))
        if options.file.strip():
            current = {**current, _FILE_VARIABLE: os.path.expanduser(options.file.strip())}
        if options.code.strip():
            code = "@echo off\n" + options.code.replace("\r\n", "\n") + "\n"
            (folder.path / "code.bat").write_bytes(code.replace("\n", "\r\n").encode("utf-8"))
        command = current.get("COMSPEC") or "cmd.exe"
        try:
            in_time = _run(
                [command, "/d", "/c", ".\\run.bat"], current, folder,
                start_timeout=custom_timeout, custom_timeout=custom_timeout,
            )
            before = parse_windows_variables((folder.path / "start").read_bytes())
        except TerminalEnvironmentError as exc:
            return replace(outcome, custom_reason=exc.reason)
        except OSError:
            return replace(outcome, custom_reason=REASON_NO_RESULT)
        end = folder.path / "end"
        after = parse_windows_variables(end.read_bytes()) if end.exists() and in_time else None
        custom = _custom_result(
            folder, before, after, options, in_time=in_time,
            output=folder.output({STAGE_FILE: "oem"} if os.name == "nt" else None),
        )
    return replace(custom, status=outcome.status, variables=outcome.variables)


def read_environment(
    environ: Mapping[str, str],
    options: EnvironmentOptions,
    *,
    system: str,
    start_timeout: float = READ_TIMEOUT,
    custom_timeout: float = CUSTOM_TIMEOUT,
) -> Reading:
    """All steps ``options`` asks for, starting from ``environ``."""

    file = options.file.strip()
    missing = bool(file) and not os.path.isfile(os.path.expanduser(file))
    if missing:
        # Without the file the code may rest on nothing: neither is run.
        options = EnvironmentOptions(automatic=options.automatic)
    result = (
        _read_windows(environ, options, custom_timeout)
        if system == _WINDOWS
        else _read_posix(environ, options, system, start_timeout, custom_timeout)
    )
    if missing:
        return replace(result, custom_reason=REASON_NO_FILE, custom_stage=STAGE_FILE)
    return result


def has_controlling_terminal() -> bool:
    """Whether this process was started in a terminal (also with ``&``)."""

    try:
        descriptor = os.open("/dev/tty", os.O_RDWR | getattr(os, "O_NOCTTY", 0))
    except OSError:
        return False
    os.close(descriptor)
    return True


# --- The reader -------------------------------------------------------------


class TerminalEnvironment:
    """Reads the variables in the background and applies them."""

    def __init__(
        self,
        *,
        reader: Callable[..., Reading] = read_environment,
        system: str | None = None,
    ) -> None:
        self._reader = reader
        self.system = system or platform.system()
        self._lock = threading.Lock()
        self._finished = threading.Event()
        self._started_at = 0.0
        self._finished.set()
        self._generation = 0
        self._state = TerminalEnvironmentState()

    @property
    def state(self) -> TerminalEnvironmentState:
        with self._lock:
            return self._state

    def turn_off(self) -> None:
        """Forget what was read; a read still running is ignored."""

        with self._lock:
            self._generation += 1
            self._state = TerminalEnvironmentState(finished=self._state.finished + 1)
            self._finished.set()

    def start(
        self, environ: Mapping[str, str], options: EnvironmentOptions = EnvironmentOptions(),
    ) -> None:
        """Read (again) in a background thread, starting from ``environ``.

        The last outcome stays in use until the new one arrives, and what the
        file and the code last set stays when they now fail.
        """

        if not options.active:
            self.turn_off()
            return
        environ = dict(environ)
        windows = self.system == _WINDOWS
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._state = replace(
                self._state,
                reading=True,
                shell="" if windows else user_shell(environ) or "",
                keep_own_values=windows or has_controlling_terminal(),
                options=options,
            )
            self._finished.clear()
            self._started_at = time.monotonic()
        threading.Thread(
            target=self._read,
            args=(generation, environ, options),
            name="easyqc-terminal-environment",
            daemon=True,
        ).start()

    def _read(
        self, generation: int, environ: dict[str, str], options: EnvironmentOptions,
    ) -> None:
        try:
            result = self._reader(environ, options, system=self.system)
        except Exception as exc:  # a background thread: every failure is reported
            log_warning(f"Reading the terminal environment failed: {type(exc).__name__}")
            result = Reading(
                status=FAILED if options.automatic else OFF,
                reason=REASON_NO_RESULT,
                custom_reason=REASON_NO_RESULT if options.custom else "",
            )
        with self._lock:
            if generation != self._generation:
                return
            if result.custom_reason and self._state.result.custom is not None:
                result = replace(result, custom=self._state.result.custom)
            self._state = replace(
                self._state, reading=False, result=result,
                finished=self._state.finished + 1,
            )
            shell = self._state.shell
            self._finished.set()
        # Names, values and output may be private: only counts are logged.
        if result.status == READY:
            log_info(f"Terminal environment read: {shell or self.system}, {len(result.variables)} variables")
        elif result.status == FAILED:
            log_warning(f"Terminal environment not read: {shell} ({result.reason})")
        if result.custom_reason:
            log_warning(f"Environment {result.custom_stage} not applied: {result.custom_reason}")

    def wait(self, timeout: float) -> bool:
        """Wait until a read has run for ``timeout``; whether none runs any more.

        Counted from its start, so that a read which hangs holds up the first
        command only, not each one after it.
        """

        left = self._started_at + timeout - time.monotonic()
        return self._finished.wait(max(0.0, left))

    def apply(self, environ: Mapping[str, str]) -> dict[str, str]:
        """``environ`` as an external command gets it."""

        state = self.state
        separator = ";" if self.system == _WINDOWS else os.pathsep
        result = state.result
        merged = dict(environ)
        if result.variables:
            merged = merge_variables(
                merged, result.variables,
                keep_own_values=state.keep_own_values, separator=separator,
            )
        if result.custom is not None:
            merged = apply_custom_changes(merged, result.custom, separator=separator)
        return merged


# One per process. Off until a GUI launcher (gui_qt.application) starts it, so
# the command line, the build tools and the tests never run the user's shell.
terminal_environment = TerminalEnvironment()


__all__ = [
    "COMMAND_WAIT",
    "CUSTOM_TIMEOUT",
    "CustomChanges",
    "EnvironmentOptions",
    "FAILED",
    "OFF",
    "READY",
    "READ_TIMEOUT",
    "REASON_ERROR",
    "REASON_NO_FILE",
    "REASON_NO_RESULT",
    "REASON_NO_SHELL",
    "REASON_TIMEOUT",
    "Reading",
    "STAGE_CODE",
    "STAGE_FILE",
    "TerminalEnvironment",
    "TerminalEnvironmentError",
    "TerminalEnvironmentState",
    "apply_custom_changes",
    "has_controlling_terminal",
    "merge_variables",
    "parse_variables",
    "parse_windows_variables",
    "read_environment",
    "shell_arguments",
    "terminal_environment",
    "user_shell",
    "windows_saved_variables",
]
