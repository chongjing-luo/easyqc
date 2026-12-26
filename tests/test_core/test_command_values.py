"""List values stay values: they can neither run commands nor break quotes."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys

import pytest

from core.code_executor import CodeExecutor, CodeExecutorError
from core.command_values import fill_direct, fill_script, fill_shell
from core.qc_workflow_service import render_viewer_commands
from models.qcmodule import QCModule

posix_only = pytest.mark.skipif(os.name == "nt", reason="runs /bin/sh")

VALUES = (
    "sub-01_T1w.nii.gz",
    "T1 (1).nii.gz",
    "it's.nii",
    'say "hi".nii',
    "a; echo HACKED",
    "a && echo HACKED",
    "a | cat",
    "$(echo HACKED)",
    "`echo HACKED`",
    "$HOME",
    "a > /tmp/easyqc-should-not-exist",
    "back\\slash\\",
    "'; echo HACKED; '",
    '"; echo HACKED; "',
    "two\nlines",
    "#not a comment",
    "头动 大.nii",
)
# The placeholder in quotes: the program gets the value as one argument.
QUOTED = (
    'printf "%s" "{v}"',
    "printf '%s' '{v}'",
    'printf "%s" "${v}"',
    'printf "%s" "$v"',
    'printf "%s" "$(printf "%s" "{v}")"',
    "printf '%s' '' '{v}'  # it's a comment",
    "# don't\nprintf '%s' '{v}'",
    'X="{v}"; printf "%s" "$X"',
)


def _sh(command: str) -> str:
    return subprocess.run(
        ["/bin/sh", "-c", command], capture_output=True, text=True, check=True
    ).stdout


@posix_only
@pytest.mark.parametrize("value", VALUES)
@pytest.mark.parametrize("template", QUOTED)
def test_a_quoted_value_reaches_the_program_unchanged(template, value):
    assert _sh(fill_shell(template, {"v": value}, {"v"})) == value


@posix_only
@pytest.mark.parametrize("value", VALUES)
def test_an_unquoted_value_only_splits_at_spaces(value):
    output = _sh(fill_shell("printf '%s ' x{v}", {"v": value}, {"v"}))
    assert output.split() == f"x{value}".split()


@posix_only
def test_spaces_and_wildcards_of_a_value_keep_working(tmp_path):
    for name in ("run-1.nii", "run-2.nii"):
        (tmp_path / name).touch()
    # The options come first: the ls of macOS does not take them after a file.
    command = fill_shell(
        "ls {options} {folder}/{pattern}",
        {"folder": str(tmp_path), "pattern": "run-*.nii", "options": "-d -1"},
        {"pattern", "options"},
    )
    assert len(_sh(command).split()) == 2


@posix_only
def test_a_constant_is_part_of_the_command():
    variables = {"tool": 'printf "%s|"', "v": "a;b"}
    assert _sh(fill_shell("{tool} {v}", variables, {"v"})) == "a;b|"


@posix_only
@pytest.mark.parametrize("value", ["$HOME", "a`b`", "back\\slash", "it's"])
def test_a_value_in_a_here_document(value):
    for template in ("cat <<END\n{v}\nEND\n", "cat <<'END'\n{v}\nEND\n", "cat <<-END\n\t{v}\n\tEND\n"):
        assert _sh(fill_shell(template, {"v": value}, {"v"})) == value + "\n"
    after = "cat <<END\nit's\nEND\nprintf '%s' \"{v}\""
    assert _sh(fill_shell(after, {"v": value}, {"v"})) == "it's\n" + value


@pytest.mark.parametrize("value", VALUES)
def test_direct_execution_keeps_quotes_and_backslashes(value):
    assert shlex.split(fill_direct('view "{v}" \'{v}\'', {"v": value}, {"v"})) == [
        "view", value, value,
    ]
    assert " ".join(shlex.split(fill_direct("view {v}", {"v": value}, {"v"}))) == (
        "view " + " ".join(value.split())
    )


def test_cmd_exe_values_cannot_chain_commands():
    values = {"v": 'a & del b "c"', "root": "C:\\new & old"}
    assert fill_shell("view {v}", values, {"v"}, windows=True) == 'view a ^& del b ^"c^"'
    assert fill_shell('view "{v}"', values, {"v"}, windows=True) == 'view "a & del b ""c"""'
    assert fill_shell('view "{root}"', values, {"v"}, windows=True) == 'view "C:\\new & old"'


@pytest.mark.parametrize("value", [*VALUES, "C:\\new\\table.nii", "C:\\Users\\a", "{x}"])
@pytest.mark.parametrize(
    "template",
    ['print("{v}", end="")', "print('{v}', end='')", 'print("""{v}\n""", end="")',
     'print(f"{v}", end="")', "# {v}'\nprint('{v}', end='')"],
)
def test_a_script_reads_the_same_text(template, value):
    script = fill_script(template, {"v": value}, {"v"})
    output = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script], capture_output=True, encoding="utf-8",
    )
    assert output.returncode == 0, output.stderr
    assert output.stdout.replace("\r\n", "\n").rstrip("\n") == value


