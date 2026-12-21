"""Template-editor starter scores are English in every interface language."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog, QTableWidgetItem

from core.template_service import TemplateService
from gui_qt.cross_project_settings_page import QtCrossProjectSettingsPage
from gui_qt.i18n import LanguageController
from gui_qt.module_command_editor import module_command_groups
from gui_qt.module_template_editor import QtModuleTemplateEditor
from tests.test_gui_qt.test_module_score_table import (
    never_expand_a_mistyped_count,
)


@pytest.mark.parametrize(
    ("language", "score"),
    [
        ("zh_CN", ("Quality", "Poor,Fair,Good")),
        ("en", ("Quality", "Poor,Fair,Good")),
    ],
)
def test_blank_template_scores_are_english_in_every_interface_language(
    qtbot,
    tmp_path,
    language,
    score,
):
    controller = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language=language,
    )
    editor = QtModuleTemplateEditor(controller)
    qtbot.addWidget(editor)

    def row(index: int) -> tuple[str, str]:
        return (
            editor.score_table.item(index, 0).text(),
            editor.score_table.item(index, 1).text(),
        )

    editor.clear()
    assert editor.score_table.rowCount() == 1
    assert row(0) == score
    qtbot.mouseClick(editor.add_score_button, Qt.LeftButton)
    assert row(1) == score


def test_blank_template_closes_previous_viewers_by_default(qtbot, tmp_path):
    controller = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language="en",
    )
    editor = QtModuleTemplateEditor(controller)
    qtbot.addWidget(editor)
    editor.retranslate_ui()  # the owning settings page does this on show

    editor.clear()

    assert editor.module_control.isChecked()
    assert "open -a" in editor.module_control.toolTip()


# The options of a rating item follow the manual's three spellings (T24, M-11):
# a range (0-4), a count (4 means 1 to 4), and options separated by commas.
def _language(tmp_path) -> LanguageController:
    return LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
    )


def _score_rows(editor) -> list[tuple[str, str]]:
    return [
        (
            editor.score_table.item(row, 0).text(),
            editor.score_table.item(row, 1).text(),
        )
        for row in range(editor.score_table.rowCount())
    ]


def _set_score_rows(editor, rows: list[tuple[str, str]]) -> list[tuple[str, str]]:
    table = editor.score_table
    table.setRowCount(len(rows))
    for row, (label, values) in enumerate(rows):
        table.setItem(row, 0, QTableWidgetItem(label))
        table.setItem(row, 1, QTableWidgetItem(values))
    return _score_rows(editor)


def _files_under(root: Path) -> dict[str, tuple[int, bytes]]:
    """Every file below ``root`` with its modification time and content."""

    return {
        path.relative_to(root).as_posix(): (
            path.stat().st_mtime_ns,
            path.read_bytes(),
        )
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_template_editor_expands_score_options_when_saved(qtbot, tmp_path) -> None:
    editor = QtModuleTemplateEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.module_name.setText("AnatQC")
    _set_score_rows(
        editor,
        [
            ("Overall", "0-4"),
            ("Motion", "4"),
            ("Coverage", "1-5"),
            ("Quality", "差,一般,好"),
        ],
    )
    saved = []
    editor.saveRequested.connect(saved.append)

    editor.save_button.click()

    assert len(saved) == 1
    scores = list(saved[0].scores.values())
    # num keeps what was typed; num_ holds the options shown as buttons.
    assert [score.num for score in scores] == ["0-4", "4", "1-5", "差,一般,好"]
    assert [score.num_ for score in scores] == [
        "0,1,2,3,4",
        "1,2,3,4",
        "1,2,3,4,5",
        "差,一般,好",
    ]
    assert [score.allowed_values for score in scores] == [
        ["0", "1", "2", "3", "4"],
        ["1", "2", "3", "4"],
        ["1", "2", "3", "4", "5"],
        ["差", "一般", "好"],
    ]
    assert editor.error_label.text() == ""


@pytest.mark.parametrize(
    "text",
    [
        "5-1",
        "0",
        "-3",
        "a,,b",
        "a,a",
        "1001",
        "0-1000",
        "1-1001",
        "10000000",
        "999999999",
        "44444444",
    ],
)
def test_template_editor_refuses_malformed_score_options_and_keeps_the_form(
    qtbot,
    tmp_path,
    text,
) -> None:
    editor = QtModuleTemplateEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.module_name.setText("AnatQC")
    editor.module_label.setText("Anatomical QC")
    rows = _set_score_rows(editor, [("Overall", "差,一般,好"), ("Motion", text)])
    saved = []
    editor.saveRequested.connect(saved.append)

    editor.save_button.click()

    assert saved == []
    message = editor.error_label.text()
    assert "第 2 行" in message
    assert f"“{text}”" in message
    assert editor.error_label.isVisibleTo(editor)
    assert (editor.module_name.text(), editor.module_label.text()) == (
        "AnatQC",
        "Anatomical QC",
    )
    assert _score_rows(editor) == rows


def test_settings_page_leaves_the_template_library_unwritten_for_bad_options(
    qtbot,
    tmp_path,
) -> None:
    templates = TemplateService(tmp_path / "install")
    page = QtCrossProjectSettingsPage(templates, _language(tmp_path))
    qtbot.addWidget(page)
    editor = page.module_editor
    editor.module_name.setText("AnatQC")
    rows = _set_score_rows(editor, [("Overall", "0-4"), ("Motion", "5-1")])
    library_before = _files_under(tmp_path / "install")

    editor.save_button.click()

    assert "第 2 行" in editor.error_label.text()
    assert "“5-1”" in editor.error_label.text()
    assert not templates.modules().records
    assert _files_under(tmp_path / "install") == library_before
    assert editor.module_name.text() == "AnatQC"
    assert _score_rows(editor) == rows

    # The same form saves once the range is the right way round, expanded.
    _set_score_rows(editor, [("Overall", "0-4"), ("Motion", "1-5")])
    editor.save_button.click()

    assert editor.error_label.text() == ""
    assert [record.module.name for record in templates.modules().records] == [
        "AnatQC"
    ]
    assert [
        score.num_
        for score in templates.modules().records[0].module.scores.values()
    ] == ["0,1,2,3,4", "1,2,3,4,5"]

_AT_THE_LIMIT = [
    ("1000", ",".join(str(number) for number in range(1, 1001))),
    ("0-999", ",".join(str(number) for number in range(0, 1000))),
    ("1-1000", ",".join(str(number) for number in range(1, 1001))),
]


@pytest.mark.parametrize(("text", "expected"), _AT_THE_LIMIT)
def test_template_editor_expands_a_range_or_count_of_exactly_the_limit(
    qtbot,
    tmp_path,
    text,
    expected,
) -> None:
    editor = QtModuleTemplateEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.module_name.setText("AnatQC")
    _set_score_rows(editor, [("Overall", text)])
    saved = []
    editor.saveRequested.connect(saved.append)

    editor.save_button.click()

    assert len(saved) == 1
    score = saved[0].scores["1"]
    assert (score.num, score.num_) == (text, expected)
    assert score.allowed_values == expected.split(",")
    assert editor.error_label.text() == ""


# T67：模板编辑器里调试窗口的「应用并保存模块」。宿主登记一个会回答成败的保存，
# 编辑器回填之后调用它，成功才关窗。
def _ends_of(dialog) -> tuple[list, list]:
    """``finished`` 的结果与 ``runner.close`` 被调用的次数（结束一次只关一次）。"""

    results = []
    closes = []
    close_runner = dialog.runner.close
    dialog.runner.close = lambda: (closes.append("close"), close_runner())
    dialog.finished.connect(results.append)
    return results, closes


def _debug_apply_and_save(qtbot, tmp_path, store, *, code="viewer --edited {image}"):
    """An editor whose debug window is about to apply ``code``; ``store`` is its host."""

    editor = QtModuleTemplateEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.set_save_handler(store)
    editor.module_name.setText("AnatQC")
    editor.command_editor.set_groups([("viewer {image}", "direct")])
    dialog = editor.command_editor.open_debug(editor.command_editor.cards[0])
    assert dialog.apply_button.text() == "应用并保存模块"
    dialog.code_edit.setPlainText(code)
    return editor, dialog


def test_template_editor_apply_and_save_saves_the_whole_form_and_ends_once(
    qtbot,
    tmp_path,
) -> None:
    stored = []

    def store(candidate):
        stored.append(candidate)
        editor.load_module(candidate)  # 宿主让编辑器显示存下的模板，行随之重建
        return True

    editor, dialog = _debug_apply_and_save(qtbot, tmp_path, store)
    editor.module_label.setText("和命令组一起保存的标签")
    results, closes = _ends_of(dialog)

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert len(stored) == 1
    assert (stored[0].name, stored[0].label) == ("AnatQC", "和命令组一起保存的标签")
    assert module_command_groups(stored[0]) == [("viewer --edited {image}", "direct")]
    assert editor.command_editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert closes == ["close"]
    assert editor.error_label.text() == ""
    assert editor.command_editor.groups() == (("viewer --edited {image}", "direct"),)


def test_template_editor_apply_and_save_keeps_the_window_while_the_form_is_invalid(
    qtbot,
    tmp_path,
) -> None:
    stored = []
    editor = QtModuleTemplateEditor(_language(tmp_path))
    qtbot.addWidget(editor)

    def store(candidate):
        stored.append(candidate)
        editor.set_error("")  # 宿主存下之后清错误行
        return True

    editor.set_save_handler(store)
    editor.module_name.setText("AnatQC")
    editor.command_editor.set_groups([("viewer {image}", "direct")])
    dialog = editor.command_editor.open_debug(editor.command_editor.cards[0])
    dialog.code_edit.setPlainText("viewer --edited {image}")
    results, _closes = _ends_of(dialog)

    # 评分分值畸形：和「保存」按钮一样不调用宿主的保存，原因显示在编辑器的错误行
    _set_score_rows(editor, [("Overall", "5-1")])
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert stored == []
    assert editor.command_editor.debug_window() is dialog and dialog.isVisible()
    assert dialog.code_edit.toPlainText() == "viewer --edited {image}"
    assert "第 1 行" in editor.error_label.text()
    assert "“5-1”" in editor.error_label.text()
    assert editor.command_editor.groups() == (("viewer --edited {image}", "direct"),)
    assert results == []

    # 修好后再点一次：保存并关窗
    _set_score_rows(editor, [("Overall", "1-5")])
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert len(stored) == 1
    assert list(stored[0].scores.values())[0].num_ == "1,2,3,4,5"
    assert editor.command_editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert editor.error_label.text() == ""


def test_template_editor_apply_and_save_keeps_the_window_when_the_host_cannot_store(
    qtbot,
    tmp_path,
) -> None:
    def refuse(_candidate):
        raise OSError("library is read-only")

    editor, dialog = _debug_apply_and_save(qtbot, tmp_path, refuse)
    results, _closes = _ends_of(dialog)

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    # 宿主的异常在调试窗口的状态行说明；窗口开着、内容还在
    assert editor.command_editor.debug_window() is dialog and dialog.isVisible()
    assert dialog.code_edit.toPlainText() == "viewer --edited {image}"
    assert dialog.status_label.text() == "保存失败：library is read-only"
    assert results == []


def test_template_editor_save_button_and_plain_apply_do_not_use_the_save_handler(
    qtbot,
    tmp_path,
) -> None:
    handled = []
    requested = []
    editor = QtModuleTemplateEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.set_save_handler(lambda candidate: handled.append(candidate) or True)
    editor.saveRequested.connect(requested.append)
    editor.module_name.setText("AnatQC")

    # 「保存」按钮照旧只发 saveRequested，不经过登记的保存
    editor.save_button.click()
    assert len(requested) == 1
    assert handled == []

    # 没有登记保存的编辑器：调试窗口仍是「应用」；直接调用 save_now 报错而不是静默成功
    bare = QtModuleTemplateEditor(_language(tmp_path))
    qtbot.addWidget(bare)
    bare.module_name.setText("AnatQC")
    bare.command_editor.set_groups([("viewer {image}", "direct")])
    plain = bare.command_editor.open_debug(bare.command_editor.cards[0])
    assert plain.apply_button.text() == "应用"
    bare.command_editor.close_debug_windows()
    with pytest.raises(RuntimeError):
        bare.save_now()
    with pytest.raises(TypeError):
        editor.set_save_handler("nope")
