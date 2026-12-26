from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from core.code_executor import default_command_mode
from core.template_service import TemplateService
from gui_qt.cross_project_settings_page import QtCrossProjectSettingsPage
from gui_qt.i18n import LanguageController
from gui_qt.module_command_editor import module_command_groups
from gui_qt.qc_preferences import auto_open_viewer_on_start, row_commands_close_previous
from models.qcmodule import QCModule, Score, Tag
from tests.test_gui_qt.test_command_debug_dialog import choose_mode


def _page(qtbot, tmp_path):
    settings = QSettings(
        str(tmp_path / "language.ini"),
        QSettings.IniFormat,
    )
    language = LanguageController(settings=settings, language="zh_CN")
    templates = TemplateService(tmp_path / "install")
    page = QtCrossProjectSettingsPage(templates, language)
    qtbot.addWidget(page)
    page.resize(980, 720)
    page.show()
    return page, templates, language


def test_cross_project_page_constant_crud_and_language(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, templates, language = _page(qtbot, tmp_path)

    assert page.tabs.count() == 8
    assert [page.tabs.tabText(index) for index in range(8)] == [
        "常量模板",
        "质控模块模板",
        "函数库",
        "名单代码",
        "新增列代码",
        "质控窗口",
        "环境变量",
        "语言",
    ]
    page.constant_name.setText("DATA_ROOT")
    page.constant_value.setText("/data/images")
    qtbot.mouseClick(page.save_constant_button, Qt.LeftButton)

    assert templates.constants() == {"DATA_ROOT": "/data/images"}
    assert page.constants_table.rowCount() == 1
    page.constant_search.setText("missing")
    assert page.constants_table.isRowHidden(0)
    page.constant_search.clear()
    assert not page.constants_table.isRowHidden(0)
    page._edit_constant_row(0, 0)
    page.constant_value.setText("/edited")
    qtbot.mouseClick(page.save_constant_button, Qt.LeftButton)
    assert templates.constants() == {"DATA_ROOT": "/edited"}

    page._reset_constant_form()
    page.constant_name.setText("DATA_ROOT")
    page.constant_value.setText("/duplicate")
    qtbot.mouseClick(page.save_constant_button, Qt.LeftButton)
    assert page.constant_error_label.isVisible()
    assert "DATA_ROOT" in page.constant_error_label.text()
    assert templates.constants() == {"DATA_ROOT": "/edited"}

    monkeypatch.setattr(
        templates,
        "set_constant",
        lambda *_args, **_kwargs: (
            _ for _ in ()
        ).throw(OSError("settings write failed")),
    )
    page.constant_name.setText("FAILING")
    page.constant_value.setText("/nope")
    qtbot.mouseClick(page.save_constant_button, Qt.LeftButton)
    assert "settings write failed" in page.constant_error_label.text()

    language.set_language("en")
    assert [page.tabs.tabText(index) for index in range(8)] == [
        "Constant templates",
        "QC module templates",
        "Function library",
        "List code",
        "Column code",
        "QC window",
        "Environment",
        "Language",
    ]
    assert page.save_constant_button.text() == "Add template"


def test_cross_project_page_language_tab_switches_and_persists(
    qtbot,
    tmp_path,
) -> None:
    page, _templates, language = _page(qtbot, tmp_path)
    page.tabs.setCurrentWidget(page.language_tab)

    assert page.language_zh_radio.isChecked()
    assert not page.language_en_radio.isChecked()
    assert page.language_group.title() == "界面语言"
    assert page.language_zh_radio.text() == "中文"
    assert page.language_en_radio.text() == "English"

    page.language_en_radio.click()
    assert language.language == "en"
    assert page.language_en_radio.isChecked()
    assert not page.language_zh_radio.isChecked()
    assert page.language_group.title() == "Interface language"
    assert page.tabs.tabText(page.tabs.indexOf(page.language_tab)) == "Language"

    restored = LanguageController(
        settings=QSettings(
            str(tmp_path / "language.ini"),
            QSettings.IniFormat,
        )
    )
    assert restored.language == "en"

    page.language_zh_radio.click()
    assert language.language == "zh_CN"
    assert page.language_zh_radio.isChecked()
    assert page.language_group.title() == "界面语言"


def test_constant_delete_action_requires_a_visible_selection(
    qtbot,
    tmp_path,
) -> None:
    page, templates, _language = _page(qtbot, tmp_path)

    assert page.constants_table.rowCount() == 0
    assert page.delete_constant_button.isEnabled() is False

    templates.set_constant("DATA_ROOT", "/data")
    page.refresh_constants()
    assert page.constants_table.rowCount() == 1
    assert page.delete_constant_button.isEnabled() is False

    page.constants_table.selectRow(0)
    assert page.delete_constant_button.isEnabled() is True

    page.constant_search.setText("not-visible")
    assert page.constants_table.isRowHidden(0) is True
    assert page.delete_constant_button.isEnabled() is False

    page.constant_search.clear()
    assert page.constants_table.isRowHidden(0) is False
    assert page.delete_constant_button.isEnabled() is True


def test_cross_project_page_module_editor_preserves_hidden_payload(
    qtbot,
    tmp_path,
) -> None:
    page, templates, _language = _page(qtbot, tmp_path)
    module = QCModule(
        name="AnatQC",
        label="Anatomical template",
        rater="rater_a",
        interper="shell",
        scores={
            "1": Score("1", "Quality", "Poor,Good", "Poor,Good"),
            "2": Score("2", "Artifact", "None,Present", "None,Present"),
        },
        tags={
            "1": Tag("1", "Motion"),
            "2": Tag("2", "Motion"),
            "3": Tag("3", "质控模块"),
        },
        code="freeview {image}",
        control=True,
        qc_filter={"groups": [{"id": "hidden-filter"}]},
        button={"help": "SOP"},
    )
    original = templates.add_module(module, display_order=10)
    page.refresh_modules(original.module_id)
    page.tabs.setCurrentWidget(page.modules_tab)

    assert page.module_list.count() == 1
    page.module_list.setCurrentRow(0)
    assert page.module_editor.module_name.text() == "AnatQC"
    assert page.module_editor.tag_editor.tags() == (
        "Motion",
        "Motion",
        "质控模块",
    )
    scores_layout = page.module_editor.scores_group.layout()
    assert scores_layout.itemAt(0).widget() is page.module_editor.score_table
    action_layout = scores_layout.itemAt(1).layout()
    assert [action_layout.itemAt(index).widget() for index in range(4)] == [
        page.module_editor.add_score_button,
        page.module_editor.remove_score_button,
        page.module_editor.move_score_up_button,
        page.module_editor.move_score_down_button,
    ]
    assert not page.module_editor.move_score_up_button.isEnabled()
    assert page.module_editor.move_score_down_button.isEnabled()
    command_card = page.module_editor.command_editor.cards[0]
    assert command_card.values()[1] == "shell"

    page.module_editor.score_table.setCurrentCell(1, 1)
    qtbot.mouseClick(page.module_editor.move_score_up_button, Qt.LeftButton)
    assert page.module_editor.score_table.currentRow() == 0
    assert page.module_editor.score_table.currentColumn() == 1
    candidate = page.module_editor.candidate()
    assert candidate.interper == "shell"
    assert list(candidate.scores) == ["1", "2"]
    assert [score.label for score in candidate.scores.values()] == [
        "Artifact",
        "Quality",
    ]
    stored_score_labels = [
        score.label
        for score in templates.module(original.module_id).module.scores.values()
    ]
    assert stored_score_labels == [
        "Quality",
        "Artifact",
    ]
    two_rows_height = page.module_editor.score_table.height()
    page.module_editor.clear()
    assert page.module_editor.score_table.rowCount() == 1
    assert page.module_editor.score_table.height() < two_rows_height
    assert page.module_editor.command_editor.cards[0].values()[1] == default_command_mode()
    page.module_editor.load_module(module)
    page.module_editor.module_label.setText("Edited label")
    card = page.module_editor.command_editor.cards[0]
    card.set_values(card.values()[0], "direct")
    assert page.module_editor.candidate().interper == "direct"
    assert page.module_editor.candidate().code == "freeview {image}"
    card.set_values(card.values()[0], "shell")
    page.module_editor.tag_editor.set_tags(("One", "One", "Two"))
    qtbot.mouseClick(page.module_editor.save_button, Qt.LeftButton)

    saved = templates.module(original.module_id)
    assert saved.module.label == "Edited label"
    assert tuple(tag.label for tag in saved.module.tags.values()) == (
        "One",
        "One",
        "Two",
    )
    assert saved.module.qc_filter == {"groups": [{"id": "hidden-filter"}]}
    assert saved.module.button == {"help": "SOP"}
    assert saved.module.code == "freeview {image}"
    assert saved.module.control is True
    assert saved.module.interper == "shell"
    assert page.module_error_label.text() == ""

    broken = templates.module_repository.root / "broken.json"
    broken.write_text("{not-json", encoding="utf-8")
    page.refresh_modules(original.module_id)
    assert page.module_list.count() == 1
    assert "broken.json" in page.module_error_label.text()
    broken.unlink()

    page.delete_module_template(original.module_id)
    assert templates.modules().records == ()
    assert page.module_list.count() == 0
    assert page.module_empty_label.isVisible()


def test_saving_an_invalid_module_candidate_says_so_in_both_languages(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, templates, language = _page(qtbot, tmp_path)
    dialogs = _DialogRecorder(monkeypatch, QMessageBox.Yes)

    # 中文界面：提示是中文；不弹确认框，模板库不变
    assert page._save_module_template(object()) is False
    assert page.module_error_label.text() == "模块候选无效"
    assert dialogs.prompts == []
    assert templates.modules().records == ()

    # 英文界面：新设的文字在下一次显示时翻成英文
    language.set_language("en")
    assert page._save_module_template(object()) is False
    language.localize_widget_tree(page)
    assert page.module_error_label.text() == "Invalid QC module candidate"
    assert dialogs.prompts == []
    assert templates.modules().records == ()


def test_cross_project_score_move_actions_retranslate_and_refresh_state(
    qtbot,
    tmp_path,
) -> None:
    page, _templates, language = _page(qtbot, tmp_path)
    editor = page.module_editor

    assert editor.move_score_up_button.text() == "上移评分项"
    assert editor.move_score_down_button.text() == "下移评分项"
    assert editor.move_score_up_button.accessibleName() == "上移评分项"
    assert editor.move_score_up_button.toolTip() == "上移评分项"
    assert not editor.move_score_up_button.isEnabled()
    assert not editor.move_score_down_button.isEnabled()

    qtbot.mouseClick(editor.add_score_button, Qt.LeftButton)
    assert editor.move_score_up_button.isEnabled()
    assert not editor.move_score_down_button.isEnabled()
    qtbot.mouseClick(editor.remove_score_button, Qt.LeftButton)
    assert not editor.move_score_up_button.isEnabled()
    assert not editor.move_score_down_button.isEnabled()
    qtbot.mouseClick(editor.add_score_button, Qt.LeftButton)
    editor.discard()
    assert not editor.move_score_up_button.isEnabled()
    assert not editor.move_score_down_button.isEnabled()

    language.set_language("en")
    assert editor.move_score_up_button.text() == "Move score up"
    assert editor.move_score_down_button.text() == "Move score down"
    assert editor.move_score_down_button.accessibleName() == "Move score down"
    assert editor.move_score_down_button.toolTip() == "Move score down"


def test_qc_window_tab_switches_auto_open_viewer_on_start(qtbot, tmp_path) -> None:
    """Opening the current item's viewer on QC start is a setting, on by default."""

    settings = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    language = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language="zh_CN",
    )
    page = QtCrossProjectSettingsPage(
        TemplateService(tmp_path / "install"),
        language,
        settings=settings,
    )
    qtbot.addWidget(page)
    page.show()
    page.tabs.setCurrentWidget(page.qc_window_tab)

    assert page.qc_start_group.title() == "启动质控"
    assert page.auto_open_viewer_box.text() == "启动质控时自动打开当前条目的查看器"
    assert "双击" in page.auto_open_viewer_hint.text()
    assert page.auto_open_viewer_box.isChecked()
    assert auto_open_viewer_on_start(settings) is True

    page.auto_open_viewer_box.click()
    assert auto_open_viewer_on_start(settings) is False
    reread = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    assert auto_open_viewer_on_start(reread) is False

    language.set_language("en")
    assert page.auto_open_viewer_box.text() == "Open the current item's viewer when QC starts"
    assert not page.auto_open_viewer_box.isChecked()


def test_qc_window_tab_switches_right_click_close_previous(qtbot, tmp_path) -> None:
    """Right-click opens keep earlier images by default; closing is opt-in."""

    settings = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    language = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language="zh_CN",
    )
    page = QtCrossProjectSettingsPage(
        TemplateService(tmp_path / "install"),
        language,
        settings=settings,
    )
    qtbot.addWidget(page)
    page.show()
    page.tabs.setCurrentWidget(page.qc_window_tab)

    assert page.row_commands_group.title() == "名单右键打开图像"
    assert "仅执行命令" in page.row_commands_close_box.text()
    assert "方便几条对比" in page.row_commands_close_hint.text()
    assert not page.row_commands_close_box.isChecked()
    assert row_commands_close_previous(settings) is False

    page.row_commands_close_box.click()
    assert row_commands_close_previous(settings) is True
    reread = QSettings(str(tmp_path / "prefs.ini"), QSettings.IniFormat)
    assert row_commands_close_previous(reread) is True

    language.set_language("en")
    assert page.row_commands_group.title() == "Opening images from the lists (right-click)"
    assert "Run command only" in page.row_commands_close_box.text()


