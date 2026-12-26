"""Temporary Python, MATLAB and R scripts as viewer commands."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from core.code_executor import CodeExecutor, CodeExecutorError, template_variable_names
from core.command_values import ScriptValueError, fill_script, script_names
from core.journal_text import module_items
from core.qc_workflow_service import QcEmptyValueError, render_viewer_commands
from core.script_command import SCRIPT_FILE, ScriptCommand, parse_script, script_arguments
from models.qcmodule import CommandGroup, QCModule

AWKWARD = "it's \"a\" \\n; rm -rf $HOME & {x} %d # é"


def test_stored_form_and_its_parts() -> None:
    for language, first in (
        ("python", "SCRIPT {viewer} -x"), ("matlab", "SCRIPT:matlab {viewer} -x"),
        ("r", "SCRIPT:r {viewer} -x"),
    ):
        script = ScriptCommand("{viewer} -x", "a = 1\n\nif a:\n    b", language)
        assert script.text == f"{first}\na = 1\n\nif a:\n    b"
        assert parse_script(script.text) == script
        assert parse_script(f"\n {script.text}\n\n") == script
    # As EasyQC 1.4 wrote them, also with a space too many or a part missing.
    assert parse_script("SCRIPT  viewer \nx") == ScriptCommand("viewer", "x")
    assert parse_script("SCRIPT \nx") == ScriptCommand("", "x")
    assert parse_script("SCRIPT viewer") == ScriptCommand("viewer", "")
    assert ScriptCommand("", "").text == ""
    for other in ("", "SCRIPTS a", "script a", "SCRIPT:perl a\nb", "viewer SCRIPT\na", "SCRIPT:rr a"):
        assert parse_script(other) is None
    with pytest.raises(ValueError):
        ScriptCommand("a", "b", "perl")


def test_each_language_is_started_its_own_way() -> None:
    assert script_arguments("python", ["gl", "-s"], "/t/a.py") == ["gl", "-s", "/t/a.py"]
    assert script_arguments("r", ["Rscript"], "/t/a.R") == ["Rscript", "/t/a.R"]
    matlab = script_arguments("matlab", ["/opt/bin/matlab"], "/t/it's.m")
    assert matlab[:-1] == ["/opt/bin/matlab", "-nodesktop", "-r"]
    assert "run('/t/it''s.m')" in matlab[-1] and matlab[-1].endswith("exit(0)")
    # matlab.exe ends at once, and the file would be deleted under MATLAB.
    assert script_arguments("matlab", ["matlab"], "a.m", windows=True)[1] == "-wait"
    octave = script_arguments("matlab", ["C:\\Octave\\octave-cli.exe"], "a.m", windows=True)
    assert octave[1:3] == ["--quiet", "--eval"]

    for system, device in (("Linux", "x11"), ("Darwin", "quartz"), ("Windows", "windows")):
        text = ScriptCommand("Rscript", "# one\nplot(1)", "r").file_text(system)
        assert text.splitlines()[:2] == [f'options(device = "{device}"); # one', "plot(1)"]
    assert ScriptCommand("a", "x", "matlab").file_text("Linux") == "x\n"


def test_a_python_script_is_asked_to_write_in_utf8() -> None:
    """EasyQC reads what a command prints as UTF-8; on Windows a Python would
    write in the code page of the console unless told."""

    executor = CodeExecutor()
    plain = executor._child_environment("viewer image.nii")
    assert executor._child_environment('SCRIPT python\nprint(1)') == {
        **plain,
        "PYTHONUTF8": "1",
    }
    assert executor._child_environment("SCRIPT:r Rscript\nplot(1)") == plain
    assert executor._child_environment(["viewer", "image.nii"]) == plain


def test_code_of_matlab_and_r_is_not_taken_for_variables() -> None:
    r = """df$age; f <- function(x) {sub}; ${age}; "{sub} $site ${path}"
    # {no1} ${no2} it's
    r"(raw {raw})"; `a {no3}`; 'it\\'s {sub2}'; R"--[ ]" {in4} ]--"; {no5}"""
    assert script_names(r, "r") == {"age", "sub", "site", "path", "raw", "sub2", "in4"}
    matlab = """c{age}; x = a' * b'; y = [a' '{sub}']; z = (a+b)'; d = "{site}"; ${path}
    % {no1} don't
    %{
    ${no2} '{no3}'
    %}
    v = ['it''s ' '{sub2}']; w = [1, ... don't {no4}
      2]; q = {no5}; r = s.t'; t = '{sub3}';"""
    assert script_names(matlab, "matlab") == {"sub", "site", "path", "sub2", "sub3"}
    # Python as before: every form, everywhere.
    assert script_names("a = {x}; b = '$y' # ${z}") == {"x", "y", "z"}
    assert template_variable_names("SCRIPT:r {viewer}\ndf$age; '{sub}'") == {"viewer", "sub"}
    assert template_variable_names("SCRIPT:matlab matlab\nc{age}") == set()


