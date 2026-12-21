"""Hover help for formula functions: what each argument is, plus a worked example.

Each built-in function has a one-row example (column values and a formula).
The result shown to the user is computed by :class:`core.formula_engine.FormulaEngine`
when the help is built, so an example can never disagree with what the
function really does; ``tests/test_gui_qt/test_formula_hover_help.py``
evaluates every example.
"""

from __future__ import annotations

import html
import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Mapping

import pandas as pd

from core.custom_functions import CUSTOM_FUNCTION_CATEGORY, custom_function_registry
from core.formula_engine import FormulaEngine
from models.formula_function import FormulaFunctionSpec


@dataclass(frozen=True, slots=True)
class WorkedExample:
    """One row of column values and a formula evaluated on that row."""

    row: tuple[tuple[str, Any], ...]
    formula: str


def _example(formula: str, **row: Any) -> WorkedExample:
    return WorkedExample(tuple(row.items()), formula)


# Argument explanations: the Chinese half is under "zh_CN", the English half
# under "en" (the English-coverage test skips "zh_CN" values).
FUNCTION_ARGUMENTS: Mapping[str, Mapping[str, str]] = {
    "ABS": {
        "zh_CN": "number：一个数值，通常是一列，如 [change]。",
        "en": "number: a number, usually a column such as [change].",
    },
    "AVERAGE": {
        "zh_CN": "value, …：1 到 16 个数值或列，用逗号分开；空格跳过，不算 0；有文本时该行报错。",
        "en": "value, …: 1 to 16 numbers or columns separated by commas; blanks are skipped (not counted as 0); text is a row error.",
    },
    "BETWEEN": {
        "zh_CN": "value：要检查的数值；low、high：下限和上限，两端都算在内。value 为空时结果为空。",
        "en": "value: the number to check; low, high: the lower and upper bounds, both included. A blank value gives a blank result.",
    },
    "BLANK": {
        "zh_CN": "没有参数，括号里不填。常放在 IF 里，表示“这时留空”。",
        "en": "No arguments; leave the brackets empty. Often used inside IF to mean “leave it blank here”.",
    },
    "COALESCE": {
        "zh_CN": "value, …：几个候选值，从左往右取第一个不为空的。空文本 \"\" 不算空，会被取到。",
        "en": "value, …: candidates; the first one that is not blank, from left to right, is returned. Empty text \"\" is not blank and is returned.",
    },
    "CONTAINS": {
        "zh_CN": "find_text：要找的文字（写在前面）；within_text：在哪里找，通常是一列。区分大小写。",
        "en": "find_text: the text to look for (comes first); within_text: where to look, usually a column. Case-sensitive.",
    },
    "COUNT": {
        "zh_CN": "value, …：1 到 16 个值或列；数一数其中有几个不为空，文本也算。",
        "en": "value, …: 1 to 16 values or columns; counts how many are not blank, text included.",
    },
    "EXTENSION": {
        "zh_CN": "path：路径文本，通常是一列。只取最后一个扩展名（含点）；没有扩展名时得到空文本。只处理文字，不检查文件是否存在。",
        "en": "path: path text, usually a column. Only the last suffix is returned (with its dot); no suffix gives empty text. Works on the text only and does not check that the file exists.",
    },
    "FIND": {
        "zh_CN": "find_text：要找的文字；within_text：在哪里找。返回第一次出现的位置，从 1 数起；区分大小写；找不到时该行报错，可用 IFERROR 处理。",
        "en": "find_text: the text to look for; within_text: where to look. Returns the position of the first occurrence, counting from 1; case-sensitive; not found is a row error, which IFERROR can handle.",
    },
    "IF": {
        "zh_CN": "condition：条件，用 = <> < <= > >= 比较，可用 AND、OR、NOT 组合；when_true：条件成立时的值；when_false：不成立时的值。条件中的值为空时按不成立处理；文本比较区分大小写。",
        "en": "condition: compare with = <> < <= > >=, and combine with AND, OR, NOT; when_true: the value when it holds; when_false: the value otherwise. A blank in the condition counts as not holding; text comparison is case-sensitive.",
    },
    "IFERROR": {
        "zh_CN": "expression：可能出错的计算，如 VALUE([raw])；fallback：出错的行改用这个值。没出错的行不受影响；空值不算错误。",
        "en": "expression: a calculation that may fail, such as VALUE([raw]); fallback: the value used on rows where it fails. Rows without an error are unchanged; a blank is not an error.",
    },
    "IFS": {
        "zh_CN": "condition, value：一对一对写，可写多对，按顺序检查，第一个成立的条件对应的值就是结果；default：最后单独一个值，都不成立时使用。",
        "en": "condition, value: written in pairs, as many as needed, checked in order; the value of the first condition that holds is the result. default: one final value used when none holds.",
    },
    "INT": {
        "zh_CN": "number：一个数值。去掉小数部分（向零取整），不是四舍五入：1.9 得 1，-1.9 得 -1。",
        "en": "number: a number. Drops the fractional part (toward zero), it does not round: 1.9 gives 1, -1.9 gives -1.",
    },
    "ISBLANK": {
        "zh_CN": "value：要检查的值，通常是一列。为空时得 TRUE；空文本 \"\" 和只有空格的文本不算空。",
        "en": "value: the value to check, usually a column. TRUE when blank; empty text \"\" and text of spaces are not blank.",
    },
    "LEFT": {
        "zh_CN": "text：原文本，通常是一列；count：从左边取几个字符。文本不够长时取全部。",
        "en": "text: the original text, usually a column; count: how many characters to take from the left. Shorter text is returned whole.",
    },
    "LEN": {
        "zh_CN": "text：要数的文本。一个汉字、一个字母、一个空格都算 1 个字符；空值得空。",
        "en": "text: the text to count. A Chinese character, a letter and a space each count as 1; a blank gives a blank.",
    },
    "LOWER": {
        "zh_CN": "text：要转换的文本；只改英文字母，其他字符不变。",
        "en": "text: the text to convert; only letters change, other characters stay.",
    },
    "MAX": {
        "zh_CN": "value, …：1 到 16 个数值或列；空值跳过，都为空时结果为空。",
        "en": "value, …: 1 to 16 numbers or columns; blanks are skipped, and the result is blank when all are blank.",
    },
    "MEDIAN": {
        "zh_CN": "value, …：1 到 16 个数值或列；空值跳过；个数为偶数时取中间两个的平均。",
        "en": "value, …: 1 to 16 numbers or columns; blanks are skipped; with an even count the two middle values are averaged.",
    },
    "MID": {
        "zh_CN": "text：原文本；start：从第几个字符开始，从 1 数起；count：取几个字符。",
        "en": "text: the original text; start: the character to start at, counting from 1; count: how many characters to take.",
    },
    "MIN": {
        "zh_CN": "value, …：1 到 16 个数值或列；空值跳过，都为空时结果为空。常用来取几位评分员中最差的分。",
        "en": "value, …: 1 to 16 numbers or columns; blanks are skipped, and the result is blank when all are blank. Often used for the worst score across raters.",
    },
    "MOD": {
        "zh_CN": "number：被除数；divisor：除数。结果的正负号跟除数相同；除数为 0 时该行报错。常用来分奇偶：MOD(x, 2) 为 0 是偶数。",
        "en": "number: the dividend; divisor: the divisor. The result takes the divisor's sign; a zero divisor is a row error. Handy for odd/even: MOD(x, 2) is 0 for even numbers.",
    },
    "PARENTPATH": {
        "zh_CN": "path：路径文本。去掉最后一项，留下所在文件夹；/ 和 \\ 都认，结果统一用 /。只有一项时得到空文本。",
        "en": "path: path text. Removes the last part and leaves its folder; both / and \\ are accepted, and the result uses /. A path with one part gives empty text.",
    },
    "PATHNAME": {
        "zh_CN": "path：路径文本。取最后一项，即文件名或最后一层文件夹名；/ 和 \\ 都认。",
        "en": "path: path text. Returns the last part, i.e. the file name or the last folder name; both / and \\ are accepted.",
    },
    "RANDOM": {
        "zh_CN": "seed：一个整数种子。每行得到一个 0 到 1 之间的数，各行不同；同一个种子每次算出的结果都一样，便于复现。常用来随机抽查：把新列命名为 random，再筛选 random 小于 0.1，约得到 10% 的行。",
        "en": "seed: an integer seed. Each row gets a number between 0 and 1, different from row to row; the same seed always gives the same numbers, so the draw can be reproduced. Handy for random spot checks: name the new column random, then filter random less than 0.1 for about 10% of the rows.",
    },
    "REGEXEXTRACT": {
        "zh_CN": "text：原文本；pattern：正则表达式，用括号标出要取的部分；group（可选）：取第几组，0 是整个匹配。默认有括号取第 1 组、没括号取整个匹配。没匹配到时该行报错，可用 IFERROR 处理。",
        "en": "text: the original text; pattern: a regular expression, with brackets around the part to take; group (optional): which group to return, 0 for the whole match. By default the first group, or the whole match when there are no brackets. No match is a row error, which IFERROR can handle.",
    },
    "REGEXMATCH": {
        "zh_CN": "text：原文本；pattern：正则表达式。文本中任意位置能匹配就得 TRUE；要从头匹配用 ^，到结尾用 $；开头写 (?i) 可不区分大小写。",
        "en": "text: the original text; pattern: a regular expression. TRUE when it matches anywhere in the text; use ^ to anchor at the start and $ at the end; start with (?i) to ignore case.",
    },
    "REGEXREPLACE": {
        "zh_CN": "text：原文本；pattern：正则表达式；replacement：替换成的文本，可用 \\1 引用第 1 组，写 \"\" 表示删掉。所有匹配处都会替换。",
        "en": "text: the original text; pattern: a regular expression; replacement: the new text, which can insert group 1 with \\1; \"\" deletes the match. Every match is replaced.",
    },
    "RIGHT": {
        "zh_CN": "text：原文本；count：从右边取几个字符。文本不够长时取全部。",
        "en": "text: the original text; count: how many characters to take from the right. Shorter text is returned whole.",
    },
    "ROUND": {
        "zh_CN": "number：要舍入的数值；digits：保留几位小数，0 表示取整。正好是 5 时舍入到偶数（2.5 得 2，3.5 得 4），不是一律进位。",
        "en": "number: the number to round; digits: how many decimal places to keep, 0 for a whole number. An exact half rounds to the even neighbour (2.5 gives 2, 3.5 gives 4), not always up.",
    },
    "SPLITPART": {
        "zh_CN": "text：原文本；delimiter：分隔符，如 \"_\"；index：取第几段，1 是第一段，-1 是最后一段。段数不够时该行报错；文本里没有分隔符时整段算第 1 段。",
        "en": "text: the original text; delimiter: the separator, such as \"_\"; index: which part, 1 for the first and -1 for the last. Too few parts is a row error; text without the delimiter is one part.",
    },
    "STDEV": {
        "zh_CN": "value, …：1 到 16 个数值或列；算样本标准差（除以 n−1），可看几位评分员分歧大小；非空值少于 2 个时结果为空。",
        "en": "value, …: 1 to 16 numbers or columns; the sample standard deviation (divides by n−1), e.g. how much raters disagree; blank with fewer than 2 nonblank values.",
    },
    "STEM": {
        "zh_CN": "path：路径文本。取最后一项并去掉最后一个扩展名；T1w.nii.gz 只去掉 .gz，要去掉两个可再套一层 STEM。",
        "en": "path: path text. Takes the last part and removes its last suffix; T1w.nii.gz loses only .gz, so wrap it in STEM twice to remove both.",
    },
    "SUBSTITUTE": {
        "zh_CN": "text：原文本；old_text：要换掉的文字；new_text：换成的文字，写 \"\" 表示删掉。按原样查找（不是正则），区分大小写，所有出现处都换。",
        "en": "text: the original text; old_text: the text to replace; new_text: the replacement, \"\" to delete it. Matched literally (not a regular expression), case-sensitive, every occurrence.",
    },
    "SUM": {
        "zh_CN": "value, …：1 到 16 个数值或列；空值跳过，不算 0；都为空时结果为空。",
        "en": "value, …: 1 to 16 numbers or columns; blanks are skipped, not counted as 0; blank when all are blank.",
    },
    "TEXT": {
        "zh_CN": "value：任意值。转成文本，常在用 & 拼接前使用；整数不带 .0（3.0 得 \"3\"）；空值仍为空。",
        "en": "value: any value. Converts it to text, often before joining with &; whole numbers lose the .0 (3.0 gives \"3\"); blanks stay blank.",
    },
    "TEXTAFTER": {
        "zh_CN": "text：原文本；delimiter：分隔符。取第一个分隔符之后的全部文字；文本里没有分隔符时该行报错。",
        "en": "text: the original text; delimiter: the separator. Returns everything after the first separator; text without it is a row error.",
    },
    "TEXTBEFORE": {
        "zh_CN": "text：原文本；delimiter：分隔符。取第一个分隔符之前的文字；文本里没有分隔符时该行报错。",
        "en": "text: the original text; delimiter: the separator. Returns the text before the first separator; text without it is a row error.",
    },
    "TRIM": {
        "zh_CN": "text：原文本。只去掉开头和结尾的空格、制表符和换行，中间的空格保留。",
        "en": "text: the original text. Removes spaces, tabs and line breaks at the start and end only; spaces in the middle stay.",
    },
    "UPPER": {
        "zh_CN": "text：要转换的文本；只改英文字母，其他字符不变。",
        "en": "text: the text to convert; only letters change, other characters stay.",
    },
    "VALUE": {
        "zh_CN": "value：要转成数值的文本，如 \"2.5\"。小数点必须是英文句点，\"2,5\" 不认；首尾空格会忽略；转不了时该行报错，可用 IFERROR 处理。",
        "en": "value: text to turn into a number, such as \"2.5\". The decimal point must be a full stop, \"2,5\" is not accepted; surrounding spaces are ignored; text that cannot be converted is a row error, which IFERROR can handle.",
    },
}


