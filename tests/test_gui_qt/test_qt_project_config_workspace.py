from __future__ import annotations

from pathlib import Path
from threading import Event, get_ident

import pandas as pd
from shiboken6 import isValid
from PySide6.QtCore import QPoint, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QToolBar,
    QToolButton,
)

from core.configuration_service import ConfigurationService
from core.event_bus import EventType
from core.project_service import ProjectService
from core.project_template_service import ProjectTemplateService
from core.table_service import TableService
from core.template_service import TemplateService
from gui_qt import project_config_workspace as workspace_module
from gui_qt.i18n import LanguageController
from gui_qt.project_config_workspace import QtProjectConfigWorkspace
from models.qcmodule import QCModule, Score, Tag
from models.table_view_state import (
    FilterCondition,
    FilterExpression,
    FilterGroup,
)


def _expression(
    column: str = "site",
    operator: str = "==",
    value="A",
) -> FilterExpression:
    return FilterExpression(
        groups=(
            FilterGroup(
                "group-1",
                "all",
                (
                    FilterCondition(
                        column,
                        operator,
                        value,
                        "condition-1",
                    ),
                ),
            ),
        ),
    )


def _workspace(qtbot, tmp_path, *, module_launcher=None):
    config = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
    )
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(pd.DataFrame({"easyqcid": ["SUB001", "SUB002"], "site": ["A", "B"]}))
    workspace = (
        QtProjectConfigWorkspace(config)
        if module_launcher is None
        else QtProjectConfigWorkspace(config, module_launcher=module_launcher)
    )
    qtbot.addWidget(workspace)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )
    return workspace, config


def _constant_row(workspace, name: str) -> int:
    for row in range(workspace.constants_table.rowCount()):
        item = workspace.constants_table.item(row, 0)
        if item is not None and item.text() == name:
            return row
    raise AssertionError(f"constant row is missing: {name}")


def test_qt_project_config_renders_current_project_and_subject_summary(qtbot, tmp_path) -> None:
    workspace, _ = _workspace(qtbot, tmp_path)

    assert workspace.project_combo.currentText() == "SAMPLE"
    assert workspace.project_list.currentItem().text() == "SAMPLE"
    assert workspace.project_name_preview.text() == "SAMPLE"
    assert workspace.subjects_tab.current_row_count == 2
    assert workspace.subjects_tab.preview_model.rowCount() == 0


