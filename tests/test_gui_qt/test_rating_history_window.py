"""The QC window writes each item's history and shows it."""

from __future__ import annotations

import json

from PySide6.QtCore import Qt

from core.app_services import build_app_services
from core.qc_workflow_service import QcWorkflowService
from gui_qt.application import build_product_window
from gui_qt.i18n import LanguageController, get_or_create_language_controller
from gui_qt.qc_workspace import QtQcControllerWindow, QtQcWorkspace
from gui_qt.rating_history_dialog import QtRatingHistoryDialog
from models.qc_row_context import QcRowContext
from tests.test_gui_qt.test_qt_product_shell import _add_project, _module_payload
from tests.test_gui_qt.test_qt_qc_workspace import _rating_dir, _workflow
from utils.file_utils import FileUtils


def _language(name: str) -> LanguageController:
    controller = LanguageController()
    controller.set_language(name)
    return controller


def _window(qtbot, tmp_path, **options) -> QtQcWorkspace:
    window = QtQcWorkspace(_workflow(tmp_path, **options), language=_language("zh_CN"))
    qtbot.addWidget(window)
    return window


def _history(tmp_path, easyqcid="SUB001") -> list:
    path = _rating_dir(tmp_path) / f"AnatQC-rater1-{easyqcid}.json"
    return json.loads(path.read_text(encoding="utf-8"))["history"]


def _rows(dialog: QtRatingHistoryDialog) -> list[list[str]]:
    table = dialog.table
    return [
        [table.item(row, column).text() for column in range(table.columnCount())]
        for row in range(table.rowCount())
    ]


def test_rating_and_moving_on_is_one_write_with_both_times(
    qtbot, tmp_path, monkeypatch
) -> None:
    window = _window(qtbot, tmp_path)
    writes = []
    real_save = FileUtils.safe_json_save
    monkeypatch.setattr(
        FileUtils,
        "safe_json_save",
        lambda *args, **options: (writes.append(args[0]), real_save(*args, **options)),
    )
    window.score_buttons["1"]["Good"].click()
    window._save_next()
    assert window.workflow.current_easyqcid == "SUB002"
    assert len(writes) == 1
    # Going back with a change in hand saves it the same way.
    window.score_buttons["1"]["Fair"].click()
    window._navigate_visible(-1)
    assert len(writes) == 2
    # The last item: the window stays on it, so the visit goes on.
    window._navigate_visible(1)
    window._save_next()
    assert window.workflow.current_easyqcid == "SUB002"
    assert "leave" not in _history(tmp_path, "SUB002")[-1]
    # Double-clicking the current item saves and stays too.
    window.score_buttons["1"]["Good"].click()
    window._open_identity("SUB002")
    assert "leave" not in _history(tmp_path, "SUB002")[-1]
    window.close()
    assert [set(visit) >= {"enter", "leave"} for visit in _history(tmp_path, "SUB002")] == [True] * 2
    assert [set(visit) >= {"enter", "leave"} for visit in _history(tmp_path)] == [True] * 2


def test_the_read_only_box_ends_and_starts_a_visit(qtbot, tmp_path) -> None:
    window = _window(qtbot, tmp_path)
    window.score_buttons["1"]["Good"].click()
    window._save()
    window.read_only_box.setChecked(True)
    assert "leave" in _history(tmp_path)[0]
    window._navigate_visible(1)
    window._navigate_visible(-1)
    assert len(_history(tmp_path)) == 1
    window.read_only_box.setChecked(False)
    window.close()
    assert len(_history(tmp_path)) == 2

    opened_read_only = _window(qtbot, tmp_path, initial_read_only=True)
    opened_read_only.close()
    assert len(_history(tmp_path)) == 2


def test_times_that_cannot_be_written_are_said_and_do_not_hold_up_rating(
    qtbot, tmp_path, monkeypatch
) -> None:
    window = _window(qtbot, tmp_path)
    window.score_buttons["1"]["Good"].click()
    window._save()

    def refuse(*_args, **_options):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(FileUtils, "safe_json_save", refuse)
        window._navigate_visible(1)
        assert window.workflow.current_easyqcid == "SUB002"
        assert "进入和离开时间还没有写进评分文件" in window.error_text
        assert "No space left" in window.error_text
    window._navigate_visible(-1)
    assert window.error_text == ""
    assert "leave" in _history(tmp_path)[0]


