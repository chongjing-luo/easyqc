"""Work that used to get lost, or was not said, in the windows (audit of 2026-12-26)."""

from __future__ import annotations

import json
from threading import Event

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QInputDialog, QMessageBox

from core.journal_service import JournalError
from gui_qt import custom_function_panel
from tests.test_gui_qt.test_custom_function_panel import _panel
from tests.test_gui_qt.test_journal_window import (  # noqa: F401 - fixture
    _fill,
    journal_setup_isolated,
)
from tests.test_gui_qt.test_qt_product_shell import _start_module_qc, _window


def _idle(qtbot, window):
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)


# ---- the QC window ----------------------------------------------------------

def test_save_and_next_stops_at_an_item_that_is_not_rated(qtbot, tmp_path):
    window, services = _window(qtbot, tmp_path)
    workspace = _start_module_qc(window, qtbot).workspace
    qtbot.mouseClick(workspace.save_next_button, Qt.LeftButton)
    assert workspace.workflow.current_easyqcid == "SUB001"
    assert "还没有评分" in workspace.error_text
    folder = services.configuration_service.current_project.rating_dir
    assert not list(folder.rglob("*.json"))


@pytest.mark.parametrize("close", ["qc window", "main window"])
def test_closing_offers_to_save_the_rating(qtbot, tmp_path, qc_draft_question, close):
    window, services = _window(qtbot, tmp_path)
    controller = _start_module_qc(window, qtbot)
    qtbot.mouseClick(controller.workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    qc_draft_question.answer = "save"
    assert (controller if close == "qc window" else window).close()
    (path,) = services.configuration_service.current_project.rating_dir.rglob("AnatQC-*.json")
    assert json.loads(path.read_text(encoding="utf-8"))["scores"]["1"]["value"] == "Good"


def test_a_rating_saved_during_a_refresh_is_shown_after_it(qtbot, tmp_path, monkeypatch):
    window, services = _window(qtbot, tmp_path)
    workspace = _start_module_qc(window, qtbot).workspace
    _idle(qtbot, window)
    prepare, release, calls = window.context_service.prepare_initial, Event(), []

    def slow():
        result = prepare()
        calls.append(1)
        if len(calls) == 1:
            release.wait(5)
        return result

    monkeypatch.setattr(window.context_service, "prepare_initial", slow)
    for _ in range(2):
        qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)
        qtbot.mouseClick(workspace.save_next_button, Qt.LeftButton)
        qtbot.waitUntil(lambda: bool(calls), timeout=5000)
    release.set()
    qtbot.waitUntil(lambda: len(calls) >= 2, timeout=5000)
    _idle(qtbot, window)
    table = window.current_context.results_table_view_service.source_frame()
    column = next(name for name in table.columns if str(name).endswith("rater1.score1"))
    assert table[column].tolist()[:2] == ["Good", "Good"]


def test_closing_waits_for_a_running_export(qtbot, tmp_path, monkeypatch):
    window, _services = _window(qtbot, tmp_path)
    said = []
    monkeypatch.setattr(QMessageBox, "information", lambda _p, _t, text: said.append(text))
    release = Event()
    controller = window.table_workspace.export_task_controller
    controller.submit(1, lambda: release.wait(10))
    try:
        assert not window.close()
        assert window.isVisible() and "导出" in said[0]
    finally:
        release.set()
    qtbot.waitUntil(lambda: not controller.busy, timeout=5000)
    assert window.close()


# ---- the module form and its debug window -----------------------------------

def test_text_typed_in_the_debug_window_counts_as_an_unsaved_change(qtbot, tmp_path, monkeypatch):
    window, services = _window(qtbot, tmp_path, second_module=True)
    page = window.config_workspace
    page.select_module("AnatQC")
    editor = page.command_editor
    dialog = editor.open_debug(editor.cards[0])
    key = dialog.current_key()
    dialog._editors[key].setPlainText("echo typed")
    assert page.has_unsaved_module_edits()

    monkeypatch.setattr(page, "_ask_unsaved_module", lambda: "save")
    monkeypatch.setattr(page, "_confirm_direct_shell_syntax", lambda: False)
    assert page.confirm_leaving_module_edits()
    saved = {module.name: module for module in services.configuration_service.modules()}
    assert "echo typed" in json.dumps(saved["AnatQC"].to_legacy_dict())
    assert not page.has_unsaved_module_edits()


# ---- the function library ---------------------------------------------------