def test_project_list_header_owns_right_side_create_import_actions_and_read_only_preview(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.resize(640, 520)
    workspace.show()

    header_layout = workspace.project_list_header.layout()
    assert header_layout.indexOf(workspace.project_list_title) >= 0
    assert header_layout.indexOf(workspace.project_toolbar) > header_layout.indexOf(
        workspace.project_list_title
    )
    assert workspace.project_list_title.text() == "项目列表"
    assert workspace.new_project_action.text() == "新建项目"
    assert workspace.import_project_action.text() == "导入项目"
    assert workspace.reload_projects_action.text() == "刷新"
    assert workspace.open_project_directory_action.text() == "打开目录"
    assert workspace.remove_project_action.text() == "取消登记"
    assert workspace.load_project_action.text() == "打开项目"
    assert workspace.new_project_button.isVisible()
    assert workspace.import_project_button.isVisible()
    assert workspace.load_project_button.isVisible()
    assert workspace.project_name_preview.isReadOnly()
    assert workspace.project_path_preview.isReadOnly()
    assert workspace.project_state_preview.isReadOnly()
    assert workspace.project_path_preview.text() == str(config.current_project.path)
    opened_directories = []
    monkeypatch.setattr(
        QDesktopServices,
        "openUrl",
        lambda url: opened_directories.append(url.toLocalFile()) or True,
    )
    qtbot.mouseClick(workspace.open_project_directory_button, Qt.LeftButton)
    assert [Path(path) for path in opened_directories] == [
        config.current_project.path
    ]


def test_project_list_click_previews_but_only_open_project_activates(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    second = config.create_project("SECOND", tmp_path)
    config.load_project("SAMPLE")
    workspace.refresh()
    workspace.show()
    second_items = workspace.project_list.findItems("SECOND", Qt.MatchExactly)
    assert len(second_items) == 1

    item = second_items[0]
    qtbot.mouseClick(
        workspace.project_list.viewport(),
        Qt.LeftButton,
        pos=workspace.project_list.visualItemRect(item).center(),
    )

    assert config.current_project.name == "SAMPLE"
    assert workspace.project_name_preview.text() == "SECOND"
    assert workspace.project_path_preview.text() == str(second.path)
    assert workspace.project_state_preview.text() == "已登记"

    qtbot.mouseClick(workspace.load_project_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    assert config.current_project.name == "SECOND"
    assert workspace.project_state_preview.text() == "当前打开"


def test_project_and_constants_pages_remove_repeated_titles_counts_and_visible_combo(
    qtbot,
    tmp_path,
) -> None:
    workspace, _config = _workspace(qtbot, tmp_path)

    assert workspace.findChild(QLabel, "configTitle") is None
    assert workspace.findChild(QComboBox, "projectSelector") is None
    assert workspace.project_combo.isHidden()
    assert workspace.findChild(QLabel, "constantsTitle") is None
    assert workspace.findChild(QLabel, "constantsCount") is None
    first_row = workspace.constants_tab.layout().itemAt(0).layout()
    assert first_row is not None
    assert first_row.indexOf(workspace.constant_name) >= 0
    assert first_row.indexOf(workspace.constant_value) >= 0
    assert first_row.indexOf(workspace.constant_from_template_button) >= 0
    assert first_row.indexOf(workspace.save_constant_button) >= 0
    assert first_row.indexOf(workspace.constant_from_template_button) < first_row.indexOf(
        workspace.save_constant_button
    )
    search_row = workspace.constants_tab.layout().itemAt(1).layout()
    assert search_row is not None
    assert search_row.indexOf(workspace.constant_search) >= 0
    assert search_row.indexOf(workspace.refresh_constants_button) >= 0
    assert search_row.indexOf(workspace.constant_from_template_button) == -1
    assert workspace.save_constant_button.text() == "添加常量"


def test_initial_configuration_snapshot_loads_without_blocking_qt(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    config = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
    )
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(
        pd.DataFrame({"easyqcid": ["SUB001", "SUB002"], "site": ["A", "B"]})
    )
    real_snapshot = config.snapshot
    started = Event()
    release = Event()

    def delayed_snapshot():
        started.set()
        release.wait(2)
        return real_snapshot()

    monkeypatch.setattr(config, "snapshot", delayed_snapshot)

    workspace = QtProjectConfigWorkspace(config)
    qtbot.addWidget(workspace)
    qtbot.waitUntil(started.is_set, timeout=2000)

    assert workspace.io_task_controller.busy
    assert "正在加载配置" in workspace.status_label.text()
    assert workspace.subject_model.rowCount() == 0

    release.set()
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    assert workspace.subjects_tab.current_row_count == 2
    assert workspace.subject_model.rowCount() == 0


def test_qt_project_page_creates_and_unregisters_without_deleting_files(qtbot, tmp_path) -> None:
    workspace, config = _workspace(qtbot, tmp_path)

    assert workspace.create_project("SECOND", str(tmp_path))
    second_path = config.current_project.path
    assert workspace.project_combo.currentText() == "SECOND"
    assert workspace.remove_project("SECOND")
    assert second_path.exists()
    assert "SECOND" not in config.projects()


def test_qt_constant_form_commits_and_surfaces_column_collision(qtbot, tmp_path) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.constant_name.setText("DATA_ROOT")
    workspace.constant_value.setText("/data")
    qtbot.mouseClick(workspace.save_constant_button, Qt.LeftButton)

    assert config.constants()["DATA_ROOT"] == "/data"
    assert workspace.constants_table.rowCount() == 1

    workspace.constant_name.setText("site")
    workspace.constant_value.setText("bad")
    qtbot.mouseClick(workspace.save_constant_button, Qt.LeftButton)
    assert "column" in workspace.error_text.lower()
    assert "site" not in config.constants()


def test_qt_constant_row_double_click_loads_transactional_edit_form(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.set_constant("DATA_ROOT", "/data/original")
    workspace._refresh_constants()
    workspace.tabs.setCurrentWidget(workspace.constants_tab)
    workspace.show()

    workspace.constants_table.cellDoubleClicked.emit(0, 0)

    assert workspace.constant_name.text() == "DATA_ROOT"
    assert not workspace.constant_name.isReadOnly()
    assert workspace.constant_value.text() == "/data/original"
    assert workspace.save_constant_button.text() == "保存"
    workspace.constant_value.setText("/data/updated")
    qtbot.mouseClick(workspace.save_constant_button, Qt.LeftButton)
    assert config.constants()["DATA_ROOT"] == "/data/updated"
    assert not workspace.constant_name.isReadOnly()
    assert workspace.constant_name.text() == ""


def test_qt_constant_search_filters_visible_rows_without_mutating_values(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.set_constant("DATA_ROOT", "/data")
    config.set_constant("OUTPUT_ROOT", "/results")
    workspace._refresh_constants()

    workspace.constant_search.setText("output")

    visible_names = {
        workspace.constants_table.item(row, 0).text()
        for row in range(workspace.constants_table.rowCount())
        if not workspace.constants_table.isRowHidden(row)
    }
    assert visible_names == {"OUTPUT_ROOT"}
    assert config.constants() == {"DATA_ROOT": "/data", "OUTPUT_ROOT": "/results"}

    workspace.constant_search.clear()
    assert all(
        not workspace.constants_table.isRowHidden(row)
        for row in range(workspace.constants_table.rowCount())
    )


def test_constants_table_stretches_values_and_right_aligns_compact_actions(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    long_path = "/含 空格/中文项目路径/" + "深层目录/" * 20 + "subjects.csv"
    config.set_constant("DATA_ROOT", long_path)
    workspace._refresh_constants()
    workspace.tabs.setCurrentWidget(workspace.constants_tab)
    workspace.resize(480, 520)
    workspace.show()

    table = workspace.constants_table
    header = table.horizontalHeader()
    row = _constant_row(workspace, "DATA_ROOT")
    actions = table.cellWidget(row, 2)
    action_layout = actions.layout()
    edit_button = action_layout.itemAt(1).widget()
    template_button = action_layout.itemAt(2).widget()
    delete_button = action_layout.itemAt(3).widget()

    assert header.sectionResizeMode(0) == QHeaderView.ResizeMode.ResizeToContents
    assert header.sectionResizeMode(1) == QHeaderView.ResizeMode.Stretch
    assert header.sectionResizeMode(2) == QHeaderView.ResizeMode.ResizeToContents
    assert not header.stretchLastSection()
    assert action_layout.getContentsMargins() == (0, 0, 0, 0)
    assert action_layout.spacing() == 4
    assert action_layout.count() == 4
    assert action_layout.itemAt(0).spacerItem() is not None
    assert edit_button.text() == "编辑"
    assert template_button.text() == "存为模板"
    assert not template_button.isEnabled()
    assert delete_button.text() == "删除"
    assert edit_button.isVisibleTo(actions)
    assert delete_button.isVisibleTo(actions)
    assert table.item(row, 1).toolTip() == long_path
    assert table.columnWidth(1) > table.columnWidth(0)
    assert table.columnWidth(2) < table.viewport().width()
    assert (
        table.columnViewportPosition(2) + table.columnWidth(2)
        <= table.viewport().width()
    )


def test_constant_row_actions_survive_refresh_search_and_reduced_width(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.set_constant("DATA_ROOT", "/data")
    config.set_constant("OUTPUT_ROOT", "/results")
    workspace._refresh_constants()
    workspace.tabs.setCurrentWidget(workspace.constants_tab)
    workspace.resize(480, 520)
    workspace.show()

    workspace.constant_search.setText("output")
    assert workspace.constants_table.isRowHidden(
        _constant_row(workspace, "DATA_ROOT")
    )
    assert not workspace.constants_table.isRowHidden(
        _constant_row(workspace, "OUTPUT_ROOT")
    )
    workspace.constant_search.clear()
    workspace._refresh_constants()

    data_row = _constant_row(workspace, "DATA_ROOT")
    data_actions = workspace.constants_table.cellWidget(data_row, 2)
    data_layout = data_actions.layout()
    edit_button = data_layout.itemAt(1).widget()
    delete_button = data_layout.itemAt(3).widget()
    assert edit_button.isVisibleTo(data_actions)
    assert delete_button.isVisibleTo(data_actions)

    qtbot.mouseClick(edit_button, Qt.LeftButton)
    assert workspace.constant_name.text() == "DATA_ROOT"
    assert workspace.constant_value.text() == "/data"
    qtbot.mouseClick(workspace.cancel_constant_button, Qt.LeftButton)

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.Yes,
    )
    output_row = _constant_row(workspace, "OUTPUT_ROOT")
    output_actions = workspace.constants_table.cellWidget(output_row, 2)
    output_delete = output_actions.layout().itemAt(3).widget()
    qtbot.mouseClick(output_delete, Qt.LeftButton)

    assert config.constants() == {"DATA_ROOT": "/data"}
    assert workspace.constants_table.rowCount() == 1
    assert _constant_row(workspace, "DATA_ROOT") == 0


def test_qt_module_form_adds_and_reorders_without_json_editor(qtbot, tmp_path) -> None:
    workspace, config = _workspace(qtbot, tmp_path)

    assert workspace.add_module("AnatQC", "Anatomical QC")
    assert workspace.add_module("FuncQC", "Functional QC")
    assert workspace.move_module("FuncQC", -1)

    names = [module.name for module in config.modules()]
    assert names == ["example", "FuncQC", "AnatQC"]
    assert not hasattr(workspace, "json_editor")


def test_project_module_tags_save_duplicate_order_and_scores_resize_with_rows(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    module = config.modules()[0]
    module.scores = {
        "1": Score("1", "Quality", "Poor,Good", "Poor,Good"),
        "2": Score("2", "Artifact", "None,Present", "None,Present"),
        "3": Score("3", "Coverage", "Poor,Good", "Poor,Good"),
    }
    module.tags = {
        "1": Tag("1", "重复标签"),
        "2": Tag("2", "重复标签"),
        "3": Tag("3", "质控模块"),
    }
    config.save_module(module, original_name=module.name)
    workspace._refresh_modules(module.name)

    assert workspace.tag_editor.tags() == ("重复标签", "重复标签", "质控模块")
    editor_layout = workspace.module_editor_scroll.widget().layout()
    assert editor_layout.indexOf(workspace.score_table) < editor_layout.indexOf(
        workspace.module_row_actions_toolbar
    )
    assert editor_layout.indexOf(
        workspace.module_row_actions_toolbar
    ) < editor_layout.indexOf(workspace.module_tags_title)
    score_action_texts = [
        action.text()
        for action in workspace.module_row_actions_toolbar.actions()
    ]
    assert score_action_texts == [
        "添加评分项",
        "删除评分项",
        "上移评分项",
        "下移评分项",
    ]
    workspace.score_table.setCurrentCell(1, 1)
    qtbot.mouseClick(workspace.move_score_up_button, Qt.LeftButton)
    assert workspace.score_table.currentRow() == 0
    assert workspace.score_table.currentColumn() == 1
    assert [score.label for score in config.modules()[0].scores.values()] == [
        "Quality",
        "Artifact",
        "Coverage",
    ]
    workspace._save_module_form()
    reordered = next(item for item in config.modules() if item.name == module.name)
    assert list(reordered.scores) == ["1", "2", "3"]
    assert [score.label for score in reordered.scores.values()] == [
        "Artifact",
        "Quality",
        "Coverage",
    ]

    workspace._load_module_form(module)
    three_rows_height = workspace.score_table.height()
    workspace._prepare_new_module()
    one_row_height = workspace.score_table.height()
    assert one_row_height < three_rows_height

    qtbot.mouseClick(workspace.add_score_button, Qt.LeftButton)
    two_rows_height = workspace.score_table.height()
    assert two_rows_height > one_row_height
    workspace.score_table.setCurrentCell(1, 0)
    qtbot.mouseClick(workspace.remove_score_button, Qt.LeftButton)
    assert workspace.score_table.height() == one_row_height
    assert not workspace.move_score_up_action.isEnabled()
    assert not workspace.move_score_down_action.isEnabled()

    workspace._load_module_form(module)
    workspace.tag_editor.set_tags(("甲", "甲", "乙"))
    workspace._save_module_form()
    saved = next(item for item in config.modules() if item.name == module.name)
    assert tuple(tag.label for tag in saved.tags.values()) == ("甲", "甲", "乙")


def test_project_score_move_actions_refresh_and_retranslate(qtbot, tmp_path) -> None:
    workspace, _config = _workspace(qtbot, tmp_path)
    workspace._prepare_new_module()

    assert not workspace.move_score_up_action.isEnabled()
    assert not workspace.move_score_down_action.isEnabled()
    qtbot.mouseClick(workspace.add_score_button, Qt.LeftButton)
    assert workspace.move_score_up_action.isEnabled()
    assert not workspace.move_score_down_action.isEnabled()
    workspace.score_table.setCurrentCell(0, 0)
    assert not workspace.move_score_up_action.isEnabled()
    assert workspace.move_score_down_action.isEnabled()
    workspace._discard_module_form()
    assert not workspace.move_score_up_action.isEnabled()
    assert not workspace.move_score_down_action.isEnabled()

    workspace.language.set_language("en")
    workspace.retranslate_ui()
    assert workspace.move_score_up_action.text() == "Move score up"
    assert workspace.move_score_down_action.text() == "Move score down"
    assert workspace.move_score_up_button.accessibleName() == "Move score up"
    assert workspace.move_score_up_button.toolTip() == "Move score up"


def test_module_filter_section_prepares_complete_list_profiles_off_gui_thread(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    config = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
    )
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(
        pd.DataFrame(
            {
                "easyqcid": ["SUB001", "SUB002", "SUB003"],
                "site": ["A", "B", "A"],
            }
        ),
        notify=False,
    )
    config.save_module_filter("example", _expression(), notify=False)
    started = Event()
    release = Event()
    worker_threads = []
    prepared_services = []
    real_table_view_service = workspace_module.TableViewService

    def delayed_table_view_service(subjects):
        worker_threads.append(get_ident())
        started.set()
        release.wait(2)
        service = real_table_view_service(subjects)
        prepared_services.append(service)
        return service

    monkeypatch.setattr(
        workspace_module,
        "TableViewService",
        delayed_table_view_service,
    )
    workspace = QtProjectConfigWorkspace(config, auto_refresh=False)
    qtbot.addWidget(workspace)
    gui_thread = get_ident()
    event_loop_progress = []
    QTimer.singleShot(0, lambda: event_loop_progress.append(True))

    workspace.refresh(config.snapshot())
    qtbot.waitUntil(started.is_set, timeout=2000)
    qtbot.waitUntil(lambda: bool(event_loop_progress), timeout=2000)

    editor_layout = workspace.module_editor_scroll.widget().layout()
    assert editor_layout.indexOf(workspace.module_filter_section) < (
        editor_layout.indexOf(workspace.score_table)
    )
    assert workspace.module_filter_title.text() == "质控名单"
    assert workspace.set_module_filter_button.text() == "设置筛选"
    assert workspace.clear_module_filter_button.text() == "清除筛选"
    assert workspace.view_master_list_button.text() == "查看总名单"
    assert workspace.view_filtered_list_button.text() == "查看筛选名单"
    assert not workspace.view_master_list_button.isEnabled()
    assert not workspace.view_filtered_list_button.isEnabled()
    assert worker_threads == [worker_threads[0]]
    assert worker_threads[0] != gui_thread

    release.set()
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )
    assert workspace.module_filter_summary.text() == "已筛选：2 条"
    assert tuple(profile.name for profile in workspace._module_filter_profiles) == (
        "easyqcid",
        "site",
    )
    assert workspace.view_master_list_button.isEnabled()
    assert workspace.view_filtered_list_button.isEnabled()

    qtbot.mouseClick(workspace.view_master_list_button, Qt.LeftButton)
    master_dialog = workspace._module_list_preview_dialogs[-1]
    qtbot.mouseClick(workspace.view_filtered_list_button, Qt.LeftButton)
    filtered_dialog = workspace._module_list_preview_dialogs[-1]

    assert worker_threads == [worker_threads[0]]
    assert master_dialog.table_workspace.service is prepared_services[0]
    assert filtered_dialog.table_workspace.service is prepared_services[0]
    assert master_dialog.table_workspace.applied_state.effective_filter == FilterExpression()
    assert filtered_dialog.table_workspace.applied_state.effective_filter == _expression()
    assert master_dialog.table_workspace.result.matched_total == 3
    assert filtered_dialog.table_workspace.result.matched_total == 2

    dialog_count = len(workspace._module_list_preview_dialogs)
    workspace._module_filter_revision += 1
    workspace._update_module_filter_action_state()
    assert not workspace.view_master_list_button.isEnabled()
    assert not workspace.view_filtered_list_button.isEnabled()
    assert workspace._open_module_list_preview(False) is None
    assert len(workspace._module_list_preview_dialogs) == dialog_count
    assert "失效" in workspace.error_text

    workspace.resize(480, 420)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace.module_editor_scroll.ensureWidgetVisible(
        workspace.clear_module_filter_button
    )
    assert workspace.clear_module_filter_button.isVisibleTo(
        workspace.module_editor_scroll
    )


def test_module_filter_dialog_cancel_apply_and_clear_are_focused_transactions(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.add_module("FuncQC", "Functional QC")
    workspace._refresh_modules("example")
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )
    before_second = next(
        module.to_legacy_dict()
        for module in config.modules()
        if module.name == "FuncQC"
    )
    save_calls = []
    publish_threads = []
    gui_thread = get_ident()
    save_started = Event()
    save_release = Event()
    real_save = config.save_module_filter
    real_publish = config.publish_modules_changed

    def save_filter(module_name, expression, *, notify=True, expected_state=None, journal_description=""):
        save_calls.append((module_name, expression, notify, get_ident()))
        if len(save_calls) == 1:
            save_started.set()
            save_release.wait(2)
        return real_save(
            module_name,
            expression,
            notify=notify,
            expected_state=expected_state,
            journal_description=journal_description,
        )

    def publish_modules_changed():
        publish_threads.append(get_ident())
        real_publish()

    monkeypatch.setattr(config, "save_module_filter", save_filter)
    monkeypatch.setattr(config, "publish_modules_changed", publish_modules_changed)

    qtbot.mouseClick(workspace.set_module_filter_button, Qt.LeftButton)
    cancelled_dialog = workspace._module_filter_dialog
    assert cancelled_dialog is not None
    cancelled_dialog.reject()
    assert save_calls == []

    qtbot.mouseClick(workspace.set_module_filter_button, Qt.LeftButton)
    dialog = workspace._module_filter_dialog
    assert dialog is not None
    dialog.editor.set_expression(_expression())
    event_loop_progress = []
    QTimer.singleShot(0, lambda: event_loop_progress.append(True))
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    qtbot.waitUntil(save_started.is_set, timeout=2000)
    qtbot.waitUntil(lambda: bool(event_loop_progress), timeout=2000)
    assert workspace.module_filter_task_controller.busy
    save_release.set()
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )

    assert save_calls[0][:3] == ("example", _expression(), False)
    assert save_calls[0][3] != gui_thread
    assert publish_threads == [gui_thread]
    assert not isValid(dialog) or not dialog.isVisible()
    assert workspace.module_filter_summary.text() == "已筛选：1 条"
    assert next(
        module.to_legacy_dict()
        for module in config.modules()
        if module.name == "FuncQC"
    ) == before_second

    qtbot.mouseClick(workspace.clear_module_filter_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )

    assert save_calls[1][:3] == ("example", FilterExpression(), False)
    assert workspace.module_filter_summary.text() == "全部名单"
    assert publish_threads == [gui_thread, gui_thread]


def test_rejected_filter_dialog_during_save_does_not_break_completion(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    save_started = Event()
    save_release = Event()
    publish_threads = []
    gui_thread = get_ident()
    real_save = config.save_module_filter
    real_publish = config.publish_modules_changed

    def delayed_save(module_name, expression, *, notify=True, expected_state=None, journal_description=""):
        save_started.set()
        save_release.wait(2)
        return real_save(
            module_name,
            expression,
            notify=notify,
            expected_state=expected_state,
            journal_description=journal_description,
        )

    def publish_modules_changed():
        publish_threads.append(get_ident())
        real_publish()

    monkeypatch.setattr(config, "save_module_filter", delayed_save)
    monkeypatch.setattr(config, "publish_modules_changed", publish_modules_changed)
    qtbot.mouseClick(workspace.set_module_filter_button, Qt.LeftButton)
    dialog = workspace._module_filter_dialog
    assert dialog is not None
    dialog.editor.set_expression(_expression())
    completion_validities = []
    real_complete_apply = dialog.complete_apply

    def track_complete_apply():
        completion_validities.append(isValid(dialog))
        real_complete_apply()

    dialog.complete_apply = track_complete_apply

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    qtbot.waitUntil(save_started.is_set, timeout=2000)
    dialog.reject()
    qtbot.waitUntil(lambda: not isValid(dialog), timeout=2000)
    save_release.set()
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )

    assert config.modules()[0].qc_filter == {
        "schema_version": 1,
        "group_join": "all",
        "groups": [
            {
                "group_id": "group-1",
                "join": "all",
                "conditions": [
                    {
                        "column": "site",
                        "operator": "==",
                        "value": "A",
                        "condition_id": "condition-1",
                        "enabled": True,
                    }
                ],
            }
        ],
    }
    assert workspace.module_filter_summary.text() == "已筛选：1 条"
    assert publish_threads == [gui_thread]
    assert completion_validities == []


def test_module_filter_invalid_apply_stays_open_and_dirty_or_new_form_blocks_writes(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    save_calls = []

    def reject_filter(
        module_name,
        expression,
        *,
        notify=True,
        expected_state=None,
        journal_description="",
    ):
        save_calls.append((module_name, expression, notify))
        raise ValueError("筛选条件无效")

    monkeypatch.setattr(config, "save_module_filter", reject_filter)
    qtbot.mouseClick(workspace.set_module_filter_button, Qt.LeftButton)
    dialog = workspace._module_filter_dialog
    assert dialog is not None
    dialog.editor.set_expression(_expression())
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )

    assert dialog.isVisible()
    assert dialog.editor.error_text == "筛选条件无效"
    dialog.reject()

    workspace.module_label.setText("未保存标签")
    qtbot.mouseClick(workspace.set_module_filter_button, Qt.LeftButton)
    qtbot.mouseClick(workspace.clear_module_filter_button, Qt.LeftButton)
    assert "保存" in workspace.error_text
    assert "放弃" in workspace.error_text
    assert len(save_calls) == 1

    workspace._set_error("")
    workspace._prepare_new_module()
    qtbot.mouseClick(workspace.set_module_filter_button, Qt.LeftButton)
    assert "保存" in workspace.error_text
    assert "放弃" in workspace.error_text
    workspace._set_error("")
    qtbot.mouseClick(workspace.clear_module_filter_button, Qt.LeftButton)
    assert "保存" in workspace.error_text
    assert "放弃" in workspace.error_text
    assert len(save_calls) == 1


def test_unsupported_legacy_module_filter_is_visible_replaceable_and_clearable(
    qtbot,
    tmp_path,
) -> None:
    config = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
    )
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(
        pd.DataFrame({"easyqcid": ["SUB001", "SUB002"], "site": ["A", "B"]}),
        notify=False,
    )
    module = config.modules()[0]
    module.select_filter = "SELECT easyqcid FROM df"
    config.save_module(module, original_name="example")
    workspace = QtProjectConfigWorkspace(config)
    qtbot.addWidget(workspace)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )

    assert "兼容" in workspace.module_filter_summary.text()
    assert "select_filter" in workspace.module_filter_error_label.text()
    assert workspace.module_filter_error_label.isVisibleTo(workspace)
    assert workspace.clear_module_filter_button.isEnabled()
    assert workspace.view_master_list_button.isEnabled()
    assert not workspace.view_filtered_list_button.isEnabled()
    master_dialog = workspace._open_module_list_preview(False)
    assert master_dialog is not None
    assert master_dialog.table_workspace.service is workspace._module_list_preview.service
    assert master_dialog.table_workspace.result.matched_total == 2
    assert workspace._open_module_list_preview(True) is None
    assert "失效" in workspace.error_text

    qtbot.mouseClick(workspace.set_module_filter_button, Qt.LeftButton)
    dialog = workspace._module_filter_dialog
    assert dialog is not None
    assert dialog.editor.expression() == FilterExpression()
    dialog.reject()

    qtbot.mouseClick(workspace.clear_module_filter_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )
    assert workspace.module_filter_summary.text() == "全部名单"
    saved = config.modules()[0]
    assert saved.qc_filter == {
        "schema_version": 1,
        "group_join": "all",
        "groups": [],
    }
    assert saved.select_filter is None


def test_stale_module_filter_preview_cannot_replace_new_selection_summary(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    config = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
    )
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(
        pd.DataFrame({"easyqcid": ["SUB001", "SUB002"], "site": ["A", "B"]}),
        notify=False,
    )
    config.save_module_filter("example", _expression(), notify=False)
    config.add_module("FuncQC", "Functional QC")
    started = Event()
    release = Event()
    real_table_view_service = workspace_module.TableViewService

    def delayed_table_view_service(subjects):
        started.set()
        release.wait(2)
        return real_table_view_service(subjects)

    monkeypatch.setattr(
        workspace_module,
        "TableViewService",
        delayed_table_view_service,
    )
    workspace = QtProjectConfigWorkspace(config, auto_refresh=False)
    qtbot.addWidget(workspace)
    workspace.refresh(config.snapshot())
    qtbot.waitUntil(started.is_set, timeout=2000)

    workspace.module_list.setCurrentRow(1)
    assert workspace._selected_module_name == "FuncQC"
    release.set()
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=3000,
    )

    assert workspace._selected_module_name == "FuncQC"
    assert workspace.module_filter_summary.text() == "全部名单"
    assert workspace._module_list_preview.module_name == "FuncQC"
    assert workspace._module_list_preview.revision == workspace._module_filter_revision
    assert workspace.view_master_list_button.isEnabled()
    assert workspace.view_filtered_list_button.isEnabled()

    save_started = Event()
    save_release = Event()
    real_save = config.save_module_filter

    def delayed_save(module_name, expression, *, notify=True, expected_state=None, journal_description=""):
        save_started.set()
        save_release.wait(2)
        return real_save(
            module_name,
            expression,
            notify=notify,
            expected_state=expected_state,
            journal_description=journal_description,
        )

    monkeypatch.setattr(config, "save_module_filter", delayed_save)
    workspace._submit_module_filter_save("FuncQC", FilterExpression())
    qtbot.waitUntil(save_started.is_set, timeout=2000)
    workspace.module_list.setCurrentRow(0)
    assert workspace._selected_module_name == "example"
    save_release.set()
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=3000,
    )

    assert workspace._selected_module_name == "example"
    assert workspace.module_filter_summary.text() == "已筛选：1 条"


def test_module_list_header_owns_right_side_new_import_and_each_row_launches_exact_name(
    qtbot,
    tmp_path,
) -> None:
    launched = []
    workspace, _config = _workspace(
        qtbot,
        tmp_path,
        module_launcher=lambda name: launched.append(name) or True,
    )
    assert workspace.add_module("AnatQC", "Anatomical QC")
    workspace.resize(640, 560)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)

    header_layout = workspace.module_list_header.layout()
    assert header_layout.indexOf(workspace.module_list_title) >= 0
    assert header_layout.indexOf(workspace.module_list_toolbar) > header_layout.indexOf(
        workspace.module_list_title
    )
    assert workspace.module_list_title.text() == "模块列表"
    assert workspace.new_module_action.text() == "新建模块"
    assert workspace.import_module_action.text() == "导入模块"
    assert workspace.new_module_action in workspace.module_list_toolbar.actions()
    assert workspace.import_module_action in workspace.module_list_toolbar.actions()
    assert workspace.new_module_action not in workspace.module_list_footer_toolbar.actions()
    assert workspace.import_module_action not in workspace.module_list_footer_toolbar.actions()
    assert workspace.new_module_button.isVisible()
    assert workspace.import_module_button.isVisible()

    assert set(workspace.module_start_buttons) == {"example", "AnatQC"}
    button = workspace.module_start_buttons["AnatQC"]
    assert isinstance(button, QPushButton)
    assert button.text() == "启动质控"
    matching_items = [
        workspace.module_list.item(row)
        for row in range(workspace.module_list.count())
        if workspace.module_list.item(row).data(Qt.UserRole) == "AnatQC"
    ]
    assert len(matching_items) == 1
    row_widget = workspace.module_list.itemWidget(matching_items[0])
    assert row_widget is not None and row_widget.isAncestorOf(button)

    qtbot.mouseClick(button, Qt.LeftButton)

    assert launched == ["AnatQC"]
    assert workspace._selected_module_name == "AnatQC"
    assert workspace.module_list.currentItem().data(Qt.UserRole) == "AnatQC"
    assert workspace.module_launch_status_label.text() == "已启动质控：Anatomical QC"

    row_labels = [
        label.text()
        for label in row_widget.findChildren(QLabel)
        if label.text().strip()
    ]
    assert row_labels == ["Anatomical QC · AnatQC · 只读"]


