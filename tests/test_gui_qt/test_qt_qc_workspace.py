from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
from shiboken6 import isValid
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QGroupBox,
    QHeaderView,
    QMainWindow,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSplitter,
    QTableView,
    QWidget,
)

from core.code_executor import CodeExecutor
from core.command_output import CommandOutputBatch, CommandOutputStatus
from core.qc_workflow_service import QcWorkflowService
from gui_qt import qc_workspace as qc_workspace_module
from gui_qt.i18n import LanguageController
from gui_qt.qc_workspace import QtQcWorkspace

# Captured before the autouse fixture replaces it with a recorder.
_REAL_START_COMMANDS = CodeExecutor.start_commands


class _FakeExecutor:
    def __init__(self) -> None:
        self.started = []
        self.close_calls = 0

    def render_command_plan(self, template, variables, **options):
        return template.format(**variables), {0: template.format(**variables)}

    def start_commands(
        self,
        commands,
        control=False,
        cwd=None,
        output_contexts=None,
        shell=None,
        shells=None,
    ):
        self.started.append((dict(commands), control, output_contexts, shell))
        return [object()]

    def command_output_since(self, after_sequence):
        return CommandOutputBatch(
            events=(),
            next_sequence=after_sequence,
            truncated=False,
            status=CommandOutputStatus(
                session_id="test-session",
                file_logging_enabled=False,
                session_log_path=None,
                warning_message=None,
            ),
        )

    def close_current_processes(self):
        self.close_calls += 1


def _module(*, rater="rater1", watch_mode=False):
    return {
        "name": "AnatQC",
        "label": "Anatomical quality",
        "rater": rater,
        "easyqcid": None,
        "watch_mode": watch_mode,
        "tags": {"1": {"label": "Motion", "value": False}},
        "scores": {
            "1": {
                "label": "Quality",
                "num": "Poor,Fair,Good",
                "num_": "Poor,Fair,Good",
                "value": None,
            }
        },
        "code": "freeview {image}",
        "interper": "shell",
        "control": True,
        "select_filter": None,
        "showing": True,
        "code_exe": None,
        "time": None,
        "notes": None,
        "button": {},
    }


def _rating_dir(tmp_path: Path) -> Path:
    return tmp_path / "RatingFiles" / "AnatQC" / "rater1"


def _workflow(
    tmp_path: Path,
    *,
    module=None,
    executor=None,
    subjects=None,
    initial_easyqcid=None,
    initial_read_only=False,
):
    return QcWorkflowService(
        module or _module(),
        subjects
        if subjects is not None
        else pd.DataFrame(
            {"easyqcid": ["SUB001", "SUB002"], "image": ["one.nii", "two.nii"]}
        ),
        rating_dir=_rating_dir(tmp_path),
        code_executor=executor or _FakeExecutor(),
        initial_easyqcid=initial_easyqcid,
        initial_read_only=initial_read_only,
    )


def _controller_class():
    controller_class = getattr(qc_workspace_module, "QtQcControllerWindow", None)
    assert controller_class is not None, "compact top-level QC controller is missing"
    return controller_class


def test_compact_qc_controller_is_top_level_with_exact_table_and_action_order(
    qtbot,
    tmp_path,
) -> None:
    controller = _controller_class()(_workflow(tmp_path))
    qtbot.addWidget(controller)
    controller.resize(640, 760)
    controller.show()
    workspace = controller.workspace

    assert isinstance(controller, QMainWindow)
    assert controller.isWindow()
    assert controller.parent() is None
    assert controller.windowTitle() == "EasyQC · AnatQC · rater1 · SUB001[*]"
    # Workspace above, one command status line below (never a splitter).
    central = controller.centralWidget()
    assert central.layout().itemAt(0).widget() is workspace
    assert central.layout().itemAt(1).widget() is controller.command_output_panel
    assert controller.command_output_panel.status_only
    assert not controller.command_output_panel.toggle_button.isVisible()
    assert controller.debug_button.isVisible()
    assert controller.debug_button.text() == "调试"
    assert not controller.command_output_panel.expanded
    assert controller.command_output_panel.body_widget.isHidden()
    assert controller.command_output_panel.header_widget.isVisible()
    assert isinstance(workspace.queue_table, QTableView)
    assert workspace.queue_table.model() is workspace.queue_model
    assert [
        workspace.queue_model.headerData(column, Qt.Horizontal, Qt.DisplayRole)
        for column in range(workspace.queue_model.columnCount())
    ] == ["序号", "easyqcid", "评分", "标签"]
    assert workspace.queue_table.editTriggers() == QAbstractItemView.NoEditTriggers
    assert workspace.queue_table.selectionBehavior() == QAbstractItemView.SelectItems
    assert workspace.queue_table.verticalScrollBarPolicy() == Qt.ScrollBarAlwaysOn
    assert [control.text() for control in workspace.action_controls] == [
        "只读",
        "上一个",
        "下一个",
        "保存",
        "保存并下一个",
    ]
    assert isinstance(workspace.action_controls[0], QCheckBox)
    assert all(
        isinstance(control, QPushButton) for control in workspace.action_controls[1:]
    )
    for removed_name in (
        "module_label",
        "subject_label",
        "viewer_button",
        "watch_badge",
        "discard_button",
    ):
        assert not hasattr(workspace, removed_name)


def test_score_choices_are_native_exclusive_rectangular_push_buttons(
    qtbot,
    tmp_path,
) -> None:
    workspace = QtQcWorkspace(_workflow(tmp_path))
    qtbot.addWidget(workspace)
    workspace.show()

    buttons = workspace.score_buttons["1"]
    legacy_button = workspace._legacy_score_buttons["1"]
    group = workspace._score_groups["1"]

    assert tuple(buttons) == (None, "Poor", "Fair", "Good")
    assert all(isinstance(button, QPushButton) for button in buttons.values())
    assert isinstance(legacy_button, QPushButton)
    assert all(button.isCheckable() for button in (*buttons.values(), legacy_button))
    assert group.exclusive()
    assert set(group.buttons()) == {*buttons.values(), legacy_button}
    assert group.checkedButton() is buttons[None]
    assert [value for value, button in buttons.items() if button.isChecked()] == [None]
    assert workspace.findChildren(QRadioButton) == []
    assert all(
        button.styleSheet() == "" and button.icon().isNull()
        for button in (*buttons.values(), legacy_button)
    )


