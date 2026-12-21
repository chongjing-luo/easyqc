"""QC list import › 代码生成: editor, runs, stop, templates in both scopes."""

from __future__ import annotations

import os

import pandas as pd
import pytest
from PySide6.QtWidgets import QMessageBox

from core.configuration_service import ConfigurationService
from core.list_generator import ListGeneratorScript
from core.project_service import ProjectService
from core.table_service import TableService
from core.template_service import TemplateService
from gui_qt.i18n import get_or_create_language_controller
from gui_qt.list_generator_panel import (
    SCOPE_INSTALLATION,
    SCOPE_PROJECT,
    ListGeneratorTemplates,
    ListGeneratorTemplatesPanel,
)

POSIX = pytest.mark.skipif(os.name == "nt", reason="POSIX Shell syntax")


@pytest.fixture(autouse=True)
def _chinese():
    language = get_or_create_language_controller()
    previous = language.language
    language.set_language("zh_CN")
    yield
    language.set_language(previous)


def _page(qtbot, tmp_path, *, with_templates: bool = True):
    from gui_qt.qc_list_import_page import QtQcListImportPage

    configuration = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
    )
    configuration.create_project("SAMPLE", tmp_path)
    current = pd.DataFrame({"easyqcid": ["SUB001"], "site": ["A"]})
    configuration.replace_subjects(current)
    templates = TemplateService(tmp_path / "install") if with_templates else None
    page = QtQcListImportPage(configuration, templates=templates)
    qtbot.addWidget(page)
    page.refresh_current(current)
    page.resize(900, 700)
    page.show()
    return page, configuration, templates


def _wait(page, qtbot):
    qtbot.waitUntil(lambda: not page.task_controller.busy, timeout=5000)


def _code_mode(page):
    page.code_mode_button.click()
    assert page.source_stack.currentWidget() is page.code_editor
    return page.code_editor


def test_code_is_the_fourth_source_and_keeps_code_per_language(qtbot, tmp_path) -> None:
    page, _configuration, _templates = _page(qtbot, tmp_path)
    buttons = page.source_mode_track.findChildren(type(page.code_mode_button))
    assert buttons[-1] is page.code_mode_button
    assert page.code_mode_button.text() == "代码生成"
    editor = _code_mode(page)
    assert editor.language == "python"
    assert "const[" in editor.hint_label.text()
    editor.set_code("df = 1")
    editor.shell_button.click()
    assert editor.language == "shell"
    assert editor.code() == ""
    assert "{名字}" in editor.hint_label.text()
    editor.set_code("echo a")
    editor.python_button.click()
    assert editor.code() == "df = 1"
    editor.shell_button.click()
    assert editor.code() == "echo a"


def test_python_code_makes_a_draft_with_constants(qtbot, tmp_path) -> None:
    page, configuration, _templates = _page(qtbot, tmp_path)
    configuration.add_constant("PREFIX", "sub-")
    editor = _code_mode(page)
    editor.set_code(
        "df = pd.DataFrame({'easyqcid': [const['PREFIX'] + str(i) for i in (1, 2)]})\n"
        "print('made', len(df))"
    )
    assert page.read_preview()
    _wait(page, qtbot)
    assert page.draft["easyqcid"].tolist() == ["sub-1", "sub-2"]
    assert page.draft_source == ("Python 代码", editor.code().strip())
    assert "2 行、1 列" in editor.status_label.text()
    assert "made 2" in editor.output_edit.toPlainText()
    assert not editor.stop_button.isVisible()
    assert page.error_text == ""


@POSIX
def test_shell_lines_use_the_single_column_name(qtbot, tmp_path) -> None:
    page, configuration, _templates = _page(qtbot, tmp_path)
    configuration.add_constant("FIRST", "S1")
    editor = _code_mode(page)
    editor.shell_button.click()
    editor.set_code("echo {FIRST}; echo $FIRST-b")
    page.single_column_name.setText("subject")
    page.read_preview()
    _wait(page, qtbot)
    assert page.draft.to_dict("list") == {"subject": ["S1", "S1-b"]}
    assert "每行一个值" in editor.status_label.text()


def test_failed_code_keeps_the_draft_and_shows_the_error(qtbot, tmp_path) -> None:
    page, _configuration, _templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    editor.set_code("df = pd.DataFrame({'easyqcid': ['A']})")
    page.read_preview()
    _wait(page, qtbot)
    editor.set_code("print('before')\n1 / 0")
    page.read_preview()
    _wait(page, qtbot)
    assert page.draft["easyqcid"].tolist() == ["A"]
    assert "ZeroDivisionError" in page.error_text
    assert "出错" in editor.status_label.text()
    assert "before" in editor.output_edit.toPlainText()
    assert "导入草稿未改变" in page.status_label.text()