def test_module_launch_failure_is_visible_on_module_page(qtbot, tmp_path) -> None:
    workspace, _config = _workspace(
        qtbot,
        tmp_path,
        module_launcher=lambda _name: False,
    )
    workspace.resize(640, 560)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)

    qtbot.mouseClick(
        workspace.module_start_buttons["example"],
        Qt.LeftButton,
    )

    assert workspace.module_launch_status_label.isVisibleTo(workspace.modules_tab)
    assert "启动失败" in workspace.module_launch_status_label.text()
    assert "未被接受" in workspace.module_launch_status_label.text()


def test_module_footer_order_and_final_viewer_editor_support_long_commands(
    qtbot,
    tmp_path,
) -> None:
    workspace, _config = _workspace(qtbot, tmp_path)
    workspace.resize(640, 560)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)

    list_footer_actions = [
        action.text()
        for action in workspace.module_list_footer_toolbar.actions()
        if action.text()
    ]
    commit_actions = [
        action.text()
        for action in workspace.module_commit_toolbar.actions()
        if action.text()
    ]
    assert list_footer_actions == ["删除模块", "导出模块", "上移", "下移"]
    assert commit_actions == ["存为模板", "另存为新模块", "放弃更改", "保存模块"]
    footer_toolbars = (
        (
            workspace.module_list_footer_toolbar,
            workspace.delete_module_action,
            "删除模块",
        ),
        (
            workspace.module_list_footer_toolbar,
            workspace.export_module_action,
            "导出模块",
        ),
        (
            workspace.module_list_footer_toolbar,
            workspace.module_up_action,
            "上移",
        ),
        (
            workspace.module_list_footer_toolbar,
            workspace.module_down_action,
            "下移",
        ),
        (
            workspace.module_commit_toolbar,
            workspace.save_module_template_action,
            "存为模板",
        ),
        (workspace.module_commit_toolbar, workspace.discard_module_action, "放弃更改"),
        (workspace.module_commit_toolbar, workspace.save_module_action, "保存模块"),
    )
    footer_buttons = [
        toolbar.widgetForAction(action) for toolbar, action, _text in footer_toolbars
    ]
    for (toolbar, _action, text), button in zip(footer_toolbars, footer_buttons):
        assert button is not None and button.text() == text
    visible_footer_buttons = [
        button for button in footer_buttons if button.isVisible()
    ]
    if len(visible_footer_buttons) < len(footer_buttons):
        for toolbar in (
            workspace.module_list_footer_toolbar,
            workspace.module_commit_toolbar,
        ):
            footer_extension = toolbar.findChild(
                QToolButton,
                "qt_toolbar_ext_button",
            )
            if not all(
                toolbar.widgetForAction(action).isVisible()
                for _tb, action, _text in footer_toolbars
                if _tb is toolbar
            ):
                assert footer_extension is not None and footer_extension.isVisible()
    for toolbar in (
        workspace.module_list_footer_toolbar,
        workspace.module_commit_toolbar,
    ):
        toolbar_buttons = [
            button
            for _tb, action, _text in footer_toolbars
            if _tb is toolbar
            for button in [toolbar.widgetForAction(action)]
            if button is not None and button.isVisible()
        ]
        assert [button.x() for button in toolbar_buttons] == sorted(
            button.x() for button in toolbar_buttons
        )

    # 命令组编辑器：每张卡片保持等宽、不换行、可横向滚动的命令框
    command_editor = workspace.command_editor
    assert len(command_editor.cards) == 1
    card = command_editor.cards[0]
    assert isinstance(card.code_edit, QPlainTextEdit)
    assert card.code_edit.lineWrapMode() == QPlainTextEdit.LineWrapMode.NoWrap
    assert card.code_edit.horizontalScrollBarPolicy() == Qt.ScrollBarAsNeeded
    assert card.code_edit.font().family() == QFontDatabase.systemFont(
        QFontDatabase.SystemFont.FixedFont
    ).family()
    assert "easyqcid" in card.code_edit.placeholderText()
    editor_layout = workspace.module_editor_scroll.widget().layout()
    assert editor_layout.indexOf(workspace.module_viewer_section) > editor_layout.indexOf(
        workspace.module_row_actions_toolbar
    )
    assert editor_layout.indexOf(workspace.module_commit_toolbar) == -1
    editor_pane = workspace.module_editor_scroll.parentWidget()
    editor_pane_layout = editor_pane.layout()
    assert editor_pane_layout.indexOf(workspace.module_editor_scroll) == 0
    commit_row = editor_pane_layout.itemAt(1).widget()
    assert commit_row is not None
    assert commit_row.layout().indexOf(workspace.module_commit_toolbar) == 1
    assert commit_row.layout().contentsMargins().left() == 12
    assert workspace.module_splitter.widget(1) is editor_pane

    card.code_edit.setPlainText(
        "viewer --input {image} --title {easyqcid} " + "--very-long-option value " * 30
    )
    qtbot.waitUntil(
        lambda: card.code_edit.horizontalScrollBar().maximum() > 0,
        timeout=2000,
    )


