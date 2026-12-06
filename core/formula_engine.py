"""Vectorized evaluator for closed EasyQC Formula AST nodes."""

from __future__ import annotations

import operator as scalar_operator
import re
from dataclasses import dataclass
from typing import Final

import numpy as np
import pandas as pd

from core.custom_functions import (
    CustomFunction,
    custom_function_registry,
    normalize_result_value,
    row_error_text,
    typed_result_series,
)
from core.formula_parser import (
    FormulaError,
    FormulaNode,
    FormulaParser,
    FormulaValidationError,
    ParsedFormula,
)
from models.formula_function import (
    FORMULA_FUNCTION_ARITY,
    FORMULA_FUNCTION_CATALOG,
    FormulaFunctionSpec,
)


class FormulaEvaluationError(FormulaError):
    """Raised when strict materialization sees unresolved row errors."""


@dataclass(frozen=True, slots=True)
class FormulaEvaluation:
    """One row-aligned formula value plus explicit per-row errors."""

    values: pd.Series
    errors: pd.Series

    def __post_init__(self) -> None:
        if not isinstance(self.values, pd.Series):
            raise TypeError("公式结果必须是 Series")
        if not isinstance(self.errors, pd.Series):
            raise TypeError("公式错误必须是 Series")
        if not self.values.index.equals(self.errors.index):
            raise ValueError("公式结果与错误索引不一致")

    @property
    def has_errors(self) -> bool:
        return bool(self.errors.notna().any())

    def raise_for_errors(self, *, max_examples: int = 3) -> None:
        """Raise one bounded summary when unresolved row errors remain."""

        if type(max_examples) is not int or not 1 <= max_examples <= 10:
            raise ValueError("错误示例数量必须是 1 到 10 的整数")
        unresolved = self.errors.dropna()
        if unresolved.empty:
            return
        examples = "; ".join(
            f"索引 {index}: {message}"
            for index, message in unresolved.iloc[:max_examples].items()
        )
        raise FormulaEvaluationError(
            f"公式有 {len(unresolved)} 行无法处理（{examples}）"
        )


def _blank_errors(index: pd.Index) -> pd.Series:
    return pd.Series(pd.NA, index=index, dtype="string")


def _broadcast(value: object, index: pd.Index) -> pd.Series:
    return pd.Series([value] * len(index), index=index)


def _combine_errors(*error_series: pd.Series) -> pd.Series:
    """Keep the first row error while preserving the common index."""

    if not error_series:
        raise ValueError("至少需要一个错误序列")
    combined = _blank_errors(error_series[0].index)
    for errors in error_series:
        combined = combined.combine_first(errors.astype("string"))
    return combined


def _text_value_mask(values: pd.Series) -> pd.Series:
    """Identify actual text cells without a Python callback per row."""

    if isinstance(values.dtype, pd.StringDtype):
        return values.notna()
    if not pd.api.types.is_object_dtype(values.dtype):
        return pd.Series(False, index=values.index, dtype=bool)
    try:
        return values.str.startswith("", na=False).astype(bool)
    except (AttributeError, TypeError):
        return pd.Series(False, index=values.index, dtype=bool)


def _numeric_operand(
    operand: FormulaEvaluation,
    *,
    error_message: str,
    allow_text: bool = False,
) -> tuple[pd.Series, pd.Series]:
    """Return nullable numbers plus row errors for invalid values."""

    values = operand.values
    text_values = _text_value_mask(values)
    rejected_type = pd.Series(False, index=values.index, dtype=bool)
    if pd.api.types.is_bool_dtype(values.dtype) or pd.api.types.is_datetime64_any_dtype(
        values.dtype
    ):
        rejected_type = values.notna()

    numeric = pd.to_numeric(values, errors="coerce")
    numeric = pd.Series(numeric, index=values.index, dtype="Float64")
    invalid = values.notna() & numeric.isna()
    if not allow_text:
        invalid |= text_values
    invalid |= rejected_type

    errors = operand.errors.copy()
    errors = errors.mask(invalid & errors.isna(), error_message)
    numeric = numeric.mask(errors.notna(), pd.NA)
    return numeric, errors


