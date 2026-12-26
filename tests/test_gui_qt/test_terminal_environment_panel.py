"""设置 › 环境变量，变量窗口，调试窗口里的提示。"""

from __future__ import annotations

import os
import re

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from core.terminal_environment import (
    FAILED,
    READY,
    REASON_ERROR,
    REASON_NO_FILE,
    REASON_NO_RESULT,
    REASON_NO_SHELL,
    REASON_TIMEOUT,
    STAGE_CODE,
    STAGE_FILE,
    CustomChanges,
    EnvironmentOptions,
    Reading,
    TerminalEnvironmentState,
    terminal_environment,
)
from gui_qt import application
from gui_qt.i18n import LanguageController
from gui_qt.qc_preferences import environment_options, set_environment_options
from gui_qt.terminal_environment_panel import (
    TerminalEnvironmentDialog,
    is_secret_variable,
    TerminalEnvironmentPage,
    programs_found_through_terminal,
)

pytestmark = pytest.mark.skipif(os.name == "nt", reason="uses POSIX paths and programs")


def _settings(tmp_path) -> QSettings:
    return QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)


def _language(tmp_path, language="zh_CN") -> LanguageController:
    return LanguageController(settings=_settings(tmp_path), language=language)


def _state(monkeypatch, *, reading=False, options=EnvironmentOptions(), finished=0, **result) -> None:
    monkeypatch.setattr(
        terminal_environment, "_state",
        TerminalEnvironmentState(
            reading=reading, shell="/bin/bash", options=options,
            result=Reading(**result), finished=finished,
        ),
    )


@pytest.fixture
def freeview(tmp_path, monkeypatch):
    program = tmp_path / "fs" / "bin" / "freeview"
    program.parent.mkdir(parents=True)
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    _state(monkeypatch, status=READY, variables={"PATH": f"{program.parent}:/usr/bin:/bin", "FSLDIR": "/opt/fsl"})
    return program


def _page(qtbot, tmp_path, language="zh_CN") -> TerminalEnvironmentPage:
    page = TerminalEnvironmentPage(_settings(tmp_path), _language(tmp_path, language))
    qtbot.addWidget(page)
    page.retranslate_ui()
    return page


def test_it_is_on_by_default_and_the_switch_is_remembered(
    qtbot, tmp_path, terminal_environment_reads
):
    page = _page(qtbot, tmp_path)
    assert page.enable_box.isChecked()
    assert (page.file_edit.text(), page.code_edit.toPlainText()) == ("", "")
    page.enable_box.setChecked(False)
    assert environment_options(_settings(tmp_path)) == EnvironmentOptions(automatic=False)
    assert page.status_label.text().startswith("没有自动读取")
    assert not page.reload_button.isEnabled()
    page.enable_box.setChecked(True)
    page.reload_button.click()
    assert terminal_environment_reads == [
        EnvironmentOptions(automatic=False), EnvironmentOptions(), EnvironmentOptions(),
    ]


def test_the_status_follows_the_read(qtbot, tmp_path, monkeypatch):
    _state(monkeypatch, reading=True)
    page = _page(qtbot, tmp_path)
    page.show()
    assert page.status_label.text() == "正在读取…"
    _state(monkeypatch, status=READY, variables={"FSLDIR_FOR_TEST": "/opt/fsl"})
    qtbot.waitUntil(lambda: "1 个变量" in page.status_label.text(), timeout=3000)
    assert not page._poll.isActive()
    _state(monkeypatch, status=FAILED, reason=REASON_TIMEOUT)
    page.refresh()
    assert "超过 10 秒" in page.status_label.text()
    assert page.status_label.property("role") == "error"


@pytest.mark.parametrize("language", ["zh_CN", "en"])
@pytest.mark.parametrize("system", ["Linux", "Windows"])
def test_every_outcome_has_its_sentence(qtbot, tmp_path, monkeypatch, language, system):
    monkeypatch.setattr(terminal_environment, "system", system)
    page = _page(qtbot, tmp_path, language)
    custom = EnvironmentOptions(code="x")
    for reason in (REASON_TIMEOUT, REASON_NO_SHELL, REASON_NO_RESULT):
        _state(monkeypatch, options=custom, status=FAILED, reason=reason)
        page.refresh()
        assert page.status_label.text()
    for reason in (REASON_TIMEOUT, REASON_NO_SHELL, REASON_NO_RESULT, REASON_NO_FILE, REASON_ERROR):
        for stage in ("", STAGE_FILE, STAGE_CODE):
            _state(monkeypatch, options=custom, status=READY, custom_reason=reason, custom_stage=stage)
            page.refresh()
            assert page.custom_status.text()
    _state(monkeypatch, options=custom, status=READY, custom=CustomChanges())
    page.refresh()
    assert page.status_label.text()
    assert ("set" if system == "Windows" else "export") in page.custom_status.text()