def test_delete_module_requires_confirmation_dialog(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, _config = _workspace(qtbot, tmp_path)
    workspace.resize(640, 520)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    assert workspace.add_module("FuncQC", "功能质控")
    assert workspace.module_list.count() == 2

    questions: list[tuple] = []

    def refuse(*args, **kwargs):
        questions.append(args)
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", refuse)
    workspace._delete_selected_module()
    assert len(questions) == 1
    assert questions[0][1] == "删除质控模块"
    assert "删除模块 FuncQC" in questions[0][2]
    assert workspace.module_list.count() == 2

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.Yes,
    )
    workspace._delete_selected_module()
    assert workspace.module_list.count() == 1


def test_module_save_as_new_keeps_original_and_appends_copy(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(workspace.module_list.count() - 1)
    assert workspace._selected_module_name == "FuncQC"

    questions: list[tuple] = []

    def refuse(*args, **kwargs):
        questions.append(args)
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", refuse)
    workspace._save_module_form_as_new()
    assert len(questions) == 1
    assert questions[0][1] == "另存为新模块"
    assert "FuncQC_2" in questions[0][2]
    assert [m.name for m in config.modules()] == ["example", "FuncQC"]

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.Yes,
    )
    workspace._save_module_form_as_new()
    assert [m.name for m in config.modules()] == [
        "example",
        "FuncQC",
        "FuncQC_2",
    ]
    assert workspace._selected_module_name == "FuncQC_2"
    assert workspace.error_label.text() == ""

    # 手动改好名字再另存：直接新增，不弹同名确认框
    questions.clear()
    workspace.module_name.setText("FuncQC_round2")
    workspace.module_label.setText("第二轮功能质控")
    workspace._save_module_form_as_new()
    assert questions == []
    assert [m.name for m in config.modules()] == [
        "example",
        "FuncQC",
        "FuncQC_2",
        "FuncQC_round2",
    ]
    stored = next(m for m in config.modules() if m.name == "FuncQC_round2")
    assert stored.label == "第二轮功能质控"
    assert next(m for m in config.modules() if m.name == "FuncQC").label == "功能质控"

    # 改成了与其它模块相同的名字：明确报错，模块数量不变
    workspace.module_name.setText("example")
    workspace._save_module_form_as_new()
    assert "Module already exists: example" in workspace.error_label.text()
    assert len(config.modules()) == 4


