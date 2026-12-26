"""User-defined EasyQC Formula functions written in Python.

A custom function is one ``def`` with an upper-case name. Once installed in
:data:`custom_function_registry` it is accepted by :class:`FormulaParser` and
evaluated by :class:`FormulaEngine` exactly where built-in functions are.

Two calling conventions:

``row`` (default)
    The function is called once per row with plain Python values. Rows where
    any argument is empty return empty without calling the function; an
    exception marks only that row as an error (``IFERROR`` can handle it).

``column``
    The function is called once with whole columns (``pandas.Series``;
    literal arguments stay plain values) and must return one value per row
    or a single value. An exception fails the whole formula.

The code runs inside EasyQC with the full rights of Python on this computer:
this is a convenience for the person who wrote it, not a sandbox.
"""

from __future__ import annotations

import ast
import builtins
import datetime as _datetime
import math
import re
import threading
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Callable, Iterable, Mapping

import numpy as np
import pandas as pd

from models.formula_function import FORMULA_FUNCTION_NAMES, FormulaFunctionSpec


CUSTOM_FUNCTION_MODES = ("row", "column")
CUSTOM_FUNCTION_CATEGORY = "custom"
MAX_CUSTOM_FUNCTION_SOURCE = 50_000
MAX_CUSTOM_FUNCTION_ARGS = 16
MAX_ROW_ERROR_TEXT = 200
MAX_FUNCTION_NOTE = 1_000
_NAME_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")
_RESERVED_NAMES = frozenset({"AND", "OR", "NOT", "TRUE", "FALSE"})


class CustomFunctionError(ValueError):
    """A custom function definition cannot be used."""


@dataclass(frozen=True, slots=True)
class CustomFunction:
    """One compiled custom function plus the metadata the GUI shows."""

    name: str
    source: str
    mode: str
    parameters: tuple[str, ...]
    min_args: int
    max_args: int
    variadic: bool
    description: str
    function: Callable[..., Any] = field(compare=False, repr=False)
    note: str = ""

    @property
    def summary(self) -> str:
        """The text shown for this function: the note, else the docstring."""

        return self.note or self.description

    @property
    def signature(self) -> str:
        names = list(self.parameters[: self.min_args])
        names.extend(f"[{name}]" for name in self.parameters[self.min_args :])
        if self.variadic:
            names.append("…")
        return f"{self.name}({', '.join(names)})"

    def spec(self) -> FormulaFunctionSpec:
        description = self.summary or "自定义函数"
        return FormulaFunctionSpec(
            name=self.name,
            category=CUSTOM_FUNCTION_CATEGORY,
            min_args=self.min_args,
            max_args=self.max_args,
            signature=self.signature,
            description_zh=description,
            description_en=description,
            example=self.signature,
        )


@dataclass(frozen=True, slots=True)
class CustomFunctionOutline:
    """What a definition declares, read without running any of its code."""

    name: str
    source: str
    parameters: tuple[str, ...]
    min_args: int
    max_args: int
    variadic: bool
    description: str
    module: ast.Module = field(compare=False, repr=False)

    @property
    def signature(self) -> str:
        names = list(self.parameters[: self.min_args])
        names.extend(f"[{name}]" for name in self.parameters[self.min_args :])
        if self.variadic:
            names.append("…")
        return f"{self.name}({', '.join(names)})"


