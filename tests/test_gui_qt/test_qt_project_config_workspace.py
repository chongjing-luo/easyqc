from __future__ import annotations

import json
from pathlib import Path
from threading import Event, get_ident

import pandas as pd
import pytest
from shiboken6 import isValid
from PySide6.QtCore import QPoint, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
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
    QTableWidgetItem,
)

from core.code_executor import default_command_mode
from core.configuration_service import ConfigurationError, ConfigurationService
from core.event_bus import EventType
from core.module_order import shuffled
from core.project_service import ProjectService
from core.project_template_service import ProjectTemplateService
from core.table_service import TableService
from core.template_service import TemplateService
from gui_qt import project_config_workspace as workspace_module
from gui_qt.field_help import field_help_text
from gui_qt.theme import PALETTE
from gui_qt.i18n import LanguageController
from gui_qt.project_config_workspace import QtProjectConfigWorkspace
from gui_qt.template_copy_dialogs import ModuleTemplateCopyDialog
from gui_qt.theme import apply_easyqc_theme
from models.qcmodule import CommandGroup, QCModule, Score, Tag
from tests.test_gui_qt.test_command_debug_dialog import choose_mode
from tests.test_gui_qt.test_module_score_table import (
    never_expand_a_mistyped_count,
)
from models.table_view_state import (
    FilterCondition,
    FilterExpression,
    FilterGroup,
    SortRule,
    filter_expression_to_json_object,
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
    # Qt hides toolbar items that do not fit behind the toolbar's "»" button.
    # With a wider font (Windows) 640 px is not enough for the project info
    # toolbar, so widen the window until every button is shown.
    for width in (640, 800, 1000, 1400):
        workspace.resize(width, 520)
        qtbot.wait(50)
        if all(
            button.isVisible()
            for button in (
                workspace.new_project_button,
                workspace.import_project_button,
                workspace.load_project_button,
            )
        ):
            break
    assert workspace.new_project_button.isVisible()
    assert workspace.import_project_button.isVisible()
    assert workspace.load_project_button.isVisible()
    assert workspace.project_name_preview.isReadOnly()
    assert workspace.project_path_preview.isReadOnly()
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
    assert workspace.error_text == "常量与名单中的列重名: site"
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
    qapp,
    qtbot,
    tmp_path,
) -> None:
    # The width of the actions follows the buttons as the theme draws them.
    apply_easyqc_theme(qapp)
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
    # Its width follows the buttons' texts: none of them is cut off.
    assert header.sectionResizeMode(2) == QHeaderView.ResizeMode.Fixed
    for button in (edit_button, template_button, delete_button):
        assert button.width() >= button.minimumSizeHint().width()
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
    # With a wider font (Windows) 480 px leaves the value column narrower than
    # the name column, so widen the window until it has more.
    for width in (480, 640, 800, 1000):
        workspace.resize(width, 520)
        qtbot.wait(50)
        if table.columnWidth(1) > table.columnWidth(0):
            break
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


@pytest.mark.parametrize(
    ("language", "score", "tag"),
    [
        ("zh_CN", ("Quality", "Poor,Fair,Good"), ("Needs review",)),
        ("en", ("Quality", "Poor,Fair,Good"), ("Needs review",)),
    ],
)
def test_new_module_defaults_are_english_in_every_interface_language(
    qtbot,
    tmp_path,
    language,
    score,
    tag,
) -> None:
    """Starter rating data is English whatever the interface language is
    (the user asked for this on 2026-12-19; before it followed the UI)."""

    workspace, _config = _workspace(qtbot, tmp_path)
    workspace.language.set_language(language)
    workspace._prepare_new_module()

    def row(index: int) -> tuple[str, str]:
        return (
            workspace.score_table.item(index, 0).text(),
            workspace.score_table.item(index, 1).text(),
        )

    assert workspace.score_table.rowCount() == 1
    assert row(0) == score
    assert workspace.tag_editor.tags() == tag
    qtbot.mouseClick(workspace.add_score_button, Qt.LeftButton)
    assert row(1) == score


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
    assert workspace.view_filtered_list_button.text() == "查看名单"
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
    assert workspace.view_filtered_list_button.isEnabled()

    qtbot.mouseClick(workspace.view_filtered_list_button, Qt.LeftButton)
    filtered_dialog = workspace._module_list_preview_dialogs[-1]

    assert worker_threads == [worker_threads[0]]
    assert filtered_dialog.table_workspace.service is prepared_services[0]
    assert filtered_dialog.table_workspace.applied_state.effective_filter == _expression()
    assert filtered_dialog.table_workspace.result.matched_total == 2

    dialog_count = len(workspace._module_list_preview_dialogs)
    workspace._module_filter_revision += 1
    workspace._update_module_filter_action_state()
    assert not workspace.view_filtered_list_button.isEnabled()
    assert workspace._open_module_list_preview() is None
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


def _count_nunique(monkeypatch) -> list[str]:
    """Record the column of every ``Series.nunique`` call (the costly half of profiling)."""

    calls: list[str] = []
    real = pd.Series.nunique

    def counted(self, *args, **kwargs):
        calls.append(str(self.name))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pd.Series, "nunique", counted)
    return calls