def test_module_execution_mode_radios_roundtrip_interper(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.resize(640, 520)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)

    workspace._prepare_new_module()
    editor = workspace.command_editor
    card = editor.cards[0]
    assert card.direct_radio.isChecked()
    assert not card.shell_radio.isChecked()

    workspace.module_name.setText("ShellQC")
    workspace.module_label.setText("Shell QC")
    card.code_edit.setPlainText("viewer {image} | report")
    card.shell_radio.click()
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)

    stored = next(m for m in config.modules() if m.name == "ShellQC")
    assert stored.interper == "shell"
    assert stored.code == "viewer {image} | report"
    assert editor.cards[0].shell_radio.isChecked()
    assert not editor.cards[0].direct_radio.isChecked()

    baseline = workspace._module_form_signature()
    editor.cards[0].direct_radio.click()
    # 未加引号的 | 在直接模式下会被保存校验拦截，切直接时换成干净命令
    editor.cards[0].code_edit.setPlainText("viewer {image}")
    assert workspace._module_form_signature() != baseline
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)
    stored = next(m for m in config.modules() if m.name == "ShellQC")
    assert stored.interper == "direct"
    assert editor.cards[0].direct_radio.isChecked()

    # 直接模式 + 未加引号的 Shell 分隔符：弹框警告，取消则不保存
    editor.cards[0].code_edit.setPlainText("viewer {image} | report")
    monkeypatch.setattr(
        "gui_qt.project_config_workspace.QMessageBox.question",
        staticmethod(lambda *a, **k: QMessageBox.No),
    )
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)
    stored = next(m for m in config.modules() if m.name == "ShellQC")
    assert stored.interper == "direct"
    assert stored.code == "viewer {image}"

    # 弹框确认"仍要保存"后带标志保存成功
    monkeypatch.setattr(
        "gui_qt.project_config_workspace.QMessageBox.question",
        staticmethod(lambda *a, **k: QMessageBox.Yes),
    )
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)
    stored = next(m for m in config.modules() if m.name == "ShellQC")
    assert stored.interper == "direct"
    assert stored.code == "viewer {image} | report"