def test_a_script_escapes_constants_in_strings_and_leaves_them_in_code():
    constants = {"root": "C:\\new\\data", "window": "0, 0, 1400, 1000"}
    script = fill_script(
        'gl.windowposition({window})\ngl.loadimage("{root}/T1.nii")', constants, ()
    )
    assert script == 'gl.windowposition(0, 0, 1400, 1000)\ngl.loadimage("C:\\\\new\\\\data/T1.nii")'
    raw = fill_script('gl.loadimage(r"{root}/T1.nii")', constants, ())
    assert raw == 'gl.loadimage(r"C:\\new\\data/T1.nii")'
    assert fill_script("gl.opacity(1, {o})", {"o": "30"}, {"o"}) == "gl.opacity(1, 30)"
    # A list value that is no number or name becomes a string, not code.
    assert fill_script("load({v})", {"v": "a b); quit("}, {"v"}) == "load('a b); quit(')"


def test_a_raw_string_with_a_backslash_before_such_a_value_is_refused():
    with pytest.raises(CodeExecutorError, match="去掉引号前的 r"):
        CodeExecutor().render_command_plan(
            'SCRIPT viewer\nload(r"D:\{v}")', {"v": 'a"b'}, data={"v"}
        )


@pytest.mark.parametrize("mode", ["shell", "direct"])
def test_a_module_escapes_list_columns_but_not_constants(mode):
    module = QCModule.from_legacy_dict({
        "name": "Anat", "label": "Anat", "code": "{viewer} {file}", "interper": mode,
        "scores": {}, "tags": {},
    })
    rendered = render_viewer_commands(
        module, {"easyqcid": "a", "file": "it's.nii"}, {"viewer": "view -x 1"},
        code_executor=CodeExecutor(system="Linux"),
    )
    assert rendered.commands[0] == "view -x 1 it\\'s.nii"


def _python(script: str, values: dict) -> str:
    namespace: dict = {}
    exec(fill_script(script, values, {"name"}), namespace)  # noqa: S102 - the point of the test
    return namespace["path"]


# However a Windows path is written in Python, the value arrives as it is.
@pytest.mark.parametrize("name", ["001", "nii", "it's", 'a"b', "D:\\data\\", "two\nlines", "{x}", "头动 大"])
@pytest.mark.parametrize(("written", "expected"), [
    ('"D:/ISYB/{name}"', "D:/ISYB/{}"),
    ('r"D:\\ISYB\\anat {name}"', "D:\\ISYB\\anat {}"),
    ("r'{name}\\anat'", "{}\\anat"),
    ('r"""{name}"""', "{}"),
    ('rf"{{name}}"', "{}"),
    ('"D:\\\\ISYB\\\\{name}"', "D:\\ISYB\\{}"),
])
def test_a_value_arrives_in_every_way_to_write_a_windows_path(name, written, expected):
    written = written.replace("{{name}}", "{name}")
    assert _python(f"path = {written}", {"name": name}) == expected.format(name)


def test_the_text_of_a_script_is_never_changed():
    """``"\\anat"`` is what Python says it is, not what it may be meant as."""

    script = 'path = "D:\\anat"'
    assert fill_script(script, {"name": "x"}, {"name"}) == script


@pytest.mark.parametrize(("value", "filled"), [
    ("100%", 'view "100%%"'),
    ("D:\\data\\", 'view "D:\\data\\\\"'),
    ("a & b", 'view "a & b"'),
])
def test_a_value_in_a_batch_file(value, filled):
    assert fill_shell('view "{v}"', {"v": value}, {"v"}, windows=True) == filled


def test_windows_keeps_the_quote_after_a_folder():
    """A program reads ``D:\\data\\"`` as a quote inside the argument."""

    executor = CodeExecutor(system="Windows")
    for data in (set(), {"dir"}):
        text, _commands = executor.render_command_plan('view "{dir}" -x', {"dir": "D:\\data\\"}, data=data)
        assert executor.split_command(text) == ["view", "D:\\data\\", "-x"]


@pytest.mark.parametrize("name", ["001", "nii", "anat", "Users", "", 'a"b', "x\\y"])
@pytest.mark.parametrize("prefix", ["", "f"])
def test_a_backslash_right_before_a_value_stays_a_backslash(name, prefix):
    values = {"dir": "D:\\ISYB", "name": name}
    assert _python(f'path = {prefix}"{{dir}}\\{{name}}"', values) == f"D:\\ISYB\\{name}"
    assert fill_script('"D:\\{name}"', {"name": "001"}, {"name"}, "r") == '"D:\\\\001"'
