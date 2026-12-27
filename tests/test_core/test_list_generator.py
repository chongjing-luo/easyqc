"""QC list code generation: Python / Shell scripts, output parsing, templates."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sys
import threading
import time

import pandas as pd
import pytest

from core.configuration_service import (
    ConfigurationError,
    ConfigurationService,
)
from core.list_generator import (
    COLUMN_CODE,
    LIST_CODE,
    ListGeneratorError,
    ListGeneratorScript,
    edit_template,
    fill_constant_placeholders,
    parse_shell_output,
    remove_template,
    run_list_generator,
    shell_environment,
    templates_from_list,
    upsert_template,
)
from core.project_service import ProjectService
from core.table_service import TableService
from core.template_service import TemplateService, TemplateServiceError

POSIX = pytest.mark.skipif(os.name == "nt", reason="POSIX Shell syntax")


def _service(tmp_path):
    projects = ProjectService(tmp_path / "projects.json")
    service = ConfigurationService(projects, TableService())
    service.create_project("SAMPLE", tmp_path)
    return service, projects


def _env_ref(name: str) -> str:
    return f"%{name}%" if os.name == "nt" else f"${name}"


# ---- script model and templates ------------------------------------------


def test_script_rejects_unknown_language_and_unnamed_templates() -> None:
    with pytest.raises(ListGeneratorError):
        ListGeneratorScript("perl", "print 1")
    script = ListGeneratorScript("python", "df = pd.DataFrame()")
    with pytest.raises(ListGeneratorError):
        script.named("   ")
    with pytest.raises(ListGeneratorError):
        ListGeneratorScript("shell", "  ").named("empty")
    named = script.named("  list  ", "  note ")
    assert (named.name, named.description) == ("list", "note")


def test_template_list_round_trip_and_checks() -> None:
    stored = [
        {"name": "folders", "language": "shell", "code": "ls {ROOT}"},
        {"name": "ids", "language": "python", "code": "df = 1", "description": "x"},
    ]
    scripts = templates_from_list(stored)
    assert [script.to_dict() for script in scripts] == stored
    assert templates_from_list(None) == ()
    with pytest.raises(ListGeneratorError, match="重名"):
        templates_from_list(stored + [{"name": "FOLDERS", "language": "shell", "code": "ls"}])
    with pytest.raises(ListGeneratorError, match="未知字段"):
        templates_from_list([{**stored[0], "extra": 1}])
    with pytest.raises(ListGeneratorError):
        templates_from_list({"name": "x"})


def test_upsert_and_remove_template_by_name() -> None:
    first = ListGeneratorScript("shell", "ls").named("A")
    templates = templates_from_list(upsert_template((), first, overwrite=False))
    with pytest.raises(ListGeneratorError, match="已存在"):
        upsert_template(templates, ListGeneratorScript("python", "x").named("a"), overwrite=False)
    replaced = upsert_template(
        templates, ListGeneratorScript("python", "x").named("a"), overwrite=True,
    )
    assert replaced == [{"name": "a", "language": "python", "code": "x"}]
    assert remove_template(templates, "missing") is None
    assert remove_template(templates, " a ") == []


# ---- constants in Shell code ----------------------------------------------


def test_fill_constant_placeholders_only_replaces_known_brace_names() -> None:
    code = "ls {ROOT}/{SITE} ${ROOT} {missing} {0} awk '{print}'"
    filled = fill_constant_placeholders(code, {"ROOT": "/data x", "SITE": 3}, system="Linux")
    assert filled == "ls /data x/3 ${ROOT} {missing} {0} awk '{print}'"


def test_dollar_braces_are_filled_in_on_windows_where_no_shell_reads_them() -> None:
    code = r'dir /b "${ROOT}\{SITE}" ${missing} %ROOT%'
    filled = fill_constant_placeholders(code, {"ROOT": r"C:\data x", "SITE": 3}, system="Windows")
    assert filled == r'dir /b "C:\data x\3" ${missing} %ROOT%'


def test_shell_environment_passes_plain_constants_only() -> None:
    environment, skipped = shell_environment(
        {"ROOT": "/d", "PATH": "/bad", "名字": "x", "N": 5},
        {"PATH": "/usr/bin"},
    )
    assert environment["ROOT"] == "/d"
    assert environment["N"] == "5"
    assert environment["PATH"] == "/usr/bin"
    assert "名字" not in environment
    assert skipped == ("PATH", "名字")


# ---- output detection -----------------------------------------------------


def test_parse_shell_output_detects_csv_tsv_and_lines() -> None:
    frame, kind = parse_shell_output("easyqcid,age\n007,30\n008,31\n", "easyqcid")
    assert kind == "csv"
    assert frame["easyqcid"].tolist() == ["007", "008"]
    assert frame["age"].tolist() == [30, 31]
    frame, kind = parse_shell_output("easyqcid\tsite\nS1\tA, B\n", "easyqcid")
    assert kind == "tsv"
    assert frame.to_dict("list") == {"easyqcid": ["S1"], "site": ["A, B"]}
    frame, kind = parse_shell_output("\n sub-01 \n\nsub-02\n", "subject")
    assert kind == "lines"
    assert frame.to_dict("list") == {"subject": ["sub-01", "sub-02"]}


def test_parse_shell_output_drops_a_header_equal_to_the_column_name() -> None:
    frame, _ = parse_shell_output("easyqcid\nS1\nS2\n", "easyqcid")
    assert frame["easyqcid"].tolist() == ["S1", "S2"]
    with pytest.raises(ListGeneratorError, match="只输出了字段名"):
        parse_shell_output("easyqcid\n", "easyqcid")
    with pytest.raises(ListGeneratorError, match="没有输出"):
        parse_shell_output("\n  \n", "easyqcid")


# ---- running Python -------------------------------------------------------


def test_python_builds_df_with_constants_and_keeps_its_types(tmp_path) -> None:
    (tmp_path / "sub-02").mkdir()
    (tmp_path / "sub-01").mkdir()
    code = (
        "root = Path(const['ROOT'])\n"
        "names = sorted(p.name for p in root.iterdir() if p.is_dir())\n"
        "df = pd.DataFrame({'easyqcid': names, 'n': range(len(names))})\n"
        "print(len(names))\n"
        "os.sep"
    )
    result = run_list_generator(
        ListGeneratorScript("python", code), {"ROOT": str(tmp_path)},
    )
    assert result.ok, result.error
    assert result.detected == "table"
    assert result.frame["easyqcid"].tolist() == ["sub-01", "sub-02"]
    assert result.frame["n"].tolist() == [0, 1]
    assert "2" in result.output and repr(os.sep) in result.output


def test_python_identity_column_becomes_text_and_index_resets() -> None:
    result = run_list_generator(
        ListGeneratorScript(
            "python",
            "df = pd.DataFrame({'easyqcid': [7, None]}, index=[5, 9])",
        )
    )
    assert result.frame["easyqcid"].tolist() == ["7", ""]
    assert result.frame.index.tolist() == [0, 1]


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("df = [1, 2]", "DataFrame"),
        ("df = pd.DataFrame()", "空表"),
        ("1 / 0", "ZeroDivisionError"),
        ("   ", "代码为空"),
    ],
)
def test_python_failures_explain_themselves(code, message) -> None:
    result = run_list_generator(ListGeneratorScript("python", code))
    assert not result.ok
    assert message in result.error


def test_python_run_stops_when_cancelled() -> None:
    cancel = threading.Event()
    timer = threading.Timer(0.2, cancel.set)
    timer.start()
    try:
        result = run_list_generator(
            ListGeneratorScript("python", "while True:\n    pass\n"),
            cancel_event=cancel,
        )
    finally:
        timer.cancel()
    assert result.cancelled and not result.ok


# ---- running Shell --------------------------------------------------------


def test_shell_lines_use_placeholders_and_environment() -> None:
    code = f"echo {{FIRST}}\necho {_env_ref('SECOND')}"
    result = run_list_generator(
        ListGeneratorScript("shell", code),
        {"FIRST": "sub-01", "SECOND": "sub-02"},
        single_column="subject",
    )
    assert result.ok, result.error
    assert result.detected == "lines"
    assert result.frame.to_dict("list") == {"subject": ["sub-01", "sub-02"]}


def test_shell_runs_multi_line_code() -> None:
    result = run_list_generator(
        ListGeneratorScript("shell", "echo sub-01\necho sub-02"),
        {},
        single_column="subject",
    )
    assert result.ok, result.error
    assert result.frame.to_dict("list") == {"subject": ["sub-01", "sub-02"]}


@pytest.mark.skipif(os.name != "nt", reason="a batch file")
def test_the_batch_example_of_the_manual(tmp_path) -> None:
    for name in ("001", "sub 02"):
        (tmp_path / name).mkdir()
    code = (
        "echo easyqcid,subses\n"
        """for /f "delims=" %%i in ('dir /b /ad "{ccs_dir}"') do echo %%i_anat01,%%i"""
    )
    result = run_list_generator(ListGeneratorScript("shell", code), {"ccs_dir": str(tmp_path)})
    assert result.ok, result.error
    assert result.frame.to_dict("list") == {
        "easyqcid": ["001_anat01", "sub 02_anat01"], "subses": ["001", "sub 02"],
    }


@POSIX
def test_shell_runs_in_the_given_folder_and_reads_csv(tmp_path) -> None:
    (tmp_path / "b").mkdir()
    (tmp_path / "a").mkdir()
    code = 'echo "easyqcid,folder"; for d in */; do echo "${d%/},$PWD"; done'
    result = run_list_generator(ListGeneratorScript("shell", code), cwd=tmp_path)
    assert result.ok, result.error
    assert result.detected == "csv"
    assert result.frame["easyqcid"].tolist() == ["a", "b"]
    assert set(result.frame["folder"]) == {str(tmp_path)}


@POSIX
def test_shell_error_exit_reports_the_last_stderr_line() -> None:
    result = run_list_generator(
        ListGeneratorScript("shell", "echo first >&2; echo 'no such dir' >&2; exit 2"),
    )
    assert not result.ok
    assert result.error == "命令以错误退出 (exit=2): no such dir"
    assert "first" in result.output


@POSIX
def test_shell_notes_constants_it_could_not_export() -> None:
    result = run_list_generator(
        ListGeneratorScript("shell", "echo {HOME}"),
        {"HOME": "sub-01"},
    )
    assert result.frame["easyqcid"].tolist() == ["sub-01"]
    assert result.notes and "HOME" in result.notes[0]


@POSIX
def test_shell_cancel_and_timeout_stop_the_process_group() -> None:
    cancel = threading.Event()
    timer = threading.Timer(0.3, cancel.set)
    timer.start()
    started = time.perf_counter()
    try:
        result = run_list_generator(
            ListGeneratorScript("shell", "sleep 30 & sleep 30; echo x"),
            cancel_event=cancel,
        )
    finally:
        timer.cancel()
    assert result.cancelled
    assert time.perf_counter() - started < 10
    result = run_list_generator(ListGeneratorScript("shell", "sleep 30"), timeout=1)
    assert "超过 1 秒" in result.error


@POSIX
def test_shell_cancel_keeps_the_output_received_before_the_cancel(tmp_path) -> None:
    """What the command printed before the cancel is still reported when the
    kill ends the whole process group (nothing is left holding the pipes)."""
    printed = tmp_path / "printed"
    cancel = threading.Event()

    def cancel_once_printed() -> None:
        deadline = time.monotonic() + 60
        while not printed.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        if printed.exists():
            cancel.set()

    threading.Thread(target=cancel_once_printed, daemon=True).start()
    result = run_list_generator(
        ListGeneratorScript("shell", "echo early >&2; touch printed; sleep 30"),
        cwd=tmp_path,
        cancel_event=cancel,
    )
    assert result.cancelled
    assert "early" in result.output


def _reported_pid(report, timeout: float) -> int | None:
    """The PID the helper wrote once it had left the process group, or None if
    it did not show up within ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            return int(report.read_text("utf-8"))
        except (FileNotFoundError, ValueError):
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.05)