def test_stop_ends_a_running_python_loop(qtbot, tmp_path) -> None:
    page, _configuration, _templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    editor.set_code("import time\nwhile True:\n    time.sleep(0.01)\n")
    page.read_preview()
    qtbot.waitUntil(lambda: editor.stop_button.isVisible(), timeout=2000)
    assert editor.code_edit.isReadOnly()
    assert not editor.python_button.isEnabled()
    editor.stop_button.click()
    _wait(page, qtbot)
    assert page.draft.empty
    assert "已停止" in editor.status_label.text()
    assert "已停止运行代码" in page.status_label.text()
    assert page.error_text == ""
    assert not editor.code_edit.isReadOnly()
    assert editor.python_button.isEnabled()


def test_insert_constant_uses_the_language_syntax(qtbot, tmp_path) -> None:
    page, configuration, _templates = _page(qtbot, tmp_path)
    configuration.add_constant("DATA_ROOT", "/data")
    editor = _code_mode(page)
    editor._fill_constants_menu()
    actions = [action for action in editor.constants_menu.actions() if action.isEnabled()]
    assert [action.text() for action in actions] == ["DATA_ROOT = /data"]
    actions[0].trigger()
    assert editor.code() == "const['DATA_ROOT']"
    editor.shell_button.click()
    editor.insert_constant("DATA_ROOT")
    assert editor.code() == "{DATA_ROOT}"


_NO_CONSTANTS = "（本项目还没有常量，可在「常量设置」里添加）"


def _menu_items(editor) -> list[tuple[str, bool]]:
    editor._fill_constants_menu()
    return [(action.text(), action.isEnabled()) for action in editor.constants_menu.actions()]


def test_constants_menu_says_when_the_constants_cannot_be_read(
    qtbot, tmp_path, monkeypatch,
) -> None:
    page, _configuration, _templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    logged: list[str] = []
    monkeypatch.setattr(
        "gui_qt.list_generator_panel.log_error",
        lambda message, *args, **kwargs: logged.append(message),
        raising=False,
    )

    def unreadable() -> dict:
        raise OSError("settings unreadable")

    monkeypatch.setattr(editor, "_constants", unreadable)

    # 不再说“没有常量”：一条列出失败原因的禁用项，外加一条错误日志
    assert _menu_items(editor) == [("读取常量失败: settings unreadable", False)]
    assert len(logged) == 1 and "settings unreadable" in logged[0]

    # 英文界面同一条也是英文
    get_or_create_language_controller().set_language("en")
    assert _menu_items(editor) == [
        ("Could not read the constants: settings unreadable", False),
    ]


def test_constants_menu_still_says_so_when_the_project_has_no_constants(
    qtbot, tmp_path, monkeypatch,
) -> None:
    page, _configuration, _templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    logged: list[str] = []
    monkeypatch.setattr(
        "gui_qt.list_generator_panel.log_error",
        lambda message, *args, **kwargs: logged.append(message),
        raising=False,
    )

    # 项目还没有常量：读回 {}，提示照旧，不算错误
    assert _menu_items(editor) == [(_NO_CONSTANTS, False)]

    # 读回 None 也一样
    monkeypatch.setattr(editor, "_constants", lambda: None)
    assert _menu_items(editor) == [(_NO_CONSTANTS, False)]
    assert logged == []


