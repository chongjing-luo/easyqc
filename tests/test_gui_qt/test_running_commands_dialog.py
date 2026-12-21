"""Manual cleanup of viewer commands EasyQC still tracks."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QSettings, Qt

from core.code_executor import RunningCommand
from core.command_output import ViewerExecutionContext
from gui_qt.i18n import LanguageController
from gui_qt.running_commands_dialog import QtRunningCommandsDialog


def _command(execution_id, easyqcid, label, *, launcher_exited=False, pid=4000):
    return RunningCommand(
        execution_id=execution_id,
        pid=pid,
        label=label,
        context=ViewerExecutionContext("AnatQC", "lcj", easyqcid, 0),
        started_at=datetime(2026, 12, 7, 20, 15, 3),
        launcher_exited=launcher_exited,
    )


class _Provider:
    def __init__(self, commands):
        self.commands = list(commands)
        self.stopped: list[tuple[str, ...]] = []

    def running_commands(self):
        return tuple(self.commands)

    def stop_commands(self, execution_ids):
        ids = tuple(execution_ids)
        self.stopped.append(ids)
        self.commands = [item for item in self.commands if item.execution_id not in ids]
        return len(ids)


def _dialog(qtbot, tmp_path, provider, language="zh_CN"):
    controller = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language=language,
    )
    dialog = QtRunningCommandsDialog(provider, language=controller)
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def _checked_ids(dialog):
    return [
        dialog.table.item(row, 0).data(Qt.UserRole)
        for row in range(dialog.table.rowCount())
        if dialog.table.item(row, 0).checkState() == Qt.Checked
    ]


def test_lists_commands_with_item_program_time_and_state(qtbot, tmp_path):
    provider = _Provider(
        [
            _command("C1", "sub-01", "/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL /d/1.nii"),
            _command("C2", "sub-02", "freeview -v /d/2.mgz &", launcher_exited=True, pid=4001),
        ]
    )
    dialog = _dialog(qtbot, tmp_path, provider)

    assert dialog.windowTitle() == "正在运行的命令"
    assert dialog.table.rowCount() == 2
    row = [dialog.table.item(0, column).text() for column in (1, 3, 4)]
    assert row == ["sub-01", "20:15:03", "运行中"]
    # The whole command is shown (middle-elided when narrow), so two launches
    # of one program (e.g. macOS ``open -a``) stay distinguishable.
    assert dialog.table.item(0, 2).text() == (
        "/Applications/MRIcroGL.app/Contents/MacOS/MRIcroGL /d/1.nii"
    )
    assert dialog.table.item(0, 2).toolTip().endswith("/d/1.nii")
    assert dialog.table.textElideMode() == Qt.ElideMiddle
    assert dialog.table.item(1, 4).text() == "后台运行（启动命令已退出）"
    assert "关掉窗口" in dialog.intro_label.text()
    assert _checked_ids(dialog) == []
    assert not dialog.stop_button.isEnabled()
    assert dialog.stop_button.property("role") == "danger"


def test_stop_selected_ends_only_checked_commands_and_refreshes(qtbot, tmp_path):
    provider = _Provider([_command("C1", "sub-01", "viewer a"), _command("C2", "sub-02", "viewer b")])
    dialog = _dialog(qtbot, tmp_path, provider)

    dialog.table.item(1, 0).setCheckState(Qt.Checked)
    assert dialog.stop_button.isEnabled()
    qtbot.mouseClick(dialog.stop_button, Qt.LeftButton)

    assert provider.stopped == [("C2",)]
    assert dialog.table.rowCount() == 1
    assert dialog.table.item(0, 1).text() == "sub-01"
    assert dialog.status_label.text() == "已结束 1 个命令"
    assert not dialog.stop_button.isEnabled()


def test_select_all_and_empty_state(qtbot, tmp_path):
    provider = _Provider([_command("C1", "sub-01", "viewer a"), _command("C2", "sub-02", "viewer b")])
    dialog = _dialog(qtbot, tmp_path, provider)

    qtbot.mouseClick(dialog.select_all_button, Qt.LeftButton)
    assert _checked_ids(dialog) == ["C1", "C2"]
    qtbot.mouseClick(dialog.stop_button, Qt.LeftButton)

    assert provider.stopped == [("C1", "C2")]
    assert dialog.table.isHidden()
    assert dialog.empty_label.isVisible()
    assert dialog.empty_label.text() == "没有正在运行的命令"
    assert not dialog.select_all_button.isEnabled()


def test_refresh_drops_commands_that_ended_meanwhile(qtbot, tmp_path):
    provider = _Provider([_command("C1", "sub-01", "viewer a")])
    dialog = _dialog(qtbot, tmp_path, provider)
    provider.commands = []

    qtbot.mouseClick(dialog.refresh_button, Qt.LeftButton)

    assert dialog.empty_label.isVisible()


def test_provider_errors_are_shown(qtbot, tmp_path):
    class Broken(_Provider):
        def stop_commands(self, execution_ids):
            raise RuntimeError("cannot signal process group")

    dialog = _dialog(qtbot, tmp_path, Broken([_command("C1", "sub-01", "viewer a")]))
    dialog.table.item(0, 0).setCheckState(Qt.Checked)
    qtbot.mouseClick(dialog.stop_button, Qt.LeftButton)

    assert dialog.error_label.isVisible()
    assert dialog.error_label.text() == "cannot signal process group"


def test_english_texts(qtbot, tmp_path):
    provider = _Provider([_command("C1", "sub-01", "viewer a", launcher_exited=True)])
    dialog = _dialog(qtbot, tmp_path, provider, language="en")

    assert dialog.windowTitle() == "Running commands"
    assert dialog.stop_button.text() == "Stop selected"
    assert dialog.table.item(0, 4).text() == "In background (launch command exited)"