@POSIX
def test_shell_cancel_ends_when_a_process_outside_the_group_keeps_the_pipes(tmp_path, monkeypatch) -> None:
    """A process that left the process group survives the kill and keeps the
    Shell's output pipes open: the wait after the cancel must still end, with
    the cancel reported and the reason in the error log."""
    hold_seconds = 60
    helper = tmp_path / "left_the_group.py"
    report = tmp_path / "left-the-group.pid"
    helper.write_text(
        "import os, sys, time\n"
        "os.setsid()\n"
        "with open(sys.argv[1], 'w') as report:\n"
        "    report.write(str(os.getpid()))\n"
        f"time.sleep({hold_seconds})\n",
        encoding="utf-8",
    )
    logged: list[str] = []
    monkeypatch.setattr(
        "core.list_generator.log_error",
        lambda message, *args, **kwargs: logged.append(message),
        raising=False,
    )
    cancel = threading.Event()
    outcome: list = []

    def run() -> None:
        outcome.append(run_list_generator(
            ListGeneratorScript(
                "shell",
                f'"{sys.executable}" "{helper}" "{report}" & sleep {hold_seconds}',
            ),
            cancel_event=cancel,
        ))

    # The call runs in a thread: a _run_shell that never returns fails the test
    # instead of hanging the whole test process.
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    try:
        pid = _reported_pid(report, hold_seconds)
        assert pid is not None, "the process that left the group did not report in"
        cancel.set()
        worker.join(30)
        assert not worker.is_alive(), "_run_shell is still waiting for the pipes"
        result = outcome[0]
        assert (result.cancelled, result.error, result.output) == (True, "", "")
        assert len(logged) == 1 and "still hold the output pipes" in logged[0]
    finally:
        # The kill of the group cannot reach that process: end it here. The
        # cancel also stops whatever is still in the group.
        cancel.set()
        pid = _reported_pid(report, 0)
        if pid is not None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