def _template(name: str, label: str) -> QCModule:
    return QCModule(
        name=name,
        label=label,
        rater="rater_a",
        interper="shell",
        scores={
            "1": Score("1", "Quality", "Poor,Good", "Poor,Good"),
            "2": Score("2", "Artifact", "None,Present", "None,Present"),
        },
        tags={"1": Tag("1", "Motion")},
        code="freeview {image}",
        control=True,
    )


def _template_form_values(editor) -> dict:
    """The template editor as the person sees it: every editing control."""

    def cell(row: int, column: int) -> str:
        item = editor.score_table.item(row, column)
        return item.text() if item is not None else ""

    return {
        "name": editor.module_name.text(),
        "label": editor.module_label.text(),
        "rater": editor.module_rater.text(),
        "scores": [
            [cell(row, column) for column in range(editor.score_table.columnCount())]
            for row in range(editor.score_table.rowCount())
        ],
        "tags": editor.tag_editor.tags(),
        "commands": editor.command_editor.groups(),
        "control": editor.module_control.isChecked(),
    }


def _edit_template_form(editor) -> dict:
    """Change every editing control of the loaded template; return what they show."""

    editor.module_label.setText("未保存的模板标签")
    editor.module_rater.setText("rater_b")
    editor.score_table.item(0, 0).setText("未保存的评分项")
    editor.tag_editor.set_tags(("未保存的标签",))
    editor.command_editor.cards[0].set_values("echo unsaved", "direct")
    editor.module_control.setChecked(not editor.module_control.isChecked())
    return _template_form_values(editor)


