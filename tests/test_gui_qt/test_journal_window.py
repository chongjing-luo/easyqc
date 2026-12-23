"""Work-journal window, its entrances, and staging steps from the import page."""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton

from core.app_services import build_app_services
from core.configuration_service import ConfigurationService
from core.journal_service import JournalService
from core.journal_text import file_text
from core.project_service import ProjectService
from core.table_service import TableService
from gui_qt.i18n import get_or_create_language_controller
from gui_qt.theme import PALETTE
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


@pytest.fixture
def journal_setup_isolated(qtbot, tmp_path):
    """Like ``journal_setup``, but the window saves its own settings in ``tmp_path``.

    ``journal_setup`` hands the window the default ``QSettings``. Once any test
    has applied the EasyQC theme, that object belongs to the user's own settings
    file, and closing the window sets the geometry key there.
    """

    project = _project(tmp_path)
    journal = JournalService(author="lcj", clock=_Clock())
    holder = {"project": project}
    settings = QSettings(str(tmp_path / "journal_window.ini"), QSettings.Format.IniFormat)
    window = QtJournalWindow(journal, lambda: holder["project"], settings=settings)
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
    assert window.text_edit.toPlainText().startswith("Attendees:")
    window.type_combo.setCurrentIndex(window.type_combo.findData("issue"))
    assert window.text_edit.toPlainText().startswith("Observation:")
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


def _editor_values(window) -> tuple:
    """The five editor fields as the user sees them."""

    return (
        window.type_combo.currentData(),
        window.title_edit.text(),
        window.ids_edit.text(),
        window.module_edit.text(),
        window.text_edit.toPlainText(),
    )


def _discard(*_args, **_kwargs):
    return QMessageBox.StandardButton.Discard


def _record_dialogs(monkeypatch) -> list[str]:
    """Answer every dialog automatically; return the warnings that were shown.

    A failed assertion can leave a draft open. pytest-qt then closes the window
    before undoing the patches, and a real "discard?" dialog would block.
    """

    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "question", _discard)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _parent, _title, text: warnings.append(text)
    )
    return warnings


def _edit_entry_changed_by_someone_else(journal_setup_isolated, monkeypatch, other_write):
    """Open the editor on an entry, then let ``other_write`` change it on disk."""

    window, journal, project, _holder = journal_setup_isolated
    entry = journal.add(project, tag="note", title="mine", text="stored text")
    window.reload()
    window.select_entry(entry.id)
    window.edit_selected()
    other_write(journal, project, entry)
    return window, journal, project


def test_edit_conflict_warns_and_keeps_the_editor_open(journal_setup_isolated, monkeypatch):
    def change(journal, project, entry):
        journal.update(project, entry, tag="issue", title="theirs")

    window, journal, project = _edit_entry_changed_by_someone_else(
        journal_setup_isolated, monkeypatch, change
    )
    warnings = _record_dialogs(monkeypatch)
    # The user's own typing, in every field.
    window.type_combo.setCurrentIndex(window.type_combo.findData("meeting"))
    window.title_edit.setText("mine v2")
    window.ids_edit.setText("SUB001")
    window.module_edit.setText("AnatQC")
    window.text_edit.setPlainText("typed by the user")
    draft = _editor_values(window)
    assert draft == ("meeting", "mine v2", "SUB001", "AnatQC", "typed by the user")

    assert not window.save_edit()

    assert len(warnings) == 1
    assert "已被他人修改" in warnings[0] and "未保存" in warnings[0]
    assert "已重新载入" not in warnings[0]  # the editor is still open
    assert journal.load(project)[0].title == "theirs"
    assert window.editing
    assert _editor_values(window) == draft

    # The other person's version is still on disk, so saving again warns again.
    assert not window.save_edit()
    assert len(warnings) == 2 and warnings[1] == warnings[0]
    assert journal.load(project)[0].title == "theirs"
    assert window.editing
    assert _editor_values(window) == draft

    # The user can still copy their own words out of the editor.
    clipboard = QApplication.clipboard()
    previous = clipboard.text()
    window.text_edit.selectAll()
    window.text_edit.copy()
    try:
        assert clipboard.text() == "typed by the user"
    finally:
        clipboard.setText(previous)

    # Declining to discard keeps the draft and the editor.
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Cancel
    )
    assert not window.cancel_edit()
    assert window.editing
    assert _editor_values(window) == draft

    # Only an explicit discard leaves the editor, and the list then shows the
    # other person's version.
    monkeypatch.setattr(QMessageBox, "question", _discard)
    assert window.cancel_edit()
    assert not window.editing
    assert [entry.title for entry in window.visible_entries] == ["theirs"]
    assert window.view_title_label.text() == "theirs"