def test_module_command_groups_split_legacy_and_save_mixed_modes(
    qtbot,
    tmp_path,
) -> None:
    """旧 MULTICMD 打开自动拆组；逐组改模式保存为 commands 新格式。"""
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    config.create_module(
        QCModule(
            name="MixedQC",
            label="混合模式",
            code="MULTICMD\nfreeview {image}\n;|\nTMP=$(mktemp /tmp/x.XXXX)",
            interper="shell",
        )
    )
    workspace._refresh_modules("MixedQC")
    assert workspace._selected_module_name == "MixedQC"
    editor = workspace.command_editor
    assert [card.code_edit.toPlainText() for card in editor.cards] == [
        "freeview {image}",
        "TMP=$(mktemp /tmp/x.XXXX)",
    ]
    assert all(card.shell_radio.isChecked() for card in editor.cards)

    # 第一组切直接执行，加第三组 Shell 命令
    editor.cards[0].direct_radio.click()
    editor.add_group()
    editor.cards[2].code_edit.setPlainText("open ${report}")
    editor.cards[2].shell_radio.click()
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)

    stored = next(m for m in config.modules() if m.name == "MixedQC")
    assert stored.code is None
    assert [(g.code, g.interper) for g in stored.commands.values()] == [
        ("freeview {image}", "direct"),
        ("TMP=$(mktemp /tmp/x.XXXX)", "shell"),
        ("open ${report}", "shell"),
    ]
    assert stored.interper == "direct"
    assert workspace.error_label.text() == ""


def test_single_command_group_saves_legacy_fields_without_new_key(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace._prepare_new_module()
    workspace.module_name.setText("SingleQC")
    editor = workspace.command_editor
    editor.cards[0].code_edit.setPlainText("viewer {image}")
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)

    stored = next(m for m in config.modules() if m.name == "SingleQC")
    assert stored.code == "viewer {image}"
    assert stored.interper == "direct"
    assert "commands" not in stored.to_legacy_dict()