def test_score_choice_mouse_and_space_activation_update_exactly_one_draft(
    qtbot,
    tmp_path,
) -> None:
    workflow = _workflow(tmp_path)
    workspace = QtQcWorkspace(workflow)
    qtbot.addWidget(workspace)
    workspace.show()
    workspace.activateWindow()
    states = []
    workspace.draftStateChanged.connect(states.append)
    buttons = workspace.score_buttons["1"]

    qtbot.mousePress(buttons["Good"], Qt.LeftButton)
    assert buttons["Good"].isDown()
    qtbot.mouseRelease(buttons["Good"], Qt.LeftButton)

    assert not buttons["Good"].isDown()
    assert workflow.current_module.scores["1"].value == "Good"
    assert [value for value, button in buttons.items() if button.isChecked()] == [
        "Good"
    ]
    assert states[-1] is True

    buttons["Fair"].setFocus()
    qtbot.waitUntil(buttons["Fair"].hasFocus)
    qtbot.keyClick(buttons["Fair"], Qt.Key.Key_Space)

    assert buttons["Fair"].hasFocus()
    assert buttons["Fair"].accessibleName() == "Quality: Fair"
    assert workflow.current_module.scores["1"].value == "Fair"
    assert [value for value, button in buttons.items() if button.isChecked()] == [
        "Fair"
    ]
    assert not buttons["Good"].isChecked()
    assert states[-1] is True


def test_qc_controller_switches_language_without_losing_unsaved_rating(
    qtbot,
    tmp_path,
) -> None:
    language = LanguageController(
        settings=QSettings(str(tmp_path / "qc-language.ini"), QSettings.IniFormat)
    )
    controller = _controller_class()(_workflow(tmp_path), language=language)
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace
    qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    workspace.notes_edit.setPlainText("keep this draft")

    language.set_language("en")

    try:
        assert [
            workspace.queue_model.headerData(column, Qt.Horizontal, Qt.DisplayRole)
            for column in range(workspace.queue_model.columnCount())
        ] == ["No.", "easyqcid", "Rating", "Tags"]
        assert [control.text() for control in workspace.action_controls] == [
            "Read only",
            "Previous",
            "Next",
            "Save",
            "Save and next",
        ]
        assert workspace.workflow.current_module.scores["1"].value == "Good"
        assert workspace.notes_edit.toPlainText() == "keep this draft"
        assert workspace.workflow.dirty
        assert workspace.score_buttons["1"]["Good"].isChecked()
        assert controller.command_output_panel.title_label.text() == "Command output"
        assert controller.command_output_panel.toggle_button.text() == "Expand"
        assert controller.command_output_panel.running_label.text() == "Running 0"
        accessibility_texts = {
            text
            for widget in (controller, *controller.findChildren(QWidget))
            for text in (widget.accessibleName(), widget.toolTip())
            if text
        }
        assert {
            text
            for text in accessibility_texts
            if any("\u3400" <= char <= "\u9fff" for char in text)
        } == set()
    finally:
        workspace.workflow.discard_changes()


def test_qc_language_switch_preserves_user_defined_chinese_rating_and_tag_text(
    qtbot,
    tmp_path,
) -> None:
    module = _module()
    module["scores"]["1"]["label"] = "质控模块"
    module["scores"]["1"]["num"] = "常量设置,质控结果"
    module["scores"]["1"]["num_"] = "常量设置,质控结果"
    module["tags"]["1"]["label"] = "项目选择"
    language = LanguageController(
        settings=QSettings(str(tmp_path / "qc-user-text-language.ini"), QSettings.IniFormat)
    )
    controller = _controller_class()(
        _workflow(tmp_path, module=module),
        language=language,
    )
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace

    language.set_language("en")

    score_button = workspace.score_buttons["1"]["常量设置"]
    assert score_button.parentWidget().title() == "质控模块"
    assert score_button.text() == "常量设置"
    assert workspace.score_buttons["1"]["质控结果"].text() == "质控结果"
    assert workspace.tag_boxes["1"].text() == "项目选择"
    assert workspace.save_next_button.text() == "Save and next"


def test_qc_queue_model_keeps_100k_prepared_queue_rows_virtual_without_local_filter(
    qtbot,
    tmp_path,
) -> None:
    identities = [f"QC-{index:06d}" for index in range(100_000)]
    workflow = _workflow(
        tmp_path,
        initial_easyqcid=identities[-1],
        subjects=pd.DataFrame(
            {
                "easyqcid": identities,
                "image": [f"image-{index}.nii" for index in range(100_000)],
            }
        ),
    )
    model_class = getattr(qc_workspace_module, "QtQcQueueModel", None)
    assert model_class is not None
    model = model_class(workflow)

    assert model.rowCount() == 100_000
    assert not hasattr(model, "_visible_positions")
    assert model.data(model.index(99_999, 1), Qt.DisplayRole) == "QC-099999"
    assert model.identity_at(99_999) == "QC-099999"
    assert not hasattr(model, "set_filter")
    model.visible_row_for = lambda _identity: (_ for _ in ()).throw(
        AssertionError("current-row hot path used linear fallback")
    )
    assert model.current_visible_row() == 99_999
    assert model.neighbor_identity("QC-099999", -1) == "QC-099998"
    model.refresh_identity("QC-099999")