def _boolean_operand(
    operand: FormulaEvaluation,
    *,
    error_message: str,
) -> tuple[pd.Series, pd.Series]:
    """Return nullable booleans with deterministic whole-column typing."""

    values = operand.values
    inferred = pd.api.types.infer_dtype(values, skipna=True)
    is_boolean = pd.api.types.is_bool_dtype(values.dtype) or inferred == "boolean"
    if is_boolean:
        boolean_values = values.astype("boolean")
        invalid = values.isna()
    else:
        boolean_values = pd.Series(
            pd.NA,
            index=values.index,
            dtype="boolean",
        )
        invalid = pd.Series(True, index=values.index, dtype=bool)

    errors = operand.errors.copy()
    errors = errors.mask(invalid & errors.isna(), error_message)
    boolean_values = boolean_values.mask(errors.notna(), pd.NA)
    return boolean_values, errors


def _string_operand(operand: FormulaEvaluation) -> tuple[pd.Series, pd.Series]:
    """Return nullable deterministic text while preserving prior row errors."""

    errors = operand.errors.copy()
    values = operand.values.astype("string").mask(errors.notna(), pd.NA)
    return values, errors


class FormulaEngine:
    """Evaluate whitelisted functions through row-aligned pandas operations."""

    _ARITY: Final = FORMULA_FUNCTION_ARITY
    _AGGREGATIONS: Final = frozenset(
        {"SUM", "AVERAGE", "MIN", "MAX", "MEDIAN", "STDEV"}
    )

    def __init__(self, parser: FormulaParser | None = None) -> None:
        self.parser = parser or FormulaParser()

    @staticmethod
    def function_catalog() -> tuple[FormulaFunctionSpec, ...]:
        """Return built-in function metadata followed by installed custom ones."""

        return FORMULA_FUNCTION_CATALOG + custom_function_registry.specs()

    def evaluate(
        self,
        frame: pd.DataFrame,
        formula: str | ParsedFormula,
    ) -> FormulaEvaluation:
        """Evaluate one formula without mutating its source DataFrame."""

        if not isinstance(frame, pd.DataFrame):
            raise TypeError("公式来源必须是 DataFrame")
        parsed = (
            self.parser.parse(formula)
            if isinstance(formula, str)
            else formula
        )
        if not isinstance(parsed, ParsedFormula):
            raise TypeError("公式必须是文本或 ParsedFormula")
        missing = [
            column
            for column in parsed.referenced_columns
            if column not in frame.columns
        ]
        if missing:
            raise FormulaValidationError(f"未知列: {missing[0]}")
        return self._evaluate_node(parsed.root, frame)

    def _evaluate_node(
        self,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        if node.kind == "literal":
            return FormulaEvaluation(
                _broadcast(node.value, frame.index),
                _blank_errors(frame.index),
            )
        if node.kind == "column":
            return FormulaEvaluation(
                frame[str(node.value)].copy(),
                _blank_errors(frame.index),
            )
        if node.kind == "unary":
            return self._evaluate_unary(node, frame)
        if node.kind == "binary":
            return self._evaluate_binary(node, frame)
        if node.kind == "call":
            return self._evaluate_call(node, frame)
        raise FormulaValidationError(f"不支持的公式节点: {node.kind}")

    def _evaluate_unary(
        self,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        operand = self._evaluate_node(node.children[0], frame)
        operator = str(node.value)
        if operator == "NOT":
            values, errors = _boolean_operand(
                operand,
                error_message="NOT 需要布尔值",
            )
            return FormulaEvaluation((~values).mask(errors.notna(), pd.NA), errors)
        if operator in {"+", "-"}:
            values, errors = _numeric_operand(
                operand,
                error_message=f"{operator} 需要数值",
            )
            result = values if operator == "+" else -values
            return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)
        raise FormulaValidationError(f"不支持的一元运算符: {operator}")

    def _evaluate_binary(
        self,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        left = self._evaluate_node(node.children[0], frame)
        right = self._evaluate_node(node.children[1], frame)
        operator = str(node.value)
        if operator in {"+", "-", "*", "/"}:
            return self._evaluate_arithmetic(operator, left, right)
        if operator in {"=", "<>", "<", "<=", ">", ">="}:
            return self._evaluate_comparison(operator, left, right)
        if operator in {"AND", "OR"}:
            return self._evaluate_logical(operator, left, right)
        errors = _combine_errors(left.errors, right.errors)
        if operator == "&":
            values = (
                left.values.astype("string").fillna("")
                + right.values.astype("string").fillna("")
            )
        else:
            raise FormulaValidationError(f"不支持的运算符: {operator}")
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _evaluate_arithmetic(
        operator: str,
        left: FormulaEvaluation,
        right: FormulaEvaluation,
    ) -> FormulaEvaluation:
        left_values, left_errors = _numeric_operand(
            left,
            error_message=f"{operator} 需要数值",
        )
        right_values, right_errors = _numeric_operand(
            right,
            error_message=f"{operator} 需要数值",
        )
        errors = _combine_errors(left_errors, right_errors)

        if operator == "+":
            values = left_values + right_values
        elif operator == "-":
            values = left_values - right_values
        elif operator == "*":
            values = left_values * right_values
        else:
            zero_divisor = right_values.eq(0).fillna(False)
            errors = errors.mask(
                zero_divisor & errors.isna(),
                "除数不能为零",
            )
            safe_divisor = right_values.mask(zero_divisor, pd.NA)
            values = left_values / safe_divisor
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _evaluate_comparison(
        operator: str,
        left: FormulaEvaluation,
        right: FormulaEvaluation,
    ) -> FormulaEvaluation:
        errors = _combine_errors(left.errors, right.errors)
        usable = errors.isna()
        left_blank = left.values.isna()
        right_blank = right.values.isna()
        both_present = usable & ~left_blank & ~right_blank
        compared_values = pd.Series(
            False,
            index=left.values.index,
            dtype=bool,
        )
        method = {
            "=": "eq",
            "<>": "eq",
            "<": "lt",
            "<=": "le",
            ">": "gt",
            ">=": "ge",
        }[operator]
        comparator = {
            "=": scalar_operator.eq,
            "<>": scalar_operator.eq,
            "<": scalar_operator.lt,
            "<=": scalar_operator.le,
            ">": scalar_operator.gt,
            ">=": scalar_operator.ge,
        }[operator]
        try:
            compared = getattr(
                left.values.loc[both_present],
                method,
            )(right.values.loc[both_present])
            compared_values.loc[both_present] = compared.fillna(False).astype(bool)
        except (TypeError, ValueError):
            positions = [
                position
                for position, present in enumerate(both_present.to_numpy())
                if bool(present)
            ]
            for position in positions:
                try:
                    scalar_result = comparator(
                        left.values.iloc[position],
                        right.values.iloc[position],
                    )
                    compared_values.iloc[position] = bool(scalar_result)
                except (TypeError, ValueError):
                    errors.iloc[position] = f"{operator} 无法比较"

        if operator in {"=", "<>"}:
            equal = compared_values
            equal.loc[usable & left_blank & right_blank] = True
            values = equal if operator == "=" else (~equal & usable)
        else:
            values = compared_values
        return FormulaEvaluation(values.mask(errors.notna(), False), errors)

    @staticmethod
    def _evaluate_logical(
        operator: str,
        left: FormulaEvaluation,
        right: FormulaEvaluation,
    ) -> FormulaEvaluation:
        left_values, left_errors = _boolean_operand(
            left,
            error_message=f"{operator} 需要布尔值",
        )
        right_values, right_errors = _boolean_operand(
            right,
            error_message=f"{operator} 需要布尔值",
        )
        errors = _combine_errors(left_errors, right_errors)
        if operator == "AND":
            values = left_values & right_values
        else:
            values = left_values | right_values
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    def _evaluate_call(
        self,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        name = str(node.value)
        arity = self._ARITY.get(name)
        custom: CustomFunction | None = None
        if arity is None:
            custom = custom_function_registry.get(name)
            if custom is None:
                raise FormulaValidationError(f"不支持的函数: {name}")
            arity = (custom.min_args, custom.max_args)
        if not arity[0] <= len(node.children) <= arity[1]:
            expected = (
                str(arity[0])
                if arity[0] == arity[1]
                else f"{arity[0]} 到 {arity[1]}"
            )
            raise FormulaValidationError(
                f"函数 {name} 参数数量必须是 {expected}"
            )
        if name == "RANDOM":
            return self._random(node, frame)
        args = [self._evaluate_node(child, frame) for child in node.children]
        if custom is not None:
            return self._custom(custom, node, args, frame.index)
        if name == "IF":
            return self._if(args)
        if name == "IFERROR":
            return self._iferror(args)
        if name == "ISBLANK":
            values = args[0].values.isna()
            return FormulaEvaluation(
                values.mask(args[0].errors.notna(), False),
                args[0].errors.copy(),
            )
        if name == "COALESCE":
            return self._coalesce(args)
        if name == "BLANK":
            return FormulaEvaluation(
                _broadcast(pd.NA, frame.index),
                _blank_errors(frame.index),
            )
        if name in {"TRIM", "UPPER", "LOWER", "LEN"}:
            return self._text_unary(name, args[0])
        if name in {"LEFT", "RIGHT", "MID"}:
            return self._text_slice(name, node, args)
        if name == "FIND":
            return self._find(node, args)
        if name in {"TEXTBEFORE", "TEXTAFTER"}:
            return self._partition(name, node, args)
        if name == "SUBSTITUTE":
            return self._substitute(node, args)
        if name in {"REGEXMATCH", "REGEXEXTRACT", "REGEXREPLACE"}:
            return self._regex(name, node, args)
        if name == "VALUE":
            values, errors = _numeric_operand(
                args[0],
                error_message="VALUE 无法转换为数值",
                allow_text=True,
            )
            return FormulaEvaluation(values, errors)
        if name == "TEXT":
            return self._text_format(args[0])
        if name in {"ABS", "ROUND"}:
            return self._numeric_function(name, node, args)
        if name in self._AGGREGATIONS:
            return self._aggregate(name, args)
        if name == "COUNT":
            return self._count_values(args)
        if name == "CONTAINS":
            return self._contains(node, args)
        if name == "SPLITPART":
            return self._splitpart(node, args)
        if name == "BETWEEN":
            return self._between(args)
        if name == "MOD":
            return self._modulo(node, args)
        if name == "INT":
            return self._truncate(args[0])
        if name == "IFS":
            return self._ifs(node, args)
        if name in {"PATHNAME", "PARENTPATH", "EXTENSION", "STEM"}:
            return self._path_function(name, args[0])
        raise FormulaValidationError(f"函数尚未实现: {name}")

    @classmethod
    def _random(
        cls,
        node: FormulaNode,
        frame: pd.DataFrame,
    ) -> FormulaEvaluation:
        """Generate one deterministic row-aligned sequence from a local RNG."""

        seed = cls._scalar_integer(
            node.children[0],
            "RANDOM",
            "seed",
            minimum=0,
        )
        if seed > 4_294_967_295:
            raise FormulaValidationError(
                "函数 RANDOM 的参数 seed 不能大于 4294967295"
            )
        values = pd.Series(
            np.random.default_rng(seed).random(len(frame)),
            index=frame.index,
            dtype="float64",
        )
        return FormulaEvaluation(values, _blank_errors(frame.index))

    @staticmethod
    def _text_format(argument: FormulaEvaluation) -> FormulaEvaluation:
        """Convert values to text; whole-number floats drop the trailing .0.

        TEXT(3.0) -> "3", TEXT(2.5) -> "2.5"; NaN stays NA (blank in, blank
        out); prior row errors propagate as NA like the other text functions.
        """

        def _format(value):
            if pd.isna(value):
                return pd.NA
            if isinstance(value, float) and value.is_integer():
                return str(int(value))
            return str(value)

        values = argument.values.map(_format).astype("string")
        errors = argument.errors.copy()
        return FormulaEvaluation(
            values.mask(errors.notna(), pd.NA), errors
        )

    @staticmethod
    def _text_unary(
        name: str,
        argument: FormulaEvaluation,
    ) -> FormulaEvaluation:
        values, errors = _string_operand(argument)
        if name == "TRIM":
            result = values.str.strip()
        elif name == "UPPER":
            result = values.str.upper()
        elif name == "LOWER":
            result = values.str.lower()
        else:
            result = values.str.len()
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _text_slice(
        cls,
        name: str,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        values, errors = _string_operand(args[0])
        if name == "MID":
            start = cls._scalar_integer(
                node.children[1],
                name,
                "start",
                minimum=1,
            )
            count = cls._scalar_integer(
                node.children[2],
                name,
                "count",
                minimum=0,
            )
            result = values.str.slice(start=start - 1, stop=start - 1 + count)
        else:
            count = cls._scalar_integer(
                node.children[1],
                name,
                "count",
                minimum=0,
            )
            if name == "LEFT":
                result = values.str.slice(stop=count)
            elif count == 0:
                result = pd.Series("", index=values.index, dtype="string")
                result = result.mask(values.isna(), pd.NA)
            else:
                result = values.str.slice(start=-count)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _find(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        find_text = cls._scalar_text(
            node.children[0],
            "FIND",
            "find_text",
            allow_empty=False,
        )
        within_text, text_errors = _string_operand(args[1])
        errors = _combine_errors(args[0].errors, text_errors)
        zero_based = within_text.str.find(find_text)
        found = zero_based.ge(0) | within_text.isna()
        errors = errors.mask(
            ~found & errors.isna(),
            "FIND 未找到文本",
        )
        positions = (zero_based + 1).astype("Int64")
        return FormulaEvaluation(
            positions.mask(errors.notna(), pd.NA),
            errors,
        )

    @classmethod
    def _partition(
        cls,
        name: str,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        delimiter = cls._scalar_text(
            node.children[1],
            name,
            "delimiter",
            allow_empty=False,
        )
        values, text_errors = _string_operand(args[0])
        errors = _combine_errors(text_errors, args[1].errors)
        if values.empty:
            return FormulaEvaluation(values.copy(), errors)
        partitions = values.str.partition(delimiter)
        found = partitions[1].eq(delimiter) | values.isna()
        errors = errors.mask(
            ~found & errors.isna(),
            f"{name} 未找到分隔符",
        )
        selected = partitions[0] if name == "TEXTBEFORE" else partitions[2]
        return FormulaEvaluation(
            selected.mask(errors.notna(), pd.NA),
            errors,
        )

    @classmethod
    def _substitute(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        old_text = cls._scalar_text(
            node.children[1],
            "SUBSTITUTE",
            "old_text",
            allow_empty=False,
        )
        new_text = cls._scalar_text(
            node.children[2],
            "SUBSTITUTE",
            "new_text",
            allow_empty=True,
        )
        values, text_errors = _string_operand(args[0])
        errors = _combine_errors(
            text_errors,
            args[1].errors,
            args[2].errors,
        )
        result = values.str.replace(old_text, new_text, regex=False)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _custom(
        function: CustomFunction,
        node: FormulaNode,
        args: list[FormulaEvaluation],
        index: pd.Index,
    ) -> FormulaEvaluation:
        """Call one user-defined Python function (row or column convention)."""

        errors = (
            _combine_errors(*(arg.errors for arg in args))
            if args
            else _blank_errors(index)
        )
        if function.mode == "column":
            call_args: list[object] = []
            for child, arg in zip(node.children, args):
                if child.kind == "literal":
                    call_args.append(child.value)
                else:
                    call_args.append(arg.values.mask(errors.notna(), pd.NA))
            try:
                raw = function.function(*call_args)
            except Exception as exc:  # noqa: BLE001 - user code
                raise FormulaValidationError(
                    f"自定义函数出错 — {row_error_text(function.name, exc)}"
                ) from exc
            if isinstance(raw, pd.DataFrame):
                raise FormulaValidationError(
                    f"自定义函数 {function.name} 必须返回一列，不能返回表格"
                )
            if isinstance(raw, pd.Series):
                if raw.index.equals(index):
                    cells = raw.to_numpy(dtype=object, na_value=None)
                elif len(raw) == len(index):
                    cells = raw.to_numpy(dtype=object, na_value=None)
                else:
                    raise FormulaValidationError(
                        f"自定义函数 {function.name} 返回了 {len(raw)} 行，表格有 {len(index)} 行"
                    )
            elif isinstance(raw, (list, tuple, np.ndarray, pd.api.extensions.ExtensionArray)):
                if len(raw) != len(index):
                    raise FormulaValidationError(
                        f"自定义函数 {function.name} 返回了 {len(raw)} 个值，表格有 {len(index)} 行"
                    )
                cells = np.asarray(raw, dtype=object)
            else:
                cells = np.full(len(index), raw, dtype=object)
            normalized = np.empty(len(index), dtype=object)
            try:
                for position, value in enumerate(cells):
                    normalized[position] = normalize_result_value(value)
            except TypeError as exc:
                raise FormulaValidationError(
                    f"自定义函数 {function.name} 的{exc}"
                ) from exc
            result = typed_result_series(normalized, index)
            return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

        columns = [
            arg.values.to_numpy(dtype=object, na_value=None) for arg in args
        ]
        error_cells = errors.to_numpy(dtype=object, na_value=None).copy()
        normalized = np.full(len(index), None, dtype=object)
        call = function.function
        for position in range(len(index)):
            if error_cells[position] is not None:
                continue
            values = [column[position] for column in columns]
            if any(
                value is None or (isinstance(value, float) and value != value)
                for value in values
            ):
                continue
            try:
                normalized[position] = normalize_result_value(call(*values))
            except Exception as exc:  # noqa: BLE001 - one row's failure
                error_cells[position] = row_error_text(function.name, exc)
        row_errors = pd.Series(
            pd.array(error_cells, dtype="string"),
            index=index,
        )
        result = typed_result_series(normalized, index)
        return FormulaEvaluation(result.mask(row_errors.notna(), pd.NA), row_errors)

    @classmethod
    def _regex(
        cls,
        name: str,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        """Regular expressions with a fixed pattern (Python ``re`` syntax)."""

        pattern_text = cls._scalar_text(
            node.children[1],
            name,
            "pattern",
            allow_empty=False,
        )
        try:
            pattern = re.compile(pattern_text)
        except re.error as exc:
            raise FormulaValidationError(
                f"函数 {name} 的正则表达式无效: {exc}"
            ) from exc
        values, text_errors = _string_operand(args[0])
        errors = _combine_errors(text_errors, *(arg.errors for arg in args[1:]))
        mask = (values.notna() & errors.isna()).to_numpy()
        texts = values.to_numpy(dtype=object, na_value=None)[mask].tolist()
        if name == "REGEXMATCH":
            matched = np.full(len(values), None, dtype=object)
            matched[mask] = [pattern.search(text) is not None for text in texts]
            result = pd.Series(pd.array(matched, dtype="boolean"), index=values.index)
            return FormulaEvaluation(result, errors)
        if name == "REGEXREPLACE":
            replacement = cls._scalar_text(
                node.children[2],
                name,
                "replacement",
                allow_empty=True,
            )
            replaced = values.to_numpy(dtype=object, na_value=None).copy()
            try:
                replaced[mask] = [pattern.sub(replacement, text) for text in texts]
            except (re.error, IndexError) as exc:
                raise FormulaValidationError(
                    f"函数 REGEXREPLACE 的替换文本无效: {exc}"
                ) from exc
            result = pd.Series(pd.array(replaced, dtype="string"), index=values.index)
            return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)
        group = 1 if pattern.groups else 0
        if len(node.children) == 3:
            group = cls._scalar_integer(
                node.children[2],
                name,
                "group",
                minimum=0,
            )
        if group > pattern.groups:
            raise FormulaValidationError(
                f"函数 REGEXEXTRACT 的参数 group 超出分组数量（共 {pattern.groups} 组）"
            )
        extracted = np.full(len(values), None, dtype=object)
        missed = np.zeros(len(values), dtype=bool)
        matches = [pattern.search(text) for text in texts]
        extracted[mask] = [None if match is None else match.group(group) for match in matches]
        missed[mask] = [match is None for match in matches]
        errors = errors.mask(pd.Series(missed, index=values.index), "REGEXEXTRACT 未匹配")
        result = pd.Series(pd.array(extracted, dtype="string"), index=values.index)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _numeric_function(
        cls,
        name: str,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        values, errors = _numeric_operand(
            args[0],
            error_message=f"{name} 需要数值",
        )
        if name == "ABS":
            result = values.abs()
        else:
            digits = cls._scalar_integer(
                node.children[1],
                "ROUND",
                "digits",
            )
            errors = _combine_errors(errors, args[1].errors)
            result = values.round(digits)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _aggregate(
        name: str,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        """Reduce nonblank numbers across columns; all-blank rows stay blank."""

        columns: list[pd.Series] = []
        error_series: list[pd.Series] = []
        for argument in args:
            values, errors = _numeric_operand(
                argument,
                error_message=f"{name} 需要数值",
            )
            columns.append(values)
            error_series.append(errors)
        errors = _combine_errors(*error_series)
        stacked = pd.concat(columns, axis=1)
        if name == "SUM":
            result = stacked.sum(axis=1, min_count=1)
        elif name == "AVERAGE":
            result = stacked.mean(axis=1)
        elif name == "MIN":
            result = stacked.min(axis=1)
        elif name == "MAX":
            result = stacked.max(axis=1)
        elif name == "MEDIAN":
            result = stacked.median(axis=1)
        else:
            result = stacked.std(axis=1, ddof=1)
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _count_values(args: list[FormulaEvaluation]) -> FormulaEvaluation:
        """Count nonblank values of any type; row errors still block the row."""

        errors = _combine_errors(
            *(argument.errors.copy() for argument in args)
        )
        stacked = pd.concat(
            [argument.values for argument in args],
            axis=1,
        )
        result = stacked.notna().sum(axis=1).astype("Int64")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _contains(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        find_text = cls._scalar_text(
            node.children[0],
            "CONTAINS",
            "find_text",
            allow_empty=False,
        )
        values, text_errors = _string_operand(args[1])
        errors = _combine_errors(args[0].errors, text_errors)
        result = values.str.contains(find_text, regex=False).astype("boolean")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _splitpart(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        delimiter = cls._scalar_text(
            node.children[1],
            "SPLITPART",
            "delimiter",
            allow_empty=False,
        )
        index = cls._scalar_integer(
            node.children[2],
            "SPLITPART",
            "index",
        )
        if index == 0:
            raise FormulaValidationError("函数 SPLITPART 的参数 index 不能为零")
        values, text_errors = _string_operand(args[0])
        errors = _combine_errors(text_errors, args[1].errors, args[2].errors)

        missing = object()

        def _pick(parts: object) -> object:
            if not isinstance(parts, list):
                return pd.NA
            segments = parts
            position = index - 1 if index > 0 else len(segments) + index
            if 0 <= position < len(segments):
                return segments[position]
            return missing

        selected = values.str.split(delimiter).map(_pick)
        out_of_range = selected.map(lambda item: item is missing)
        errors = errors.mask(
            out_of_range & errors.isna(),
            "SPLITPART 段序号超出范围",
        )
        result = selected.mask(out_of_range, pd.NA).astype("string")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _between(args: list[FormulaEvaluation]) -> FormulaEvaluation:
        operands = [
            _numeric_operand(argument, error_message="BETWEEN 需要数值")
            for argument in args
        ]
        errors = _combine_errors(*(item[1] for item in operands))
        values, lows, highs = (item[0] for item in operands)
        result = (values.ge(lows) & values.le(highs)).astype("boolean")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _modulo(
        cls,
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        values, errors = _numeric_operand(
            args[0],
            error_message="MOD 需要数值",
        )
        divisors, divisor_errors = _numeric_operand(
            args[1],
            error_message="MOD 需要数值",
        )
        errors = _combine_errors(errors, divisor_errors)
        zero_divisor = divisors.eq(0).fillna(False)
        errors = errors.mask(
            zero_divisor & errors.isna(),
            "除数不能为零",
        )
        safe_divisor = divisors.mask(zero_divisor, pd.NA)
        result = values % safe_divisor
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _truncate(argument: FormulaEvaluation) -> FormulaEvaluation:
        values, errors = _numeric_operand(
            argument,
            error_message="INT 需要数值",
        )
        result = pd.Series(np.trunc(values), index=values.index, dtype="Float64")
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _ifs(
        node: FormulaNode,
        args: list[FormulaEvaluation],
    ) -> FormulaEvaluation:
        """First-true-wins lazy selection; only consulted conditions can error."""

        if len(args) % 2 == 0:
            raise FormulaValidationError(
                "函数 IFS 的参数必须是 条件/值 成对再加一个默认值"
            )
        index = args[-1].values.index
        values = args[-1].values.astype("object").copy()
        errors = args[-1].errors.copy()
        unresolved = pd.Series(True, index=index, dtype=bool)
        for position in range(0, len(args) - 1, 2):
            condition = args[position]
            choice = args[position + 1]
            condition_values, condition_errors = _boolean_operand(
                condition,
                error_message="IFS 条件需要布尔值",
            )
            blocked = unresolved & condition_errors.notna()
            errors.loc[blocked] = condition_errors.loc[blocked]
            taken = (
                unresolved
                & ~blocked
                & condition_values.fillna(False).astype(bool)
            )
            values.loc[taken] = choice.values.astype("object").loc[taken]
            errors.loc[taken] = choice.errors.loc[taken]
            unresolved &= ~taken & ~blocked
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _path_function(
        name: str,
        argument: FormulaEvaluation,
    ) -> FormulaEvaluation:
        values, errors = _string_operand(argument)
        normalized = values.str.replace("\\", "/", regex=False)
        path_name = normalized.str.rsplit("/", n=1).str[-1]
        if name == "PATHNAME":
            result = path_name
        elif name == "PARENTPATH":
            has_parent = normalized.str.contains("/", regex=False, na=False)
            result = normalized.str.rsplit("/", n=1).str[0].where(
                has_parent,
                "",
            )
            result = result.mask(normalized.isna(), pd.NA)
        else:
            if path_name.empty:
                return FormulaEvaluation(path_name.copy(), errors)
            parts = path_name.str.rpartition(".")
            has_suffix = (
                parts[0].ne("")
                & parts[1].eq(".")
                & parts[2].ne("")
            ).fillna(False)
            if name == "EXTENSION":
                result = ("." + parts[2]).where(has_suffix, "")
                result = result.mask(path_name.isna(), pd.NA)
            else:
                result = path_name.where(~has_suffix, parts[0])
        return FormulaEvaluation(result.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _if(cls, args: list[FormulaEvaluation]) -> FormulaEvaluation:
        condition, when_true, when_false = args
        condition_values, condition_errors = _boolean_operand(
            condition,
            error_message="IF 条件需要布尔值",
        )
        mask = condition_values.fillna(False).astype(bool)
        values = when_false.values.astype("object").copy()
        values.loc[mask] = when_true.values.astype("object").loc[mask]
        selected_errors = when_false.errors.copy()
        selected_errors.loc[mask] = when_true.errors.loc[mask]
        errors = _combine_errors(condition_errors, selected_errors)
        return FormulaEvaluation(
            values.mask(errors.notna(), pd.NA),
            errors,
        )

    @staticmethod
    def _iferror(args: list[FormulaEvaluation]) -> FormulaEvaluation:
        expression, fallback = args
        use_fallback = expression.errors.notna()
        values = expression.values.astype("object").copy()
        values.loc[use_fallback] = fallback.values.astype("object").loc[
            use_fallback
        ]
        errors = _blank_errors(expression.values.index)
        errors.loc[use_fallback] = fallback.errors.loc[use_fallback]
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @staticmethod
    def _coalesce(args: list[FormulaEvaluation]) -> FormulaEvaluation:
        index = args[0].values.index
        values = _broadcast(pd.NA, index).astype("object")
        errors = _blank_errors(index)
        unresolved = pd.Series(True, index=index, dtype=bool)
        for argument in args:
            has_result = argument.errors.notna() | argument.values.notna()
            selected = unresolved & has_result
            values.loc[selected] = argument.values.astype("object").loc[selected]
            errors.loc[selected] = argument.errors.loc[selected]
            unresolved &= ~selected
        return FormulaEvaluation(values.mask(errors.notna(), pd.NA), errors)

    @classmethod
    def _scalar_integer(
        cls,
        node: FormulaNode,
        function_name: str,
        parameter_name: str,
        *,
        minimum: int | None = None,
    ) -> int:
        value = cls._fixed_literal(node)
        if type(value) is not int:
            raise FormulaValidationError(
                f"函数 {function_name} 的参数 {parameter_name} 必须是固定整数"
            )
        if minimum is not None and value < minimum:
            raise FormulaValidationError(
                f"函数 {function_name} 的参数 {parameter_name} "
                f"不能小于 {minimum}"
            )
        return value

    @staticmethod
    def _fixed_literal(node: FormulaNode) -> object:
        if node.kind == "literal":
            return node.value
        if (
            node.kind == "unary"
            and node.value in {"+", "-"}
            and len(node.children) == 1
            and node.children[0].kind == "literal"
            and type(node.children[0].value) in {int, float}
        ):
            value = node.children[0].value
            return value if node.value == "+" else -value
        return None

    @staticmethod
    def _scalar_text(
        node: FormulaNode,
        function_name: str,
        parameter_name: str,
        *,
        allow_empty: bool,
    ) -> str:
        if node.kind != "literal" or not isinstance(node.value, str):
            raise FormulaValidationError(
                f"函数 {function_name} 的参数 {parameter_name} 必须是固定文本"
            )
        if not allow_empty and not node.value:
            raise FormulaValidationError(
                f"函数 {function_name} 的参数 {parameter_name} 不能为空"
            )
        return node.value


__all__ = [
    "FormulaEngine",
    "FormulaEvaluation",
    "FormulaEvaluationError",
    "FormulaFunctionSpec",
]