def test_the_history_reads_like_code_in_every_language(qtbot) -> None:
    history = [
        None,
        {"unreadable": 3},
        {"id": "a", "enter": "2026-12-22 23:59:00", "leave": "2026-12-23 01:00:05"},
        {"id": "b", "enter": "2026-12-23 09:00:00", "saves": [
            {"time": "2026-12-23 09:01:00", "changes": [
                {"field": "scores.1", "label": "Quality", "from": None, "to": "Good"},
                {"field": "tags.1", "label": "Motion", "from": False, "to": True},
                {"field": "notes", "from": "", "to": "blurred <b>\n第二行"},
            ]},
            {"time": "2026-12-23 09:02:00", "changes": []},
            {"time": "2026-12-23 09:03:00", "changes": [
                {"field": "scores.1", "label": "Quality", "from": "Good", "to": "Fair"},
                {"field": "scores.2", "label": None, "from": "3", "to": None},
                {"field": "tags.1", "label": "Motion", "from": True, "to": False},
                {"field": "notes", "from": "a", "to": ""},
            ]},
            "?",
        ]},
        {"id": "c", "enter": "yesterday", "leave": 5, "saves": "?"},
    ]
    expected = [
        ["yesterday", "5", "", "", ""],
        ["2026-12-23 09:00:00", "", "", "09:01:00",
         'Quality = Good\n+ Motion\nnotes = "blurred <b>\\n第二行"'],
        ["", "", "", "09:02:00", ""],
        ["", "", "", "09:03:00",
         'Quality: Good → Fair\nscores.2: 3 → null\n- Motion\nnotes: "a" → ""'],
        ["2026-12-22 23:59:00", "2026-12-23 01:00:05", "1:01:05", "", ""],
    ]
    for name, title in (("zh_CN", "评分日志 · SUB001 · AnatQC · r1"),
                        ("en", "Rating history · SUB001 · AnatQC · r1")):
        dialog = QtRatingHistoryDialog(language=_language(name))
        qtbot.addWidget(dialog)
        dialog.show_history("SUB001", "AnatQC", "r1", history)
        assert _rows(dialog) == expected
        assert dialog.windowTitle() == title
        table = dialog.table
        assert [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())] == [
            "enter", "leave", "duration", "save", "changes",
        ]
        dialog.show_history("SUB002", "AnatQC", "r1", [])
        assert _rows(dialog) == []


def test_three_buttons_at_the_bottom_and_none_of_them_in_the_column(qtbot, tmp_path) -> None:
    controller = QtQcControllerWindow(_workflow(tmp_path), language=_language("zh_CN"))
    qtbot.addWidget(controller)
    controller.show()
    qtbot.waitExposed(controller)
    buttons = [controller.journal_button, controller.history_button, controller.debug_button]
    assert [button.text() for button in buttons] == ["工作日志", "评分日志", "调试"]
    strip = controller.command_output_panel.header_widget
    assert all(button.parent() is strip and button.isVisible() for button in buttons)
    assert buttons[0].x() < buttons[1].x() < buttons[2].x()
    assert "工作日志" not in [x.text() for x in controller.workspace.action_controls]
    controller.language.set_language("en")
    assert [button.text() for button in buttons] == ["Journal", "Rating history", "Debug"]
    controller.close()