FUNCTION_EXAMPLES: Mapping[str, WorkedExample] = {
    "ABS": _example("ABS([change])", change=-2.5),
    "AVERAGE": _example(
        "AVERAGE([score1], [score2], [score3])", score1=2, score2=3, score3=None
    ),
    "BETWEEN": _example("BETWEEN([score], 1, 3)", score=2),
    "BLANK": _example("IF([score] = 0, BLANK(), [score])", score=0),
    "COALESCE": _example(
        'COALESCE([site], [scanner], "unknown")', site=None, scanner="Prisma"
    ),
    "CONTAINS": _example('CONTAINS("rest", [easyqcid])', easyqcid="sub-01_rest1"),
    "COUNT": _example(
        "COUNT([score1], [score2], [score3])", score1=2, score2=None, score3="pass"
    ),
    "EXTENSION": _example("EXTENSION([path])", path="/data/sub-01/anat/T1w.nii.gz"),
    "FIND": _example('FIND("_", [filename])', filename="sub-01_T1w"),
    "IF": _example('IF([score] >= 3, "pass", "review")', score=2),
    "IFERROR": _example("IFERROR(VALUE([raw]), 0)", raw="n/a"),
    "IFS": _example(
        'IFS([score] >= 3, "pass", [score] >= 1, "review", "fail")', score=2
    ),
    "INT": _example("INT([value])", value=-1.9),
    "ISBLANK": _example("ISBLANK([t1_path])", t1_path=None),
    "LEFT": _example("LEFT([filename], 6)", filename="sub-01_T1w"),
    "LEN": _example("LEN([filename])", filename="sub-01_T1w"),
    "LOWER": _example("LOWER([label])", label="Rest"),
    "MAX": _example("MAX([score1], [score2])", score1=2, score2=3),
    "MEDIAN": _example(
        "MEDIAN([score1], [score2], [score3])", score1=1, score2=3, score3=4
    ),
    "MID": _example("MID([filename], 5, 2)", filename="sub-01_T1w"),
    "MIN": _example("MIN([score1], [score2])", score1=2, score2=3),
    "MOD": _example("MOD([session], 2)", session=3),
    "PARENTPATH": _example("PARENTPATH([path])", path="/data/sub-01/anat/T1w.nii.gz"),
    "PATHNAME": _example("PATHNAME([path])", path="/data/sub-01/anat/T1w.nii.gz"),
    "RANDOM": _example("RANDOM(20260806)", easyqcid="sub-01"),
    "REGEXEXTRACT": _example(
        'REGEXEXTRACT([easyqcid], "ses-(\\d+)")', easyqcid="sub-01_ses-02"
    ),
    "REGEXMATCH": _example(
        'REGEXMATCH([easyqcid], "_rest\\d+$")', easyqcid="sub-01_rest2"
    ),
    "REGEXREPLACE": _example(
        'REGEXREPLACE([filename], "\\.nii(\\.gz)?$", "")', filename="T1w.nii.gz"
    ),
    "RIGHT": _example("RIGHT([filename], 3)", filename="sub-01_T1w"),
    "ROUND": _example("ROUND([number], 2)", number=3.14159),
    "SPLITPART": _example(
        'SPLITPART([easyqcid], "_", 2)', easyqcid="sub-01_ses-02_rest"
    ),
    "STDEV": _example("STDEV([score1], [score2])", score1=2, score2=4),
    "STEM": _example("STEM([path])", path="/data/sub-01/anat/T1w.nii.gz"),
    "SUBSTITUTE": _example('SUBSTITUTE([label], "-", "_")', label="sub-01"),
    "SUM": _example(
        "SUM([score1], [score2], [score3])", score1=2, score2=None, score3=3
    ),
    "TEXT": _example('"score " & TEXT([score])', score=3.0),
    "TEXTAFTER": _example('TEXTAFTER([filename], "_")', filename="sub-01_T1w"),
    "TEXTBEFORE": _example('TEXTBEFORE([filename], "_")', filename="sub-01_T1w"),
    "TRIM": _example("TRIM([label])", label="  rest  "),
    "UPPER": _example("UPPER([label])", label="rest"),
    "VALUE": _example("VALUE([raw]) * 2", raw="2.5"),
}


