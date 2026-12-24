"""QC list import › 代码生成: editor, runs, stop, templates in both scopes."""

from __future__ import annotations

import os

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from core.configuration_service import ConfigurationService
from core.list_generator import ListGeneratorScript
from core.project_service import ProjectService
from core.table_service import TableService
from core.template_service import TemplateService
from gui_qt.i18n import get_or_create_language_controller
from gui_qt.code_templates import (
    COLUMN_CODE_KIND,
    SCOPE_BUILTIN,
    SCOPE_INSTALLATION,
    SCOPE_PROJECT,
    CodeTemplates,
    CodeTemplatesPanel,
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
    assert editor.code_language == "python"
    assert "const[" in editor.hint_label.text()
    editor.set_code("df = 1")
    editor.language_buttons["shell"].click()
    assert editor.code_language == "shell"
    assert editor.code() == ""
    assert "{名字}" in editor.hint_label.text()
    editor.set_code("echo a")
    editor.language_buttons["python"].click()
    assert editor.code() == "df = 1"
    editor.language_buttons["shell"].click()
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
    editor.language_buttons["shell"].click()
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
    assert not editor.language_buttons["python"].isEnabled()
    editor.stop_button.click()
    _wait(page, qtbot)
    assert page.draft.empty
    assert "已停止" in editor.status_label.text()
    assert "已停止运行代码" in page.status_label.text()
    assert page.error_text == ""
    assert not editor.code_edit.isReadOnly()
    assert editor.language_buttons["python"].isEnabled()


def test_insert_constant_uses_the_language_syntax(qtbot, tmp_path) -> None:
    page, configuration, _templates = _page(qtbot, tmp_path)
    configuration.add_constant("DATA_ROOT", "/data")
    editor = _code_mode(page)
    editor._fill_constants_menu()
    actions = [action for action in editor.constants_menu.actions() if action.isEnabled()]
    # The folder of the project can be inserted as well, after the constants.
    assert [action.text().split(" = ")[0] for action in actions] == ["DATA_ROOT", "project_dir"]
    assert actions[0].text() == "DATA_ROOT = /data"
    actions[0].trigger()
    assert editor.code() == "const['DATA_ROOT']"
    editor.language_buttons["shell"].click()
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
        "gui_qt.code_templates.log_error",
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
        "gui_qt.code_templates.log_error",
        lambda message, *args, **kwargs: logged.append(message),
        raising=False,
    )

    # 项目还没有常量：提示照旧，不算错误；软件自带的 project_dir 仍然可以插入
    hint, builtin = _menu_items(editor)
    assert hint == (_NO_CONSTANTS, False)
    assert builtin[0].startswith("project_dir = ") and builtin[1]

    # 读回 None 也一样
    monkeypatch.setattr(editor, "_constants", lambda: None)
    assert _menu_items(editor) == [(_NO_CONSTANTS, False)]
    assert logged == []