def test_file_and_code_run_on_apply_and_are_kept_only_once_they_work(
    qtbot, tmp_path, monkeypatch, terminal_environment_reads
):
    page = _page(qtbot, tmp_path)
    page.show()
    assert not page.apply_button.isEnabled() and page.unapplied_label.isHidden()
    page.code_edit.setPlainText("export A=1\nmodul load fsl\n")
    assert page.apply_button.isEnabled() and not page.unapplied_label.isHidden()
    assert terminal_environment_reads == []
    tried = EnvironmentOptions(code="export A=1\nmodul load fsl")
    page.apply_button.click()
    assert terminal_environment_reads == [tried]

    before = CustomChanges({}, {"OLD_ONE": "1"})
    _state(
        monkeypatch, options=tried, finished=1, status=READY, custom=before,
        custom_reason=REASON_ERROR, custom_stage=STAGE_CODE, custom_output="modul: command not found",
    )
    page.refresh()
    assert "没有生效：代码执行出错" in page.custom_status.text()
    assert "继续使用上一次生效的结果" in page.custom_status.text()
    assert page.custom_status.property("role") == "error"
    assert page.output_edit.toPlainText() == "modul: command not found"
    assert environment_options(_settings(tmp_path)).code == ""
    assert page.apply_button.isEnabled() and not page.unapplied_label.isHidden()

    page.code_edit.setPlainText("export A=1")
    page.apply_button.click()
    _state(
        monkeypatch, options=EnvironmentOptions(code="export A=1"), finished=2,
        status=READY, custom=CustomChanges({}, {"A": "1"}),
    )
    page.refresh()
    assert page.custom_status.text() == "已生效，改动了 1 个变量：A"
    assert page.output_edit.isHidden() and not page.apply_button.isEnabled()
    assert environment_options(_settings(tmp_path)) == EnvironmentOptions(code="export A=1")

    page.code_edit.clear()
    page.apply_button.click()
    assert environment_options(_settings(tmp_path)) == EnvironmentOptions()
    assert terminal_environment_reads[-1] == EnvironmentOptions()


def test_discarding_goes_back_to_what_is_in_effect(
    qtbot, tmp_path, monkeypatch, terminal_environment_reads
):
    saved = EnvironmentOptions(file="/opt/env.sh", code="export A=1")
    set_environment_options(_settings(tmp_path), saved)
    _state(monkeypatch, options=saved, status=READY, custom=CustomChanges({}, {"A": "1"}))
    page = _page(qtbot, tmp_path)
    page.code_edit.setPlainText("export A=2")
    page.discard_button.click()
    assert (page.file_edit.text(), page.code_edit.toPlainText()) == (saved.file, saved.code)
    assert terminal_environment_reads == []


def test_a_real_file_and_code_from_the_page_reach_commands(qtbot, tmp_path, monkeypatch):
    """整条路径：填写、点应用、执行、保存、外部命令拿到变量。"""
    from core.code_executor import external_command_environment
    from core.terminal_environment import TerminalEnvironment
    from gui_qt import terminal_environment_panel as panel

    reader = TerminalEnvironment()
    monkeypatch.setattr(panel, "terminal_environment", reader)
    monkeypatch.setattr("core.code_executor.terminal_environment", reader)
    monkeypatch.setenv("HOME", str(tmp_path))
    file = tmp_path / "env.sh"
    file.write_text("export EASYQC_FROM_FILE=1\n", encoding="utf-8")
    page = _page(qtbot, tmp_path)
    page.file_edit.setText(str(file))
    page.code_edit.setPlainText("export EASYQC_FROM_CODE=$EASYQC_FROM_FILE$EASYQC_FROM_FILE")
    page.apply_button.click()
    qtbot.waitUntil(lambda: "已生效" in page.custom_status.text(), timeout=20000)
    environment = external_command_environment()
    assert (environment["EASYQC_FROM_FILE"], environment["EASYQC_FROM_CODE"]) == ("1", "11")
    assert "EASYQC_FROM_FILE" not in os.environ
    assert environment_options(_settings(tmp_path)).file == str(file)
    origins = {name: origin for name, _value, origin in panel.command_environment_origins()}
    assert origins["EASYQC_FROM_CODE"] == panel.CUSTOM


