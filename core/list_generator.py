"""Generate a QC list draft with Python or Shell code (import source "代码生成").

Input: a :class:`ListGeneratorScript` (language and code), the project's
constants and the folder to run in. Output: a :class:`ListGeneratorResult`
holding the generated table or the reason there is none, plus everything the
code printed. Types follow the file import: ``easyqcid`` is always text, CSV /
TSV columns are inferred like a CSV file, one-value-per-line output is text
like a .txt list, and a Python ``df`` keeps the types the code gave it.

* **Python** runs in-process like "新增列 › Python": the code fills ``df`` (a
  pandas DataFrame, empty at the start) and sees ``const`` (the project
  constants), ``pd``, ``np``, ``re``, ``math``, ``os``, ``glob``, ``Path`` and
  the custom formula functions.
* **Shell** runs through the system Shell (``/bin/sh`` or ``cmd.exe``) in the
  project folder. Constants are filled in where the code writes ``{NAME}``
  (as in viewer commands; ``${NAME}`` is left to the Shell, but filled in on
  Windows, where cmd.exe does not know it) and are also set as
  environment variables (``$NAME`` / ``%NAME%``), except names that already
  exist in the environment or are not plain ASCII. The standard output becomes
  the table: when its first line has a tab or a comma it is read as TSV / CSV
  with that line as the header, otherwise each non-empty line is one value of
  a single column (a first line equal to that column's name is its header).

This is a convenience for the person running it, not a sandbox: the code has
the rights of the EasyQC process.
"""

from __future__ import annotations

import glob
import io
import os
import platform
import re
import signal
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from core.batch_file import CREATION_FLAGS, write_batch_file
from core.code_executor import (
    build_external_process_environment,
    external_command_environment,
)
from core.python_table_session import (
    MAX_CODE_CHARS,
    MAX_OUTPUT_CHARS,
    run_python_namespace,
)
from core.table_type_metadata import require_header_for_every_column
from utils.logger import log_error

LANGUAGES = ("python", "shell")
IDENTITY_COLUMN = "easyqcid"
DEFAULT_SINGLE_COLUMN = IDENTITY_COLUMN
DEFAULT_SHELL_TIMEOUT = 300.0
MAX_TEMPLATE_NAME = 64

_PLACEHOLDER = re.compile(r"(?<!\$)\{([^\W\d]\w*)\}")
_PLACEHOLDER_WINDOWS = re.compile(r"\$?\{([^\W\d]\w*)\}")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


# Kinds of code that is saved as templates. Each has its own list, under this
# name, in the project settings and in the installation: list-making code
# creates ``df``, column code ("新增列 › Python") changes it.
LIST_CODE = "list_generators"
COLUMN_CODE = "column_code"
CODE_KINDS = (LIST_CODE, COLUMN_CODE)


class ListGeneratorError(ValueError):
    """A script or template that cannot be used."""


@dataclass(frozen=True, slots=True)
class ListGeneratorScript:
    """One piece of list-generating code, optionally named (a template)."""

    language: str
    code: str
    name: str = ""
    description: str = ""

    def __post_init__(self) -> None:
        if self.language not in LANGUAGES:
            raise ListGeneratorError(f"不支持的代码语言: {self.language!r}")
        if not isinstance(self.code, str):
            raise ListGeneratorError("代码必须是文本")
        if len(self.code) > MAX_CODE_CHARS:
            raise ListGeneratorError(f"代码不能超过 {MAX_CODE_CHARS:,} 个字符")
        if not isinstance(self.name, str) or not isinstance(self.description, str):
            raise ListGeneratorError("模板名称和说明必须是文本")
        if len(self.name.strip()) > MAX_TEMPLATE_NAME:
            raise ListGeneratorError(f"模板名称不能超过 {MAX_TEMPLATE_NAME} 个字符")

    def named(self, name: str, description: str = "") -> "ListGeneratorScript":
        """This code as a template called ``name`` (checked)."""

        cleaned = str(name).strip()
        if not cleaned:
            raise ListGeneratorError("模板名称不能为空")
        if not self.code.strip():
            raise ListGeneratorError("代码为空，不能存为模板")
        return ListGeneratorScript(
            self.language,
            self.code,
            name=cleaned,
            description=str(description).strip(),
        )

    def to_dict(self) -> dict[str, str]:
        payload = {"name": self.name, "language": self.language, "code": self.code}
        if self.description:
            payload["description"] = self.description
        return payload

    @classmethod
    def from_dict(cls, payload: object) -> "ListGeneratorScript":
        if not isinstance(payload, Mapping):
            raise ListGeneratorError("代码模板必须是对象")
        unknown = set(payload) - {"name", "language", "code", "description"}
        if unknown:
            raise ListGeneratorError(f"代码模板含有未知字段: {sorted(unknown)}")
        script = cls(
            language=payload.get("language"),  # type: ignore[arg-type]
            code=payload.get("code"),  # type: ignore[arg-type]
            name=payload.get("name", ""),  # type: ignore[arg-type]
            description=payload.get("description", ""),  # type: ignore[arg-type]
        )
        return script.named(script.name, script.description)