def test_queue_double_click_and_previous_stay_inside_prepared_workflow_queue(
    qtbot,
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    subjects = pd.DataFrame(
        {
            "easyqcid": ["B-001", "B-002"],
            "image": ["b1.nii", "b2.nii"],
        }
    )
    controller = _controller_class()(
        _workflow(tmp_path, executor=executor, subjects=subjects)
    )
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace

    workspace.queue_table.doubleClicked.emit(workspace.queue_model.index(1, 1))

    assert workspace.workflow.current_easyqcid == "B-002"
    assert executor.started[-1][0] == {0: "freeview b2.nii"}

    assert workspace.queue_model.rowCount() == 2
    assert [
        workspace.queue_model.data(
            workspace.queue_model.index(row, 1),
            Qt.DisplayRole,
        )
        for row in range(2)
    ] == ["B-001", "B-002"]
    qtbot.mouseClick(workspace.previous_button, Qt.LeftButton)
    assert workspace.workflow.current_easyqcid == "B-001"
    assert executor.started[-1][0] == {0: "freeview b1.nii"}


def test_switching_cases_auto_saves_dirty_draft(
    qtbot,
    tmp_path,
) -> None:
    """队列双击/上一例下一例切换时自动保存当前草稿再跳转，不再被
    未保存草稿拦住；保存失败则停在原条目。"""
    executor = _FakeExecutor()
    rating_dir = _rating_dir(tmp_path)
    subjects = pd.DataFrame(
        {
            "easyqcid": ["B-001", "B-002"],
            "image": ["b1.nii", "b2.nii"],
        }
    )
    controller = _controller_class()(
        _workflow(tmp_path, executor=executor, subjects=subjects)
    )
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace

    qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    assert workspace.workflow.dirty

    workspace.queue_table.doubleClicked.emit(workspace.queue_model.index(1, 1))

    assert workspace.workflow.current_easyqcid == "B-002"
    assert not workspace.workflow.dirty
    saved = sorted(path.name for path in rating_dir.glob("*.json"))
    assert saved == ["AnatQC-rater1-B-001.json"]
    assert executor.started[-1][0] == {0: "freeview b2.nii"}

    # 上一例回去：B-002 未改动（干净）直接切换，不产生新评分文件
    qtbot.mouseClick(workspace.previous_button, Qt.LeftButton)
    assert workspace.workflow.current_easyqcid == "B-001"
    assert len(list(rating_dir.glob("*.json"))) == 1


def test_qc_window_has_no_list_filter(qtbot, tmp_path) -> None:
    """The module list filter is set on the QC module page, not in QC windows."""

    controller = _controller_class()(_workflow(tmp_path))
    qtbot.addWidget(controller)
    workspace = controller.workspace
    assert not hasattr(workspace, "filter_button")
    assert not hasattr(workspace, "filterRequested")
    texts = {button.text() for button in workspace.findChildren(QPushButton)}
    assert "筛选名单" not in texts
    shortcuts = {
        action.shortcut().toString() for action in workspace.findChildren(QAction)
    }
    assert "Ctrl+F" not in shortcuts


def test_prepared_queue_save_next_stays_inside_workflow_identities(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    executor = _FakeExecutor()
    subjects = pd.DataFrame(
        {
            "easyqcid": ["B-001", "B-002"],
            "image": ["b1.nii", "b2.nii"],
        }
    )
    controller = _controller_class()(
        _workflow(tmp_path, executor=executor, subjects=subjects)
    )
    qtbot.addWidget(controller)
    workspace = controller.workspace
    assert workspace.workflow.current_easyqcid == "B-001"
    qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(workspace.save_next_button, Qt.LeftButton)

    assert workspace.workflow.current_easyqcid == "B-002"
    assert list(_rating_dir(tmp_path).glob("AnatQC-rater1-B-001.json"))
    assert executor.started[-1][0] == {0: "freeview b2.nii"}

    qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    monkeypatch.setattr(
        workspace.workflow,
        "save",
        lambda **_options: (_ for _ in ()).throw(OSError("disk unavailable")),
    )
    qtbot.mouseClick(workspace.save_button, Qt.LeftButton)
    assert workspace.workflow.current_easyqcid == "B-002"
    assert "disk unavailable" in workspace.error_text


def test_manual_and_core_read_only_use_the_single_top_control_but_keep_viewer(
    qtbot,
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    controller = _controller_class()(_workflow(tmp_path, executor=executor))
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace

    workspace.read_only_box.click()
    assert workspace.read_only_box.isChecked()
    assert not workspace.score_buttons["1"]["Good"].isEnabled()
    assert not workspace.tag_boxes["1"].isEnabled()
    assert workspace.notes_edit.isReadOnly()
    assert not workspace.save_button.isEnabled()
    workspace.queue_table.doubleClicked.emit(workspace.queue_model.index(0, 1))
    assert executor.started

    workspace.read_only_box.click()
    assert not workspace.read_only_box.isChecked()
    assert workspace.score_buttons["1"]["Good"].isEnabled()

    workspace.set_filter_busy(True)
    assert not workspace.score_buttons["1"]["Good"].isEnabled()
    assert workspace.queue_table.isEnabled()
    assert not workspace.next_button.isEnabled()
    workspace.set_filter_busy(False)
    assert workspace.score_buttons["1"]["Good"].isEnabled()
    assert workspace.next_button.isEnabled()

    forced = _controller_class()(_workflow(tmp_path, module=_module(rater=None)))
    qtbot.addWidget(forced)
    assert forced.workspace.read_only_box.isChecked()
    assert not forced.workspace.read_only_box.isEnabled()
    assert len(
        [
            box
            for box in forced.workspace.findChildren(QCheckBox)
            if box.text() == "只读"
        ]
    ) == 1


def test_initial_history_read_only_can_be_cleared_then_edited_and_saved(
    qtbot,
    tmp_path,
) -> None:
    controller = _controller_class()(
        _workflow(tmp_path, initial_read_only=True)
    )
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace

    assert workspace.read_only_box.isChecked()
    assert workspace.read_only_box.isEnabled()
    assert not workspace.workflow.watch_mode
    assert not workspace.score_buttons["1"]["Good"].isEnabled()
    assert not workspace.tag_boxes["1"].isEnabled()
    assert workspace.notes_edit.isReadOnly()
    assert not workspace.save_button.isEnabled()

    workspace.read_only_box.click()
    qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(workspace.tag_boxes["1"], Qt.LeftButton)
    workspace.notes_edit.setPlainText("edited historical note")
    qtbot.mouseClick(workspace.save_button, Qt.LeftButton)

    assert not workspace.read_only_box.isChecked()
    assert workspace.score_buttons["1"]["Good"].isEnabled()
    assert workspace.workflow.current_module.scores["1"].value == "Good"
    assert workspace.workflow.current_module.tags["1"].value is True
    assert workspace.workflow.current_module.notes == "edited historical note"
    assert list(_rating_dir(tmp_path).glob("AnatQC-rater1-SUB001.json"))


def test_dirty_controller_close_rejects_without_cleanup_then_accepts_once(
    qtbot,
    tmp_path,
    qc_draft_question,
) -> None:
    executor = _FakeExecutor()
    controller = _controller_class()(_workflow(tmp_path, executor=executor))
    qtbot.addWidget(controller)
    controller.show()
    panel_timer = controller.command_output_panel.timer
    panel_timer.setInterval(60_000)
    qtbot.mouseClick(
        controller.workspace.score_buttons["1"]["Good"],
        Qt.LeftButton,
    )
    qc_draft_question.answer = "cancel"

    assert not controller.close()
    assert controller.isVisible()
    assert controller.workspace.workflow.dirty
    assert executor.close_calls == 0
    assert panel_timer.isActive()

    qc_draft_question.answer = "discard"
    assert controller.close()
    assert not panel_timer.isActive()
    assert not isValid(controller) or not controller.isVisible()
    assert executor.close_calls == 1


def test_qc_status_line_never_expands_and_opens_the_session_debugger(
    qtbot,
    tmp_path,
) -> None:
    settings = QSettings(str(tmp_path / "qc-layout.ini"), QSettings.IniFormat)
    executor = _FakeExecutor()
    controller = _controller_class()(
        _workflow(tmp_path, executor=executor), settings=settings
    )
    qtbot.addWidget(controller)
    controller.resize(640, 760)
    controller.show()
    panel = controller.command_output_panel

    panel.set_expanded(True)
    assert not panel.expanded
    assert panel.body_widget.isHidden()
    assert panel.height() <= panel.header_widget.sizeHint().height() + 2

    # Clicking the status line, the Debug button or Ctrl+Shift+D opens one
    # debugger bound to this session, on the current entry.
    qtbot.mouseClick(panel.header_widget, Qt.LeftButton)
    dialog = controller.command_debug_dialog
    assert dialog is not None and dialog.isVisible()
    assert dialog.runner.workflow is controller.workflow
    assert dialog.current_entry_id() == "SUB001"
    assert dialog.source_combo.currentText() == "本窗口的质控队列（2 条）"
    qtbot.mouseClick(controller.debug_button, Qt.LeftButton)
    controller.debug_action.trigger()
    assert controller.command_debug_dialog is dialog
    assert dialog.output_panel is not None
    assert dialog.output_panel._query_provider is controller.workflow
    assert settings.allKeys() == []

    # Closing the QC window closes its debugger.
    assert controller.close()
    assert controller.command_debug_dialog is None


def test_viewer_launch_never_changes_output_panel_state_or_settings(
    qtbot,
    tmp_path,
) -> None:
    settings = QSettings(str(tmp_path / "qc-launch.ini"), QSettings.IniFormat)
    settings.setValue("qc/command_output_expanded", False)
    settings.setValue("qc/command_output_height", 210)
    executor = _FakeExecutor()
    controller = _controller_class()(
        _workflow(tmp_path, executor=executor),
        settings=settings,
    )
    qtbot.addWidget(controller)
    controller.show()
    panel = controller.command_output_panel
    before = {
        key: settings.value(key)
        for key in (
            "qc/command_output_expanded",
            "qc/command_output_height",
        )
    }

    controller.workspace.queue_table.doubleClicked.emit(
        controller.workspace.queue_model.index(0, 1)
    )

    assert executor.started
    assert not panel.expanded
    assert panel.timer.isActive()
    assert {
        key: settings.value(key)
        for key in (
            "qc/command_output_expanded",
            "qc/command_output_height",
        )
    } == before


def test_filter_busy_rejected_close_keeps_output_polling_active(
    qtbot,
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    controller = _controller_class()(_workflow(tmp_path, executor=executor))
    qtbot.addWidget(controller)
    controller.show()
    controller.command_output_panel.timer.setInterval(60_000)
    controller.workspace.set_filter_busy(True)

    assert not controller.close()
    assert controller.isVisible()
    assert controller.command_output_panel.timer.isActive()
    assert executor.close_calls == 0

    controller.workspace.set_filter_busy(False)
    assert controller.close()


def test_qt_qc_editor_saves_full_draft_then_advances(qtbot, tmp_path) -> None:
    workflow = _workflow(tmp_path)
    workspace = QtQcWorkspace(workflow)
    qtbot.addWidget(workspace)
    workspace.show()

    qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(workspace.tag_boxes["1"], Qt.LeftButton)
    workspace.notes_edit.setPlainText("Looks good")
    qtbot.mouseClick(workspace.save_next_button, Qt.LeftButton)

    assert workflow.current_easyqcid == "SUB002"
    assert list(_rating_dir(tmp_path).glob("AnatQC-rater1-SUB001.json"))
    assert workspace.queue_model.current_visible_row() == 1
    assert workspace.queue_table.currentIndex().row() == 1
    assert workspace.score_buttons["1"][None].isChecked()
    assert sum(
        button.isChecked() for button in workspace.score_buttons["1"].values()
    ) == 1
    assert workspace.error_text == ""


def test_qt_failed_save_stays_on_current_subject_and_shows_error(qtbot, tmp_path, monkeypatch) -> None:
    workflow = _workflow(tmp_path)
    workspace = QtQcWorkspace(workflow)
    qtbot.addWidget(workspace)
    qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)

    def fail(**_options):
        raise OSError("disk unavailable")

    monkeypatch.setattr(workflow, "save", fail)
    qtbot.mouseClick(workspace.save_next_button, Qt.LeftButton)

    assert workflow.current_easyqcid == "SUB001"
    assert workflow.dirty
    assert workspace.score_buttons["1"]["Good"].isChecked()
    assert "disk unavailable" in workspace.error_text


def test_qt_watch_mode_disables_edits_and_save_but_keeps_viewer(qtbot, tmp_path) -> None:
    executor = _FakeExecutor()
    workflow = _workflow(
        tmp_path,
        module=_module(rater=None),
        executor=executor,
    )
    workspace = QtQcWorkspace(workflow)
    qtbot.addWidget(workspace)

    assert not workspace.score_buttons["1"]["Good"].isEnabled()
    assert not workspace.tag_boxes["1"].isEnabled()
    assert workspace.notes_edit.isReadOnly()
    assert not workspace.save_button.isEnabled()
    assert workspace.read_only_box.isChecked()
    assert not workspace.read_only_box.isEnabled()
    assert "未填写质控员" in workspace.read_only_box.toolTip()

    workspace.queue_table.doubleClicked.emit(workspace.queue_model.index(0, 1))
    assert executor.started


def test_qt_qc_workspace_resizes_with_long_text_and_keyboard_actions(
    qtbot,
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    module = _module(rater=None)
    module["label"] = "解剖质量控制模块_长中文标签_" + "质量" * 24
    module["scores"]["1"]["label"] = "图像质量评分_" + "非常长" * 18
    module["tags"]["1"]["label"] = "需要人工复核的长标签_" + "复核" * 18
    subjects = pd.DataFrame(
        {
            "easyqcid": ["SUBJECT_" + "A" * 20, "SUBJECT_" + "B" * 20],
            "image": [
                "/含 空格/中文路径/" + "深层目录/" * 12 + "one.nii",
                "/含 空格/中文路径/" + "深层目录/" * 12 + "two.nii",
            ],
        }
    )
    controller = _controller_class()(
        _workflow(
            tmp_path,
            module=module,
            executor=executor,
            subjects=subjects,
        )
    )
    qtbot.addWidget(controller)
    controller.resize(640, 560)
    controller.show()
    controller.activateWindow()
    workspace = controller.workspace

    editor_scroll = workspace.findChild(QScrollArea, "qcEditorScroll")
    assert editor_scroll is workspace.editor_scroll
    assert editor_scroll.widgetResizable()
    assert workspace.queue_table.maximumWidth() == QWidget().maximumWidth()
    assert workspace.queue_table.model().rowCount() == 2
    assert workspace.queue_table.model().data(
        workspace.queue_table.model().index(0, 1),
        Qt.DisplayRole,
    ) == subjects.iloc[0]["easyqcid"]

    actions = (
        workspace.previous_action,
        workspace.next_action,
        workspace.save_action,
        workspace.save_next_action,
    )
    assert all(action.shortcut().toString() for action in actions)
    assert not workspace.save_action.isEnabled()
    assert not workspace.save_next_action.isEnabled()
    before = list(_rating_dir(tmp_path).glob("*.json"))
    workspace.notes_edit.setFocus()
    qtbot.waitUntil(workspace.notes_edit.hasFocus)
    qtbot.keyClick(
        workspace.notes_edit,
        Qt.Key.Key_S,
        Qt.KeyboardModifier.ControlModifier,
    )
    assert list(_rating_dir(tmp_path).glob("*.json")) == before
    workspace.queue_table.doubleClicked.emit(workspace.queue_model.index(0, 1))
    assert executor.started
    assert all(control.isVisible() for control in workspace.action_controls)
    assert controller.minimumSizeHint().width() <= 640


def test_qc_layout_reserves_eight_rows_and_gives_added_height_to_queue(
    qtbot,
    tmp_path,
) -> None:
    subjects = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:03d}" for index in range(12)],
            "image": [f"{index}.nii" for index in range(12)],
        }
    )
    controller = _controller_class()(
        _workflow(tmp_path, subjects=subjects)
    )
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace
    qtbot.wait(0)

    row_height = workspace.queue_table.verticalHeader().defaultSectionSize()
    required_table_height = (
        workspace.queue_table.horizontalHeader().height()
        + row_height * 8
        + 2 * workspace.queue_table.frameWidth()
    )
    assert workspace.queue_table.minimumHeight() >= required_table_height

    action_layout = workspace.action_column.layout()
    occupied_height = sum(
        control.height() for control in workspace.action_controls
    ) + action_layout.spacing() * (len(workspace.action_controls) - 1)
    assert all(
        control.minimumHeight() >= row_height
        for control in workspace.action_controls
    )
    assert abs(occupied_height - workspace.action_column.contentsRect().height()) <= 2
    assert abs(workspace.action_column.height() - workspace.queue_table.height()) <= 2

    initial_table_height = workspace.queue_table.height()
    initial_editor_height = workspace.editor_scroll.height()
    controller.resize(controller.width(), controller.height() + 160)
    qtbot.wait(0)

    assert workspace.queue_table.height() > initial_table_height
    assert workspace.queue_table.height() - initial_table_height >= (
        workspace.editor_scroll.height() - initial_editor_height
    )


def test_score_growth_raises_height_and_tags_use_one_scrollable_row(
    qtbot,
    tmp_path,
) -> None:
    simple = _controller_class()(_workflow(tmp_path / "simple"))
    qtbot.addWidget(simple)
    simple.show()

    rich_module = _module()
    rich_module["scores"] = {
        str(index): {
            "label": f"Score {index}",
            "num": "Poor,Fair,Good",
            "num_": "Poor,Fair,Good",
            "value": None,
        }
        for index in range(1, 7)
    }
    rich_module["tags"] = {
        str(index): {"label": f"Tag {index}", "value": False}
        for index in range(1, 13)
    }
    rich = _controller_class()(
        _workflow(tmp_path / "rich", module=rich_module)
    )
    qtbot.addWidget(rich)
    rich.show()
    qtbot.wait(0)

    assert (
        rich.workspace.editor_scroll.widget().sizeHint().height()
        > simple.workspace.editor_scroll.widget().sizeHint().height()
    )
    assert rich.height() > simple.height()
    assert rich.height() <= rich.screen().availableGeometry().height()
    tag_centers = {
        checkbox.mapTo(
            rich.workspace.tags_scroll.widget(),
            checkbox.rect().center(),
        ).y()
        for checkbox in rich.workspace.tag_boxes.values()
    }
    assert tag_centers == {next(iter(tag_centers))}
    assert (
        rich.workspace.tags_scroll.verticalScrollBarPolicy()
        == Qt.ScrollBarAlwaysOff
    )
    assert (
        rich.workspace.tags_scroll.horizontalScrollBarPolicy()
        == Qt.ScrollBarAsNeeded
    )
    assert (
        rich.workspace.tags_scroll.widget().minimumWidth()
        > rich.workspace.tags_scroll.viewport().width()
    )

    rich.resize(rich.width(), 560)
    qtbot.wait(0)
    notes_group = rich.workspace.findChild(QGroupBox, "notesGroup")
    assert notes_group is not None
    assert rich.workspace.editor_scroll.verticalScrollBar().maximum() > 0
    rich.workspace.editor_scroll.ensureWidgetVisible(notes_group)
    assert rich.workspace.editor_scroll.verticalScrollBar().value() > 0


def test_qt_schema_drift_shows_reused_legacy_score_then_restores_editing(
    qtbot,
    tmp_path,
) -> None:
    target = _rating_dir(tmp_path)
    target.mkdir(parents=True)
    saved = _module()
    saved.update({"easyqcid": "SUB001", "rater": "rater1"})
    saved["schema_version"] = 3
    saved["scores"]["1"]["num_"] = "Reject,Accept"
    saved["scores"]["1"]["value"] = "Accept"
    (target / "AnatQC-rater1-SUB001.json").write_text(
        json.dumps(saved), encoding="utf-8"
    )

    workflow = _workflow(tmp_path)
    workspace = QtQcWorkspace(workflow)
    qtbot.addWidget(workspace)
    workspace.show()

    legacy_button = workspace._legacy_score_buttons["1"]
    assert isinstance(legacy_button, QPushButton)
    assert legacy_button.isCheckable()
    assert legacy_button.isVisible()
    assert legacy_button.isChecked()
    assert workspace._score_groups["1"].checkedButton() is legacy_button
    assert not legacy_button.isEnabled()
    assert legacy_button.text() == "Accept（旧评分值，不在当前选项中）"
    assert "Quality" in legacy_button.accessibleName()
    assert "Accept" in legacy_button.accessibleName()
    assert not workspace.score_buttons["1"][None].isChecked()
    assert "schema" in workspace.read_only_box.toolTip().lower()
    assert not workspace.score_buttons["1"]["Good"].isEnabled()
    assert not workspace.tag_boxes["1"].isEnabled()
    assert workspace.notes_edit.isReadOnly()
    assert not workspace.save_button.isEnabled()
    assert not workspace.save_next_button.isEnabled()
    assert workspace.queue_table.isEnabled()
    assert workspace.next_button.isEnabled()

    qtbot.mouseClick(workspace.next_button, Qt.LeftButton)

    assert workspace._legacy_score_buttons["1"] is legacy_button
    assert legacy_button.isHidden()
    assert workspace.score_buttons["1"][None].isChecked()
    assert workspace._score_groups["1"].checkedButton() is (
        workspace.score_buttons["1"][None]
    )
    assert workspace.score_buttons["1"]["Good"].isEnabled()
    assert workspace.tag_boxes["1"].isEnabled()
    assert not workspace.notes_edit.isReadOnly()
    assert workspace.save_button.isEnabled()
    assert workspace.queue_table.isEnabled()
    assert not workspace.read_only_box.isChecked()


def test_qt_module_watch_survives_schema_case_navigation(qtbot, tmp_path) -> None:
    target = _rating_dir(tmp_path)
    target.mkdir(parents=True)
    saved = _module(watch_mode=True)
    saved.update({"easyqcid": "SUB001", "rater": "rater1"})
    saved["schema_version"] = 3
    saved["scores"]["1"]["num_"] = "Reject,Accept"
    saved["scores"]["1"]["value"] = "Accept"
    (target / "AnatQC-rater1-SUB001.json").write_text(
        json.dumps(saved), encoding="utf-8"
    )

    workflow = _workflow(tmp_path, module=_module(watch_mode=True))
    workspace = QtQcWorkspace(workflow)
    qtbot.addWidget(workspace)
    workspace.show()

    legacy_button = workspace._legacy_score_buttons["1"]
    assert legacy_button.isVisible()
    assert "仅查看" in workspace.read_only_box.toolTip()
    assert "schema" in workspace.read_only_box.toolTip().lower()

    qtbot.mouseClick(workspace.next_button, Qt.LeftButton)

    assert workspace._legacy_score_buttons["1"] is legacy_button
    assert legacy_button.isHidden()
    assert workspace.score_buttons["1"][None].isChecked()
    assert "仅查看" in workspace.read_only_box.toolTip()
    assert "schema" not in workspace.read_only_box.toolTip().lower()
    assert not workspace.score_buttons["1"]["Good"].isEnabled()
    assert not workspace.tag_boxes["1"].isEnabled()
    assert workspace.notes_edit.isReadOnly()
    assert not workspace.save_button.isEnabled()
    assert workspace.queue_table.isEnabled()


def test_qt_qc_workspace_close_cleans_viewer_processes(qtbot, tmp_path) -> None:
    executor = _FakeExecutor()
    workflow = _workflow(tmp_path, executor=executor)
    workspace = QtQcWorkspace(workflow)
    qtbot.addWidget(workspace)

    workspace.close()

    assert executor.close_calls == 1


def test_qt_qc_save_emits_clean_draft_without_a_visible_discard_control(
    qtbot,
    tmp_path,
) -> None:
    workflow = _workflow(tmp_path)
    workspace = QtQcWorkspace(workflow)
    qtbot.addWidget(workspace)
    states = []
    workspace.draftStateChanged.connect(states.append)

    qtbot.mouseClick(workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    assert workflow.dirty
    assert not hasattr(workspace, "discard_button")
    qtbot.mouseClick(workspace.save_button, Qt.LeftButton)

    assert not workflow.dirty
    assert workflow.current_module.scores["1"].value == "Good"
    assert workspace.score_buttons["1"]["Good"].isChecked()
    assert sum(
        button.isChecked() for button in workspace.score_buttons["1"].values()
    ) == 1
    assert states[-1] is False


def test_journal_button_shortcut_and_row_menu_request_an_entry(qtbot, tmp_path) -> None:
    from gui_qt.qc_row_context_menu import QcRowContextMenu
    from models.qc_row_context import QcRowContext

    controller = _controller_class()(_workflow(tmp_path))
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace
    requests: list[tuple[str, str]] = []
    workspace.journalRequested.connect(lambda identity, module: requests.append((identity, module)))

    # macOS shows the shortcut the native way (⌘J); elsewhere the compact portable form.
    shortcut = "⌘J" if sys.platform == "darwin" else "Ctrl+J"
    assert controller.journal_button.toolTip() == f"为当前条目写工作日志 · {shortcut}"
    qtbot.mouseClick(controller.journal_button, Qt.LeftButton)
    controller.journal_action.trigger()
    module_name = workspace.workflow.current_module.name
    assert requests == [("SUB001", module_name), ("SUB001", module_name)]

    workspace.set_row_context_actions(
        lambda identity: QcRowContext(easyqcid=identity, modules=(), records=()),
        lambda _identity, _entry: None,
        lambda _entry: None,
    )
    captured: list[QcRowContextMenu] = []
    workspace._show_queue_context_menu = lambda menu, _point: captured.append(menu)
    point = workspace.queue_table.visualRect(workspace.queue_model.index(1, 1)).center()
    workspace._open_queue_context_menu(point)
    (menu,) = captured
    assert menu.journal_action is not None and menu.journal_action.text() == "写工作日志…"
    menu.journal_action.trigger()
    assert requests[-1] == ("SUB002", module_name)


def _english(tmp_path: Path) -> LanguageController:
    return LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language="en",
    )


def test_double_clicking_the_current_item_reopens_its_viewer(qtbot, tmp_path) -> None:
    """No separate button; double-click reopens the viewer.

    Like moving to another item, the module's close-before-launch switch
    decides whether the earlier windows are closed first.
    """

    executor = _FakeExecutor()
    workspace = QtQcWorkspace(_workflow(tmp_path, executor=executor))
    qtbot.addWidget(workspace)
    assert not hasattr(workspace, "open_viewer_button")
    current = workspace.queue_model.index(0, 1)

    workspace.queue_table.doubleClicked.emit(current)
    workspace.queue_table.doubleClicked.emit(current)

    assert [started[0] for started in executor.started] == [
        {0: "freeview one.nii"},
        {0: "freeview one.nii"},
    ]
    # control=True: earlier viewers are closed before each reopen.
    assert executor.close_calls == 2
    assert workspace.workflow.current_easyqcid == "SUB001"
    assert workspace.error_label.isHidden()


def test_double_clicking_the_current_item_keeps_old_viewers_when_switch_is_off(
    qtbot,
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    module = _module()
    module["control"] = False
    workspace = QtQcWorkspace(_workflow(tmp_path, module=module, executor=executor))
    qtbot.addWidget(workspace)

    workspace.queue_table.doubleClicked.emit(workspace.queue_model.index(0, 1))

    assert len(executor.started) == 1
    assert executor.close_calls == 0


def test_module_without_viewer_command_opens_no_viewer_and_no_error(
    qtbot,
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    module = _module()
    module["code"] = ""
    workspace = QtQcWorkspace(_workflow(tmp_path, module=module, executor=executor))
    qtbot.addWidget(workspace)

    workspace.queue_table.doubleClicked.emit(workspace.queue_model.index(0, 1))
    qtbot.mouseClick(workspace.next_button, Qt.LeftButton)

    assert workspace.workflow.current_easyqcid == "SUB002"
    assert executor.started == []
    assert workspace.error_label.isHidden()


def test_read_only_banner_explains_missing_rater(qtbot, tmp_path) -> None:
    """Read-only is explained, not just greyed out."""

    workspace = QtQcWorkspace(_workflow(tmp_path, module=_module(rater=None)))
    qtbot.addWidget(workspace)
    workspace.show()

    assert workspace.read_only_banner.isVisible()
    assert "未填写质控员" in workspace.read_only_banner.text()
    assert "质控模块" in workspace.read_only_banner.text()

    english = QtQcWorkspace(
        _workflow(tmp_path / "en", module=_module(rater=None)),
        language=_english(tmp_path),
    )
    qtbot.addWidget(english)
    english.show()
    assert english.read_only_banner.text().startswith("Read-only: no rater")

    rated = QtQcWorkspace(_workflow(tmp_path / "rated"))
    qtbot.addWidget(rated)
    rated.show()
    assert rated.read_only_banner.isHidden()


def test_command_failure_turns_the_status_line_red_without_opening_anything(
    qtbot,
    tmp_path,
) -> None:
    """Rating is not interrupted: no window opens, the line shows the error."""

    from datetime import datetime

    from core.command_output import CommandOutputEvent, ViewerExecutionContext

    executor = _FakeExecutor()
    context = ViewerExecutionContext("AnatQC", "rater1", "SUB001", 0)
    events = (
        CommandOutputEvent(1, datetime.now(), "e1", "start", "", context),
        CommandOutputEvent(2, datetime.now(), "e1", "exit", "", context, returncode=2),
    )

    def output_since(after_sequence):
        pending = tuple(event for event in events if event.sequence > after_sequence)
        return CommandOutputBatch(
            events=pending,
            next_sequence=max([after_sequence, *(event.sequence for event in pending)]),
            truncated=False,
            status=CommandOutputStatus("test-session", False, None, None),
        )

    executor.command_output_since = output_since
    controller = _controller_class()(_workflow(tmp_path, executor=executor))
    qtbot.addWidget(controller)
    controller.show()
    panel = controller.command_output_panel
    failures = []
    panel.commandFailed.connect(lambda: failures.append(True))

    panel.refresh_output()

    assert failures == [True]
    assert panel.summary_state() == "failed"
    assert panel.summary_label.property("role") == "error"
    assert not panel.expanded
    assert controller.command_debug_dialog is None


def test_running_count_opens_cleanup_dialog_for_this_session(qtbot, tmp_path, monkeypatch) -> None:
    workflow = _workflow(tmp_path)
    workflow.running_commands = lambda: ()
    controller = _controller_class()(workflow)
    qtbot.addWidget(controller)
    controller.show()

    controller.command_output_panel.runningCommandsRequested.emit()

    dialog = controller.running_commands_dialog
    assert dialog.provider is workflow
    # Does not block the QC window and is not kept above it.
    assert dialog.isVisible() and not dialog.isModal()
    assert dialog.windowHandle().transientParent() is None
    controller.command_output_panel.runningCommandsRequested.emit()
    assert controller.running_commands_dialog is dialog
    dialog.reject()
    assert controller.running_commands_dialog is None


def test_queue_columns_have_computed_widths_and_never_scan_rows(
    qtbot,
    tmp_path,
) -> None:
    """Opening a long queue and moving through it reads only visible rows.

    With ResizeToContents Qt read up to 1000 rows per change (seconds on a
    large queue); the number/score/tag widths now come from the header
    texts, the queue size and the module's options.
    """

    count = 3000
    subjects = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:05d}" for index in range(count)],
            "image": [f"{index}.nii" for index in range(count)],
        }
    )
    workflow = _workflow(tmp_path, subjects=subjects)
    reads: list[str] = []
    original = workflow.queue_summary

    def counted(identity):
        reads.append(identity)
        return original(identity)

    workflow.queue_summary = counted
    controller = _controller_class()(workflow)
    qtbot.addWidget(controller)
    controller.resize(640, 760)
    controller.show()
    qtbot.wait(20)
    workspace = controller.workspace
    header = workspace.queue_table.horizontalHeader()

    # Every column can be resized by hand.
    assert [header.sectionResizeMode(section) for section in range(4)] == [
        QHeaderView.Interactive
    ] * 4
    number, identity, score, tags = workspace.queue_column_widths()
    assert [header.sectionSize(0), header.sectionSize(2), header.sectionSize(3)] == [
        number,
        score,
        tags,
    ]
    metrics = workspace.queue_table.fontMetrics()
    assert number > metrics.horizontalAdvance(str(count))
    assert identity > metrics.horizontalAdvance("SUB02999")
    # easyqcid takes the remaining width of the table.
    assert sum(header.sectionSize(section) for section in range(4)) == (
        workspace.queue_table.viewport().width()
    )
    assert len(set(reads)) < 200

    reads.clear()
    workspace.next_button.click()
    workspace.set_filter_busy(True)
    workspace.set_filter_busy(False)
    qtbot.wait(20)
    assert len(set(reads)) < 200