@pytest.mark.parametrize("language", ["zh_CN", "en"])
def test_the_window_lists_every_variable_with_its_origin(qtbot, tmp_path, freeview, language):
    dialog = TerminalEnvironmentDialog(_language(tmp_path, language))
    qtbot.addWidget(dialog)
    rows = {
        dialog.table.item(row, 0).text(): (dialog.table.item(row, 1).text(), dialog.table.item(row, 2).text())
        for row in range(dialog.table.rowCount())
    }
    terminal, inherited = ("自动读取", "EasyQC 启动时") if language == "zh_CN" else ("Automatic", "EasyQC at startup")
    assert rows["FSLDIR"] == ("/opt/fsl", terminal)
    assert rows["HOME"][1] == inherited
    matching = [name for name, (value, _origin) in rows.items()
                if "fsld" in name.casefold() or "fsld" in value.casefold()]
    dialog.search_edit.setText("fsld")
    assert [dialog.table.item(r, 0).text() for r in range(dialog.table.rowCount())
            if not dialog.table.isRowHidden(r)] == matching
    assert "FSLDIR" in matching
    if language == "en":
        shown = [dialog.windowTitle(), dialog.intro_label.text(), dialog.status_label.text()]
        assert not re.search(r"[\u4e00-\u9fff]", "".join(shown))


def test_programs_only_the_terminal_finds_are_named(freeview):
    found = [("freeview", str(freeview))]
    assert programs_found_through_terminal("freeview", shell=False) == found
    assert programs_found_through_terminal(str(freeview), shell=False) == []
    assert programs_found_through_terminal("ls", shell=False) == []
    assert programs_found_through_terminal(
        "export A=1 && B=2 freeview -v x.nii; ls", shell=True
    ) == found
    assert programs_found_through_terminal("echo freeview", shell=True) == []


@pytest.mark.parametrize("mode", ["direct", "shell"])
def test_the_debug_window_says_that_another_computer_may_not_find_it(
    qtbot, tmp_path, freeview, mode
):
    from tests.test_gui_qt.test_command_debug_dialog import _dialog

    dialog = _dialog(qtbot, tmp_path, code='freeview "{path}"', interper=mode)
    try:
        dialog.refresh_result()
        assert f"程序 freeview：{freeview}" in dialog.result_edit.toPlainText()
        dialog.environment_button.click()
        (window,) = [w for w in QApplication.topLevelWidgets() if isinstance(w, TerminalEnvironmentDialog)]
        window.close()
    finally:
        dialog.discard()


@pytest.mark.parametrize("options", [
    EnvironmentOptions(),
    EnvironmentOptions(automatic=False),
    EnvironmentOptions(automatic=False, file="/opt/env.sh", code="export A=1"),
])
def test_the_launchers_start_it_as_set(monkeypatch, tmp_path, terminal_environment_reads, options):
    settings = _settings(tmp_path)
    set_environment_options(settings, options)
    monkeypatch.setattr(application, "application_settings", lambda: settings)
    monkeypatch.setattr(application, "install_error_hooks", lambda: None)
    monkeypatch.setattr(application, "build_app_services", lambda _path: object())
    monkeypatch.setattr(application, "run_qt_application", lambda _argv, _services, **_script: 0)
    assert application.launch_qt(["easyqc"], registry_path=tmp_path / "projects.json") == 0
    assert terminal_environment_reads == [options]


@pytest.mark.parametrize(
    ("name", "value", "secret"),
    [
        ("OPENAI_API_KEY", "sk-1", True), ("DB_PASSWORD", "x", True), ("hf_token", "x", True),
        ("PROXY", "http://me:pw@host:80", True), ("FREESURFER_HOME", "/opt/fs", False),
        ("PATH", "/usr/bin:/keys/bin", False), ("KEYBOARD", "us", False),
        ("HTTP_PROXY", "http://127.0.0.1:7890", False),
    ],
)
def test_passwords_and_keys_are_not_shown(name, value, secret):
    assert is_secret_variable(name, value) is secret


def test_the_window_hides_a_password_and_does_not_find_it(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("EASYQC_TEST_API_KEY", "very-private")
    dialog = TerminalEnvironmentDialog(_language(tmp_path, "zh_CN"))
    qtbot.addWidget(dialog)
    rows = {
        dialog.table.item(row, 0).text(): dialog.table.item(row, 1)
        for row in range(dialog.table.rowCount())
    }
    cell = rows["EASYQC_TEST_API_KEY"]
    assert "very-private" not in cell.text() + cell.toolTip()
    dialog.search_edit.setText("very-private")
    assert all(dialog.table.isRowHidden(row) for row in range(dialog.table.rowCount()))
