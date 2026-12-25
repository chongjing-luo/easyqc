"""Adding columns on the results page: kept in the table, or written to the list."""

from __future__ import annotations

from dataclasses import replace

import pandas as pd
import pytest
from PySide6.QtWidgets import QMessageBox

from core.app_services import build_app_services
from core.qc_workflow_service import QcWorkflowService
from gui_qt.application import build_product_window
from models.table_view_state import FilterCondition, FilterExpression, FilterGroup

SCORE = "AnatQC.rater1.score1"
PASS = f'IF(VALUE([{SCORE}]) >= 2, "include", "exclude")'
TWICE = f"df['twice'] = df['{SCORE}'].astype(float) * 2"
SUBJECTS = pd.DataFrame({"easyqcid": ["001", "002", "003"], "site": ["A", "B", "A"]})
MODULE = {
    "name": "AnatQC", "label": "Anatomy", "rater": "rater1", "easyqcid": None,
    "watch_mode": False, "tags": {},
    "scores": {"1": {"label": "Quality", "num": "0,1,2,3", "num_": "0,1,2,3", "value": None}},
    "code": "freeview {site}", "interper": "shell", "control": True, "select_filter": None,
    "showing": True, "code_exe": None, "time": None, "notes": None, "button": {},
}


class Shell:
    """The main window on a rated project, used the way a person does."""

    def __init__(self, qtbot, folder) -> None:
        self.qtbot, self.folder = qtbot, folder
        self.services = build_app_services(folder / "projects.json")
        self.config = self.services.configuration_service
        self.config.create_project("SAMPLE", folder)
        self.config.replace_subjects(SUBJECTS)
        self.config.save_module(MODULE, original_name="example")
        self.rate("001", "3")
        self.rate("002", "1")
        self.open()

    def open(self) -> None:
        self.window = build_product_window(self.services)
        self.qtbot.addWidget(self.window)
        self.window.show()
        self.page = self.window.results_page
        self.table = self.page.table_workspace
        self.settle()

    def rate(self, easyqcid: str, score: str) -> None:
        project = self.config.current_project
        workflow = QcWorkflowService(
            MODULE, SUBJECTS[SUBJECTS["easyqcid"] == easyqcid],
            rating_dir=project.rating_dir / "AnatQC" / "rater1",
            code_executor=self.services.code_executor,
        )
        workflow.set_score("1", score)
        workflow.save()

    def settle(self) -> None:
        window = self.window
        self.qtbot.waitUntil(
            lambda: not window.context_task_controller.busy
            and not self.page.column_tasks.busy
            and window._pending_context is None
            and not window._facts_refresh_owed,
            timeout=10000,
        )

    def rate_and_refresh(self, easyqcid: str, score: str) -> None:
        self.rate(easyqcid, score)
        assert self.window.refresh_results()
        self.settle()

    def values(self, column: str) -> list:
        return self.page.wide_service.source_frame()[column].tolist()

    def columns(self) -> tuple[str, ...]:
        return tuple(self.page.wide_service.source_frame().columns)

    def filter(self, expression: FilterExpression) -> None:
        assert self.table._commit_state(self.table.applied_state.with_filter(expression), reset_page=True)
        self.qtbot.waitUntil(lambda: not self.table.task_controller.busy, timeout=5000)

    def dialog(self):
        self.table.derive_action.trigger()
        return self.table.derived_column_dialog

    def finish(self, dialog) -> None:
        dialog.generate_button.click()
        self.qtbot.waitUntil(
            lambda: not dialog.isVisible() or bool(dialog.error_label.text()), timeout=10000
        )
        assert not dialog.error_label.text(), dialog.error_label.text()
        self.settle()

    def add_formula(self, name: str, formula: str) -> None:
        dialog = self.dialog()
        dialog.name_edit.setText(name)
        dialog.editor.set_formula(formula)
        self.finish(dialog)

    def run_python(self, dialog, code: str) -> None:
        dialog.mode_tabs.setCurrentWidget(dialog.python_page)
        dialog.python_page.code_edit.setPlainText(code)
        assert dialog.python_page.run()
        self.qtbot.waitUntil(lambda: not dialog.python_page.busy, timeout=10000)

    def add_python(self, code: str) -> None:
        dialog = self.dialog()
        self.run_python(dialog, code)
        self.finish(dialog)


