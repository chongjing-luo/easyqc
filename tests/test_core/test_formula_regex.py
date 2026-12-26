"""Regular-expression functions of EasyQC Formula."""

from __future__ import annotations

import re

import pandas as pd
import pytest

import core.formula_engine as formula_engine_module

from core.formula_engine import FormulaEngine
from core.formula_parser import FormulaValidationError


@pytest.fixture
def frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["STUDYAB0001_01_rest01", "SUB_02_anat", None, "007_x"],
            "filename": ["a.nii.gz", "b.nii", "c.txt", "d.NII"],
        },
        index=[5, 6, 7, 8],
    )


def _values(result) -> list[object]:
    return [None if pd.isna(value) else value for value in result.values.tolist()]


def test_regexmatch_searches_anywhere_and_supports_inline_flags(frame):
    engine = FormulaEngine()
    assert _values(engine.evaluate(frame, r'REGEXMATCH([easyqcid], "_rest\d+$")')) == [True, False, None, False]
    assert _values(engine.evaluate(frame, 'REGEXMATCH([filename], "(?i)\\.nii$")')) == [False, True, False, True]
    assert str(engine.evaluate(frame, 'REGEXMATCH([easyqcid], "x")').values.dtype) == "boolean"


def test_regexextract_returns_first_group_or_requested_group(frame):
    engine = FormulaEngine()
    first = engine.evaluate(frame, r'REGEXEXTRACT([easyqcid], "^([A-Z]+)\d+")')
    assert _values(first) == ["STUDYAB", None, None, None]
    assert first.errors.tolist()[1] == "REGEXEXTRACT 未匹配"
    assert pd.isna(first.errors.tolist()[2])  # blank text stays blank
    whole = engine.evaluate(frame, r'REGEXEXTRACT([easyqcid], "_(\d+)_", 0)')
    assert _values(whole)[:2] == ["_01_", "_02_"]
    leading = engine.evaluate(frame, r'REGEXEXTRACT([easyqcid], "^(\d+)_")')
    assert _values(leading)[3] == "007"  # text, leading zeros kept
    handled = engine.evaluate(frame, r'IFERROR(REGEXEXTRACT([easyqcid], "^([A-Z]+)\d+"), "none")')
    assert _values(handled) == ["STUDYAB", "none", None, "none"]
    assert not handled.has_errors


def test_regexreplace_replaces_all_matches_with_group_references(frame):
    engine = FormulaEngine()
    assert _values(engine.evaluate(frame, r'REGEXREPLACE([filename], "\.nii(\.gz)?$", "")')) == ["a", "b", "c.txt", "d.NII"]
    swapped = engine.evaluate(frame, r'REGEXREPLACE([easyqcid], "^(\w+?)_(\d+)", "\2-\1")')
    assert _values(swapped)[:2] == ["01-STUDYAB0001_rest01", "02-SUB_anat"]
    assert _values(engine.evaluate(frame, 'REGEXREPLACE([easyqcid], "[0-9]", "#")'))[0] == "STUDYAB####_##_rest##"


@pytest.mark.parametrize(
    "formula, message",
    [
        ('REGEXMATCH([easyqcid], "(")', "正则表达式无效"),
        ('REGEXMATCH([easyqcid], [filename])', "必须是固定文本"),
        ('REGEXMATCH([easyqcid], "")', "不能为空"),
        ('REGEXEXTRACT([easyqcid], "a", 2)', "超出分组数量"),
        ('REGEXEXTRACT([easyqcid], "(a)", -1)', "不能小于 0"),
        (r'REGEXREPLACE([easyqcid], "C", "\9")', "替换文本无效"),
    ],
)
def test_invalid_patterns_are_reported_once_for_the_formula(frame, formula, message):
    with pytest.raises(FormulaValidationError, match=message):
        FormulaEngine().evaluate(frame, formula)


def test_empty_frames_and_large_frames(frame):
    engine = FormulaEngine()
    assert engine.evaluate(frame.iloc[0:0], 'REGEXEXTRACT([easyqcid], "a")').values.empty
    big = pd.DataFrame({"easyqcid": [f"SUB{i:06d}_01_rest" for i in range(100_000)]})
    result = engine.evaluate(big, r'REGEXEXTRACT([easyqcid], "^SUB(\d+)_")')
    assert result.values.iloc[-1] == "099999" and not result.has_errors


# ---- compile-time guard against catastrophic backtracking (M-24) -----------
#
# Python's ``re`` cannot be interrupted: a pattern whose structure lets the same
# text be split in exponentially many ways freezes the window for good. The
# engine therefore refuses such patterns before any cell is touched, from the
# structure of the pattern alone. Every pattern in ``_NORMAL_REGEX_CORPUS`` is
# one people actually write (all regexes of this repository, the documented
# formula examples and common e-mail / date / path / identifier patterns) and
# must keep working; the corpus is the regression test for false refusals.


class _CountingPattern:
    """A compiled-pattern stand-in that fails the test if a match is run."""

    groups = 1

    def __init__(self, flags: int) -> None:
        self.flags = flags
        self.searches = 0
        self.substitutions = 0

    def search(self, text):
        self.searches += 1
        raise AssertionError(f"匹配不该执行: {text!r}")

    def sub(self, replacement, text):
        self.substitutions += 1
        raise AssertionError(f"替换不该执行: {text!r}")


@pytest.fixture
def never_match(monkeypatch):
    """Make ``re.compile`` hand out a pattern that fails the test when run.

    Used for every pattern the engine is expected to refuse: should that
    refusal ever regress, the test fails at once instead of freezing on a real
    catastrophic match. The returned function arms it for one pattern text.
    """

    real_compile = re.compile
    armed: dict[str, _CountingPattern] = {}

    def compile_or_fake(text, flags=0):
        return armed.get(text) or real_compile(text, flags)

    monkeypatch.setattr(formula_engine_module.re, "compile", compile_or_fake)

    def arm(pattern):
        armed[pattern] = _CountingPattern(real_compile(pattern).flags)
        return armed[pattern]

    return arm


_CATASTROPHIC_PATTERNS = (
    "(a+)+b",
    r"(\w+)*$",
    "(a{1,}){2,}",
    "(a|a)+b",
    "(.+)+",
)


@pytest.mark.parametrize(
    "formula",
    (
        'REGEXMATCH([easyqcid], "{pattern}")',
        'REGEXEXTRACT([easyqcid], "{pattern}")',
        'REGEXREPLACE([easyqcid], "{pattern}", "")',
    ),
)
@pytest.mark.parametrize("pattern", _CATASTROPHIC_PATTERNS)
def test_catastrophic_patterns_are_refused_before_any_match(
    frame,
    never_match,
    formula,
    pattern,
):
    engine = FormulaEngine()
    counting = never_match(pattern)

    with pytest.raises(FormulaValidationError) as raised:
        engine.evaluate(frame, formula.format(pattern=pattern))

    message = str(raised.value)
    assert type(raised.value) is FormulaValidationError
    assert formula.split("(")[0] in message
    assert pattern in message
    assert "可无限重复的部分" in message
    assert "请改写这个正则" in message
    assert counting.searches == counting.substitutions == 0


@pytest.mark.parametrize(
    ("pattern", "expected"),
    (
        (
            "(a+)+b",
            "可无限重复的部分“(a+)”的结尾与下一轮的开头能匹配同样的字符（如“a”）",
        ),
        (
            r"(\w+)*$",
            "可无限重复的部分“(\\w+)”的结尾与下一轮的开头能匹配同样的字符",
        ),
        ("(a{1,}){2,}", "的结尾与下一轮的开头能匹配同样的字符"),
        (
            "(a|a)+b",
            "可无限重复的部分“(a|a)”里有两个分支能匹配同样的文本：“a”与“a”",
        ),
        (
            r"(?:[ab]+[bc]+x)+y",
            "“[ab]+”与紧随其后的“[bc]+”能匹配同样的字符（如“b”）",
        ),
    ),
)
def test_refusal_names_the_ambiguous_part_of_the_pattern(
    frame,
    never_match,
    pattern,
    expected,
):
    never_match(pattern)

    with pytest.raises(FormulaValidationError) as raised:
        FormulaEngine().evaluate(frame, f'REGEXMATCH([easyqcid], "{pattern}")')

    assert expected in str(raised.value)


@pytest.mark.parametrize(
    "pattern",
    (
        "(a+?)+b",
        "(?:a+)*?b",
        r"(\w+|\w+)+x",
        "(ab|ab)+c",
        "((a)|(a))+b",
        "(a|aa)+b",
        r"(?:[ab]+[bc]+x)+y",
        "(?:a{1,3})+b",
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+x",
        r"(?:[a-z0-9-]{0,61}[a-z0-9])+x",
        r"(?i)(a+A+)+b",
        r"(?=(a+)+b)x",
        r"(?:[ab]|\W+)+x",
    ),
)
def test_lazy_bounded_and_flagged_variants_are_refused_too(frame, never_match, pattern):
    never_match(pattern)

    with pytest.raises(FormulaValidationError, match="可无限重复的部分"):
        FormulaEngine().evaluate(frame, f'REGEXMATCH([easyqcid], "{pattern}")')


def test_refusal_comes_from_the_pattern_alone_not_from_the_cells(frame, never_match):
    engine = FormulaEngine()
    formula = 'REGEXMATCH([easyqcid], "(a+)+b")'
    never_match("(a+)+b")

    # An empty table, and a table whose cells could never trigger the blow-up.
    for rows in (frame.iloc[0:0], pd.DataFrame({"easyqcid": ["b"]})):
        with pytest.raises(FormulaValidationError, match="可无限重复的部分"):
            engine.evaluate(rows, formula)


