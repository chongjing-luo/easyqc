"""Immutable public function metadata for EasyQC Formula."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Final, Mapping


@dataclass(frozen=True, slots=True)
class FormulaFunctionSpec:
    """Describe one closed formula function for Core and GUI consumers."""

    name: str
    category: str
    min_args: int
    max_args: int
    signature: str
    description_zh: str
    description_en: str
    example: str

    def __post_init__(self) -> None:
        if not self.name or self.name != self.name.upper():
            raise ValueError("公式函数名必须是大写 ASCII 文本")
        if not 0 <= self.min_args <= self.max_args <= 16:
            raise ValueError(f"函数 {self.name} 的参数范围无效")
        for field_name in (
            "category",
            "signature",
            "description_zh",
            "description_en",
            "example",
        ):
            if not getattr(self, field_name):
                raise ValueError(f"函数 {self.name} 的 {field_name} 不能为空")


def _spec(
    name: str,
    category: str,
    arity: int | tuple[int, int],
    signature: str,
    description_zh: str,
    description_en: str,
    example: str,
) -> FormulaFunctionSpec:
    minimum, maximum = arity if isinstance(arity, tuple) else (arity, arity)
    return FormulaFunctionSpec(
        name=name,
        category=category,
        min_args=minimum,
        max_args=maximum,
        signature=signature,
        description_zh=description_zh,
        description_en=description_en,
        example=example,
    )


FORMULA_FUNCTION_CATALOG: Final = (
    _spec(
        "ABS",
        "numeric",
        1,
        "ABS(number)",
        "返回数值的绝对值。",
        "Return the absolute value of a number.",
        "ABS([number])",
    ),
    _spec(
        "AVERAGE",
        "aggregate",
        (1, 16),
        "AVERAGE(value, ...)",
        "返回非空数值的平均值；全部为空时结果为空。",
        "Average the nonblank numbers; blank when every value is blank.",
        "AVERAGE([score1], [score2])",
    ),
    _spec(
        "BETWEEN",
        "numeric",
        3,
        "BETWEEN(value, low, high)",
        "判断数值是否落在闭区间 [low, high] 内。",
        "Test whether a number lies in the closed interval [low, high].",
        "BETWEEN([score], 1, 2)",
    ),
    _spec(
        "BLANK",
        "control",
        0,
        "BLANK()",
        "产生一个空值。",
        "Produce a blank value.",
        "BLANK()",
    ),
    _spec(
        "COALESCE",
        "control",
        (1, 16),
        "COALESCE(value, ...)",
        "返回第一个非空候选值；错误不视为空值。",
        "Return the first nonblank candidate; errors are not blanks.",
        'COALESCE([value], "unknown")',
    ),
    _spec(
        "CONTAINS",
        "text",
        2,
        "CONTAINS(find_text, within_text)",
        "判断是否包含固定文本；找不到返回 FALSE，不产生行错误。",
        "Test whether fixed text is contained; a miss returns FALSE without a row error.",
        "CONTAINS(\"rest\", [easyqcid])",
    ),
    _spec(
        "COUNT",
        "aggregate",
        (1, 16),
        "COUNT(value, ...)",
        "统计非空值的数量，不区分类型。",
        "Count the nonblank values regardless of type.",
        "COUNT([score1], [score2], [score3])",
    ),
    _spec(
        "EXTENSION",
        "path",
        1,
        "EXTENSION(path)",
        "提取路径末项的最后一个扩展名，不访问文件系统。",
        "Extract the final suffix from path text without filesystem access.",
        "EXTENSION([path])",
    ),
    _spec(
        "FIND",
        "text",
        2,
        "FIND(find_text, within_text)",
        "查找固定文本，返回它第一次出现的位置（从 1 开始数）；找不到时该行报错。",
        "Find fixed text and return the position of its first occurrence (counting from 1); not found is a row error.",
        'FIND("_", [filename])',
    ),
    _spec(
        "IF",
        "control",
        3,
        "IF(condition, when_true, when_false)",
        "根据逐行布尔条件选择一个值。",
        "Choose a value from a row-wise boolean condition.",
        'IF([score] >= 3, "pass", "review")',
    ),
    _spec(
        "IFERROR",
        "control",
        2,
        "IFERROR(expression, fallback)",
        "只在表达式产生逐行错误时使用备用值。",
        "Use a fallback only where the expression has a row error.",
        "IFERROR(VALUE([raw]), BLANK())",
    ),
    _spec(
        "IFS",
        "control",
        (3, 15),
        "IFS(condition, value, ..., default)",
        "按顺序返回第一个为真的条件对应的值；都不满足时使用最后一个默认值；参数必须是条件/值成对再加一个默认值。",
        "Return the value paired with the first true condition in order; the final argument is the default when nothing matches. Arguments must be condition/value pairs plus one default.",
        "IFS([score] >= 3, \"pass\", [score] >= 1, \"review\", \"fail\")",
    ),
    _spec(
        "INT",
        "numeric",
        1,
        "INT(number)",
        "向零截断取整（1.9 转为 1，-1.9 转为 -1）。",
        "Truncate toward zero (1.9 becomes 1, -1.9 becomes -1).",
        "INT([run])",
    ),
    _spec(
        "ISBLANK",
        "control",
        1,
        "ISBLANK(value)",
        "判断值是否为空。",
        "Test whether a value is blank.",
        "ISBLANK([value])",
    ),
    _spec(
        "LEFT",
        "text",
        2,
        "LEFT(text, count)",
        "从左侧提取固定数量的字符。",
        "Take a fixed number of characters from the left.",
        "LEFT([filename], 3)",
    ),
    _spec(
        "LEN",
        "text",
        1,
        "LEN(text)",
        "返回文本的 Unicode 字符数。",
        "Return the Unicode character count of text.",
        "LEN([filename])",
    ),
    _spec(
        "LOWER",
        "text",
        1,
        "LOWER(text)",
        "将文本转换为小写。",
        "Convert text to lowercase.",
        "LOWER([label])",
    ),
    _spec(
        "MAX",
        "aggregate",
        (1, 16),
        "MAX(value, ...)",
        "返回非空数值的最大值；全部为空时结果为空。",
        "Return the maximum of the nonblank numbers; blank when every value is blank.",
        "MAX([score1], [score2])",
    ),
    _spec(
        "MEDIAN",
        "aggregate",
        (1, 16),
        "MEDIAN(value, ...)",
        "返回非空数值的中位数；全部为空时结果为空。",
        "Return the median of the nonblank numbers; blank when every value is blank.",
        "MEDIAN([score1], [score2], [score3])",
    ),
    _spec(
        "MID",
        "text",
        3,
        "MID(text, start, count)",
        "从第 start 个字符起（从 1 开始数）提取 count 个字符。",
        "Take count characters starting at character start (counting from 1).",
        "MID([filename], 5, 3)",
    ),
    _spec(
        "MIN",
        "aggregate",
        (1, 16),
        "MIN(value, ...)",
        "返回非空数值的最小值（例如多名评分人中的最差分）；全部为空时结果为空。",
        "Return the minimum of the nonblank numbers (for example the worst score across raters); blank when every value is blank.",
        "MIN([score1], [score2])",
    ),
    _spec(
        "MOD",
        "numeric",
        2,
        "MOD(number, divisor)",
        "返回除法余数，符号跟随除数；除数为零时该行报错。",
        "Return the division remainder with the divisor's sign; a zero divisor is a row error.",
        "MOD([session], 2)",
    ),
    _spec(
        "PARENTPATH",
        "path",
        1,
        "PARENTPATH(path)",
        "提取路径文本的父路径，同时支持两种分隔符。",
        "Extract parent path text using either path separator.",
        "PARENTPATH([path])",
    ),
    _spec(
        "PATHNAME",
        "path",
        1,
        "PATHNAME(path)",
        "提取路径文本的最后一项。",
        "Extract the final component from path text.",
        "PATHNAME([path])",
    ),
    _spec(
        "RANDOM",
        "numeric",
        1,
        "RANDOM(seed)",
        "使用固定整数种子产生可复现的 0 到 1 随机数。",
        "Generate reproducible values from 0 to 1 using a fixed integer seed.",
        "RANDOM(20260806)",
    ),
    _spec(
        "REGEXEXTRACT",
        "text",
        (2, 3),
        "REGEXEXTRACT(text, pattern, [group])",
        "按正则表达式取第一处匹配；有括号分组时默认取第 1 组，可用 group 指定（0 为整个匹配）；未匹配该行报错，可用 IFERROR 处理。",
        "Return the first regular-expression match; with capture groups the first group is returned unless group is given (0 is the whole match); no match is a row error, handle it with IFERROR.",
        'REGEXEXTRACT([easyqcid], "^([A-Z]+)\\d+")',
    ),
    _spec(
        "REGEXMATCH",
        "text",
        2,
        "REGEXMATCH(text, pattern)",
        "文本中任意位置能匹配正则表达式时为真；不区分大小写可在开头写 (?i)。",
        "True when the regular expression matches anywhere in the text; start the pattern with (?i) to ignore case.",
        'REGEXMATCH([easyqcid], "_rest\\d+$")',
    ),
    _spec(
        "REGEXREPLACE",
        "text",
        3,
        "REGEXREPLACE(text, pattern, replacement)",
        "把所有匹配正则表达式的部分替换为 replacement；replacement 中可用 \\1 引用分组。",
        "Replace every regular-expression match with replacement; use \\1 in replacement to insert a group.",
        'REGEXREPLACE([filename], "\\.nii(\\.gz)?$", "")',
    ),
    _spec(
        "RIGHT",
        "text",
        2,
        "RIGHT(text, count)",
        "从右侧提取固定数量的字符。",
        "Take a fixed number of characters from the right.",
        "RIGHT([filename], 4)",
    ),
    _spec(
        "ROUND",
        "numeric",
        2,
        "ROUND(number, digits)",
        "将数值舍入到 digits 位小数；正好是 5 时舍入到偶数。",
        "Round a number to digits decimal places; an exact half rounds to the even neighbour.",
        "ROUND([number], 2)",
    ),
    _spec(
        "SPLITPART",
        "text",
        3,
        "SPLITPART(text, delimiter, index)",
        "按固定分隔符取第 index 段；正数从头部数，负数从尾部数；段数不够时该行报错，没有分隔符时整段算第 1 段。",
        "Take the index-th segment split by a fixed delimiter; positive counts from the front, negative from the back; too few segments is a row error, and text without the delimiter is one segment.",
        "SPLITPART([easyqcid], \"_\", 1)",
    ),
    _spec(
        "STDEV",
        "aggregate",
        (1, 16),
        "STDEV(value, ...)",
        "返回非空数值的样本标准差；非空值少于两个时结果为空。",
        "Sample standard deviation of the nonblank numbers (rater disagreement); blank when fewer than two values are present.",
        "STDEV([score1], [score2])",
    ),
    _spec(
        "STEM",
        "path",
        1,
        "STEM(path)",
        "去掉路径末项的最后一个扩展名。",
        "Remove the final suffix from the path name.",
        "STEM([path])",
    ),
    _spec(
        "SUBSTITUTE",
        "text",
        3,
        "SUBSTITUTE(text, old_text, new_text)",
        "按字面值替换全部固定文本，不使用正则表达式。",
        "Replace all fixed text literally without regular expressions.",
        'SUBSTITUTE([label], "-", "_")',
    ),
    _spec(
        "SUM",
        "aggregate",
        (1, 16),
        "SUM(value, ...)",
        "返回非空数值的和；全部为空时结果为空。",
        "Sum the nonblank numbers; blank when every value is blank.",
        "SUM([score1], [score2])",
    ),
    _spec(
        "TEXT",
        "text",
        1,
        "TEXT(value)",
        "将值转换为文本；整数不带小数点（3.0 转为 \"3\"），空值保持为空。",
        "Convert a value to text; whole numbers drop the decimal point "
        "(3.0 becomes \"3\"); blanks stay blank.",
        "TEXT([score])",
    ),
    _spec(
        "TEXTAFTER",
        "text",
        2,
        "TEXTAFTER(text, delimiter)",
        "提取第一个固定分隔符之后的文本。",
        "Return text after the first fixed delimiter.",
        'TEXTAFTER([filename], "_")',
    ),
    _spec(
        "TEXTBEFORE",
        "text",
        2,
        "TEXTBEFORE(text, delimiter)",
        "提取第一个固定分隔符之前的文本。",
        "Return text before the first fixed delimiter.",
        'TEXTBEFORE([filename], "_")',
    ),
    _spec(
        "TRIM",
        "text",
        1,
        "TRIM(text)",
        "移除文本首尾空白。",
        "Remove leading and trailing whitespace from text.",
        "TRIM([label])",
    ),
    _spec(
        "UPPER",
        "text",
        1,
        "UPPER(text)",
        "将文本转换为大写。",
        "Convert text to uppercase.",
        "UPPER([label])",
    ),
    _spec(
        "VALUE",
        "numeric",
        1,
        "VALUE(value)",
        "使用固定小数点规则将文本转换为数值。",
        "Convert text to a number using locale-stable decimal syntax.",
        "VALUE([raw])",
    ),
)

FORMULA_FUNCTION_NAMES: Final = frozenset(
    spec.name for spec in FORMULA_FUNCTION_CATALOG
)
FORMULA_FUNCTION_ARITY: Final[Mapping[str, tuple[int, int]]] = MappingProxyType(
    {
        spec.name: (spec.min_args, spec.max_args)
        for spec in FORMULA_FUNCTION_CATALOG
    }
)


__all__ = [
    "FORMULA_FUNCTION_ARITY",
    "FORMULA_FUNCTION_CATALOG",
    "FORMULA_FUNCTION_NAMES",
    "FormulaFunctionSpec",
]