def templates_from_list(payload: object) -> tuple[ListGeneratorScript, ...]:
    """Read a stored template list; names must be unique (case-insensitive)."""

    if payload is None:
        return ()
    if not isinstance(payload, list):
        raise ListGeneratorError("代码模板列表必须是数组")
    scripts = tuple(ListGeneratorScript.from_dict(item) for item in payload)
    seen: set[str] = set()
    for script in scripts:
        key = script.name.casefold()
        if key in seen:
            raise ListGeneratorError(f"代码模板重名: {script.name}")
        seen.add(key)
    return scripts


def upsert_template(
    templates: tuple[ListGeneratorScript, ...],
    script: ListGeneratorScript,
    *,
    overwrite: bool,
) -> list[dict[str, str]]:
    """Return the stored list with ``script`` added or replacing its name."""

    if not script.name:
        raise ListGeneratorError("模板名称不能为空")
    result = []
    replaced = False
    for existing in templates:
        if existing.name.casefold() == script.name.casefold():
            if not overwrite:
                raise ListGeneratorError(f"代码模板已存在: {existing.name}")
            result.append(script.to_dict())
            replaced = True
        else:
            result.append(existing.to_dict())
    if not replaced:
        result.append(script.to_dict())
    return result


def edit_template(
    templates: tuple[ListGeneratorScript, ...],
    name: str,
    *,
    new_name: str,
    description: str,
) -> list[dict[str, str]]:
    """The stored list with one template's name and description changed.

    Its code and its place in the list stay as they are.
    """

    key = str(name).strip().casefold()
    result = []
    found = False
    for existing in templates:
        if existing.name.casefold() == key:
            existing = existing.named(new_name, description)
            found = True
        elif existing.name.casefold() == str(new_name).strip().casefold():
            raise ListGeneratorError(f"代码模板已存在: {existing.name}")
        result.append(existing.to_dict())
    if not found:
        raise ListGeneratorError(f"代码模板不存在: {name}")
    return result


def remove_template(
    templates: tuple[ListGeneratorScript, ...],
    name: str,
) -> list[dict[str, str]] | None:
    """The stored list without ``name``, or ``None`` when it is not there."""

    key = str(name).strip().casefold()
    kept = [script for script in templates if script.name.casefold() != key]
    if len(kept) == len(templates):
        return None
    return [script.to_dict() for script in kept]


@dataclass(frozen=True, slots=True)
class ListGeneratorResult:
    """What one run produced."""

    language: str
    output: str = ""
    error: str = ""
    cancelled: bool = False
    elapsed: float = 0.0
    detected: str = ""  # "table", "csv", "tsv" or "lines"
    notes: tuple[str, ...] = ()
    frame: pd.DataFrame | None = field(default=None, compare=False, repr=False)

    @property
    def ok(self) -> bool:
        return self.frame is not None and not self.error and not self.cancelled


def fill_constant_placeholders(
    code: str, constants: Mapping[str, Any], *, system: str | None = None,
) -> str:
    """Replace ``{NAME}`` by the constant's value; other braces stay."""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in constants:
            return str(constants[name])
        return match.group(0)

    # ``${NAME}`` is a variable to the Shell of Linux and macOS, and nothing at
    # all to cmd.exe: there it is filled in here, so that it means the same.
    if (system or platform.system()) == "Windows":
        return _PLACEHOLDER_WINDOWS.sub(replace, code)
    return _PLACEHOLDER.sub(replace, code)


def shell_environment(
    constants: Mapping[str, Any],
    environ: Mapping[str, str] | None = None,
) -> tuple[dict[str, str], tuple[str, ...]]:
    """The child environment plus the constants that were not passed in it.

    A constant is kept out of a variable EasyQC itself was started with, but
    goes before one that was only read from the user's terminal.
    """

    inherited = build_external_process_environment(environ)
    environment = external_command_environment() if environ is None else dict(inherited)
    skipped = []
    for name, value in constants.items():
        if not _ENV_NAME.match(str(name)) or name in inherited:
            skipped.append(str(name))
            continue
        environment[str(name)] = str(value)
    return environment, tuple(skipped)