def test_values_keep_their_text_in_every_language() -> None:
    values = {"v": AWKWARD, "n": "37.5", "id": "001", "s": "NKI A", "root": "C:\\new"}
    data = {"v", "n", "id", "s"}

    def fill(text: str, language: str) -> str:
        return fill_script(text, values, data, language)

    assert fill("'{root}/{id}'", "matlab") == "'C:\\new/001'"
    assert fill('"{root}/{id}"', "r") == '"C:\\\\new/001"'
    # Outside quotes a number is a number; 001 is an identifier, not one.
    assert fill("${n} + 1; ${id}; ${s}", "matlab") == "37.5 + 1; '001'; 'NKI A'"
    assert fill("${n} + 1; ${id}; ${s}", "r") == '37.5 + 1; "001"; "NKI A"'
    assert fill("'{v}'", "matlab") == "'" + AWKWARD.replace("'", "''") + "'"
    assert fill("# {v}\n% {v}", "r").startswith("# {v}\n")
    with pytest.raises(ScriptValueError):
        fill_script("'{v}'", {"v": "a\nb"}, {"v"}, "matlab")
    with pytest.raises(ScriptValueError):
        fill_script('r"({v})"', {"v": 'a)"b'}, {"v"}, "r")


@pytest.mark.parametrize(
    ("language", "program", "body"),
    (
        ("r", "Rscript", "cat('${v}', ${n} + 1, basename('{root}'), sep = '|')"),
        ("matlab", "octave", "printf('%s|%g|%s', '{v}', ${n} + 1, '{root}')"),
        ("python", sys.executable, "print('{v}', ${n} + 1, '{root}', sep='|', end='')"),
    ),
)
def test_real_programs_get_the_values_unchanged(language, program, body) -> None:
    if shutil.which(program) is None:
        pytest.skip(f"{program} is not installed")
    executor = CodeExecutor()
    values = {"v": AWKWARD, "n": 37.5, "root": "a\\new"}
    text = ScriptCommand(f'"{program}"', body, language).text
    _shown, commands = executor.render_command_plan(text, values, data={"v", "n"})
    done = executor.run_command(commands[0])
    # R takes a backslash for a separator only where the system does, as on
    # Windows; Python prints the root as it is written.
    root = "a\\new"
    expected_root = os.path.basename(root) if language == "r" else root
    # ascii(): the code points show whether the é arrived whole.
    assert done.stdout.strip() == f"{AWKWARD}|38.5|{expected_root}", ascii(done.stdout)

    stop = {"r": "stop('no file')", "matlab": "error('no file')", "python": "raise OSError('no file')"}
    failed = executor.run_command(ScriptCommand(f'"{program}"', stop[language], language).text)
    assert failed.returncode == 1
    assert "no file" in failed.stderr
    assert executor._pending_temp_files == []


def _recorder(tmp_path: Path) -> str:
    """A stand-in for any program: writes down its arguments and the script."""

    helper = tmp_path / "record.py"
    helper.write_text(
        "import json, pathlib, re, sys\n"
        "last = sys.argv[-1]\n"
        "path = re.search(r\"run\\('(.*?)'\\)\", last)\n"
        "path = pathlib.Path(path[1] if path else last)\n"
        "script = path.read_text('utf-8') if path.suffix in ('.py', '.m', '.R') else ''\n"
        "print(json.dumps([sys.argv[1:], path.suffix, script, str(path)]))\n",
        encoding="utf-8",
    )
    return f'"{sys.executable}" "{helper}"'