_LABELS: Mapping[str, Mapping[str, str]] = {
    "arguments": {"zh_CN": "参数", "en": "Arguments"},
    "example": {"zh_CN": "例子", "en": "Example"},
    "in_table": {"zh_CN": "在表格里写", "en": "In the table"},
    "when": {"zh_CN": "这一行", "en": "On a row where"},
    "gives": {"zh_CN": "得到", "en": "gives"},
    "blank": {"zh_CN": "空", "en": "blank"},
    "list_separator": {"zh_CN": "，", "en": ", "},
    "colon": {"zh_CN": "：", "en": ": "},
    "row_error": {"zh_CN": "该行报错", "en": "row error"},
    "note": {"zh_CN": "备注", "en": "Note"},
    "custom": {"zh_CN": "自定义函数", "en": "Custom function"},
    "insert": {
        "zh_CN": "选中后点「插入函数」，会在公式光标处插入 函数名()。",
        "en": "Choose it and click “Insert function” to put NAME() at the cursor in the formula.",
    },
    "random_row": {
        "zh_CN": "（每行的随机数不同，这里只显示一行）",
        "en": "(each row gets its own number; one row is shown here)",
    },
}


def _label(key: str, language: str) -> str:
    pair = _LABELS[key]
    return pair["en"] if language == "en" else pair["zh_CN"]


