from __future__ import annotations

import pandas as pd
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QDialog, QMessageBox

from core.configuration_service import ConfigurationService
from core.custom_functions import compile_custom_function, custom_function_registry
from core.list_generator import COLUMN_CODE, ListGeneratorScript
from core.project_service import ProjectService
from core.python_table_session import PythonTableRules
from core.table_service import TableService
from core.template_service import TemplateService
from gui_qt.code_templates import COLUMN_CODE_KIND, CodeTemplates
from gui_qt.derived_column_dialog import DerivedColumnDialog
from gui_qt.python_column_page import PythonTabConfig
from tests.test_gui_qt.table_text import cell, cols, header


@pytest.fixture(autouse=True)
def _clean_registry():
    custom_function_registry.clear()
    yield
    custom_function_registry.clear()


def _frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["ABC1", "XY2", "ABC3"],
            "age": [30, 40, 50],
            "Anat.r1.score1": [1, 2, 3],
        }
    )


class _Target:
    def __init__(self, target="master", rules=None):
        self.frame = _frame()
        self.target = target
        self.rules = rules or PythonTableRules.master(frozenset({"Anat.r1.score1"}))
        self.applied = []
        self.shown = []

    templates: CodeTemplates | None = None

    def config(self) -> PythonTabConfig:
        return PythonTabConfig(
            target=self.target,
            source=lambda: (self.frame, self.rules, "rev-1"),
            apply=lambda result, code, token: self.applied.append((result, code, token)) or "done",
            on_applied=self.shown.append,
            constants=lambda: {"ROOT": "/data"},
            templates=self.templates,
        )


