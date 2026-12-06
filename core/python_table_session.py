"""Run a Python script over a detached copy of a table ("新增列 › Python").

Each run starts from a fresh copy of the table, so the code that produced a
result is exactly the code that is recorded. The script sees ``df`` (the copy),
``pd``, ``np``, ``re``, ``math``, ``const`` (project constants) and every
installed custom formula function by name.

This is a convenience for the person running it, not a sandbox: the code has
the full rights of the EasyQC process. What may be *applied* afterwards is
limited per table by :class:`PythonTableRules` and checked here:

* master list — add columns and change existing ones; rows and ``easyqcid``
  stay (row order may change, rows are re-aligned by ``easyqcid``); columns
  cannot be deleted; rating result columns are read-only and never written;
* import draft — anything, as long as ``df`` is still a table;
* results view — add columns only; rows stay.
"""

from __future__ import annotations

import ast
import io
import math
import re
import sys
import threading
import time
import traceback
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from typing import Any, Mapping

import numpy as np
import pandas as pd

from core.custom_functions import custom_function_registry


SOURCE_NAME = "<easyqc-python>"
MAX_OUTPUT_CHARS = 100_000
MAX_CODE_CHARS = 100_000
IDENTITY_COLUMN = "easyqcid"


class PythonTableRuleError(ValueError):
    """The resulting ``df`` cannot be applied to this table."""


class PythonRunCancelled(BaseException):
    """Raised inside user code when the user presses Stop."""


@dataclass(frozen=True, slots=True)
class PythonTableRules:
    """What a run may change in one kind of table."""

    keep_rows: bool = True
    allow_modify: bool = True
    allow_drop_columns: bool = False
    readonly_columns: frozenset[str] = frozenset()

    @classmethod
    def master(cls, readonly_columns: frozenset[str] = frozenset()) -> "PythonTableRules":
        return cls(True, True, False, frozenset(readonly_columns))

    @classmethod
    def draft(cls) -> "PythonTableRules":
        return cls(False, True, True, frozenset())

    @classmethod
    def results(cls) -> "PythonTableRules":
        return cls(True, False, False, frozenset())


@dataclass(frozen=True, slots=True)
class PythonTableChanges:
    """Column/row difference between the result and the source table."""

    added: tuple[str, ...] = ()
    modified: tuple[tuple[str, int], ...] = ()
    dropped: tuple[str, ...] = ()
    rows_before: int = 0
    rows_after: int = 0
    reordered_columns: bool = False

    @property
    def modified_names(self) -> tuple[str, ...]:
        return tuple(name for name, _count in self.modified)

    @property
    def empty(self) -> bool:
        return (
            not self.added
            and not self.modified
            and not self.dropped
            and self.rows_before == self.rows_after
            and not self.reordered_columns
        )


@dataclass(frozen=True, slots=True)
class PythonRunOutcome:
    """Captured console output of one run."""

    code: str
    output: str
    value: str
    error: str
    cancelled: bool
    elapsed: float
    output_truncated: bool = False

    @property
    def ok(self) -> bool:
        return not self.error and not self.cancelled


@dataclass(frozen=True, slots=True)
class PythonScriptResult:
    """A run plus, when it succeeded and obeys the rules, what to apply."""

    outcome: PythonRunOutcome
    changes: PythonTableChanges | None = None
    rule_error: str = ""
    frame: pd.DataFrame | None = field(default=None, compare=False, repr=False)

    @property
    def applicable(self) -> bool:
        return (
            self.outcome.ok
            and not self.rule_error
            and self.frame is not None
            and self.changes is not None
            and not self.changes.empty
        )


class _BoundedBuffer(io.StringIO):
    def __init__(self, limit: int) -> None:
        super().__init__()
        self._limit = limit
        self.truncated = False

    def write(self, text: str) -> int:  # type: ignore[override]
        remaining = self._limit - self.tell()
        if remaining <= 0:
            self.truncated = True
            return len(text)
        if len(text) > remaining:
            self.truncated = True
            super().write(text[:remaining])
            return len(text)
        return super().write(text)


