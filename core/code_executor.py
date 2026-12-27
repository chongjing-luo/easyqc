from __future__ import annotations

import os
import platform
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Collection, Mapping, Sequence

from core.batch_file import CREATION_FLAGS, write_batch_file
from core.command_output import (
    CommandOutputBatch,
    CommandOutputEvent,
    CommandOutputJournal,
    ViewerExecutionContext,
)
from core.command_values import (
    PLACEHOLDER,
    ScriptValueError,
    fill_direct,
    fill_script,
    fill_shell,
    script_names,
)
from core.mac_viewers import FreeviewGuard, list_running_members
from core.script_command import (
    PYTHON,
    SCRIPT_FILE,
    SUFFIXES,
    ScriptCommand,
    parse_script,
    script_arguments,
)
from core.terminal_environment import COMMAND_WAIT, terminal_environment
from utils.logger import log_error
from utils.record_text import english_text


class CodeExecutorError(Exception):
    """Base exception for controlled command execution errors."""


class CommandTimeoutError(CodeExecutorError):
    """Raised when a command exceeds the configured timeout."""


class ProcessTreeStopError(CodeExecutorError):
    """Base for failures to end a Windows command's process tree."""


class TaskkillUnavailableError(ProcessTreeStopError):
    """``taskkill`` could not be located or started, or did not finish."""


class TaskkillRefusedError(ProcessTreeStopError):
    """``taskkill`` ran and returned a non-zero status."""


_VIEWER_STARTUP_TIMEOUT = 0.35
# Seconds viewers get to end by themselves before they are killed.
VIEWER_EXIT_TIMEOUT = 3.0
# Seconds a killed viewer may take to be gone.
_KILL_TIMEOUT = 1.0


# A command started without waiting is left to ``confirm_pending_startup``
# for this long after its window, so the regular output poll does not
# finalize it first and its failure is still reported as a start failure.
_DEFERRED_CHECK_GRACE = 2.0


def viewer_startup_window() -> float:
    """Seconds a started command must survive to count as started."""

    return float(_VIEWER_STARTUP_TIMEOUT)
_GROUP_POLL_INTERVAL = 0.05
# Seconds between liveness checks of one backgrounded viewer group, so the
# output panel's 200 ms poll does not rescan /proc on every tick.
_GROUP_RECHECK_INTERVAL = 1.0
_GROUP_NEARBY_PIDS = 32
# Shell convention for "command could not be executed / not found".
_SPAWN_FAILURE_RETURNCODE = 127

def _process_groups() -> bool:
    """Whether this host can signal process groups.

    A facility of the host, whatever system the project is for: a project
    that says Linux, opened on Windows, has none. Asked each time, so that a
    test can stand in for the host.
    """

    return hasattr(os, "killpg") and hasattr(os, "getpgid")


def group_has_live_members(pgid: int) -> bool:
    """POSIX: whether any process that is not a zombie is in group ``pgid``.

    Viewers start in their own session, so the group id is the launcher's
    pid and outlives a Shell launcher that put the viewer in the background.
    Zombies are ignored: an orphan that nothing has reaped yet (for example
    in a container whose init does not reap) is not a running viewer.
    """

    if not _process_groups():
        return False
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS also says so of the user's own processes when all that is
        # left is exiting; a crashed viewer can stay like that for long.
        if sys.platform != "darwin":
            return True
        try:
            return bool(list_running_members({pgid}))
        except (OSError, subprocess.SubprocessError):
            return True
    proc = Path("/proc")
    if not proc.is_dir():
        # macOS: launchd reaps orphans promptly, so the signal probe is exact.
        return True
    # Fast path: a launcher's children usually get the next few pids.  The
    # pgrp field is still checked, so a reused pid cannot give a false match.
    nearby = range(pgid + 1, pgid + 1 + _GROUP_NEARBY_PIDS)
    if any(_proc_entry_is_live_member(proc / str(pid), pgid) for pid in nearby):
        return True
    return any(
        entry.name.isdigit() and _proc_entry_is_live_member(entry, pgid)
        for entry in proc.iterdir()
    )