def test_save_load_and_delete_templates_in_both_scopes(qtbot, tmp_path, monkeypatch) -> None:
    page, configuration, templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    editor.shell_button.click()
    editor.set_code("ls {ROOT}")
    dialog = editor.open_save_dialog()
    assert dialog is not None
    assert dialog.selected_scope() == SCOPE_PROJECT
    dialog.name_edit.setText("folders")
    assert dialog.save()
    assert [s.name for s in configuration.list_generator_templates()] == ["folders"]
    assert "已保存模板「folders」（本项目）" == editor.status_label.text()

    editor.python_button.click()
    editor.set_code("df = pd.DataFrame({'easyqcid': ['x']})")
    dialog = editor.open_save_dialog()
    dialog.scope_buttons[SCOPE_INSTALLATION].setChecked(True)
    dialog.name_edit.setText("one id")
    dialog.description_edit.setText("demo")
    assert dialog.save()
    assert [s.to_dict() for s in templates.list_generators()] == [
        {"name": "one id", "language": "python",
         "code": "df = pd.DataFrame({'easyqcid': ['x']})", "description": "demo"}
    ]

    # Saving the same name again asks first; "No" keeps the stored code.
    editor.set_code("df = 2")
    dialog = editor.open_save_dialog()
    assert dialog.name_edit.text() == "one id"
    dialog.scope_buttons[SCOPE_INSTALLATION].setChecked(True)
    monkeypatch.setattr(dialog, "_confirm_overwrite", lambda _scope, _name: False)
    assert not dialog.save()
    assert templates.list_generators()[0].code.startswith("df = pd")
    monkeypatch.setattr(dialog, "_confirm_overwrite", lambda _scope, _name: True)
    assert dialog.save()
    assert templates.list_generators()[0].code == "df = 2"

    # The menu lists both scopes; loading switches language and asks before replacing.
    editor._fill_templates_menu()
    texts = [action.text() for action in editor.templates_menu.actions()]
    assert "本项目" in texts and "所有项目" in texts
    assert "folders  ·  Shell" in texts and "one id  ·  Python" in texts
    monkeypatch.setattr(editor, "_confirm_replace", lambda _name: False)
    folder = configuration.list_generator_templates()[0]
    # Same code as the Shell buffer kept from before: nothing to ask.
    assert editor.load_template(folder)
    assert editor.language == "shell"
    assert editor.code() == "ls {ROOT}"
    editor.set_code("echo other")
    assert not editor.load_template(folder)
    assert editor.code() == "echo other"
    monkeypatch.setattr(editor, "_confirm_replace", lambda _name: True)
    assert editor.load_template(folder)
    assert editor.code() == "ls {ROOT}"
    assert editor.source_description()[0] == "Shell 代码（模板「folders」）"

    manager = editor.open_templates_dialog()
    panel = manager.panel
    assert panel.scope == SCOPE_PROJECT
    assert panel.selected_name() == "folders"
    assert panel.code_view.toPlainText() == "ls {ROOT}"
    monkeypatch.setattr(panel, "_confirm_delete", lambda _name: True)
    assert panel.delete_selected()
    assert configuration.list_generator_templates() == ()
    panel.set_scope(SCOPE_INSTALLATION)
    assert panel.selected_name() == "one id"
    assert panel.load_selected()
    assert editor.language == "python"
    assert editor.code() == "df = 2"


def test_without_installation_templates_only_the_project_scope_is_offered(qtbot, tmp_path) -> None:
    page, _configuration, _templates = _page(qtbot, tmp_path, with_templates=False)
    editor = _code_mode(page)
    editor.set_code("df = 1")
    dialog = editor.open_save_dialog()
    assert not dialog.scope_buttons[SCOPE_INSTALLATION].isEnabled()
    assert dialog.selected_scope() == SCOPE_PROJECT
    dialog.reject()


def test_installation_panel_lists_and_deletes(qtbot, tmp_path, monkeypatch) -> None:
    templates = TemplateService(tmp_path)
    templates.save_list_generator(ListGeneratorScript("shell", "ls").named("b"))
    templates.save_list_generator(ListGeneratorScript("python", "df = 1").named("a", "note"))
    panel = ListGeneratorTemplatesPanel(
        ListGeneratorTemplates(None, templates),
        scopes=(SCOPE_INSTALLATION,),
        loadable=False,
    )
    qtbot.addWidget(panel)
    panel.show()
    assert not panel.scope_track.isVisible()
    assert not panel.load_button.isVisible()
    assert panel.template_list.count() == 2
    panel.template_list.setCurrentRow(1)
    assert panel.selected_name() == "a"
    assert panel.description_label.text() == "note"
    assert "所有项目都能使用" in panel.message_label.text()
    monkeypatch.setattr(panel, "_confirm_delete", lambda _name: False)
    assert not panel.delete_selected()
    monkeypatch.setattr(panel, "_confirm_delete", lambda _name: True)
    assert panel.delete_selected()
    assert [script.name for script in templates.list_generators()] == ["b"]


def test_editor_texts_follow_the_language(qtbot, tmp_path) -> None:
    page, _configuration, _templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    language = get_or_create_language_controller()
    language.set_language("en")
    assert editor.templates_button.text() == "Templates"
    assert editor.constants_button.text() == "Insert constant"
    assert "const[\"NAME\"]" in editor.hint_label.text()
    language.set_language("zh_CN")
    assert editor.templates_button.text() == "模板"


def test_settings_page_has_a_list_code_tab(qtbot, tmp_path) -> None:
    from gui_qt.cross_project_settings_page import QtCrossProjectSettingsPage

    templates = TemplateService(tmp_path)
    templates.save_list_generator(ListGeneratorScript("shell", "ls").named("folders"))
    page = QtCrossProjectSettingsPage(templates, get_or_create_language_controller())
    qtbot.addWidget(page)
    index = page.tabs.indexOf(page.list_generators_tab)
    assert page.tabs.tabText(index) == "名单代码"
    page.tabs.setCurrentIndex(index)
    page.show()
    assert page.list_generators.selected_name() == "folders"