def test_tag_column_shows_one_mark_per_tag_and_widths_follow_content(
    qtbot,
    tmp_path,
) -> None:
    """One ✓/· per tag in tag order; score and tag columns are as wide as
    their content, easyqcid takes the rest, and every column can be dragged."""

    module = _module()
    module["tags"] = {
        "1": {"label": "checkdone", "value": False},
        "2": {"label": "anatfailed", "value": False},
        "3": {"label": "a rather long tag label", "value": False},
    }
    workflow = _workflow(
        tmp_path,
        module=module,
        subjects=pd.DataFrame(
            {
                "easyqcid": ["SUB001", "SUB002", "SUB003"],
                "image": ["one.nii", "two.nii", "three.nii"],
            }
        ),
    )
    controller = _controller_class()(workflow)
    qtbot.addWidget(controller)
    controller.resize(640, 760)
    controller.show()
    qtbot.wait(20)
    workspace = controller.workspace
    model = workspace.queue_model
    table = workspace.queue_table
    header = table.horizontalHeader()

    for key in ("1", "2", "3"):
        workspace.tag_boxes[key].click()
    assert model.data(model.index(0, 3), Qt.DisplayRole) == "✓ ✓ ✓"
    workspace.tag_boxes["2"].click()
    assert model.data(model.index(0, 3), Qt.DisplayRole) == "✓ · ✓"
    assert model.data(model.index(0, 3), Qt.ToolTipRole) == (
        "✓ checkdone\n· anatfailed\n✓ a rather long tag label"
    )
    assert model.headerData(3, Qt.Horizontal, Qt.ToolTipRole) == (
        "checkdone / anatfailed / a rather long tag label"
    )
    # No tag checked: the cell stays empty.
    assert model.data(model.index(1, 3), Qt.DisplayRole) == ""
    workspace.save_button.click()
    workspace.next_button.click()
    assert model.data(model.index(0, 3), Qt.DisplayRole) == "✓ · ✓"

    # Widths follow content: three marks, not the tag labels.
    tags_width = header.sectionSize(3)
    bold = QFont(table.font())
    bold.setBold(True)
    marks = QFontMetrics(bold).horizontalAdvance("✓ ✓ ✓")
    assert marks < tags_width < marks + 60
    assert tags_width < table.fontMetrics().horizontalAdvance("a rather long tag label")
    viewport = table.viewport().width()
    assert sum(header.sectionSize(section) for section in range(4)) == viewport

    # Dragging the score column wider takes the width from easyqcid ...
    identity_before = header.sectionSize(1)
    header.resizeSection(2, header.sectionSize(2) + 40)
    assert header.sectionSize(1) == identity_before - 40
    assert sum(header.sectionSize(section) for section in range(4)) == viewport
    # ... and widening the window widens easyqcid.
    controller.resize(900, 760)
    qtbot.waitUntil(lambda: table.viewport().width() > viewport, timeout=2000)
    assert header.sectionSize(1) > identity_before
    assert sum(header.sectionSize(section) for section in range(4)) == (
        table.viewport().width()
    )