def parse_shell_output(text: str, single_column: str) -> tuple[pd.DataFrame, str]:
    """Read Shell output as CSV/TSV (header on the first line) or one value per line."""

    lines = [line for line in text.lstrip("\ufeff").splitlines() if line.strip()]
    if not lines:
        raise ListGeneratorError("命令没有输出任何内容")
    first = lines[0]
    if "\t" in first or "," in first:
        separator = "\t" if "\t" in first else ","
        try:
            frame = pd.read_csv(
                io.StringIO("\n".join(lines)),
                sep=separator,
                converters={IDENTITY_COLUMN: lambda value: value},
            )
            require_header_for_every_column(frame)
        except Exception as exc:  # noqa: BLE001 - malformed table text
            raise ListGeneratorError(f"无法按表格读取命令输出: {exc}") from exc
        return frame, "tsv" if separator == "\t" else "csv"
    values = [line.strip() for line in lines]
    if values[0] == single_column:
        values = values[1:]  # the code printed the column name as a header
    if not values:
        raise ListGeneratorError("命令只输出了字段名，没有任何值")
    return pd.DataFrame({single_column: values}), "lines"


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(value, float) and value.is_integer():
        return str(int(value))  # an integer ID column turned float by a gap
    return str(value)


def _detached_table(frame: pd.DataFrame) -> pd.DataFrame:
    """A copy with text column names, ``easyqcid`` as text and a fresh index."""

    result = frame.copy(deep=True).reset_index(drop=True)
    result.columns = [str(column) for column in result.columns]
    # Duplicate names are left for the draft check to reject with its message.
    if list(result.columns).count(IDENTITY_COLUMN) == 1:
        result[IDENTITY_COLUMN] = pd.Series(
            [_cell_text(value) for value in result[IDENTITY_COLUMN].tolist()],
            dtype=object,
        )
    return result


def run_list_generator(
    script: ListGeneratorScript,
    constants: Mapping[str, Any] | None = None,
    *,
    cwd: str | os.PathLike[str] | None = None,
    single_column: str = DEFAULT_SINGLE_COLUMN,
    cancel_event: threading.Event | None = None,
    timeout: float = DEFAULT_SHELL_TIMEOUT,
) -> ListGeneratorResult:
    """Run ``script`` and return the table it produced (or why it did not)."""

    if not isinstance(script, ListGeneratorScript):
        raise TypeError("script must be a ListGeneratorScript")
    values = dict(constants or {})
    column = str(single_column or "").strip() or DEFAULT_SINGLE_COLUMN
    if not script.code.strip():
        return ListGeneratorResult(script.language, error="代码为空")
    if script.language == "python":
        return _run_python(script, values, cwd, cancel_event)
    return _run_shell(script, values, cwd, column, cancel_event, timeout)


def _run_python(
    script: ListGeneratorScript,
    constants: dict[str, Any],
    cwd: str | os.PathLike[str] | None,
    cancel_event: threading.Event | None,
) -> ListGeneratorResult:
    namespace: dict[str, Any] = {
        "df": pd.DataFrame(),
        "const": dict(constants),
        "os": os,
        "glob": glob,
        "Path": Path,
        "project_dir": Path(cwd) if cwd is not None else None,
    }
    outcome = run_python_namespace(script.code, namespace, cancel_event)
    output = "\n".join(part for part in (outcome.output, outcome.value) if part)
    common = dict(
        language="python",
        output=output,
        cancelled=outcome.cancelled,
        elapsed=outcome.elapsed,
    )
    if not outcome.ok:
        return ListGeneratorResult(error=outcome.error, **common)
    frame = namespace.get("df")
    if not isinstance(frame, pd.DataFrame):
        return ListGeneratorResult(
            error="变量 df 必须是 pandas DataFrame（例如 df = pd.DataFrame({...})）",
            **common,
        )
    if frame.empty or not len(frame.columns):
        return ListGeneratorResult(error="代码运行完成，但 df 是空表", **common)
    return ListGeneratorResult(detected="table", frame=_detached_table(frame), **common)


