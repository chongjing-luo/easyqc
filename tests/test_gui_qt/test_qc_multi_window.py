"""Multi-window QC semantics: coexistence, isolation, refocus, dirty gates."""

from __future__ import annotations

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from core.app_services import build_app_services
from core.qc_workflow_service import QcWorkflowService
from gui_qt.application import build_product_window
from tests.test_gui_qt.test_qt_product_shell import (
    _add_project,
    _module_payload,
    _start_module_qc,
    _window,
)


def test_two_module_windows_coexist_with_isolated_executors(qtbot, tmp_path):
    window, _services = _window(qtbot, tmp_path, second_module=True)

    first = _start_module_qc(window, qtbot)              # AnatQC
    second = _start_module_qc(window, qtbot, "FuncQC")   # FuncQC

    assert window.qc_controllers == [first, second]
    assert first.isVisible() and second.isVisible()
    # dedicated executors: navigation/closing one never kills the other's viewers
    assert (
        first.workflow._code_executor
        is not second.workflow._code_executor
    )


def test_closing_one_window_keeps_other_running(qtbot, tmp_path):
    window, _services = _window(qtbot, tmp_path, second_module=True)
    first = _start_module_qc(window, qtbot)
    second = _start_module_qc(window, qtbot, "FuncQC")

    second.close()
    qtbot.waitUntil(lambda: second not in window.qc_controllers)

    assert window.qc_controllers == [first]
    assert window.qc_controller is first          # slot falls back
    assert window.active_workflow is first.workflow
    assert first.isVisible()


def test_readonly_record_opens_beside_writable_session(qtbot, tmp_path):
    """A running (even dirty) writable session never blocks read-only records."""

    # seed one saved rating BEFORE the window so the context snapshot (and the
    # row record menu) knows about it
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    project = services.configuration_service.current_project
    seed = QcWorkflowService(
        _module_payload(),
        services.configuration_service.subjects(),
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    seed.set_score("1", "Good")
    seed.save()
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    writable = _start_module_qc(window, qtbot)

    index = window.table_workspace.table_model.index(0, 0)
    window.table_workspace._open_row_context_menu(
        window.table_workspace.pinned_view,
        window.table_workspace.pinned_view.visualRect(index).center(),
    )
    menu = window.table_workspace.active_row_context_menu
    key = next(iter(menu.record_actions))
    menu.record_actions[key].trigger()

    assert len(window.qc_controllers) == 2
    record = window.qc_controller
    assert record is not writable
    assert record.workflow.initial_read_only
    assert writable.isVisible()


def test_same_module_rater_also_multi_opens(qtbot, tmp_path):
    """Same (module, rater) may open several windows."""

    window, _services = _window(qtbot, tmp_path)
    first = _start_module_qc(window, qtbot)

    ok = window.start_qc_module("AnatQC")
    assert ok
    qtbot.waitUntil(lambda: len(window.qc_controllers) == 2, timeout=3000)
    qtbot.waitUntil(lambda: not window.qc_filter_task_controller.busy, timeout=3000)
    assert len(window.qc_controllers) == 2
    assert first in window.qc_controllers
    assert first.isVisible()


def test_dirty_session_no_longer_blocks_other_module_launch(
    qtbot, tmp_path, monkeypatch
):
    # teardown closes the main window while a draft is dirty -> auto-confirm
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.Yes,
    )
    window, _services = _window(qtbot, tmp_path, second_module=True)
    first = _start_module_qc(window, qtbot)

    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    assert window.active_workflow.dirty

    # opening a DIFFERENT module while one draft is dirty is now allowed
    second = _start_module_qc(window, qtbot, "FuncQC")
    assert second is not first
    assert len(window.qc_controllers) == 2
    assert first.workflow.dirty          # untouched