def test_edit_conflict_warning_tells_the_way_out(journal_setup_isolated, monkeypatch):
    def change(journal, project, entry):
        journal.update(project, entry, tag="issue", title="theirs")

    window, journal, project = _edit_entry_changed_by_someone_else(
        journal_setup_isolated, monkeypatch, change
    )
    warnings = _record_dialogs(monkeypatch)
    questions: list[str] = []
    answer = {"button": QMessageBox.StandardButton.Cancel}

    def ask(_parent, _title, text, *_args, **_kwargs):
        questions.append(text)
        return answer["button"]

    monkeypatch.setattr(QMessageBox, "question", ask)
    window.title_edit.setText("mine v2")
    draft = _editor_values(window)

    assert not window.save_edit()

    # The warning names the problem first, then the way out.
    (warning,) = warnings
    assert warning == (
        "这条记录已被他人修改，本次修改未保存\n"
        "要保留你的修改：先复制编辑框里的内容，点“取消”退出编辑，再重新打开这条记录"
        "（若它已被删除就新建一条），粘贴后保存。"
    )

    # The editor is still open with the draft, so the user can copy it; the
    # list still shows what it showed before the conflict.
    assert window.editing
    assert _editor_values(window) == draft
    assert [entry.title for entry in window.visible_entries] == ["mine"]

    # "Cancel" on a changed draft asks before dropping it.
    assert not window.cancel_edit()
    assert questions == ["放弃尚未保存的记录？"]
    assert window.editing
    assert _editor_values(window) == draft

    # Confirming the discard leaves the editor, and the list is refreshed.
    answer["button"] = QMessageBox.StandardButton.Discard
    assert window.cancel_edit()
    assert questions == ["放弃尚未保存的记录？"] * 2
    assert not window.editing
    assert [entry.title for entry in window.visible_entries] == ["theirs"]
    assert [entry.title for entry in journal.load(project)] == ["theirs"]


def test_edit_conflict_warning_is_english_in_english_mode(
    journal_setup_isolated, monkeypatch
):
    def change(journal, project, entry):
        journal.update(project, entry, tag="issue", title="theirs")

    window, _journal, _project = _edit_entry_changed_by_someone_else(
        journal_setup_isolated, monkeypatch, change
    )
    warnings = _record_dialogs(monkeypatch)
    language = get_or_create_language_controller()
    language.set_language("en")
    try:
        window.title_edit.setText("mine v2")
        assert not window.save_edit()

        # A shown message box has its text translated line by line.
        (warning,) = warnings
        assert language.translate_source(warning) == (
            "This entry was changed by someone else; this change was not saved\n"
            "To keep your changes: first copy the text in the editor, click \"Cancel\" "
            "to leave the editor, open this entry again (add a new entry if it was "
            "deleted), then paste and save."
        )
        assert window.editing
        assert window.title_edit.text() == "mine v2"
    finally:
        language.set_language("zh_CN")


def test_edit_conflict_with_a_deleted_entry_keeps_the_draft(journal_setup_isolated, monkeypatch):
    def delete(journal, project, entry):
        journal.delete(project, entry)

    window, journal, project = _edit_entry_changed_by_someone_else(
        journal_setup_isolated, monkeypatch, delete
    )
    warnings = _record_dialogs(monkeypatch)
    window.text_edit.setPlainText("typed by the user")

    assert not window.save_edit()

    assert len(warnings) == 1 and "已被他人删除" in warnings[0]
    assert journal.load(project) == ()
    assert window.editing
    assert window.text_edit.toPlainText() == "typed by the user"

    assert window.cancel_edit()
    assert not window.editing
    assert window.visible_entries == ()


def test_edit_conflict_leaving_for_another_entry_shows_the_other_version(
    journal_setup_isolated, monkeypatch
):
    window, journal, project, _holder = journal_setup_isolated
    _record_dialogs(monkeypatch)
    mine = journal.add(project, tag="note", title="mine")
    other = journal.add(project, tag="note", title="other")
    window.reload()
    window.select_entry(mine.id)
    window.edit_selected()
    journal.update(project, mine, tag="note", title="theirs")
    window.title_edit.setText("mine v2")
    assert not window.save_edit()

    # Choosing another entry asks before it drops the draft.
    asked: list[int] = []

    def discard(*_a, **_k):
        asked.append(1)
        return QMessageBox.StandardButton.Discard

    monkeypatch.setattr(QMessageBox, "question", discard)
    assert window.select_entry(other.id)

    assert len(asked) == 1
    assert not window.editing
    assert [entry.title for entry in window.visible_entries] == ["other", "theirs"]
    assert window.view_title_label.text() == "other"