def _format_value(value: Any, language: str, *, exact: bool = False) -> str:
    if value is None or value is pd.NA:
        return _label("blank", language)
    if isinstance(value, float) and math.isnan(value):
        return _label("blank", language)
    if isinstance(value, (bool,)) or type(value).__name__ == "bool_":
        return "TRUE" if bool(value) else "FALSE"
    if isinstance(value, str):
        return f'"{value}"'
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if exact:
        return repr(value) if isinstance(value, float) else str(value)
    if math.isfinite(number) and number == int(number) and abs(number) < 1e15:
        return str(int(number))
    shown = f"{number:.4f}".rstrip("0").rstrip(".")
    return shown if float(shown) == number else f"≈ {shown}"


@lru_cache(maxsize=None)
def example_result(name: str) -> tuple[Any, str]:
    """Evaluate a built-in function's worked example: ``(value, row_error)``."""

    example = FUNCTION_EXAMPLES[name]
    frame = pd.DataFrame([dict(example.row)])
    evaluation = FormulaEngine().evaluate(frame, example.formula)
    error = evaluation.errors.iloc[0]
    value = evaluation.values.iloc[0]
    if error is not None and error is not pd.NA and not (
        isinstance(error, float) and math.isnan(error)
    ):
        return None, str(error)
    if value is pd.NA:
        value = None
    if hasattr(value, "item"):
        value = value.item()
    return value, ""