def _dialog(qtbot, target: _Target) -> DerivedColumnDialog:
    dialog = DerivedColumnDialog(
        target.frame.head(10),
        lambda request, overwrite=False: request.name,
        allow_overwrite=True,
        python=target.config(),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.mode_tabs.setCurrentWidget(dialog.python_page)
    return dialog


def _run(qtbot, dialog, code):
    page = dialog.python_page
    page.code_edit.setPlainText(code)
    assert page.run()
    qtbot.waitUntil(lambda: not page.busy, timeout=5000)
    return page


def test_python_tab_runs_previews_and_applies(qtbot):
    target = _Target()
    dialog = _dialog(qtbot, target)
    assert [dialog.mode_tabs.tabText(i) for i in range(dialog.mode_tabs.count())] == ["快捷模板", "高级公式", "Python"]
    assert not dialog.name_edit.isVisible() and not dialog.preview_button.isVisible()
    assert dialog.generate_button.text() == "应用到总名单"
    assert not dialog.generate_button.isEnabled()

    page = _run(qtbot, dialog, "print(const['ROOT'])\ndf['site'] = df['easyqcid'].str[:2]\nlen(df)")
    output = page.output_edit.toPlainText()
    assert output == "/data\n3"
    assert page.status_label.text().startswith("完成")
    assert page.changes_label.text() == "新增列：site"
    headers = [header(dialog.preview_table, i) for i in range(cols(dialog.preview_table))]
    assert headers == ["easyqcid", "site"]
    assert cell(dialog.preview_table, 1, 1) == "XY"
    assert dialog.generate_button.isEnabled()

    # Editing the code invalidates the result until it runs again.
    page.code_edit.appendPlainText("# tweak")
    assert not dialog.generate_button.isEnabled()
    assert page.changes_label.text().endswith("（代码已修改，请重新运行后再应用）")
    page = _run(qtbot, dialog, page.code_edit.toPlainText())
    assert dialog.generate_button.isEnabled()

    with qtbot.waitSignal(dialog.pythonApplied, timeout=5000):
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    assert target.shown == ["done"]
    result, code, token = target.applied[0]
    assert code.endswith("# tweak") and token == "rev-1"
    assert result.frame["site"].tolist() == ["AB", "XY", "AB"]
    assert "Anat.r1.score1" not in result.frame.columns
    assert dialog.result() == DerivedColumnDialog.DialogCode.Accepted


def test_rule_violations_errors_and_confirmation(qtbot, monkeypatch):
    target = _Target()
    dialog = _dialog(qtbot, target)
    page = _run(qtbot, dialog, "df['Anat.r1.score1'] = 0")
    assert "评分结果列只读" in page.changes_label.text()
    assert page.changes_label.property("role") == "error"
    assert not dialog.generate_button.isEnabled()

    page = _run(qtbot, dialog, "1/0")
    assert "ZeroDivisionError" in page.output_edit.toPlainText()
    assert page.status_label.property("role") == "error"
    assert page.changes_label.text() == "代码出错或被停止，修改后重新运行。"

    page = _run(qtbot, dialog, "df['age'] = df['age'] + 1")
    assert page.changes_label.text() == "修改列：age（3 处）"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    assert target.applied == [] and dialog.isVisible()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    with qtbot.waitSignal(dialog.pythonApplied, timeout=5000):
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    assert target.applied[0][0].changes.modified == (("age", 3),)


def test_stop_and_custom_functions(qtbot):
    custom_function_registry.install([compile_custom_function("def SITE(t):\n    return t[:2]")])
    target = _Target(target="results", rules=PythonTableRules.results())
    dialog = _dialog(qtbot, target)
    assert dialog.generate_button.text() == "添加到结果视图"
    page = dialog.python_page
    page.code_edit.setPlainText("while True:\n    pass")
    assert page.run()
    qtbot.waitUntil(lambda: page.stop_button.isEnabled(), timeout=2000)
    qtbot.wait(100)
    page.stop()
    qtbot.waitUntil(lambda: not page.busy, timeout=5000)
    assert page.status_label.text() == "已停止"

    page = _run(qtbot, dialog, "df['s'] = df['easyqcid'].map(SITE)")
    assert page.changes_label.text() == "新增列：s"


def test_switching_back_to_formula_restores_controls(qtbot):
    dialog = _dialog(qtbot, _Target())
    dialog.mode_tabs.setCurrentWidget(dialog.advanced_page)
    assert dialog.editor.parentWidget() is dialog.advanced_page
    assert dialog.editor.tabs.currentIndex() == 1
    assert dialog.name_edit.isVisible() and dialog.preview_button.isVisible()
    assert dialog.generate_button.text() == "生成列"
    assert dialog.generate_button.isEnabled()


def test_import_draft_python_reshapes_draft_and_records_step(qtbot, tmp_path):
    from gui_qt.qc_list_import_page import QtQcListImportPage

    configuration = ConfigurationService(ProjectService(tmp_path / "projects.json"), TableService())
    configuration.create_project("SAMPLE", tmp_path)
    current = pd.DataFrame({"easyqcid": ["SUB001"], "site": ["A"]})
    configuration.replace_subjects(current)
    page = QtQcListImportPage(configuration)
    qtbot.addWidget(page)
    page.refresh_current(current)
    page.show()
    source = tmp_path / "draft.csv"
    pd.DataFrame({"easyqcid": ["N1", "N2", "N3"], "batch": ["X", "Y", "X"]}).to_csv(source, index=False)
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not page.task_controller.busy, timeout=3000)

    qtbot.mouseClick(page.derive_button, Qt.LeftButton)
    dialog = page.derived_column_dialog
    dialog.mode_tabs.setCurrentWidget(dialog.python_page)
    assert dialog.generate_button.text() == "应用到临时表"
    python = _run(qtbot, dialog, "df = df[df['batch'] == 'X'].drop(columns=['batch'])\ndf['flag'] = 1")
    assert python.changes_label.text() == "新增列：flag；删除列：batch；行：3 → 2"
    with qtbot.waitSignal(dialog.pythonApplied, timeout=5000):
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    # The result is installed on the worker.
    qtbot.waitUntil(lambda: not page.task_controller.busy, timeout=3000)
    assert page.draft["easyqcid"].tolist() == ["N1", "N3"]
    assert list(page.draft.columns) == ["easyqcid", "flag"]
    assert page.status_label.text().startswith("已在临时表应用 Python：新增列：flag")
    assert page.draft_steps[-1].startswith("运行 Python（新增列：flag；删除列：batch；行：3 → 2）：\ndf = df[")
    assert page.journal_steps[-1].startswith(
        "Run Python (New columns: flag; Removed columns: batch; Rows: 3 → 2):\ndf = df["
    )
    pd.testing.assert_frame_equal(configuration.subjects(), current)