@pytest.fixture
def shell(qtbot, tmp_path) -> Shell:
    return Shell(qtbot, tmp_path)


def test_a_new_column_stays_in_the_results_unless_told_otherwise(shell):
    dialog = shell.dialog()
    assert dialog.destination_row.isVisible() and dialog.results_button.isChecked()
    assert not dialog.overwrite_check.isVisible()
    dialog.name_edit.setText("passQC")
    dialog.editor.set_formula(PASS)
    shell.finish(dialog)

    assert shell.values("passQC") == ["include", "exclude", "exclude"]
    assert "passQC" in shell.table.capture_state().columns.visible_columns
    assert list(shell.config.subjects().columns) == ["easyqcid", "site"]
    shell.rate_and_refresh("002", "3")
    assert shell.values("passQC") == ["include", "include", "exclude"]
    assert not shell.page.columns_notice.isVisible()


@pytest.mark.parametrize("python", [False, True])
def test_writing_to_the_list_is_the_same_for_both_ways(shell, python):
    dialog = shell.dialog()
    dialog.list_button.click()
    if python:
        shell.run_python(dialog, TWICE)
        assert dialog.generate_button.text() == "应用到总名单"
    else:
        dialog.name_edit.setText("twice")
        dialog.editor.set_formula(f"VALUE([{SCORE}]) * 2")
    shell.finish(dialog)

    shell.rate_and_refresh("002", "3")
    assert shell.config.subjects()["twice"].tolist()[:2] == [6.0, 2.0]
    assert shell.values("twice")[:2] == [6.0, 2.0]
    assert shell.page.column_states == ()


def test_changing_the_place_drops_a_python_run_made_for_the_other(shell):
    dialog = shell.dialog()
    shell.run_python(dialog, TWICE)
    assert dialog.generate_button.isEnabled()
    dialog.list_button.click()
    assert dialog.python_page.result is None and not dialog.generate_button.isEnabled()
    assert dialog.python_page.code() == TWICE
    dialog.reject()


def test_the_list_page_offers_no_choice(shell):
    dialog = shell.window.table_workspace.open_derived_column_dialog()
    assert not dialog.destination_row.isVisible() and dialog.overwrite_check.isVisible()
    dialog.reject()


def test_python_values_that_are_out_of_date_are_said_and_run_again(shell):
    shell.add_python(TWICE)
    assert shell.values("twice")[:2] == [6.0, 2.0]
    assert not shell.page.columns_notice.isVisible()

    shell.rate_and_refresh("002", "3")
    shell.window.navigation.setCurrentRow(shell.window.results_page_index)
    assert shell.values("twice")[:2] == [6.0, 2.0]
    assert shell.page.columns_notice.isVisible()
    assert "twice" in shell.page.columns_notice_label.text()

    shell.page.run_columns_button.click()
    shell.settle()
    assert shell.values("twice")[:2] == [6.0, 6.0]
    assert not shell.page.columns_notice.isVisible()


def test_a_run_that_fails_keeps_the_values_and_says_why(shell):
    shell.add_python(TWICE)
    shell.config.replace_subjects(SUBJECTS.assign(twice="own"))  # the name is taken now
    shell.window.refresh_results()
    shell.settle()
    notice = shell.page.columns_notice_label
    assert "有问题" in notice.text() and shell.page.show_columns_button.isVisibleTo(shell.page)

    shell.config.replace_subjects(SUBJECTS)
    shell.window.refresh_results()
    shell.settle()
    column = shell.page.column_states[0].column
    broken = type(column)(column.names, column.kind, "df['twice'] = df['gone']", None, column.run)
    shell.config.save_result_column(broken, replacing=column)
    shell.page.run_columns((broken,))
    shell.settle()
    assert "gone" in notice.text()
    assert shell.values("twice")[:2] == [6.0, 2.0]


def test_an_endless_run_can_be_stopped(shell):
    shell.add_python(TWICE)
    column = shell.page.column_states[0].column
    endless = type(column)(column.names, column.kind, "while True:\n    pass", None, column.run)
    shell.config.save_result_column(endless, replacing=column)
    shell.page.run_columns((endless,))
    assert shell.page.run_columns_button.text() == "停止"
    assert not shell.window.project_combo.isEnabled()
    shell.page.run_columns_button.click()
    shell.settle()
    assert shell.values("twice")[:2] == [6.0, 2.0]


