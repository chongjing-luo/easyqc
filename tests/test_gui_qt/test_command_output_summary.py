"""Collapsed status strip of the command output panel."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QDesktopServices

from gui_qt.command_output_panel import QtCommandOutputPanel, command_display_name
from gui_qt.i18n import LanguageController
from tests.test_gui_qt.test_command_output_panel import (
    _event,
    _FakeOutputProvider,
    _status,
)


def _panel(qtbot, tmp_path, *events, language=None):
    provider = _FakeOutputProvider(_status(tmp_path / "viewer.log"))
    provider.add(*events)
    panel = QtCommandOutputPanel(provider, language=language)
    qtbot.addWidget(panel)
    panel.timer.stop()
    panel.refresh_output()
    panel.show()
    return panel, provider


def _stopped_exit(sequence, execution_id="C001", code=-15):
    return replace(
        _event(sequence, "exit", f"code={code}", execution_id=execution_id, returncode=code),
        stop_requested=True,
    )


def test_command_display_name_uses_program_basename():
    assert command_display_name("freeview -v /data/T1.nii.gz") == "freeview"
    assert command_display_name("'/opt/My Apps/MRIcroGL' -s x.py") == "MRIcroGL"
    assert command_display_name(r"C:\Tools\fsleyes.exe a.nii") == "fsleyes.exe"
    assert command_display_name('viewer "unbalanced') == "viewer"
    assert command_display_name("   ") == ""
    assert len(command_display_name("x" * 80)) == 40


def test_actions_are_only_shown_when_expanded_and_strip_click_toggles(
    qtbot,
    tmp_path,
):
    panel, _provider = _panel(qtbot, tmp_path)
    actions = (panel.copy_button, panel.clear_button, panel.open_log_button)
    assert all(button.isVisible() for button in actions)

    panel.set_expanded(False)
    assert not any(button.isVisible() for button in actions)
    assert panel.toggle_button.isVisible()
    assert panel.toggle_button.toolTip() == "展开"

    qtbot.mouseClick(panel.title_label, Qt.LeftButton)
    assert panel.expanded
    assert all(button.isVisible() for button in actions)
    qtbot.mouseClick(panel.summary_label, Qt.LeftButton)
    assert not panel.expanded


def test_summary_states_distinguish_running_stopped_success_and_failure(
    qtbot,
    tmp_path,
):
    panel, provider = _panel(
        qtbot,
        tmp_path,
        _event(1, "start", "module=A rater=r easyqcid=S1 index=0"),
        _event(2, "command", "freeview -v scan.nii.gz"),
    )
    assert panel.summary_state() == "running"
    assert panel.running_label.isVisible()
    assert panel.summary_label.text() == "freeview 运行中"

    provider.add(_stopped_exit(3))
    panel.refresh_output()
    assert panel.summary_state() == "stopped"
    assert not panel.running_label.isVisible()
    assert panel.summary_label.text().startswith("上次命令已关闭 · ")
    assert panel.summary_label.property("role") == "secondary"

    provider.add(
        _event(4, "start", "x", execution_id="C002"),
        _event(5, "command", "fsleyes a.nii", execution_id="C002"),
        _event(6, "exit", "code=0", execution_id="C002", returncode=0),
    )
    panel.refresh_output()
    assert panel.summary_state() == "success"
    assert panel.summary_label.text().startswith("上次命令已完成 · ")

    provider.add(
        _event(7, "start", "x", execution_id="C003"),
        _event(8, "command", "viewer a.nii", execution_id="C003"),
        _event(9, "exit", "code=2", execution_id="C003", returncode=2),
    )
    panel.refresh_output()
    assert panel.summary_state() == "failed"
    assert panel.summary_label.text().startswith("上次命令失败（退出码 2）")
    assert panel.summary_label.property("role") == "error"
    assert panel.status_dot.accessibleName() == "上次命令失败"


def test_log_problem_is_visible_while_collapsed(qtbot, tmp_path):
    panel, provider = _panel(qtbot, tmp_path)
    panel.set_expanded(False)
    provider.status = _status(enabled=False, warning="permission denied")
    panel.refresh_output()

    assert panel.summary_state() == "attention"
    assert "文件日志不可用" in panel.summary_label.text()
    assert "permission denied" in panel.summary_label.toolTip()


def test_failed_open_log_stays_visible_while_collapsed(qtbot, tmp_path, monkeypatch):
    """The strip keeps saying the log could not be opened across polls."""

    panel, _provider = _panel(qtbot, tmp_path)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda _url: False)
    qtbot.mouseClick(panel.open_log_button, Qt.LeftButton)
    panel.set_expanded(False)
    assert panel.summary_state() == "attention"
    assert panel.summary_label.text() == "文件日志不可用"

    for _ in range(3):
        panel.refresh_output()

    assert panel.summary_state() == "attention"
    assert panel.summary_label.text() == "文件日志不可用"
    assert "无法打开命令日志" in panel.summary_label.toolTip()


def test_summary_and_tooltips_follow_language(qtbot, tmp_path):
    language = LanguageController(
        settings=QSettings(str(tmp_path / "summary-language.ini"), QSettings.IniFormat)
    )
    panel, _provider = _panel(
        qtbot,
        tmp_path,
        _event(1, "start", "x"),
        _event(2, "command", "viewer a.nii"),
        _event(3, "exit", "code=4", returncode=4),
        language=language,
    )
    language.set_language("en")

    assert panel.summary_label.text().startswith("Last command failed (exit 4)")
    assert panel.copy_button.toolTip() == "Copy all"
    assert panel.toggle_button.toolTip() == "Collapse"
    assert panel.status_dot.accessibleName() == "Last command failed"