@pytest.mark.parametrize("legacy_select_filter", [None, "SELECT easyqcid FROM df"])
def test_module_filter_slot_reads_profiles_prepared_by_the_worker(
    qtbot,
    tmp_path,
    monkeypatch,
    legacy_select_filter,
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
    if legacy_select_filter is None:
        config.save_module_filter("example", _expression(), notify=False)
    else:
        # The worker returns through its compatibility branch; the slot still
        # reads the profiles.
        module = config.modules()[0]
        module.select_filter = legacy_select_filter
        config.save_module(module, original_name="example")
    # Hold the worker just before it hands its result to the GUI slot.
    prepared = Event()
    release = Event()
    real_preview = workspace_module._PreparedModuleListPreview

    class HeldPreview(real_preview):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            if not prepared.is_set():
                prepared.set()
                release.wait(2)

    workspace = QtProjectConfigWorkspace(config, auto_refresh=False)
    qtbot.addWidget(workspace)
    monkeypatch.setattr(workspace_module, "_PreparedModuleListPreview", HeldPreview)

    workspace.refresh(config.snapshot())
    qtbot.waitUntil(prepared.is_set, timeout=2000)
    # From here on only the GUI slot and the widgets it enables touch the
    # service.
    profiling_calls = _count_nunique(monkeypatch)
    release.set()
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=2000,
    )

    assert profiling_calls == []
    assert tuple(
        profile.name for profile in workspace._module_filter_profiles
    ) == ("easyqcid", "site")
    if legacy_select_filter is None:
        assert workspace.module_filter_summary.text() == "已筛选：2 条"
    else:
        assert workspace.module_filter_summary.text() == "兼容性错误：旧版筛选不可用"
    assert workspace.view_filtered_list_button.isEnabled() == (
        legacy_select_filter is None
    )
    if legacy_select_filter is None:
        qtbot.mouseClick(workspace.view_filtered_list_button, Qt.LeftButton)
        filtered_dialog = workspace._module_list_preview_dialogs[-1]
        assert filtered_dialog.table_workspace.result.matched_total == 2
    assert profiling_calls == []
    # The stub counts any profiling; the slot simply did none.
    workspace_module.TableViewService(pd.DataFrame({"probe": [1, 1]})).profiles
    assert profiling_calls == ["probe"]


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

    def save_filter(module_name, expression, *, notify=True, filter_subjects=None, expected_state=None):
        save_calls.append((module_name, expression, notify, get_ident()))
        if len(save_calls) == 1:
            save_started.set()
            save_release.wait(2)
        return real_save(
            module_name,
            expression,
            notify=notify,
            filter_subjects=filter_subjects,
            expected_state=expected_state,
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

    def delayed_save(module_name, expression, *, notify=True, filter_subjects=None, expected_state=None):
        save_started.set()
        save_release.wait(2)
        return real_save(
            module_name,
            expression,
            notify=notify,
            filter_subjects=filter_subjects,
            expected_state=expected_state,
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
        filter_subjects=None,
        expected_state=None,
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
    assert not workspace.view_filtered_list_button.isEnabled()
    assert workspace._open_module_list_preview() is None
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
    assert workspace.view_filtered_list_button.isEnabled()

    save_started = Event()
    save_release = Event()
    real_save = config.save_module_filter

    def delayed_save(module_name, expression, *, notify=True, filter_subjects=None, expected_state=None):
        save_started.set()
        save_release.wait(2)
        return real_save(
            module_name,
            expression,
            notify=notify,
            filter_subjects=filter_subjects,
            expected_state=expected_state,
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
    # Qt hides toolbar items that do not fit behind the toolbar's "»" button.
    # With a wider font (Windows) 640 px is not enough for the module list
    # toolbar, so widen the window until every button is shown.
    for width in (640, 800, 1000, 1400):
        workspace.resize(width, 560)
        qtbot.wait(50)
        if all(
            button.isVisible()
            for button in (
                workspace.new_module_button,
                workspace.import_module_button,
            )
        ):
            break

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

    # 命令组编辑器：每组一行，等宽字体显示命令首行；完整命令在调试窗口里编辑，
    # 调试窗口的命令框等宽、不换行、可横向滚动
    command_editor = workspace.command_editor
    assert len(command_editor.cards) == 1
    card = command_editor.cards[0]
    fixed_family = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    assert card.summary_label.font().family() == fixed_family
    dialog = command_editor.open_debug(card)
    assert isinstance(dialog.code_edit, QPlainTextEdit)
    assert dialog.code_edit.lineWrapMode() == QPlainTextEdit.LineWrapMode.NoWrap
    assert dialog.code_edit.font().family() == fixed_family
    assert "easyqcid" in dialog.code_edit.placeholderText()
    dialog.discard()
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

    long_command = (
        "viewer --input {image} --title {easyqcid} " + "--very-long-option value " * 30
    )
    card.set_values(long_command, "direct")
    qtbot.waitUntil(lambda: card.summary_label.text().endswith("…"), timeout=2000)
    assert card.summary_label.toolTip() == long_command.strip()
    assert card.summary_label.width() <= card.width()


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


def test_module_actions_follow_selection_after_new_module_form(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """Delete Module must never be a silent no-op."""

    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    selection_actions = (
        workspace.delete_module_action,
        workspace.export_module_action,
        workspace.module_up_action,
        workspace.module_down_action,
    )
    assert workspace._selected_module_name == "example"
    assert all(action.isEnabled() for action in selection_actions)

    # "New module" clears the editor; the list must not keep showing a
    # highlighted row that the footer actions no longer act on.
    workspace._prepare_new_module()
    assert workspace._selected_module_name is None
    assert workspace.module_list.currentRow() == -1
    assert not any(action.isEnabled() for action in selection_actions)

    # Clicking the previously highlighted row selects it again.
    workspace.module_list.setCurrentRow(0)
    assert workspace._selected_module_name == "example"
    assert all(action.isEnabled() for action in selection_actions)

    # A direct call without a selection reports why instead of returning.
    workspace._prepare_new_module()
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: pytest.fail("no confirmation without a module"),
    )
    workspace._delete_selected_module()
    assert workspace.error_label.text() == "请先在模块列表中选择要删除的模块"
    assert [module.name for module in config.modules()] == ["example"]

    # A confirmed delete removes the module and selects a remaining one.
    assert workspace.add_module("FuncQC", "Functional QC")
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.Yes,
    )
    workspace._delete_selected_module()
    assert [module.name for module in config.modules()] == ["example"]
    assert workspace.error_label.text() == ""
    assert workspace._selected_module_name == "example"
    assert all(action.isEnabled() for action in selection_actions)

    # The last module can be deleted too; the page then has no module.
    workspace._delete_selected_module()
    assert config.modules() == ()
    assert workspace.error_label.text() == ""
    assert workspace._selected_module_name is None
    assert workspace.module_list.count() == 0
    assert not any(action.isEnabled() for action in selection_actions)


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
    assert "模块已存在: example" in workspace.error_label.text()
    assert len(config.modules()) == 4


def test_module_execution_mode_roundtrips_interper(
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
    assert card.values() == ("", default_command_mode())

    workspace.module_name.setText("ShellQC")
    workspace.module_label.setText("Shell QC")
    # 命令和执行方式在调试窗口里改，「应用并保存模块」写回这一行并保存；保存后表单重载，行重建
    qtbot.mouseClick(card.debug_button, Qt.LeftButton)
    dialog = editor.debug_window(card)
    assert dialog is not None and dialog.mode_combo.currentData() == default_command_mode()
    dialog.code_edit.setPlainText("viewer {image} | report")
    choose_mode(dialog, "shell")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert editor.debug_window() is None
    assert editor.cards[0].values() == ("viewer {image} | report", "shell")
    assert editor.cards[0].mode_label.text() == editor.language.tr("cross.command_mode_shell")
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)

    stored = next(m for m in config.modules() if m.name == "ShellQC")
    assert stored.interper == "shell"
    assert stored.code == "viewer {image} | report"
    assert editor.cards[0].values()[1] == "shell"

    baseline = workspace._module_form_signature()
    dialog = editor.open_debug(editor.cards[0])
    choose_mode(dialog, "direct")
    # 未加引号的 | 在直接模式下会被保存校验拦截，切直接时换成干净命令
    dialog.code_edit.setPlainText("viewer {image}")
    dialog.apply()
    assert workspace._module_form_signature() != baseline
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)
    stored = next(m for m in config.modules() if m.name == "ShellQC")
    assert stored.interper == "direct"
    assert editor.cards[0].values()[1] == "direct"

    # 直接模式 + 未加引号的 Shell 分隔符：弹框警告，取消则不保存
    editor.cards[0].set_values("viewer {image} | report", "direct")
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
    assert editor.groups() == (
        ("freeview {image}", "shell"),
        ("TMP=$(mktemp /tmp/x.XXXX)", "shell"),
    )

    # 第一组切直接执行；「添加命令组」打开新组的调试窗口，应用后才加入第三组
    editor.cards[0].set_values("freeview {image}", "direct")
    qtbot.mouseClick(editor.add_button, Qt.LeftButton)
    assert len(editor.cards) == 2
    dialog = editor.debug_window()
    dialog.code_edit.setPlainText("open ${report}")
    choose_mode(dialog, "shell")
    dialog.apply()
    assert len(editor.cards) == 3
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
    editor.cards[0].set_values("viewer {image}", "direct")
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
    # The module list toolbar holds two buttons of 144 px here: widen the
    # window until it has room for them.
    for width in (640, 800, 1000, 1400):
        workspace.resize(width, 560)
        qtbot.wait(50)
        if all(
            button.isVisible()
            for button in (
                workspace.new_module_button,
                workspace.import_module_button,
            )
        ):
            break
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


def test_template_dialogs_without_a_template_service_say_so_in_both_languages(
    qtbot,
    tmp_path,
) -> None:
    workspace, _config = _workspace(qtbot, tmp_path)

    # 中文界面：提示是中文，并且不开对话框
    workspace._open_constant_template_dialog()
    assert workspace.constant_template_dialog is None
    assert workspace.constant_error_label.text() == "模板服务不可用"
    assert workspace.error_label.text() == "模板服务不可用"
    workspace._open_module_template_dialog()
    assert workspace.module_template_dialog is None
    assert workspace.error_label.text() == "模板服务不可用"

    # 英文界面：新设的文字在下一次显示时翻成英文（绘制的路径与这里调的是同一个）
    workspace.language.set_language("en")
    workspace._open_constant_template_dialog()
    workspace.language.localize_widget_tree(workspace)
    assert workspace.constant_error_label.text() == (
        "Template service is not available"
    )
    assert workspace.error_label.text() == "Template service is not available"
    workspace._open_module_template_dialog()
    workspace.language.localize_widget_tree(workspace)
    assert workspace.error_label.text() == "Template service is not available"
    assert workspace.module_template_dialog is None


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


def test_new_module_closes_previous_viewers_by_default(qtbot, tmp_path) -> None:
    """Viewer windows must not pile up by default."""

    workspace, config = _workspace(qtbot, tmp_path)
    assert config.modules()[0].control is True

    workspace._prepare_new_module()
    assert workspace.module_control.isChecked()
    tooltip = workspace.module_control.toolTip()
    assert "open -a" in tooltip
    assert "Contents/MacOS" in tooltip
    workspace.language.set_language("en")
    english = workspace.language.translate_source(tooltip)
    assert "cannot be closed" in english

    # Existing modules keep what they saved.
    assert workspace.add_module("ViewOnly", "View only")
    module = next(item for item in config.modules() if item.name == "ViewOnly")
    assert module.control is True


def _module_form_values(workspace) -> dict:
    """The module form as the person sees it: every editing control."""

    def cell(row: int, column: int) -> str:
        item = workspace.score_table.item(row, column)
        return item.text() if item is not None else ""

    return {
        "name": workspace.module_name.text(),
        "label": workspace.module_label.text(),
        "rater": workspace.module_rater.text(),
        "scores": [
            [cell(row, column) for column in range(workspace.score_table.columnCount())]
            for row in range(workspace.score_table.rowCount())
        ],
        "tags": workspace.tag_editor.tags(),
        "commands": workspace.command_editor.groups(),
        "control": workspace.module_control.isChecked(),
    }


def _edit_module_form(workspace) -> dict:
    """Change every editing control of the loaded module; return what they show."""

    workspace.module_label.setText("未保存的模块标签")
    workspace.module_rater.setText("rater2")
    workspace.score_table.item(0, 0).setText("未保存的评分项")
    workspace.tag_editor.set_tags(("未保存的标签",))
    workspace.command_editor.add_group("echo unsaved", "direct")
    workspace.module_control.setChecked(not workspace.module_control.isChecked())
    return _module_form_values(workspace)


def test_same_project_refresh_keeps_unsaved_module_edits(qtbot, tmp_path) -> None:
    """A context refresh that stays in the project must not reload the form."""

    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(0)
    assert workspace._selected_module_name == "example"
    edited = _edit_module_form(workspace)
    assert workspace._module_form_signature() != workspace._module_form_baseline

    workspace.refresh(config.snapshot(), keep_unsaved_module_edits=True)

    assert _module_form_values(workspace) == edited
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "example"
    assert workspace.module_list.currentRow() == 0
    assert workspace.module_list.count() == 2


def test_selecting_another_module_asks_before_unsaved_edits_are_dropped(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    workspace, _config = _workspace(qtbot, tmp_path)
    workspace.resize(640, 520)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(0)
    edited = _edit_module_form(workspace)
    assert workspace._module_form_signature() != workspace._module_form_baseline

    # "继续编辑": the edited module stays selected and nothing is lost.
    workspace.module_list.setCurrentRow(1)
    assert unsaved_question.asked == ["example 的修改还没有保存。要保存吗？"]
    qtbot.waitUntil(lambda: workspace.module_list.currentRow() == 0)
    assert _module_form_values(workspace) == edited
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "example"
    assert workspace.module_list.currentRow() == 0
    assert workspace.module_list.selectedItems() == [workspace.module_list.item(0)]

    # A real click on another row is refused the same way.
    target = workspace.module_list.visualItemRect(workspace.module_list.item(1))
    qtbot.mouseClick(
        workspace.module_list.viewport(),
        Qt.LeftButton,
        pos=QPoint(target.left() + 12, target.center().y()),
    )
    assert len(unsaved_question.asked) == 2
    qtbot.waitUntil(lambda: workspace.module_list.currentRow() == 0)
    assert workspace.module_list.currentRow() == 0
    assert workspace.module_list.selectedItems() == [workspace.module_list.item(0)]
    assert _module_form_values(workspace) == edited

    # So is moving down with the keyboard.
    workspace.module_list.setFocus()
    qtbot.keyClick(workspace.module_list, Qt.Key_Down)
    assert len(unsaved_question.asked) == 3
    qtbot.waitUntil(lambda: workspace.module_list.currentRow() == 0)
    assert workspace.module_list.currentRow() == 0
    assert workspace.module_list.selectedItems() == [workspace.module_list.item(0)]
    assert _module_form_values(workspace) == edited

    # "不保存": the switch goes through and the form shows the other module.
    unsaved_question.answer = "discard"
    workspace.module_list.setCurrentRow(1)
    assert workspace.module_list.currentRow() == 1
    assert workspace._selected_module_name == "FuncQC"
    assert workspace.module_label.text() == "功能质控"
    assert not workspace.has_unsaved_module_edits()


def test_saving_from_the_question_stores_the_edits_and_shows_the_chosen_module(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.resize(640, 520)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(0)
    _edit_module_form(workspace)
    # A new name too: the list is rebuilt and the chosen module found again.
    workspace.module_name.setText("renamed")
    unsaved_question.answer = "save"

    target = workspace.module_list.visualItemRect(workspace.module_list.item(1))
    qtbot.mouseClick(
        workspace.module_list.viewport(),
        Qt.LeftButton,
        pos=QPoint(target.left() + 12, target.center().y()),
    )

    qtbot.waitUntil(lambda: workspace._selected_module_name == "FuncQC")
    assert len(unsaved_question.asked) == 1
    assert [(module.name, module.label) for module in config.modules()] == [
        ("renamed", "未保存的模块标签"),
        ("FuncQC", "功能质控"),
    ]
    assert workspace.module_label.text() == "功能质控"
    assert not workspace.has_unsaved_module_edits()
    assert _selected_module_rows(workspace) == [1]


def test_a_failed_save_from_the_question_stays_on_the_edited_module(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(0)
    before = config.modules()
    workspace.module_name.setText("FuncQC")
    edited = _module_form_values(workspace)
    unsaved_question.answer = "save"

    workspace.module_list.setCurrentRow(1)

    qtbot.waitUntil(lambda: workspace.module_list.currentRow() == 0)
    assert workspace.error_label.text() == "模块名重复"
    assert config.modules() == before
    assert _module_form_values(workspace) == edited
    assert workspace._selected_module_name == "example"

    # Creating a module instead is refused the same way.
    workspace.new_module_button.click()
    assert _module_form_values(workspace) == edited
    assert workspace._selected_module_name == "example"

    # Once the edits are dropped, their error does not stay on the next module.
    unsaved_question.answer = "discard"
    workspace.module_list.setCurrentRow(1)
    assert workspace._selected_module_name == "FuncQC"
    assert workspace.error_label.text() == ""


def test_new_module_button_asks_before_unsaved_edits_are_dropped(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    edited = _edit_module_form(workspace)

    workspace.new_module_button.click()
    assert unsaved_question.asked == ["example 的修改还没有保存。要保存吗？"]
    assert _module_form_values(workspace) == edited
    assert workspace._selected_module_name == "example"

    unsaved_question.answer = "save"
    workspace.new_module_button.click()
    assert config.modules()[0].label == "未保存的模块标签"
    assert workspace._selected_module_name is None
    assert workspace.module_name.text() == ""

    # The refresh that follows a save leaves the empty form: what is typed
    # next must not end up in another module.
    workspace.refresh(config.snapshot())
    assert workspace._selected_module_name is None
    assert workspace.module_name.text() == ""
    assert _selected_module_rows(workspace) == []
    workspace.new_module_button.click()
    assert len(unsaved_question.asked) == 2


@pytest.mark.parametrize("answer", ["save", "discard", "cancel"])
def test_starting_qc_asks_about_unsaved_edits_first(
    qtbot,
    tmp_path,
    unsaved_question,
    answer: str,
) -> None:
    launched: list[tuple[str, str]] = []
    workspace, config = _workspace(
        qtbot,
        tmp_path,
        module_launcher=lambda name: launched.append((name, config.modules()[0].label)) or True,
    )
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    stored = config.modules()[0].label
    edited = _edit_module_form(workspace)
    unsaved_question.answer = answer

    workspace.module_start_buttons["example"].click()

    assert len(unsaved_question.asked) == 1
    if answer == "cancel":
        assert launched == []
        assert _module_form_values(workspace) == edited
        return
    expected = "未保存的模块标签" if answer == "save" else stored
    assert launched == [("example", expected)]
    assert workspace.module_label.text() == expected
    assert not workspace.has_unsaved_module_edits()


def test_saving_or_discarding_clears_the_gate_and_a_clean_form_switches_freely(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    assert workspace.add_module("FuncQC", "功能质控")

    # Clean form: rows switch and a refresh reloads the stored module, as before.
    workspace.module_list.setCurrentRow(1)
    assert workspace._selected_module_name == "FuncQC"
    workspace.module_list.setCurrentRow(0)
    assert workspace._selected_module_name == "example"
    stored = config.modules()[0]
    stored.label = "磁盘上的标签"
    config.save_module(stored, original_name=stored.name)
    workspace.refresh(config.snapshot(), keep_unsaved_module_edits=True)
    assert workspace.module_label.text() == "磁盘上的标签"

    # Saving the edits stores them and clears the gate.
    _edit_module_form(workspace)
    assert workspace.has_unsaved_module_edits()
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)
    assert workspace.error_label.text() == ""
    assert not workspace.has_unsaved_module_edits()
    assert config.modules()[0].label == "未保存的模块标签"

    # "放弃更改" reloads the stored module and clears the gate.
    workspace.module_label.setText("又要放弃的标签")
    assert workspace.has_unsaved_module_edits()
    qtbot.mouseClick(workspace.discard_module_button, Qt.LeftButton)
    assert not workspace.has_unsaved_module_edits()
    assert workspace.module_label.text() == "未保存的模块标签"

    workspace.module_list.setCurrentRow(1)
    assert workspace._selected_module_name == "FuncQC"
    assert unsaved_question.asked == []


# ---- N-4a (R3, T20): the remaining gaps of the dirty-form gate -------------

_SWITCH_PROJECT_REFUSAL = "请先保存或放弃当前模块修改，再切换项目"


def _type_new_module_name(workspace) -> dict:
    """Start a new module and type its name; return what the form shows."""

    workspace._prepare_new_module()
    workspace.module_name.setText("DraftQC")
    return _module_form_values(workspace)


def _module_names(workspace) -> list[str | None]:
    return [
        workspace.module_list.item(row).data(Qt.UserRole)
        for row in range(workspace.module_list.count())
    ]


def _selected_module_rows(workspace) -> list[int]:
    return [workspace.module_list.row(item) for item in workspace.module_list.selectedItems()]


def _select_project(workspace, name: str) -> None:
    workspace.project_list.setCurrentItem(
        workspace.project_list.findItems(name, Qt.MatchExactly)[0]
    )


def _importable_project_dir(tmp_path) -> Path:
    """A complete project directory that this workspace has not registered."""

    other = ConfigurationService(
        ProjectService(tmp_path / "elsewhere" / "projects.json"), TableService()
    )
    other.create_project("OTHER", tmp_path / "elsewhere")
    return other.current_project.path


def test_new_module_input_asks_before_another_module_is_selected(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    workspace, _config = _workspace(qtbot, tmp_path)
    workspace.resize(640, 520)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    assert workspace.add_module("FuncQC", "功能质控")

    # A pristine new-module form has nothing to lose: rows switch without asking.
    workspace._prepare_new_module()
    assert not workspace.has_unsaved_module_edits()
    workspace.module_list.setCurrentRow(1)
    assert unsaved_question.asked == []
    assert workspace._selected_module_name == "FuncQC"

    typed = _type_new_module_name(workspace)
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name is None
    assert workspace.module_list.currentRow() == -1

    # "继续编辑": the input stays and the list selects no module.
    workspace.module_list.setCurrentRow(0)
    assert unsaved_question.asked == ["DraftQC 的修改还没有保存。要保存吗？"]
    qtbot.waitUntil(lambda: workspace.module_list.currentRow() == -1)
    assert _module_form_values(workspace) == typed
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name is None
    assert _selected_module_rows(workspace) == []

    # A real click on a row is refused the same way.
    target = workspace.module_list.visualItemRect(workspace.module_list.item(1))
    qtbot.mouseClick(
        workspace.module_list.viewport(),
        Qt.LeftButton,
        pos=QPoint(target.left() + 12, target.center().y()),
    )
    assert len(unsaved_question.asked) == 2
    qtbot.waitUntil(lambda: workspace.module_list.currentRow() == -1)
    assert _module_form_values(workspace) == typed
    assert workspace.has_unsaved_module_edits()
    assert _selected_module_rows(workspace) == []

    # "不保存": the switch goes through and the form shows that module.
    unsaved_question.answer = "discard"
    workspace.module_list.setCurrentRow(1)
    assert workspace.module_list.currentRow() == 1
    assert workspace._selected_module_name == "FuncQC"
    assert workspace.module_label.text() == "功能质控"
    assert not workspace.has_unsaved_module_edits()


def test_new_module_input_survives_a_same_project_refresh(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    typed = _type_new_module_name(workspace)

    # The keyword of the H-3 fix is no longer what protects the form.
    workspace.refresh(config.snapshot(), keep_unsaved_module_edits=True)

    assert _module_form_values(workspace) == typed
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name is None
    assert workspace.module_list.currentRow() == -1
    assert workspace.project_combo.currentText() == "SAMPLE"

    workspace.refresh(config.snapshot())

    assert _module_form_values(workspace) == typed
    assert workspace.has_unsaved_module_edits()

    # The form stays while it is still empty too: another module must not
    # take its place just before the person types.
    workspace.discard_module_button.click()
    assert not workspace.has_unsaved_module_edits()
    workspace.refresh(config.snapshot())
    assert not workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name is None
    assert workspace.module_name.text() == ""
    assert workspace.module_list.currentRow() == -1


def test_refresh_and_move_keep_unsaved_module_edits_and_rebuild_the_list(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(1)
    assert workspace._selected_module_name == "FuncQC"
    edited = _edit_module_form(workspace)

    # "上移": the new order is on disk and in the list; the form stays as edited.
    workspace.module_up_button.click()
    assert [module.name for module in config.modules()] == ["FuncQC", "example"]
    assert _module_names(workspace) == ["FuncQC", "example"]
    assert _module_form_values(workspace) == edited
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "FuncQC"
    assert workspace.module_list.currentRow() == 0
    assert _selected_module_rows(workspace) == [0]
    assert workspace.error_label.text() == ""

    # "刷新": the list is read again from disk; the form is not.
    stored = config.modules()[1]
    assert stored.name == "example"
    stored.label = "磁盘上的标签"
    config.save_module(stored, original_name="example")
    workspace.reload_projects_button.click()
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    assert workspace.status_label.text() == "配置已加载"
    assert workspace.error_label.text() == ""
    assert _module_names(workspace) == ["FuncQC", "example"]
    assert _module_form_values(workspace) == edited
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "FuncQC"
    assert workspace.module_list.currentRow() == 0
    assert _selected_module_rows(workspace) == [0]

    # "下移": back to the stored order, same form.
    workspace.module_down_button.click()
    assert [module.name for module in config.modules()] == ["example", "FuncQC"]
    assert _module_names(workspace) == ["example", "FuncQC"]
    assert _module_form_values(workspace) == edited
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "FuncQC"
    assert workspace.module_list.currentRow() == 1
    assert _selected_module_rows(workspace) == [1]

    # The edits still save into the module they belong to.
    workspace.save_module_button.click()
    assert workspace.error_label.text() == ""
    assert not workspace.has_unsaved_module_edits()
    stored = {module.name: module for module in config.modules()}
    assert stored["FuncQC"].label == "未保存的模块标签"
    assert stored["FuncQC"].rater == "rater2"
    assert stored["example"].label == "磁盘上的标签"


def _write_module_file(path: Path, name: str, label: str) -> Path:
    """Write one exportable module file, as "导出模块" does."""

    path.write_text(
        json.dumps(QCModule(name=name, label=label, code="viewer {image}").to_legacy_dict()),
        encoding="utf-8",
    )
    return path


def test_importing_a_module_file_keeps_unsaved_module_edits_and_adds_the_row(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    source = _write_module_file(tmp_path / "qcmodule_ImportedQC.json", "ImportedQC", "Imported QC")
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(0)
    assert workspace._selected_module_name == "example"
    edited = _edit_module_form(workspace)
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: (str(source), "JSON files (*.json)"),
    )

    workspace.import_module_button.click()
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)

    assert workspace.error_label.text() == ""
    assert workspace.status_label.text() == "质控模块导入完成"
    assert _module_names(workspace) == ["example", "FuncQC", "ImportedQC"]
    imported = next(module for module in config.modules() if module.name == "ImportedQC")
    assert imported.label == "Imported QC"
    assert _module_form_values(workspace) == edited
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "example"
    assert workspace.module_list.currentRow() == 0
    assert _selected_module_rows(workspace) == [0]

    # The synchronous entry behaves the same way.
    second = _write_module_file(tmp_path / "qcmodule_SecondQC.json", "SecondQC", "Second QC")
    assert workspace.import_module(str(second))
    assert workspace.error_label.text() == ""
    assert _module_names(workspace) == ["example", "FuncQC", "ImportedQC", "SecondQC"]
    assert _module_form_values(workspace) == edited
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "example"
    assert _selected_module_rows(workspace) == [0]


_DIRECT_SHELL_WARNING = (
    "直接执行不支持 Shell 分隔符 「;」：多命令请改用 MULTICMD 与 ;| 分隔，"
    "或改用 Shell 或批处理执行（该字符放入引号内可作普通字符）"
)
_DIRECT_SHELL_COMMAND = 'printf "%s\\n" "${easyqcid}"; echo "${site}"'


def _write_module_json(path: Path, module: QCModule) -> Path:
    path.write_text(json.dumps(module.to_legacy_dict()), encoding="utf-8")
    return path


def _direct_shell_module(name: str, *, grouped: bool) -> QCModule:
    """带未加引号 ``;`` 的直接模式模块：旧的单命令写法，或两个命令组（第二组带 ``;``）。"""

    if grouped:
        return QCModule(
            name=name,
            label="Imported QC",
            code=None,
            commands={
                "1": CommandGroup("1", "viewer {image}", "direct"),
                "2": CommandGroup("2", _DIRECT_SHELL_COMMAND, "direct"),
            },
        )
    return QCModule(
        name=name, label="Imported QC", code=_DIRECT_SHELL_COMMAND, interper="direct"
    )


def _commands(module: QCModule) -> list[tuple[str | None, str]]:
    """A module's commands as ``[(code, mode), …]``, in execution order."""

    if module.commands:
        return [(group.code, group.interper) for group in module.commands.values()]
    return [(module.code, module.interper)]


def _file_commands(path: Path) -> list[tuple[str | None, str]]:
    return _commands(QCModule.from_legacy_dict(json.loads(path.read_text(encoding="utf-8"))))


def _choose_module_file(monkeypatch, source: Path) -> None:
    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: (str(source), "JSON files (*.json)"),
    )


def _import_module_file(workspace, source: Path, entry: str, qtbot):
    """Drive one import entry and settle it; returns the synchronous result.

    ``sync`` is ``import_module``; ``background`` is the toolbar button (the
    file dialog is stubbed to return ``source``).
    """

    if entry == "sync":
        return workspace.import_module(str(source))
    workspace.import_module_button.click()
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    return None


def _sync_result(entry: str, result: bool) -> bool | None:
    """What ``_import_module_file`` returns when the import ended with ``result``."""

    return result if entry == "sync" else None


@pytest.mark.parametrize("entry", ["sync", "background"])
@pytest.mark.parametrize("grouped", [False, True])
def test_importing_a_module_file_asks_before_direct_shell_syntax(
    qtbot, tmp_path, monkeypatch, entry, grouped,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    source = _write_module_json(
        tmp_path / "qcmodule_ImportedQC.json",
        _direct_shell_module("ImportedQC", grouped=grouped),
    )
    _choose_module_file(monkeypatch, source)
    before = [module.to_legacy_dict() for module in config.modules()]
    status_before = workspace.status_label.text()
    prompts: list[tuple] = []
    writes_pending_at_prompt: list[tuple[bool, object]] = []
    gui_thread = get_ident()
    answer = QMessageBox.No

    def question(*args, **kwargs):
        prompts.append(args)
        # 确认在界面线程完成，此时还没有提交写操作
        assert get_ident() == gui_thread
        writes_pending_at_prompt.append(
            (workspace.io_task_controller.busy, workspace._pending_io)
        )
        return answer

    monkeypatch.setattr(QMessageBox, "question", question)

    # 选「否」：弹过 Shell 语法警告并列出带 ; 的命令；项目不变、不报错
    # （之前留下的错误提示也不留着，免得看起来像是取消出了错）
    workspace._set_error("之前留下的错误")
    declined = _import_module_file(workspace, source, entry, qtbot)

    group = 2 if grouped else 1
    assert declined == _sync_result(entry, False)
    assert len(prompts) == 1
    assert "Shell 语法警告" in prompts[0][1]
    assert prompts[0][2] == (
        f"{workspace.language.tr('cross.command_group', index=group)}: "
        f"{_DIRECT_SHELL_WARNING}\n\n仍要保存该模块吗？"
    )
    assert writes_pending_at_prompt == [(False, None)]
    assert [module.to_legacy_dict() for module in config.modules()] == before
    assert workspace.error_label.text() == ""
    assert workspace.status_label.text() == status_before

    # 选「是」：模块进入项目，命令与文件逐字相同
    answer = QMessageBox.Yes
    accepted = _import_module_file(workspace, source, entry, qtbot)

    assert accepted == _sync_result(entry, True)
    assert len(prompts) == 2
    assert workspace.error_label.text() == ""
    stored = next(module for module in config.modules() if module.name == "ImportedQC")
    assert _commands(stored) == _file_commands(source)
    assert [module.name for module in config.modules()] == [
        payload["name"] for payload in before
    ] + ["ImportedQC"]
    assert _module_names(workspace)[-1] == "ImportedQC"
    if entry == "background":
        assert workspace.status_label.text() == "质控模块导入完成"


def test_module_file_shell_warning_numbers_groups_as_the_rejection_does(
    qtbot, tmp_path, monkeypatch,
) -> None:
    """弹框里的「命令组 N」就是保存门拒绝消息里的序号：空白组不计入。"""

    workspace, config = _workspace(qtbot, tmp_path)
    source = _write_module_json(
        tmp_path / "qcmodule_BlankQC.json",
        QCModule(
            name="BlankQC",
            label="Blank QC",
            code=None,
            commands={
                "1": CommandGroup("1", "viewer {image}", "direct"),
                "2": CommandGroup("2", "", "direct"),
                "3": CommandGroup("3", _DIRECT_SHELL_COMMAND, "direct"),
            },
        ),
    )
    _choose_module_file(monkeypatch, source)
    # 修复前的报错：Core 未经确认时对同一个文件的拒绝消息
    with pytest.raises(ConfigurationError) as info:
        config.import_module_file(source)
    prompts: list[tuple] = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: prompts.append(args) or QMessageBox.No,
    )

    assert workspace.import_module(str(source)) is False

    assert str(info.value).startswith("命令组 2: ")
    assert len(prompts) == 1
    assert prompts[0][2] == f"{info.value}\n\n仍要保存该模块吗？"


@pytest.mark.parametrize("entry", ["sync", "background"])
@pytest.mark.parametrize(
    "code, mode",
    [("viewer {image}", "direct"), ("freeview {image}; itksnap {image}", "shell")],
)
def test_importing_a_module_file_without_direct_shell_syntax_asks_nothing(
    qtbot, tmp_path, monkeypatch, entry, code, mode,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    source = _write_module_json(
        tmp_path / "qcmodule_QuietQC.json",
        QCModule(name="QuietQC", label="Quiet QC", code=code, interper=mode),
    )
    _choose_module_file(monkeypatch, source)
    prompts: list[tuple] = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: prompts.append(args) or QMessageBox.Yes,
    )

    # 直接模式的普通命令、Shell 模式的带 ; 命令：都不弹框，照常导入
    imported = _import_module_file(workspace, source, entry, qtbot)

    assert imported == _sync_result(entry, True)
    assert prompts == []
    assert workspace.error_label.text() == ""
    stored = next(module for module in config.modules() if module.name == "QuietQC")
    assert _commands(stored) == [(code, mode)]


@pytest.mark.parametrize("entry", ["sync", "background"])
@pytest.mark.parametrize(
    "content",
    [
        '[{"name": "BrokenQC", "code": "a;b"}]',
        "not json; at all",
        '{"label": "no name", "code": "a;b"}',
    ],
)
def test_importing_a_malformed_module_file_reports_as_before_and_asks_nothing(
    qtbot, tmp_path, monkeypatch, entry, content,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    source = tmp_path / "qcmodule_BrokenQC.json"
    source.write_text(content, encoding="utf-8")
    _choose_module_file(monkeypatch, source)
    before = [module.to_legacy_dict() for module in config.modules()]
    # 修复前的报错：Core 未经确认时对同一个文件的拒绝消息
    with pytest.raises(Exception) as info:
        config.import_module_file(source)
    prompts: list[tuple] = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: prompts.append(args) or QMessageBox.Yes,
    )

    # 不是 JSON 对象、不是 JSON、构不成模块：报错与修复前相同，不弹确认框
    failed = _import_module_file(workspace, source, entry, qtbot)

    assert failed == _sync_result(entry, False)
    assert prompts == []
    assert workspace.error_label.text() == str(info.value)
    assert [module.to_legacy_dict() for module in config.modules()] == before
    if entry == "background":
        assert workspace.status_label.text() == "配置任务失败"


def test_copying_from_a_template_keeps_unsaved_module_edits_and_adds_the_row(
    qtbot,
    tmp_path,
) -> None:
    workspace, config, templates = _workspace_with_templates(qtbot, tmp_path)
    templates.add_module(
        QCModule(name="TplQC", label="Template label", code="freeview {image}"),
        display_order=10,
    )
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(0)
    assert workspace._selected_module_name == "example"
    edited = _edit_module_form(workspace)
    workspace.resize(980, 720)
    workspace.show()
    workspace.tabs.setCurrentWidget(workspace.modules_tab)

    qtbot.mouseClick(workspace.module_from_template_button, Qt.LeftButton)
    dialog = workspace.module_template_dialog
    assert dialog is not None
    qtbot.mouseClick(dialog.copy_button, Qt.LeftButton)

    copied = next(module for module in config.modules() if module.name == "TplQC")
    assert copied.label == "Template label"
    assert _module_names(workspace) == ["example", "FuncQC", "TplQC"]
    assert _module_form_values(workspace) == edited
    assert workspace.has_unsaved_module_edits()
    # The form still belongs to the edited module, not to the new copy.
    assert workspace._selected_module_name == "example"
    assert workspace.module_list.currentRow() == 0
    assert _selected_module_rows(workspace) == [0]
    assert workspace.error_label.text() == ""

    # Saving therefore writes into "example" and leaves the copy as copied.
    workspace.save_module_button.click()
    assert workspace.error_label.text() == ""
    assert not workspace.has_unsaved_module_edits()
    stored = {module.name: module for module in config.modules()}
    assert stored["example"].label == "未保存的模块标签"
    assert stored["TplQC"].label == "Template label"


def test_saving_reloads_the_form_and_clears_the_gate_including_save_as_new(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    questions: list[tuple] = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: questions.append(args) or QMessageBox.Yes,
    )
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace._refresh_modules("example")
    _edit_module_form(workspace)
    assert workspace.has_unsaved_module_edits()

    # "另存为新模块": the copy is stored and shown; nothing stays unsaved.
    qtbot.mouseClick(workspace.save_module_as_new_button, Qt.LeftButton)
    assert workspace.error_label.text() == ""
    assert [question[1] for question in questions] == ["另存为新模块"]
    copy = workspace._selected_module_name
    assert copy != "example" and copy in [module.name for module in config.modules()]
    assert not workspace.has_unsaved_module_edits()
    assert workspace.module_name.text() == copy
    assert workspace.module_label.text() == "未保存的模块标签"
    assert workspace.module_list.currentRow() == 1

    # "保存" on a listed module.
    workspace.module_label.setText("再改一次的标签")
    assert workspace.has_unsaved_module_edits()
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)
    assert workspace.error_label.text() == ""
    assert not workspace.has_unsaved_module_edits()
    assert len(questions) == 1
    assert next(module for module in config.modules() if module.name == copy).label == (
        "再改一次的标签"
    )

    # "保存" on a new module that has input.
    _type_new_module_name(workspace)
    workspace.module_label.setText("Draft label")
    assert workspace.has_unsaved_module_edits()
    qtbot.mouseClick(workspace.save_module_button, Qt.LeftButton)
    assert workspace.error_label.text() == ""
    assert not workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "DraftQC"
    assert workspace.module_name.text() == "DraftQC"
    assert workspace.module_label.text() == "Draft label"
    assert workspace.module_list.currentRow() == 2
    assert [module.name for module in config.modules()] == ["example", copy, "DraftQC"]


@pytest.mark.parametrize(
    "make_edits",
    [_edit_module_form, _type_new_module_name],
    ids=["edited_module", "new_module"],
)
def test_project_switch_is_refused_while_the_module_form_has_unsaved_edits(
    qtbot,
    tmp_path,
    monkeypatch,
    make_edits,
) -> None:
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: pytest.fail("a refused switch must not ask"),
    )
    workspace, config = _workspace(qtbot, tmp_path)
    config.create_project("SECOND", tmp_path)
    config.create_project("THIRD", tmp_path)
    workspace.refresh()
    assert config.current_project.name == "THIRD"
    _select_project(workspace, "SAMPLE")
    workspace.load_project_button.click()
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    assert config.current_project.name == "SAMPLE"
    edits = make_edits(workspace)
    assert workspace.has_unsaved_module_edits()
    importable = _importable_project_dir(tmp_path)
    monkeypatch.setattr(
        QFileDialog,
        "getExistingDirectory",
        lambda *_args, **_kwargs: str(importable),
    )
    registered = config.projects()
    stored = [module.to_legacy_dict() for module in config.modules()]

    attempts = {
        "打开项目": lambda: (
            _select_project(workspace, "SECOND"),
            workspace.load_project_button.click(),
        ),
        "新建项目": lambda: workspace.create_project("FOURTH", str(tmp_path)),
        "导入项目": lambda: workspace.import_project_button.click(),
        "导入项目（同步入口）": lambda: workspace.import_project(str(importable)),
        "取消登记当前项目": lambda: workspace.remove_project("SAMPLE"),
    }
    for label, attempt in attempts.items():
        attempt()
        qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
        assert config.current_project.name == "SAMPLE", label
        assert config.projects() == registered, label
        assert [module.to_legacy_dict() for module in config.modules()] == stored, label
        assert workspace.error_label.text() == _SWITCH_PROJECT_REFUSAL, label
        assert _module_form_values(workspace) == edits, label
        assert workspace.has_unsaved_module_edits(), label

    # Unregistering another project is not a switch: it goes through and the
    # list refresh that follows keeps the edits.
    assert workspace.remove_project("THIRD")
    assert workspace.error_label.text() == ""
    assert _module_form_values(workspace) == edits
    assert workspace.has_unsaved_module_edits()
    registered = config.projects()

    # Edits dropped: the same switch succeeds and the other project fills the form.
    workspace.discard_module_button.click()
    assert not workspace.has_unsaved_module_edits()
    _select_project(workspace, "SECOND")
    workspace.load_project_button.click()
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    assert config.current_project.name == "SECOND"
    assert workspace.project_combo.currentText() == "SECOND"
    assert workspace._selected_module_name == "example"
    assert not workspace.has_unsaved_module_edits()


def test_refresh_into_another_project_replaces_the_edited_form(
    qtbot,
    tmp_path,
) -> None:
    """The guard keeps a form only inside its own project."""

    workspace, config = _workspace(qtbot, tmp_path)
    config.create_project("SECOND", tmp_path)
    workspace.refresh()
    _select_project(workspace, "SAMPLE")
    workspace.load_project_button.click()
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    assert config.current_project.name == "SAMPLE"
    _edit_module_form(workspace)
    assert workspace.has_unsaved_module_edits()

    # The project changes behind the gate (a route the gate does not cover).
    config.load_project("SECOND")
    workspace.refresh()

    assert not workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "example"
    assert workspace.module_label.text() != "未保存的模块标签"


def test_debugger_save_to_another_module_is_not_blocked_by_a_new_module_form(
    qtbot,
    tmp_path,
) -> None:
    """A new module with input blocks no debugger save: it shows no listed module."""

    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("FuncQC", "功能质控")
    typed = _type_new_module_name(workspace)
    assert workspace.has_unsaved_module_edits()

    saved = workspace.save_module_commands("FuncQC", (("echo debugger", "direct"),))

    assert saved is not None and saved.name == "FuncQC"
    assert _module_form_values(workspace) == typed
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name is None


def test_debugger_save_rejects_a_filter_saved_between_reading_and_saving_the_module(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """调试窗口“保存到模块”：读模块之后、提交之前落地的筛选保存不再被写回旧值。"""

    workspace, config = _workspace(qtbot, tmp_path)
    config.add_module("FuncQC", "功能质控")
    stored = next(module for module in config.modules() if module.name == "FuncQC")
    settings_path = config.current_project.settings_path

    def save_filter_while_confirming(*_args, **_kwargs):
        # 语法确认框弹出的那段时间里，后台的筛选保存落地；用户无需同意。
        config.save_module_filter("example", _expression(), notify=False)
        return False

    monkeypatch.setattr(
        workspace_module, "confirm_command_group_syntax", save_filter_while_confirming
    )

    with pytest.raises(ConfigurationError, match="请再保存一次"):
        workspace.save_module_commands("FuncQC", (("echo debugger", "direct"),))

    # 新筛选留在磁盘和内存里；调试窗口里的命令组没有保存。
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    stored_modules = {module["name"]: module for module in settings["qcmodule"].values()}
    assert stored_modules["example"]["qc_filter"] == filter_expression_to_json_object(
        _expression()
    )
    assert QCModule.from_legacy_dict(stored_modules["FuncQC"]).to_legacy_dict() == (
        stored.to_legacy_dict()
    )
    assert settings["qcmodule"] == config.project_service.settings["qcmodule"]

    # 用户按提示再保存一次：没有别的写入插进来，保存通过，两种改动并存。
    saved = workspace.save_module_commands("FuncQC", (("echo debugger", "direct"),))

    assert saved is not None and saved.code == "echo debugger"
    example = next(module for module in config.modules() if module.name == "example")
    assert example.qc_filter == filter_expression_to_json_object(_expression())


def test_deleting_the_edited_module_shows_what_is_left_as_before(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """Deleting the module on screen also drops its unsaved edits, as before."""

    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(1)
    assert workspace._selected_module_name == "FuncQC"
    _edit_module_form(workspace)
    assert workspace.has_unsaved_module_edits()
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.Yes,
    )

    workspace.delete_module_button.click()
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy, timeout=2000
    )

    assert [module.name for module in config.modules()] == ["example"]
    assert workspace.error_label.text() == ""
    assert not workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "example"
    assert workspace.module_label.text() != "未保存的模块标签"
    assert _module_names(workspace) == ["example"]
    assert workspace.module_list.currentRow() == 0


def test_discard_replaces_the_form_of_a_module_deleted_elsewhere(
    qtbot,
    tmp_path,
) -> None:
    """"放弃更改" is explicit, also when the edited module no longer exists."""

    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("FuncQC", "功能质控")
    workspace.module_list.setCurrentRow(1)
    assert workspace._selected_module_name == "FuncQC"
    _edit_module_form(workspace)
    config.remove_module("FuncQC")

    workspace.discard_module_button.click()
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy, timeout=2000
    )

    assert not workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name == "example"
    assert workspace.module_label.text() != "未保存的模块标签"
    assert _module_names(workspace) == ["example"]
    assert workspace.module_list.currentRow() == 0


# The options of a rating item follow the manual's three spellings (T24, M-11):
# a range (0-4), a count (4 means 1 to 4), and options separated by commas.
def _set_score_rows(workspace, rows: list[tuple[str, str]]) -> None:
    table = workspace.score_table
    table.setRowCount(len(rows))
    for row, (label, values) in enumerate(rows):
        table.setItem(row, 0, QTableWidgetItem(label))
        table.setItem(row, 1, QTableWidgetItem(values))


def _stored_scores(config, name: str) -> list[tuple[str, str, list[str]]]:
    """(what was typed, stored options, options shown as buttons) per item."""

    module = next(item for item in config.modules() if item.name == name)
    return [
        (score.num, score.num_, score.allowed_values)
        for score in module.scores.values()
    ]


def _files_under(root: Path) -> dict[str, tuple[int, bytes]]:
    """Every file below ``root`` with its modification time and content."""

    return {
        path.relative_to(root).as_posix(): (
            path.stat().st_mtime_ns,
            path.read_bytes(),
        )
        for path in sorted(root.rglob("*"))
        if path.is_file() and "qt-settings" not in path.parts
    }


def _settle_module_filter(workspace, qtbot) -> None:
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy, timeout=2000
    )


def test_project_module_form_expands_score_options_when_saved(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("AnatQC", "Anatomical QC")
    assert workspace._selected_module_name == "AnatQC"
    _set_score_rows(
        workspace,
        [
            ("Overall", "0-4"),
            ("Motion", "4"),
            ("Coverage", "1-5"),
            ("Quality", "差,一般,好"),
        ],
    )

    workspace._save_module_form()

    assert workspace.error_label.text() == ""
    # num keeps what was typed; num_ holds the options shown as buttons.
    assert _stored_scores(config, "AnatQC") == [
        ("0-4", "0,1,2,3,4", ["0", "1", "2", "3", "4"]),
        ("4", "1,2,3,4", ["1", "2", "3", "4"]),
        ("1-5", "1,2,3,4,5", ["1", "2", "3", "4", "5"]),
        ("差,一般,好", "差,一般,好", ["差", "一般", "好"]),
    ]
    # The saved module is loaded back into the form, options expanded.
    assert [
        workspace.score_table.item(row, 1).text() for row in range(4)
    ] == ["0,1,2,3,4", "1,2,3,4", "1,2,3,4,5", "差,一般,好"]


@pytest.mark.parametrize(
    "text",
    [
        "5-1",
        "0",
        "-3",
        "a,,b",
        "a,a",
        "1001",
        "0-1000",
        "1-1001",
        "10000000",
        "999999999",
        "44444444",
    ],
)
def test_project_module_form_refuses_malformed_score_options_without_writing(
    qtbot,
    tmp_path,
    text,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("AnatQC", "Anatomical QC")
    _settle_module_filter(workspace, qtbot)
    _set_score_rows(workspace, [("Overall", "差,一般,好"), ("Motion", text)])
    workspace.module_label.setText("未保存的模块标签")
    files_before = _files_under(tmp_path)
    form_before = _module_form_values(workspace)
    scores_before = _stored_scores(config, "AnatQC")

    workspace._save_module_form()

    message = workspace.error_label.text()
    assert "第 2 行" in message
    assert f"“{text}”" in message
    assert workspace.error_label.isVisibleTo(workspace)
    # Nothing was written, to the project files or to the module itself.
    assert _files_under(tmp_path) == files_before
    assert _stored_scores(config, "AnatQC") == scores_before
    # The form keeps every edit, so the person can correct the one cell.
    assert _module_form_values(workspace) == form_before
    assert workspace.has_unsaved_module_edits()


def test_every_module_save_entry_refuses_malformed_score_options(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config, templates = _workspace_with_templates(qtbot, tmp_path)
    assert workspace.add_module("AnatQC", "Anatomical QC")
    _settle_module_filter(workspace, qtbot)
    _set_score_rows(workspace, [("Overall", "5-1")])
    questions: list[tuple] = []

    def answer_yes(*args, **kwargs):
        questions.append(args)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", answer_yes)
    files_before = _files_under(tmp_path)

    for save in (
        workspace._save_module_form,
        workspace._save_module_form_as_new,
        workspace._save_module_as_template,
    ):
        save()
        assert "第 1 行" in workspace.error_label.text()
        assert "“5-1”" in workspace.error_label.text()

    assert questions == []
    assert _files_under(tmp_path) == files_before
    assert [module.name for module in config.modules()] == ["example", "AnatQC"]
    assert not templates.modules().records


def test_project_module_form_keeps_one_option_blank_and_comma_lists_as_before(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("AnatQC", "Anatomical QC")
    _set_score_rows(
        workspace,
        [("Status", "Done"), ("Note", ""), ("Decision", "Reject,Accept")],
    )

    workspace._save_module_form()

    assert workspace.error_label.text() == ""
    assert _stored_scores(config, "AnatQC") == [
        ("Done", "Done", ["Done"]),
        ("", "", []),
        ("Reject,Accept", "Reject,Accept", ["Reject", "Accept"]),
    ]


@pytest.mark.parametrize(
    ("stored", "expanded"),
    [("0-4", "0,1,2,3,4"), ("4", "1,2,3,4")],
)
def test_stored_score_shorthand_shows_as_stored_until_the_module_is_saved(
    qtbot,
    tmp_path,
    stored,
    expanded,
) -> None:
    """A module saved before the fix keeps its text until it is saved again."""

    workspace, config = _workspace(qtbot, tmp_path)
    module = config.modules()[0]
    module.scores = {"1": Score("1", "Overall", stored, stored)}
    config.save_module(module, original_name=module.name)
    workspace._refresh_modules(module.name)

    assert workspace.score_table.item(0, 1).text() == stored
    assert _stored_scores(config, module.name) == [(stored, stored, [stored])]

    workspace._save_module_form()

    assert workspace.error_label.text() == ""
    assert _stored_scores(config, module.name) == [
        (stored, expanded, expanded.split(","))
    ]
    assert workspace.score_table.item(0, 1).text() == expanded


@pytest.mark.parametrize("stored", ["0-4", "0,1,2,3,4"])
def test_copying_a_module_template_brings_expanded_options_into_the_project(
    qtbot,
    tmp_path,
    stored,
) -> None:
    templates = TemplateService(tmp_path / "install")
    configuration = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
    )
    configuration.create_project("SAMPLE", tmp_path)
    language = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat)
    )
    module = QCModule(name="AnatQC", label="Anatomical QC", code="viewer {image}")
    module.scores = {
        "1": Score("1", "Overall", "0-4", stored),
        "2": Score("2", "Quality", "差,一般,好", "差,一般,好"),
    }
    templates.add_module(module, display_order=10)
    dialog = ModuleTemplateCopyDialog(
        templates,
        ProjectTemplateService(templates),
        configuration,
        language,
    )
    qtbot.addWidget(dialog)

    dialog._copy()

    assert dialog.copied_name == "AnatQC"
    copied = next(
        item for item in configuration.modules() if item.name == "AnatQC"
    )
    # The copied module offers the five options of the manual's table.
    assert [
        (score.num_, score.allowed_values) for score in copied.scores.values()
    ] == [
        ("0,1,2,3,4", ["0", "1", "2", "3", "4"]),
        ("差,一般,好", ["差", "一般", "好"]),
    ]

_AT_THE_LIMIT = [
    ("1000", ",".join(str(number) for number in range(1, 1001))),
    ("0-999", ",".join(str(number) for number in range(0, 1000))),
    ("1-1000", ",".join(str(number) for number in range(1, 1001))),
]


@pytest.mark.parametrize(("text", "expected"), _AT_THE_LIMIT)
def test_project_module_form_expands_a_range_or_count_of_exactly_the_limit(
    qtbot,
    tmp_path,
    text,
    expected,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.add_module("AnatQC", "Anatomical QC")
    _set_score_rows(workspace, [("Overall", text)])

    workspace._save_module_form()

    assert workspace.error_label.text() == ""
    assert _stored_scores(config, "AnatQC") == [(text, expected, expected.split(","))]


# T67：模块页调试窗口的「应用并保存模块」＝此前的「应用」再点一次「保存模块」。
_APPLY_SAVE_HINT = (
    "把命令和执行方式写回表单，并按表单当前的内容保存模块；"
    "表单有错时这次不保存，窗口留着，原因显示在表单里"
)


def _stored_module(config, name: str) -> dict:
    return next(m for m in config.modules() if m.name == name).to_legacy_dict()


def _ends_of(dialog) -> tuple[list, list]:
    """``finished`` 的结果与 ``runner.close`` 被调用的次数（结束一次只关一次）。"""

    results = []
    closes = []
    close_runner = dialog.runner.close
    dialog.runner.close = lambda: (closes.append("close"), close_runner())
    dialog.finished.connect(results.append)
    return results, closes


def test_debug_apply_and_save_saves_the_whole_module_form_and_closes_the_window(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace.module_list.setCurrentRow(0)
    name = workspace._selected_module_name
    editor = workspace.command_editor
    groups = list(editor.groups())
    # 表单里另有一处没保存的修改：和命令组一起存
    workspace.module_label.setText("和命令组一起保存的标签")
    assert workspace.has_unsaved_module_edits()
    dialog = editor.open_debug(editor.cards[0])
    assert dialog.apply_button.text() == "应用并保存模块"
    assert dialog.apply_button.toolTip() == _APPLY_SAVE_HINT
    dialog.code_edit.setPlainText("viewer --edited {image}")
    results, closes = _ends_of(dialog)

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    stored = _stored_module(config, name)
    expected = [("viewer --edited {image}", groups[0][1]), *groups[1:]]
    assert _commands(next(m for m in config.modules() if m.name == name)) == expected
    assert stored["label"] == "和命令组一起保存的标签"
    # 调试窗口已关；表单显示保存后的内容，不再处于“有未保存修改”
    assert editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert closes == ["close"]
    assert workspace.error_label.text() == ""
    assert editor.groups() == tuple(expected)
    assert workspace.module_label.text() == "和命令组一起保存的标签"
    assert not workspace.has_unsaved_module_edits()


def test_debug_apply_and_save_creates_a_new_module_like_save_module(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace._prepare_new_module()
    workspace.module_name.setText("ShellQC")
    workspace.module_label.setText("Shell QC")
    editor = workspace.command_editor
    # 「添加命令组」的调试窗口：应用后才加行
    dialog = editor.open_new_group_debug()
    dialog.code_edit.setPlainText("open ${report}")
    choose_mode(dialog, "shell")
    results, closes = _ends_of(dialog)

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    stored = next(m for m in config.modules() if m.name == "ShellQC")
    assert _commands(stored) == [("open ${report}", "shell")]
    assert stored.label == "Shell QC"
    assert workspace._selected_module_name == "ShellQC"
    # 新模块保存后整张表单重载，行被重建；窗口仍然只结束一次
    assert editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert closes == ["close"]
    assert workspace.error_label.text() == ""
    assert editor.groups() == (("open ${report}", "shell"),)
    assert not workspace.has_unsaved_module_edits()


def test_debug_apply_and_save_keeps_the_window_while_the_form_is_invalid(
    qtbot,
    tmp_path,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace.module_list.setCurrentRow(0)
    name = workspace._selected_module_name
    stored_before = _stored_module(config, name)
    editor = workspace.command_editor
    dialog = editor.open_debug(editor.cards[0])
    dialog.code_edit.setPlainText("viewer --edited {image}")
    # 评分分值畸形：「保存模块」会拦下
    _set_score_rows(workspace, [("Overall", "5-1")])
    results, _closes = _ends_of(dialog)

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    # 不保存；窗口开着、调试内容还在；原因在错误行；命令组已在表单里（未保存的修改）
    assert _stored_module(config, name) == stored_before
    assert editor.debug_window() is dialog and dialog.isVisible()
    assert dialog.code_edit.toPlainText() == "viewer --edited {image}"
    assert "第 1 行" in workspace.error_label.text()
    assert "“5-1”" in workspace.error_label.text()
    assert editor.groups() == (("viewer --edited {image}", default_command_mode()),)
    assert workspace.has_unsaved_module_edits()
    assert results == []

    # 修好评分后，在这个窗口里再点一次：保存并关窗
    _set_score_rows(workspace, [("Overall", "1-5")])
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert _commands(next(m for m in config.modules() if m.name == name)) == [
        ("viewer --edited {image}", default_command_mode())
    ]
    assert _stored_scores(config, name) == [
        ("1-5", "1,2,3,4,5", ["1", "2", "3", "4", "5"])
    ]
    assert editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert workspace.error_label.text() == ""
    assert not workspace.has_unsaved_module_edits()


def test_debug_apply_and_save_saves_nothing_while_the_shell_syntax_warning_is_cancelled(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace.module_list.setCurrentRow(0)
    name = workspace._selected_module_name
    stored_before = _stored_module(config, name)
    editor = workspace.command_editor
    dialog = editor.open_debug(editor.cards[0])
    choose_mode(dialog, "direct")
    dialog.code_edit.setPlainText("viewer {image} | report")
    results, _closes = _ends_of(dialog)
    questions = []
    monkeypatch.setattr(
        "gui_qt.project_config_workspace.QMessageBox.question",
        staticmethod(lambda *args, **kwargs: questions.append(args) or QMessageBox.No),
    )

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert len(questions) == 1
    assert "Shell 语法警告" in questions[0][1]
    assert _stored_module(config, name) == stored_before
    assert editor.debug_window() is dialog and dialog.isVisible()
    assert dialog.code_edit.toPlainText() == "viewer {image} | report"
    assert results == []

    # 回答“仍要保存”：保存并关窗
    monkeypatch.setattr(
        "gui_qt.project_config_workspace.QMessageBox.question",
        staticmethod(lambda *args, **kwargs: QMessageBox.Yes),
    )
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert _commands(next(m for m in config.modules() if m.name == name)) == [
        ("viewer {image} | report", "direct")
    ]
    assert editor.debug_window() is None
    assert results == [QDialog.DialogCode.Accepted]
    assert not workspace.has_unsaved_module_edits()


def test_debug_cancel_still_asks_before_dropping_edits_and_saves_nothing(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace.module_list.setCurrentRow(0)
    name = workspace._selected_module_name
    stored_before = _stored_module(config, name)
    editor = workspace.command_editor
    dialog = editor.open_debug(editor.cards[0])
    dialog.code_edit.setPlainText("viewer {image}")
    results, _closes = _ends_of(dialog)
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *args, **kwargs: questions.append(args) or QMessageBox.No),
    )

    # “取消”→“否”：窗口留着，调试修改没写回表单，项目里的模块没动
    dialog.reject()

    assert len(questions) == 1
    assert editor.debug_window() is dialog and dialog.isVisible()
    assert dialog.code_edit.toPlainText() == "viewer {image}"
    assert editor.groups() == (("", default_command_mode()),)
    assert _stored_module(config, name) == stored_before
    assert results == []

    # “是”：窗口关掉并丢弃调试修改
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(lambda *args, **kwargs: QMessageBox.Yes),
    )
    dialog.reject()

    assert editor.debug_window() is None
    assert results == [QDialog.DialogCode.Rejected]
    assert editor.groups() == (("", default_command_mode()),)
    assert _stored_module(config, name) == stored_before
    assert not workspace.has_unsaved_module_edits()


def _plain_configuration_snapshot(config, name, subjects):
    """What the page's own refresh reads: settings and the list, no ratings."""
    from core.configuration_service import ConfigurationSnapshot

    return ConfigurationSnapshot(
        projects=config.projects(),
        current_project_name=name,
        subjects=subjects,
        constants={},
        modules=(),
    )


def test_module_filter_and_command_debugger_read_associated_columns(
    qtbot,
    tmp_path,
) -> None:
    from core.configuration_service import ConfigurationSnapshot

    workspace, config = _workspace(qtbot, tmp_path)
    subjects = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002"],
            "site": ["A", "B"],
            "image": ["/one.nii", "/two.nii"],
        }
    )
    values = pd.DataFrame(
        {"restscore": pd.array(["Good", None], dtype="string")},
        index=pd.Index(["SUB001", "SUB002"], name="easyqcid"),
    )
    workspace.refresh(
        ConfigurationSnapshot(
            projects=config.projects(),
            current_project_name="SAMPLE",
            subjects=subjects,
            constants={},
            modules=(),
            association_values=values,
        )
    )
    table = workspace._module_filter_subjects
    assert table.columns.tolist() == ["easyqcid", "site", "image", "restscore"]
    source = workspace._command_debug_source()
    assert source.subjects is table
    assert [None if pd.isna(value) else value for value in table.set_index("easyqcid")["restscore"]] == ["Good", None]

    # The filter preview of a module whose rule reads the column.
    module = next(item for item in config.modules() if item.name == "example")
    payload = module.to_legacy_dict()
    expression = _expression("restscore", "==", "Good")
    payload["qc_filter"] = filter_expression_to_json_object(expression)
    # The page prepares the list of its selected module.
    workspace._selected_module_name = "example"
    workspace._request_module_filter_preview(QCModule.from_legacy_dict(payload))
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy, timeout=20000
    )
    preview = workspace._module_list_preview
    assert preview is not None
    assert preview.matched_total == 1

    # The page's own refresh brings no values: the last ones of the same
    # project go onto the fresh list ...
    workspace.refresh(
        _plain_configuration_snapshot(config, "SAMPLE", subjects.assign(age=[30, 31]))
    )
    table = workspace._module_filter_subjects
    assert table.columns.tolist() == ["easyqcid", "site", "image", "age", "restscore"]
    assert [None if pd.isna(value) else value for value in table.set_index("easyqcid")["restscore"]] == ["Good", None]
    # ... and never onto another project's list.
    config.create_project("OTHER", tmp_path / "other")
    workspace.refresh(_plain_configuration_snapshot(config, "OTHER", subjects))
    assert "restscore" not in workspace._module_filter_subjects.columns


def test_a_refresh_keeps_showing_and_editing_the_text_of_a_constant(qtbot, tmp_path) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.set_constant("data_dir", "{project_dir}/../data")
    workspace.refresh(config.snapshot())
    table = workspace.constants_table

    # The built-in folder is no constant of the project, so it has no row.
    assert [table.item(row, 0).text() for row in range(table.rowCount())] == ["data_dir"]
    assert table.item(0, 1).text() == "{project_dir}/../data"
    assert table.item(0, 3).text().endswith("data")

    # Saving what the form was filled with changes nothing.
    workspace._edit_constant_row(0, 0)
    workspace.save_constant_button.click()
    assert config.constants() == {"data_dir": "{project_dir}/../data"}


def test_a_single_cell_of_the_constants_table_can_be_copied(qtbot, tmp_path) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    config.set_constant("data_dir", "/data")
    config.set_constant("viewer", '"{data_dir}/my tools/view" --title "T1"')
    workspace._refresh_constants()
    workspace.tabs.setCurrentWidget(workspace.constants_tab)
    workspace.resize(1100, 700)
    workspace.show()
    workspace.activateWindow()
    table = workspace.constants_table
    table.setFocus()
    qtbot.waitUntil(table.hasFocus)
    row = _constant_row(workspace, "viewer")
    clipboard = QApplication.clipboard()

    def click(row: int, column: int, modifier=Qt.NoModifier) -> None:
        spot = table.visualItemRect(table.item(row, column)).center()
        qtbot.mouseClick(table.viewport(), Qt.LeftButton, modifier, spot)

    for column, text in (
        (0, "viewer"),
        (1, '"{data_dir}/my tools/view" --title "T1"'),
        (3, '"/data/my tools/view" --title "T1"'),
    ):
        click(row, column)
        assert [(index.row(), index.column()) for index in table.selectedIndexes()] == [
            (row, column)
        ]
        clipboard.setText("before")
        qtbot.keyClick(table, Qt.Key_C, Qt.ControlModifier)
        assert clipboard.text() == text

    # Everything: names and values, nothing for the column of buttons.
    table.selectAll()
    qtbot.keyClick(table, Qt.Key_C, Qt.ControlModifier)
    assert [line.count("\t") for line in clipboard.text().split("\n")] == [2, 2]

    # The menu copies the cell under the mouse; a double click still edits.
    table.clearSelection()
    spot = table.visualItemRect(table.item(row, 0)).center()
    table.customContextMenuRequested.emit(spot)
    menu = workspace.active_constants_context_menu
    assert [action.text() for action in menu.actions()] == ["复制"]
    menu.actions()[0].trigger()
    menu.close()
    assert clipboard.text() == "viewer"
    click(row, 0)
    qtbot.mouseDClick(table.viewport(), Qt.LeftButton, Qt.NoModifier, spot)
    assert workspace.constant_name.text() == "viewer"


def _drag_row_number(qtbot, table, row: int, target_y: int, *, hold: int = 0) -> int:
    header = table.verticalHeader()
    port = header.viewport()
    start = header.sectionViewportPosition(row) + header.sectionSize(row) // 2
    qtbot.mousePress(port, Qt.LeftButton, Qt.NoModifier, QPoint(8, start))
    step = 4 if target_y > start else -4
    for y in [*range(start, target_y, step), target_y]:
        qtbot.mouseMove(port, QPoint(8, y))
        QApplication.processEvents()
    if hold:
        qtbot.wait(hold)
    # The line on the table shows where the row lands.
    promised = header.drop_row(target_y)
    assert header.drop_line.isVisible()
    qtbot.mouseRelease(port, Qt.LeftButton, Qt.NoModifier, QPoint(8, target_y))
    QApplication.processEvents()
    assert not header.drop_line.isVisible()
    return promised


def test_constants_are_reordered_by_dragging_the_row_numbers(qtbot, tmp_path) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    names = [f"c{number:02d}" for number in range(30)]
    for name in names:
        config.set_constant(name, f"/{name}")
    workspace._refresh_constants()
    workspace.tabs.setCurrentWidget(workspace.constants_tab)
    workspace.resize(1100, 800)
    workspace.show()
    qtbot.waitExposed(workspace)
    table = workspace.constants_table
    header = table.verticalHeader()

    def shown() -> list[str]:
        assert [header.logicalIndex(row) for row in range(table.rowCount())] == list(
            range(table.rowCount())
        )
        return [table.item(row, 0).text() for row in range(table.rowCount())]

    # The third row to the top, buttons and all.
    _drag_row_number(qtbot, table, 2, 4)
    names.insert(0, names.pop(2))
    qtbot.waitUntil(lambda: list(config.constants()) == names)
    assert shown() == names
    assert {index.row() for index in table.selectedIndexes()} == {0}
    table.cellWidget(0, 2).findChildren(QPushButton)[0].click()
    assert workspace.constant_name.text() == "c02"

    # Held at the lower edge, the table scrolls to rows that were out of sight.
    visible = header.viewport().height() // header.sectionSize(0)
    landed = _drag_row_number(qtbot, table, 0, header.viewport().height() - 3, hold=1200)
    qtbot.waitUntil(lambda: list(config.constants()).index("c02") > visible + 2)
    assert shown().index("c02") == landed
    assert shown() == list(config.constants())
    assert sorted(shown()) == sorted(names)
    # What is being edited stays in the form.
    assert workspace.constant_name.text() == "c02"

    # A drag over the cells selects them and moves nothing.
    order = shown()
    table.scrollToTop()
    qtbot.mousePress(
        table.viewport(), Qt.LeftButton, Qt.NoModifier,
        table.visualItemRect(table.item(0, 0)).center(),
    )
    qtbot.mouseMove(table.viewport(), table.visualItemRect(table.item(2, 0)).center())
    qtbot.mouseRelease(table.viewport(), Qt.LeftButton)
    assert shown() == order == list(config.constants())

    # While searching the numbers cannot be dragged, and the tooltip says why.
    workspace.constant_search.setText("c1")
    assert not header.sectionsMovable()
    assert "清空搜索框" in field_help_text(header.viewport(), workspace.language)
    workspace.constant_search.clear()
    assert header.sectionsMovable()
    assert "拖动" in field_help_text(header.viewport(), workspace.language)


def test_a_constant_that_cannot_be_moved_goes_back_to_its_place(
    qtbot, tmp_path, monkeypatch
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    for name in ("a", "b", "c"):
        config.set_constant(name, f"/{name}")
    workspace._refresh_constants()
    workspace.tabs.setCurrentWidget(workspace.constants_tab)
    workspace.resize(1100, 800)
    workspace.show()
    qtbot.waitExposed(workspace)

    def refuse(_name, _position):
        raise ConfigurationError("not saved")

    monkeypatch.setattr(config, "move_constant", refuse)
    table = workspace.constants_table
    _drag_row_number(qtbot, table, 2, 4)
    qtbot.waitUntil(lambda: workspace.constant_error_label.text() == "not saved")
    assert [table.verticalHeader().logicalIndex(row) for row in range(3)] == [0, 1, 2]


def test_constants_page_points_out_names_that_look_like_a_mistake(
    qtbot, tmp_path, monkeypatch
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    table = workspace.constants_table
    config.replace_subjects(pd.DataFrame({"easyqcid": ["A"], "scan": ["1"]}))
    config.set_constant("data_dir", "/data")
    config.set_constant("t1", "{data_dri}/{scan}/T1.nii.gz")
    config.set_constant("home", "$HOME/bin")
    workspace._refresh_subjects()
    workspace._refresh_constants()

    item = table.item(_constant_row(workspace, "t1"), 3)
    assert not table.isColumnHidden(3)
    assert item.text() == "没有叫 data_dri 的常量；scan 是名单的列，不能用在常量里"
    assert item.foreground().color() == QColor(PALETTE["warning"])
    assert table.item(_constant_row(workspace, "home"), 3).text() == ""

    # It speaks the language of the interface and goes away once corrected.
    workspace.language.set_language("en")
    workspace.retranslate_ui()
    item = table.item(_constant_row(workspace, "t1"), 3)
    assert item.text().startswith("There is no constant called data_dri; scan is a list column")
    config.set_constant("t1", "{data_dir}/T1.nii.gz")
    workspace._refresh_constants()
    assert table.item(_constant_row(workspace, "t1"), 3).text() == "/data/T1.nii.gz"


def test_constants_page_shows_what_a_value_built_on_others_stands_for(
    qtbot, tmp_path, monkeypatch
) -> None:
    workspace, config = _workspace(qtbot, tmp_path)
    table = workspace.constants_table
    config.set_constant("data_dir", "/data")
    workspace._refresh_constants()
    # Nothing to work out: no extra column.
    assert table.isColumnHidden(3)

    config.set_constant("subjects_dir", "{data_dir}/SUBJECTS_DIR")
    workspace._refresh_constants()
    row = _constant_row(workspace, "subjects_dir")
    assert not table.isColumnHidden(3)
    # Between the text and the buttons.
    assert table.horizontalHeader().visualIndex(3) == 2
    assert table.item(row, 1).text() == "{data_dir}/SUBJECTS_DIR"
    assert table.item(row, 3).text() == "/data/SUBJECTS_DIR"
    assert table.item(_constant_row(workspace, "data_dir"), 3).text() == ""

    # Editing starts from the text, not from the value; searching finds both.
    workspace._edit_constant_name("subjects_dir")
    assert workspace.constant_value.text() == "{data_dir}/SUBJECTS_DIR"
    workspace.constant_search.setText("/data/subj")
    assert not table.isRowHidden(row)
    workspace.constant_search.clear()

    # A circle is refused with the reason, and the page keeps the old text.
    workspace._edit_constant_name("data_dir")
    workspace.constant_value.setText("{subjects_dir}/x")
    workspace._save_constant()
    assert "成了一圈" in workspace.constant_error_label.text()
    assert config.constants()["data_dir"] == "/data"

    # Deleting says who needs it.
    asked = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda _parent, _title, text, *_args: asked.append(text) or QMessageBox.No,
    )
    workspace._delete_constant("data_dir")
    workspace._delete_constant("subjects_dir")
    assert "subjects_dir" in asked[0] and "算不出来" in asked[0]
    assert "算不出来" not in asked[1]


@pytest.mark.parametrize(
    ("values", "shown"),
    [
        ("4", "数值"),
        ("0-4", "数值"),
        ("1,2,3", "数值"),
        ("good,bad,fair", "类别"),
        ("Done", "类别"),
        ("Grade1", "类别"),
        ("1,2,NA", "类别"),
        ("5-1", ""),
        ("a,,b", ""),
        ("", ""),
        ("999999999", ""),
    ],
)
def test_score_table_shows_the_type_while_options_are_typed(
    qtbot, tmp_path, values, shown
) -> None:
    workspace, _config = _workspace(qtbot, tmp_path)
    workspace._prepare_new_module()
    table = workspace.score_table
    assert table.item(0, 2).text() == "类别"

    table.item(0, 1).setText(values)

    assert table.item(0, 2).text() == shown
    assert not table.item(0, 2).flags() & Qt.ItemIsEditable
    # The type follows its row, and new rows have one too.
    workspace._append_score_row(("Motion", "0-4"))
    table.selectRow(1)
    workspace._move_score_row(-1)
    assert [table.item(row, 2).text() for row in range(2)] == ["数值", shown]


def _module_page(qtbot, tmp_path, *modules: str):
    workspace, config = _workspace(qtbot, tmp_path)
    config.replace_subjects(
        pd.DataFrame(
            {
                "easyqcid": ["s1", "s2", "s3", "s4", "s5"],
                "site": ["B", "A", "B", "A", "B"],
                "age": [30, 20, 25, 40, 25],
            }
        )
    )
    for module in config.modules():
        config.remove_module(module.name)
    for name in modules:
        config.add_module(name, name)
    workspace.refresh(config.snapshot())
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    workspace.resize(1200, 800)
    workspace.show()
    qtbot.waitUntil(lambda: not workspace.module_filter_task_controller.busy)
    return workspace, config


def _drag_module(qtbot, workspace, row: int, target_y: int, *, hold: int = 0) -> None:
    modules = workspace.module_list
    port = modules.viewport()
    start = modules.visualItemRect(modules.item(row)).center().y()
    # On the name in the row, as a person does: the row's widget passes it on.
    qtbot.mousePress(port, Qt.LeftButton, Qt.NoModifier, QPoint(30, start))
    step = 5 if target_y > start else -5
    for y in [*range(start, target_y, step), target_y]:
        qtbot.mouseMove(port, QPoint(30, y))
        QApplication.processEvents()
    assert modules.drop_line.isVisible()
    if hold:
        qtbot.wait(hold)
    qtbot.mouseRelease(port, Qt.LeftButton, Qt.NoModifier, QPoint(30, target_y))
    QApplication.processEvents()
    assert not modules.drop_line.isVisible()


def test_modules_are_reordered_by_dragging(qtbot, tmp_path, unsaved_question) -> None:
    names = [f"M{number:02d}" for number in range(20)]
    workspace, config = _module_page(qtbot, tmp_path, *names)
    modules = workspace.module_list

    def shown() -> list[str]:
        return [modules.item(row).data(Qt.UserRole) for row in range(modules.count())]

    def stored() -> list[str]:
        return [module.name for module in config.modules()]

    _drag_module(qtbot, workspace, 2, 3)
    names.insert(0, names.pop(2))
    qtbot.waitUntil(lambda: stored() == names)
    assert shown() == names
    # The dragged module stays selected, and its row still has its button.
    assert workspace._selected_module_name == "M02"
    assert all(modules.itemWidget(modules.item(row)) for row in range(modules.count()))

    # Held at the lower edge, the list scrolls to rows that were out of sight.
    in_sight = modules.viewport().height() // modules.visualItemRect(modules.item(0)).height()
    _drag_module(qtbot, workspace, 0, modules.viewport().height() - 3, hold=1500)
    qtbot.waitUntil(lambda: stored().index("M02") > in_sight + 1)
    assert shown() == stored()
    assert sorted(stored()) == sorted(names)

    # A plain click selects and moves nothing.
    before = stored()
    modules.scrollToTop()
    spot = modules.visualItemRect(modules.item(1)).center()
    qtbot.mouseClick(modules.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(30, spot.y()))
    assert workspace._selected_module_name == before[1]
    assert stored() == before

    # Unsaved edits: whoever keeps them keeps the order too.
    workspace.module_label.setText("edited")
    top = modules.visualItemRect(modules.item(3)).center().y()
    qtbot.mousePress(modules.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(30, top))
    qtbot.mouseRelease(modules.viewport(), Qt.LeftButton, Qt.NoModifier, QPoint(30, top))
    qtbot.waitUntil(lambda: workspace._selected_module_name == before[1])
    assert len(unsaved_question.asked) == 1
    assert workspace.module_label.text() == "edited"
    assert stored() == before


def _apply_order(qtbot, workspace, mode: str, rules=()) -> None:
    qtbot.mouseClick(workspace.set_module_order_button, Qt.LeftButton)
    dialog = workspace._module_order_dialog
    dialog.mode_buttons[mode].setChecked(True)
    assert dialog.sort_panel.isVisible() == (mode == "columns")
    if rules:
        dialog.sort_panel.set_rules(rules)
    dialog.apply_button.click()
    assert workspace._module_order_dialog is None, dialog.error_label.text()
    qtbot.waitUntil(lambda: not workspace.module_filter_task_controller.busy)


def _previewed(qtbot, workspace) -> list[str]:
    qtbot.mouseClick(workspace.view_filtered_list_button, Qt.LeftButton)
    table = workspace._module_list_preview_dialogs[-1].table_workspace
    return [
        table.service.validate_qc_identity(table.result, position)
        for position in range(table.result.matched_total)
    ]


@pytest.mark.parametrize("language", ("zh_CN", "en"))
@pytest.mark.parametrize("width", (900, 1200))
def test_the_buttons_of_the_qc_list_are_in_one_row(qtbot, tmp_path, language, width) -> None:
    workspace, _config = _module_page(qtbot, tmp_path, "AnatQC")
    workspace.language.set_language(language)
    workspace.resize(width, 800)
    QApplication.processEvents()
    row = [
        workspace.module_filter_title,
        workspace.set_module_filter_button,
        workspace.clear_module_filter_button,
        workspace.set_module_order_button,
        workspace.view_filtered_list_button,
    ]
    buttons = [widget.geometry() for widget in row[1:]]
    assert len({button.top() for button in buttons}) == 1
    # Side by side, none cut off or on top of another.
    for left, right in zip(row, row[1:]):
        assert left.geometry().right() < right.geometry().left()
    for button in row[1:]:
        assert button.width() >= button.minimumSizeHint().width()
    assert buttons[-1].right() <= workspace.module_filter_section.width()
    # What is set stands in the line below.
    summaries = (workspace.module_filter_summary, workspace.module_order_summary)
    assert all(label.geometry().top() > buttons[0].bottom() for label in summaries)
    assert summaries[0].geometry().right() < summaries[1].geometry().left()


def test_the_order_of_a_modules_list_is_chosen_and_shown(qtbot, tmp_path) -> None:
    workspace, config = _module_page(qtbot, tmp_path, "AnatQC", "FuncQC")
    config.save_module_filter("AnatQC", _expression(value="B"))
    workspace._refresh_modules("AnatQC")
    qtbot.waitUntil(lambda: not workspace.module_filter_task_controller.busy)
    assert workspace.module_order_summary.text() == "顺序：按名单"
    assert _previewed(qtbot, workspace) == ["s1", "s3", "s5"]

    _apply_order(qtbot, workspace, "columns", (SortRule("age", False), SortRule("easyqcid", False)))
    assert workspace.module_order_summary.text() == "顺序：按 age（降序）、easyqcid（降序） 排序"
    assert _previewed(qtbot, workspace) == ["s1", "s5", "s3"]
    # The other module is not concerned, and the filter stays.
    assert [module.qc_order is None for module in config.modules()] == [False, True]
    assert workspace.module_filter_summary.text() == "已筛选：3 条"

    _apply_order(qtbot, workspace, "random")
    seed = config.modules()[0].qc_order["seed"]
    assert workspace.module_order_summary.text() == "顺序：随机"
    assert _previewed(qtbot, workspace) == list(shuffled(["s1", "s3", "s5"], seed))

    # Saving the module form or another filter keeps the order.
    workspace.module_label.setText("Anatomy")
    workspace.save_module_button.click()
    assert config.modules()[0].label == "Anatomy"
    assert config.modules()[0].qc_order["seed"] == seed
    qtbot.waitUntil(lambda: not workspace.module_filter_task_controller.busy)
    qtbot.mouseClick(workspace.clear_module_filter_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy
        and workspace.module_filter_summary.text() == "全部名单"
    )
    assert _previewed(qtbot, workspace) == list(shuffled(["s1", "s2", "s3", "s4", "s5"], seed))

    # Opened again it shows what is set; the number behind the order is not shown.
    qtbot.mouseClick(workspace.set_module_order_button, Qt.LeftButton)
    dialog = workspace._module_order_dialog
    assert dialog.mode == "random" and dialog.reshuffle_button.isVisible()
    assert not [label for label in dialog.findChildren(QLabel) if str(seed) in label.text()]
    assert not dialog.reshuffled_label.isVisible()
    dialog.reshuffle_button.click()
    assert dialog.reshuffled_label.isVisible()
    dialog.reject()
    assert config.modules()[0].qc_order["seed"] == seed
    qtbot.mouseClick(workspace.set_module_order_button, Qt.LeftButton)
    dialog = workspace._module_order_dialog
    dialog.reshuffle_button.click()
    dialog.apply_button.click()
    qtbot.waitUntil(lambda: not workspace.module_filter_task_controller.busy)
    assert config.modules()[0].qc_order["seed"] != seed

    _apply_order(qtbot, workspace, "list")
    assert config.modules()[0].qc_order is None
    assert workspace.module_order_summary.text() == "顺序：按名单"


def test_an_order_by_a_column_that_is_gone_is_reported_and_can_be_replaced(
    qtbot, tmp_path
) -> None:
    workspace, config = _module_page(qtbot, tmp_path, "AnatQC")
    _apply_order(qtbot, workspace, "columns", (SortRule("age"), SortRule("site")))
    config.replace_subjects(pd.DataFrame({"easyqcid": ["s1", "s2"], "site": ["B", "A"]}))
    workspace.refresh(config.snapshot())
    qtbot.waitUntil(lambda: not workspace.module_filter_task_controller.busy)

    assert "age" in workspace.module_filter_error_label.text()
    assert not workspace.view_filtered_list_button.isEnabled()
    qtbot.mouseClick(workspace.set_module_order_button, Qt.LeftButton)
    dialog = workspace._module_order_dialog
    assert "age" in dialog.error_label.text()
    assert dialog.sort_panel.rules() == (SortRule("site"),)
    dialog.apply_button.click()
    qtbot.waitUntil(lambda: not workspace.module_filter_task_controller.busy)
    assert workspace.module_filter_error_label.text() == ""
    assert _previewed(qtbot, workspace) == ["s2", "s1"]

    # No rule at all, or unsaved edits: refused with the reason.
    qtbot.mouseClick(workspace.set_module_order_button, Qt.LeftButton)
    dialog = workspace._module_order_dialog
    dialog.sort_panel.set_rules(())
    dialog.apply_button.click()
    assert dialog.isVisible() and dialog.error_label.text()
    dialog.reject()
    workspace.module_label.setText("edited")
    qtbot.mouseClick(workspace.set_module_order_button, Qt.LeftButton)
    assert workspace._module_order_dialog is None
    assert "保存或放弃" in workspace.error_text