# ---- ConfigurationService -------------------------------------------------


def test_draft_from_code_uses_project_constants_and_folder(tmp_path) -> None:
    service, _projects = _service(tmp_path)
    service.add_constant("PREFIX", "sub-")
    result = service.draft_from_code(
        ListGeneratorScript(
            "python",
            "df = pd.DataFrame({'easyqcid': [const['PREFIX'] + '01'],"
            " 'where': [str(project_dir)]})",
        )
    )
    assert result.ok, result.error
    assert result.frame.to_dict("list") == {
        "easyqcid": ["sub-01"],
        "where": [str(service.current_project.path)],
    }
    explicit = service.draft_from_code(
        ListGeneratorScript("python", "df = pd.DataFrame({'easyqcid': [const['X']]})"),
        constants={"X": "given"},
    )
    assert explicit.frame["easyqcid"].tolist() == ["given"]


def test_draft_from_code_checks_column_name_and_draft_shape(tmp_path) -> None:
    service, _projects = _service(tmp_path)
    with pytest.raises(ConfigurationError, match="单列字段名"):
        service.draft_from_code(ListGeneratorScript("shell", "echo a"), "1bad")
    result = service.draft_from_code(
        ListGeneratorScript(
            "python",
            "df = pd.DataFrame([[1, 2]], columns=['easyqcid', 'easyqcid'])",
        )
    )
    assert not result.ok
    assert result.frame is None
    assert "重复字段名" in result.error