def outline_custom_function(source: str) -> CustomFunctionOutline:
    """Check a definition statically (no execution) and describe it."""

    if not isinstance(source, str):
        raise TypeError("自定义函数代码必须是文本")
    text = source.replace("\r\n", "\n").strip("\n")
    if not text.strip():
        raise CustomFunctionError("自定义函数代码不能为空")
    if len(text) > MAX_CUSTOM_FUNCTION_SOURCE:
        raise CustomFunctionError(
            f"自定义函数代码不能超过 {MAX_CUSTOM_FUNCTION_SOURCE:,} 个字符"
        )
    try:
        module = ast.parse(text, filename="<custom-function>", mode="exec")
    except SyntaxError as exc:
        raise CustomFunctionError(
            f"Python 语法错误（第 {exc.lineno} 行）: {exc.msg}"
        ) from exc
    candidates = [
        node
        for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and _NAME_PATTERN.match(node.name)
    ]
    if not candidates:
        raise CustomFunctionError(
            "没有找到函数：需要一个用大写字母命名的 def，例如 def SITE(text):"
        )
    if len(candidates) > 1:
        names = "、".join(node.name for node in candidates)
        raise CustomFunctionError(
            f"只能有一个大写名称的函数（找到 {names}）；辅助函数请用小写名称"
        )
    node = candidates[0]
    if isinstance(node, ast.AsyncFunctionDef):
        raise CustomFunctionError("不支持 async def")
    name = node.name
    if name in _RESERVED_NAMES or name in FORMULA_FUNCTION_NAMES:
        raise CustomFunctionError(f"{name} 与内置函数或关键字重名，请换一个名称")
    arguments = node.args
    if arguments.kwonlyargs and any(
        default is None for default in arguments.kw_defaults
    ):
        raise CustomFunctionError("不支持没有默认值的仅限关键字参数")
    if arguments.kwarg is not None:
        raise CustomFunctionError("不支持 **kwargs 参数")
    positional = [*arguments.posonlyargs, *arguments.args]
    if len(positional) > MAX_CUSTOM_FUNCTION_ARGS:
        raise CustomFunctionError(
            f"参数不能超过 {MAX_CUSTOM_FUNCTION_ARGS} 个"
        )
    variadic = arguments.vararg is not None
    description = (ast.get_docstring(node) or "").strip()
    description = description.split("\n\n", 1)[0].replace("\n", " ").strip()[:300]
    return CustomFunctionOutline(
        name=name,
        source=text,
        parameters=tuple(arg.arg for arg in positional),
        min_args=len(positional) - len(arguments.defaults),
        max_args=MAX_CUSTOM_FUNCTION_ARGS if variadic else len(positional),
        variadic=variadic,
        description=description,
        module=module,
    )


def normalize_function_note(note: object) -> str:
    """Return a stripped note or raise CustomFunctionError."""

    if note is None:
        return ""
    if not isinstance(note, str):
        raise CustomFunctionError("备注必须是文本")
    text = note.replace("\r\n", "\n").strip()
    if len(text) > MAX_FUNCTION_NOTE:
        raise CustomFunctionError(f"备注不能超过 {MAX_FUNCTION_NOTE:,} 个字符")
    return text


def compile_custom_function(
    source: str,
    *,
    mode: str = "row",
    note: str = "",
) -> CustomFunction:
    """Validate and execute one definition; return the compiled function."""

    if mode not in CUSTOM_FUNCTION_MODES:
        raise CustomFunctionError(f"未知的计算方式: {mode}")
    note = normalize_function_note(note)
    outline = outline_custom_function(source)
    name = outline.name
    namespace: dict[str, Any] = {
        "__builtins__": builtins,
        "__name__": f"easyqc_custom_{name.lower()}",
        "re": re,
        "math": math,
        "np": np,
        "pd": pd,
    }
    try:
        code = compile(outline.module, f"<custom-function {name}>", "exec")
        exec(code, namespace)  # noqa: S102 - the user's own definition
    except Exception as exc:  # noqa: BLE001 - report any definition error
        raise CustomFunctionError(
            f"定义 {name} 时出错: {type(exc).__name__}: {exc}"
        ) from exc
    function = namespace.get(name)
    if not callable(function):
        raise CustomFunctionError(f"{name} 不是可调用的函数")
    return CustomFunction(
        name=name,
        source=outline.source,
        mode=mode,
        parameters=outline.parameters,
        min_args=outline.min_args,
        max_args=outline.max_args,
        variadic=outline.variadic,
        description=outline.description,
        function=function,
        note=note,
    )


