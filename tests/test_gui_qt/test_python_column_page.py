from __future__ import annotations

import pandas as pd
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from core.configuration_service import ConfigurationService
from core.custom_functions import compile_custom_function, custom_function_registry
from core.project_service import ProjectService
from core.python_table_session import PythonTableRules
from core.table_service import TableService
from gui_qt.derived_column_dialog import DerivedColumnDialog
from gui_qt.python_column_page import PYTHON_HISTORY_KEY, PythonTabConfig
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

    def config(self) -> PythonTabConfig:
        return PythonTabConfig(
            target=self.target,
            source=lambda: (self.frame, self.rules, "rev-1"),
            apply=lambda result, code, token: self.applied.append((result, code, token)) or "done",
            on_applied=self.shown.append,
            constants=lambda: {"ROOT": "/data"},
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
    assert ">>> print(const['ROOT']) …" in output and "/data" in output and "\n3" in output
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


def test_stop_history_and_custom_functions(qtbot):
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
    history = page.settings.value(PYTHON_HISTORY_KEY)
    assert history[0] == "df['s'] = df['easyqcid'].map(SITE)"
    assert page.history_combo.itemData(2) == "while True:\n    pass"
    page.history_combo.activated.emit(2)
    assert page.code_edit.toPlainText() == "while True:\n    pass"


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
    assert page._journal_steps[-1].startswith("运行 Python（新增列：flag；删除列：batch；行：3 → 2）：\ndf = df[")
    pd.testing.assert_frame_equal(configuration.subjects(), current)