def test_direct_shell_and_scripts_do_not_get_in_each_others_way(tmp_path) -> None:
    """One module with every way to run a command, each in its own group."""

    program = _recorder(tmp_path)
    risky = "a = '{path}'; b = 1 && 2 | 3 > x; `date`"
    texts = [
        (f'{program} "{{path}}"', "direct"),
        (f'{program} "{{path}}" && echo second', "shell"),
        (ScriptCommand(program, risky, "python").text, "direct"),
        # Whatever mode is stored beside it, a script never sees a Shell.
        (ScriptCommand(program, risky, "matlab").text, "shell"),
        (ScriptCommand(program, risky, "r").text, "direct"),
    ]
    module = QCModule(
        "M", "M",
        commands={str(i): CommandGroup(str(i), code, mode) for i, (code, mode) in enumerate(texts, 1)},
    )
    executor = CodeExecutor()
    rendered = render_viewer_commands(module, {"path": "p q"}, {}, code_executor=executor)
    results = []
    for index, command in rendered.commands.items():
        preview = executor.preview_command(command, shell=rendered.shells[index])
        runner = CodeExecutor(shell_enabled=rendered.shells[index])
        lines = runner.run_command(command).stdout.splitlines()
        arguments, suffix, script, path = json.loads(lines[0])
        results.append((preview.mode, len(lines), suffix, script))
        if preview.mode == "script":
            assert not Path(path).exists()  # deleted once the program has ended
            shown = [part.replace(SCRIPT_FILE, path) for part in preview.arguments]
            assert shown[2:] == arguments
            assert preview.script_text == script
            assert "a = 'p q'; b = 1 && 2 | 3 > x; `date`" in script
        else:
            assert arguments == ["p q"]
    assert [result[:3] for result in results] == [
        ("direct", 1, ""), ("shell", 2, ""),
        ("script", 1, ".py"), ("script", 1, ".m"), ("script", 1, ".R"),
    ]


def test_a_script_needs_a_program_a_text_and_the_values_it_uses(tmp_path) -> None:
    executor = CodeExecutor()
    for text, message in (("SCRIPT:r \nx", "用来运行脚本的程序"), ("SCRIPT:r Rscript\n ", "脚本是空的")):
        assert message in executor.preview_command(text, shell=False).error
        with pytest.raises(CodeExecutorError, match=message):
            executor.run_command(text)

    def render(body: str) -> None:
        module = QCModule("M", "M", code=ScriptCommand("Rscript", body, "r").text)
        render_viewer_commands(module, {"age": None}, {}, code_executor=executor)

    render("df$age")  # code, so the empty column does not matter
    with pytest.raises(QcEmptyValueError):
        render("'{age}'")

    # The path of a program may have spaces without being quoted.
    spaced = tmp_path / "my programs"
    spaced.mkdir()
    (spaced / "viewer").touch()
    preview = executor.preview_command(f"SCRIPT {spaced / 'viewer'}\nx", shell=False)
    assert preview.arguments == (str(spaced / "viewer"), SCRIPT_FILE)


def test_the_output_names_the_script_and_not_how_it_is_stored() -> None:
    executor = CodeExecutor()
    program = f'"{sys.executable}"'
    executor.start_command(ScriptCommand(program, "print('done')", "python").text).wait(20)
    text = " ".join(
        event.text
        for event in executor.command_output_since(0).events
    )
    assert f"Python script run with {program}: print('done')" in text
    assert "SCRIPT" not in text


def test_the_journal_names_language_and_program() -> None:
    module = QCModule("M", "M", code=ScriptCommand("{matlab}", "x = 1", "matlab").text)
    items = {item.key: item.text for item in module_items(module.to_legacy_dict())}
    assert items["command.1"] == "x = 1"
    assert items["mode.1"] == "MATLAB script run with {matlab}"