def test_key_toolbars_keep_actions_visible_with_wide_native_buttons(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    native_size_hint = QToolButton.sizeHint
    native_minimum_size_hint = QToolButton.minimumSizeHint

    def wide_native_size_hint(button):
        hint = QSize(native_size_hint(button))
        hint.setWidth(max(hint.width(), 144))
        return hint

    def wide_native_minimum_size_hint(button):
        hint = QSize(native_minimum_size_hint(button))
        hint.setWidth(max(hint.width(), 144))
        return hint

    monkeypatch.setattr(QToolButton, "sizeHint", wide_native_size_hint)
    monkeypatch.setattr(
        QToolButton,
        "minimumSizeHint",
        wide_native_minimum_size_hint,
    )
    workspace, _config = _workspace(qtbot, tmp_path)
    workspace.resize(640, 560)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    qtbot.wait(20)

    assert workspace.new_project_button.isVisible()
    assert workspace.import_project_button.isVisible()
    assert workspace.new_module_button.isVisible()
    assert workspace.import_module_button.isVisible()

    footer_buttons = [
        toolbar.widgetForAction(action)
        for toolbar, action in (
            (
                workspace.module_list_footer_toolbar,
                workspace.delete_module_action,
            ),
            (
                workspace.module_list_footer_toolbar,
                workspace.export_module_action,
            ),
            (
                workspace.module_list_footer_toolbar,
                workspace.module_up_action,
            ),
            (
                workspace.module_list_footer_toolbar,
                workspace.module_down_action,
            ),
            (
                workspace.module_commit_toolbar,
                workspace.save_module_template_action,
            ),
            (workspace.module_commit_toolbar, workspace.discard_module_action),
            (workspace.module_commit_toolbar, workspace.save_module_action),
        )
    ]
    if not all(button.isVisible() for button in footer_buttons):
        for toolbar in (
        workspace.module_list_footer_toolbar,
        workspace.module_commit_toolbar,
    ):
            if not all(
                toolbar.widgetForAction(action).isVisible()
                for action in toolbar.actions()
            ):
                footer_extension = toolbar.findChild(
                    QToolButton,
                    "qt_toolbar_ext_button",
                )
                assert footer_extension is not None and footer_extension.isVisible()
    visible_footer_buttons = [
        button for button in footer_buttons if button.isVisible()
    ]
    for toolbar in (
        workspace.module_list_footer_toolbar,
        workspace.module_commit_toolbar,
    ):
        toolbar_buttons = [
            button
            for button in (
                toolbar.widgetForAction(action) for action in toolbar.actions()
            )
            if button is not None and button.isVisible()
        ]
        assert [button.x() for button in toolbar_buttons] == sorted(
            button.x() for button in toolbar_buttons
        )
    assert (
        workspace.module_commit_toolbar.sizePolicy().horizontalPolicy()
        == QSizePolicy.Policy.Preferred
    )

    # 平台字体不同导致窗口最小宽度不同（Windows 上窗口缩不到 480）：
    # 不变量是工具栏按钮永不被裁剪——放不下时必须收进扩展菜单。
    workspace.resize(480, 520)
    qtbot.wait(40)
    all_actions_visible = all(
        workspace.module_list_toolbar.widgetForAction(action).isVisible()
        for action in workspace.module_list_toolbar.actions()
    )
    extension = workspace.module_list_toolbar.findChild(
        QToolButton,
        "qt_toolbar_ext_button",
    )
    assert all_actions_visible or (
        extension is not None and extension.isVisible()
    )


def test_qt_configuration_uses_responsive_toolbars_splitter_and_long_tooltips(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    long_path = "/含 空格/中文项目路径/" + "深层目录/" * 20 + "subjects.csv"
    config.set_constant("DATA_ROOT", long_path)
    workspace._refresh_constants()
    long_label = "功能质量控制模块_长中文标签_" + "模块" * 24
    assert workspace.add_module("LongQC", long_label)
    workspace.resize(640, 520)
    workspace.show()
    workspace.activateWindow()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)

    project_toolbar = workspace.findChild(QToolBar, "configProjectToolbar")
    module_splitter = workspace.findChild(QSplitter, "configModuleSplitter")
    editor_scroll = workspace.findChild(QScrollArea, "configModuleEditorScroll")
    module_toolbar = workspace.findChild(QToolBar, "configModuleCommitActions")
    assert project_toolbar is workspace.project_toolbar
    assert not project_toolbar.isMovable()
    assert not project_toolbar.isFloatable()
    assert module_splitter is workspace.module_splitter
    assert not module_splitter.isCollapsible(0)
    assert not module_splitter.isCollapsible(1)
    assert editor_scroll is workspace.module_editor_scroll
    assert editor_scroll.widgetResizable()
    assert module_toolbar is workspace.module_commit_toolbar
    assert workspace.score_table.horizontalHeader().sectionResizeMode(0) == (
        QHeaderView.ResizeMode.Interactive
    )
    assert workspace.score_table.columnWidth(0) == (
        workspace.score_table.horizontalHeader().defaultSectionSize()
    )
    assert workspace.tag_editor.findChild(QScrollArea) is None
    assert workspace.constants_table.item(0, 1).toolTip() == long_path
    selected_item = workspace.module_list.currentItem()
    assert selected_item.text() == ""
    assert selected_item.data(workspace.MODULE_LABEL_ROLE) == long_label
    assert long_label in selected_item.toolTip()
    row_widget = workspace.module_list.itemWidget(selected_item)
    identity = row_widget.findChild(QLabel, "moduleRowIdentity")
    assert identity is not None
    assert identity.text() == f"{long_label} · LongQC · 只读"
    assert row_widget.findChild(QLabel, "moduleRowTitle") is None
    assert row_widget.findChild(QLabel, "moduleRowDetail") is None
    assert long_label in identity.toolTip()
    assert workspace.project_list.horizontalScrollBarPolicy() == Qt.ScrollBarAsNeeded
    assert workspace.project_path_preview.toolTip() == str(config.current_project.path)

    actions = (
        workspace.load_project_action,
        workspace.new_project_action,
        workspace.import_project_action,
        workspace.save_module_action,
        workspace.import_module_action,
        workspace.export_module_action,
    )
    assert all(action.shortcut().toString() for action in actions)
    assert all(
        not button.autoRaise()
        for button in (
            workspace.new_project_button,
            workspace.import_project_button,
            workspace.load_project_button,
            workspace.new_module_button,
            workspace.import_module_button,
            workspace.save_module_button,
            workspace.export_module_button,
        )
    )
    workspace.module_label.setText("键盘保存后的模块标签")
    workspace.module_label.setFocus()
    qtbot.waitUntil(workspace.module_label.hasFocus)
    qtbot.keyClick(
        workspace.module_label,
        Qt.Key.Key_S,
        Qt.KeyboardModifier.ControlModifier,
    )
    saved = next(module for module in config.modules() if module.name == "LongQC")
    assert saved.label == "键盘保存后的模块标签"

    workspace.module_label.setText("隐藏模块页不应响应保存快捷键")
    workspace.tabs.setCurrentWidget(workspace.subjects_tab)
    # The import page keeps settings only; its rows open in a separate window.
    workspace.subjects_tab.source_path_edit.setFocus()
    qtbot.waitUntil(workspace.subjects_tab.source_path_edit.hasFocus)
    qtbot.keyClick(
        workspace.subjects_tab.source_path_edit,
        Qt.Key.Key_S,
        Qt.KeyboardModifier.ControlModifier,
    )
    saved = next(module for module in config.modules() if module.name == "LongQC")
    assert saved.label == "键盘保存后的模块标签"

    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    # 平台字体不同导致窗口最小宽度不同（Windows 上窗口缩不到 480）：
    # 不变量是工具栏按钮永不被裁剪——放不下时必须收进扩展菜单。
    workspace.resize(480, 520)
    qtbot.wait(40)
    all_actions_visible = all(
        workspace.module_list_toolbar.widgetForAction(action).isVisible()
        for action in workspace.module_list_toolbar.actions()
    )
    extension = workspace.module_list_toolbar.findChild(
        QToolButton,
        "qt_toolbar_ext_button",
    )
    assert all_actions_visible or (
        extension is not None and extension.isVisible()
    )


def test_project_load_runs_in_background_and_keeps_qt_responsive(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.create_project("SECOND", tmp_path)
    workspace.refresh()
    workspace.project_list.setCurrentItem(
        workspace.project_list.findItems("SAMPLE", Qt.MatchExactly)[0]
    )
    real_load = config.load_project
    started = Event()
    release = Event()

    def delayed_load(name, *, notify=True):
        started.set()
        release.wait(2)
        return real_load(name, notify=notify)

    monkeypatch.setattr(config, "load_project", delayed_load)
    event_loop_progress = []
    project_event_threads = []
    config.project_service.event_bus.subscribe(
        EventType.PROJECT_CHANGED,
        lambda _event: project_event_threads.append(get_ident()),
    )
    gui_thread = get_ident()
    QTimer.singleShot(0, lambda: event_loop_progress.append(True))

    qtbot.mouseClick(workspace.load_project_button, Qt.LeftButton)
    qtbot.waitUntil(started.is_set, timeout=2000)
    qtbot.waitUntil(lambda: bool(event_loop_progress), timeout=2000)

    assert workspace.io_task_controller.busy
    assert "正在加载项目" in workspace.status_label.text()
    assert not workspace.tabs.isEnabled()

    release.set()
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    assert config.current_project.name == "SAMPLE"
    assert workspace.project_list.currentItem().text() == "SAMPLE"
    assert workspace.project_combo.currentText() == "SAMPLE"
    assert workspace.subjects_tab.current_row_count == 2
    assert workspace.subject_model.rowCount() == 0
    assert project_event_threads == [gui_thread]


def test_qc_list_import_page_is_composed_without_old_immediate_write_buttons(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)

    assert workspace.subjects_tab.configuration is config
    assert workspace.subjects_tab.preview_table.editTriggers() == (
        QAbstractItemView.EditTrigger.NoEditTriggers
    )
    assert not hasattr(workspace, "replace_subjects_button")
    assert not hasattr(workspace, "merge_rows_button")
    assert not hasattr(workspace, "merge_columns_button")


def test_module_export_runs_in_background_and_reports_completion(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    output = tmp_path / "exported-module.json"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args, **_kwargs: (str(output), "JSON files (*.json)"),
    )
    real_export = config.export_module
    started = Event()
    release = Event()

    def delayed_export(name, path):
        started.set()
        release.wait(2)
        return real_export(name, path)

    monkeypatch.setattr(config, "export_module", delayed_export)

    qtbot.mouseClick(workspace.export_module_button, Qt.LeftButton)
    qtbot.waitUntil(started.is_set, timeout=2000)
    assert workspace.io_task_controller.busy
    assert "正在导出质控模块" in workspace.status_label.text()
    assert not output.exists()

    release.set()
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    assert output.exists()
    assert "导出完成" in workspace.status_label.text()


def test_project_workspace_copies_editable_constant_and_module_templates(
    qtbot,
    tmp_path,
) -> None:
    templates = TemplateService(tmp_path / "install")
    templates.set_constant("DATA_ROOT", "/template")
    source = templates.add_module(
        QCModule(
            name="AnatQC",
            label="Template label",
            code="freeview {image}",
            button={"help": "SOP"},
        ),
        display_order=10,
    )
    config = ConfigurationService(
        ProjectService(tmp_path / "install" / "projects.json"),
        TableService(),
    )
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(
        pd.DataFrame({"easyqcid": ["SUB001"], "image": ["/data/1.nii.gz"]})
    )
    language = LanguageController(
        settings=QSettings(
            str(tmp_path / "language.ini"),
            QSettings.IniFormat,
        )
    )
    workspace = QtProjectConfigWorkspace(
        config,
        templates=templates,
        project_templates=ProjectTemplateService(templates),
        language=language,
    )
    qtbot.addWidget(workspace)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    workspace.resize(980, 720)
    workspace.show()

    workspace.tabs.setCurrentWidget(workspace.constants_tab)
    assert workspace.constant_from_template_button.isVisible()
    qtbot.mouseClick(workspace.constant_from_template_button, Qt.LeftButton)
    constant_dialog = workspace.constant_template_dialog
    assert constant_dialog is not None
    qtbot.mouseClick(constant_dialog.cancel_button, Qt.LeftButton)
    assert config.constants() == {}

    qtbot.mouseClick(workspace.constant_from_template_button, Qt.LeftButton)
    constant_dialog = workspace.constant_template_dialog
    constant_dialog.candidate_name.setText("PROJECT_ROOT")
    constant_dialog.candidate_value.setText("/project")
    qtbot.mouseClick(constant_dialog.copy_button, Qt.LeftButton)
    assert config.constants()["PROJECT_ROOT"] == "/project"
    assert templates.constants() == {"DATA_ROOT": "/template"}

    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    assert workspace.module_from_template_button.isVisible()
    qtbot.mouseClick(workspace.module_from_template_button, Qt.LeftButton)
    module_dialog = workspace.module_template_dialog
    assert module_dialog is not None
    module_dialog.editor.module_name.setText("ProjectAnatQC")
    module_dialog.editor.module_label.setText("Project label")
    qtbot.mouseClick(module_dialog.copy_button, Qt.LeftButton)

    copied = next(
        module
        for module in config.modules()
        if module.name == "ProjectAnatQC"
    )
    assert copied.label == "Project label"
    assert copied.button == {"help": "SOP"}
    assert templates.module(source.module_id).module.name == "AnatQC"
    assert templates.module(source.module_id).module.label == "Template label"


def test_save_module_as_template_requires_template_service(qtbot, tmp_path) -> None:
    workspace, _config = _workspace(qtbot, tmp_path)

    assert not workspace.save_module_template_action.isEnabled()

    workspace._save_module_as_template()

    assert "模板服务不可用" in workspace.error_label.text()


def _workspace_with_templates(qtbot, tmp_path):
    templates = TemplateService(tmp_path / "install")
    config = ConfigurationService(
        ProjectService(tmp_path / "install" / "projects.json"),
        TableService(),
    )
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(pd.DataFrame({"easyqcid": ["SUB001"]}))
    language = LanguageController(
        settings=QSettings(
            str(tmp_path / "language.ini"),
            QSettings.IniFormat,
        )
    )
    workspace = QtProjectConfigWorkspace(
        config,
        templates=templates,
        project_templates=ProjectTemplateService(templates),
        language=language,
    )
    qtbot.addWidget(workspace)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    return workspace, config, templates


def _constant_template_button(workspace, name: str):
    row = _constant_row(workspace, name)
    actions = workspace.constants_table.cellWidget(row, 2)
    return actions.layout().itemAt(2).widget()


def _constant_delete_button(workspace, name: str):
    row = _constant_row(workspace, name)
    actions = workspace.constants_table.cellWidget(row, 2)
    return actions.layout().itemAt(3).widget()


def test_constant_row_save_as_template_confirms_creates_and_overwrites(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config, templates = _workspace_with_templates(qtbot, tmp_path)
    config.set_constant("DATA_ROOT", "/data")
    workspace._refresh_constants()
    workspace.tabs.setCurrentWidget(workspace.constants_tab)
    workspace.show()

    questions: list[tuple] = []

    def accept(*args, **kwargs):
        questions.append(args)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", accept)
    template_button = _constant_template_button(workspace, "DATA_ROOT")
    assert template_button.isEnabled()
    qtbot.mouseClick(template_button, Qt.LeftButton)

    assert questions[0][1] == "保存常量模板"
    assert "将常量 DATA_ROOT" in questions[0][2]
    assert templates.constants() == {"DATA_ROOT": "/data"}
    assert "常量模板已保存" in workspace.status_label.text()

    config.set_constant("DATA_ROOT", "/updated")
    workspace._refresh_constants()

    def refuse(*args, **kwargs):
        questions.append(args)
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", refuse)
    template_button = _constant_template_button(workspace, "DATA_ROOT")
    qtbot.mouseClick(template_button, Qt.LeftButton)
    assert questions[1][1] == "覆盖常量模板"
    assert "同名常量模板 DATA_ROOT" in questions[1][2]
    assert templates.constants() == {"DATA_ROOT": "/data"}

    monkeypatch.setattr(QMessageBox, "question", accept)
    qtbot.mouseClick(template_button, Qt.LeftButton)
    assert templates.constants() == {"DATA_ROOT": "/updated"}


def test_constant_delete_requires_confirmation(qtbot, tmp_path, monkeypatch) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.set_constant("DATA_ROOT", "/data")
    workspace._refresh_constants()

    questions: list[tuple] = []

    def refuse(*args, **kwargs):
        questions.append(args)
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", refuse)
    delete_button = _constant_delete_button(workspace, "DATA_ROOT")
    qtbot.mouseClick(delete_button, Qt.LeftButton)
    assert questions[0][1] == "删除常量"
    assert "删除常量 DATA_ROOT" in questions[0][2]
    assert config.constants() == {"DATA_ROOT": "/data"}

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.Yes,
    )
    qtbot.mouseClick(delete_button, Qt.LeftButton)
    assert config.constants() == {}


def test_project_workspace_saves_module_as_template_and_overwrites_on_confirm(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    templates = TemplateService(tmp_path / "install")
    config = ConfigurationService(
        ProjectService(tmp_path / "install" / "projects.json"),
        TableService(),
    )
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(pd.DataFrame({"easyqcid": ["SUB001"]}))
    language = LanguageController(
        settings=QSettings(
            str(tmp_path / "language.ini"),
            QSettings.IniFormat,
        )
    )
    workspace = QtProjectConfigWorkspace(
        config,
        templates=templates,
        project_templates=ProjectTemplateService(templates),
        language=language,
    )
    qtbot.addWidget(workspace)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    workspace.resize(980, 720)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    assert workspace.add_module("FuncQC", "功能质控")
    assert workspace.save_module_template_action.isEnabled()

    questions: list[tuple] = []

    def record_and_accept(*args, **kwargs):
        questions.append(args)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", record_and_accept)
    qtbot.mouseClick(workspace.save_module_template_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: "模块模板已保存" in workspace.status_label.text(),
        timeout=2000,
    )
    assert questions[0][1] == "保存模块模板"
    assert "将当前模块 FuncQC" in questions[0][2]
    records = templates.modules().records
    assert [record.module.name for record in records] == ["FuncQC"]
    module_id = records[0].module_id
    assert templates.module(module_id).module.label == "功能质控"
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)

    workspace.module_label.setText("更新后的标签")

    def record_and_refuse(*args, **kwargs):
        questions.append(args)
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", record_and_refuse)
    qtbot.mouseClick(workspace.save_module_template_button, Qt.LeftButton)
    assert len(questions) == 2
    assert questions[1][1] == "覆盖模块模板"
    assert "同名模板 FuncQC" in questions[1][2]
    assert templates.module(module_id).module.label == "功能质控"

    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.Yes,
    )
    qtbot.mouseClick(workspace.save_module_template_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: (
            templates.module(module_id).module.label == "更新后的标签"
            and not workspace.io_task_controller.busy
            and "模块模板已保存" in workspace.status_label.text()
        ),
        timeout=2000,
    )
    assert [record.module_id for record in templates.modules().records] == [
        module_id
    ]


def test_project_template_copy_dialog_keeps_conflict_visible(
    qtbot,
    tmp_path,
) -> None:
    templates = TemplateService(tmp_path / "install")
    templates.set_constant("site", "template")
    config = ConfigurationService(
        ProjectService(tmp_path / "install" / "projects.json"),
        TableService(),
    )
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(
        pd.DataFrame({"easyqcid": ["SUB001"], "site": ["A"]})
    )
    language = LanguageController(
        settings=QSettings(
            str(tmp_path / "language.ini"),
            QSettings.IniFormat,
        )
    )
    workspace = QtProjectConfigWorkspace(
        config,
        templates=templates,
        project_templates=ProjectTemplateService(templates),
        language=language,
    )
    qtbot.addWidget(workspace)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)

    workspace.constant_from_template_button.click()
    dialog = workspace.constant_template_dialog
    qtbot.mouseClick(dialog.copy_button, Qt.LeftButton)

    assert dialog.isVisible()
    assert "site" in dialog.error_label.text()
    assert config.constants() == {}


