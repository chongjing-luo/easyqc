"""Work-journal window, its entrances, and staging steps from the import page."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from core.app_services import build_app_services
from core.configuration_service import ConfigurationService
from core.journal_service import JournalService
from core.project_service import ProjectService
from core.table_service import TableService
from gui_qt.i18n import get_or_create_language_controller
from gui_qt.journal_window import (
    JOURNAL_AUTHOR_KEY,
    QtJournalWindow,
    parse_related_ids,
)
from models.project import Project
from models.table_view_state import FilterCondition, FilterExpression, FilterGroup


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 18, 9, 0, 0)

    def __call__(self) -> datetime:
        self.now += timedelta(minutes=1)
        return self.now


def _project(tmp_path, name="Demo") -> Project:
    root = tmp_path / f"easyqc_{name}"
    (root / "RatingFiles").mkdir(parents=True)
    return Project(name=name, path=root)


@pytest.fixture
def journal_setup(qtbot, tmp_path):
    project = _project(tmp_path)
    journal = JournalService(author="lcj", clock=_Clock())
    holder = {"project": project}
    window = QtJournalWindow(journal, lambda: holder["project"], settings=QSettings())
    qtbot.addWidget(window)
    window.show()
    return window, journal, project, holder


def _fill(window, *, title, text=None, tag=None, ids="", module=""):
    if tag is not None:
        window.type_combo.setCurrentIndex(window.type_combo.findData(tag))
    window.title_edit.setText(title)
    if text is not None:
        window.text_edit.setPlainText(text)
    window.ids_edit.setText(ids)
    window.module_edit.setText(module)


def test_empty_journal_guides_the_user(journal_setup):
    window, _journal, _project, _holder = journal_setup
    assert window.windowTitle() == "EasyQC · 工作日志 · Demo"
    assert window.empty_state.isVisible()
    assert window.empty_state.title == "还没有工作日志"
    assert window.placeholder_label.text().startswith("还没有记录")
    assert window.new_button.isEnabled()


def test_write_a_manual_entry_and_view_it(journal_setup):
    window, journal, project, _holder = journal_setup
    assert window.start_new_entry()
    assert window.editing
    _fill(window, title="rest01 头动偏大", text="fd_mean 0.8", tag="issue", ids="SUB001，SUB002 SUB001", module="AnatQC")

    assert window.save_edit()

    (entry,) = journal.load(project)
    assert (entry.tag, entry.title, entry.text, entry.author) == ("issue", "rest01 头动偏大", "fd_mean 0.8", "lcj")
    assert entry.ids == ("SUB001", "SUB002") and entry.module == "AnatQC"
    assert not window.editing
    assert window.selected_entry() == entry
    assert window.view_title_label.text() == "rest01 头动偏大"
    assert window.view_tag_label.text() == "数据问题"
    assert window.view_related_label.text() == "关联条目：SUB001, SUB002\n模块：AnatQC"
    assert window.edit_button.isVisible() and window.delete_button.isVisible()
    assert window.count_label.text() == "共 1 条"


def test_templates_prefill_and_unchanged_templates_are_not_saved(journal_setup):
    window, journal, project, _holder = journal_setup
    window.start_new_entry()
    assert window.text_edit.toPlainText() == ""
    window.type_combo.setCurrentIndex(window.type_combo.findData("meeting"))
    assert window.text_edit.toPlainText().startswith("参会人：")
    window.type_combo.setCurrentIndex(window.type_combo.findData("issue"))
    assert window.text_edit.toPlainText().startswith("现象：")
    window.title_edit.setText("only a title")
    assert window.save_edit()
    assert journal.load(project)[0].text == ""


def test_title_is_required_and_errors_stay_in_the_editor(journal_setup):
    window, journal, project, _holder = journal_setup
    window.start_new_entry()
    assert not window.save_edit()
    assert window.editing
    assert window.edit_error_label.text() == "请填写标题"
    assert journal.load(project) == ()


def test_automatic_entries_are_read_only_in_the_window(journal_setup):
    window, journal, project, _holder = journal_setup
    journal.record_column_rename(project, "a", "b")
    window.reload()
    window.select_entry(journal.load(project)[0].id)

    assert window.view_kind_label.text() == "自动记录"
    assert not window.edit_button.isVisible()
    assert not window.delete_button.isVisible()
    assert "不能修改" in window.view_hint_label.text()
    assert not window.edit_selected()


def test_edit_and_delete_manual_entries(journal_setup, monkeypatch):
    window, journal, project, _holder = journal_setup
    entry = journal.add(project, tag="note", title="old", text="body")
    window.reload()
    window.select_entry(entry.id)

    assert window.edit_selected()
    assert window.edit_heading.text() == "编辑记录"
    window.title_edit.setText("new")
    assert window.save_edit()
    assert journal.load(project)[0].title == "new"
    assert window.view_title_label.text() == "new"

    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    assert window.delete_selected()
    assert journal.load(project) == ()


def test_edit_conflict_reloads_instead_of_overwriting(journal_setup, monkeypatch):
    window, journal, project, _holder = journal_setup
    entry = journal.add(project, tag="note", title="mine")
    window.reload()
    window.select_entry(entry.id)
    window.edit_selected()
    journal.update(project, entry, tag="note", title="theirs")
    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, text: warnings.append(text))

    window.title_edit.setText("mine v2")
    assert not window.save_edit()

    assert warnings and "已被他人修改" in warnings[0]
    assert journal.load(project)[0].title == "theirs"
    assert not window.editing
    assert window.view_title_label.text() == "theirs"


def test_search_and_type_filter(journal_setup):
    window, journal, project, _holder = journal_setup
    journal.add(project, tag="note", title="alpha", text="first")
    journal.add(project, tag="issue", title="beta", ids=["SUB009"])
    journal.record_column_rename(project, "x", "y")
    window.reload()
    assert [entry.title for entry in window.visible_entries] == ["x → y", "beta", "alpha"]

    window.search_edit.setText("sub009")
    assert [entry.title for entry in window.visible_entries] == ["beta"]
    assert window.count_label.text() == "显示 1 / 3 条"

    window.search_edit.clear()
    window.type_filter.setCurrentIndex(window.type_filter.findData("auto"))
    assert [entry.title for entry in window.visible_entries] == ["x → y"]
    window.type_filter.setCurrentIndex(window.type_filter.findData("manual"))
    assert [entry.title for entry in window.visible_entries] == ["beta", "alpha"]
    window.type_filter.setCurrentIndex(window.type_filter.findData("note"))
    assert [entry.title for entry in window.visible_entries] == ["alpha"]

    window.search_edit.setText("nothing")
    assert window.empty_state.isVisible()
    assert window.empty_state.title == "没有匹配的记录"


def test_recorder_name_is_saved_and_used(journal_setup):
    window, journal, project, _holder = journal_setup
    window.author_edit.setText("Li Chongjing")
    window.author_edit.editingFinished.emit()
    assert journal.author == "Li Chongjing"
    assert QSettings().value(JOURNAL_AUTHOR_KEY) == "Li Chongjing"
    window.start_new_entry()
    window.title_edit.setText("t")
    window.save_edit()
    assert journal.load(project)[0].author == "Li Chongjing"


def test_write_about_prefills_items_and_module(journal_setup):
    window, _journal, _project, _holder = journal_setup
    assert window.write_about(("SUB002",), module="FuncQC")
    assert window.editing
    assert window.type_combo.currentData() == "issue"
    assert window.ids_edit.text() == "SUB002"
    assert window.module_edit.text() == "FuncQC"
    assert window.text_edit.toPlainText().startswith("现象：")


def test_project_switch_while_editing_keeps_the_entry_on_its_project(journal_setup, tmp_path):
    window, journal, project, holder = journal_setup
    window.start_new_entry()
    window.title_edit.setText("belongs to Demo")
    other = _project(tmp_path, "Other")
    holder["project"] = other

    window.context_changed()
    assert window.editing
    assert window.project_label.text() == "Demo"
    assert window.save_edit()

    assert [entry.title for entry in journal.load(project)] == ["belongs to Demo"]
    assert journal.load(other) == ()
    assert window.project_label.text() == "Other"


def test_no_project_disables_writing(qtbot):
    window = QtJournalWindow(JournalService(), lambda: None, settings=QSettings())
    qtbot.addWidget(window)
    assert not window.new_button.isEnabled()
    assert not window.start_new_entry()
    assert window.empty_state.title == "未打开项目"


def test_damaged_file_shows_a_banner(journal_setup):
    window, _journal, project, _holder = journal_setup
    JournalService.path(project).write_text("{oops", encoding="utf-8")
    window.reload()
    assert window.banner_label.isVisible()
    assert "已损坏" in window.banner_label.text()


def test_language_switch_updates_the_window(journal_setup):
    window, journal, project, _holder = journal_setup
    journal.add(project, tag="meeting", title="weekly")
    window.reload()
    window.select_entry(journal.load(project)[0].id)
    language = get_or_create_language_controller()
    language.set_language("en")
    try:
        assert window.windowTitle() == "EasyQC · Work journal · Demo"
        assert window.new_button.text() == "New entry"
        assert window.view_tag_label.text() == "Meeting notes"
        assert window.view_title_label.text() == "weekly"
        assert window.type_filter.itemText(0) == "All entries"
    finally:
        language.set_language("zh_CN")


def test_parse_related_ids_accepts_common_separators():
    assert parse_related_ids("A, B；C、D\nE A") == ("A", "B", "C", "D", "E")
    assert parse_related_ids("  ") == ()


# --------------------------------------------------------------- import page
def _import_page(qtbot, tmp_path):
    from gui_qt.qc_list_import_page import QtQcListImportPage

    journal = JournalService(author="lcj")
    configuration = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
        journal=journal,
    )
    configuration.create_project("SAMPLE", tmp_path)
    current = pd.DataFrame({"easyqcid": ["SUB001"], "site": ["A"]})
    configuration.replace_subjects(current)
    page = QtQcListImportPage(configuration)
    qtbot.addWidget(page)
    page.refresh_current(current)
    page.show()
    return page, configuration, journal


def test_staging_steps_are_merged_into_one_journal_entry(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.Yes)
    page, configuration, journal = _import_page(qtbot, tmp_path)
    source = tmp_path / "batch2.csv"
    pd.DataFrame({"easyqcid": ["SUB002", "SUB003", "SUB004"], "fd": [0.1, 0.9, 0.2], "tmp": [1, 2, 3]}).to_csv(source, index=False)
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not page.task_controller.busy, timeout=3000)
    assert page.draft_source == ("batch2.csv", str(source))
    assert page.journal_steps == ()

    expression = FilterExpression(
        groups=(
            FilterGroup(
                group_id="g",
                join="all",
                conditions=(FilterCondition("fd", ">", 0.5, "c"),),
            ),
        )
    )
    assert page.delete_draft_rows_by_filter(expression)
    assert page.delete_draft_columns(("tmp",))
    assert page.insert_blank_draft_row(after_position=None)
    assert page.journal_steps == (
        "按条件删除 1 行：[fd] > 0.5",
        "删除变量 tmp",
        "插入 1 个空行",
    )
    page.delete_draft_rows_by_filter(
        FilterExpression(groups=(FilterGroup("g2", "all", (FilterCondition("easyqcid", "isna", None, "c2"),)),))
    )

    page.apply_draft()
    qtbot.waitUntil(lambda: not page.task_controller.busy, timeout=3000)

    (entry,) = journal.load(configuration.current_project)
    assert (entry.tag, entry.title) == ("table.merge", "batch2.csv")
    assert entry.text.splitlines()[-5:] == [
        "临时区步骤：",
        "1. 按条件删除 1 行：[fd] > 0.5",
        "2. 删除变量 tmp",
        "3. 插入 1 个空行",
        "4. 按条件删除 1 行：[easyqcid] 为空",
    ]

    page.clear_draft()
    assert page.journal_steps == () and page.draft_source == ("", "")


# --------------------------------------------------------------- main window
def _main_window(qtbot, tmp_path):
    from gui_qt.application import build_product_window

    services = build_app_services(tmp_path / "projects.json")
    configuration = services.configuration_service
    configuration.create_project("SAMPLE", tmp_path)
    configuration.replace_subjects(
        pd.DataFrame({"easyqcid": ["SUB001", "SUB002"], "image": ["/a.nii", "/b.nii"]})
    )
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    return window, services


def test_sidebar_opens_one_journal_window(qtbot, tmp_path):
    window, services = _main_window(qtbot, tmp_path)
    assert window.journal_button.text() == "工作日志"

    qtbot.mouseClick(window.journal_button, Qt.LeftButton)
    journal_window = window.journal_window
    assert journal_window is not None and journal_window.isVisible()
    assert journal_window.project.name == "SAMPLE"

    window.set_navigation_collapsed(True)
    qtbot.mouseClick(window.navigation_rail_journal_button, Qt.LeftButton)
    assert window.journal_window is journal_window
    assert not window.navigation_rail_journal_button.isChecked()

    assert window.table_workspace.on_write_journal is not None
    window.table_workspace.on_write_journal("SUB002")
    assert journal_window.editing
    assert journal_window.ids_edit.text() == "SUB002"
    journal_window.title_edit.setText("from the list")
    assert journal_window.save_edit()
    assert services.journal_service.load(services.configuration_service.current_project)[0].ids == ("SUB002",)


def test_main_window_applies_the_saved_recorder_name(qtbot, tmp_path):
    QSettings().setValue(JOURNAL_AUTHOR_KEY, "rf")
    window, services = _main_window(qtbot, tmp_path)
    assert services.journal_service.author == "rf"
    services.configuration_service.rename_subject_column("image", "path", notify=False)
    entry = services.journal_service.load(services.configuration_service.current_project)[0]
    assert (entry.author, entry.tag) == ("rf", "column.rename")


def test_export_writes_the_shown_entries_as_markdown_or_json(journal_setup, tmp_path, monkeypatch):
    import json

    from PySide6.QtWidgets import QFileDialog

    window, journal, project, _holder = journal_setup
    assert not window.export_button.isEnabled()
    assert window.export_button.text() == "导出"
    journal.add(project, tag="issue", title="头动偏大", text="现象：fd 0.8", ids=("S1",))
    journal.record_constant_add(project, "ROOT", "/data")
    journal.add(project, tag="note", title="下周复查")
    window.reload()
    assert window.export_button.isEnabled()

    window.type_filter.setCurrentIndex(window.type_filter.findData("manual"))
    path = window.export_entries(tmp_path / "manual.md")
    markdown = path.read_text(encoding="utf-8")
    assert markdown.startswith("# 工作日志 · Demo\n")
    # Oldest first, only the entries shown in the list.
    assert markdown.index("· 数据问题 · 头动偏大") < markdown.index("· 自由记录 · 下周复查")
    assert "ROOT" not in markdown

    window.type_filter.setCurrentIndex(window.type_filter.findData(window.FILTER_ALL))
    assert window.type_filter.findText("新增常量") >= 0
    exported = json.loads(window.export_entries(tmp_path / "all", "json").read_text(encoding="utf-8"))
    assert [item["tag"] for item in exported["entries"]] == ["issue", "constant.add", "note"]
    assert (tmp_path / "all.json").exists()

    target = tmp_path / "chosen.md"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *args, **kwargs: (str(target), "Markdown (*.md)"),
    )
    window.export_button.click()
    assert target.exists()
    assert window.banner_label.isVisible()
    assert window.banner_label.property("tone") == "info"
    assert window.banner_label.text() == f"已导出 3 条记录到 {target}"


def test_settings_entries_show_their_tags(journal_setup):
    window, journal, project, _holder = journal_setup
    journal.record_module_filter(project, "rest", description="[fd] > 0.5", matches=12, cleared=False)
    window.reload()
    (entry,) = window.visible_entries
    assert entry.module == "rest"
    window.select_entry(entry.id)
    assert window.type_filter.findText("模块名单筛选") >= 0