def test_edit_template_changes_name_and_description_only() -> None:
    templates = (
        ListGeneratorScript("shell", "ls").named("a", "old"),
        ListGeneratorScript("python", "df = 1").named("b"),
    )
    assert edit_template(templates, "A", new_name=" A2 ", description=" new\nlines ") == [
        {"name": "A2", "language": "shell", "code": "ls", "description": "new\nlines"},
        {"name": "b", "language": "python", "code": "df = 1"},
    ]
    # Only the letter case of its own name is no conflict.
    assert edit_template(templates, "a", new_name="A", description="")[0] == {
        "name": "A", "language": "shell", "code": "ls",
    }
    for name, new_name, message in (
        ("a", "B", "已存在"), ("b", "A", "已存在"), ("c", "d", "不存在"), ("a", " ", "不能为空"),
    ):
        with pytest.raises(ListGeneratorError, match=message):
            edit_template(templates, name, new_name=new_name, description="")


def test_edited_templates_are_stored_in_both_places(tmp_path) -> None:
    service, _projects = _service(tmp_path)
    script = ListGeneratorScript("shell", "ls").named("a")
    service.save_code_template(script)
    service.edit_code_template("a", new_name="b", description="note")
    with pytest.raises(ConfigurationError):
        service.edit_code_template("a", new_name="c", description="")
    library = TemplateService(tmp_path / "install")
    library.save_code_template(script)
    library.edit_code_template("a", new_name="b", description="note")
    with pytest.raises(TemplateServiceError):
        library.edit_code_template("a", new_name="c", description="")
    for stored in (service.code_templates(), TemplateService(tmp_path / "install").code_templates()):
        assert stored == (ListGeneratorScript("shell", "ls").named("b", "note"),)