def test_module_toolbar_buttons_keep_text_width_in_narrow_windows(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.add_module("AnatQC", "Anatomical QC")
    for index in range(workspace.tabs.count()):
        if workspace.tabs.widget(index) is workspace.modules_tab:
            workspace.tabs.setCurrentIndex(index)
    workspace.module_list.setCurrentRow(0)
    workspace.show()
    workspace.resize(820, 640)
    qtbot.wait(80)

    for toolbar in (
        workspace.module_list_footer_toolbar,
        workspace.module_commit_toolbar,
    ):
        for button in toolbar.findChildren(QToolButton):
            text = button.text()
            if not text:
                continue
            needed = button.fontMetrics().horizontalAdvance(text) + 20
            assert button.width() >= needed, (text, button.width(), needed)

    save = workspace.save_module_button
    assert save.text() == "保存模块"
    position = save.mapTo(workspace.modules_tab, QPoint(0, 0))
    assert position.x() >= 0
    assert position.x() + save.width() <= workspace.modules_tab.width()


def test_module_list_has_no_drag_and_moves_via_footer_buttons(qtbot, tmp_path) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.add_module("AnatQC", "Anatomical QC")
    config.add_module("FuncQC", "Functional QC")
    qtbot.wait(50)

    module_list = workspace.module_list
    assert module_list.dragDropMode() == QAbstractItemView.DragDropMode.NoDragDrop
    assert module_list.contextMenuPolicy() != Qt.ContextMenuPolicy.CustomContextMenu
    assert workspace.module_up_button.text() == "上移"
    assert workspace.module_down_button.text() == "下移"
    assert workspace.module_list_footer_toolbar.actions()[-2:] == [
        workspace.module_up_action,
        workspace.module_down_action,
    ]

    module_list.setCurrentRow(0)
    assert workspace._selected_module_name == "example"
    workspace.module_down_button.click()

    assert [module.name for module in config.modules()] == ["AnatQC", "example", "FuncQC"]
    assert [
        module_list.item(row).data(Qt.UserRole)
        for row in range(module_list.count())
    ] == ["AnatQC", "example", "FuncQC"]
    rebuilt_row_button = module_list.itemWidget(module_list.item(1)).findChild(
        QPushButton,
        "moduleRowStart",
    )
    assert rebuilt_row_button is workspace.module_start_buttons["example"]

    workspace.module_up_button.click()
    assert [module.name for module in config.modules()] == [
        "example",
        "AnatQC",
        "FuncQC",
    ]


def test_module_filter_with_custom_function_asks_before_saving(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    from core.custom_functions import compile_custom_function, custom_function_registry

    custom_function_registry.install(
        [compile_custom_function("def SITE_OK(site):\n    return site == 'A'")]
    )
    try:
        workspace, config = _workspace(qtbot, tmp_path)
        expression = _expression("", "formula", "SITE_OK([site])")
        questions = []
        answers = [QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes]

        def question(_parent, title, text, *args, **kwargs):
            questions.append((title, text))
            return answers.pop(0)

        monkeypatch.setattr(QMessageBox, "question", question)
        qtbot.mouseClick(workspace.set_module_filter_button, Qt.LeftButton)
        dialog = workspace._module_filter_dialog
        assert dialog is not None
        dialog.editor.set_expression(expression)
        qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
        assert questions[0][0] == "使用了自定义函数"
        assert "SITE_OK" in questions[0][1]
        assert dialog.isVisible() and dialog.apply_button.isEnabled()
        assert not workspace.module_filter_task_controller.busy

        qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
        qtbot.waitUntil(
            lambda: not workspace.module_filter_task_controller.busy,
            timeout=2000,
        )
        assert len(questions) == 2
        assert workspace.module_filter_summary.text() == "已筛选：1 条"
        module = next(m for m in config.modules() if m.name == "example")
        assert module.to_legacy_dict()["qc_filter"]["schema_version"] == 2
    finally:
        custom_function_registry.clear()