def run_python_script(
    frame: pd.DataFrame,
    code: str,
    *,
    rules: PythonTableRules,
    constants: Mapping[str, Any] | None = None,
    cancel_event: threading.Event | None = None,
) -> PythonScriptResult:
    """Run ``code`` on a copy of ``frame`` and check the result against ``rules``."""

    if not isinstance(frame, pd.DataFrame):
        raise TypeError("frame must be a DataFrame")
    if not isinstance(code, str):
        raise TypeError("code must be text")
    original = frame.copy(deep=True).reset_index(drop=True)
    if IDENTITY_COLUMN in original.columns:
        original[IDENTITY_COLUMN] = original[IDENTITY_COLUMN].astype("string")
    namespace: dict[str, Any] = {
        "__name__": "__easyqc_python__",
        "df": original.copy(deep=True),
        "pd": pd,
        "np": np,
        "re": re,
        "math": math,
        "const": dict(constants or {}),
    }
    for function in custom_function_registry.functions():
        namespace.setdefault(function.name, function.function)
    outcome = _execute(code, namespace, cancel_event)
    if not outcome.ok:
        return PythonScriptResult(outcome)
    try:
        candidate, changes = _candidate(original, namespace.get("df"), rules)
    except PythonTableRuleError as exc:
        return PythonScriptResult(outcome, rule_error=str(exc))
    return PythonScriptResult(outcome, changes=changes, frame=candidate)


def _execute(
    code: str,
    namespace: dict[str, Any],
    cancel_event: threading.Event | None,
) -> PythonRunOutcome:
    source = code.strip("\n")
    if len(source) > MAX_CODE_CHARS:
        raise ValueError(f"代码不能超过 {MAX_CODE_CHARS:,} 个字符")
    if not source.strip():
        return PythonRunOutcome(code, "", "", "代码为空", False, 0.0)
    started = time.perf_counter()
    try:
        module = ast.parse(source, filename=SOURCE_NAME, mode="exec")
    except SyntaxError:
        return PythonRunOutcome(
            code, "", "", traceback.format_exc(limit=0).rstrip(), False,
            time.perf_counter() - started,
        )
    tail: ast.Expression | None = None
    if module.body and isinstance(module.body[-1], ast.Expr):
        tail = ast.Expression(module.body.pop().value)
    body_code = compile(module, SOURCE_NAME, "exec")
    tail_code = compile(tail, SOURCE_NAME, "eval") if tail is not None else None
    buffer = _BoundedBuffer(MAX_OUTPUT_CHARS)
    value = ""
    error = ""
    cancelled = False
    tracer = _cancel_tracer(cancel_event)
    previous_trace = sys.gettrace()
    try:
        with redirect_stdout(buffer), redirect_stderr(buffer):
            if tracer is not None:
                sys.settrace(tracer)
            try:
                exec(body_code, namespace)  # noqa: S102 - user script
                if tail_code is not None:
                    result = eval(tail_code, namespace)  # noqa: S307
                    if result is not None:
                        value = _display_repr(result)
            finally:
                if tracer is not None:
                    sys.settrace(previous_trace)
    except (PythonRunCancelled, KeyboardInterrupt):
        cancelled = True
    except BaseException:  # noqa: BLE001 - report every user error
        error = _user_traceback()
    if len(value) > MAX_OUTPUT_CHARS:
        value = value[:MAX_OUTPUT_CHARS]
        buffer.truncated = True
    return PythonRunOutcome(
        code=code,
        output=buffer.getvalue(),
        value=value,
        error=error,
        cancelled=cancelled,
        elapsed=time.perf_counter() - started,
        output_truncated=buffer.truncated,
    )


