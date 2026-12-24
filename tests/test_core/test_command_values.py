"""List values stay values: they can neither run commands nor break quotes."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys

import pytest

from core.code_executor import CodeExecutor, CodeExecutorError
from core.command_values import (
    fill_direct,
    fill_script,
    fill_shell,
    script_path_problems,
    with_forward_slashes,
)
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
    command = fill_shell(
        "ls {folder}/{pattern} {options}",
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


def test_a_raw_string_that_cannot_hold_the_value_is_refused():
    with pytest.raises(CodeExecutorError, match="去掉引号前的 r"):
        CodeExecutor().render_command_plan(
            'SCRIPT viewer\nload(r"{v}")', {"v": 'a"b'}, data={"v"}
        )


@pytest.mark.parametrize("mode", ["shell", "direct"])
def test_a_module_escapes_list_columns_but_not_constants(mode):
    module = QCModule.from_legacy_dict({
        "name": "Anat", "label": "Anat", "code": "{viewer} {file}", "interper": mode,
        "scores": {}, "tags": {},
    })
    rendered = render_viewer_commands(
        module, {"easyqcid": "a", "file": "it's.nii"}, {"viewer": "view -x 1"},
        code_executor=CodeExecutor(),
    )
    assert rendered.commands[0] == "view -x 1 it\\'s.nii"


WINDOWS = {"dir": "D:\\ISYB", "sub": "001", "name": "nii"}
BROKEN_PATHS = {
    r"{dir}\sub-{sub}\anat\T1.nii.gz": "D:/ISYB/sub-001/anat/T1.nii.gz",
    r"{dir}\{sub}\func\rest.nii.gz": "D:/ISYB/001/func/rest.nii.gz",
    r"{dir}\nii": "D:/ISYB/nii",
    r"{dir}\mri\001.mgz": "D:/ISYB/mri/001.mgz",
    r"C:\Users\me\{sub}.nii": "C:/Users/me/001.nii",
    r"C:\new\xcpd\t1\bids": "C:/new/xcpd/t1/bids",
    r"data\volumes\{sub}": "data/volumes/001",
}


def _python(script: str, values=WINDOWS) -> str:
    namespace: dict = {}
    exec(fill_script(script, values, {"sub", "name"}), namespace)  # noqa: S102 - the point of the test
    return namespace["path"]


@pytest.mark.parametrize("path", BROKEN_PATHS)
@pytest.mark.parametrize("quote", ['"', "'", '"""'])
def test_a_path_python_would_misread_is_found_and_mended(path, quote):
    script = f"path = 1\npath = {quote}{path}{quote}"
    problems = script_path_problems(script, WINDOWS)
    assert problems and {problem.line for problem in problems} == {2}
    assert all(problem.written in path for problem in problems)
    fixed = with_forward_slashes(script, WINDOWS)
    assert not script_path_problems(fixed, WINDOWS)
    assert _python(fixed).replace("\\", "/") == BROKEN_PATHS[path]


@pytest.mark.parametrize("script", [
    'path = "{dir}/sub-{sub}/anat"',
    'path = r"{dir}\\anat"',
    'path = "{dir}\\\\anat"',
    'path = "{sub}\\nFD (mm)\\tmean"',  # a title, not a path
    'path = "{sub} \\u4e2d"',
    'path = "say \\"{sub}\\""',
    'path = 1  # "{dir}\\anat"',
])
def test_other_backslashes_are_left_alone(script):
    assert script_path_problems(script, WINDOWS) == []
    assert with_forward_slashes(script, WINDOWS) == script


def test_line_ends_stay_when_a_path_beside_them_is_mended():
    script = 'print("{dir}\\anat\\n")\nprint("{sub}\\nmean")'
    assert with_forward_slashes(script, WINDOWS) == 'print("{dir}/anat\\n")\nprint("{sub}\\nmean")'


def test_r_refuses_more_backslashes_and_matlab_none():
    script = 'x <- "{dir}\\sub-{sub}\\mri"'
    assert [problem.written for problem in script_path_problems(script, WINDOWS, "r")] == ["\\sub-", "\\mri"]
    assert with_forward_slashes(script, WINDOWS, "r") == 'x <- "{dir}/sub-{sub}/mri"'
    assert script_path_problems("x = '{dir}\\anat';", WINDOWS, "matlab") == []


@pytest.mark.parametrize("name", ["001", "nii", "anat", "Users", "", 'a"b', "x\\y"])
@pytest.mark.parametrize("prefix", ["", "f"])
def test_a_backslash_right_before_a_value_stays_a_backslash(name, prefix):
    assert _python(f'path = {prefix}"{{dir}}\\{{name}}"', {"dir": "D:\\ISYB", "name": name}) == f"D:\\ISYB\\{name}"
    assert fill_script('"D:\\{name}"', {"name": "001"}, {"name"}, "r") == '"D:\\\\001"'