class CustomFunctionRegistry:
    """Process-wide set of installed custom functions (immutable snapshots)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._functions: Mapping[str, CustomFunction] = MappingProxyType({})
        self._builtin_notes: Mapping[str, str] = MappingProxyType({})
        self._version = 0

    @property
    def version(self) -> int:
        """Increases on every install; lets callers drop cached results."""

        return self._version

    def install(
        self,
        functions: Iterable[CustomFunction],
        builtin_notes: Mapping[str, str] | None = None,
    ) -> None:
        notes = {
            str(name): str(text)
            for name, text in dict(builtin_notes or {}).items()
            if name in FORMULA_FUNCTION_NAMES and str(text).strip()
        }
        mapping: dict[str, CustomFunction] = {}
        for function in functions:
            if not isinstance(function, CustomFunction):
                raise TypeError("只能安装 CustomFunction")
            if function.name in mapping:
                raise CustomFunctionError(f"自定义函数重名: {function.name}")
            mapping[function.name] = function
        with self._lock:
            self._functions = MappingProxyType(mapping)
            self._builtin_notes = MappingProxyType(notes)
            self._version += 1

    def clear(self) -> None:
        self.install(())

    def get(self, name: str) -> CustomFunction | None:
        return self._functions.get(name)

    def builtin_note(self, name: str) -> str:
        """Return the user's note on one built-in function ("" if none)."""

        return self._builtin_notes.get(name, "")

    def names(self) -> frozenset[str]:
        return frozenset(self._functions)

    def functions(self) -> tuple[CustomFunction, ...]:
        snapshot = self._functions
        return tuple(snapshot[name] for name in sorted(snapshot))

    def specs(self) -> tuple[FormulaFunctionSpec, ...]:
        return tuple(function.spec() for function in self.functions())


custom_function_registry = CustomFunctionRegistry()


# ---- evaluation helpers (used by FormulaEngine) -------------------------


def _is_missing(value: Any) -> bool:
    if value is None or value is pd.NA or value is pd.NaT:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    return False


def normalize_result_value(value: Any) -> Any:
    """Convert one returned value to a table cell value or raise TypeError."""

    if _is_missing(value):
        return None
    if isinstance(value, np.generic):
        value = value.item()
        if _is_missing(value):
            return None
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (pd.Timestamp, _datetime.date, _datetime.datetime)):
        return value
    raise TypeError(f"返回值类型不支持: {type(value).__name__}")


def typed_result_series(values: np.ndarray, index: pd.Index) -> pd.Series:
    """Choose one nullable dtype for normalized result cells."""

    present = [value for value in values if value is not None]
    if not present:
        return pd.Series(pd.array([None] * len(values), dtype="string"), index=index)
    if all(isinstance(value, bool) for value in present):
        return pd.Series(pd.array(values, dtype="boolean"), index=index)
    if all(
        isinstance(value, int) and not isinstance(value, bool)
        and -(2**63) <= value < 2**63
        for value in present
    ):
        return pd.Series(pd.array(values, dtype="Int64"), index=index)
    if all(
        isinstance(value, (int, float)) and not isinstance(value, bool)
        for value in present
    ):
        floats = [None if value is None else float(value) for value in values]
        return pd.Series(pd.array(floats, dtype="Float64"), index=index)
    if all(isinstance(value, str) for value in present):
        return pd.Series(pd.array(values, dtype="string"), index=index)
    return pd.Series(values, index=index, dtype=object)


def row_error_text(name: str, exc: BaseException) -> str:
    text = f"{name}: {type(exc).__name__}: {exc}".strip()
    if len(text) > MAX_ROW_ERROR_TEXT:
        text = text[: MAX_ROW_ERROR_TEXT - 1] + "…"
    return text


__all__ = [
    "CUSTOM_FUNCTION_CATEGORY",
    "CUSTOM_FUNCTION_MODES",
    "CustomFunction",
    "CustomFunctionError",
    "CustomFunctionOutline",
    "CustomFunctionRegistry",
    "compile_custom_function",
    "custom_function_registry",
    "normalize_function_note",
    "normalize_result_value",
    "outline_custom_function",
    "row_error_text",
    "typed_result_series",
]