def _pattern_parser():
    try:
        from re import _parser  # Python 3.11+
    except ImportError:
        import sre_parse as _parser  # Python 3.10
    return _parser


def test_a_pattern_the_guard_cannot_examine_is_refused_not_run(frame, never_match, monkeypatch):
    import sys

    pattern = "(a+)+b"
    never_match(pattern)
    parser = _pattern_parser()
    real_parse = parser.parse

    def too_deep(pattern_text, flags=0):
        if pattern_text == pattern:
            raise RecursionError("simulated nesting limit")
        return real_parse(pattern_text, flags)

    monkeypatch.setattr(parser, "parse", too_deep)
    with pytest.raises(FormulaValidationError) as raised:
        FormulaEngine().evaluate(frame, f'REGEXMATCH([easyqcid], "{pattern}")')
    assert "无法检查函数 REGEXMATCH 的正则表达式的结构" in str(raised.value)
    monkeypatch.undo()

    counting = never_match(pattern)
    monkeypatch.delattr(re, "_parser", raising=False)
    monkeypatch.setitem(sys.modules, "re._parser", None)
    monkeypatch.setitem(sys.modules, "sre_parse", None)
    with pytest.raises(FormulaValidationError) as raised:
        FormulaEngine().evaluate(frame, f'REGEXMATCH([easyqcid], "{pattern}")')
    assert "无法检查函数 REGEXMATCH 的正则表达式的结构" in str(raised.value)
    assert counting.searches == counting.substitutions == 0


def test_invalid_patterns_keep_their_own_message(frame):
    # An invalid pattern is reported as invalid, never as a backtracking risk.
    with pytest.raises(FormulaValidationError, match="正则表达式无效") as raised:
        FormulaEngine().evaluate(frame, 'REGEXMATCH([easyqcid], "(a+)+b(")')
    assert "可无限重复的部分" not in str(raised.value)


def test_a_class_holding_parenthesis_characters_is_not_misread(frame):
    # ")", "+" and "(" inside a character class are ordinary characters.
    engine = FormulaEngine()
    texts = ["a)+a)b", "x(a[)+]+b", "(", "a+b"]

    for pattern, expected in (
        (r"(a[)+])+b", [True, False, False, True]),
        (r"[(]+", [False, True, True, False]),
        (r"[+*]+", [True, True, False, True]),
    ):
        result = engine.evaluate(
            pd.DataFrame({"easyqcid": texts}),
            f'REGEXMATCH([easyqcid], "{pattern}")',
        )
        assert _values(result) == expected, pattern


def _as_re_gives(text, pattern):
    """(match, extracted, replaced) for one text, straight from Python's re."""

    found = re.search(pattern, text)
    group = 1 if re.compile(pattern).groups else 0
    return (
        found is not None,
        None if found is None else found.group(group),
        re.sub(pattern, "", text),
    )


def _through_engine(engine, frame, pattern):
    return tuple(
        _values(engine.evaluate(frame, formula))
        for formula in (
            f'REGEXMATCH([easyqcid], "{pattern}")',
            f'REGEXEXTRACT([easyqcid], "{pattern}")',
            f'REGEXREPLACE([easyqcid], "{pattern}", "")',
        )
    )


@pytest.mark.parametrize(
    ("pattern", "text"),
    (
        (r"(\d{1,3}\.){3}\d{1,3}", "gw 10.0.0.1:22"),
        (r"(ab)+", "cabbb"),
        (r"[+*]+", "a+*b"),
        (r"(\w+)\s+\1", "say hello hello world"),
        (r"a+b+", "caabbb"),
        (r"\(a\)+", "x(a)(a)y"),
        (r"(a[)+])+b", "a)+a)b"),
        (
            r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$",
            "sub.example.com",
        ),
        (r"^([a-z0-9-]+\.)+[a-z]{2,}$", "sub.example.com"),
        (r"^\d+(?:\.\d+)*$", "1.2.3"),
    ),
)
def test_patterns_without_that_ambiguity_evaluate_normally(frame, pattern, text):
    frame = frame.assign(easyqcid=[text, "no match here !", None, "a+b"])
    engine = FormulaEngine()

    produced = _through_engine(engine, frame, pattern)

    expected = [
        None if cell is None else _as_re_gives(cell, pattern)
        for cell in frame["easyqcid"]
    ]
    for index, column in enumerate(produced):
        assert column == [None if row is None else row[index] for row in expected]


def test_refusal_travels_the_same_channel_as_other_formula_errors(frame, never_match):
    from core.table_transform import TableTransformEngine, TableTransformError
    from models.derived_formula import DerivedColumnFormula

    never_match("(a+)+b")
    request = DerivedColumnFormula(
        name="hit",
        expression='REGEXMATCH([easyqcid], "(a+)+b")',
    )

    with pytest.raises(TableTransformError, match="可无限重复的部分"):
        TableTransformEngine().derive_column_from_formula(frame, request)
    assert frame.columns.tolist() == ["easyqcid", "filename"]


