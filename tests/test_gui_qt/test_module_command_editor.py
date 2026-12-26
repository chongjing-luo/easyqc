from __future__ import annotations

import sys

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QDialog

from core.code_executor import default_command_mode
from gui_qt.i18n import LanguageController
from gui_qt.module_command_editor import ModuleCommandGroupsEditor
from models.qcmodule import CommandGroup, QCModule


def _language(tmp_path) -> LanguageController:
    return LanguageController(
        settings=QSettings(
            str(tmp_path / "language.ini"), QSettings.IniFormat
        )
    )


def test_editor_adds_moves_removes_and_renumbers_groups(qtbot, tmp_path):
    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)

    assert editor.groups() == (("", default_command_mode()),)
    editor.cards[0].set_values("first cmd", "direct")
    editor.add_group("second cmd", "shell")
    editor.add_group()
    editor.cards[2].set_values("third cmd", "direct")
    assert editor.groups() == (
        ("first cmd", "direct"),
        ("second cmd", "shell"),
        ("third cmd", "direct"),
    )
    assert [card.index_label.text() for card in editor.cards] == [
        "命令组 1",
        "命令组 2",
        "命令组 3",
    ]
    assert not editor.cards[0].up_button.isEnabled()
    assert not editor.cards[2].down_button.isEnabled()
    assert editor.cards[1].up_button.isEnabled()
    assert editor.cards[1].down_button.isEnabled()

    editor._move_card(editor.cards[2], -1)
    assert editor.groups() == (
        ("first cmd", "direct"),
        ("third cmd", "direct"),
        ("second cmd", "shell"),
    )

    editor._confirm_remove = lambda _card, _number: True  # answered: remove
    editor._remove_card(editor.cards[0])
    assert editor.groups() == (
        ("third cmd", "direct"),
        ("second cmd", "shell"),
    )
    assert [card.index_label.text() for card in editor.cards] == [
        "命令组 1",
        "命令组 2",
    ]

    # 空白组在 payload 里丢弃，但 groups() 原样返回
    editor.add_group()
    assert editor.groups()[-1] == ("", default_command_mode())
    payload = editor.command_groups_payload()
    assert [(group.code, group.interper) for group in payload.values()] == [
        ("third cmd", "direct"),
        ("second cmd", "shell"),
    ]


def test_editor_splits_legacy_multicmd_but_keeps_prefix_whole(
    qtbot, tmp_path,
):
    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)

    editor.set_module(
        QCModule(
            name="A",
            label="A",
            code="MULTICMD\nfreeview {image}\n;|\nTMP=$(mktemp)",
            interper="shell",
        )
    )
    assert editor.groups() == (
        ("freeview {image}", "shell"),
        ("TMP=$(mktemp)", "shell"),
    )

    editor.set_module(
        QCModule(
            name="B",
            label="B",
            code="cd /data; MULTICMD a;|b",
            interper="shell",
        )
    )
    assert editor.groups() == (("cd /data; MULTICMD a;|b", "shell"),)

    editor.set_module(
        QCModule(
            name="C",
            label="C",
            commands={
                "1": CommandGroup("1", "viewer", "direct"),
                "2": CommandGroup("2", "echo | cat", "shell"),
            },
        )
    )
    assert editor.groups() == (
        ("viewer", "direct"),
        ("echo | cat", "shell"),
    )

    # 无命令模块与空文本都给一张空白的默认方式组卡片
    editor.set_module(QCModule(name="D", label="D"))
    assert editor.groups() == (("", default_command_mode()),)


def test_editor_switches_language_without_losing_drafts(qtbot, tmp_path):
    language = _language(tmp_path)
    editor = ModuleCommandGroupsEditor(language)
    qtbot.addWidget(editor)
    editor.cards[0].set_values("viewer {image}", "direct")
    editor.add_group()

    language.set_language("en")

    assert editor.cards[0].index_label.text() == "Command group 1"
    assert editor.cards[1].index_label.text() == "Command group 2"
    assert editor.cards[0].mode_label.text() == "Direct"
    assert editor.cards[0].debug_button.text() == "Debug"
    assert editor.cards[1].summary_label.text() == "(empty)"
    assert editor.add_button.text() == "Add command group"
    assert editor.groups() == (
        ("viewer {image}", "direct"),
        ("", default_command_mode()),
    )