def test_refused_close_keeps_window_registered_and_dirty_gate_alive(
    qtbot, tmp_path, monkeypatch
):
    """切换项目时拒绝关闭（脏草稿点"否"）的窗口必须留在注册表里，
    否则脏数据门再也看不到它，它的保存会静默写进旧项目目录。"""
    # 打开窗口时项目切换弹框先出现：第一次问"是否关闭脏草稿"答 否
    answers = iter([QMessageBox.No, QMessageBox.Yes])
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a, **k: next(answers)
    )
    window, _services = _window(qtbot, tmp_path, second_module=True)
    controller = _start_module_qc(window, qtbot)

    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    assert controller.workflow.dirty

    # 切换/清空工作区：窗口拒绝关闭 → 仍注册、脏门仍感知
    refused = not window._clear_qc_workspace()
    assert refused
    assert window.qc_controllers == [controller]
    assert window._any_qc_dirty()

    # 真正关闭后注册表清空、脏门归位
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a, **k: QMessageBox.Yes
    )
    closed = window._clear_qc_workspace()
    assert closed
    assert window.qc_controllers == []
    assert not window._any_qc_dirty()


# --- The same module in two windows ---------------------------------------------


def _two_windows(window, qtbot):
    first = _start_module_qc(window, qtbot)
    assert window.start_qc_module("AnatQC")
    qtbot.waitUntil(lambda: len(window.qc_controllers) == 2, timeout=3000)
    qtbot.waitUntil(lambda: not window.qc_filter_task_controller.busy, timeout=3000)
    (second,) = (item for item in window.qc_controllers if item is not first)
    assert first.workflow.current_easyqcid == second.workflow.current_easyqcid == "SUB001"
    return first.workspace, second.workspace


def _stored(services) -> dict:
    folder = services.configuration_service.current_project.rating_dir
    return {
        payload["easyqcid"]: payload["scores"]["1"]["value"]
        for payload in (json.loads(path.read_text(encoding="utf-8")) for path in folder.rglob("*.json"))
    }


def test_an_idle_window_shows_what_the_other_one_saved(qtbot, tmp_path):
    window, services = _window(qtbot, tmp_path)
    first, second = _two_windows(window, qtbot)

    qtbot.mouseClick(first.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(first.save_next_button, Qt.LeftButton)
    assert first.workflow.current_easyqcid == "SUB002"
    assert second.score_buttons["1"]["Good"].isChecked()

    # Going on in the other window used to blank the rating just saved.
    qtbot.mouseClick(second.save_next_button, Qt.LeftButton)
    assert _stored(services)["SUB001"] == "Good"

    qtbot.mouseClick(first.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(first.save_button, Qt.LeftButton)
    assert second.workflow.queue_summary("SUB002")[0] == "Good"


@pytest.mark.parametrize(
    ("choice", "stored", "left_unsaved"),
    [("mine", "Poor", False), ("saved", "Good", False), ("", "Good", True)],
)
def test_two_different_ratings_of_one_item_ask_which_to_keep(
    qtbot, tmp_path, monkeypatch, choice, stored, left_unsaved
):
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.Yes)
    window, services = _window(qtbot, tmp_path)
    first, second = _two_windows(window, qtbot)
    qtbot.mouseClick(second.score_buttons["1"]["Poor"], Qt.LeftButton)
    qtbot.mouseClick(first.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(first.save_button, Qt.LeftButton)
    assert second.score_buttons["1"]["Poor"].isChecked()  # its draft is kept

    shown = []

    def answer(box) -> int:
        shown.append((box.text(), box.informativeText()))
        label = {"mine": "换成这个窗口的", "saved": "保留已保存的", "": "返回"}[choice]
        next(button for button in box.buttons() if button.text() == label).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", answer)
    qtbot.mouseClick(second.save_button, Qt.LeftButton)
    ((text, detail),) = shown
    assert "SUB001" in text and "评分 Good" in detail and "评分 Poor" in detail
    assert _stored(services) == {"SUB001": stored}
    assert second.workflow.dirty == left_unsaved
    assert ("没有保存" in second.error_label.text()) == left_unsaved
    assert second.score_buttons["1"]["Good" if choice == "saved" else "Poor"].isChecked()