# Every regular expression of this repository (product code, tests and the
# documented formula examples; ``repo:``), the acceptance list of the audit
# item (``ticket:``) and what people commonly type (``common:``): identifiers
# of the QC domain, e-mail / address / date / number / path patterns, classes,
# escapes, anchors, groups, lookarounds, backreferences, lazy quantifiers, and
# nested quantifiers that stay linear because a fixed delimiter or a different
# leading character separates the rounds (``boundary:``).
# (category, pattern, one short text the pattern matches)
_NORMAL_REGEX_CORPUS = (
    # repo:formula
    ('repo:formula', '(?i)\\.nii$', '.nii'),
    ('repo:formula', '(a)', 'a'),
    ('repo:formula', 'C', 'C'),
    ('repo:formula', '[0-9]', '0'),
    ('repo:formula', '\\.nii(\\.gz)?$', '.nii'),
    ('repo:formula', '^([A-Z]+)\\d+', 'A0'),
    ('repo:formula', '^(\\d+)_', '0_'),
    ('repo:formula', '^(\\w+?)_(\\d+)', '0_0'),
    ('repo:formula', '^SUB(\\d+)_', 'SUB0_'),
    ('repo:formula', '_(\\d+)_', '_0_'),
    ('repo:formula', '_rest\\d+$', '_rest0'),
    ('repo:formula', 'a', 'a'),
    ('repo:formula', 'ses-(\\d+)', 'ses-0'),
    ('repo:formula', 'x', 'x'),
    # repo:code
    ('repo:code', '"(?:[^"\\r\\n]|"")*"|\\[(?:[^\\]\\r\\n]|\\]\\])+\\]', '""'),
    ('repo:code', '(#|>|```|~~~|[-+*]\\s|[-*_]{3,}\\s*$|=+\\s*$)', '#'),
    ('repo:code', '(?:^|[\\s;&|(])([A-Za-z_]\\w*)=', 'a='),
    ('repo:code', '(?:master\\.)+(?:easyqcid|module_name|rater|score[0-9]+|tag[0-9]+|notes|time)\\Z', 'master.easyqcid'),
    ('repo:code', '(?:score|tag)[0-9]+\\Z', 'score0'),
    ('repo:code', '(?<!\\$)\\{([^\\W\\d]\\w*)\\}', '{a}'),
    ('repo:code', '(?P<module>[^.]+)\\.(?P<rater>[^.]+)\\.(?:score\\d+|tag\\d+|notes|time)\\Z', '0.0.score0'),
    ('repo:code', '(?m)^(?P<name>[A-Za-z0-9][A-Za-z0-9_.-]*)==(?P<version>[A-Za-z0-9][A-Za-z0-9_.!+-]*)', '0==0'),
    ('repo:code', '([\\\\`*_\\[\\]<>#|])', '_'),
    ('repo:code', '(\\d+)([.)])(\\s)', '0. '),
    ('repo:code', '/', '/'),
    ('repo:code', '[ ,\\n]+', ' '),
    ('repo:code', '[+-]?0[0-9]+', '00'),
    ('repo:code', '[,\\s]+', ' '),
    ('repo:code', '[,，;；\\s]+', ' '),
    ('repo:code', '[0-9a-f]{8}', '00000000'),
    ('repo:code', '[A-Za-z0-9_]+\\.[A-Za-z0-9_]+\\.(?:score[0-9]+|tag[0-9]+|notes|time)\\Z', '0.0.score0'),
    ('repo:code', '[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', '0'),
    ('repo:code', '[\\u3400-\\u9fff]', '中'),
    ('repo:code', '[a-z][a-z0-9_]*(?:\\.[a-z][a-z0-9_]*)?', 'a'),
    ('repo:code', '\\$(\\w+)', '$0'),
    ('repo:code', '\\$\\{(?P<dollar_brace>\\w+)\\}|\\{(?P<brace>\\w+)\\}|\\$(?P<bare>\\w+)', '${0}'),
    ('repo:code', '\\$\\{(\\w+)\\}|\\{(\\w+)\\}', '${0}'),
    ('repo:code', '\\.(?:score\\d+|tag\\d+|notes|time)$', '.score0'),
    ('repo:code', '\\.notes\\d+$', '.notes0'),
    ('repo:code', '\\.score\\d+$', '.score0'),
    ('repo:code', '\\.tag\\d+$', '.tag0'),
    ('repo:code', '\\b(or|join|group|order|limit|union|having|select|from)\\b', 'or'),
    ('repo:code', '\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}', '0000-00-00 00:00:00'),
    ('repo:code', '\\s+and\\s+', ' and '),
    ('repo:code', '\\u8fd9\\u4e00\\u6761\\u7684\\u5217 (?P<columns>.+) \\u4e3a\\u7a7a\\uff0c\\u547d\\u4ee4\\u8981\\u7528\\u5230\\u5b83\\uff0c\\u6ca1\\u6709\\u542f\\u52a8\\u67e5\\u770b\\u5668', '这一条的列 0 为空，命令要用到它，没有启动查看器'),
    ('repo:code', '\\x1B(?:[@-Z\\\\-_]|\\[[0-?]*[ -/]*[@-~]|\\][^\\x07]*(?:\\x07|\\x1B\\\\))', '\x1bA'),
    ('repo:code', '^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$', '0'),
    ('repo:code', '^(?P<column>.*)   · 受保护$', '   · 受保护'),
    ('repo:code', '^(?P<column>[\\s\\S]*) {3}· 已固定$', '   · 已固定'),
    ('repo:code', '^(?P<function>[A-Z]+) 未找到分隔符$', 'A 未找到分隔符'),
    ('repo:code', '^(?P<label>.*): (?P<value>.*)，旧评分值，不在当前选项中$', ': ，旧评分值，不在当前选项中'),
    ('repo:code', '^(?P<label>.*): 未评$', ': 未评'),
    ('repo:code', '^(?P<matched>[\\d,]+) / (?P<total>[\\d,]+) 行$', '0 / 0 行'),
    ('repo:code', '^(?P<noun>公式条件|排序公式)无效：(?P<detail>.+)$', '公式条件无效：0'),
    ('repo:code', '^(?P<noun>公式条件|排序公式)有 (?P<count>[\\d,]+) 行出错，例如 (?P<examples>.+)。可以用 IFERROR 给出错的行一个结果$', '公式条件有 0 行出错，例如 0。可以用 IFERROR 给出错的行一个结果'),
    ('repo:code', '^(?P<operator>.+) 无法比较$', '0 无法比较'),
    ('repo:code', '^(?P<operator>.+) 需要布尔值$', '0 需要布尔值'),
    ('repo:code', '^(?P<operator>.+) 需要数值$', '0 需要数值'),
    ('repo:code', '^(?P<value>.*)（旧评分值，不在当前选项中）$', '（旧评分值，不在当前选项中）'),
    ('repo:code', '^(?P<value>[A-Z][A-Z0-9_]*)（自定义）$', 'A（自定义）'),
    ('repo:code', '^(\\s*def\\s+)([A-Za-z_][A-Za-z0-9_]*)(\\s*\\()', 'def a('),
    ('repo:code', '^(score|tag)(\\d+)$', 'score0'),
    ('repo:code', '^(sha256:[0-9a-f]{64}) ([0-9]+)$', 'sha256:0000000000000000000000000000000000000000000000000000000000000000 0'),
    ('repo:code', '^TMP=\\$\\(mktemp\\s+[^)]+\\);\\s*TMP="\\$TMP\\.py";\\s*printf\\s+\'(?P<script>.*?)\'\\s*>\\s*"\\$TMP";\\s*(?P<viewer>.+?)\\s+"\\$TMP";\\s*rm\\s+-f\\s+"\\$TMP"\\s*$', 'TMP=$(mktemp 0);TMP="$TMP.py";printf \'\'>"$TMP";0 "$TMP";rm -f "$TMP"'),
    ('repo:code', '^[0-9]+\\.[0-9]+\\.[0-9]+(?:[-+][A-Za-z0-9][A-Za-z0-9.-]*)?$', '0.0.0'),
    ('repo:code', '^[0-9]{8}_[0-9]{6}$', '00000000_000000'),
    ('repo:code', '^[0-9a-f]{32}$', '00000000000000000000000000000000'),
    ('repo:code', '^[0-9a-f]{40}$', '0000000000000000000000000000000000000000'),
    ('repo:code', '^[0-9a-f]{64}$', '0000000000000000000000000000000000000000000000000000000000000000'),
    ('repo:code', '^[1-9][0-9]{2,4}x[1-9][0-9]{2,4}$', '900x900'),
    ('repo:code', '^[A-Z][A-Z0-9_]{0,39}$', 'A'),
    ('repo:code', '^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$', '0'),
    ('repo:code', '^[A-Za-z0-9][A-Za-z0-9._+:-]{0,159}$', '0'),
    ('repo:code', '^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', '0'),
    ('repo:code', '^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$', '0'),
    ('repo:code', '^[A-Za-z0-9_.-]+$', '0'),
    ('repo:code', '^[A-Za-z0-9_.-]{1,128}$', '0'),
    ('repo:code', '^[A-Za-z0-9_]{1,32}$', '0'),
    ('repo:code', '^[A-Za-z_][A-Za-z0-9_]*$', 'a'),
    ('repo:code', '^[a-z][a-z0-9._-]{0,63}$', 'a'),
    ('repo:code', '^\\.spool_\\d{8}_\\d{6}_\\d+(?:_\\d+)?$', '.spool_00000000_000000_0'),
    ('repo:code', '^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}(?:\\.\\d{1,6})?Z$', '0000-00-00T00:00:00Z'),
    ('repo:code', '^\\s*(?P<column>[A-Za-z_][A-Za-z0-9_]*)\\s*(?P<operator>>=|<=|!=|<>|=|>|<)\\s*(?P<value>\'[^\']*\'|\\"[^\\"]*\\"|true|false|null|none|-?\\d+(?:\\.\\d+)?)\\s*$', "a>=''"),
    ('repo:code', '^\\s*select\\s+\\*\\s+from\\s+df(?:\\s+where\\s+(?P<where>.+))?\\s*$', 'select * from df'),
    ('repo:code', '^uv (?P<version>[0-9][A-Za-z0-9.+-]*)(?: \\((?:[0-9a-f]{7,40} \\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\\d|3[01]) )?(?:x86_64-unknown-linux-gnu|x86_64-pc-windows-msvc|aarch64-apple-darwin)\\))?$', 'uv 0'),
    ('repo:code', '^uv 0\\.11\\.29(?:\\s|$)', 'uv 0.11.29 '),
    ('repo:code', '^viewer_commands_\\d{8}_\\d{6}_\\d+(?:_\\d+)?\\.log$', 'viewer_commands_00000000_000000_0.log'),
    ('repo:code', '^上移排序优先级 (?P<priority>\\d+)$', '上移排序优先级 0'),
    ('repo:code', '^下移排序优先级 (?P<priority>\\d+)$', '下移排序优先级 0'),
    ('repo:code', '^不支持的一元运算符: (?P<value>.*)$', '不支持的一元运算符: '),
    ('repo:code', '^不支持的公式节点: (?P<value>.*)$', '不支持的公式节点: '),
    ('repo:code', '^不支持的函数: (?P<value>.*)$', '不支持的函数: '),
    ('repo:code', '^不支持的匹配方式: (?P<value>.*)$', '不支持的匹配方式: '),
    ('repo:code', '^不支持的查找范围: (?P<value>.*)$', '不支持的查找范围: '),
    ('repo:code', '^不支持的目标类型: (?P<value>.*)$', '不支持的目标类型: '),
    ('repo:code', '^不支持的质控名单筛选任务: (?P<value>.*)$', '不支持的质控名单筛选任务: '),
    ('repo:code', '^不支持的质控名单筛选阶段: (?P<value>.*)$', '不支持的质控名单筛选阶段: '),
    ('repo:code', '^不支持的运算符: (?P<value>.*)$', '不支持的运算符: '),
    ('repo:code', '^全部质控名单 · (?P<count>[\\d,]+) 条$', '全部质控名单 · 0 条'),
    ('repo:code', '^公式不能超过 (?P<count>[\\d,]+) 个字符$', '公式不能超过 0 个字符'),
    ('repo:code', '^公式嵌套不能超过 (?P<count>[\\d,]+) 层$', '公式嵌套不能超过 0 层'),
    ('repo:code', '^公式有 (?P<count>\\d+) 行无法处理（(?P<examples>.*)）$', '公式有 0 行无法处理（）'),
    ('repo:code', '^公式有效 · 引用 (?P<count>\\d+) 列$', '公式有效 · 引用 0 列'),
    ('repo:code', '^公式条件必须得到真或假（例如 \\[fd_mean\\] > 0\\.5），现在得到的是 (?P<dtype>.+) 类型的值$', '公式条件必须得到真或假（例如 [fd_mean] > 0.5），现在得到的是 0 类型的值'),
    ('repo:code', '^公式节点不能超过 (?P<count>[\\d,]+) 个$', '公式节点不能超过 0 个'),
    ('repo:code', '^公式解析失败: (?P<value>.*)$', '公式解析失败: '),
    ('repo:code', '^公式语法错误（第 (?P<line>\\d+) 行，第 (?P<column>\\d+) 列）$', '公式语法错误（第 0 行，第 0 列）'),
    ('repo:code', '^共 (?P<rows>[0-9,]+) 行 · 出错 (?P<errors>[0-9,]+) 行 · 结果为空 (?P<empty>[0-9,]+) 行$', '共 0 行 · 出错 0 行 · 结果为空 0 行'),
    ('repo:code', '^共 (?P<rows>[0-9,]+) 行$', '共 0 行'),
    ('repo:code', '^关联规则已保存，但界面刷新失败：(?P<value>.*)$', '关联规则已保存，但界面刷新失败：'),
    ('repo:code', '^写入的列：(?P<written>\\d+)/(?P<total>\\d+) 列$', '写入的列：0/0 列'),
    ('repo:code', '^写入的列：全部 (?P<count>\\d+) 列$', '写入的列：全部 0 列'),
    ('repo:code', '^函数尚未实现: (?P<value>.*)$', '函数尚未实现: '),
    ('repo:code', '^列 (?P<visible>\\d+)/(?P<total>\\d+)$', '列 0/0'),
    ('repo:code', '^列不能同时隐藏和固定：(?P<value>.*)$', '列不能同时隐藏和固定：'),
    ('repo:code', "^列名 '(?P<value>.*)' 包含空格或标点，不能直接用于表达式$", "列名 '' 包含空格或标点，不能直接用于表达式"),
    ('repo:code', '^列显示 \\((?P<shortcut>[A-Za-z0-9+]+)\\)$', '列显示 (0)'),
    ('repo:code', '^列显示 \\((?P<visible>\\d+)/(?P<total>\\d+)\\)$', '列显示 (0/0)'),
    ('repo:code', '^列设置中包含未知列：(?P<value>.*)$', '列设置中包含未知列：'),
    ('repo:code', '^删除列 \\((?P<shortcut>[A-Za-z0-9+]+)\\)$', '删除列 (0)'),
    ('repo:code', '^删除常量 (?P<value>.*)？该操作不可撤销。$', '删除常量 ？该操作不可撤销。'),
    ('repo:code', '^删除排序优先级 (?P<priority>\\d+)$', '删除排序优先级 0'),
    ('repo:code', '^删除模块 (?P<value>.*)？该操作不可撤销。$', '删除模块 ？该操作不可撤销。'),
    ('repo:code', '^删除筛选条件 (?P<value>.*)$', '删除筛选条件 '),
    ('repo:code', '^删除筛选组 (?P<group>.+)$', '删除筛选组 0'),
    ('repo:code', '^删除行 \\((?P<shortcut>[A-Za-z0-9+]+)\\)$', '删除行 (0)'),
    ('repo:code', '^匹配 (?P<count>[\\d,]+)$', '匹配 0'),
    ('repo:code', '^匹配 (?P<matched>[\\d,]+) · 新增 (?P<added>[\\d,]+) · 冲突 (?P<conflicts>[\\d,]+)$', '匹配 0 · 新增 0 · 冲突 0'),
    ('repo:code', '^匹配值为空 (?P<count>[\\d,]+)$', '匹配值为空 0'),
    ('repo:code', '^匹配值重复 (?P<count>[\\d,]+)$', '匹配值重复 0'),
    ('repo:code', '^单列字段名不合法: (?P<name>.*)（只能包含字母、数字和下划线，且不能以数字开头）$', '单列字段名不合法: （只能包含字母、数字和下划线，且不能以数字开头）'),
    ('repo:code', '^取消导出 \\((?P<shortcut>[A-Za-z0-9+]+)\\)$', '取消导出 (0)'),
    ('repo:code', '^取消登记 (?P<name>.+)？项目文件不会被删除。$', '取消登记 0？项目文件不会被删除。'),
    ('repo:code', '^只在名单里 (?P<count>[\\d,]+)$', '只在名单里 0'),
    ('repo:code', '^名单中没对上 (?P<count>[\\d,]+)$', '名单中没对上 0'),
    ('repo:code', '^名字 (?P<name>.*) 与现有模块重复，已改为 (?P<suggested>.*)；确认或修改后再点保存。$', '名字  与现有模块重复，已改为 ；确认或修改后再点保存。'),
    ('repo:code', '^名字与当前模块 (?P<name>.*) 相同。以 (?P<suggested>.*) 为名保存一个副本？$', '名字与当前模块  相同。以  为名保存一个副本？'),
    ('repo:code', '^向筛选组 (?P<group>.+) 添加条件$', '向筛选组 0 添加条件'),
    ('repo:code', '^启动失败：(?P<value>.*)$', '启动失败：'),
    ('repo:code', '^启用筛选条件 (?P<suffix>.+)$', '启用筛选条件 0'),
    ('repo:code', '^备注：(?P<value>.*)$', '备注：'),
    ('repo:code', '^对上 (?P<count>[\\d,]+)$', '对上 0'),
    ('repo:code', '^导入草稿 — (?P<name>.+)$', '导入草稿 — 0'),
    ('repo:code', '^导出… \\((?P<shortcut>[A-Za-z0-9+]+)\\)$', '导出… (0)'),
    ('repo:code', '^将从当前导入草稿删除 (?P<count>[\\d,]+) 行。\\n现有评分记录不会被删除。是否继续？$', '将从当前导入草稿删除 0 行。\n现有评分记录不会被删除。是否继续？'),
    ('repo:code', '^将从当前导入草稿删除列“(?P<column>.*)”。\\n现有评分记录不会被删除。是否继续？$', '将从当前导入草稿删除列“”。\n现有评分记录不会被删除。是否继续？'),
    ('repo:code', '^将从质控总名单删除 (?P<count>[\\d,]+) 列：(?P<columns_list>.*)。\\n现有评分记录不会被删除。是否继续？$', '将从质控总名单删除 0 列：。\n现有评分记录不会被删除。是否继续？'),
    ('repo:code', '^将从质控总名单删除 (?P<count>[\\d,]+) 行。\\n现有评分记录不会被删除。是否继续？$', '将从质控总名单删除 0 行。\n现有评分记录不会被删除。是否继续？'),
    ('repo:code', '^将从质控总名单删除列“(?P<column>.*)”。\\n现有评分记录不会被删除。是否继续？$', '将从质控总名单删除列“”。\n现有评分记录不会被删除。是否继续？'),
    ('repo:code', '^将常量 (?P<value>.*) 保存为安装模板？$', '将常量  保存为安装模板？'),
    ('repo:code', '^将当前模块 (?P<value>.*) 保存为安装模板？$', '将当前模块  保存为安装模板？'),
    ('repo:code', '^已从质控总名单删除 (?P<count>[\\d,]+) 列：(?P<columns_list>.*)；评分记录已保留$', '已从质控总名单删除 0 列：；评分记录已保留'),
    ('repo:code', '^已从质控总名单删除 (?P<count>[\\d,]+) 行；评分记录已保留$', '已从质控总名单删除 0 行；评分记录已保留'),
    ('repo:code', '^已从质控总名单删除列：(?P<column>.*)；评分记录已保留$', '已从质控总名单删除列：；评分记录已保留'),
    ('repo:code', '^已写入质控总名单，共 (?P<count>[\\d,]+) 条$', '已写入质控总名单，共 0 条'),
    ('repo:code', '^已删除 (?P<count>[\\d,]+) 行导入草稿；尚未写入$', '已删除 0 行导入草稿；尚未写入'),
    ('repo:code', '^已删除导入草稿列：(?P<column>.*)；尚未写入$', '已删除导入草稿列：；尚未写入'),
    ('repo:code', '^已加载项目：(?P<value>.*)$', '已加载项目：'),
    ('repo:code', '^已启动质控：(?P<value>.*)$', '已启动质控：'),
    ('repo:code', '^已增加 (?P<count>[\\d,]+) 行导入草稿；尚未写入$', '已增加 0 行导入草稿；尚未写入'),
    ('repo:code', '^已导出 (?P<rows>[\\d,]+) 行 · (?P<name>.*)$', '已导出 0 行 · '),
    ('repo:code', '^已更新质控名单：(?P<value>.*)$', '已更新质控名单：'),
    ('repo:code', '^已生成列：(?P<value>.*)$', '已生成列：'),
    ('repo:code', '^已生成导入草稿列：(?P<name>.+)；尚未写入$', '已生成导入草稿列：0；尚未写入'),
    ('repo:code', '^已生成质控总名单列：(?P<value>.*)$', '已生成质控总名单列：'),
    ('repo:code', '^已筛选：(?P<count>[\\d,]+) 条$', '已筛选：0 条'),
    ('repo:code', '^已读取 (?P<rows>[\\d,]+) 条、(?P<columns>[\\d,]+) 列；尚未写入$', '已读取 0 条、0 列；尚未写入'),
    ('repo:code', '^已选原始第 (?P<row>[\\d,]+) 行$', '已选原始第 0 行'),
    ('repo:code', '^当前模块筛选匹配 (?P<count>[\\d,]+) 条$', '当前模块筛选匹配 0 条'),
    ('repo:code', '^排序 \\((?P<count>\\d+)\\)$', '排序 (0)'),
    ('repo:code', '^排序 \\((?P<shortcut>[A-Za-z0-9+]+)\\)$', '排序 (0)'),
    ('repo:code', '^排序优先级 (?P<priority>\\d+) 的公式$', '排序优先级 0 的公式'),
    ('repo:code', '^排序优先级 (?P<priority>\\d+) 的列$', '排序优先级 0 的列'),
    ('repo:code', '^排序优先级 (?P<priority>\\d+) 的方向$', '排序优先级 0 的方向'),
    ('repo:code', '^排序公式的结果类型不一致（(?P<kinds>.+)），无法比较大小；可以用 TEXT 或 VALUE 把结果统一成一种类型$', '排序公式的结果类型不一致（0），无法比较大小；可以用 TEXT 或 VALUE 把结果统一成一种类型'),
    ('repo:code', '^新增列 \\((?P<shortcut>[A-Za-z0-9+]+)\\)$', '新增列 (0)'),
    ('repo:code', '^新增列预览 — (?P<name>.+)$', '新增列预览 — 0'),
    ('repo:code', '^新条目 (?P<count>[\\d,]+)$', '新条目 0'),
    ('repo:code', '^无法打开项目目录: (?P<value>.*)$', '无法打开项目目录: '),
    ('repo:code', '^未知函数: (?P<value>.*)$', '未知函数: '),
    ('repo:code', '^未知列: (?P<value>.*)$', '未知列: '),
    ('repo:code', '^未知快捷模板: (?P<value>.*)$', '未知快捷模板: '),
    ('repo:code', '^查找 \\((?P<shortcut>[A-Za-z0-9+]+)\\)$', '查找 (0)'),
    ('repo:code', '^模板库中已存在同名常量模板 (?P<value>.*)。用当前值覆盖它？$', '模板库中已存在同名常量模板 。用当前值覆盖它？'),
    ('repo:code', '^模板库中已存在同名模板 (?P<value>.*)。用当前模块内容覆盖它？$', '模板库中已存在同名模板 。用当前模块内容覆盖它？'),
    ('repo:code', '^正在导出 (?P<done>[\\d,]+) / (?P<total>[\\d,]+) 行…$', '正在导出 0 / 0 行…'),
    ('repo:code', '^每个筛选组最多包含 (?P<count>\\d+) 个条件$', '每个筛选组最多包含 0 个条件'),
    ('repo:code', '^没对上 (?P<count>[\\d,]+)$', '没对上 0'),
    ('repo:code', '^没有匹配的 easyqcid：(?P<value>.*)$', '没有匹配的 easyqcid：'),
    ('repo:code', '^没有可用的模块副本名字：(?P<name>.*)$', '没有可用的模块副本名字：'),
    ('repo:code', '^示例：(?P<row>.*) → (?P<value>.*)$', '示例： → '),
    ('repo:code', '^示例：(?P<value>.*)$', '示例：'),
    ('repo:code', '^移除筛选 (?P<value>.*)$', '移除筛选 '),
    ('repo:code', '^第 (?P<index>\\d+) 组$', '第 0 组'),
    ('repo:code', '^第 (?P<start>[\\d,]+)–(?P<end>[\\d,]+) 行$', '第 0–0 行'),
    ('repo:code', '^第 (\\d+) 行$', '第 0 行'),
    ('repo:code', '^筛选 \\((?P<count>\\d+)\\)$', '筛选 (0)'),
    ('repo:code', '^筛选 \\((?P<shortcut>[A-Za-z0-9+]+)\\)$', '筛选 (0)'),
    ('repo:code', '^筛选最多包含 (?P<count>\\d+) 个条件$', '筛选最多包含 0 个条件'),
    ('repo:code', '^筛选最多包含 (?P<count>\\d+) 个组$', '筛选最多包含 0 个组'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的值$', '筛选条件 0 的值'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的公式$', '筛选条件 0 的公式'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的列$', '筛选条件 0 的列'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的判断方式$', '筛选条件 0 的判断方式'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的多个值，每行一个$', '筛选条件 0 的多个值，每行一个'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的日期时间$', '筛选条件 0 的日期时间'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的结束值$', '筛选条件 0 的结束值'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的结束日期时间$', '筛选条件 0 的结束日期时间'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的起始值$', '筛选条件 0 的起始值'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的起始日期时间$', '筛选条件 0 的起始日期时间'),
    ('repo:code', '^筛选条件 (?P<suffix>.+) 的选项$', '筛选条件 0 的选项'),
    ('repo:code', '^筛选条件 (?P<value>.*) 错误$', '筛选条件  错误'),
    ('repo:code', '^筛选组 (?P<group>.+) 的组内关系$', '筛选组 0 的组内关系'),
    ('repo:code', '^筛选组 (?P<group>.+) 错误$', '筛选组 0 错误'),
    ('repo:code', '^筛选质控名单：(?P<module>.*)$', '筛选质控名单：'),
    ('repo:code', '^索引 (?P<index>[^:]+): (?P<message>.*)$', '索引 0: '),
    ('repo:code', '^编号为空 (?P<count>[\\d,]+)$', '编号为空 0'),
    ('repo:code', '^编号重复 (?P<count>[\\d,]+)$', '编号重复 0'),
    ('repo:code', '^质控总名单不能删除 (?P<column>.*)$', '质控总名单不能删除 '),
    ('repo:code', '^质控总名单不能删除受保护列: (?P<value>.*)$', '质控总名单不能删除受保护列: '),
    ('repo:code', '^质控总名单列不存在或已变化: (?P<value>.*)$', '质控总名单列不存在或已变化: '),
    ('repo:code', '^质控总名单行不存在或已变化: (?P<value>.*)$', '质控总名单行不存在或已变化: '),
    ('repo:code', '^质控总名单：(?P<module>.*)$', '质控总名单：'),
    ('repo:code', '^质控操作：(?P<value>.*)$', '质控操作：'),
    ('repo:code', '^质控标签: (?P<value>.*)$', '质控标签: '),
    ('repo:code', '^质控模块不存在: (?P<value>.*)$', '质控模块不存在: '),
    ('repo:code', '^这个质控名单筛选用到了自定义函数 (?P<names>.+)。自定义函数保存在本机的函数库里：换一台电脑、或在函数库中删除或修改这些函数后，这个模块的名单可能无法计算或结果不同。仍要保存吗？$', '这个质控名单筛选用到了自定义函数 0。自定义函数保存在本机的函数库里：换一台电脑、或在函数库中删除或修改这些函数后，这个模块的名单可能无法计算或结果不同。仍要保存吗？'),
    ('repo:code', '^项目加载失败；请返回项目管理页重新加载。\\n(?P<detail>[\\s\\S]+)$', '项目加载失败；请返回项目管理页重新加载。\n0'),
    ('repo:code', '^项目目录不存在: (?P<value>.*)$', '项目目录不存在: '),
    ('repo:code', '^项目管理，当前项目 (?P<value>.*)$', '项目管理，当前项目 '),
    ('repo:code', '^项目预览信息不可用：(?P<value>.*)$', '项目预览信息不可用：'),
    ('repo:code', '^预览搜索完成，匹配 (?P<count>[\\d,]+) 条$', '预览搜索完成，匹配 0 条'),
    ('repo:code', '_\\d+$', '_0'),
    ('repo:code', '直接执行不支持 Shell 分隔符 (?P<separators>(?:「[;&|]」|「换行」)(?:、(?:「[;&|]」|「换行」))*)：多命令请改用 MULTICMD 与 ;\\| 分隔，或改用 Shell 或批处理执行（该字符放入引号内可作普通字符）', '直接执行不支持 Shell 分隔符 「;」：多命令请改用 MULTICMD 与 ;| 分隔，或改用 Shell 或批处理执行（该字符放入引号内可作普通字符）'),
    # repo:tests
    ('repo:tests', '(?m)^      platform:\\n        description: Select the hosted platform family\\n        required: true\\n        default: ubuntu\\n        type: choice\\n        options:\\n          - ubuntu\\n          - windows\\n          - macos\\n          - all$', '      platform:\n        description: Select the hosted platform family\n        required: true\n        default: ubuntu\n        type: choice\n        options:\n          - ubuntu\n          - windows\n          - macos\n          - all'),
    ('repo:tests', "(?m)^  push:\\n    branches:\\n      - main\\n      - 'verification/ubuntu/\\*\\*'\\n      - 'verification/windows/\\*\\*'\\n      - 'verification/macos/\\*\\*'$", "  push:\n    branches:\n      - main\n      - 'verification/ubuntu/**'\n      - 'verification/windows/**'\n      - 'verification/macos/**'"),
    ('repo:tests', '(?m)^\\s+- uses:', ' - uses:'),
    ('repo:tests', '(?m)^\\s+- uses: ([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)@([0-9a-f]{40})$', ' - uses: 0/0@0000000000000000000000000000000000000000'),
    ('repo:tests', '(?m)^permissions:\\n\\s+contents: read$', 'permissions:\n contents: read'),
    ('repo:tests', '(?ms)^      - name: Select CI matrix\\n.*?^        run: \\|\\n(?P<script>(?:(?:          [^\\n]*)?\\n)+?)(?=^  [a-zA-Z0-9_-]+:\\n|\\Z)', '      - name: Select CI matrix\n        run: |\n\n'),
    ('repo:tests', "<<'EASYQC_NORMALIZE'\\n(.*?)\\nEASYQC_NORMALIZE", "<<'EASYQC_NORMALIZE'\n\nEASYQC_NORMALIZE"),
    ('repo:tests', '@[0-9a-f]{40}$', '@0000000000000000000000000000000000000000'),
    ('repo:tests', 'Prepare exact CI request\\n\\s+env:\\n\\s+EASYQC_LOG_DIR: \\$\\{\\{ runner\\.temp \\}\\}/easyqc-logs-\\$\\{\\{ matrix\\.row_id \\}\\}', 'Prepare exact CI request\n env:\n EASYQC_LOG_DIR: ${{ runner.temp }}/easyqc-logs-${{ matrix.row_id }}'),
    ('repo:tests', 'Run and normalize CI verification\\n\\s+env:\\n\\s+EASYQC_LOG_DIR: \\$\\{\\{ runner\\.temp \\}\\}/easyqc-logs-\\$\\{\\{ matrix\\.row_id \\}\\}', 'Run and normalize CI verification\n env:\n EASYQC_LOG_DIR: ${{ runner.temp }}/easyqc-logs-${{ matrix.row_id }}'),
    ('repo:tests', '[<>=!~\\[]', '['),
    ('repo:tests', '[\u3000-〿㐀-\u9fff\uff00-\uffef]', '中'),
    ('repo:tests', '[㐀-䶿一-\u9fff豈-\ufaff\u3000-〿！-／：-＠［-｀｛-･]', '中'),
    ('repo:tests', '[㐀-\u9fff]', '中'),
    ('repo:tests', '[㐀-\u9fff\u3000-〿\uff00-\uffef]', '中'),
    ('repo:tests', '[一-\u9fff]', '中'),
    ('repo:tests', '\\.open\\(\\)\\s*$|setModal\\(True\\)|\\.exec\\(\\)', '.open()'),
    ('repo:tests', '^\\s*-?\\s*uses:\\s*([^\\s]+)\\s*$', 'uses:0'),
    ('repo:tests', '^\\| (UI-[A-Z0-9]+-[0-9]{2}) \\|', '| UI-0-00 |'),
    ('repo:tests', 'e\\.g\\.|for example|such as', 'e.g.'),
    ('repo:tests', 'ra', 'ra'),
    ('repo:tests', '质控', '质控'),
    # ticket:acceptance
    ('ticket:acceptance', '(\\d{1,3}\\.){3}\\d{1,3}', '10.0.0.1'),
    ('ticket:acceptance', '(\\w+)\\s+\\1', 'x x'),
    ('ticket:acceptance', '(a[)+])+b', 'a)+]+b'),
    ('ticket:acceptance', '(ab)+', 'abab'),
    ('ticket:acceptance', '[+*]+', '+*'),
    ('ticket:acceptance', '\\(a\\)+', '(a)(a)'),
    ('ticket:acceptance', 'a+b+', 'aabb'),
    # common:anchor
    ('common:anchor', '(?m)^\\s*\\d+\\.\\s', '1. a\n2. b'),
    ('common:anchor', '(?m)^cc-\\d+$', 'x\ncc-01'),
    ('common:anchor', '(?s).*', 'a\nb'),
    ('common:anchor', '(?x)^ ( sub | ses ) - \\d+ $ # verbose', 'sub-01'),
    ('common:anchor', '\\Axyz\\Z', 'xyz'),
    ('common:anchor', '\\Babc', 'xabc'),
    ('common:anchor', '\\bword\\b', 'a word here'),
    ('common:anchor', '^$', ''),
    ('common:anchor', '^(?:^|\\s)\\d+', '12 34'),
    ('common:anchor', '^.*$', 'anything'),
    ('common:anchor', '^[\\s]*$', '\t\n'),
    ('common:anchor', '^\\s*$', '   '),
    ('common:anchor', '^\\s*[-+]?\\d+\\s*$', ' 42 '),
    ('common:anchor', '^\\s*\\S+\\s*$', '  x  '),
    ('common:anchor', '^abc', 'abcd'),
    ('common:anchor', '^abc$', 'abc'),
    ('common:anchor', 'abc$', 'xabc'),
    # common:class
    ('common:class', '(?a)\\w+', 'ab_1'),
    ('common:class', '(?u)\\w+', 'ab1中'),
    ('common:class', '[()[\\]{}]+', '([]){}'),
    ('common:class', '[-a-z]+', '-az'),
    ('common:class', '[A-Za-z0-9_]+', 'Ab_9'),
    ('common:class', '[[:alpha:]]+', 'a:b'),
    ('common:class', '[\\W_]+', ' !'),
    ('common:class', '[\\d\\-]+', '12-3'),
    ('common:class', '[\\da-f]+', 'a1'),
    ('common:class', '[\\d一二三]+', '一2'),
    ('common:class', '[\\s\\S]+', 'a\nb'),
    ('common:class', '[\\u3000-\\u303f]', '、'),
    ('common:class', '[\\u4e00-\\u9fff]+', '评分'),
    ('common:class', '[\\w.\\-]+', 'a.b-c'),
    ('common:class', '[\\x20-\\x7e]+', 'a b~'),
    ('common:class', '[]a]+', ']a'),
    ('common:class', '[^\\D]+', '12'),
    ('common:class', '[^\\W\\d_]+', 'abc'),
    ('common:class', '[^\\w\\s]+', '!!!'),
    ('common:class', '[^\\x00-\\x1f]+', 'ok'),
    ('common:class', '[^]]+', 'ab'),
    ('common:class', '[^abc]+', 'xyz'),
    ('common:class', '[a-c[h-j]]+', 'abh'),
    ('common:class', '[a^]+', 'a^'),
    ('common:class', '[abc]+', 'cabbage'),
    ('common:class', '[一-龥]+', '汉字'),
    # common:contact
    ('common:contact', '^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,}$', 'a-b.example.org'),
    ('common:contact', '^(?:\\+?86)?1[3-9]\\d{9}$', '+8613812345678'),
    ('common:contact', '^(?:\\d{1,3}\\.){3}\\d{1,3}$', '192.168.1.10'),
    ('common:contact', '^(?:https?|ftp)://[^\\s]+$', 'ftp://ex.org/f'),
    ('common:contact', '^([0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}$', '2001:0db8:85a3:0000:0000:8a2e:0370:7334'),
    ('common:contact', '^([a-z0-9-]+\\.)+[a-z]{2,}$', 'sub.example.com'),
    ('common:contact', '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$', 'sub01@example.com'),
    ('common:contact', '^[\\w.+-]+@[\\w-]+\\.[\\w.-]+$', 'a.b+c@ex-ample.co.uk'),
    ('common:contact', '^\\+?[1-9]\\d{1,14}$', '+14155552671'),
    ('common:contact', '^\\d{1,3}\\.\\d{1,3}\\.\\d{1,3}\\.\\d{1,3}$', '10.0.0.2'),
    ('common:contact', '^\\d{17}[\\dXx]$', '11010119900307001X'),
    ('common:contact', '^https?://[^\\s/$.?#].[^\\s]*$', 'https://example.com/a?b=1'),
    # common:datetime
    ('common:datetime', '\\d{4}-\\d{2}-\\d{2}', 'done on 2026-12-17 by rater 2'),
    ('common:datetime', '^(?:(?:19|20)\\d{2})-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\\d|3[01])$', '2026-12-17'),
    ('common:datetime', '^(?:[01]?\\d|2[0-3]):[0-5]\\d(?::[0-5]\\d)?$', '23:59:01'),
    ('common:datetime', '^\\d+(?:\\.\\d+)?\\s*(?:ms|s)$', '250ms'),
    ('common:datetime', '^\\d{2}/\\d{2}/\\d{4}$', '12/17/2026'),
    ('common:datetime', '^\\d{2}:\\d{2}:\\d{2}$', '10:20:30'),
    ('common:datetime', '^\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}$', '2026-12-17 10:20:30'),
    ('common:datetime', '^\\d{4}-\\d{2}-\\d{2}$', '2026-12-17'),
    ('common:datetime', '^\\d{4}-\\d{2}-\\d{2}[T ]\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?(?:Z|[+-]\\d{2}:?\\d{2})?$', '2026-12-17T10:20:30.123+08:00'),
    ('common:datetime', '^\\d{4}/\\d{1,2}/\\d{1,2}$', '2026/12/17'),
    ('common:datetime', '^\\d{8}$', '20261217'),
    # common:escape
    ('common:escape', '(?:ab){2,3}', 'ababab'),
    ('common:escape', '.{0,5}', 'ab'),
    ('common:escape', '[\\]]', ']'),
    ('common:escape', '[a-z]{3,}', 'abcde'),
    ('common:escape', '\\(.*\\)', '(x)'),
    ('common:escape', '\\(a\\)', '(a)'),
    ('common:escape', '\\*{2}', '**'),
    ('common:escape', '\\.\\*', '.*'),
    ('common:escape', '\\?', '?'),
    ('common:escape', '\\N{LATIN SMALL LETTER A}', 'a'),
    ('common:escape', '\\[.*?\\]', '[x]'),
    ('common:escape', '\\\\', 'a\\b'),
    ('common:escape', '\\d+\\.\\d+', '1.5'),
    ('common:escape', '\\d{2,4}', '1234'),
    ('common:escape', '\\d{4}-\\d{2}', '2026-12'),
    ('common:escape', '\\t', 'a\tb'),
    ('common:escape', '\\u00e9', 'é'),
    ('common:escape', '\\x41\\101', 'AA'),
    ('common:escape', '\\{2\\}', '{2}'),
    ('common:escape', '\\|', 'a|b'),
    ('common:escape', 'a\\+b', 'a+b'),
    ('common:escape', 'a\\{', 'a{'),
    ('common:escape', 'a{3}', 'aaa'),
    ('common:escape', 'x{,5}', 'xxx'),
    ('common:escape', 'x{2,}?', 'xxx'),
    # common:file
    ('common:file', '(?i)\\.(jpg|jpeg|png|gif|bmp)$', 'photo.JPG'),
    ('common:file', '\\.(?:csv|tsv|txt)$', 'list.csv'),
    ('common:file', '\\.nii(?:\\.gz)?$', 'sub-01_T1w.nii.gz'),
    ('common:file', '^(?!\\.).+\\.[A-Za-z0-9]+$', 'data.csv'),
    ('common:file', '^(?:/[^/]+)+$', '/data/sub-01/T1w.nii'),
    ('common:file', '^(?:[\\w.-]+/)+[\\w.-]+$', 'data/sub-01/a.nii.gz'),
    ('common:file', '^(?:[^/]+/)*[^/]+$', 'a/b/c.txt'),
    ('common:file', '^(?:\\d+\\.)+\\s+.+$', '1. item'),
    ('common:file', '^[A-Za-z]:\\\\(?:[^\\\\/:*?\\"<>|\\r\\n]+\\\\)*[^\\\\/:*?\\"<>|\\r\\n]*$', 'C:\\data\\sub-01\\T1w.nii'),
    ('common:file', '^[^/\\\\]+$', 'file.txt'),
    # common:group
    ('common:group', '((?:a|b)c)+d', 'abcad'),
    ('common:group', '(<)?(\\w+)(?(1)>|)', '<a>'),
    ('common:group', '(?:\\b\\w+\\b)+\\s', 'ab cd '),
    ('common:group', '(?:ab)+c', 'ababc'),
    ('common:group', '(?:a|b)+c', 'abbac'),
    ('common:group', '(?:car|cat|cart)', 'cart'),
    ('common:group', '(?<!\\d)(\\d{3})-(\\d{4})', 'a 123-4567'),
    ('common:group', '(?<=sub-)\\d+', 'sub-01'),
    ('common:group', '(?P<word>\\w+) (?P=word)', 'hi hi'),
    ('common:group', '(?i)(?:yes|no)', 'YES'),
    ('common:group', '([\'\\"]).*?\\1', "'quoted'"),
    ('common:group', '(\\w+)\\s+\\1', 'hello hello'),
    ('common:group', '(a)(b)\\2\\1', 'abba'),
    ('common:group', '<(\\w+)>.*?</\\1>', '<b>x</b>'),
    ('common:group', '\\b(?<!\\d)\\d+\\b', 'a 12 b'),
    ('common:group', '\\w+(?=,)', 'a, b'),
    ('common:group', '^(?!.*\\.\\.).+$', 'abc'),
    ('common:group', '^(?=.*[A-Z])(?=.*\\d).{8,}$', 'Abcdef12'),
    ('common:group', '^(a)?(?(1)b|c)$', 'ab'),
    ('common:group', 'cat|dog', 'hotdog'),
    ('common:group', 'foo(?!bar)', 'foobaz'),
    # common:lazy
    ('common:lazy', '".*?"', 'say "hi" now'),
    ('common:lazy', '<a>(.*?)</a>', '<a>text</a>'),
    ('common:lazy', '[\\s\\S]*?x', 'a\nx'),
    ('common:lazy', '\\d+?', '12'),
    ('common:lazy', '^(?:a[0-9]*?)+$', 'a12a'),
    ('common:lazy', '^(\\w+?)_(\\d+)', 'DEMO_01'),
    ('common:lazy', '^\\w+?\\d', 'ab1'),
    # common:markup
    ('common:markup', '!\\[([^\\]]*)\\]\\(([^)]+)\\)', '![alt](img.png)'),
    ('common:markup', '(?:(?<=\\s)\\w+)+', ' ab cd'),
    ('common:markup', '(?:\\b\\w+)+', 'abcd'),
    ('common:markup', '(?:\\b\\w+\\b)+', 'ab cd'),
    ('common:markup', '(?:\\d+)(?:,(\\d+))*', '1,2,3'),
    ('common:markup', '(?:\\w+(?:,|$))+', 'ab,cd'),
    ('common:markup', '(?:\\w+(?=\\s))+\\s', 'ab cd '),
    ('common:markup', '(?:\\w+\\b)+', 'abcd'),
    ('common:markup', '(?:^|[\\s;&|(])([A-Za-z_]\\w*)=', 'x --flag=1'),
    ('common:markup', '(?<!\\$)\\{([^\\W\\d]\\w*)\\}', '{name}'),
    ('common:markup', ';\\s*', 'a; b'),
    ('common:markup', '<([a-z]+)(?:\\s[^>]*)?>', '<div class="x">'),
    ('common:markup', '</?[a-z][^>]*>', '</p>'),
    ('common:markup', '[ \\t]+', 'a \tb'),
    ('common:markup', '[,;]\\s*', 'a, b;c'),
    ('common:markup', '[-+]?(?:[0-9]*\\.[0-9]+|[0-9]+)(?:[eE][-+]?[0-9]+)?', 'x=1.5e-3'),
    ('common:markup', '[\\u3400-\\u9fff]', '汉字'),
    ('common:markup', '\\$(\\w+)', 'cost $total here'),
    ('common:markup', '\\$\\{(\\w+)\\}', '${HOME}'),
    ('common:markup', '\\*\\*([^*]+)\\*\\*', '**bold**'),
    ('common:markup', '\\[([^\\]]+)\\]\\(([^)]+)\\)', '[t](u)'),
    ('common:markup', '\\r?\\n', 'a\r\nb'),
    ('common:markup', '\\s*,\\s*', 'a , b'),
    ('common:markup', '^#{1,6}\\s+(.+)$', '## Title'),
    ('common:markup', '^(?:#|>|```|~~~|[-+*]\\s|[-*_]{3,}\\s*$|=+\\s*$)', '> quote'),
    ('common:markup', '^(?:[-*+]|\\d+\\.)\\s+', '- item'),
    ('common:markup', '`([^`]+)`', '`code`'),
    # common:number
    ('common:number', '^#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})$', '#1a2B3c'),
    ('common:number', '^(?:0|[1-9]\\d*)\\.(?:0|[1-9]\\d*)\\.(?:0|[1-9]\\d*)(?:-[0-9A-Za-z.-]+)?(?:\\+[0-9A-Za-z.-]+)?$', '1.2.3-alpha+001'),
    ('common:number', '^(?:[1-9]\\d?|1[01]\\d|120)$', '45'),
    ('common:number', '^-?\\d+(?:\\.\\d+)?$', '-3.14'),
    ('common:number', '^[+-]?(?:\\d+\\.?\\d*|\\.\\d+)(?:[eE][+-]?\\d+)?$', '1.5e-3'),
    ('common:number', '^[+-]?\\d{1,3}(?:,\\d{3})*(?:\\.\\d+)?$', '1,234,567.89'),
    ('common:number', '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$', '550e8400-e29b-41d4-a716-446655440000'),
    ('common:number', '^[0-9a-f]{32}$', 'd41d8cd98f00b204e9800998ecf8427e'),
    ('common:number', '^\\$\\d+\\.\\d{2}$', '$12.50'),
    ('common:number', '^\\d+(?:\\.\\d+)*$', '1.2.3'),
    ('common:number', '^\\d+(?:\\.\\d+)?\\s*(?:KB|MB|GB|TB)$', '12.5 MB'),
    ('common:number', '^\\d+(?:\\.\\d{1,2})?$', '12.50'),
    ('common:number', '^\\d{1,3}$', '45'),
    # common:qc-identifier
    ('common:qc-identifier', '(?i)sub-[a-z]+\\d+', 'SUB-ABC1'),
    ('common:qc-identifier', '^(?!drop_)\\w+$', 'keep_01'),
    ('common:qc-identifier', '^(?P<sub>[A-Za-z0-9]+)_(?P<run>\\d+)$', 'AB12_3'),
    ('common:qc-identifier', '^([A-Z]+)\\d+', 'STUDYAB0001_01_rest01'),
    ('common:qc-identifier', '^([A-Za-z]+)(\\d+)$', 'sub01'),
    ('common:qc-identifier', '^(sub|ctrl)_([0-9]{2,3})$', 'ctrl_012'),
    ('common:qc-identifier', '^(sub|ses)-\\d+$', 'ses-02'),
    ('common:qc-identifier', '^sub-([A-Za-z0-9]+)_ses-([A-Za-z0-9]+)', 'sub-01_ses-02_T1w'),
    ('common:qc-identifier', '^sub-[0-9]{2,3}$', 'sub-001'),
    ('common:qc-identifier', '_rest\\d+$', 'STUDYAB0001_01_rest01'),
    ('common:qc-identifier', 'sub-\\d+_ses-\\d+_\\w+_\\d+', 'sub-01_ses-02_T1w_1'),
    # common:word
    ('common:word', '(?<!\\d)\\d{3}(?!\\d)', 'a 123 b'),
    ('common:word', '(?i)\\b(\\w+)\\s+\\1\\b', 'The the'),
    ('common:word', '@(?:[A-Za-z0-9_]+)', 'hi @rater_1'),
    ('common:word', '\\b(\\w+) \\1\\b', 'hello hello'),
    ('common:word', '\\b(\\w+)\\s+\\1\\b', 'the the'),
    ('common:word', '\\b[A-Za-z_][\\w]*(?:\\.[A-Za-z_][\\w]*)+\\b', 'call a.b.c now'),
    ('common:word', '^(?: {2,}\\w+)+$', '  a  b'),
    ('common:word', '^(?:#[A-Za-z0-9_]+)+$', '#a#b'),
    ('common:word', '^(?:(?:\\d+)\\s*(?:h|m|s)\\s*)+$', '1h 2m3s'),
    ('common:word', '^(?:-?\\d+(?:\\.\\d+)?,\\s*)+-?\\d+(?:\\.\\d+)?$', '1, 2.5,3'),
    ('common:word', '^(?:[A-Z][a-z]*\\s?)+$', 'Ab Cd'),
    ('common:word', '^(?:[A-Z][a-z]+\\s*)+$', 'Ab Cd '),
    ('common:word', '^(?:[\\w\\s,;])+$', 'a, b;c'),
    ('common:word', '^(?:[a-z]+[0-9]+)+$', 'ab12cd34'),
    ('common:word', '^(?:\\d+(?:\\.\\d+)?\\s*(?:ms|s|Hz|%))+$', '12ms3.5Hz'),
    ('common:word', '^(?:\\d{1,2}:\\d{2})+$', '1:203:45'),
    ('common:word', '^(?:\\w+[.,;!?])+$', 'ab,cd;'),
    ('common:word', '^([A-Z][a-z]+)+$', 'AbCd'),
    ('common:word', '^[A-Z]{2,}\\d*$', 'AB12'),
    ('common:word', '^[A-Za-z]+$', 'abc'),
    ('common:word', '^[A-Za-z_][A-Za-z0-9_]*$', 'x_1'),
    ('common:word', '^[A-Za-z_]\\w*$', '_x1'),
    ('common:word', '^[a-z0-9]+(?:-[a-z0-9]+)*$', 'kebab-case-1'),
    ('common:word', '^[a-zA-Z ]+$', 'Ab C'),
    ('common:word', '^[a-z]+(?:,[a-z]+)*$', 'a,b,c'),
    ('common:word', '^[a-z]+(?:[A-Z][a-z]*)*$', 'myVarName'),
    ('common:word', '^[a-z]+(?:_[a-z]+)*$', 'snake_case'),
    # boundary:nested-linear
    ('boundary:nested-linear', '(?:[A-Za-z]+[a-z],)+', 'ab,cd,'),
    ('boundary:nested-linear', '(?:[a-z0-9-]{0,61}[a-z0-9]\\.)+', 'sub.example.com.'),
    ('boundary:nested-linear', '(?:[a-z0-9]+(?:-[a-z0-9]+)*\\.)+', 'sub-1.example.co.uk.'),
    ('boundary:nested-linear', '(?:[a-z]+[0-9]+[a-z])+', 'ab12cd34e'),
    ('boundary:nested-linear', '(?:[a-z]+[0-9]+[a-z]x)+y', 'ab12cx'),
    ('boundary:nested-linear', '(?:[a-z]+[a-z]_)+', 'ab_cd_'),
    ('boundary:nested-linear', '(?:[ab]+[a]x)+y', 'abax'),
    ('boundary:nested-linear', '(?:[ab]+bcd)+d', 'abbcd'),
    ('boundary:nested-linear', '(?:\\d{1,2}\\d:)+', '12:34:'),
    ('boundary:nested-linear', '([a-z]+_[0-9]+)+', 'ab_12_cd_34'),
    ('boundary:nested-linear', '<(?:[^>\\"\']|\\"[^\\"]*\\"|\'[^\']*\')+', '<a href="x" id=\'y\'>'),
    ('boundary:nested-linear', '\\b(?:[A-Za-z_]\\w*\\.)+[A-Za-z_]\\w*\\b', 'call pkg.mod.func now'),
    ('boundary:nested-linear', '^(?:#[0-9a-fA-F]{6}\\s*)+$', '#a1b2c3 #d4e5f6'),
    ('boundary:nested-linear', '^(?:(?:\\d{1,3}\\.){3}\\d{1,3}(?:,\\s*|$))+$', '10.0.0.1, 10.0.0.2'),
    ('boundary:nested-linear', '^(?:(?:ab)+c)+$', 'abcabc'),
    ('boundary:nested-linear', '^(?:(?:ab|a)+)$', 'aaba'),
    ('boundary:nested-linear', '^(?:(?:ab|a)+c)+$', 'abac'),
    ('boundary:nested-linear', '^(?:(?:ab|abc)+)$', 'ababc'),
    ('boundary:nested-linear', '^(?:(?:a|ab)+)$', 'aaba'),
    ('boundary:nested-linear', '^(?:(?:a|ab)+c)+$', 'abac'),
    ('boundary:nested-linear', '^(?:(?:a|b)*c)+$', 'ababc'),
    ('boundary:nested-linear', '^(?:(?:a|b)+c)+$', 'abbc'),
    ('boundary:nested-linear', '^(?:(?:foo|bar)+baz)+$', 'foobarbaz'),
    ('boundary:nested-linear', '^(?:(?:sub|ses|run)[-_]\\d+)+$', 'sub-01ses-02'),
    ('boundary:nested-linear', '^(?:,\\d+)+$', ',1,2'),
    ('boundary:nested-linear', '^(?:,\\d+\\s*)+$', ',1 ,2 '),
    ('boundary:nested-linear', '^(?:-[a-z]+)+$', '-a-b'),
    ('boundary:nested-linear', '^(?:.*\\n)+', 'a\nb\n'),
    ('boundary:nested-linear', '^(?:;[^;]*)+$', ';a;b'),
    ('boundary:nested-linear', '^(?:[A-Z][^.!?]*[.!?]\\s*)+$', 'Ab. Cd. Ef!'),
    ('boundary:nested-linear', '^(?:[A-Z][a-z]+(?: [A-Z][a-z]+)*)+$', 'Ab Cd Ef'),
    ('boundary:nested-linear', '^(?:[A-Z]{2,5}\\d*(?:-\\d+)?(?:,\\s*|$))+$', 'AB12, CD-3'),
    ('boundary:nested-linear', '^(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\\.)+[A-Za-z]{2,}$', 'My-Host.EXAMPLE'),
    ('boundary:nested-linear', '^(?:[A-Za-z]+)(?:-[A-Za-z0-9]+)*(?:_[A-Za-z0-9]+)*$', 'sub-01_rest'),
    ('boundary:nested-linear', '^(?:[\\w.-]+/?)$', 'a/b'),
    ('boundary:nested-linear', '^(?:[^()\\s]+\\([^()]*\\)(?:\\s*|$))+$', 'f(1) g(2,3)'),
    ('boundary:nested-linear', '^(?:[^,]+,)+[^,]+$', 'a,b,c'),
    ('boundary:nested-linear', '^(?:[^\\n]*\\n)+', 'a\nb\n'),
    ('boundary:nested-linear', '^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\\.)+[a-z]{2,}$', 'a-b.example.org'),
    ('boundary:nested-linear', '^(?:[a-z]+(?:-[a-z0-9]+)*\\.)+\\w+$', 'www.example.com'),
    ('boundary:nested-linear', '^(?:[a-z]+(?:[0-9]+[a-z]*)+)+(?:_[a-z]+)*$', 'a1b2c'),
    ('boundary:nested-linear', '^(?:[a-z]+(?:\\d+)?[=-])+[a-z]+$', 'a1=b2=c'),
    ('boundary:nested-linear', '^(?:[a-z]+=\\d+(?:;\\s*|$))+$', 'a=1;b=2'),
    ('boundary:nested-linear', '^(?:[a-z]+[0-9]*-(?:[a-z]+[0-9]*)+)+$', 'ab-12-cd-34'),
    ('boundary:nested-linear', '^(?:[a-z]+_[0-9]+)+$', 'ab_12cd_34'),
    ('boundary:nested-linear', '^(?:\\"[^\\"]*\\"|[^\\",]+)(?:,(?:\\"[^\\"]*\\"|[^\\",]+))*$', 'a,"b,c",d'),
    ('boundary:nested-linear', '^(?:\\([^()]*\\))+$', '(a)(b)'),
    ('boundary:nested-linear', '^(?:\\.?\\d)+$', '1.2'),
    ('boundary:nested-linear', '^(?:\\[[^\\]]*\\])+$', '[a][b]'),
    ('boundary:nested-linear', '^(?:\\d+(?:\\.\\d+)?(?:,\\s*|$))+$', '1, 2.5,3'),
    ('boundary:nested-linear', '^(?:\\d+(?:\\.\\d+)?(?:\\s*(?:ms|s))?(?:,\\s*|$))+$', '12ms, 3.5, 2s'),
    ('boundary:nested-linear', '^(?:\\d+(?:\\.\\d+)?(?:e[+-]?\\d+)?(?:\\s*[,;]\\s*|$))+$', '1.5e-3, 2; 3'),
    ('boundary:nested-linear', '^(?:\\d+(?:\\.\\d+)?-\\d+(?:\\.\\d+)?)(?:,\\d+(?:\\.\\d+)?-\\d+(?:\\.\\d+)?)*$', '1-2,3-4'),
    ('boundary:nested-linear', '^(?:\\d+(?:px|em|rem|%)(?:\\s|$))+$', '1px 2em3%'),
    ('boundary:nested-linear', '^(?:\\d+\\.)*\\d+$', '1.2.3'),
    ('boundary:nested-linear', '^(?:\\d+\\.)+\\d+', '1.2.3.4'),
    ('boundary:nested-linear', '^(?:\\d{4}-\\d{2}-\\d{2}(?:,\\s*|$))+$', '2026-12-17,2026-12-18'),
    ('boundary:nested-linear', '^(?:\\w+(?:-\\w+)+)$', 'a-b-c'),
    ('boundary:nested-linear', '^(?:\\w+=\\w+&)+\\w+=\\w+$', 'a=1&b=2'),
    ('boundary:nested-linear', '^(?:\\w+\\.)*\\w+$', 'pkg.mod.func'),
    ('boundary:nested-linear', '^(?:\\w+\\s*=\\s*\\w+(?:,\\s*|$))+$', 'a=1, b=2'),
    ('boundary:nested-linear', '^(?:\\{[^{}]*\\})+$', '{a}{b}'),
    ('boundary:nested-linear', '^(?:_[a-z0-9]+)+$', '_a_1'),
    ('boundary:nested-linear', '^(?:a?)+$', 'aaa'),
    ('boundary:nested-linear', '^(?:a??)+$', 'aaa'),
    ('boundary:nested-linear', '^(?:ab*)+$', 'aabbb'),
    ('boundary:nested-linear', '^(?:ab?)+$', 'aabab'),
    ('boundary:nested-linear', '^(\\d+,)+\\d+$', '1,2,3'),
    ('boundary:nested-linear', '^(\\w+\\.)+\\w+$', 'a.b.c'),
)

_CORPUS_IDS = [
    f"{category.replace(':', '-')}-{index}"
    for index, (category, _pattern, _sample) in enumerate(_NORMAL_REGEX_CORPUS)
]


@pytest.mark.parametrize(
    ("category", "pattern", "sample"),
    _NORMAL_REGEX_CORPUS,
    ids=_CORPUS_IDS,
)
def test_normal_regex_corpus_stays_usable(category, pattern, sample):
    texts = [sample, "ZZZ_unrelated_ZZZ", None, ""]
    formula = 'REGEXMATCH([text], "{}")'.format(pattern.replace('"', '""'))

    result = FormulaEngine().evaluate(pd.DataFrame({"text": texts}), formula)

    assert _values(result) == [
        None if text is None else re.search(pattern, text) is not None
        for text in texts
    ]
    assert not result.has_errors