def _run_shell(
    script: ListGeneratorScript,
    constants: dict[str, Any],
    cwd: str | os.PathLike[str] | None,
    single_column: str,
    cancel_event: threading.Event | None,
    timeout: float,
) -> ListGeneratorResult:
    command = fill_constant_placeholders(script.code, constants)
    started = time.perf_counter()
    environment, skipped = shell_environment(constants)
    names = "、".join(skipped)
    notes = (
        (
            "以下常量没有作为环境变量传入（与系统变量同名或不是英文名）："
            f"{names}；请用 {{名字}} 引用",
        )
        if skipped
        else ()
    )
    options: dict[str, Any] = {}
    batch_file: Path | None = None
    if os.name == "nt":
        command, batch_file = write_batch_file(command)
        options["creationflags"] = CREATION_FLAGS
    else:
        options["start_new_session"] = True
    try:
        process = subprocess.Popen(
            command,
            shell=True,
            cwd=os.fspath(cwd) if cwd is not None else None,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **options,
        )
    except OSError as exc:
        _remove(batch_file)
        return ListGeneratorResult(
            "shell",
            error=f"无法启动 Shell: {exc}",
            elapsed=time.perf_counter() - started,
            notes=notes,
        )
    deadline = started + max(1.0, float(timeout))
    stdout = b""
    stderr = b""
    cancelled = False
    timed_out = False
    while True:
        try:
            stdout, stderr = process.communicate(timeout=0.2)
            break
        except subprocess.TimeoutExpired:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
            elif time.perf_counter() > deadline:
                timed_out = True
            else:
                continue
            _stop(process)
            try:
                stdout, stderr = process.communicate(timeout=5.0)
            except subprocess.TimeoutExpired:
                stdout, stderr = b"", b""
                _abandon_output(process)
            break
    _remove(batch_file)
    elapsed = time.perf_counter() - started
    out_text = _decode(stdout)
    err_text = _decode(stderr)
    shown = err_text[-MAX_OUTPUT_CHARS:]
    common = dict(language="shell", output=shown, elapsed=elapsed, notes=notes)
    if cancelled:
        return ListGeneratorResult(cancelled=True, **common)
    if timed_out:
        return ListGeneratorResult(
            error=f"命令超过 {timeout:g} 秒仍未结束，已停止", **common
        )
    if process.returncode != 0:
        code = process.returncode
        detail = err_text.strip().splitlines()[-1] if err_text.strip() else ""
        return ListGeneratorResult(
            error=(
                f"命令以错误退出 (exit={code}): {detail}"
                if detail
                else f"命令以错误退出 (exit={code})"
            ),
            **common,
        )
    try:
        frame, detected = parse_shell_output(out_text, single_column)
    except ListGeneratorError as exc:
        return ListGeneratorResult(error=str(exc), **common)
    return ListGeneratorResult(
        detected=detected,
        frame=_detached_table(frame),
        **common,
    )


def _remove(batch_file: Path | None) -> None:
    if batch_file is None:
        return
    try:
        batch_file.unlink(missing_ok=True)
    except OSError as exc:
        log_error(f"Temporary batch file was not removed: {batch_file}: {exc}", "ListGenerator", show_popup=False)


def _stop(process: subprocess.Popen) -> None:
    """End the Shell and everything it started."""

    try:
        if os.name == "nt":
            # cmd.exe does not pass a kill on to its children; taskkill /T does.
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
            if process.poll() is None:
                process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError, subprocess.SubprocessError):
        pass


def _abandon_output(process: subprocess.Popen) -> None:
    """Give up on the output of a stopped Shell: a process outside the
    process group survived ``_stop`` and still holds the pipes."""

    _stop(process)
    for stream in (process.stdout, process.stderr):
        try:
            stream.close()
        except OSError as exc:
            log_error(
                f"An output pipe of the Shell command was not closed: {exc}",
                "ListGenerator",
                show_popup=False,
            )
    log_error(
        "Processes still hold the output pipes after the Shell command ended",
        "ListGenerator",
        show_popup=False,
    )
    # the Shell itself is dead: reap it here rather than leave a zombie
    process.poll()


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        import locale

        return data.decode(locale.getpreferredencoding(False), errors="replace")


__all__ = [
    "DEFAULT_SINGLE_COLUMN",
    "LANGUAGES",
    "ListGeneratorError",
    "ListGeneratorResult",
    "ListGeneratorScript",
    "fill_constant_placeholders",
    "parse_shell_output",
    "edit_template",
    "remove_template",
    "run_list_generator",
    "shell_environment",
    "templates_from_list",
    "upsert_template",
]