def test_manage_change_write_and_delete(shell, monkeypatch):
    assert not shell.page.manage_columns_action.isEnabled()
    shell.add_formula("passQC", PASS)
    shell.add_python(TWICE)
    shell.page.manage_columns_action.trigger()
    manage = shell.page.columns_dialog
    assert [manage.table.item(row, 2).text() for row in (0, 1)] == ["自动更新", "最新"]
    assert manage.source_view.toPlainText() == PASS and not manage.run_button.isEnabled()

    manage.change_button.click()
    dialog = shell.table.derived_column_dialog
    assert dialog.windowTitle() == "修改列" and not dialog.destination_row.isVisible()
    assert (dialog.name_edit.text(), dialog.editor.formula()) == ("passQC", PASS)
    assert "passQC" not in dialog._preview_source.columns
    dialog.editor.set_formula(PASS.replace("2", "1"))
    shell.finish(dialog)
    assert shell.values("passQC") == ["include", "include", "exclude"]
    assert [state.column.names for state in shell.page.column_states] == [("passQC",), ("twice",)]

    # It stays open while the pages are read again, and shows the new formula.
    assert manage.isVisible() and manage.source_view.toPlainText() == PASS.replace("2", "1")

    answers = iter([QMessageBox.No, QMessageBox.Yes, QMessageBox.Yes])
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: next(answers))
    manage.table.setCurrentCell(0, 0)
    manage.delete_button.click()
    assert len(shell.page.column_states) == 2
    manage.list_button.click()
    shell.settle()
    assert shell.config.subjects()["passQC"].tolist() == ["include", "include", "exclude"]
    manage.delete_button.click()
    shell.settle()
    assert shell.page.column_states == () and "twice" not in shell.columns()


def test_a_columns_own_filter_comes_back_when_it_is_changed(shell):
    condition = FilterCondition("site", "==", "A", "c1")
    shell.filter(FilterExpression("all", (FilterGroup("g1", "all", (condition,)),)))
    dialog = shell.dialog()
    dialog.scope_check.setChecked(True)
    dialog.name_edit.setText("mark")
    dialog.editor.set_formula('"x"')
    shell.finish(dialog)
    assert [value if isinstance(value, str) else "" for value in shell.values("mark")] == ["x", "", "x"]

    shell.filter(FilterExpression())
    column = shell.page.column_states[0].column
    shell.page.change_column(column)
    dialog = shell.table.derived_column_dialog
    assert dialog.scope_check.isChecked() and dialog.scope_count == 2
    dialog.editor.set_formula('"y"')
    shell.finish(dialog)
    assert shell.page.column_states[0].column.filter == column.filter


def test_the_list_page_shows_the_list_and_keeps_what_is_ticked(shell):
    workspace = shell.window.table_workspace
    assert workspace.capture_state().columns.visible_columns == ("easyqcid", "site")
    assert SCORE in shell.table.capture_state().columns.visible_columns

    columns = workspace.capture_state().columns
    workspace.apply_column_state(
        replace(columns, hidden=tuple(name for name in columns.hidden if name != SCORE))
    )
    shell.rate_and_refresh("003", "2")
    assert workspace.capture_state().columns.visible_columns == ("easyqcid", "site", SCORE)


def test_another_project_takes_the_window_and_the_columns_away(shell):
    shell.add_formula("passQC", PASS)
    shell.page.manage_columns_action.trigger()
    shell.config.create_project("OTHER", shell.folder)
    shell.settle()
    assert shell.window.current_context.project_name == "OTHER"
    assert not shell.page.columns_dialog.isVisible() and shell.page.column_states == ()


def test_an_export_says_how_its_added_columns_were_made(shell):
    shell.add_python(TWICE)
    shell.rate_and_refresh("002", "3")
    journal = shell.services.journal_service
    state = shell.table.capture_state()

    class Receipt:
        destination, rows, columns = shell.folder / "out.csv", 3, ("easyqcid", "twice")

    shell.table.export_recorder(state)(Receipt)
    text = journal.load(shell.config.current_project)[-1].text
    assert "twice (values of an earlier run)" in text and "astype(float) * 2" in text