def test_selecting_another_template_asks_before_unsaved_edits_are_dropped(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    page, templates, _language = _page(qtbot, tmp_path)
    first = templates.add_module(_template("AnatQC", "解剖模板"), display_order=10)
    templates.add_module(_template("FuncQC", "功能模板"), display_order=20)
    page.refresh_modules(first.module_id)
    page.tabs.setCurrentWidget(page.modules_tab)
    editor = page.module_editor
    edited = _edit_template_form(editor)
    # "继续编辑": the edited template stays selected and nothing is lost.
    page.module_list.setCurrentRow(1)
    assert unsaved_question.asked == ["AnatQC — 解剖模板 的修改还没有保存。要保存吗？"]
    qtbot.waitUntil(lambda: page.module_list.currentRow() == 0)
    assert page.module_list.selectedItems() == [page.module_list.item(0)]
    assert page._editing_module_id == first.module_id
    assert _template_form_values(editor) == edited
    assert page.has_unsaved_module_template_edits()

    # A real click on another row is refused the same way.
    target = page.module_list.visualItemRect(page.module_list.item(1))
    qtbot.mouseClick(page.module_list.viewport(), Qt.LeftButton, pos=target.center())
    assert len(unsaved_question.asked) == 2
    qtbot.waitUntil(lambda: page.module_list.currentRow() == 0)
    assert page.module_list.selectedItems() == [page.module_list.item(0)]
    assert _template_form_values(editor) == edited

    # "不保存": the switch goes through and the editor shows the other template.
    unsaved_question.answer = "discard"
    page.module_list.setCurrentRow(1)
    assert page.module_list.currentRow() == 1
    assert editor.module_name.text() == "FuncQC"
    assert not page.has_unsaved_module_template_edits()


def test_saving_from_the_question_stores_the_template_and_shows_the_chosen_one(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    page, templates, _language = _page(qtbot, tmp_path)
    first = templates.add_module(_template("AnatQC", "解剖模板"), display_order=10)
    templates.add_module(_template("FuncQC", "功能模板"), display_order=20)
    page.refresh_modules(first.module_id)
    editor = page.module_editor
    unsaved_question.answer = "save"

    # It cannot be saved: the edited template stays, with the reason shown.
    _edit_template_form(editor)
    editor.module_name.setText("")
    page.module_list.setCurrentRow(1)
    qtbot.waitUntil(lambda: page.module_list.currentRow() == 0)
    assert editor.error_label.text()
    assert page.has_unsaved_module_template_edits()
    assert templates.module(first.module_id).module.label == "解剖模板"

    editor.module_name.setText("AnatQC")
    page.module_list.setCurrentRow(1)
    qtbot.waitUntil(lambda: editor.module_name.text() == "FuncQC")
    assert page.module_list.currentRow() == 1
    assert templates.module(first.module_id).module.label == "未保存的模板标签"
    assert not page.has_unsaved_module_template_edits()


def test_saving_or_discarding_a_template_clears_the_gate_and_a_clean_editor_switches_freely(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    page, templates, _language = _page(qtbot, tmp_path)
    first = templates.add_module(_template("AnatQC", "解剖模板"), display_order=10)
    templates.add_module(_template("FuncQC", "功能模板"), display_order=20)
    page.refresh_modules(first.module_id)
    editor = page.module_editor

    # Clean editor: rows switch and a refresh reloads the stored template, as before.
    page.module_list.setCurrentRow(1)
    assert editor.module_name.text() == "FuncQC"
    page.module_list.setCurrentRow(0)
    page.refresh_modules(first.module_id)
    page.refresh()
    assert editor.module_label.text() == "解剖模板"
    assert not page.has_unsaved_module_template_edits()

    # Saving the edits stores them and clears the gate.
    _edit_template_form(editor)
    editor.save_button.click()
    assert page.module_error_label.text() == ""
    assert templates.module(first.module_id).module.label == "未保存的模板标签"
    assert not page.has_unsaved_module_template_edits()

    # The editor's own Discard reloads the stored template and clears the gate.
    editor.module_label.setText("又要放弃的标签")
    assert page.has_unsaved_module_template_edits()
    editor.discard_button.click()
    assert editor.module_label.text() == "未保存的模板标签"
    assert not page.has_unsaved_module_template_edits()

    page.module_list.setCurrentRow(1)
    assert editor.module_name.text() == "FuncQC"
    assert unsaved_question.asked == []


def test_a_blank_new_template_is_clean_until_edited(qtbot, tmp_path) -> None:
    page, templates, _language = _page(qtbot, tmp_path)
    editor = page.module_editor

    assert templates.modules().records == ()
    assert page._editing_module_id is None
    assert not page.has_unsaved_module_template_edits()

    editor.module_name.setText("DraftQC")
    assert page.has_unsaved_module_template_edits()

    editor.discard_button.click()
    assert editor.module_name.text() == ""
    assert not page.has_unsaved_module_template_edits()


class _DialogRecorder:
    """Answer every QMessageBox.question / warning with ``answer``; log the prompts.

    Installed before the first assertion, so that a failing assertion never
    leaves a real modal box blocking the whole test run.
    """

    def __init__(self, monkeypatch, answer) -> None:
        self.answer = answer
        self.prompts: list[tuple] = []
        monkeypatch.setattr(QMessageBox, "question", self)
        monkeypatch.setattr(QMessageBox, "warning", self)

    def __call__(self, *args, **kwargs):
        self.prompts.append(args)
        return self.answer


def _import_file(tmp_path) -> Path:
    """A template file exported from another library, as a person would get it."""

    donor = TemplateService(tmp_path / "donor")
    record = donor.add_module(_template("ImportedQC", "导入的模板"), display_order=10)
    return donor.export_module(record.module_id, tmp_path / "incoming.json")


def _library_ids(templates: TemplateService) -> list[str]:
    return [record.module_id for record in templates.modules().records]


def _edited_page(qtbot, tmp_path, language: str = "zh_CN"):
    """A page whose template editor shows a stored template with unsaved edits."""

    page, templates, controller = _page(qtbot, tmp_path)
    controller.set_language(language)
    first = templates.add_module(_template("AnatQC", "解剖模板"), display_order=10)
    page.refresh_modules(first.module_id)
    page.tabs.setCurrentWidget(page.modules_tab)
    return page, templates, first, _edit_template_form(page.module_editor)


def test_creating_a_template_asks_before_unsaved_edits_are_dropped(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    page, templates, first, edited = _edited_page(qtbot, tmp_path)
    editor = page.module_editor

    # "继续编辑": the edited template stays in the editor, nothing is asked twice.
    page.new_module_button.click()
    assert unsaved_question.asked == ["AnatQC — 解剖模板 的修改还没有保存。要保存吗？"]
    assert page._editing_module_id == first.module_id
    assert page.module_list.selectedItems() == [page.module_list.item(0)]
    assert _template_form_values(editor) == edited
    assert page.has_unsaved_module_template_edits()

    # "不保存": a blank new template replaces the edited one; the library is untouched.
    unsaved_question.answer = "discard"
    page.new_module_button.click()
    assert len(unsaved_question.asked) == 2
    assert page._editing_module_id is None
    assert page.module_list.selectedItems() == []
    assert editor.module_name.text() == ""
    assert editor.module_label.text() == ""
    assert not page.has_unsaved_module_template_edits()
    assert _library_ids(templates) == [first.module_id]
    assert templates.module(first.module_id).module.label == "解剖模板"


def test_importing_a_template_asks_before_the_library_is_written(
    qtbot,
    tmp_path,
    monkeypatch,
    unsaved_question,
) -> None:
    page, templates, first, edited = _edited_page(qtbot, tmp_path)
    editor = page.module_editor
    before = templates.modules()
    incoming = _import_file(tmp_path)
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: (str(incoming), ""),
    )

    # "继续编辑": nothing is written to the template library, the editor keeps the edits.
    page.import_module_button.click()
    assert unsaved_question.asked == ["AnatQC — 解剖模板 的修改还没有保存。要保存吗？"]
    assert templates.modules() == before
    assert page._editing_module_id == first.module_id
    assert _template_form_values(editor) == edited
    assert page.has_unsaved_module_template_edits()

    # "不保存": the file is imported and its template is shown.
    unsaved_question.answer = "discard"
    page.import_module_button.click()
    assert len(unsaved_question.asked) == 2
    assert page.module_error_label.text() == ""
    assert editor.module_name.text() == "ImportedQC"
    assert editor.module_label.text() == "导入的模板"
    assert page._editing_module_id in _library_ids(templates)
    assert first.module_id in _library_ids(templates)
    assert len(_library_ids(templates)) == 2
    assert not page.has_unsaved_module_template_edits()


@pytest.mark.parametrize(
    ("language", "mention"),
    [("zh_CN", "未保存"), ("en", "unsaved")],
)
def test_deleting_the_edited_template_says_its_unsaved_changes_go_too(
    qtbot,
    tmp_path,
    monkeypatch,
    language: str,
    mention: str,
) -> None:
    page, templates, only, edited = _edited_page(qtbot, tmp_path, language)
    editor = page.module_editor
    dialogs = _DialogRecorder(monkeypatch, QMessageBox.No)

    # "否": the template and its unsaved changes both stay.
    page.delete_module_button.click()
    assert len(dialogs.prompts) == 1
    assert mention in dialogs.prompts[0][2].lower()
    assert _library_ids(templates) == [only.module_id]
    assert page._editing_module_id == only.module_id
    assert _template_form_values(editor) == edited
    assert page.has_unsaved_module_template_edits()

    # "是": one box only. The template goes, and with it the unsaved changes.
    dialogs.answer = QMessageBox.Yes
    page.delete_module_button.click()
    assert len(dialogs.prompts) == 2
    assert _library_ids(templates) == []
    assert page._editing_module_id is None
    assert editor.module_name.text() == ""
    assert not page.has_unsaved_module_template_edits()


def test_a_clean_template_editor_creates_imports_and_deletes_without_asking(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, templates, _language = _page(qtbot, tmp_path)
    first = templates.add_module(_template("AnatQC", "解剖模板"), display_order=10)
    page.refresh_modules(first.module_id)
    page.tabs.setCurrentWidget(page.modules_tab)
    editor = page.module_editor
    incoming = _import_file(tmp_path)
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: (str(incoming), ""),
    )
    dialogs = _DialogRecorder(monkeypatch, QMessageBox.No)

    # Clean editor: "新建" and "导入" go through without any box.
    page.new_module_button.click()
    assert dialogs.prompts == []
    assert page._editing_module_id is None
    assert editor.module_name.text() == ""
    page.import_module_button.click()
    assert dialogs.prompts == []
    assert editor.module_name.text() == "ImportedQC"
    imported = page._editing_module_id

    # "删除" asks the usual question, which says nothing about unsaved changes.
    page.delete_module_button.click()
    assert len(dialogs.prompts) == 1
    assert dialogs.prompts[0][2] == _language.tr("cross.delete_module_confirm")
    assert "未保存" not in dialogs.prompts[0][2]
    assert _library_ids(templates) == [first.module_id, imported]

    dialogs.answer = QMessageBox.Yes
    page.delete_module_button.click()
    assert len(dialogs.prompts) == 2
    assert _library_ids(templates) == [first.module_id]
    assert editor.module_name.text() == "AnatQC"
    assert not page.has_unsaved_module_template_edits()


# T67：模板页调试窗口的「应用并保存模块」＝回填之后保存整张模板表单，成功才关窗。
def _ends_of(dialog) -> tuple[list, list]:
    """``finished`` 的结果与 ``runner.close`` 被调用的次数（结束一次只关一次）。"""

    results = []
    closes = []
    close_runner = dialog.runner.close
    dialog.runner.close = lambda: (closes.append("close"), close_runner())
    dialog.finished.connect(results.append)
    return results, closes


def _debug_apply_and_save(qtbot, tmp_path, *, code="echo from-debug"):
    """A page showing a stored template; its debug window is about to apply ``code``."""

    page, templates, _language = _page(qtbot, tmp_path)
    first = templates.add_module(_template("AnatQC", "解剖模板"), display_order=10)
    page.refresh_modules(first.module_id)
    editor = page.module_editor
    dialog = editor.command_editor.open_debug(editor.command_editor.cards[0])
    assert dialog.apply_button.text() == "应用并保存模块"
    dialog.code_edit.setPlainText(code)
    return page, templates, first, dialog


def test_debug_apply_and_save_stores_the_whole_template_and_ends_once(
    qtbot,
    tmp_path,
) -> None:
    page, templates, first, dialog = _debug_apply_and_save(qtbot, tmp_path)
    editor = page.module_editor
    # 表单里另有一处没保存的修改：和命令组一起存
    editor.module_label.setText("和命令组一起保存的标签")
    assert page.has_unsaved_module_template_edits()
    results, closes = _ends_of(dialog)

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    stored = templates.module(first.module_id).module
    assert stored.label == "和命令组一起保存的标签"
    assert module_command_groups(stored) == [("echo from-debug", "shell")]
    assert editor.command_editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert closes == ["close"]
    assert page.module_error_label.text() == ""
    assert editor.error_label.text() == ""
    assert editor.command_editor.groups() == (("echo from-debug", "shell"),)
    assert not page.has_unsaved_module_template_edits()


def test_debug_apply_and_save_creates_a_new_template(qtbot, tmp_path) -> None:
    page, templates, _language = _page(qtbot, tmp_path)
    editor = page.module_editor
    editor.module_name.setText("AnatQC")
    dialog = editor.command_editor.open_new_group_debug()
    dialog.code_edit.setPlainText("viewer {image}")
    results, closes = _ends_of(dialog)

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert [record.module.name for record in templates.modules().records] == ["AnatQC"]
    assert module_command_groups(templates.modules().records[0].module) == [
        ("viewer {image}", default_command_mode())
    ]
    assert editor.command_editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert closes == ["close"]
    assert page.module_error_label.text() == ""
    assert not page.has_unsaved_module_template_edits()


def test_debug_apply_and_save_keeps_the_window_while_the_template_form_is_invalid(
    qtbot,
    tmp_path,
) -> None:
    page, templates, first, dialog = _debug_apply_and_save(qtbot, tmp_path)
    editor = page.module_editor
    stored_before = templates.module(first.module_id).module.to_legacy_dict()
    results, _closes = _ends_of(dialog)
    # 评分分值畸形：和「保存」按钮一样不写模板库
    editor.score_table.item(0, 1).setText("5-1")

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert templates.module(first.module_id).module.to_legacy_dict() == stored_before
    assert editor.command_editor.debug_window() is dialog and dialog.isVisible()
    assert dialog.code_edit.toPlainText() == "echo from-debug"
    assert "第 1 行" in editor.error_label.text()
    assert "“5-1”" in editor.error_label.text()
    assert editor.command_editor.groups() == (("echo from-debug", "shell"),)
    assert page.has_unsaved_module_template_edits()
    assert results == []

    # 修好评分后再点一次：保存并关窗
    editor.score_table.item(0, 1).setText("1-5")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    stored = templates.module(first.module_id).module
    assert module_command_groups(stored) == [("echo from-debug", "shell")]
    assert [score.num_ for score in stored.scores.values()] == ["1,2,3,4,5", "None,Present"]
    assert editor.command_editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert editor.error_label.text() == ""
    assert not page.has_unsaved_module_template_edits()


def test_debug_apply_and_save_keeps_the_window_when_the_library_refuses(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, templates, first, dialog = _debug_apply_and_save(qtbot, tmp_path)
    stored_before = templates.module(first.module_id).module.to_legacy_dict()

    def refuse(*_args, **_kwargs):
        raise OSError("library is read-only")

    monkeypatch.setattr(templates, "save_module", refuse)
    results, _closes = _ends_of(dialog)

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert templates.module(first.module_id).module.to_legacy_dict() == stored_before
    assert (
        page.module_editor.command_editor.debug_window() is dialog
        and dialog.isVisible()
    )
    assert "library is read-only" in page.module_error_label.text()
    assert "library is read-only" in page.module_editor.error_label.text()
    assert results == []


def test_debug_apply_and_save_stores_nothing_while_the_shell_syntax_warning_is_cancelled(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, templates, first, dialog = _debug_apply_and_save(
        qtbot, tmp_path, code="viewer {image} | report"
    )
    stored_before = templates.module(first.module_id).module.to_legacy_dict()
    choose_mode(dialog, "direct")
    dialogs = _DialogRecorder(monkeypatch, QMessageBox.No)
    results, _closes = _ends_of(dialog)

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert len(dialogs.prompts) == 1
    assert "Shell 语法警告" in dialogs.prompts[0][1]
    assert templates.module(first.module_id).module.to_legacy_dict() == stored_before
    assert (
        page.module_editor.command_editor.debug_window() is dialog
        and dialog.isVisible()
    )
    assert dialog.code_edit.toPlainText() == "viewer {image} | report"
    assert results == []

    # 回答“仍要保存”：保存并关窗
    dialogs.answer = QMessageBox.Yes
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert module_command_groups(templates.module(first.module_id).module) == [
        ("viewer {image} | report", "direct")
    ]
    assert page.module_editor.command_editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