def test_project_templates_persist_in_settings(tmp_path) -> None:
    service, projects = _service(tmp_path)
    assert service.code_templates() == ()
    script = ListGeneratorScript("shell", "ls {ROOT}").named("folders", "list folders")
    service.save_code_template(script)
    with pytest.raises(ConfigurationError, match="已存在"):
        service.save_code_template(script)
    service.save_code_template(
        ListGeneratorScript("python", "df = 1").named("Folders"), overwrite=True,
    )
    settings = json.loads(service.current_project.settings_path.read_text("utf-8"))
    assert settings[LIST_CODE] == [
        {"name": "Folders", "language": "python", "code": "df = 1"}
    ]
    projects.reload_settings()
    assert [item.name for item in service.code_templates()] == ["Folders"]
    assert service.delete_code_template("missing") is False
    assert service.delete_code_template("folders") is True
    settings = json.loads(service.current_project.settings_path.read_text("utf-8"))
    assert LIST_CODE not in settings
    assert service.code_templates() == ()


# ---- TemplateService (all projects) ---------------------------------------


def test_installation_templates_are_saved_per_application_root(tmp_path) -> None:
    first = TemplateService(tmp_path / "install-a")
    second = TemplateService(tmp_path / "install-b")
    assert first.code_templates() == ()
    script = ListGeneratorScript("python", "df = pd.DataFrame({'easyqcid': ['a']})")
    first.save_code_template(script.named("one"))
    with pytest.raises(TemplateServiceError, match="已存在"):
        first.save_code_template(script.named("ONE"))
    first.save_code_template(script.named("ONE", "new"), overwrite=True)
    assert [item.to_dict() for item in first.code_templates()] == [
        {**script.named("ONE", "new").to_dict()}
    ]
    assert second.code_templates() == ()
    payload = json.loads(first.code_template_path(LIST_CODE).read_text("utf-8"))
    assert payload["schema_version"] == 1
    assert first.delete_code_template("one") is True
    assert first.delete_code_template("one") is False
    assert first.code_templates() == ()


def test_installation_templates_reject_a_broken_file(tmp_path) -> None:
    service = TemplateService(tmp_path)
    service.code_template_path(LIST_CODE).parent.mkdir(parents=True, exist_ok=True)
    service.code_template_path(LIST_CODE).write_text(
        json.dumps({"schema_version": 1, "list_generators": [{"name": "x"}]}),
        encoding="utf-8",
    )
    with pytest.raises(TemplateServiceError):
        service.code_templates()


def test_generated_frame_is_a_plain_dataframe() -> None:
    result = run_list_generator(ListGeneratorScript("shell", "echo a"))
    assert isinstance(result.frame, pd.DataFrame)


def test_column_code_is_kept_apart_from_list_code(tmp_path):
    """Same storage and rules, but a list of its own in both places."""

    service, projects = _service(tmp_path)
    installation = TemplateService(tmp_path / "install")
    script = ListGeneratorScript("python", "df['site'] = 1", "Site", "needs an ID")
    for keeper in (service, installation):
        keeper.save_code_template(script, kind=COLUMN_CODE)
        assert keeper.code_templates() == ()
        assert keeper.code_templates(COLUMN_CODE) == (script,)
        keeper.save_code_template(ListGeneratorScript("python", "df = 1", "Site"))
        keeper.edit_code_template(
            "site", new_name="Station", description="new", kind=COLUMN_CODE
        )
        assert [(item.name, item.description) for item in keeper.code_templates(COLUMN_CODE)] == [
            ("Station", "new")
        ]
        assert [item.name for item in keeper.code_templates(LIST_CODE)] == ["Site"]
        assert keeper.delete_code_template("Station", kind=COLUMN_CODE)
        assert keeper.code_templates(COLUMN_CODE) == () != keeper.code_templates(LIST_CODE)
    assert COLUMN_CODE not in projects.settings
    assert installation.code_template_path(COLUMN_CODE).name == "column_code.json"
    with pytest.raises(ValueError, match="unknown kind"):
        installation.code_template_path("../elsewhere")
