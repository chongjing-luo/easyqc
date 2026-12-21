"""The rater can be entered right where QC start asks for it (R2-10b)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog

from core.configuration_service import ConfigurationError
from gui_qt.i18n import LanguageController
from gui_qt.missing_rater_dialog import QtMissingRaterDialog


def _dialog(qtbot, tmp_path, *, save_rater=None, language="zh_CN"):
    controller = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language=language,
    )
    saved: list[str] = []
    dialog = QtMissingRaterDialog(
        "AnatQC label",
        save_rater=save_rater or saved.append,
        language=controller,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog, saved


def test_layout_puts_rater_field_first_and_actions_in_fixed_order(qtbot, tmp_path):
    dialog, _saved = _dialog(qtbot, tmp_path)

    assert dialog.windowTitle() == "未填写质控员"
    assert "AnatQC label" in dialog.message_label.text()
    assert dialog.rater_label.text() == "质控员"
    # Receives focus as soon as the dialog window is active.
    assert dialog.focusWidget() is dialog.rater_edit
    assert dialog.rater_edit.maxLength() == 32
    assert "英文字母、数字和下划线" in dialog.rule_label.text()
    # Fixed order on every platform: alternative left, primary right-most.
    buttons = (dialog.read_only_button, dialog.cancel_button, dialog.save_button)
    assert [button.text() for button in buttons] == [
        "以只读方式打开",
        "取消",
        "保存并启动",
    ]
    xs = [button.mapTo(dialog, button.rect().topLeft()).x() for button in buttons]
    assert xs == sorted(xs)
    assert dialog.save_button.isDefault()
    assert dialog.save_button.property("role") == "primary"


def test_save_is_enabled_only_for_a_valid_rater_and_explains_why(qtbot, tmp_path):
    dialog, _saved = _dialog(qtbot, tmp_path)

    assert not dialog.save_button.isEnabled()
    qtbot.keyClicks(dialog.rater_edit, "lcj")
    assert dialog.save_button.isEnabled()
    assert dialog.rule_label.property("role") == "tertiary"

    for invalid in ("罗崇敬", "l cj", "CON"):
        dialog.rater_edit.setText(invalid)
        assert not dialog.save_button.isEnabled(), invalid
        assert dialog.rule_label.property("role") == "error", invalid
        assert "中文" in dialog.rule_label.text()


def test_save_stores_rater_then_accepts(qtbot, tmp_path):
    dialog, saved = _dialog(qtbot, tmp_path)

    qtbot.keyClicks(dialog.rater_edit, "  lcj ")
    qtbot.mouseClick(dialog.save_button, Qt.LeftButton)

    assert saved == ["lcj"]
    assert dialog.choice == "save"
    assert dialog.rater() == "lcj"
    assert dialog.result() == QDialog.Accepted


def test_enter_in_the_field_saves(qtbot, tmp_path):
    dialog, saved = _dialog(qtbot, tmp_path)

    qtbot.keyClicks(dialog.rater_edit, "rater_1")
    qtbot.keyClick(dialog.rater_edit, Qt.Key_Return)

    assert saved == ["rater_1"]
    assert dialog.choice == "save"


def test_failed_save_keeps_the_dialog_open_with_the_reason(qtbot, tmp_path):
    def refuse(_rater):
        raise RuntimeError("项目正被另一个窗口写入")

    dialog, _saved = _dialog(qtbot, tmp_path, save_rater=refuse)
    qtbot.keyClicks(dialog.rater_edit, "lcj")
    qtbot.mouseClick(dialog.save_button, Qt.LeftButton)

    assert dialog.isVisible()
    assert dialog.choice == "cancel"
    assert dialog.error_label.isVisible()
    assert dialog.error_label.text() == "项目正被另一个窗口写入"


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("zh_CN", "项目设置在这次保存开始之后被另一个操作改过，这次没有保存。请再保存一次。"),
        (
            "en",
            "The project settings were changed by another operation after this save began, "
            "so it was not saved. Save again.",
        ),
    ],
)
def test_conflicting_save_keeps_the_typed_rater_and_saving_again_works(
    qtbot, tmp_path, language, expected
):
    """A settings conflict refuses the save and says to save again (in the
    interface language); that one goes through with the rater that is still in
    the field."""
    message = "项目设置在这次保存开始之后被另一个操作改过，这次没有保存。请再保存一次。"
    attempts: list[str] = []

    def refuse_the_first_save(rater):
        attempts.append(rater)
        if len(attempts) == 1:
            raise ConfigurationError(message)

    dialog, _saved = _dialog(
        qtbot, tmp_path, save_rater=refuse_the_first_save, language=language
    )
    qtbot.keyClicks(dialog.rater_edit, "lcj")
    qtbot.mouseClick(dialog.save_button, Qt.LeftButton)

    assert dialog.isVisible()
    assert dialog.error_label.text() == expected
    assert dialog.rater() == "lcj"

    qtbot.mouseClick(dialog.save_button, Qt.LeftButton)

    assert attempts == ["lcj", "lcj"]
    assert dialog.choice == "save"
    assert dialog.result() == QDialog.Accepted


@pytest.mark.parametrize(
    ("button", "choice", "result"),
    [
        ("read_only_button", "read_only", QDialog.Accepted),
        ("cancel_button", "cancel", QDialog.Rejected),
    ],
)
def test_read_only_and_cancel(qtbot, tmp_path, button, choice, result):
    dialog, saved = _dialog(qtbot, tmp_path)
    qtbot.keyClicks(dialog.rater_edit, "lcj")

    qtbot.mouseClick(getattr(dialog, button), Qt.LeftButton)

    assert saved == []
    assert dialog.choice == choice
    assert dialog.result() == result


def test_english_texts(qtbot, tmp_path):
    dialog, _saved = _dialog(qtbot, tmp_path, language="en")

    assert dialog.windowTitle() == "No rater"
    assert [
        dialog.read_only_button.text(),
        dialog.cancel_button.text(),
        dialog.save_button.text(),
    ] == ["Open read-only", "Cancel", "Save and start"]
    dialog.rater_edit.setText("罗")
    assert "English letters" in dialog.rule_label.text()