def test_removing_a_command_group_asks_first(qtbot, tmp_path) -> None:
    """The × of a command group deletes only after a confirmation."""

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox

    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.set_groups([("viewer {image}\nsecond line", "direct"), ("other", "shell")])
    asked = []

    def answer(button):
        box = editor.active_remove_confirmation
        asked.append((box.windowTitle(), box.text()))
        assert box.defaultButton() is box.button(QMessageBox.No)
        box.button(button).click()

    QTimer.singleShot(0, lambda: answer(QMessageBox.No))
    editor.cards[0].remove_button.click()
    assert len(editor.cards) == 2  # kept
    # macOS shows a message box as a native alert, which has no window title.
    if sys.platform != "darwin":
        assert asked[0][0] == "删除命令组 1？"
    assert "viewer {image} …" in asked[0][1]

    QTimer.singleShot(0, lambda: answer(QMessageBox.Yes))
    with qtbot.waitSignal(editor.groupsChanged):
        editor.cards[0].remove_button.click()
    assert editor.groups() == (("other", "shell"),)

    # An empty group goes without a question.
    editor.add_group()
    assert len(editor.cards) == 2
    editor.cards[1].remove_button.click()
    assert len(editor.cards) == 1 and len(asked) == 2


def test_remove_question_mentions_unapplied_debug_edits(qtbot, tmp_path) -> None:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox

    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.set_groups([("viewer {image}", "direct")])
    dialog = editor.open_debug(editor.cards[0])
    dialog.code_edit.setPlainText("viewer --changed {image}")
    texts = []

    def answer():
        box = editor.active_remove_confirmation
        texts.append(box.text())
        box.button(QMessageBox.No).click()

    QTimer.singleShot(0, answer)
    editor.cards[0].remove_button.click()
    assert "没应用的修改" in texts[0]
    assert len(editor.cards) == 1
    dialog.discard()


# T67：调试窗口的「应用并保存模块」。保存由宿主提供，回填之后才调用，成功才关窗。
def test_without_an_apply_saver_the_debug_window_ends_with_apply(qtbot, tmp_path):
    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.set_groups([("viewer {image}", "direct")])

    dialog = editor.open_debug(editor.cards[0])

    assert dialog.apply_button.text() == "应用"
    editor.close_debug_windows()


def test_apply_saver_must_be_callable(qtbot, tmp_path):
    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    with pytest.raises(TypeError):
        editor.set_apply_saver("nope")


def _ends_of(dialog) -> tuple[list, list]:
    """``finished`` 的结果与 ``runner.close`` 被调用的次数（结束一次只关一次）。"""

    results = []
    closes = []
    close_runner = dialog.runner.close
    dialog.runner.close = lambda: (closes.append("close"), close_runner())
    dialog.finished.connect(results.append)
    return results, closes


def test_debug_apply_and_save_ends_once_as_accepted_when_the_save_reloads_the_rows(
    qtbot, tmp_path,
):
    """保存成功后宿主重载表单、行被重建：窗口只结束一次，且是 Accepted（不是先被丢弃）。"""
    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.set_groups([("viewer {image}", "direct")])

    def save_that_reloads_the_rows():
        editor.set_groups(editor.groups())  # 表单重新显示保存后的模块
        return True

    editor.set_apply_saver(save_that_reloads_the_rows)
    dialog = editor.open_debug(editor.cards[0])
    assert dialog.apply_button.text() == "应用并保存模块"
    results, closes = _ends_of(dialog)
    dialog.code_edit.setPlainText("viewer --edited {image}")

    dialog.apply()

    assert editor.groups() == (("viewer --edited {image}", "direct"),)
    assert editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert closes == ["close"]


def test_debug_apply_and_save_keeps_a_new_group_once_when_the_form_is_not_saved(
    qtbot, tmp_path,
):
    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.set_groups([])
    outcome = {"saved": False}
    editor.set_apply_saver(lambda: outcome["saved"])
    dialog = editor.open_new_group_debug()
    dialog.code_edit.setPlainText("viewer {image}")

    dialog.apply()

    # 行已经加进表单，窗口留着；新组的标签页换成了这一行的标签页，内容还在
    assert editor.groups() == (("viewer {image}", default_command_mode()),)
    assert editor.debug_window() is dialog and dialog.isVisible()
    assert [
        dialog.group_tabs.tabText(index) for index in range(dialog.group_tabs.count())
    ] == ["命令组 1", "全部"]
    assert dialog.current_key() == id(editor.cards[0])
    assert dialog.code_edit.toPlainText() == "viewer {image}"
    assert not dialog.is_dirty()

    # 表单修好后再点一次：保存并关窗，这一行不会加第二遍
    outcome["saved"] = True
    results, closes = _ends_of(dialog)
    dialog.apply()
    assert editor.groups() == (("viewer {image}", default_command_mode()),)
    assert editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert closes == ["close"]