def test_edit_conflict_closing_the_window_asks_first(journal_setup_isolated, monkeypatch):
    def change(journal, project, entry):
        journal.update(project, entry, tag="note", title="theirs")

    window, _journal, _project = _edit_entry_changed_by_someone_else(
        journal_setup_isolated, monkeypatch, change
    )
    _record_dialogs(monkeypatch)
    window.title_edit.setText("mine v2")
    assert not window.save_edit()

    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Cancel
    )
    window.close()
    assert window.isVisible() and window.editing
    assert window.title_edit.text() == "mine v2"

    monkeypatch.setattr(QMessageBox, "question", _discard)
    window.close()
    assert not window.isVisible()
    assert [entry.title for entry in window.visible_entries] == ["theirs"]


def test_edit_conflict_saves_once_the_other_change_is_undone(journal_setup_isolated, monkeypatch):
    window, journal, project, _holder = journal_setup_isolated
    _record_dialogs(monkeypatch)
    entry = journal.add(project, tag="note", title="mine")
    window.reload()
    window.select_entry(entry.id)
    window.edit_selected()
    theirs = journal.update(project, entry, tag="note", title="theirs")
    window.title_edit.setText("mine v2")
    assert not window.save_edit()

    # The other person puts the entry back, so this save goes through.
    journal.update(project, theirs, tag="note", title="mine")
    assert window.save_edit()

    (saved,) = journal.load(project)
    assert saved.id == entry.id and saved.title == "mine v2"
    assert not window.editing
    assert window.view_title_label.text() == "mine v2"
    assert [item.title for item in window.visible_entries] == ["mine v2"]