def _candidate(
    original: pd.DataFrame,
    result: object,
    rules: PythonTableRules,
) -> tuple[pd.DataFrame, PythonTableChanges]:
    if not isinstance(result, pd.DataFrame):
        raise PythonTableRuleError("变量 df 必须仍是 pandas DataFrame")
    if result.columns.has_duplicates:
        duplicated = sorted({str(c) for c in result.columns[result.columns.duplicated()]})
        raise PythonTableRuleError(f"df 有重复列名: {', '.join(duplicated)}")
    bad_names = [repr(c) for c in result.columns if not isinstance(c, str) or not c.strip()]
    if bad_names:
        raise PythonTableRuleError(f"列名必须是非空文本: {', '.join(bad_names)}")
    frame = result.reset_index(drop=True)
    added = tuple(c for c in frame.columns if c not in original.columns)
    dropped = tuple(c for c in original.columns if c not in frame.columns)
    dotted = [c for c in added if "." in c]
    if dotted and rules.keep_rows:
        raise PythonTableRuleError(
            "新列名不能包含点号(.)；点号保留给评分结果列: " + ", ".join(dotted)
        )

    if rules.keep_rows:
        if IDENTITY_COLUMN in original.columns:
            if IDENTITY_COLUMN not in frame.columns:
                raise PythonTableRuleError("df 缺少 easyqcid 列；不能删除或改名 easyqcid")
            frame = _align_rows(original, frame)
        elif len(frame) != len(original):
            raise PythonTableRuleError(
                f"不能增加或删除行（原有 {len(original)} 行，df 现在 {len(frame)} 行）"
            )
    if dropped and not rules.allow_drop_columns:
        raise PythonTableRuleError(
            "这里不能删除或改名已有列："
            + ", ".join(dropped)
            + "（删除列请用工具栏“删除列”，改名请用“重命名列”）"
        )

    comparable = rules.keep_rows or len(frame) == len(original)
    modified: list[tuple[str, int]] = []
    if comparable:
        for column in original.columns:
            if column not in frame.columns or column == IDENTITY_COLUMN and rules.keep_rows:
                continue
            count = _changed_cells(original[column], frame[column])
            if count or original[column].dtype != frame[column].dtype:
                modified.append((column, count))
    readonly_changed = [name for name, _ in modified if name in rules.readonly_columns]
    if readonly_changed:
        raise PythonTableRuleError(
            "评分结果列只读，不能修改：" + ", ".join(readonly_changed)
        )
    if modified and not rules.allow_modify:
        raise PythonTableRuleError(
            "这里只能增加新列，不能修改已有列：" + ", ".join(name for name, _ in modified)
        )

    if rules.keep_rows:
        base = original.drop(columns=list(rules.readonly_columns & set(original.columns)))
        candidate = base.copy(deep=True)
        for name, _count in modified:
            candidate[name] = frame[name].to_numpy(copy=True)
            if frame[name].dtype != candidate[name].dtype:
                candidate[name] = candidate[name].astype(frame[name].dtype)
        for name in added:
            candidate[name] = frame[name].to_numpy(copy=True)
            if frame[name].dtype != candidate[name].dtype:
                candidate[name] = candidate[name].astype(frame[name].dtype)
        reordered = False
    else:
        candidate = frame.copy(deep=True)
        kept = [c for c in frame.columns if c in original.columns]
        reordered = kept != [c for c in original.columns if c in frame.columns]
    changes = PythonTableChanges(
        added=added,
        modified=tuple(modified),
        dropped=dropped,
        rows_before=len(original),
        rows_after=len(candidate),
        reordered_columns=reordered,
    )
    return candidate, changes


def _align_rows(original: pd.DataFrame, frame: pd.DataFrame) -> pd.DataFrame:
    identities = frame[IDENTITY_COLUMN].astype("string").tolist()
    baseline = original[IDENTITY_COLUMN].tolist()
    if identities == baseline:
        return frame
    if (
        len(identities) != len(baseline)
        or len(set(identities)) != len(identities)
        or set(identities) != set(baseline)
    ):
        raise PythonTableRuleError(
            "这里不能增加或删除行，也不能修改 easyqcid "
            f"（原有 {len(baseline)} 行，df 现在 {len(identities)} 行）"
        )
    return frame.set_axis(identities, axis=0).loc[baseline].reset_index(drop=True)


def _cancel_tracer(cancel_event: threading.Event | None):
    if cancel_event is None:
        return None

    def local(frame, event, arg):  # noqa: ARG001
        if cancel_event.is_set():
            raise PythonRunCancelled()
        return local

    def global_trace(frame, event, arg):  # noqa: ARG001
        if cancel_event.is_set():
            raise PythonRunCancelled()
        if frame.f_code.co_filename == SOURCE_NAME:
            return local
        return None

    return global_trace


def _user_traceback() -> str:
    kind, value, tb = sys.exc_info()
    frames = [
        frame
        for frame in traceback.extract_tb(tb)
        if frame.filename == SOURCE_NAME or frame.filename.startswith("<自定义函数")
    ]
    lines = []
    if frames:
        lines.append("Traceback (most recent call last):\n")
        lines.extend(traceback.format_list(frames))
    lines.extend(traceback.format_exception_only(kind, value))
    return "".join(lines).rstrip()


def _display_repr(value: Any) -> str:
    with pd.option_context(
        "display.max_rows", 60,
        "display.max_columns", 30,
        "display.width", 160,
    ):
        try:
            return repr(value)
        except Exception as exc:  # noqa: BLE001
            return f"<repr failed: {type(exc).__name__}: {exc}>"


def _changed_cells(before: pd.Series, after: pd.Series) -> int:
    left = before.to_numpy(dtype=object, na_value=None)
    right = after.to_numpy(dtype=object, na_value=None)
    count = 0
    for old, new in zip(left, right):
        old_missing = old is None or (isinstance(old, float) and math.isnan(old))
        new_missing = new is None or (isinstance(new, float) and math.isnan(new))
        if old_missing and new_missing:
            continue
        if old_missing != new_missing:
            count += 1
            continue
        try:
            same = bool(old == new)
        except Exception:  # noqa: BLE001 - exotic objects
            same = old is new
        if not same:
            count += 1
    return count


__all__ = [
    "PythonRunCancelled",
    "PythonRunOutcome",
    "PythonScriptResult",
    "PythonTableChanges",
    "PythonTableRuleError",
    "PythonTableRules",
    "run_python_script",
]
