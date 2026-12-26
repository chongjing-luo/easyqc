from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
import subprocess

import pytest

import easyqc as entrypoint


def test_parser_has_one_qt_gui_and_no_ui_selector():
    parsed = entrypoint.parse_arguments([])

    assert parsed.args == []
    assert not hasattr(parsed, "ui")


def test_parser_preserves_existing_four_positional_cli_arguments():
    parsed = entrypoint.parse_arguments(["demo", "anat", "rater", "SUB001"])

    assert parsed.args == ["demo", "anat", "rater", "SUB001"]


def test_parser_rejects_removed_gui_selector() -> None:
    with pytest.raises(SystemExit):
        entrypoint.parse_arguments(["--ui", "tk"])


@pytest.fixture
def state_moves(monkeypatch):
    """Record the look for old state files instead of reading the checkout's."""

    calls = []
    monkeypatch.setattr(
        entrypoint,
        "bring_state_from_source_folder",
        lambda source, target: calls.append((source, target)) or (),
    )
    return calls


def test_entrypoint_routes_default_launch_to_qt(monkeypatch, state_moves):
    calls = []

    monkeypatch.setattr(
        "gui_qt.application.launch_qt",
        lambda argv, registry_path=None: calls.append((tuple(argv), registry_path)) or 0,
    )

    assert entrypoint.main([]) == 0
    assert len(calls) == 1
    # What an old checkout has beside easyqc.py is brought along before the
    # project list is read; the tests themselves never use the checkout's data.
    assert calls[0][1] == entrypoint.application_state_root / "projects.json"
    assert entrypoint.project_root not in calls[0][1].parents
    assert state_moves == [(entrypoint.project_root, entrypoint.application_state_root)]


def test_entrypoint_routes_four_positionals_to_direct_qt_qc(monkeypatch, state_moves):
    calls = []

    monkeypatch.setattr(
        "gui_qt.application.launch_qt_qc",
        lambda argv, **kwargs: calls.append((tuple(argv), kwargs)) or 0,
    )

    assert entrypoint.main(["DEMO", "AnatQC", "rater_2", "SUB001"]) == 0
    assert calls == [
        (
            (
                sys.argv[0],
                "DEMO",
                "AnatQC",
                "rater_2",
                "SUB001",
            ),
            {
                "project": "DEMO",
                "module": "AnatQC",
                "rater": "rater_2",
                "easyqcid": "SUB001",
                "registry_path": entrypoint.registry_path,
            },
        )
    ]


def test_version_returns_without_importing_or_constructing_a_gui(
    monkeypatch,
    capsys,
):
    monkeypatch.setitem(sys.modules, "gui_qt.application", None)

    assert entrypoint.main(["--version"]) == 0
    assert capsys.readouterr().out == "1.5.0\n"


def test_missing_qt_dependency_reports_the_original_import_error(
    monkeypatch,
    capsys,
) -> None:
    monkeypatch.setitem(sys.modules, "gui_qt.application", None)
    monkeypatch.setattr("utils.ui_language.startup_language", lambda: "zh_CN")

    assert entrypoint.main([]) == 1
    output = capsys.readouterr().out
    assert "错误：无法导入必要的模块" in output
    assert "gui_qt.application" in output


