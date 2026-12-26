"""Columns, filter and sorting of the project tables are kept between runs."""

from __future__ import annotations

from dataclasses import replace
import json

import pytest
from PySide6.QtCore import QSettings

from core.app_services import build_app_services
from gui_qt.application import build_product_window
from gui_qt.table_view_memory import QC_LIST, SavedTableView, TableViewMemory
from models.table_view_state import (
    ColumnViewState, FilterCondition, FilterExpression, FilterGroup, SortRule, TableViewState,
)
from tests.test_gui_qt.test_qt_product_shell import _add_project


def _site(value: str) -> FilterExpression:
    return FilterExpression(groups=(
        FilterGroup("g", "all", (FilterCondition("site", "==", value, "c"),)),
    ))


@pytest.fixture
def start(qtbot, tmp_path):
    """Start EasyQC as a new run would: new services on the same files and settings."""

    def run():
        services = build_app_services(tmp_path / "projects.json")
        window = build_product_window(services)
        qtbot.addWidget(window)
        window.show()
        qtbot.waitUntil(
            lambda: window.initialization_complete and not window.context_task_controller.busy
        )
        return window

    return run


def _open(qtbot, window, name):
    assert window.load_project(name)
    qtbot.waitUntil(
        lambda: not window.context_task_controller.busy
        and window.current_context.project_name == name
    )


def _set_list(window, order, site, *, hidden=()):
    table = window.table_workspace
    assert table.apply_column_state(
        replace(table.applied_state.columns, order=order, hidden=hidden)
    )
    assert table.apply_sort_rules((SortRule("site", ascending=False),))
    assert table._commit_state(table.applied_state.with_filter(_site(site)), reset_page=True)


def test_both_tables_look_the_same_after_a_restart(qtbot, tmp_path, start):
    _add_project(build_app_services(tmp_path / "projects.json"), tmp_path, "SAMPLE")
    window = start()
    assert window.results_page.current_mode == "wide"
    order = ("easyqcid", "image", "site")
    _set_list(window, order, "B", hidden=("image",))
    window.table_workspace.hide_empty_columns = False
    window.results_page.toggle_result_mode()
    results = window.results_workspace
    long_order = ("easyqcid", "rater", *(
        name for name in results.applied_state.columns.order if name not in ("easyqcid", "rater")
    ))
    assert results.apply_column_state(replace(results.applied_state.columns, order=long_order))
    # A width that was dragged, with nothing else done after it.
    section = list(results.table_model.column_names()).index("rater")
    results.table_view.setColumnWidth(section, 222)
    assert window.close()

    window = start()
    table = window.table_workspace
    assert table.applied_state.columns.order == order
    assert table.applied_state.columns.hidden == ("image",)
    assert table.applied_state.sort_rules == (SortRule("site", ascending=False),)
    assert table.result.matched_total == 1 and table.filter_count == 1
    assert table.applied_chip_texts  # the filter is on view, not hidden
    assert table.hide_empty_columns is False
    assert window.results_page.current_mode == "long"
    results = window.results_workspace
    assert results.applied_state.columns.order == long_order
    assert results.table_view.columnWidth(section) == 222
    assert results.hide_empty_columns is True
    # The other table of the page was left as it is by default.
    window.results_page.toggle_result_mode()
    assert results.applied_state.columns.order[:2] == ("easyqcid", "site")


def test_a_change_is_kept_at_once_and_not_only_on_closing(qtbot, tmp_path, start):
    _add_project(build_app_services(tmp_path / "projects.json"), tmp_path, "SAMPLE")
    window = start()
    _set_list(window, ("easyqcid", "image", "site"), "C")
    project = window.current_context.project_path
    kept = TableViewMemory(QSettings()).load(project, QC_LIST)
    assert kept.state.columns.order == ("easyqcid", "image", "site")
    assert kept.state.effective_filter == _site("C")
    # Nothing is written into the shared project.
    assert not [path for path in project.rglob("*") if "image,site" in path.name]
    # Refreshing the project does not reset the tables either.
    assert window.refresh_context()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy)
    assert window.table_workspace.applied_state.columns.order == ("easyqcid", "image", "site")
    assert window.table_workspace.filter_count == 1


def test_every_project_has_its_own_view(qtbot, tmp_path, start):
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "FIRST")
    _add_project(services, tmp_path, "SECOND")
    window = start()
    _open(qtbot, window, "FIRST")
    _set_list(window, ("easyqcid", "image", "site"), "A")
    _open(qtbot, window, "SECOND")
    table = window.table_workspace
    assert table.applied_state.columns.order == ("easyqcid", "site", "image")
    assert table.filter_count == 0
    _set_list(window, ("easyqcid", "site", "image"), "B", hidden=("image",))
    _open(qtbot, window, "FIRST")
    assert table.applied_state.columns.order == ("easyqcid", "image", "site")
    assert table.applied_state.effective_filter == _site("A")
    assert table.applied_state.columns.hidden == ()


def test_columns_that_came_or_went_since_do_not_disturb_the_rest(qtbot, tmp_path, start):
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    window = start()
    _set_list(window, ("easyqcid", "image", "site"), "A")
    assert window.close()
    config = build_app_services(tmp_path / "projects.json").configuration_service
    config.load_project("SAMPLE")
    config.replace_subjects(config.subjects().drop(columns=["site"]).assign(age=30))
    window = start()
    table = window.table_workspace
    assert table.applied_state.columns.order == ("easyqcid", "image", "age")
    assert table.filter_count == 0 and table.result.matched_total == 3
    assert table.error_text == "筛选用到的列已经不在表里，去掉了这些条件：site 等于 A"


def test_what_cannot_be_read_is_not_used(tmp_path):
    settings = QSettings(str(tmp_path / "views.ini"), QSettings.IniFormat)
    memory, project = TableViewMemory(settings), tmp_path / "项目 A"
    assert memory.load(project, QC_LIST) is None and memory.results_mode(project) == "wide"
    view = SavedTableView(
        TableViewState(ColumnViewState(("easyqcid", "年龄"), pinned=("easyqcid",))), False,
    )
    memory.save(project, QC_LIST, view)
    settings.sync()
    again = TableViewMemory(QSettings(str(tmp_path / "views.ini"), QSettings.IniFormat))
    loaded = again.load(project, QC_LIST)
    assert (loaded.state.columns, loaded.hide_empty) == (view.state.columns, False)
    assert again.load(tmp_path / "other", QC_LIST) is None

    key = next(key for key in settings.allKeys() if key.endswith(QC_LIST))
    stored = json.loads(settings.value(key))
    for damaged in ("{", "[]", "{}", json.dumps(stored | {"state": {"schema_version": 9}})):
        settings.setValue(key, damaged)
        assert memory.load(project, QC_LIST) is None