def test_the_window_opened_at_the_bottom_follows_the_rating(qtbot, tmp_path) -> None:
    controller = QtQcControllerWindow(_workflow(tmp_path), language=_language("zh_CN"))
    qtbot.addWidget(controller)
    controller.show()
    window = controller.workspace
    qtbot.mouseClick(controller.history_button, Qt.MouseButton.LeftButton)
    dialog = window.history_dialog
    assert dialog.isVisible() and _rows(dialog) == []  # not rated yet: nothing
    window.score_buttons["1"]["Good"].click()
    window._save()
    assert [row[4] for row in _rows(dialog)] == ["Quality = Good"]
    window._navigate_visible(1)
    assert "SUB002" in dialog.windowTitle() and _rows(dialog) == []
    window._navigate_visible(-1)
    assert [row[4] for row in _rows(dialog)] == ["Quality = Good"]

    # Opened for another row, it stays there.
    window.show_rating_history("SUB002")
    window.score_buttons["1"]["Fair"].click()
    window._save()
    assert window.history_dialog is dialog and "SUB002" in dialog.windowTitle()
    controller.close()
    assert not dialog.isVisible()


def test_the_queue_row_menu_opens_the_history_of_that_row(qtbot, tmp_path) -> None:
    window = _window(qtbot, tmp_path)
    window.score_buttons["1"]["Good"].click()
    window._save_next()
    window.set_row_context_actions(
        lambda identity: QcRowContext(easyqcid=identity, modules=(), records=()),
        lambda *_args: None,
        lambda *_args: None,
    )
    window.show()
    qtbot.waitExposed(window)
    window._open_queue_context_menu(
        window.queue_table.visualRect(window.queue_model.index(0, 1)).center()
    )
    menu = window.active_row_context_menu
    assert menu.history_action.text() == "评分日志" and menu.history_menu is None
    menu.history_action.trigger()
    dialog = window.history_dialog
    assert dialog.windowTitle() == "评分日志 · SUB001 · AnatQC · rater1"
    assert [row[4] for row in _rows(dialog)] == ["Quality = Good"]
    assert dialog.windowModality() == Qt.WindowModality.NonModal
    menu.close()
    dialog.close()


def test_a_history_that_cannot_be_read_says_why(qtbot, tmp_path) -> None:
    window = _window(qtbot, tmp_path)
    window.score_buttons["1"]["Good"].click()
    window._save_next()
    (_rating_dir(tmp_path) / "AnatQC-rater1-SUB001.json").write_text("{", encoding="utf-8")
    window.show_rating_history("SUB001")
    assert "SUB001" in window.error_text
    assert not window.history_dialog.isVisible()


def test_the_list_and_the_results_open_the_history_of_each_rating(qtbot, tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE", second_module=True)
    project = services.configuration_service.current_project
    for name, rater, value in (("AnatQC", "rater1", "Good"), ("FuncQC", "rater2", "Fair")):
        session = QcWorkflowService(
            _module_payload(name=name, rater=rater),
            services.configuration_service.subjects(),
            rating_dir=project.rating_dir / name / rater,
            code_executor=services.code_executor,
        )
        session.set_score("1", value)
        session.save()
        session.close()
    get_or_create_language_controller().set_language("zh_CN")
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)

    def open_menu(workspace, row):
        view = workspace.pinned_view
        workspace._open_row_context_menu(
            view, view.visualRect(workspace.table_model.index(row, 0)).center()
        )
        return workspace.active_row_context_menu

    dialogs = []
    for workspace, key, value in (
        (window.table_workspace, ("SUB001", "AnatQC", "rater1"), "Good"),
        (window.results_workspace, ("SUB001", "FuncQC", "rater2"), "Fair"),
    ):
        menu = open_menu(workspace, 0)
        titles = [action.text() for action in menu.actions() if action.menu() is not None]
        assert titles.index("评分日志") == titles.index("已有质控记录") + 1
        assert set(menu.history_actions) == set(menu.record_actions)
        menu.history_actions[key].trigger()
        dialog = window.rating_history_dialog
        assert dialog.isVisible()
        assert dialog.windowTitle() == "评分日志 · " + " · ".join(key)
        assert [row[4].split(" = ")[1] for row in _rows(dialog)] == [value]
        dialogs.append(dialog)
        menu.close()
        assert not open_menu(workspace, 1).history_menu.isEnabled()  # not rated
        workspace.active_row_context_menu.close()
    assert dialogs[0] is dialogs[1]
    window.close()
    assert not dialogs[0].isVisible()