# --- Templates, constants and the large window: the import page's code box ------


def _with_templates(tmp_path, **changes):
    configuration = ConfigurationService(ProjectService(tmp_path / "projects.json"), TableService())
    configuration.create_project("SAMPLE", tmp_path)
    installation = TemplateService(tmp_path / "install")
    target = _Target(**changes)
    target.templates = CodeTemplates(configuration, installation, COLUMN_CODE_KIND)
    return target, configuration, installation


def _menu_entries(menu):
    menu.aboutToShow.emit()
    return {action.text(): action for action in menu.actions() if action.text()}


def test_code_is_saved_as_a_template_with_a_remark_and_loaded_again(qtbot, tmp_path):
    target, configuration, installation = _with_templates(tmp_path)
    dialog = _dialog(qtbot, target)
    page = dialog.python_page
    assert page.templates_button.isVisible() and page.templates_button.text() == "模板"
    assert not page.language_track.isVisible()  # only Python here
    code = "df['site'] = df['easyqcid'].str[:2]"
    page.set_code(code)
    _menu_entries(page.templates_menu)["保存为模板…"].trigger()
    save = page.save_dialog
    save.name_edit.setText("站点")
    save.description_edit.setPlainText("编号以站点开头")
    save.scope_buttons["installation"].setChecked(True)
    assert save.save()
    (stored,) = installation.code_templates(COLUMN_CODE)
    assert (stored.name, stored.description, stored.code) == ("站点", "编号以站点开头", code)
    assert installation.code_templates() == ()  # not among the list-making code
    assert page.templates_button.text() == "模板：站点"
    assert page.remark_label.text() == "备注：编号以站点开头"
    page.code_edit.appendPlainText("# x")
    assert page.templates_button.text() == "模板：站点（已修改）"

    # Another table's Python page offers the same template; loading runs nothing.
    other = _dialog(qtbot, target).python_page
    entries = _menu_entries(other.templates_menu)
    assert "站点" in entries and "站点  ·  Python" not in entries
    entries["站点"].trigger()
    assert other.code() == code and not other.applicable
    assert other.run()
    qtbot.waitUntil(lambda: not other.busy, timeout=5000)
    assert other.changes_label.text() == "新增列：site"


def test_name_and_remark_of_a_template_are_edited_in_the_manager(qtbot, tmp_path):
    target, configuration, _installation = _with_templates(tmp_path)
    configuration.save_code_template(
        ListGeneratorScript("python", "df['a'] = 1", "one", "old"), kind=COLUMN_CODE
    )
    dialog = _dialog(qtbot, target)
    page = dialog.python_page
    assert page.load_template(configuration.code_templates(COLUMN_CODE)[0], "project")
    manager = page.open_templates_dialog()
    assert manager.windowTitle() == "新增列代码模板"
    panel = manager.panel
    assert panel.selected_name() == "one" and panel.template_list.item(0).text() == "one"
    panel.name_edit.setText("two")
    panel.description_edit.setPlainText("new")
    panel.save_button.click()
    (stored,) = configuration.code_templates(COLUMN_CODE)
    assert (stored.name, stored.description, stored.code) == ("two", "new", "df['a'] = 1")
    assert page.templates_button.text() == "模板：two"
    assert page.remark_label.text() == "备注：new"