def test_direct_version_process_has_exact_machine_output() -> None:
    project_root = Path(__file__).resolve().parents[2]

    process = subprocess.run(
        [sys.executable, str(project_root / "easyqc.py"), "--version"],
        cwd=project_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert process.returncode == 0
    assert process.stdout == "1.5.0\n"
    assert process.stderr == ""


def test_version_reads_no_language_settings(monkeypatch, capsys):
    """--version answers before the language (and its settings) is looked up."""

    def fail():
        raise AssertionError("language looked up for --version")

    monkeypatch.setattr("utils.ui_language.startup_language", fail)

    assert entrypoint.main(["--version"]) == 0
    assert capsys.readouterr().out == "1.5.0\n"


# L-22（T64）：--version 原先可以与位置参数并存，`--version junk` 打印版本并返回 0。
@pytest.mark.parametrize(
    "argv",
    [["--version", "junk"], ["junk", "--version"], ["--version", "p", "m", "r", "id"]],
)
def test_version_beside_other_arguments_is_a_usage_error(monkeypatch, capsys, argv):
    monkeypatch.setattr("utils.ui_language.startup_language", lambda: "zh_CN")

    with pytest.raises(SystemExit) as stop:
        entrypoint.main(argv)

    captured = capsys.readouterr()
    assert stop.value.code == 2
    assert "不能带其它参数" in captured.err
    assert "usage:" in captured.err
    assert entrypoint.EASYQC_VERSION not in captured.out


def test_parser_names_the_version_conflict_in_the_interface_language(capsys):
    with pytest.raises(SystemExit) as stop:
        entrypoint.parse_arguments(["--version", "junk"], language="en")

    assert stop.value.code == 2
    assert "error: --version takes no other arguments" in capsys.readouterr().err


def _run_entry(
    tmp_path: Path,
    *arguments: str,
    optimized: bool,
    call_main: bool = False,
    report_imports: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run a copy of ``easyqc.py`` in a fresh interpreter, on the real packages.

    The copy sits in ``tmp_path``, so the registry it would look up is
    ``tmp_path/entry/projects.json``, never the developer's; settings, caches
    and logs are redirected the same way.  ``__debug__`` is fixed when the
    module is compiled, so optimized mode can only be observed in a child.
    ``call_main`` skips the module-level ``--version`` shortcut and goes
    straight to ``main(arguments)``; ``report_imports`` makes stderr list
    every import, which shows what was and was not loaded.
    """
    project_root = Path(__file__).resolve().parents[2]
    entry = tmp_path / "entry" / "easyqc.py"
    entry.parent.mkdir()
    shutil.copyfile(project_root / "easyqc.py", entry)
    environment = dict(
        os.environ,
        PYTHONPATH=str(project_root),
        QT_QPA_PLATFORM="offscreen",
        PYTHONDONTWRITEBYTECODE="1",
    )
    environment.pop("PYTHONOPTIMIZE", None)
    redirected = (
        "XDG_CONFIG_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
        "EASYQC_LOG_DIR",
    )
    for name in redirected:
        directory = tmp_path / "redirected" / name.lower()
        directory.mkdir(parents=True)
        environment[name] = str(directory)
    command = [sys.executable, *(["-O"] if optimized else [])]
    if report_imports:
        command += ["-X", "importtime"]
    if call_main:
        command += [
            "-c",
            "import sys, easyqc; raise SystemExit(easyqc.main(sys.argv[1:]))",
        ]
    else:
        command.append(str(entry))
    return subprocess.run(
        [*command, *arguments],
        cwd=entry.parent,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=120,
    )


# L-14（T64）：python -O 会剥离全项目的 assert；优化模式下必须在导入界面之前拒绝启动。
def test_optimized_interpreter_refuses_to_start(tmp_path: Path) -> None:
    process = _run_entry(tmp_path, optimized=True, report_imports=True)

    assert process.returncode == 2, process.stdout + process.stderr
    stderr = process.stderr
    assert (
        entrypoint.cli_text("optimized_python", "zh_CN") in stderr
        or entrypoint.cli_text("optimized_python", "en") in stderr
    ), stderr
    # 没有创建任何窗口：界面与 QtWidgets 根本没有加载，启动日志也没有写。
    for module in ("gui_qt", "PySide6.QtGui", "PySide6.QtWidgets"):
        assert module not in stderr, module
    assert "Starting EasyQC" not in process.stdout


def test_optimized_interpreter_still_answers_version(tmp_path: Path) -> None:
    process = _run_entry(tmp_path, "--version", optimized=True)

    assert (process.returncode, process.stdout, process.stderr) == (
        0,
        f"{entrypoint.EASYQC_VERSION}\n",
        "",
    )


def test_optimized_main_still_answers_version(tmp_path: Path) -> None:
    # main() 里的 --version 快速路径也在守卫之前：优化模式下照样只答版本号。
    process = _run_entry(tmp_path, "--version", optimized=True, call_main=True)

    # 直接调 main() 会先经过模块级的日志初始化，stdout 上多一行 INFO（修复前即如此）。
    assert process.returncode == 0
    assert process.stdout.endswith(f"{entrypoint.EASYQC_VERSION}\n")
    assert process.stderr == ""


def test_unoptimized_interpreter_still_reports_argument_errors_as_before(
    tmp_path: Path,
) -> None:
    # 不带 -O 的同一个入口照旧解析参数：报参数错误，stderr 上没有拒绝说明。
    process = _run_entry(tmp_path, "only", "two", optimized=False)

    assert process.returncode == 2
    assert "python3 easyqc.py [project module rater easyqcid]" in process.stdout
    assert "python -O" not in process.stderr


def test_help_and_errors_follow_the_interface_language(monkeypatch, capsys):
    """The command line speaks the interface language."""

    monkeypatch.setattr("utils.ui_language.startup_language", lambda: "en")

    with pytest.raises(SystemExit):
        entrypoint.parse_arguments(["--help"])
    help_text = capsys.readouterr().out
    assert "quality control of medical images" in help_text
    assert "open the QC window directly" in help_text

    assert entrypoint.main(["only", "two"]) == 2
    assert capsys.readouterr().out.splitlines() == [
        "Error: wrong number of arguments",
        "Usage: python3 easyqc.py [project module rater easyqcid]",
        "   or: python3 easyqc.py  # start the GUI",
    ]

    monkeypatch.setattr("utils.ui_language.startup_language", lambda: "zh_CN")
    assert entrypoint.main(["only", "two"]) == 2
    assert capsys.readouterr().out.splitlines()[0] == "错误：参数数量不正确"


def test_startup_errors_are_shown_in_english_on_an_english_system(
    monkeypatch,
    capsys,
):
    from core.cli_service import QCPageLaunchError

    def missing_project(argv, **_kwargs):
        raise QCPageLaunchError("项目不存在: NOPE; 可用项目: []")

    dialogs = []
    monkeypatch.setattr("gui_qt.application.launch_qt_qc", missing_project)
    monkeypatch.setattr("utils.ui_language.startup_language", lambda: "en")
    # 命令行质控页的启动错误会弹对话框：用替身接住，不让模态对话框挡住测试。
    monkeypatch.setattr(
        entrypoint,
        "show_startup_error_dialog",
        lambda title, message: dialogs.append((title, message)),
    )

    assert entrypoint.main(["NOPE", "AnatQC", "rater_2", "SUB001"]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == (
        "Error while starting EasyQC: Project not found: NOPE; available projects: []"
    )
    assert dialogs == [
        (
            "EasyQC failed to start",
            "Error while starting EasyQC: Project not found: NOPE; available projects: []",
        )
    ]


def test_cli_text_tables_have_the_same_entries():
    assert set(entrypoint.CLI_TEXT["en"]) == set(entrypoint.CLI_TEXT["zh_CN"])


def test_four_positional_cli_mode_installs_the_error_hooks(monkeypatch):
    """The direct QC launch is a GUI launch too: once it has run, an uncaught
    exception in the QC window is logged and shown instead of only printed
    (audit M-21, T07)."""

    from types import SimpleNamespace

    from PySide6.QtCore import qInstallMessageHandler, qWarning

    from gui_qt import error_hooks

    routed = []
    monkeypatch.setattr(
        error_hooks,
        "logger",
        SimpleNamespace(warning=lambda message, module=None: routed.append(message)),
    )
    others = []
    previous_handler = qInstallMessageHandler(
        lambda mode, context, message: others.append(message)
    )
    original_hook = sys.excepthook
    launch = SimpleNamespace(
        project=SimpleNamespace(name="DEMO"),
        module_name="AnatQC",
        rater="rater_2",
        easyqcid="SUB001",
    )
    # The real launch_qt_qc runs; only what it delegates to is replaced.
    monkeypatch.setattr("gui_qt.application.resolve_qcpage_launch", lambda *args: launch)
    monkeypatch.setattr(
        "gui_qt.application.build_app_services", lambda registry_path: object()
    )
    monkeypatch.setattr(
        "gui_qt.application.run_qt_qc", lambda argv, services, **kwargs: 0
    )
    # Nothing from this test may reach the developer's own EasyQC log.
    monkeypatch.setattr(entrypoint, "log_info", lambda message: None)
    monkeypatch.setattr(entrypoint, "clear_old_logs", lambda: None)

    try:
        assert entrypoint.main(["DEMO", "AnatQC", "rater_2", "SUB001"]) == 0
        qWarning("a Qt warning while the QC window is open")
    finally:
        error_hooks.uninstall_error_hooks()
        qInstallMessageHandler(previous_handler)

    assert routed == ["Qt: a Qt warning while the QC window is open"]
    assert others == []
    assert sys.excepthook is original_hook


# R6 · T71：启动失败原先只往控制台打印；打包版没有控制台，命令行质控页（桌面快捷方式）
# 出错时用户什么也看不到。命令行质控页的失败、以及打包版里的任何启动失败，现在弹对话框。
QC_PAGE = ["demo", "mri_qc", "zhang", "S001"]
STARTUP_LINE = "启动应用程序时发生错误：项目不存在: demo; 可用项目: []"


def _startup_fails(monkeypatch, launch, *, frozen, dialog):
    """Make the launch fail as a broken project does; ``dialog`` stands in for the box."""

    from core.cli_service import QCPageLaunchError

    def fail(*_args, **_kwargs):
        raise QCPageLaunchError("项目不存在: demo; 可用项目: []")

    monkeypatch.setattr(f"gui_qt.application.{launch}", fail)
    monkeypatch.setattr(entrypoint, "show_startup_error_dialog", dialog)
    monkeypatch.setattr("utils.ui_language.startup_language", lambda: "zh_CN")
    if frozen:
        monkeypatch.setattr(sys, "frozen", True, raising=False)
    else:
        # 源码运行的解释器没有 sys.frozen 这个属性。
        monkeypatch.delattr(sys, "frozen", raising=False)


def _recorded_dialogs(monkeypatch, launch, *, frozen):
    dialogs = []
    _startup_fails(
        monkeypatch,
        launch,
        frozen=frozen,
        dialog=lambda title, message: dialogs.append((title, message)),
    )
    return dialogs


def test_qc_page_startup_error_is_shown_in_a_chinese_dialog(monkeypatch, capsys):
    dialogs = _recorded_dialogs(monkeypatch, "launch_qt_qc", frozen=False)

    assert entrypoint.main(QC_PAGE) == 1

    assert dialogs == [("EasyQC 启动失败", STARTUP_LINE)]
    assert STARTUP_LINE in capsys.readouterr().out.splitlines()


def test_plain_startup_error_is_only_printed_when_run_from_source(
    monkeypatch, capsys
):
    dialogs = _recorded_dialogs(monkeypatch, "launch_qt", frozen=False)

    assert entrypoint.main([]) == 1

    assert dialogs == []
    assert STARTUP_LINE in capsys.readouterr().out.splitlines()


def test_frozen_startup_error_is_shown_in_a_dialog(monkeypatch, capsys):
    dialogs = _recorded_dialogs(monkeypatch, "launch_qt", frozen=True)

    assert entrypoint.main([]) == 1

    assert dialogs == [("EasyQC 启动失败", STARTUP_LINE)]
    assert STARTUP_LINE in capsys.readouterr().out.splitlines()


@pytest.mark.parametrize(
    ("argv", "launch", "frozen"),
    [(QC_PAGE, "launch_qt_qc", False), ([], "launch_qt", True)],
)
def test_startup_dialog_that_cannot_be_created_falls_back_to_the_printed_error(
    monkeypatch, capsys, argv, launch, frozen
):
    def no_display(title, message):
        raise RuntimeError("no display")

    _startup_fails(monkeypatch, launch, frozen=frozen, dialog=no_display)
    logged = []
    monkeypatch.setattr(
        entrypoint, "log_error", lambda message, **_kwargs: logged.append(message)
    )

    assert entrypoint.main(argv) == 1

    # 退回到打印，对话框的失败写进日志，不吞掉。
    assert STARTUP_LINE in capsys.readouterr().out.splitlines()
    assert len(logged) == 1 and "no display" in logged[0]


def test_startup_dialog_gets_the_qt_application_before_the_message_box(monkeypatch):
    """The QC page fails before the interface module builds its QApplication, and
    a QMessageBox without one aborts the process instead of raising."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    from gui_qt import application

    real_get_or_create = application.get_or_create_qapplication
    order = []
    monkeypatch.setattr(
        application,
        "get_or_create_qapplication",
        lambda *_args: order.append("application") or real_get_or_create(),
    )
    monkeypatch.setattr(
        QMessageBox,
        "critical",
        lambda parent, title, message: order.append(
            (QApplication.instance() is None, parent, title, message)
        ),
    )

    entrypoint.show_startup_error_dialog("EasyQC 启动失败", "正文")

    # 先拿到 QApplication，再弹框：弹框时应用已经在了。
    assert order == [
        "application",
        (False, None, "EasyQC 启动失败", "正文"),
    ]


@pytest.mark.parametrize(
    ("environment", "refused"),
    [
        ({}, True),
        ({"QT_QPA_PLATFORM": "xcb"}, True),
        ({"DISPLAY": ":0"}, False),
        ({"QT_QPA_PLATFORM": "offscreen"}, False),
    ],
)
def test_startup_dialog_is_refused_on_linux_without_a_display(
    monkeypatch, environment, refused
):
    """Without a display server Qt aborts the process (it does not raise), so the
    dialog is refused up front and main() falls back to the printed error."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    from gui_qt import application

    monkeypatch.setattr(sys, "platform", "linux")
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM"):
        monkeypatch.delenv(name, raising=False)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    attempted = []
    monkeypatch.setattr(
        application,
        "get_or_create_qapplication",
        lambda *_args: attempted.append("application"),
    )
    monkeypatch.setattr(
        QMessageBox,
        "critical",
        lambda *_args: attempted.append(QApplication.instance() is None),
    )

    if refused:
        with pytest.raises(RuntimeError):
            entrypoint.show_startup_error_dialog("标题", "正文")
        assert attempted == []
    else:
        entrypoint.show_startup_error_dialog("标题", "正文")
        # 建对话框时 QApplication 已经在了。
        assert attempted == ["application", False]
