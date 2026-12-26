"""The command debugger and QC sessions expand commands through one function."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from core.code_executor import CodeExecutor
from core.qc_workflow_service import (
    QcEmptyValueError,
    QcSessionError,
    QcWorkflowService,
    render_viewer_commands,
)
from core.script_command import SCRIPT_FILE
from models.qcmodule import CommandGroup, QCModule


def _module(**commands: tuple[str, str]) -> QCModule:
    return QCModule(
        name="T1",
        label="T1",
        rater="rater_a",
        commands={
            key: CommandGroup(key, code, mode) for key, (code, mode) in commands.items()
        },
    )


SUBJECTS = pd.DataFrame(
    {
        "easyqcid": ["SUB0001_01", "SUB0002_01"],
        "path": ["/data/a b/T1.nii.gz", ""],
        "site": ["A", "B"],
    }
)
CONSTANTS = {"viewer": "mricrogl"}


def test_debugger_rendering_matches_the_qc_session_plan(tmp_path):
    module = _module(
        **{
            "1": ('{viewer} -std "{path}" -l {site}', "direct"),
            "2": ("MULTICMD\necho {easyqcid};|cat {path}", "shell"),
        }
    )
    workflow = QcWorkflowService(
        module,
        SUBJECTS.iloc[[0]].reset_index(drop=True),
        rating_dir=tmp_path,
        constants=CONSTANTS,
    )
    plan = workflow.viewer_plan()
    rendered = render_viewer_commands(
        module,
        SUBJECTS.iloc[0].to_dict(),
        CONSTANTS,
        code_executor=CodeExecutor(),
    )

    assert rendered.commands == plan.commands
    assert rendered.shells == plan.shells == {0: False, 1: True, 2: True}
    assert rendered.rendered_template == plan.rendered_template
    assert rendered.commands[0] == 'mricrogl -std "/data/a b/T1.nii.gz" -l A'


def test_empty_used_value_and_name_clash_stop_like_qc():
    module = _module(**{"1": ("viewer {path}", "direct")})
    with pytest.raises(QcEmptyValueError) as caught:
        render_viewer_commands(
            module, SUBJECTS.iloc[1].to_dict(), {}, code_executor=CodeExecutor()
        )
    assert caught.value.columns == ("path",)

    # An empty column the command does not use is fine.
    unused = _module(**{"1": ("viewer {site}", "direct")})
    assert render_viewer_commands(
        unused, SUBJECTS.iloc[1].to_dict(), {}, code_executor=CodeExecutor()
    ).commands == {0: "viewer B"}

    with pytest.raises(QcSessionError, match="列重名"):
        render_viewer_commands(
            module,
            SUBJECTS.iloc[0].to_dict(),
            {"site": "X"},
            code_executor=CodeExecutor(),
        )

    with pytest.raises(QcSessionError, match="没有查看器命令"):
        render_viewer_commands(
            _module(**{"1": ("  ", "direct")}),
            SUBJECTS.iloc[0].to_dict(),
            {},
            code_executor=CodeExecutor(),
        )


def test_preview_command_has_no_side_effects(tmp_path, monkeypatch):
    executor = CodeExecutor(system="Linux")
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    logged = []
    monkeypatch.setattr("core.code_executor.log_error", lambda *a, **k: logged.append(a))

    direct = executor.preview_command('viewer "a b" c;d', shell=False)
    assert (direct.mode, direct.arguments, direct.error) == ("direct", ("viewer", "a b", "c;d"), None)

    shell = executor.preview_command("a | b", shell=True)
    assert (shell.mode, shell.shell_text) == ("shell", "a | b")

    script = executor.preview_command("SCRIPT mricrogl -x\nprint(1)", shell=True)
    assert (script.mode, script.arguments, script.script_text) == (
        "script",
        ("mricrogl", "-x", SCRIPT_FILE),
        "print(1)\n",
    )

    legacy = executor.preview_command(
        "TMP=$(mktemp /tmp/x.XXXX); TMP=\"$TMP.py\"; printf 'a\\nb' > \"$TMP\"; "
        'mricrogl "$TMP"; rm -f "$TMP"',
        shell=False,
    )
    assert (legacy.mode, legacy.arguments, legacy.script_text) == (
        "script", ("mricrogl", SCRIPT_FILE), "a\nb"
    )

    assert executor.preview_command('viewer "open', shell=False).error.startswith("无法拆分参数：")
    assert executor.preview_command("  ", shell=False).error == "命令不能为空"
    assert executor.preview_command("SCRIPT viewer", shell=False).error == "脚本是空的"

    assert list(Path(tmp_path).iterdir()) == []
    assert logged == []
    assert executor._pending_temp_files == []


@pytest.mark.parametrize(
    "command",
    ['viewer "a b" c', "viewer 'x y'", "viewer a\\\nb", 'viewer "a\\"b"'],
)
def test_preview_arguments_equal_the_arguments_that_start(command):
    for system in ("Linux", "Windows"):
        executor = CodeExecutor(system=system)
        preview = executor.preview_command(command, shell=False)
        assert list(preview.arguments) == executor.split_command(command)


class _RecordingExecutor(CodeExecutor):
    def __init__(self):
        super().__init__()
        self.started = []
        self.closed = 0

    def start_commands(self, commands, control=False, cwd=None, output_contexts=None, shell=None, shells=None):
        self.started.append((dict(commands), control, output_contexts, dict(shells or {})))
        return []

    def close_current_processes(self):
        self.closed += 1


def _session(tmp_path, *, control=True):
    module = QCModule(
        name="T1", label="T1", rater="rater_a", control=control,
        commands={"1": CommandGroup("1", "viewer {path}", "direct")},
    )
    executor = _RecordingExecutor()
    workflow = QcWorkflowService(
        module,
        SUBJECTS.iloc[:2].reset_index(drop=True),
        rating_dir=tmp_path,
        constants=CONSTANTS,
        code_executor=executor,
    )
    return workflow, executor


def test_debug_launch_runs_an_edited_module_for_any_queue_entry(tmp_path):
    workflow, executor = _session(tmp_path)
    edited = _module(**{"1": ("{viewer} --site {site}", "direct"), "2": ("echo {easyqcid}", "shell")})

    workflow.debug_launch("SUB0002_01", edited)

    commands, control, contexts, shells = executor.started[-1]
    assert commands == {0: "mricrogl --site B", 1: "echo SUB0002_01"}
    assert control is True and shells == {0: False, 1: True}
    assert contexts[1].easyqcid == "SUB0002_01" and contexts[1].rater == "rater_a"
    assert workflow.current_easyqcid == "SUB0001_01"  # the session did not move
    with pytest.raises(QcSessionError):
        workflow.debug_launch("NOT_IN_QUEUE", edited)
    workflow.close_viewers()
    assert executor.closed == 1


def test_replace_viewer_commands_is_used_from_the_next_launch(tmp_path):
    workflow, executor = _session(tmp_path)
    saved = QCModule(name="T1", label="T1", code="other {site}", interper="shell")

    workflow.replace_viewer_commands(saved)
    workflow.launch_viewer()

    commands, _control, _contexts, _shells = executor.started[-1]
    assert commands == {0: "other A"}
    assert workflow.current_module.code == "other {site}"
    assert workflow.current_module.interper == "shell"
    assert not workflow.dirty
    variables, constants = workflow.debug_variables()
    assert list(variables["easyqcid"]) == ["SUB0001_01", "SUB0002_01"]
    assert constants == CONSTANTS