def test_the_large_window_shares_code_and_output_and_closes_with_the_dialog(qtbot, tmp_path):
    target, _configuration, _installation = _with_templates(tmp_path)
    dialog = _dialog(qtbot, target)
    page = dialog.python_page
    page.insert_constant("ROOT")
    assert page.code() == "const['ROOT']"
    window = page.open_code_window()
    assert window.windowTitle() == "新增列代码" and window.run_button.text() == "运行"
    window.pane.code_edit.setPlainText("print('here')\ndf['x'] = 1/0")
    assert page.code() == window.pane.code_edit.toPlainText()
    window.run_button.click()
    qtbot.waitUntil(lambda: not page.busy and page.result is not None, timeout=5000)
    assert "ZeroDivisionError" in window.pane.output_edit.toPlainText()
    assert window.pane.output_edit.isVisible() and page.output_edit.isVisible()
    assert window.status_label.text().startswith("出错")
    assert window.status_label.property("role") == "error"
    # The large window also says what applying would do, or why it cannot.
    for code, text, tone in (
        ("df['x'] = 1", "新增列：x", "secondary"),
        ("df = df.head(1)", "这里不能增加或删除行", "error"),
    ):
        window.pane.code_edit.setPlainText(code)
        window.run_button.click()
        qtbot.waitUntil(lambda: not page.busy and page.result_code == page.code(), timeout=5000)
        assert text in window.status_label.text()
        assert window.status_label.property("role") == tone
    dialog.reject()
    assert page.code_window is None and not window.isVisible()


def test_saving_to_the_project_keeps_the_new_column_window_open(qtbot, tmp_path):
    """The code is still being written: nothing may refresh the window away."""

    from tests.test_gui_qt.test_qt_product_shell import _window

    window, services = _window(qtbot, tmp_path)
    dialog = window.table_workspace.open_derived_column_dialog()
    page = dialog.python_page
    dialog.mode_tabs.setCurrentWidget(page)
    page.set_code("df['x'] = 1")
    page.open_save_dialog()
    page.save_dialog.name_edit.setText("x")
    page.save_dialog.scope_buttons["project"].setChecked(True)
    assert page.save_dialog.save()
    qtbot.wait(500)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)
    assert dialog.isVisible() and page.code() == "df['x'] = 1"
    assert [t.name for t in services.configuration_service.code_templates(COLUMN_CODE)] == ["x"]
    # ... and the code can still be applied afterwards.
    _run(qtbot, dialog, page.code())
    with qtbot.waitSignal(dialog.pythonApplied, timeout=5000):
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    assert "x" in services.configuration_service.subjects().columns


def test_settings_list_the_column_code_of_all_projects(qtbot, tmp_path):
    from tests.test_gui_qt.test_qt_product_shell import _window

    window, services = _window(qtbot, tmp_path)
    services.template_service.save_code_template(
        ListGeneratorScript("python", "df['a'] = 1", "one", "note"), kind=COLUMN_CODE
    )
    settings = window.cross_project_settings_page
    settings.refresh()
    tabs = settings.tabs
    index = tabs.indexOf(settings.column_code_tab)
    assert tabs.tabText(index) == "新增列代码"
    assert settings.column_code.selected_name() == "one"
    assert settings.list_generators.selected_name() is None
    # Shared by the pages that have Python: the import draft has it as well.
    draft = window.config_workspace.subjects_tab.column_code_templates
    assert [item.name for item in draft.scripts("installation")] == ["one"]


def _shown_columns(menu) -> list[str]:
    items = (menu.column_list.item(row) for row in range(menu.column_list.count()))
    return [item.text() for item in items if not item.isHidden()]