def example_lines(name: str, language: str) -> tuple[str, str]:
    """``("当这一行 [filename] = "sub-01_T1w"", "LEFT([filename], 6) → "sub-01"")``."""

    example = FUNCTION_EXAMPLES[name]
    value, error = example_result(name)
    row = example.row
    if name == "RANDOM":
        row = ()
    condition = _label("list_separator", language).join(
        f"[{column}] = {_format_value(cell, language, exact=True)}"
        for column, cell in row
    )
    outcome = (
        f"{_label('row_error', language)}"
        if error
        else _format_value(value, language)
    )
    if name == "RANDOM":
        outcome = f"{outcome} {_label('random_row', language)}"
    when = f"{_label('when', language)} {condition}" if condition else ""
    return when, f"{example.formula}  →  {outcome}"


def function_spec(name: str) -> FormulaFunctionSpec | None:
    return next(
        (spec for spec in FormulaEngine.function_catalog() if spec.name == name),
        None,
    )


def function_help_text(name: str, language: str) -> str:
    """Plain-text hover help for one function, in ``language`` (zh_CN or en)."""

    spec = function_spec(name)
    if spec is None:
        return name
    custom = spec.category == CUSTOM_FUNCTION_CATEGORY
    description = spec.description_en if language == "en" else spec.description_zh
    lines = [spec.signature]
    if custom:
        lines[0] = f"{spec.signature}  ({_label('custom', language)})"
    lines.append(description)
    arguments = FUNCTION_ARGUMENTS.get(name)
    if arguments and not custom:
        text = arguments["en"] if language == "en" else arguments["zh_CN"]
        lines.append(f"{_label('arguments', language)}  {text}")
    separator = _label("colon", language)
    if name in FUNCTION_EXAMPLES and not custom:
        when, result = example_lines(name, language)
        lines.append(f"{_label('example', language)}{separator}{when}" if when else
                     f"{_label('example', language)}{separator}")
        lines.append(f"    {result}")
    else:
        lines.append(f"{_label('example', language)}{separator}{spec.example}")
    note = custom_function_registry.builtin_note(name) if not custom else ""
    if note:
        lines.append(f"{_label('note', language)}{separator}{note}")
    return "\n".join(lines)


def function_help_html(name: str, language: str) -> str:
    """The hover help as wrapped rich text, the signature and example in code."""

    text = function_help_text(name, language)
    lines = text.split("\n")
    parts = [f"<b><code>{html.escape(lines[0], quote=False)}</code></b>"]
    for line in lines[1:]:
        escaped = html.escape(line.strip(), quote=False)
        if line.startswith("    "):
            parts.append(f"&nbsp;&nbsp;&nbsp;&nbsp;<code>{escaped}</code>")
        else:
            parts.append(escaped)
    from gui_qt.field_help import wrap_help_html

    return wrap_help_html("<br>".join(parts), len(text))


__all__ = [
    "FUNCTION_ARGUMENTS",
    "FUNCTION_EXAMPLES",
    "WorkedExample",
    "example_lines",
    "example_result",
    "function_help_html",
    "function_help_text",
]