def test_validation_error_while_editing_stays_inline_without_a_dialog(journal_setup_isolated, monkeypatch):
    window, journal, project, _holder = journal_setup_isolated
    monkeypatch.setattr(QMessageBox, "question", _discard)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *_a, **_k: pytest.fail("a validation error opened a dialog")
    )
    entry = journal.add(project, tag="note", title="mine")
    window.reload()
    window.select_entry(entry.id)
    window.edit_selected()
    window.title_edit.clear()

    assert not window.save_edit()

    assert window.editing
    assert window.edit_error_label.text() == "请填写标题"
    assert journal.load(project) == (entry,)

    assert window.cancel_edit()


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
    assert window.text_edit.toPlainText().startswith("Observation:")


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
    # Tidying the draft is done on the worker: wait for each change.
    qtbot.waitUntil(lambda: not page._match_stale and not page.task_controller.busy, timeout=3000)
    assert page.delete_draft_columns(("tmp",))
    qtbot.waitUntil(lambda: not page._match_stale and not page.task_controller.busy, timeout=3000)
    assert page.insert_blank_draft_row(after_position=None)
    qtbot.waitUntil(lambda: not page._match_stale and not page.task_controller.busy, timeout=3000)
    # Shown in the interface language, written to the journal in English.
    assert page.draft_steps == (
        "按条件删除 1 行：[fd] > 0.5",
        "删除变量 tmp",
        "插入 1 个空行",
    )
    assert page.journal_steps == (
        "Delete 1 rows where [fd] > 0.5",
        "Delete columns tmp",
        "Insert 1 blank row",
    )
    page.delete_draft_rows_by_filter(
        FilterExpression(groups=(FilterGroup("g2", "all", (FilterCondition("easyqcid", "isna", None, "c2"),)),))
    )
    # Tidying the draft asked for a background match recalculation; writing
    # is refused until it has arrived.
    qtbot.waitUntil(lambda: not page._match_stale and not page.task_controller.busy, timeout=3000)

    page.apply_draft()
    qtbot.waitUntil(lambda: not page.task_controller.busy, timeout=3000)

    entry = journal.load(configuration.current_project)[-1]
    assert (entry.tag, entry.title) == ("table.merge", "batch2.csv")
    lines = entry.text.splitlines()
    # The file is named with its size and time, to tell later if it changed.
    assert lines[0] == f"Source: {source} ({file_text(source)})"
    assert f"{source.stat().st_size:,} bytes, modified 20" in lines[0]
    assert lines[1:6] == [
        "Changes made to the draft before writing:",
        "1. Delete 1 rows where [fd] > 0.5",
        "2. Delete columns tmp",
        "3. Insert 1 blank row",
        "4. Delete 1 rows where [easyqcid] is empty",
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
    assert services.journal_service.load(services.configuration_service.current_project)[-1].ids == ("SUB002",)


def test_main_window_applies_the_saved_recorder_name(qtbot, tmp_path):
    QSettings().setValue(JOURNAL_AUTHOR_KEY, "rf")
    window, services = _main_window(qtbot, tmp_path)
    assert services.journal_service.author == "rf"
    services.configuration_service.rename_subject_column("image", "path", notify=False)
    entry = services.journal_service.load(services.configuration_service.current_project)[-1]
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
    assert markdown.startswith("# Work journal · Demo\n")
    # Oldest first, only the entries shown in the list.
    assert markdown.index("· Data issue · 头动偏大") < markdown.index("· Note · 下周复查")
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
    journal.record_module_filter(project, "rest", before=None, expression=FilterExpression(), matches=12)
    window.reload()
    (entry,) = window.visible_entries
    assert entry.module == "rest"
    window.select_entry(entry.id)
    assert window.type_filter.findText("模块名单筛选") >= 0


def test_old_and_new_lines_of_a_change_are_colored(journal_setup):
    window, journal, project, _holder = journal_setup
    old, new = "viewer --old " + "a" * 60, "viewer --new " + "a" * 60
    journal.record_constant_change(project, "CMD", "CMD", old, new)
    journal.add(project, tag="note", title="by hand", text=f"  - {old}")
    window.reload()

    def colors(entry_id):
        window.select_entry(entry_id)
        block, found = window.view_text.document().begin(), []
        while block.isValid():
            found.append([item.format.foreground().color().name() for item in block.layout().formats()])
            block = block.next()
        return found

    note, change = window.visible_entries
    assert change.text.splitlines() == ["Value:", f"  - {old}", f"  + {new}"]
    assert colors(change.id) == [[], [PALETTE["danger"].lower()], [PALETTE["success"].lower()]]
    assert colors(note.id) == [[]]  # a person's own list is left alone


def test_comments_on_an_automatic_entry(journal_setup, monkeypatch):
    window, journal, project, _holder = journal_setup
    journal.record_constant_add(project, "ROOT", "/data")
    journal.add(project, tag="note", title="by hand")
    window.reload()
    note, entry = window.visible_entries
    window.select_entry(note.id)
    assert not window.comment_button.isVisible()
    window.select_entry(entry.id)
    assert window.comment_button.isVisible() and window.comment_button.text() == "添加批注"
    assert not window.comments_area.isVisible()

    answers = iter([("   ", True), ("数据换了位置", True)])
    asked = []

    def ask(_parent, _title, _label, text=""):
        asked.append(text)
        return next(answers)

    warnings = []
    monkeypatch.setattr(QInputDialog, "getMultiLineText", ask)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    window.comment_button.click()
    # A refused comment is asked for again with what was typed.
    assert warnings == ["请填写批注内容"] and asked == ["", "   "]
    assert window.comments_area.isVisible()
    assert window.comments_heading.text() == "批注 1"
    assert window.view_text.toPlainText() == "Value: /data"
    (comment,) = journal.load(project)[0].comments
    assert (comment.author, comment.text) == ("lcj", "数据换了位置")

    window.search_edit.setText("换了位置")
    assert [item.id for item in window.visible_entries] == [entry.id]
    window.search_edit.clear()

    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *_args: ("新说明", True))
    edit, delete = window.comments_area.widget().findChildren(QPushButton)
    edit.click()
    assert [item.text for item in journal.load(project)[0].comments] == ["新说明"]
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.StandardButton.Yes)
    window.comments_area.widget().findChildren(QPushButton)[1].click()
    assert journal.load(project)[0].comments == ()
    assert not window.comments_area.isVisible()


def test_the_main_window_records_how_rows_were_chosen_and_exports(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox as Box

    monkeypatch.setattr(Box, "question", lambda *_a, **_k: Box.Yes)
    window, services = _main_window(qtbot, tmp_path)
    table = window.table_workspace

    def last():
        return services.journal_service.load(services.configuration_service.current_project)[-1]

    chosen = FilterExpression(groups=(FilterGroup("g", "all", (FilterCondition("easyqcid", "==", "SUB002", "c"),)),))
    target = tmp_path / "list.csv"
    assert table.start_export(target)
    qtbot.waitUntil(lambda: not table.export_task_controller.busy, timeout=5000)
    assert (last().tag, last().title) == ("table.export", "list.csv")
    assert last().text.splitlines()[:4] == [
        "Table: QC list", f"File: {target}", "Rows: 2", "Filter: none (all rows)",
    ]

    dialog = table.open_delete_rows_dialog()
    table._delete_rows_from_dialog(dialog, chosen)
    qtbot.waitUntil(lambda: last().tag == "row.delete", timeout=5000)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)
    assert last().text == 'Condition: [easyqcid] = "SUB002"\neasyqcid: SUB002'