def test_a_column_is_inserted_from_a_searchable_menu(qtbot, tmp_path):
    dialog = _dialog(qtbot, _Target())
    page = dialog.python_page
    page.set_code("x = ")
    page.code_edit.moveCursor(QTextCursor.MoveOperation.End)
    menu = page.columns_menu
    menu.popup(page.columns_button.mapToGlobal(page.columns_button.rect().bottomLeft()))
    assert page.columns_button.text() == "插入变量"
    # Rating results are columns of the table like any other.
    assert _shown_columns(menu) == ["easyqcid", "age", "Anat.r1.score1"]
    qtbot.keyClicks(menu.search_edit, "SCORE")
    assert _shown_columns(menu) == ["Anat.r1.score1"]
    qtbot.keyClick(menu.search_edit, Qt.Key_Return)
    assert page.code() == "x = df['Anat.r1.score1']" and not menu.isVisible()

    menu.popup(page.columns_button.mapToGlobal(page.columns_button.rect().bottomLeft()))
    assert menu.search_edit.text() == "" and len(_shown_columns(menu)) == 3
    qtbot.keyClicks(menu.search_edit, "nothing")
    qtbot.keyClick(menu.search_edit, Qt.Key_Return)
    assert menu.isVisible() and page.code() == "x = df['Anat.r1.score1']"
    menu.search_edit.clear()
    for key in (Qt.Key_Down, Qt.Key_Down, Qt.Key_Up):
        qtbot.keyClick(menu.search_edit, key)
    page.set_code("")
    qtbot.keyClick(menu.search_edit, Qt.Key_Return)
    assert page.code() == "df['age']"
    # A name with a quote is still valid Python.
    page.set_code("")
    page.insert_column("it's")
    assert page.code() == 'df["it\'s"]'


def test_every_python_page_offers_the_columns_its_code_can_use(qtbot, tmp_path):
    from tests.test_gui_qt.test_qt_product_shell import _start_module_qc, _window

    window, services = _window(qtbot, tmp_path)
    workspace = _start_module_qc(window, qtbot).workspace
    qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(workspace.save_button, Qt.LeftButton)
    qtbot.wait(300)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)
    for table in (window.table_workspace, window.results_workspace):
        page = table.open_derived_column_dialog().python_page
        frame, _rules, _token = page.config.source()
        offered = _shown_columns(page.columns_menu)
        assert offered == [str(name) for name in frame.columns]
        assert "AnatQC.rater1.score1" in offered


def test_the_table_window_opens_large_after_a_dialog_that_never_showed_it(qtbot):
    """Closing the new-column window without looking at the table used to
    remember the tiny size of the table window that was never opened."""

    key = DerivedColumnDialog._WINDOW_GEOMETRY_KEY
    QSettings().remove(key)

    def view():
        dialog = _dialog(qtbot, _Target())
        _run(qtbot, dialog, "df['x'] = 1")
        return dialog, dialog.open_preview_window()

    _dialog(qtbot, _Target()).reject()
    assert not QSettings().contains(key)
    dialog, table = view()
    screen = table.screen().availableGeometry()
    assert table.width() >= int(screen.width() * 0.85)
    assert table.height() >= int(screen.height() * 0.85)
    middle = table.geometry().center() - screen.center()
    assert abs(middle.x()) <= 40 and abs(middle.y()) <= 40

    # A size the user chose is remembered, also past a dialog without a look.
    table.resize(700, 500)
    dialog.reject()
    _dialog(qtbot, _Target()).reject()
    _dialog_again, table = view()
    assert (table.width(), table.height()) == (700, 500)


def test_a_tiny_remembered_table_window_is_ignored(qtbot):
    """Earlier versions saved the size of a window that was never opened."""

    never_opened = QDialog()
    qtbot.addWidget(never_opened)
    never_opened.resize(380, 145)
    key = DerivedColumnDialog._WINDOW_GEOMETRY_KEY
    QSettings().setValue(key, never_opened.saveGeometry())
    dialog = _dialog(qtbot, _Target())
    _run(qtbot, dialog, "df['x'] = 1")
    table = dialog.open_preview_window()
    assert table.width() >= 640 and table.height() >= 480
    QSettings().remove(key)