def test_import_asks_about_an_edited_function_first(qtbot, tmp_path, monkeypatch):
    panel, *_rest = _panel(qtbot, tmp_path)
    monkeypatch.setattr(panel, "confirm_leave", lambda: False)
    monkeypatch.setattr(
        custom_function_panel.QFileDialog, "getOpenFileName",
        lambda *_a: pytest.fail("the file was asked for"),
    )
    panel._choose_import()


def test_a_trial_that_never_ends_is_stopped(qtbot, tmp_path, monkeypatch):
    panel, *_rest = _panel(qtbot, tmp_path)
    monkeypatch.setattr(custom_function_panel, "TRIAL_SECONDS", 0.3)
    panel.new_function()
    panel.code_edit.setPlainText("def FOREVER(x):\n    while True:\n        x = x + 1")
    panel.trial_edit.setText("1")
    assert not panel.run_trial()
    assert "停止" in panel.trial_result.text()


# ---- the journal ------------------------------------------------------------

def test_searching_while_an_entry_is_written_keeps_it(journal_setup_isolated, monkeypatch):  # noqa: F811
    window, journal, project, _holder = journal_setup_isolated
    for title in ("one", "two"):
        journal.add(project, tag="note", title=title)
    window.reload()
    window.select_entry(window.entries[0].id)
    window.edit_selected()
    _fill(window, title="one, changed")
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: pytest.fail("asked"))
    window.search_edit.setText("two")
    assert window.editing and window.title_edit.text() == "one, changed"
    assert window.save_edit()
    # The search would hide what was saved.
    assert window.selected_entry().title == "one, changed"


def test_a_comment_somebody_else_changed_is_kept_as_a_new_one(journal_setup_isolated, monkeypatch):  # noqa: F811
    window, journal, project, _holder = journal_setup_isolated
    entry = journal.record(project, "column.add", "changed")
    entry = journal.add_comment(project, entry, "first")
    window.reload()
    window.select_entry(entry.id)
    (comment,) = window.selected_entry().comments
    journal.update_comment(project, entry, comment, "theirs")
    said, asked = [], []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, text: said.append(text))

    def answer(_parent, _title, _label, text):
        asked.append(text)
        return ("mine" if len(asked) == 1 else text), True

    monkeypatch.setattr(QInputDialog, "getMultiLineText", answer)
    assert window.edit_comment(comment)
    assert asked == ["first", "mine"] and len(said) == 1
    assert [item.text for item in window.selected_entry().comments] == ["theirs", "mine"]


def test_an_unchanged_journal_is_not_read_again_on_activation(journal_setup_isolated, monkeypatch):  # noqa: F811
    window, journal, project, _holder = journal_setup_isolated
    journal.add(project, tag="note", title="one")
    window.reload()
    loads = []
    real = journal.load
    monkeypatch.setattr(journal, "load", lambda item: loads.append(1) or real(item))
    window.event(QEvent(QEvent.Type.WindowActivate))
    assert loads == []
    journal.add(project, tag="note", title="two")
    window.event(QEvent(QEvent.Type.WindowActivate))
    assert loads and len(window.entries) == 2


def test_a_journal_that_cannot_be_read_or_written_says_so(journal_setup_isolated, monkeypatch):  # noqa: F811
    window, journal, project, _holder = journal_setup_isolated
    path = journal.path(project)
    path.write_bytes("中文".encode("gbk"))
    window.reload()
    assert window.banner_label.text()
    path.unlink()

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("core.journal_service.FileUtils.atomic_write", full)
    with pytest.raises(JournalError, match="无法写入工作日志"):
        journal.add(project, tag="note", title="x")


# ---- the manual -------------------------------------------------------------

def test_a_jump_within_a_page_does_not_load_it_again(qtbot):
    from core.manual import Manual
    from gui_qt.manual_window import ManualBrowser

    browser = ManualBrowser(Manual())
    qtbot.addWidget(browser)
    browser.resize(900, 600)
    browser.show()
    path = "docs/manual/zh-CN/13-formula.md"
    browser.show_page(path)
    loads = []
    text = browser.manual.text
    browser.manual.text = lambda name: loads.append(name) or text(name)
    slugs = [name for _position, name in browser._headings]
    browser.show_page(path, slugs[4])
    assert loads == [] and browser.section == slugs[4]
    first = browser.verticalScrollBar().value()
    browser.show_page(path, slugs[6])
    browser.backward()
    assert browser.verticalScrollBar().value() == first and loads == []