def _proc_entry_is_live_member(entry: Path, pgid: int) -> bool:
    try:
        stat = (entry / "stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    # "pid (comm) state ppid pgrp ..." — comm may contain spaces/parens.
    fields = stat[stat.rfind(")") + 2 :].split()
    return len(fields) >= 3 and fields[2] == str(pgid) and fields[0] != "Z"


@dataclass(frozen=True)
class CommandPreview:
    """How one rendered command would be started, worked out without side effects.

    ``mode`` is ``"direct"`` (``arguments`` go to the program as argv),
    ``"shell"`` (``shell_text`` is handed to the system Shell) or
    ``"script"`` (``arguments`` plus one temporary script file holding
    ``script_text``; the Shell setting does not apply). ``error`` explains
    why the command could not be started at all.
    """

    mode: str
    arguments: tuple[str, ...] = ()
    shell_text: str = ""
    script_text: str = ""
    error: str | None = None


@dataclass(frozen=True)
class RunningCommand:
    """One viewer command EasyQC still tracks (for the manual cleanup list)."""

    execution_id: str
    pid: int
    label: str
    context: ViewerExecutionContext | None
    started_at: datetime
    # True when a Shell launcher has exited and only the viewer it put in
    # the background keeps the command running.
    launcher_exited: bool
_VIEWER_ERROR_LIMIT = 2000
_VIEWER_ERROR_READ_BYTES = 8192
_FROZEN_QT_ENVIRONMENT_KEYS = (
    "QT_PLUGIN_PATH",
    "QML2_IMPORT_PATH",
)
_GENERIC_OUTPUT_CONTEXT = ViewerExecutionContext(
    module_name="EasyQC",
    rater="",
    easyqcid="",
    command_index=0,
)
_MULTICMD_KEYWORD = "MULTICMD"
_MULTICMD_SEPARATOR = ";|"
# The keyword only counts as a whole word, with no non-blank character
# touching either side: "MULTICMD=1 viewer" and "xMULTICMD a" are plain
# commands, not cut at "=1 viewer" and " a".
_MULTICMD_LEADING_KEYWORD = re.compile(re.escape(_MULTICMD_KEYWORD) + r"(?!\S)")
_MULTICMD_INLINE_KEYWORD = re.compile(
    r"(?<!\S)" + re.escape(_MULTICMD_KEYWORD) + r"(?!\S)"
)

# The pre-Qt MRIcroGL mktemp pipeline is converted to a direct temp-file
# launch at execution time, so it is exempt from separator validation.
_LEGACY_MRICROGL_PATTERN = re.compile(
    r"""^TMP=\$\(mktemp\s+[^)]+\);\s*"""
    r"""TMP="\$TMP\.py";\s*"""
    r"""printf\s+'(?P<script>.*?)'\s*>\s*"\$TMP";\s*"""
    r"""(?P<viewer>.+?)\s+"\$TMP";\s*"""
    r"""rm\s+-f\s+"\$TMP"\s*$""",
    re.DOTALL,
)

# Characters that only a Shell interprets as separators; in direct execution
# they would silently corrupt argv (e.g. "x.nii;" becomes a filename).
_DIRECT_MODE_SEPARATOR_CHARS = (";", "&", "|")


def _script_problem(script: ScriptCommand) -> str:
    """What is missing to run a script, or nothing."""

    if not script.program:
        return "没有填写用来运行脚本的程序"
    return "" if script.body.strip() else "脚本是空的"


def is_multicmd(command: str) -> bool:
    """Whether ``command`` stands for several commands (the MULTICMD form)."""

    return split_multicmd_template(command) is not None


def split_multicmd_template(template: str) -> tuple[str, str] | None:
    """Return (prefix, command_text) for a MULTICMD template, else None.

    Detection runs on the raw template so only the keyword the configurator
    wrote can create a multi-command plan; substituted values can never
    introduce one. ``prefix`` is empty for the leading-keyword form.
    """

    stripped = template.strip()
    if _MULTICMD_LEADING_KEYWORD.match(stripped):
        return "", stripped[len(_MULTICMD_KEYWORD):]
    found = _MULTICMD_INLINE_KEYWORD.search(stripped)
    if found is None:
        return None
    return stripped[:found.start()], stripped[found.end():]


def split_multicmd_segments(command_text: str) -> list[str]:
    """Return the raw non-empty ``;|`` segments, before variable substitution."""

    return [
        segment.strip()
        for segment in _split_outside_quotes(command_text, _MULTICMD_SEPARATOR)
        if segment.strip()
    ]


def _split_outside_quotes(text: str, delimiter: str) -> list[str]:
    """Split on one delimiter, keeping quoted regions (single/double) intact."""

    parts: list[str] = []
    buffer: list[str] = []
    quote = ""
    index = 0
    length = len(text)
    while index < length:
        character = text[index]
        if quote:
            buffer.append(character)
            if character == quote:
                quote = ""
            index += 1
            continue
        if character in "\"'":
            quote = character
            buffer.append(character)
            index += 1
            continue
        if text.startswith(delimiter, index):
            parts.append("".join(buffer))
            buffer = []
            index += len(delimiter)
            continue
        buffer.append(character)
        index += 1
    parts.append("".join(buffer))
    return parts


def _unquoted_shell_separators(command: str) -> list[str]:
    """Return shell separators that appear outside quotes in one command.

    Quoted occurrences stay literal on purpose ("a;b.nii" is a legal name);
    only unquoted ; & | or a bare newline can mean the user expected
    multiple statements where direct execution would silently corrupt argv.
    """

    found = [
        character
        for character in _DIRECT_MODE_SEPARATOR_CHARS
        if len(_split_outside_quotes(command, character)) > 1
    ]
    if "\n" in command:
        found.append("换行")
    return found


def _separator_runtime_warning_line(command: str) -> str | None:
    """One runtime warning line for direct-mode Shell separators, if any."""

    text = command.strip()
    if not text or _LEGACY_MRICROGL_PATTERN.match(text):
        return None
    script = parse_script(text)
    if script is not None:
        text = script.program
    found = _unquoted_shell_separators(text)
    if not found:
        return None
    shown = "、".join(f"「{item}」" for item in found)
    return (
        f"EasyQC 警告：直接执行按字面参数传递 Shell 分隔符 {shown}；"
        "该命令不会被拆分成多条执行（保存时的警告已确认过此写法）"
    )


def default_command_mode(system: str | None = None) -> str:
    """How a new command group runs: "shell", but "direct" on Windows.

    EasyQC cannot tell there whether a viewer that a Shell started has ended.
    """

    return "direct" if (system or platform.system()) == "Windows" else "shell"


_EXPLORER = re.compile(r"""\s*(?:"[^"]*\bexplorer(?:\.exe)?"|(?:\S*[\\/])?explorer(?:\.exe)?)(?=\s)""", re.I)


def _is_explorer(program: str) -> bool:
    return re.split(r"[\\/]", program)[-1].lower() in {"explorer", "explorer.exe"}


def _explorer_argument(argument: str) -> str:
    """An argument for the Windows Explorer, which opens no path with ``/``.

    A ``/`` in front starts an option (``/select,D:/data``); an address of a
    web page stays as it is.
    """

    if "://" in argument:
        return argument
    return argument[:1] + argument[1:].replace("/", "\\")


def _with_explorer_paths(text: str) -> str:
    """The lines of a batch file with paths Explorer can open.

    List columns hold ``sub-001/anat`` on every system, as projects move
    between them; the Explorer is the program that does not take it.
    """

    return "\n".join(_explorer_command(line) for line in text.splitlines())


def _explorer_command(command: str) -> str:
    match = _EXPLORER.match(command)
    if match is None or _unquoted_shell_separators(command):
        return command
    arguments = re.sub(
        r'"[^"]*"|[^\s"]+',
        lambda part: (
            '"' + _explorer_argument(part[0][1:-1]) + '"'
            if part[0].startswith('"') else _explorer_argument(part[0])
        ),
        command[match.end():],
    )
    return match[0] + arguments


def join_continued_lines(command: str) -> str:
    """One command written over several lines, each but the last ending in ``\\``."""

    return command.replace("\\\r\n", " ").replace("\\\n", " ")


def direct_mode_shell_syntax_warning(code: str, interper: str) -> str | None:
    """Return the save-time warning for direct-execution Shell syntax, if any.

    Detects the same conditions validate_module_command_template rejects:
    the MULTICMD prefix form (its copied prefix is joined with a ";" that
    only a Shell understands) and unquoted ; & | separators or bare
    newlines, which would never split statements and would pass through as
    literal argv. Quoted characters, Shell modules, SCRIPT bodies and the
    converted legacy MRIcroGL pipeline never warn.
    """

    if interper == "shell":
        return None
    text = code or ""
    stripped = text.strip()
    if not stripped or _LEGACY_MRICROGL_PATTERN.match(stripped):
        return None
    script = parse_script(text)
    if script is not None:
        segments = [script.program]
    else:
        text = join_continued_lines(text)
        parts = split_multicmd_template(text)
        if parts is None:
            segments = [text]
        else:
            prefix, command_text = parts
            if prefix.strip():
                return (
                    "MULTICMD 前缀写法需要 Shell 解释器：请将模块切换为 shell "
                    "模式，或移除 MULTICMD 之前的命令"
                )
            segments = [
                segment.strip()
                for segment in _split_outside_quotes(
                    command_text, _MULTICMD_SEPARATOR
                )
                if segment.strip()
            ]
    found: list[str] = []
    for segment in segments:
        found.extend(_unquoted_shell_separators(segment))
    if not found:
        return None
    shown = "、".join(f"「{item}」" for item in dict.fromkeys(found))
    return (
        f"直接执行不支持 Shell 分隔符 {shown}：多命令请改用 MULTICMD 与 "
        f"{_MULTICMD_SEPARATOR} 分隔，或改用 Shell 或批处理执行"
        "（该字符放入引号内可作普通字符）"
    )


def validate_module_command_template(
    code: str,
    interper: str,
    *,
    allow_shell_separators: bool = False,
) -> None:
    """Reject direct-execution Shell syntax unless the user acknowledged it.

    Raises the warning text when direct-mode Shell syntax is present and
    ``allow_shell_separators`` is False (the Core/API default so program
    callers still fail loud); the GUI save path shows the same text as a
    confirmation dialog and re-saves with the flag once the user accepts.
    """

    message = direct_mode_shell_syntax_warning(code, interper)
    if message is not None and not allow_shell_separators:
        raise CodeExecutorError(message)


def build_external_process_environment(
    environ: Mapping[str, str] | None = None,
    *,
    system: str | None = None,
    frozen: bool | None = None,
) -> dict[str, str]:
    """Return a child-only environment suitable for an external viewer.

    PyInstaller must alter the frozen application's loader and Qt paths so
    EasyQC can find its bundled libraries.  External programs must not inherit
    those private paths: Freeview and similar viewers ship their own Qt/VTK
    runtime and can exit immediately after loading an incompatible EasyQC
    library or plugin.

    Input is one environment mapping; output is an independent string mapping.
    The function has no side effects and never mutates ``os.environ``.  A
    platform that needs process-global launcher state rather than environment
    repair must use a separate platform adapter instead of expanding this
    function's contract.
    """

    inherited = os.environ if environ is None else environ
    result = dict(inherited)
    target_system = system or platform.system()
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    if not is_frozen:
        return result

    for key in _FROZEN_QT_ENVIRONMENT_KEYS:
        result.pop(key, None)

    if target_system == "Linux":
        original_library_path = result.pop("LD_LIBRARY_PATH_ORIG", None)
        if original_library_path:
            result["LD_LIBRARY_PATH"] = original_library_path
        else:
            result.pop("LD_LIBRARY_PATH", None)

    return result


def external_command_environment(*, system: str | None = None) -> dict[str, str]:
    """The environment a viewer or Shell command is started with.

    EasyQC's own, repaired by :func:`build_external_process_environment`, plus
    the variables of the user's terminal when they have been read
    (:mod:`core.terminal_environment`). A read still running is waited for
    briefly, so a command started right after EasyQC opens finds its program.
    """

    terminal_environment.wait(COMMAND_WAIT)
    return terminal_environment.apply(build_external_process_environment(system=system))


# Seconds ``taskkill`` gets to end one process tree.
_TASKKILL_TIMEOUT = 10.0
# Characters of ``taskkill`` output kept in an error message.
_TASKKILL_OUTPUT_LIMIT = 300


def _tool_output_summary(output: bytes | None) -> str:
    """Return a tool's output as one printable line, for an error message."""

    text = (output or b"").decode("utf-8", errors="replace")
    printable = "".join(
        character if character.isprintable() else " " for character in text
    )
    return " ".join(printable.split())[:_TASKKILL_OUTPUT_LIMIT]


class TaskkillTreeStopper:
    """Windows: end a command's whole process tree with ``taskkill``.

    ``taskkill /T`` is documented to end the given process and any child
    processes it started, so a viewer started by the Shell launcher
    (``cmd.exe /c ...``) is meant to go with the launcher. Not verified on a
    real Windows: that the grandchildren really end, and what each non-zero
    exit status means.

    A non-zero status is reported as a refusal
    (:class:`TaskkillRefusedError`), never as "``taskkill`` is unavailable"
    (:class:`TaskkillUnavailableError`). General knowledge, unchecked here:
    without ``/F`` ``taskkill`` can only close a process that has a window
    and answers that a console process such as the Shell launcher can only
    be ended forcefully. The caller must still try the forced request.
    """

    def stop_tree(self, pid: int, *, force: bool) -> None:
        """End the tree of ``pid``, forced with ``/F``.

        Raises :class:`TaskkillUnavailableError` when ``taskkill`` cannot be
        located or run, :class:`TaskkillRefusedError` when it ran and did
        not report success.
        """

        system_root = os.environ.get("SystemRoot")
        if not system_root:
            # Not looked up on the PATH: only the system's own tool will do.
            raise TaskkillUnavailableError(
                "SystemRoot is not set, so taskkill.exe cannot be located "
                f"(PID {pid})"
            )
        command = [
            str(PureWindowsPath(system_root) / "System32" / "taskkill.exe"),
            "/PID",
            str(pid),
            "/T",
        ]
        if force:
            command.append("/F")
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                timeout=_TASKKILL_TIMEOUT,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise TaskkillUnavailableError(
                f"taskkill could not run for PID {pid}: {exc}"
            ) from exc
        if completed.returncode != 0:
            raise TaskkillRefusedError(
                f"taskkill ended with status {completed.returncode} for "
                f"PID {pid}: "
                f"{_tool_output_summary(completed.stdout + completed.stderr)}"
            )


class CodeExecutor:
    def __init__(
        self,
        shell_enabled: bool = False,
        timeout: float = 300,
        system: str | None = None,
        command_output_journal: CommandOutputJournal | None = None,
        *,
        tree_stopper: TaskkillTreeStopper | None = None,
        freeview_guard: FreeviewGuard | None = None,
    ) -> None:
        if not isinstance(shell_enabled, bool):
            raise TypeError("shell_enabled must be a Boolean")
        self.shell_enabled = shell_enabled
        self.timeout = timeout
        self.system = system or platform.system()
        # On Windows a command is ended with its whole tree of processes
        # (``taskkill``), as its process group is elsewhere. Elsewhere None.
        if tree_stopper is None and self.system == "Windows":
            tree_stopper = TaskkillTreeStopper()
        self._tree_stopper = tree_stopper
        # Freeview crashes on a Mac when the pointer is on a second screen
        # while it opens. Elsewhere None.
        if freeview_guard is None and sys.platform == "darwin":
            freeview_guard = FreeviewGuard()
        self._freeview_guard = freeview_guard
        self.current_processes: list[subprocess.Popen] = []
        # Started without waiting (``defer_startup_check``): each batch with
        # the time its startup window ends and the owner it was started for;
        # ``confirm_pending_startup`` checks.
        self._pending_startup: list[
            tuple[tuple[tuple[subprocess.Popen, str], ...], float, object | None]
        ] = []
        self._closed = False
        self._command_output_journal = command_output_journal
        self._pending_temp_files: list[Path] = []
        self._process_temp_files: dict[int, list[Path]] = {}
        self._process_execution_ids: dict[int, str] = {}
        self._process_shell_modes: dict[int, bool] = {}
        self._finalized_process_ids: set[int] = set()
        self._process_stderr_paths: dict[int, Path] = {}
        self._process_labels: dict[int, str] = {}
        self._process_contexts: dict[int, ViewerExecutionContext | None] = {}
        self._process_started_at: dict[int, datetime] = {}
        self._group_checked_at: dict[int, float] = {}

    def _output_journal(self) -> CommandOutputJournal:
        """Return the one command-output journal owned by this executor."""

        if self._command_output_journal is None:
            self._command_output_journal = CommandOutputJournal()
        return self._command_output_journal

    def _require_open(self) -> None:
        if self._closed:
            raise CodeExecutorError("CodeExecutor is closed")

    def set_shell_enabled(self, enabled: bool) -> None:
        """Select direct or Shell execution for future commands."""

        if not isinstance(enabled, bool):
            raise TypeError("shell_enabled must be a Boolean")
        self.shell_enabled = enabled

    # Expand known EasyQC variables in one pass. Unknown names in all three
    # supported forms remain literal, allowing the selected command interpreter
    # to handle Shell-local/environment variables without a separate escape.
    _PLACEHOLDER = PLACEHOLDER

    def parse_template(self, template: str, variables: Mapping[str, Any]) -> str:
        """Replace known names once, preserving unknown tokens exactly.

        This is template expansion, not Shell evaluation: only the user's
        selected execution mode determines whether the remaining text expands.
        Values inserted here are never scanned for more EasyQC placeholders.
        """
        var_lookup = dict(variables)

        def _substitute(match: re.Match) -> str:
            name = (
                match.group("dollar_brace")
                or match.group("brace")
                or match.group("bare")
            )
            if name in var_lookup:
                return str(var_lookup[name])
            return match.group(0)

        return self._PLACEHOLDER.sub(_substitute, template)

    def render_command_plan(
        self,
        template: str,
        variables: Mapping[str, Any],
        *,
        data: Collection[str] = (),
        shell: bool = False,
    ) -> tuple[str, dict[int, str]]:
        """Expand one viewer template into an ordered, explicit command plan.

        ``data`` names the variables that are list columns, not constants:
        their values are escaped for the place they land in, so that a cell
        can neither run a command of its own (``shell``) nor break the quotes
        (:mod:`core.command_values`).

        Structure comes from the raw template only: the SCRIPT, MULTICMD
        keywords and ";|" separators are located before variable
        substitution, so values can never split commands or introduce a
        keyword. For plain and MULTICMD forms the first return value is the
        rendered text (keyword removed for MULTICMD); the SCRIPT carrier
        keeps its keyword because execution recognises it by token.
        """

        windows = self.system == "Windows"
        script = parse_script(template)
        if script is not None:
            program = fill_direct(script.program, variables, data, windows=windows)
            try:
                body = fill_script(script.body, variables, data, script.language)
            except ScriptValueError as exc:
                raise CodeExecutorError(str(exc)) from exc
            carrier = ScriptCommand(program, body, script.language).text
            return carrier, {0: carrier}
        fill = fill_shell if shell else fill_direct
        parts = split_multicmd_template(template)
        if parts is None:
            rendered = fill(template, variables, data, windows=windows)
            return rendered, {0: rendered}
        prefix_text, command_text = parts
        segments = split_multicmd_segments(command_text)
        rendered_prefix = fill(prefix_text, variables, data, windows=windows).strip()
        prefix = ""
        if rendered_prefix:
            prefix = (
                rendered_prefix
                if rendered_prefix.endswith(";")
                else f"{rendered_prefix};"
            )
        commands = [
            f"{prefix}{fill(segment, variables, data, windows=windows)}"
            for segment in segments
        ]
        return _MULTICMD_SEPARATOR.join(commands), {
            index: command for index, command in enumerate(commands)
        }

    def split_command(self, command: str | Sequence[str]) -> list[str]:
        if isinstance(command, str):
            command = self._normalize_command_text(command)
            legacy_mricrogl_parts = self._split_legacy_mricrogl_temp_script(command)
            if legacy_mricrogl_parts is not None:
                return legacy_mricrogl_parts
            found = _unquoted_shell_separators(command)
            if found:
                # 保存时已弹框确认过的配置可以执行；这里只留日志线索，
                # 分隔符按字面参数传给程序（与确认前的旧行为一致）。
                shown = ", ".join("newline" if item == "换行" else item for item in found)
                log_error(
                    f"Direct execution passes Shell separators literally ({shown}): {command}",
                    "CodeExecutor",
                    show_popup=False,
                )
            try:
                parts = self._split_plain(command)
            except ValueError as exc:
                raise CodeExecutorError(f"无法拆分参数：{exc}") from exc
        else:
            parts = [str(part) for part in command]

        self._validate_command_parts(parts)
        return parts

    def _split_plain(self, command: str) -> list[str]:
        """Split one normalized command line the way this platform starts it."""

        if self.system == "Windows":
            parts = self._split_windows_command_line(command)
            if parts and _is_explorer(parts[0]):
                parts[1:] = map(_explorer_argument, parts[1:])
            return parts
        return shlex.split(command, posix=True)

    def preview_command(self, command: str, *, shell: bool) -> CommandPreview:
        """Show how ``start_command`` would start one rendered command.

        Pure: unlike ``split_command`` it writes no temporary script and logs
        nothing, so it can run on every keystroke of the command debugger.
        The branches mirror ``_command_for_subprocess``: a SCRIPT carrier is
        always a direct launch, Shell mode passes the text unchanged, and
        direct mode converts the legacy MRIcroGL pipeline before splitting.
        """

        if not isinstance(command, str):
            raise TypeError("command preview requires str")
        script = parse_script(command)
        if script is not None:
            problem = _script_problem(script)
            if problem:
                return CommandPreview("script", error=problem)
            try:
                parts = self._script_program(script.program, self._split_plain)
            except (ValueError, CodeExecutorError) as exc:
                # The Windows splitter raises its own controlled error where
                # POSIX raises ValueError; a preview reports either as an error.
                return CommandPreview("script", error=f"无法拆分参数：{exc}")
            arguments = script_arguments(
                script.language, parts, SCRIPT_FILE, windows=self.system == "Windows"
            )
            return CommandPreview("script", tuple(arguments), script_text=script.file_text(self.system))
        if shell:
            if not command.strip():
                return CommandPreview("shell", error="命令不能为空")
            if self.system == "Windows":
                command = _with_explorer_paths(command)
            return CommandPreview("shell", shell_text=command)
        normalized = self._normalize_command_text(command)
        legacy = _LEGACY_MRICROGL_PATTERN.match(normalized)
        if legacy is not None:
            try:
                parts = shlex.split(
                    legacy.group("viewer"), posix=self.system != "Windows"
                )
            except ValueError as exc:
                return CommandPreview("script", error=f"无法拆分参数：{exc}")
            return CommandPreview(
                "script",
                (*parts, SCRIPT_FILE),
                script_text=legacy.group("script").replace("\\n", "\n"),
            )
        try:
            parts = self._split_plain(normalized)
        except (ValueError, CodeExecutorError) as exc:
            return CommandPreview("direct", error=f"无法拆分参数：{exc}")
        if not parts:
            return CommandPreview("direct", error="命令不能为空")
        return CommandPreview("direct", tuple(parts))

    def _normalize_command_text(self, command: str) -> str:
        return join_continued_lines(command).strip()

    def _split_windows_command_line(self, command: str) -> list[str]:
        """Split a command using Windows C-runtime quoting rules.

        ``shlex.split(..., posix=False)`` keeps surrounding double quotes in
        returned arguments. That breaks both executable allowlist matching and
        paths containing spaces. This parser keeps backslashes verbatim unless
        they precede a double quote, matching the rules used by
        ``subprocess.list2cmdline`` when the argument list is launched.
        """

        parts: list[str] = []
        index = 0
        length = len(command)

        while index < length:
            while index < length and command[index] in " \t":
                index += 1
            if index >= length:
                break

            argument: list[str] = []
            in_quotes = False

            while index < length:
                character = command[index]
                if character in " \t" and not in_quotes:
                    break

                if character == "\\":
                    slash_start = index
                    while index < length and command[index] == "\\":
                        index += 1
                    slash_count = index - slash_start

                    if index < length and command[index] == '"':
                        argument.extend("\\" * (slash_count // 2))
                        if slash_count % 2:
                            argument.append('"')
                        else:
                            in_quotes = not in_quotes
                        index += 1
                    else:
                        argument.extend("\\" * slash_count)
                    continue

                if character == '"':
                    in_quotes = not in_quotes
                    index += 1
                    continue

                argument.append(character)
                index += 1

            if in_quotes:
                raise CodeExecutorError("命令包含未闭合的双引号")

            parts.append("".join(argument))
            while index < length and command[index] in " \t":
                index += 1

        return parts

    def _validate_command_parts(self, parts: list[str]) -> None:
        if not parts:
            raise CodeExecutorError("命令不能为空")

    def _command_for_subprocess(
        self,
        command: str | Sequence[str],
        *,
        shell_enabled: bool,
    ) -> str | list[str]:
        """Return one command in the shape required by the selected mode."""

        script = parse_script(command) if isinstance(command, str) else None
        if script is not None:
            return self._start_script(script)
        if not shell_enabled:
            return self.split_command(command)
        if isinstance(command, str):
            if not command.strip():
                raise CodeExecutorError("命令不能为空")
            if self.system == "Windows":
                command, batch_file = write_batch_file(_with_explorer_paths(command))
                self._pending_temp_files.append(batch_file)
            return command
        parts = [str(part) for part in command]
        self._validate_command_parts(parts)
        if self.system == "Windows":
            return subprocess.list2cmdline(parts)
        return shlex.join(parts)

    @staticmethod
    def _command_label(command: str | Sequence[str]) -> str:
        if isinstance(command, str):
            return command.strip().split(maxsplit=1)[0] if command.strip() else "<empty>"
        return str(command[0]) if command else "<empty>"

    def _split_legacy_mricrogl_temp_script(self, command: str) -> list[str] | None:
        match = _LEGACY_MRICROGL_PATTERN.match(command)
        if match is None:
            return None

        viewer_parts = shlex.split(match.group("viewer"), posix=self.system != "Windows")
        self._validate_command_parts(viewer_parts)

        script_text = match.group("script").replace("\\n", "\n")
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=".py",
            prefix="easyqc_mgl_",
            delete=False,
        ) as handle:
            handle.write(script_text)
            script_path = Path(handle.name)
        self._pending_temp_files.append(script_path)
        return viewer_parts + [str(script_path)]

    @staticmethod
    def _script_program(
        text: str, split: Callable[[str], list[str]],
    ) -> list[str]:
        """The program of a script and its own options.

        The path of an existing file is one program, also with spaces in it.
        """

        return [text] if Path(text).is_file() else split(text)

    def _start_script(self, script: ScriptCommand) -> list[str]:
        """Write the script to a temporary file; the arguments that run it.

        The program is started directly, whatever mode the command group has:
        no Shell ever reads the script. The program is checked before the file
        exists, so a wrong command leaves nothing behind.
        """

        problem = _script_problem(script)
        if problem:
            raise CodeExecutorError(problem)
        program = self._script_program(script.program, self.split_command)
        # MATLAB runs only files whose name is a valid identifier, as this is.
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            suffix=SUFFIXES[script.language],
            prefix="easyqc_script_",
            delete=False,
        ) as handle:
            handle.write(script.file_text(self.system))
            script_path = Path(handle.name)
        self._pending_temp_files.append(script_path)
        return script_arguments(
            script.language, program, str(script_path), windows=self.system == "Windows"
        )

    def _consume_pending_temp_files(self) -> list[Path]:
        temp_files = self._pending_temp_files
        self._pending_temp_files = []
        return temp_files

    def _cleanup_temp_files(self, temp_files: Sequence[Path]) -> None:
        for temp_file in temp_files:
            try:
                temp_file.unlink(missing_ok=True)
            except Exception as exc:
                log_error(
                    f"Temporary viewer file was not removed: {temp_file}: {exc}",
                    "CodeExecutor",
                    show_popup=False,
                )

    def _cleanup_process_temp_files(self, process: subprocess.Popen) -> None:
        self._cleanup_temp_files(self._process_temp_files.pop(process.pid, []))

    def _cleanup_process_identity(self, process: subprocess.Popen) -> None:
        self._process_execution_ids.pop(process.pid, None)
        self._process_shell_modes.pop(process.pid, None)
        self._finalized_process_ids.discard(process.pid)
        self._process_stderr_paths.pop(process.pid, None)
        self._process_labels.pop(process.pid, None)
        self._process_contexts.pop(process.pid, None)
        self._process_started_at.pop(process.pid, None)
        self._group_checked_at.pop(process.pid, None)

    @staticmethod
    def _read_bounded_stderr(stderr_path: Path) -> str:
        """Return a compact, untrusted diagnostic excerpt without executing it."""

        try:
            with stderr_path.open("rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - _VIEWER_ERROR_READ_BYTES))
                text = handle.read(_VIEWER_ERROR_READ_BYTES).decode(
                    "utf-8",
                    errors="replace",
                )
        except OSError:
            return ""
        lines = []
        for raw_line in text.splitlines():
            line = "".join(
                character if character.isprintable() else " "
                for character in raw_line
            ).strip()
            if line:
                lines.append(line)
        if not lines:
            return ""
        return " | ".join(lines[-6:])[-_VIEWER_ERROR_LIMIT:]

    def _startup_failure_message(
        self,
        process: subprocess.Popen,
        command_label: str,
        returncode: int,
    ) -> str:
        stderr_path = self._process_stderr_paths.get(process.pid)
        detail = (
            self._read_bounded_stderr(stderr_path)
            if stderr_path is not None
            else ""
        )
        # Checked a moment later, when the window may show another item.
        context = self._process_contexts.get(process.pid)
        if context is not None and context.easyqcid:
            command_label = f"{context.easyqcid} · {command_label}"
        message = f"查看器启动后立即退出: {command_label} (exit={returncode})"
        if detail:
            message = f"{message}: {detail}"
        # "Not found" is often a variable the user's own code has changed.
        custom = terminal_environment.state.result.custom
        changed = sorted(custom.changed()) if custom is not None else []
        if returncode == 127 and changed:
            message += f"\n“设置 › 环境变量”改了：{'、'.join(changed[:8])}"
        return message

    def _finalize_process_output(
        self,
        process: subprocess.Popen,
        returncode: int,
    ) -> tuple[CommandOutputEvent, ...]:
        execution_id = self._process_execution_ids.get(process.pid)
        if execution_id is None or process.pid in self._finalized_process_ids:
            return ()
        journal = self._output_journal()
        events = journal.finalize(execution_id, self._exit_code(process, returncode))
        self._finalized_process_ids.add(process.pid)
        return events

    def _exit_code(self, process: subprocess.Popen, returncode: int) -> int:
        """The exit code, or 0 for the Windows Explorer's meaningless 1.

        It hands the file to a running Explorer and ends with 1 whether that
        worked or not, so 1 must not be shown as a failure.
        """

        explorer = self.system == "Windows" and _is_explorer(
            self._process_labels.get(process.pid, "")
        )
        return 0 if explorer and returncode == 1 else returncode

    def _mark_stop_requested(self, process: subprocess.Popen) -> None:
        """Flag an EasyQC-initiated stop; never blocks the termination itself."""

        execution_id = self._process_execution_ids.get(process.pid)
        if execution_id is None or process.pid in self._finalized_process_ids:
            return
        try:
            self._output_journal().mark_stop_requested(execution_id)
        except Exception:
            # The flag is presentation metadata; process cleanup must proceed.
            pass

    def _forget_process(self, process: subprocess.Popen) -> None:
        if (
            process.pid in self._process_execution_ids
            and process.pid not in self._finalized_process_ids
        ):
            raise RuntimeError(
                "viewer command output must be finalized before process cleanup"
            )
        self.current_processes = [
            current for current in self.current_processes if current is not process
        ]
        self._cleanup_process_temp_files(process)
        self._cleanup_process_identity(process)

    def _render_command_for_output(
        self,
        command: str | Sequence[str],
    ) -> str:
        """Render a sequence command for display without changing execution."""

        if isinstance(command, str):
            script = parse_script(command)
            return command if script is None else f"{script.description}: {script.body}"
        parts = [str(part) for part in command]
        if self.system == "Windows":
            return subprocess.list2cmdline(parts)
        return shlex.join(parts)

    def _child_environment(self, command: str | Sequence[str]) -> dict[str, str]:
        """The environment a command is started with.

        A temporary Python script writes what it prints in UTF-8, the encoding
        EasyQC reads it with: on Windows a Python would otherwise write in the
        code page of the console.
        """

        environment = dict(external_command_environment(system=self.system))
        script = parse_script(command) if isinstance(command, str) else None
        if script is not None and script.language == PYTHON:
            environment["PYTHONUTF8"] = "1"
        return environment

    def run_command(
        self,
        command: str | Sequence[str],
        cwd: str | os.PathLike[str] | None = None,
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[str]:
        shell_enabled = self.shell_enabled
        script_carrier = isinstance(command, str) and parse_script(command) is not None
        args = self._command_for_subprocess(
            command,
            shell_enabled=shell_enabled,
        )
        effective_shell = shell_enabled and not script_carrier
        command_label = self._command_label(command if effective_shell else args)
        temp_files = self._consume_pending_temp_files()
        options = {"creationflags": CREATION_FLAGS} if self.system == "Windows" else {}
        try:
            return subprocess.run(
                args,
                cwd=cwd,
                env=self._child_environment(command),
                shell=effective_shell,
                check=False,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=self.timeout if timeout is None else timeout,
                **options,
            )
        except OSError as exc:
            log_error(
                f"Command did not run: {command_label}: {exc}",
                "CodeExecutor",
                show_popup=False,
            )
            raise CodeExecutorError(
                f"命令启动失败: {command_label}: {exc}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise CommandTimeoutError(f"命令超时: {command_label}") from exc
        finally:
            self._cleanup_temp_files(temp_files)

    @staticmethod
    def _close_unstarted_execution(
        journal: CommandOutputJournal,
        execution_id: str,
        message: str,
    ) -> None:
        """Give a command that never spawned its single EXIT record.

        ``begin_execution`` announces the command before ``Popen`` runs, so a
        spawn failure (missing program, bad working folder) would otherwise
        leave a START without an EXIT and the output panel would count it as
        running forever.  Journal problems must not hide the spawn error.
        """

        try:
            journal.record_execution_warning(execution_id, message)
            journal.finalize(execution_id, _SPAWN_FAILURE_RETURNCODE)
        except Exception:
            pass

    def start_command(
        self,
        command: str | Sequence[str],
        cwd: str | os.PathLike[str] | None = None,
        output_context: ViewerExecutionContext | None = None,
        shell: bool | None = None,
    ) -> subprocess.Popen:
        started = self._spawn_command(
            command,
            cwd=cwd,
            output_context=output_context,
            shell=shell,
        )
        self._confirm_startup(
            (started,),
            time.monotonic() + _VIEWER_STARTUP_TIMEOUT,
        )
        return started[0]

    def _spawn_command(
        self,
        command: str | Sequence[str],
        cwd: str | os.PathLike[str] | None = None,
        output_context: ViewerExecutionContext | None = None,
        shell: bool | None = None,
    ) -> tuple[subprocess.Popen, str]:
        """Start one command without waiting; return it with its label."""

        self._require_open()
        shell_enabled = self.shell_enabled if shell is None else bool(shell)
        script_carrier = isinstance(command, str) and parse_script(command) is not None
        effective_shell = shell_enabled and not script_carrier
        args = self._command_for_subprocess(
            command,
            shell_enabled=shell_enabled,
        )
        command_label = self._command_label(command if effective_shell else args)
        temp_files = self._consume_pending_temp_files()
        child_environment = self._child_environment(command)
        journal = self._output_journal()
        try:
            capture = journal.begin_execution(
                output_context or _GENERIC_OUTPUT_CONTEXT,
                self._render_command_for_output(command),
            )
        except Exception:
            self._cleanup_temp_files(temp_files)
            raise
        if not effective_shell and isinstance(command, str):
            runtime_warning = _separator_runtime_warning_line(command)
            if runtime_warning is not None:
                journal.record_execution_warning(
                    capture.execution_id,
                    runtime_warning,
                )

        popen_kwargs: dict[str, Any] = {
            "cwd": cwd,
            "env": child_environment,
            "shell": effective_shell,
            "stdout": capture.stdout_handle,
            "stderr": capture.stderr_handle,
        }

        if self.system == "Windows":
            # Without a console window for any of them. EasyQC itself has no
            # console when installed, so Windows would open one for every
            # viewer that is a console program: wb_view, mrview, wsl.exe.
            popen_kwargs["creationflags"] = CREATION_FLAGS
        else:
            popen_kwargs["start_new_session"] = True

        try:
            process = subprocess.Popen(args, **popen_kwargs)
        except OSError as exc:
            capture.close_parent_handles()
            self._cleanup_temp_files(temp_files)
            self._close_unstarted_execution(
                journal,
                capture.execution_id,
                f"命令启动失败: {command_label}: {exc}",
            )
            log_error(
                f"Viewer did not start: {command_label}: {exc}",
                "CodeExecutor",
                show_popup=False,
            )
            raise CodeExecutorError(
                f"命令启动失败: {command_label}: {exc}"
            ) from exc
        except Exception as exc:
            capture.close_parent_handles()
            self._cleanup_temp_files(temp_files)
            self._close_unstarted_execution(
                journal,
                capture.execution_id,
                f"命令启动失败: {command_label}: {exc}",
            )
            raise
        self.current_processes.append(process)
        self._process_execution_ids[process.pid] = capture.execution_id
        self._process_shell_modes[process.pid] = effective_shell
        self._process_stderr_paths[process.pid] = capture.stderr_path
        self._process_labels[process.pid] = command_label
        self._process_contexts[process.pid] = output_context
        self._process_started_at[process.pid] = datetime.now()
        if temp_files:
            self._process_temp_files[process.pid] = temp_files
        try:
            journal.mark_started(capture.execution_id, process.pid)
        except Exception:
            capture.close_parent_handles()
            raise
        if self._freeview_guard:
            self._freeview_guard.watch(process.pid, command)
        return process, command_label

    def _confirm_startup(
        self,
        started: Sequence[tuple[subprocess.Popen, str]],
        deadline: float,
    ) -> None:
        """Wait until ``deadline`` (once, shared) for commands that fail at once.

        A command still running at the deadline counts as started. Every
        command that already exited non-zero is reported, in order, in one
        error; its output is kept in the journal.
        """

        failures: list[str] = []
        for process, command_label in started:
            try:
                returncode = process.wait(
                    timeout=max(0.0, deadline - time.monotonic())
                )
            except subprocess.TimeoutExpired:
                continue
            if self._exit_code(process, returncode) == 0:
                # Keep a successful short-lived wrapper tracked until normal
                # cleanup. A Shell wrapper may have delegated to a background
                # GUI process that still needs any command temp files for a
                # short period.
                continue
            self._finalize_process_output(process, returncode)
            message = self._startup_failure_message(
                process,
                command_label,
                returncode,
            )
            log_error(english_text(message), "CodeExecutor", show_popup=False)
            self._forget_process(process)
            failures.append(message)
        if failures:
            raise CodeExecutorError("\n".join(failures))

    def start_commands(
        self,
        commands: Mapping[Any, str | Sequence[str]],
        control: bool = False,
        cwd: str | os.PathLike[str] | None = None,
        output_contexts: Mapping[Any, ViewerExecutionContext] | None = None,
        shell: bool | None = None,
        shells: Mapping[Any, bool] | None = None,
        defer_startup_check: bool = False,
        startup_owner: object | None = None,
    ) -> list[subprocess.Popen]:
        """Start every command, then check once that none failed at once.

        With ``defer_startup_check`` the call returns as soon as the commands
        are started; the caller checks them later (after the startup window)
        with :meth:`confirm_pending_startup`, so an interactive caller is not
        held up for the window. ``startup_owner`` marks the batch as that
        caller's: a check naming the same owner takes only its own batches,
        so windows sharing an executor do not report each other's failed
        starts. The owner is only compared for equality, never serialized.
        """

        self._require_open()
        if output_contexts is not None:
            missing_contexts = [
                key for key in commands if key not in output_contexts
            ]
            if missing_contexts:
                raise CodeExecutorError(
                    "命令输出上下文缺少命令键: "
                    f"{missing_contexts!r}"
                )
            invalid_contexts = [
                key
                for key in commands
                if not isinstance(
                    output_contexts[key],
                    ViewerExecutionContext,
                )
            ]
            if invalid_contexts:
                raise CodeExecutorError(
                    "命令输出上下文类型无效，命令键: "
                    f"{invalid_contexts!r}"
                )
        if shells is not None:
            if not isinstance(shells, Mapping):
                raise TypeError(
                    "shells must be a mapping of command keys to booleans: "
                    f"{shells!r}"
                )
            invalid_shell_modes = [
                key
                for key, mode in shells.items()
                if type(mode) is not bool
            ]
            if invalid_shell_modes:
                raise TypeError(
                    "shells values must be booleans, command keys: "
                    f"{invalid_shell_modes!r}"
                )
        if control:
            self.close_current_processes()

        # Start every command first, then give them ONE shared startup window:
        # with several viewer commands the wait no longer adds up per command.
        # The trade-off: when one command fails at once, the ones after it are
        # already running (the caller decides whether to close them).
        started = []
        for key, command in commands.items():
            context = (
                output_contexts[key]
                if output_contexts is not None
                else None
            )
            key_shell = shells.get(key, shell) if shells is not None else shell
            started.append(
                self._spawn_command(
                    command,
                    cwd=cwd,
                    output_context=context,
                    shell=key_shell,
                )
            )
        deadline = time.monotonic() + _VIEWER_STARTUP_TIMEOUT
        if defer_startup_check:
            self._pending_startup.append((tuple(started), deadline, startup_owner))
        else:
            self._confirm_startup(started, deadline)
        return [process for process, _label in started]

    def confirm_pending_startup(
        self, startup_owner: object | None = None
    ) -> list[str]:
        """Check deferred commands whose startup window has ended.

        Returns one message per command that already exited with an error
        (its output is in the journal, as for a checked start). Commands
        EasyQC closed meanwhile are skipped; batches whose window has not
        ended yet stay pending. Never waits.

        With ``startup_owner`` only the batches started for that owner are
        checked (see :meth:`start_commands`); the other owners' stay pending
        for their own checks. Without an owner every due batch is checked.
        """

        now = time.monotonic()
        due = [
            batch
            for batch in self._pending_startup
            if batch[1] <= now and self._owned_by(batch, startup_owner)
        ]
        self._pending_startup = [
            batch
            for batch in self._pending_startup
            if batch[1] > now or not self._owned_by(batch, startup_owner)
        ]
        messages: list[str] = []
        for started, _deadline, _owner in due:
            tracked = tuple(
                (process, label)
                for process, label in started
                if process in self.current_processes
            )
            try:
                self._confirm_startup(tracked, now)
            except CodeExecutorError as exc:
                messages.append(str(exc))
        return messages

    @staticmethod
    def _owned_by(batch, startup_owner: object | None) -> bool:
        """Whether a check asking for ``startup_owner`` takes this batch.

        ``None`` asks for every batch; an owner only for the batches started
        with it.
        """

        return startup_owner is None or batch[2] == startup_owner

    @property
    def startup_check_pending(self) -> bool:
        return bool(self._pending_startup)

    def startup_check_pending_for(
        self, startup_owner: object | None = None
    ) -> bool:
        """Whether deferred starts are still waiting for their check.

        With ``startup_owner``, only the batches started for it are counted,
        so a window sharing the executor does not wait for another's starts.
        Without an owner it is the executor-wide answer of
        :attr:`startup_check_pending` (a property, so it cannot take one).
        """

        return any(
            self._owned_by(batch, startup_owner) for batch in self._pending_startup
        )

    def _awaiting_startup_check(self) -> set[subprocess.Popen]:
        """Deferred commands still waiting for ``confirm_pending_startup``.

        Every owner's: the poll must not finalize a failed start, whoever
        started it, before a check can report it.
        """

        now = time.monotonic()
        return {
            process
            for started, deadline, _owner in self._pending_startup
            if deadline + _DEFERRED_CHECK_GRACE > now
            for process, _label in started
        }

    def command_output_since(self, after_sequence: int) -> CommandOutputBatch:
        """Poll bounded output and return a non-destructive sequence view."""

        self._require_open()
        journal = self._output_journal()
        journal.poll()
        self._reconcile_finished_processes()
        return journal.events_since(after_sequence)

    def _background_group_alive(self, process: subprocess.Popen) -> bool | None:
        """After a launcher exited: does its process group still run?

        ``None`` on Windows, where the group cannot be inspected; the command
        then stays listed until it is stopped or cleaned up by hand.
        """

        if self.system == "Windows":
            return None
        now = time.monotonic()
        checked_at = self._group_checked_at.get(process.pid)
        if checked_at is not None and now - checked_at < _GROUP_RECHECK_INTERVAL:
            return True
        alive = group_has_live_members(process.pid)
        self._group_checked_at[process.pid] = now
        return alive

    def _reconcile_finished_processes(self, *, fresh: bool = False) -> None:
        """Finalize tracked commands that have ended, so they stop counting.

        ``fresh`` skips the once-per-second throttle on group checks; the
        running-commands list uses it so what the user sees is current.
        """

        if fresh:
            self._group_checked_at.clear()
        awaiting = self._awaiting_startup_check()
        for process in tuple(self.current_processes):
            returncode = process.poll()
            if returncode is None or process in awaiting:
                continue
            if (
                self._process_shell_modes.get(process.pid, False)
                and returncode == 0
                and self._background_group_alive(process) is not False
            ):
                # The Shell put the viewer in the background (or, on Windows,
                # it cannot be told); keep tracking it and its temp files
                # until the viewer itself has gone.
                continue
            self._finalize_process_output(process, returncode)
            self._forget_process(process)

    def has_running_commands(self) -> bool:
        """Whether any command runs; cheap enough to ask several times a second."""

        self._require_open()
        self._reconcile_finished_processes()
        return bool(self.current_processes)

    def running_commands(self) -> tuple[RunningCommand, ...]:
        """Commands EasyQC still tracks, in start order (ended ones dropped)."""

        self._require_open()
        self._reconcile_finished_processes(fresh=True)
        return tuple(
            RunningCommand(
                execution_id=self._process_execution_ids.get(process.pid, ""),
                pid=process.pid,
                label=self._process_labels.get(process.pid, ""),
                context=self._process_contexts.get(process.pid),
                started_at=self._process_started_at.get(process.pid, datetime.now()),
                launcher_exited=process.poll() is not None,
            )
            for process in self.current_processes
        )

    def stop_commands(self, execution_ids, timeout: float = VIEWER_EXIT_TIMEOUT) -> int:
        """Stop the tracked commands with these ids; return how many stopped.

        Ids that are no longer tracked (the command ended meanwhile) are
        skipped. Stopping closes the viewer, including one a Shell launcher
        put in the background.
        """

        self._require_open()
        wanted = {str(execution_id) for execution_id in execution_ids}
        targets = [
            process
            for process in self.current_processes
            if self._process_execution_ids.get(process.pid) in wanted
        ]
        self._stop_together(targets, timeout)
        return len(targets)

    def close_current_processes(self, timeout: float = VIEWER_EXIT_TIMEOUT) -> None:
        self.current_processes = self._stop_together(self.current_processes, timeout)

    def _stop_together(self, processes, timeout: float) -> list[subprocess.Popen]:
        """Stop these commands; return those that must be kept.

        All are told to end before any is waited for, and the waiting is
        ``timeout`` in all: the interface stands still meanwhile.
        """

        processes = tuple(processes)
        deadline = time.monotonic() + timeout
        told = []
        if self.system != "Windows" and _process_groups() and len(processes) > 1:
            told = [process for process in processes if process.poll() is None]
            for process in told:
                self._mark_stop_requested(process)
                with suppress(ProcessLookupError, PermissionError):
                    os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        kept = []
        for process in processes:
            if not self._stop_process(process, timeout, told=process in told):
                kept.append(process)
            timeout = max(0.05, deadline - time.monotonic())
        return kept

    def _signal_group_until_gone(self, pgid: int, timeout: float) -> None:
        """POSIX: SIGTERM the group, then SIGKILL whatever is left at timeout."""

        if not _process_groups():
            return
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(pgid, signal.SIGTERM)
        self._end_rest_of_group(pgid, timeout)

    @staticmethod
    def _signal_group_of(process: subprocess.Popen, sig: int) -> bool:
        """POSIX: signal the command; False when all of it is already exiting."""

        try:
            os.killpg(os.getpgid(process.pid), sig)
        except PermissionError:
            if group_has_live_members(process.pid):
                raise
            return False
        return True

    @staticmethod
    def _code_after_kill(process: subprocess.Popen) -> int:
        """The exit code of a killed launcher.

        On macOS a viewer that crashed can stay "exiting": it reports no code
        and the system removes it later. It then counts as killed.
        """

        try:
            return process.wait(timeout=_KILL_TIMEOUT)
        except subprocess.TimeoutExpired:
            if group_has_live_members(process.pid):
                raise
        log_error(
            "A viewer that crashed is still exiting, macOS removes it later; "
            f"its icon stays in the Dock until then (PID {process.pid})",
            "CodeExecutor",
            show_popup=False,
        )
        return -signal.SIGKILL

    def _end_rest_of_group(self, pgid: int, timeout: float) -> None:
        """POSIX: wait for what a launcher started; SIGKILL it at timeout.

        The launcher may be a script around the viewer. It ends at once, the
        viewer may not, and the next one must not start beside it.
        """

        if not _process_groups() or self._group_gone_within(pgid, timeout):
            return
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(pgid, signal.SIGKILL)
        if not self._group_gone_within(pgid, _KILL_TIMEOUT):
            log_error(
                f"A viewer is still running after it was killed (process group {pgid})",
                "CodeExecutor",
                show_popup=False,
            )

    @staticmethod
    def _group_gone_within(pgid: int, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while group_has_live_members(pgid):
            if time.monotonic() >= deadline:
                return False
            time.sleep(_GROUP_POLL_INTERVAL)
        return True

    def _stop_tree(
        self,
        process: subprocess.Popen,
        *,
        force: bool,
    ) -> ProcessTreeStopError | None:
        """Windows: end ``process`` with everything it started.

        Returns ``None`` when the tree was ended. Otherwise the error is
        returned and ``process`` alone is ended too, except when only the
        polite request was refused: ``taskkill`` is there, so the caller
        goes on to the forced request, which needs the launcher alive.
        """

        try:
            self._tree_stopper.stop_tree(process.pid, force=force)
        except ProcessTreeStopError as exc:
            # A refusal of the polite request is left to the forced request;
            # every other failure ends the launcher here.
            if force or not isinstance(exc, TaskkillRefusedError):
                if force:
                    process.kill()
                else:
                    process.terminate()
            return exc
        return None

    def _stop_process(
        self,
        process: subprocess.Popen,
        timeout: float,
        *,
        told: bool = False,
    ) -> bool:
        """Stop and forget one tracked command; False if it must be kept.

        ``told``: it was running and has just been told to end.
        """

        deadline = time.monotonic() + timeout
        try:
            returncode = process.poll()
            if returncode is not None and told:
                self._end_rest_of_group(process.pid, timeout)
                self._finalize_process_output(process, returncode)
                self._forget_process(process)
                return True
            if returncode is not None:
                if (
                    self._process_shell_modes.get(process.pid, False)
                    and self._background_group_alive(process) is True
                ):
                    # The Shell launcher exited but the viewer it put in the
                    # background still runs: close that too.
                    self._mark_stop_requested(process)
                    self._signal_group_until_gone(process.pid, timeout)
                    self._finalize_process_output(process, returncode)
                    self._forget_process(process)
                    return True
                self._finalize_process_output(process, returncode)
                if returncode != 0:
                    command_label = self._process_labels.get(
                        process.pid,
                        "<viewer>",
                    )
                    log_error(
                        english_text(
                            self._startup_failure_message(
                                process,
                                command_label,
                                returncode,
                            )
                        ),
                        "CodeExecutor",
                        show_popup=False,
                    )
                self._forget_process(process)
                return True

            self._mark_stop_requested(process)
            tree_stop_error: ProcessTreeStopError | None = None
            signalled = True
            if self.system == "Windows":
                tree_stop_error = self._stop_tree(process, force=False)
            elif _process_groups():
                signalled = self._signal_group_of(process, signal.SIGTERM)
            else:
                # A POSIX-style system named on a host without process groups:
                # the launcher alone can be asked.
                process.terminate()

            try:
                if isinstance(tree_stop_error, TaskkillRefusedError) or not signalled:
                    # The polite request was refused: waiting out the timeout
                    # cannot change that, so force the request right away.
                    raise subprocess.TimeoutExpired("viewer", timeout)
                returncode = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                if self.system == "Windows":
                    tree_stop_error = self._stop_tree(process, force=True)
                    returncode = process.wait()
                elif _process_groups():
                    self._signal_group_of(process, signal.SIGKILL)
                    returncode = self._code_after_kill(process)
                else:
                    process.kill()
                    returncode = process.wait()
            if self.system != "Windows":
                self._end_rest_of_group(
                    process.pid, max(0.0, deadline - time.monotonic())
                )
            if returncode is None:
                returncode = process.returncode
            if returncode is None:
                raise RuntimeError(
                    "viewer process ended without an observable return code"
                )
            if tree_stop_error is not None:
                # Said out loud, once per stop: what the command started may
                # still run after only its own process was ended.
                log_error(
                    "The process tree was not stopped, only the process itself "
                    f"(PID {process.pid}): {english_text(tree_stop_error)}",
                    "CodeExecutor",
                    show_popup=False,
                )
            self._finalize_process_output(process, returncode)
            self._forget_process(process)
            return True
        except ProcessLookupError as exc:
            try:
                # The group was already gone when it was signalled, as when a
                # viewer ends on its own right after the group's SIGTERM: ask
                # the launcher directly, then give it the rest of the timeout
                # to report how it ended.
                with suppress(OSError):
                    process.terminate()
                try:
                    returncode = process.wait(timeout=max(0.0, timeout))
                except subprocess.TimeoutExpired:
                    returncode = process.poll()
                if returncode is None:
                    raise RuntimeError(
                        "viewer process disappeared before its return code "
                        f"became observable: {exc}"
                    ) from exc
                self._finalize_process_output(process, returncode)
                self._forget_process(process)
                return True
            except Exception as recovery_exc:
                log_error(
                    "Viewer process was not cleaned up "
                    f"(PID {getattr(process, 'pid', '?')}): "
                    f"{english_text(recovery_exc)}",
                    "CodeExecutor",
                    show_popup=False,
                )
                return False
        except Exception as exc:
            log_error(
                "Viewer process was not cleaned up "
                f"(PID {getattr(process, 'pid', '?')}): "
                f"{english_text(exc)}",
                "CodeExecutor",
                show_popup=False,
            )
            return False

    def close(self) -> None:
        """Finalize managed viewers, then close the application journal once."""

        if self._closed:
            return
        self.close_current_processes()
        if self.current_processes:
            process_ids = [
                getattr(process, "pid", "?")
                for process in self.current_processes
            ]
            raise CodeExecutorError(
                f"还有查看器进程没有结束，PID: {process_ids!r}"
            )
        if self._command_output_journal is not None:
            self._command_output_journal.close()
        self._closed = True


def template_variable_names(template: str) -> set[str]:
    """Names written as ``${name}``, ``{name}`` or ``$name`` in one template."""

    script = parse_script(template)
    if script is not None:
        # Each language has its own idea of what is code and what is not.
        return template_variable_names(script.program) | script_names(
            script.body, script.language
        )
    names: set[str] = set()
    for match in CodeExecutor._PLACEHOLDER.finditer(str(template or "")):
        name = (
            match.group("dollar_brace")
            or match.group("brace")
            or match.group("bare")
        )
        if name:
            names.add(name)
    return names


def validate_template_columns(code: str, available_columns: set[str]) -> list[str]:
    """Report referenced identifier names absent from the available mapping.

    ``available_columns`` should be the union of easyqc_all columns and constants
    keys. The sorted, unique report is advisory, not a launch validation gate:
    a name in ${var}/{var}/$var may intentionally belong to the Shell rather
    than EasyQC. Shell command substitutions such as $(mktemp) are not names.
    """
    return sorted(template_variable_names(code) - set(available_columns))