def test_save_load_and_delete_templates_in_both_scopes(qtbot, tmp_path, monkeypatch) -> None:
    page, configuration, templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    editor.language_buttons["shell"].click()
    editor.set_code("ls {ROOT}")
    dialog = editor.open_save_dialog()
    assert dialog is not None
    assert dialog.selected_scope() == SCOPE_PROJECT
    dialog.name_edit.setText("folders")
    assert dialog.save()
    assert [s.name for s in configuration.code_templates()] == ["folders"]
    assert "已保存模板「folders」（本项目）" == editor.status_label.text()

    editor.language_buttons["python"].click()
    editor.set_code("df = pd.DataFrame({'easyqcid': ['x']})")
    dialog = editor.open_save_dialog()
    dialog.scope_buttons[SCOPE_INSTALLATION].setChecked(True)
    dialog.name_edit.setText("one id")
    dialog.description_edit.setPlainText("demo")
    assert dialog.save()
    assert [s.to_dict() for s in templates.code_templates()] == [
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
    assert templates.code_templates()[0].code.startswith("df = pd")
    monkeypatch.setattr(dialog, "_confirm_overwrite", lambda _scope, _name: True)
    assert dialog.save()
    assert templates.code_templates()[0].code == "df = 2"

    # The menu lists both scopes; loading switches language and asks before replacing.
    editor._fill_templates_menu()
    texts = [action.text() for action in editor.templates_menu.actions()]
    assert "本项目" in texts and "所有项目" in texts
    shell = get_or_create_language_controller(QApplication.instance()).tr("listgen.language.shell")
    assert f"folders  ·  {shell}" in texts and "one id  ·  Python" in texts
    monkeypatch.setattr(editor, "_confirm_replace", lambda _name: False)
    folder = configuration.code_templates()[0]
    # Same code as the Shell buffer kept from before: nothing to ask.
    assert editor.load_template(folder)
    assert editor.code_language == "shell"
    assert editor.code() == "ls {ROOT}"
    editor.set_code("echo other")
    assert not editor.load_template(folder)
    assert editor.code() == "echo other"
    monkeypatch.setattr(editor, "_confirm_replace", lambda _name: True)
    assert editor.load_template(folder)
    assert editor.code() == "ls {ROOT}"
    assert editor.source_description()[0] == f"{shell} 代码（模板「folders」）"

    manager = editor.open_templates_dialog()
    panel = manager.panel
    assert panel.scope == SCOPE_PROJECT
    assert panel.selected_name() == "folders"
    assert panel.code_view.toPlainText() == "ls {ROOT}"
    monkeypatch.setattr(panel, "_confirm_delete", lambda _name: True)
    assert panel.delete_selected()
    assert configuration.code_templates() == ()
    panel.set_scope(SCOPE_INSTALLATION)
    assert panel.selected_name() == "one id"
    assert panel.load_selected()
    assert editor.code_language == "python"
    assert editor.code() == "df = 2"


def test_built_in_templates_are_loaded_and_saved_as_a_copy(qtbot, tmp_path) -> None:
    page, configuration, templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    editor._fill_templates_menu()
    actions = editor.templates_menu.actions()
    texts = [action.text() for action in actions]
    assert texts.index("本项目") < texts.index("所有项目") < texts.index("内置")
    assert not actions[texts.index("内置")].isEnabled()
    actions[texts.index("ReadFromBIDS  ·  Python")].trigger()
    built_in = editor.store.find(SCOPE_BUILTIN, "ReadFromBIDS")
    assert editor.code() == built_in.code
    assert editor.templates_button.text() == "模板：ReadFromBIDS"

    # It can only be saved elsewhere, and is not among the templates to manage.
    editor.set_code(built_in.code + "\n# changed")
    dialog = editor.open_save_dialog()
    assert SCOPE_BUILTIN not in dialog.scope_buttons
    assert dialog.selected_scope() == SCOPE_PROJECT
    assert dialog.name_edit.text() == "ReadFromBIDS"
    assert dialog.save()
    assert configuration.code_templates()[0].code.endswith("# changed")
    assert editor.store.find(SCOPE_BUILTIN, "ReadFromBIDS") == built_in
    assert SCOPE_BUILTIN not in editor.open_templates_dialog().panel.scope_buttons
    editor.templates_dialog.close()
    with pytest.raises(ValueError):
        editor.store.save(SCOPE_BUILTIN, built_in, overwrite=True)
    assert not editor.store.delete(SCOPE_BUILTIN, "ReadFromBIDS")

    # Column code has none: no empty section in its menu.
    columns = CodeTemplates(configuration, templates, COLUMN_CODE_KIND)
    assert SCOPE_BUILTIN not in columns.menu_scopes()


def test_a_built_in_template_stays_loaded_in_another_project(qtbot, tmp_path) -> None:
    page, configuration, _templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    editor.load_template(editor.store.find(SCOPE_BUILTIN, "ReadFromBIDS"), SCOPE_BUILTIN)
    (tmp_path / "other").mkdir()
    configuration.create_project("OTHER", tmp_path / "other")
    page.refresh_current(pd.DataFrame({"easyqcid": ["X"]}))
    assert editor.templates_button.text() == "模板：ReadFromBIDS"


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
    templates.save_code_template(ListGeneratorScript("shell", "ls").named("b"))
    templates.save_code_template(ListGeneratorScript("python", "df = 1").named("a", "note"))
    panel = CodeTemplatesPanel(
        CodeTemplates(None, templates),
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
    assert panel.description_edit.toPlainText() == "note"
    assert "所有项目都能使用" in panel.message_label.text()
    monkeypatch.setattr(panel, "_confirm_delete", lambda _name: False)
    assert not panel.delete_selected()
    monkeypatch.setattr(panel, "_confirm_delete", lambda _name: True)
    assert panel.delete_selected()
    assert [script.name for script in templates.code_templates()] == ["b"]


def _two_templates(page, configuration, templates):
    configuration.save_code_template(
        ListGeneratorScript("python", "df = 1").named("first", "needs DATA_ROOT\nsecond line")
    )
    configuration.save_code_template(ListGeneratorScript("shell", "ls").named("second"))
    templates.save_code_template(ListGeneratorScript("python", "df = 3").named("shared"))
    return configuration.code_templates()


def test_name_and_remark_are_edited_in_the_manager(qtbot, tmp_path) -> None:
    page, configuration, templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    first, second = _two_templates(page, configuration, templates)
    assert editor.load_template(first, SCOPE_PROJECT)
    panel = editor.open_templates_dialog().panel
    assert panel.selected_name() == "first" and not panel.save_button.isEnabled()

    panel.description_edit.setPlainText("新的备注")
    panel.name_edit.setText("renamed")
    assert panel.save_button.isEnabled()
    panel.save_button.click()
    assert [s.to_dict() for s in configuration.code_templates()] == [
        {"name": "renamed", "language": "python", "code": "df = 1", "description": "新的备注"},
        {"name": "second", "language": "shell", "code": "ls"},
    ]
    assert panel.selected_name() == "renamed" and not panel.save_button.isEnabled()
    # The editor follows: its button, the remark and the next "save as".
    assert editor.templates_button.text() == "模板：renamed"
    assert editor.remark_label.text() == "备注：新的备注"

    panel.name_edit.setText("SECOND")
    panel.save_button.click()
    assert "已存在" in panel.error_label.text()
    assert panel.has_edits() and len(configuration.code_templates()) == 2
    panel.discard_edits()

    panel.set_scope(SCOPE_INSTALLATION)
    panel.description_edit.setPlainText("for all")
    assert panel.save_changes()
    assert templates.code_templates()[0].description == "for all"


def test_unsaved_edits_are_not_lost_silently(qtbot, tmp_path, monkeypatch) -> None:
    page, configuration, templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    _two_templates(page, configuration, templates)
    dialog = editor.open_templates_dialog()
    panel = dialog.panel
    answers = []
    monkeypatch.setattr(panel, "_ask_unsaved", lambda: answers.pop())
    buttons = QMessageBox.StandardButton

    panel.description_edit.setPlainText("typed")
    answers.append(buttons.Cancel)
    panel.template_list.setCurrentRow(1)
    assert panel.selected_name() == "first"
    assert panel.description_edit.toPlainText() == "typed"
    answers.append(buttons.Cancel)
    panel.set_scope(SCOPE_INSTALLATION)
    assert panel.scope == SCOPE_PROJECT
    answers.append(buttons.Cancel)
    dialog.close()
    assert dialog.isVisible()

    answers.append(buttons.Save)
    panel.template_list.setCurrentRow(1)
    assert panel.selected_name() == "second" and panel.name_edit.text() == "second"
    assert configuration.code_templates()[0].description == "typed"

    panel.description_edit.setPlainText("dropped")
    answers.append(buttons.Discard)
    dialog.close()
    assert editor.templates_dialog is None and answers == []
    assert configuration.code_templates()[1].description == ""


def test_the_button_names_the_loaded_template(qtbot, tmp_path, monkeypatch) -> None:
    page, configuration, templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    first, _second = _two_templates(page, configuration, templates)
    assert editor.templates_button.text() == "模板" and editor.remark_label.isHidden()
    assert editor.templates_button.width() >= 200
    editor._fill_templates_menu()
    next(a for a in editor.templates_menu.actions() if a.text().startswith("first")).trigger()
    assert editor.templates_button.text() == "模板：first"
    assert editor.templates_button.toolTip() == "first\nneeds DATA_ROOT\nsecond line"
    assert editor.remark_label.text() == "备注：needs DATA_ROOT …"
    editor.set_code("df = 2")
    assert editor.templates_button.text() == "模板：first（已修改）"

    # Saving over it starts from its own remark and place.
    dialog = editor.open_save_dialog()
    assert dialog.description_edit.toPlainText() == first.description
    monkeypatch.setattr(dialog, "_confirm_overwrite", lambda _scope, _name: True)
    assert dialog.save()
    assert configuration.code_templates()[0].description == first.description
    assert editor.templates_button.text() == "模板：first"

    # Typing the name of a template whose remark was not shown keeps the remark.
    editor.set_code("")
    assert editor.templates_button.text() == "模板"
    editor.language_buttons["shell"].click()
    editor.set_code("ls new")
    dialog = editor.open_save_dialog()
    dialog.name_edit.setText("first")
    monkeypatch.setattr(dialog, "_confirm_overwrite", lambda _scope, _name: True)
    assert dialog.save()
    saved = configuration.code_templates()[0]
    assert (saved.code, saved.description) == ("ls new", first.description)


def test_another_project_lets_go_of_the_last_ones_templates(qtbot, tmp_path) -> None:
    page, configuration, templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    first, _second = _two_templates(page, configuration, templates)
    editor.load_template(first, SCOPE_PROJECT)
    dialog = editor.open_templates_dialog()
    dialog.panel.description_edit.setPlainText("belongs to the first project")
    (tmp_path / "other").mkdir()
    configuration.create_project("OTHER", tmp_path / "other")
    page.refresh_current(pd.DataFrame({"easyqcid": ["X"]}))
    assert editor.templates_dialog is None
    assert editor.templates_button.text() == "模板" and editor.code() == "df = 1"
    assert configuration.code_templates() == ()


def test_the_large_window_shows_the_same_code_and_output(qtbot, tmp_path) -> None:
    page, _configuration, _templates = _page(qtbot, tmp_path)
    editor = _code_mode(page)
    editor.set_code("for i in range(60): print(i)\nraise ValueError('last line')")
    window = editor.open_code_window()
    assert window.pane.code_edit.toPlainText() == editor.code()
    window.pane.code_edit.appendPlainText("# from the window")
    assert editor.code().endswith("# from the window")
    window.run_button.click()
    assert window.stop_button.isVisible() and window.pane.code_edit.isReadOnly()
    _wait(page, qtbot)
    assert not window.pane.code_edit.isReadOnly() and not window.stop_button.isVisible()
    for output in (editor.output_edit, window.pane.output_edit):
        assert output.isVisible() and "last line" in output.toPlainText()
        # A failed run opens at the error, which is printed last.
        bar = output.verticalScrollBar()
        assert bar.maximum() > 0 and bar.value() == bar.maximum()
    assert window.status_label.text() == editor.status_label.text() != ""
    window.close()
    assert editor.code_window is None and "last line" in editor.output_edit.toPlainText()
    editor.set_code("df = 1")


def test_the_code_box_uses_the_free_height_and_low_windows_scroll(qtbot, tmp_path) -> None:
    page, _configuration, _templates = _page(qtbot, tmp_path)
    page.resize(1100, 1000)
    editor = _code_mode(page)
    bar = page.settings_scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: editor.code_edit.height() > 350, timeout=3000)
    assert bar.maximum() == 0
    page.resize(1100, 520)
    qtbot.waitUntil(lambda: bar.maximum() > 0, timeout=3000)
    assert editor.code_edit.height() >= 110
    assert page.dock.geometry().bottom() <= page.height()
    page.text_mode_button.click()
    assert page.source_stack.height() <= 130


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
    templates.save_code_template(ListGeneratorScript("shell", "ls").named("folders"))
    page = QtCrossProjectSettingsPage(templates, get_or_create_language_controller())
    qtbot.addWidget(page)
    index = page.tabs.indexOf(page.list_generators_tab)
    assert page.tabs.tabText(index) == "名单代码"
    page.tabs.setCurrentIndex(index)
    page.show()
    assert page.list_generators.selected_name() == "folders"
