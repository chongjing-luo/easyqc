"""English mode must not show Chinese.

EasyQC's interface and error messages are written in Chinese and translated
for display. This test reads the source of every package that can put text on
screen, and the command-line entry point ``easyqc.py``, and checks each Chinese string literal: in English mode it must come
out with no Chinese characters or full-width punctuation. A new message added
without a translation therefore fails here, with its file and line.

Placeholders of f-strings and ``+`` concatenations are filled with a sample
name and, separately, a sample number, so the check covers the fixed wording
of every message; values
supplied at run time (a column name, a path) are the user's data and are
shown unchanged.

Not checked, each for a stated reason:

* docstrings;
* arguments of logging calls and ``utils/logger.py``: logs are records, which
  are English in both interface languages (checked at the end of this file);
* the Chinese half of a bilingual catalogue (a dict value under ``"zh_CN"``);
* ``EXEMPT`` below: input vocabulary that is parsed, not shown, and similar.
"""

from __future__ import annotations

import ast
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from gui_qt.custom_function_panel import _STARTERS
from gui_qt.i18n import LanguageController
from gui_qt.journal_window import _OUTLINES
from gui_qt.module_score_table import DEFAULT_SCORE_ROW
from gui_qt.project_config_workspace import DEFAULT_MODULE_TAG
from gui_qt.result_association_dialog import _NEW_RULE_NAME
from models.result_association import DEFAULT_OUTPUT_SUFFIX
from utils.record_text import english_text

EASYQC_ROOT = Path(__file__).resolve().parents[2]
SCANNED = ("core", "models", "utils", "gui_qt", "easyqc.py")
SKIPPED_FILES = {
    # The translation catalogues: Chinese keys are the point.
    "gui_qt/i18n.py",
    "gui_qt/i18n_sources.py",
    # Writes logs only: English, see test_logs_are_written_in_english.
    "utils/logger.py",
}
LOGGING_CALLS = frozenset(
    {
        "log_info",
        "log_warning",
        "log_error",
        "log_exception",
        "log_debug",
        "log_critical",
        "log_function_call",
        "log_function_result",
        "log_file_operation",
    }
)
LOGGER_METHODS = frozenset({"debug", "info", "warning", "error", "exception", "critical"})