def test_next_does_not_wait_for_the_viewer_and_reports_a_failure_after(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """Next returns before the startup window; a viewer that fails right
    away is still reported in the QC window."""

    import sys
    import time

    monkeypatch.setattr(CodeExecutor, "start_commands", _REAL_START_COMMANDS)
    monkeypatch.setattr("core.code_executor._VIEWER_STARTUP_TIMEOUT", 0.6)
    script = tmp_path / "viewer.py"
    script.write_text(
        "import sys, time\n"
        "code = int(sys.argv[1])\n"
        "if code:\n"
        "    print('viewer for this item broke', file=sys.stderr)\n"
        "    sys.exit(code)\n"
        "time.sleep(30)\n"
    )
    module = _module()
    module["code"] = '"{python}" "{script}" {exitcode}'
    module["interper"] = "direct"
    workflow = QcWorkflowService(
        module,
        pd.DataFrame(
            {"easyqcid": ["SUB001", "SUB002"], "exitcode": ["0", "5"]}
        ),
        rating_dir=_rating_dir(tmp_path),
        constants={"python": sys.executable, "script": str(script)},
        code_executor=CodeExecutor(),
    )
    controller = _controller_class()(workflow)
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace
    try:
        started = time.monotonic()
        workspace.next_button.click()
        assert time.monotonic() - started < 0.5
        assert workflow.current_easyqcid == "SUB002"
        assert workspace.error_label.isHidden()
        qtbot.waitUntil(
            lambda: "viewer for this item broke" in workspace.error_label.text(),
            timeout=5000,
        )
        assert not workspace.error_label.isHidden()
    finally:
        workflow.close()


def test_current_queue_row_is_shown_with_the_rows_around_it(qtbot, tmp_path) -> None:
    """Resuming deep in the queue shows the items before and after it."""

    count = 300
    subjects = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:04d}" for index in range(count)],
            "image": [f"{index}.nii" for index in range(count)],
        }
    )
    workflow = _workflow(tmp_path, subjects=subjects, initial_easyqcid="SUB0120")
    controller = _controller_class()(workflow)
    qtbot.addWidget(controller)
    controller.resize(640, 760)
    controller.show()
    qtbot.wait(20)
    workspace = controller.workspace
    table = workspace.queue_table
    height = table.viewport().height()

    def fully_visible(row: int) -> bool:
        rect = table.visualRect(workspace.queue_model.index(row, 1))
        return rect.top() >= 0 and rect.bottom() <= height

    assert all(fully_visible(row) for row in (119, 120, 121))

    # Moving on keeps a row of context below the current one.
    for _ in range(12):
        workspace.next_button.click()
        current = workspace.queue_model.current_visible_row()
        assert fully_visible(current) and fully_visible(current + 1)


def test_ctrl_enter_marks_only_the_item_it_moved_to(qtbot, tmp_path) -> None:
    """Ctrl is still down when the queue marks the next item."""

    window = QtQcWorkspace(_workflow(tmp_path))
    qtbot.addWidget(window)
    window.show()
    window._choose_score_from_key("1", "Good")

    qtbot.keyPress(window, Qt.Key.Key_Control, Qt.KeyboardModifier.ControlModifier)
    window.save_next_action.trigger()
    qtbot.keyRelease(window, Qt.Key.Key_Control)

    assert window.workflow.current_easyqcid == "SUB002"
    selected = {index.row() for index in window.queue_table.selectedIndexes()}
    assert selected == {1}