# (file, text) -> reason it needs no translation of its own. ``text`` is the
# fixed wording with placeholders filled with SAMPLE, as the test sees it.
EXEMPT: dict[tuple[str, str], str] = {
    ('core/code_executor.py', '换行'): (
        'The newline inside the Shell-separator messages; checked with real examples in STRUCTURED.'
    ),
    ('core/code_executor.py', '「Value1」'): (
        'Quotes one separator inside the Shell-separator messages; checked with real examples in STRUCTURED.'
    ),
    ('core/code_executor.py', '、'): (
        'Joins the quoted separators of the Shell-separator messages; checked with real examples in STRUCTURED.'
    ),
    ('core/configuration_service.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('models/result_association.py', '{值}'): (
        'Input: a placeholder as EasyQC 1.4.0 stored it, read as {value}.'
    ),
    ('models/result_association.py', '{值:'): (
        'Input: a placeholder as EasyQC 1.4.0 stored it, read as {value:.'
    ),
    ('models/result_association.py', '{序号}'): (
        'Input: a placeholder as EasyQC 1.4.0 stored it, read as {index}.'
    ),
    ('core/custom_functions.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('core/subject_import.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('core/project_context_service.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('core/list_generator.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('core/project_service.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('gui_qt/main_window.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('gui_qt/project_config_workspace.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('gui_qt/qc_list_import_page.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('gui_qt/table_workspace.py', '、'): (
        'Joins names into a message whose translation turns "、" into ", " (an *_list group in gui_qt/i18n_sources.py).'
    ),
    ('core/table_view_service.py', '、'): (
        'Joins sort result kinds inside a message checked with real examples in STRUCTURED.'
    ),
    ('core/table_view_service.py', '；'): (
        'Joins row examples inside a message checked with real examples in STRUCTURED.'
    ),
    ('core/qc_workflow_service.py', '、'): (
        "Joins the module's own tag labels for the QC queue; the queue shows project data as entered in either language."
    ),
    ('gui_qt/journal_window.py', '，'): (
        'Input: related ids may be separated by Chinese or English punctuation.'
    ),
    ('gui_qt/journal_window.py', '；'): (
        'Input: related ids may be separated by Chinese or English punctuation.'
    ),
    ('gui_qt/journal_window.py', '、'): (
        'Input: related ids may be separated by Chinese or English punctuation.'
    ),
    ('core/assignment.py', '[,，;；\\s]+'): (
        'Input: rater names may be separated by Chinese or English commas and semicolons.'
    ),
    ('gui_qt/python_column_page.py', '、'): (
        'Chinese branch of an explicit zh/en choice in python_change_summary.'
    ),
    ('gui_qt/python_column_page.py', 'Value1（Value1 处）'): (
        'Chinese branch of an explicit zh/en choice in python_change_summary.'
    ),
    ('gui_qt/python_column_page.py', '；'): (
        'Chinese branch of an explicit zh/en choice in python_change_summary.'
    ),
    ('gui_qt/qc_list_import_page.py', '；'): (
        'Chinese branch of an explicit zh/en choice of the clause separator.'
    ),
    ('gui_qt/filter_condition_row.py', '且'): (
        'Default for Chinese; the only caller passes the translated journal.filter.and.'
    ),
    ('gui_qt/filter_condition_row.py', '或'): (
        'Default for Chinese; the only caller passes the translated journal.filter.or.'
    ),
}

# (file, text) -> a real message built from it. These texts are translated as
# a whole by structured rules in gui_qt/i18n.py (row-error lists, separator
# lists), which a placeholder sample cannot exercise, so a real one is checked.
STRUCTURED: dict[tuple[str, str], str] = {
    ('core/code_executor.py', '直接执行不支持 Shell 分隔符 Value1：多命令请改用 MULTICMD 与 Value1 分隔，或改用 Shell 或批处理执行（该字符放入引号内可作普通字符）'): (
        '直接执行不支持 Shell 分隔符 「&」、「换行」：多命令请改用 MULTICMD 与 ;| 分隔，或改用 Shell 或批处理执行（该字符放入引号内可作普通字符）'
    ),
    ('core/formula_engine.py', '公式有 Value1 行无法处理（Value1）'): (
        '公式有 2 行无法处理（索引 3: REGEXEXTRACT 未匹配; 索引 7: TEXTBEFORE 未找到分隔符）'
    ),
    ('core/formula_engine.py', '索引 Value1: Value1'): (
        '公式有 1 行无法处理（索引 4: SPLITPART 段序号超出范围）'
    ),
    ('core/formula_engine.py', 'Value1 到 Value1'): (
        '函数 LEFT 参数数量必须是 1 到 2'
    ),
    ('core/table_view_service.py', '数字'): (
        '排序公式的结果类型不一致（数字、真假、日期），无法比较大小；可以用 TEXT 或 VALUE 把结果统一成一种类型'
    ),
    ('core/table_view_service.py', '真假'): (
        '排序公式的结果类型不一致（真假、文本），无法比较大小；可以用 TEXT 或 VALUE 把结果统一成一种类型'
    ),
    ('core/table_view_service.py', '日期'): (
        '排序公式的结果类型不一致（日期、文本），无法比较大小；可以用 TEXT 或 VALUE 把结果统一成一种类型'
    ),
    ('core/table_view_service.py', '排序公式'): (
        '排序公式无效：未知列名: age'
    ),
    ('core/table_view_service.py', '公式条件'): (
        '公式条件有 2 行出错，例如 第 3 行：REGEXEXTRACT 未匹配；第 9 行：SPLITPART 段序号超出范围。可以用 IFERROR 给出错的行一个结果'
    ),
    ('core/table_view_service.py', 'Value1有 Value1 行出错，例如 Value1。可以用 IFERROR 给出错的行一个结果'): (
        '公式条件有 1 行出错，例如 第 4 行：未知列名: x。可以用 IFERROR 给出错的行一个结果'
    ),
    ('core/table_view_service.py', 'Value1无效：Value1'): (
        '公式条件无效：公式语法错误（第 1 行，第 5 列）'
    ),
    ('core/table_view_service.py', '第 Value1 行'): (
        '排序公式有 1 行出错，例如 第 12 行：REGEXEXTRACT 未匹配。可以用 IFERROR 给出错的行一个结果'
    ),
    ('core/table_view_service.py', 'Value1：Value1'): (
        '公式条件有 2 行出错，例如 第 1 行：IFS 条件需要布尔值；第 2 行：SPLITPART 段序号超出范围。可以用 IFERROR 给出错的行一个结果'
    ),
    ('gui_qt/formula_editor.py', '公式有效 · 引用 Value1 列'): (
        '公式有效 · 引用 2 列'
    ),
}

CHINESE = re.compile(
    r"[㐀-䶿一-鿿豈-﫿"  # Han characters
    r"　-〿"  # CJK punctuation: 、。「」【】
    r"！-／：-＠［-｀｛-･]"  # full-width ，：；（）
)
SAMPLE = "Value1"
# Run-time values are names or numbers; a text passes if either sample reads
# as English (some patterns accept only digits where a count goes).
NUMBER_SAMPLE = "7"


@dataclass(frozen=True)
class Literal:
    path: str
    line: int
    text: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.text!r}"


def _parents(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    return {
        child: node
        for node in ast.walk(tree)
        for child in ast.iter_child_nodes(node)
    }


def _docstrings(tree: ast.AST) -> set[ast.AST]:
    found = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(first.value)
    return found


def _is_logging_call(node: ast.Call) -> bool:
    function = node.func
    if isinstance(function, ast.Name):
        return function.id in LOGGING_CALLS
    if isinstance(function, ast.Attribute):
        if function.attr in LOGGING_CALLS:
            return True
        receiver = function.value
        receiver_name = (
            receiver.id
            if isinstance(receiver, ast.Name)
            else receiver.attr
            if isinstance(receiver, ast.Attribute)
            else ""
        )
        return function.attr in LOGGER_METHODS and "log" in receiver_name.lower()
    return False


def _inside_logging_call(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    current = parents.get(node)
    while current is not None:
        if isinstance(current, ast.Call) and _is_logging_call(current):
            return True
        current = parents.get(current)
    return False


def _inside_excluded(node: ast.AST, parents: dict[ast.AST, ast.AST]) -> bool:
    if _inside_logging_call(node, parents):
        return True
    child, current = node, parents.get(node)
    while current is not None:
        if isinstance(current, ast.Dict):
            for key, value in zip(current.keys, current.values):
                if (
                    value is child
                    and isinstance(key, ast.Constant)
                    and key.value == "zh_CN"
                ):
                    return True
        child, current = current, parents.get(current)
    return False


def _sample(node: ast.AST) -> str | None:
    """Fixed wording of a string expression, placeholders filled with SAMPLE."""

    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            part.value if isinstance(part, ast.Constant) else SAMPLE
            for part in node.values
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _sample(node.left), _sample(node.right)
        if left is None and right is None:
            return None
        return (left if left is not None else SAMPLE) + (
            right if right is not None else SAMPLE
        )
    return None


def _string_roots(tree: ast.AST, parents: dict[ast.AST, ast.AST]):
    """Outermost string expressions: f-strings and ``+`` chains count once."""

    for node in ast.walk(tree):
        if _sample(node) is None:
            continue
        parent = parents.get(node)
        if isinstance(parent, ast.JoinedStr):
            continue
        if (
            isinstance(parent, ast.BinOp)
            and isinstance(parent.op, ast.Add)
            and _sample(parent) is not None
        ):
            continue
        if isinstance(parent, ast.FormattedValue) and parent.format_spec is node:
            continue
        yield node


def _scanned_files() -> list[Path]:
    files: list[Path] = []
    for name in SCANNED:
        target = EASYQC_ROOT / name
        files.extend([target] if target.is_file() else sorted(target.rglob("*.py")))
    return files


def chinese_literals(*, include_exempt: bool = False) -> list[Literal]:
    found: list[Literal] = []
    for path in _scanned_files():
        relative = path.relative_to(EASYQC_ROOT).as_posix()
        if relative in SKIPPED_FILES:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        parents = _parents(tree)
        docstrings = _docstrings(tree)
        for node in _string_roots(tree, parents):
            if node in docstrings or _inside_excluded(node, parents):
                continue
            text = _sample(node)
            if text and CHINESE.search(text):
                if (relative, text) in EXEMPT and not include_exempt:
                    continue
                found.append(Literal(relative, node.lineno, text))
    return found


def _shown_in_chinese(english: LanguageController, literal: Literal) -> bool:
    example = STRUCTURED.get((literal.path, literal.text))
    if example is not None:
        return bool(CHINESE.search(english.translate_source(example)))
    return all(
        CHINESE.search(english.translate_source(text))
        for text in (literal.text, literal.text.replace(SAMPLE, NUMBER_SAMPLE))
    )


@pytest.fixture(scope="module")
def english(qapp):
    settings_file = Path(tempfile.mkdtemp()) / "language.ini"
    return LanguageController(
        settings=QSettings(str(settings_file), QSettings.IniFormat),
        language="en",
    )


def test_every_chinese_message_has_an_english_translation(english):
    untranslated = [
        literal
        for literal in chinese_literals()
        if _shown_in_chinese(english, literal)
    ]

    assert not untranslated, (
        f"{len(untranslated)} Chinese texts would be shown untranslated in "
        "English mode; add them to gui_qt/i18n_sources.py:\n"
        + "\n".join(str(literal) for literal in untranslated)
    )


def test_exemptions_and_examples_still_match_the_source():
    """An entry whose text was removed or reworded must be dropped too."""

    present = {
        (literal.path, literal.text)
        for literal in chinese_literals(include_exempt=True)
    }
    stale = sorted((set(EXEMPT) | set(STRUCTURED)) - present)
    assert not stale, stale


def test_structured_examples_are_instances_of_their_text():
    """Each real example must be the message it stands for, with values in."""

    for (path, text), example in STRUCTURED.items():
        if SAMPLE not in text:
            # A label used inside the example message, such as "公式条件".
            assert text in example, (path, text)
            continue
        pieces = [re.escape(piece) for piece in text.split(SAMPLE)]
        whole = re.compile(".+?".join(pieces), re.S)
        assert whole.search(example), (path, text, example)


def test_the_scanner_finds_messages_and_ignores_what_it_should():
    source = '''
def f(name, exc):
    """说明文字。"""
    log_error(f"写日志：{name}")
    table = {"zh_CN": {"title": "中文标题"}, "en": {"title": "English"}}
    raise ValueError(f"列 {name} 不存在：{exc}")
'''
    tree = ast.parse(source)
    parents = _parents(tree)
    docstrings = _docstrings(tree)
    texts = [
        _sample(node)
        for node in _string_roots(tree, parents)
        if node not in docstrings
        and not _inside_excluded(node, parents)
        and CHINESE.search(_sample(node) or "")
    ]
    assert texts == [f"列 {SAMPLE} 不存在：{SAMPLE}"]


@pytest.mark.parametrize(
    ("chinese", "expected"),
    [
        # A nested error (msg_ group) is translated too.
        (
            "项目设置写入失败，且模块目录回滚失败: 无法读取目录 /data: denied",
            "Could not write the project settings, and restoring the modules "
            "folder also failed: Cannot read folder /data: denied",
        ),
        # A label built elsewhere (msg_ group).
        ("质控模块名不能为空", "QC module name cannot be empty"),
        (
            "工作日志第 3 条记录的 time 无效: 2026-13-01",
            "Journal entry 3 has an invalid time: 2026-13-01",
        ),
        # Joined names (_list group) get an English separator.
        (
            "只能有一个大写名称的函数（找到 SITE、AGE）；辅助函数请用小写名称",
            "Only one function may have an upper-case name (found SITE, AGE); "
            "give helper functions lower-case names",
        ),
        # The more specific message wins over its general prefix.
        (
            "列已存在: qc_group(如需以当前评分重新计算并覆盖,请勾选覆盖同名列)",
            "Column already exists: qc_group (to recompute it from the current "
            "ratings and overwrite it, tick \"Overwrite column of the same name\")",
        ),
        ("列已存在: qc_group", "Column already exists: qc_group"),
        # Shell separators quoted in Chinese brackets.
        (
            "EasyQC 警告：直接执行按字面参数传递 Shell 分隔符 「;」、「换行」；"
            "该命令不会被拆分成多条执行（保存时的警告已确认过此写法）",
            "EasyQC warning: direct execution passes the Shell separators \";\", "
            "newline as literal arguments; the command is not split into several "
            "commands (this was confirmed when the warning was shown on saving)",
        ),
        # Program output inside a message stays as the program wrote it.
        (
            "命令启动失败: fsleyes /d/a.nii: [Errno 2] No such file or directory",
            "Could not start the command: fsleyes /d/a.nii: [Errno 2] No such "
            "file or directory",
        ),
        # A list edited outside EasyQC whose columns no longer match its type
        # record; both paths stay as they are.
        (
            "表格文件 /p/Table/easyqc_all.csv 的列与类型记录 "
            "/p/Table/easyqc_all.csv.types.json 保存的对不上"
            "（名称或顺序不同，多半是在 EasyQC 之外改过），无法确定每一列是文本还是数字。"
            "请把列恢复成原来的名称和顺序，或删除这个类型记录，再重新导入这份文件。",
            "The columns of the table file /p/Table/easyqc_all.csv do not match "
            "the ones saved in its type record /p/Table/easyqc_all.csv.types.json "
            "(different names or order, most likely after an edit outside "
            "EasyQC), so it cannot be told which columns are text and which are "
            "numbers. Restore the original column names and order, or delete "
            "this type record and import the file again.",
        ),
        # A save into a project folder that was renamed or moved away; the
        # sentence and its translation are shared with ProjectService.
        (
            "项目文件夹不在原来的位置：/p/easyqc_demo。请在“项目管理”里重新导入，或把文件夹改回去",
            "The project folder is no longer where it was: /p/easyqc_demo. "
            "Re-import it under Project management, or rename the folder back",
        ),
        # projects.json was edited by hand while EasyQC was running.
        (
            "项目列表文件 /data/projects.json 在 EasyQC 运行期间被外部改过：项目 demo、other 在文件里的登记和 EasyQC 里的不一样，无法合并。这次操作已撤销，该文件没有被改；请重新打开 EasyQC 后再试。",
            "The project list file /data/projects.json was changed outside "
            "EasyQC while it was running: project demo, other is registered "
            "differently in the file and in EasyQC, so they cannot be merged. "
            "This operation was undone and the file was not changed; reopen "
            "EasyQC and try again.",
        ),
        # ... or emptied and damaged: the reason inside is translated too.
        (
            "项目列表文件 /data/projects.json 被改坏了，读不出来（不是合法的 JSON：Expecting value: line 1 column 1 (char 0)），这次没有保存，该文件没有被改。请手工修复它；EasyQC 不会用内存里的项目列表覆盖它。",
            "The project list file /data/projects.json is damaged and cannot be "
            "read (not valid JSON: Expecting value: line 1 column 1 (char 0)); "
            "nothing was saved and the file was not changed. Repair it by hand; "
            "EasyQC will not overwrite it with the project list it holds in "
            "memory.",
        ),
        (
            "项目列表文件 /data/projects.json 被改坏了，读不出来（结构不对：顶层必须是对象，projects 必须是“项目名: 路径”的对象），这次没有保存，该文件没有被改。请手工修复它；EasyQC 不会用内存里的项目列表覆盖它。",
            "The project list file /data/projects.json is damaged and cannot be "
            "read (Wrong structure: the top level must be an object, and "
            "projects must be an object that maps each project name to its "
            "path); nothing was saved and the file was not changed. Repair it "
            "by hand; EasyQC will not overwrite it with the project list it "
            "holds in memory.",
        ),
        # A settings, module or rating file that was emptied or cut off: the
        # parse error names the file (utils/file_utils.py).
        (
            "无法解析 /p/RatingFiles/demo/r1/rating.json：Expecting value: line 1 column 1 (char 0)",
            "Cannot parse /p/RatingFiles/demo/r1/rating.json: Expecting value: "
            "line 1 column 1 (char 0)",
        ),
        # The same inside the damaged project list message.
        (
            "项目列表文件 /data/projects.json 被改坏了，读不出来（不是合法的 JSON：无法解析 /data/projects.json：Expecting value: line 1 column 1 (char 0)），这次没有保存，该文件没有被改。请手工修复它；EasyQC 不会用内存里的项目列表覆盖它。",
            "The project list file /data/projects.json is damaged and cannot be "
            "read (not valid JSON: Cannot parse /data/projects.json: Expecting "
            "value: line 1 column 1 (char 0)); nothing was saved and the file "
            "was not changed. Repair it by hand; EasyQC will not overwrite it "
            "with the project list it holds in memory.",
        ),
        # last_project names an entry that was dropped from the registry.
        (
            "项目列表里没有项目“demo”。projects.json 可能被手动改过，请到“项目管理”里重新导入。",
            "The project list has no project \"demo\". projects.json may have "
            "been edited by hand; import the project again in "
            "\"Project management\".",
        ),
        # The notice that stays while the journal cannot be written to; the
        # reason inside is translated too.
        (
            "工作日志文件无法写入，本次运行不会自动记录（工作日志文件已损坏，未做任何修改: /data/demo/journal.json（第 2 行: Expecting value））。打开“工作日志”窗口可查看详情。",
            "The journal file cannot be written, so nothing is recorded "
            "automatically in this session (The journal file is damaged and was "
            "not changed: /data/demo/journal.json (line 2: Expecting value)). "
            'Open the "Work journal" window for details.',
        ),
        # The project folder has neither its settings file nor its modules
        # (ProjectService._prepare_project).
        (
            "找不到项目的设置文件：/p/easyqc_demo/settings_easyqc_demo.json。"
            "文件可能被移走了，或磁盘没有挂上。放回去以后再打开项目。",
            "Cannot find the settings file of the project: "
            "/p/easyqc_demo/settings_easyqc_demo.json. It may have been moved, or the "
            "disk is not connected. Put it back, then open the project again.",
        ),
        # A save that finds the settings, or the modules folder, changed on
        # disk before it began.
        (
            "项目设置在这次保存开始之前被改过（可能是在 EasyQC 之外编辑的，或另一个窗口保存的），"
            "这次没有保存。请先点“刷新项目”，再保存。",
            "The project settings were changed before this save began (perhaps "
            "edited outside EasyQC, or saved by another window), so nothing was "
            'saved this time. Click "Refresh project" first, then save again.',
        ),
        (
            "项目的模块目录在这次保存开始之前被改过（可能是在 EasyQC 之外添加、删除或改动了模块文件），"
            "这次没有保存。请先点“刷新项目”，再保存。",
            "The project's modules folder was changed before this save began "
            "(perhaps module files were added, removed or changed outside "
            'EasyQC), so nothing was saved this time. Click "Refresh project" '
            "first, then save again.",
        ),
        # A rating save that was refused, and why; the reason inside is
        # translated too.
        (
            "没有覆盖评分文件 /p/RatingFiles/demo/rater_1/rating.json："
            "现有的评分文件无法校验：无法解析 "
            "/p/RatingFiles/demo/rater_1/rating.json：Expecting value: line 1 "
            "column 1 (char 0)",
            "Rating file /p/RatingFiles/demo/rater_1/rating.json was not "
            "overwritten: The existing rating file cannot be checked: Cannot "
            "parse /p/RatingFiles/demo/rater_1/rating.json: Expecting value: "
            "line 1 column 1 (char 0)",
        ),
        (
            "没有覆盖评分文件 /p/RatingFiles/demo/rater_1/rating.json："
            "模块名与已有的 /p/RatingFiles/anatqc 只差大小写",
            "Rating file /p/RatingFiles/demo/rater_1/rating.json was not "
            "overwritten: The module name differs from the existing "
            "/p/RatingFiles/anatqc only in letter case",
        ),
        (
            "没有覆盖评分文件 /p/RatingFiles/demo/rater_1/rating.json："
            "现有评分文件的内容声明的是另一个评分身份",
            "Rating file /p/RatingFiles/demo/rater_1/rating.json was not "
            "overwritten: The existing rating file declares another identity",
        ),
        # A list without easyqcid, and a module file that is not valid.
        ("名单里必须有 easyqcid 这一列。", "The list must have an easyqcid column."),
        (
            "模块文件内容不合法：质控模块名不能为空",
            "The content of the module file is not valid: "
            "QC module name cannot be empty",
        ),
        # A modules folder with a damaged file: the reason inside is
        # translated too, and with several errors each line is translated.
        (
            "项目模块目录包含错误: 无法解析 /p/demo/modules/a.json："
            "Expecting value: line 1 column 1 (char 0)",
            "The project's modules folder has errors: Cannot parse "
            "/p/demo/modules/a.json: Expecting value: line 1 column 1 (char 0)",
        ),
        (
            "项目模块目录包含错误: 无法解析 /p/demo/modules/a.json："
            "Expecting value: line 1 column 1 (char 0)\n"
            "无法解析 /p/demo/modules/b.json：Expecting value: line 1 column 1 "
            "(char 0)",
            "The project's modules folder has errors: Cannot parse "
            "/p/demo/modules/a.json: Expecting value: line 1 column 1 (char 0)\n"
            "Cannot parse /p/demo/modules/b.json: Expecting value: line 1 "
            "column 1 (char 0)",
        ),
        # A module file that is not a valid module: the file is named inside
        # the sentence, so English mode translates the sentence as a whole.
        (
            "项目模块目录包含错误: 模块文件 a.json 内容不合法：模块的 scores 必须是对象",
            "The project's modules folder has errors: Module file a.json is not "
            "valid: The scores of the module must be an object",
        ),
    ],
)
def test_composed_messages_read_as_english(english, chinese, expected):
    assert english.translate_source(chinese) == expected


def test_list_separator_follows_the_language(english, tmp_path):
    chinese = LanguageController(
        settings=QSettings(str(tmp_path / "zh.ini"), QSettings.IniFormat),
        language="zh_CN",
    )

    assert english.list_separator() == ", "
    assert chinese.list_separator() == "、"
    # Chinese mode shows the source text unchanged.
    assert chinese.translate_source("质控模块名不能为空") == "质控模块名不能为空"


def test_message_catalogue_is_well_formed():
    import string

    from gui_qt import i18n_sources
    from gui_qt.i18n import SOURCE_TRANSLATIONS

    def fields(template: str) -> set[str]:
        return {
            field
            for _literal, field, _spec, _conversion in string.Formatter().parse(template)
            if field is not None
        }

    for chinese, english in i18n_sources.PATTERNS:
        assert fields(chinese), chinese
        assert fields(english) <= fields(chinese), (chinese, english)
        assert not CHINESE.search(english), english
    for chinese, english in i18n_sources.EXACT.items():
        assert not CHINESE.search(english), english
        # One text, one translation: the older catalogue is checked first.
        assert chinese not in SOURCE_TRANSLATIONS, chinese
    chinese_templates = [chinese for chinese, _english in i18n_sources.PATTERNS]
    assert len(chinese_templates) == len(set(chinese_templates))


def test_project_catalog_error_is_english_on_every_line(english):
    """The message ProjectService builds for several damaged module files."""

    from types import SimpleNamespace

    from core.project_service import ProjectService

    reason = "Expecting value: line 1 column 1 (char 0)"
    errors = [
        SimpleNamespace(message=f"无法解析 /p/modules/{name}.json：{reason}")
        for name in ("a", "b")
    ]
    repository = SimpleNamespace(
        snapshot=lambda **kwargs: SimpleNamespace(errors=errors, records=())
    )

    with pytest.raises(ValueError) as exc_info:
        ProjectService._strict_project_module_records(repository)

    assert str(exc_info.value) == (
        "项目模块目录包含错误: 无法解析 /p/modules/a.json：" + reason + "\n"
        "无法解析 /p/modules/b.json：" + reason
    )
    assert english.translate_source(str(exc_info.value)) == (
        "The project's modules folder has errors: "
        "Cannot parse /p/modules/a.json: " + reason + "\n"
        "Cannot parse /p/modules/b.json: " + reason
    )


# --- records: English whatever the interface language is --------------------


def test_logs_are_written_in_english():
    """The interface has two languages, a log file one."""

    chinese = []
    for path in _scanned_files():
        relative = path.relative_to(EASYQC_ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        parents = _parents(tree)
        docstrings = _docstrings(tree)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and CHINESE.search(node.value)
                and node not in docstrings
                and (relative == "utils/logger.py" or _inside_logging_call(node, parents))
            ):
                chinese.append(f"{relative}:{node.lineno}: {node.value!r}")
    assert not chinese, chinese


def test_an_error_raised_in_chinese_is_logged_in_english(qapp):
    """Importing the interface hands its English over to the records."""

    error = ValueError("列 'age' 需要数值，收到: '数据'")
    assert english_text(error) == "Column 'age' needs a number, got: '数据'"
    assert english_text("[Errno 13] Permission denied: '/data/图像'") == (
        "[Errno 13] Permission denied: '/data/图像'"
    )


def test_what_easyqc_fills_into_saved_fields_is_english():
    filled = [*_OUTLINES.values(), _NEW_RULE_NAME, DEFAULT_OUTPUT_SUFFIX, DEFAULT_MODULE_TAG]
    filled += DEFAULT_SCORE_ROW
    filled += [text for starter in _STARTERS.values() for text in starter]
    assert not [text for text in filled if CHINESE.search(text)]


def test_options_and_tags_people_wrote_in_chinese_stay_as_written(english):
    """They are rating data: the English interface shows what was stored."""

    for text in ("质量", "差,一般,好", "需要复核"):
        assert english.translate_source(text) == text
