from __future__ import annotations

import json
import shutil
from threading import Event, get_ident
from uuid import uuid4

import pandas as pd
import pytest
from shiboken6 import isValid
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QFont
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QGroupBox,
    QLabel,
    QListWidget,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTabWidget,
    QTextEdit,
    QToolBar,
)

from core.app_services import build_app_services
from core.configuration_service import ConfigurationError
from core.project_context_service import ProjectContextError
from core.qc_workflow_service import QcWorkflowService
from models.qcmodule import QCModule
from gui_qt.application import build_product_window
from gui_qt.i18n import LanguageController, get_or_create_language_controller
from gui_qt.main_window import QtMainWindow
from gui_qt.missing_rater_dialog import QtMissingRaterDialog
from gui_qt.qc_preferences import auto_open_viewer_on_start
from gui_qt.qc_results_page import QtQcResultsPage
from models.table_view_state import (
    ColumnViewState,
    FilterCondition,
    FilterExpression,
    FilterGroup,
    SortRule,
    filter_expression_to_json_object,
)
from tests.test_gui_qt.test_command_debug_dialog import choose_mode



def _module_payload(*, name="AnatQC", label=None, rater="rater1"):
    return {
        "name": name,
        "label": label or f"{name} label",
        "rater": rater,
        "easyqcid": None,
        "watch_mode": False,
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


def _site_filter(value: str, *, operator: str = "!=") -> FilterExpression:
    return FilterExpression(
        groups=(
            FilterGroup(
                group_id="site-filter",
                join="all",
                conditions=(
                    FilterCondition(
                        column="site",
                        operator=operator,
                        value=value,
                        condition_id="site-condition",
                    ),
                ),
            ),
        ),
    )


def _start_module_qc(window, qtbot, module_name="AnatQC"):
    previous = window.qc_controller
    window.navigation.setCurrentRow(window.modules_page_index)
    qtbot.mouseClick(
        window.config_workspace.module_start_buttons[module_name],
        Qt.LeftButton,
    )
    qtbot.waitUntil(
        lambda: window.qc_controller is not previous,
        timeout=3000,
    )
    qtbot.waitUntil(
        lambda: not window.qc_filter_task_controller.busy,
        timeout=3000,
    )
    return window.qc_controller


def _add_project(
    services,
    tmp_path,
    name,
    *,
    prefix="",
    second_module=False,
    module_label=None,
    module_rater="rater1",
    identity_first=True,
):
    configuration = services.configuration_service
    configuration.create_project(name, tmp_path)
    columns = {
        "easyqcid": ["SUB001", "SUB002", "SUB003"],
        "site": ["A", "B", "C"],
        "image": [f"/{prefix}one.nii", f"/{prefix}two.nii", f"/{prefix}three.nii"],
    }
    if not identity_first:
        columns = {
            "site": columns["site"],
            "image": columns["image"],
            "easyqcid": columns["easyqcid"],
        }
    configuration.replace_subjects(pd.DataFrame(columns))
    configuration.save_module(
        _module_payload(label=module_label, rater=module_rater),
        original_name="example",
    )
    if second_module:
        configuration.add_module("FuncQC", "Functional QC")
        configuration.save_module(
            _module_payload(name="FuncQC", rater="rater2"),
            original_name="FuncQC",
        )


def _window(qtbot, tmp_path, *, second_module=False):
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE", second_module=second_module)
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    return window, services


def _primary_navigation_labels(window):
    return [
        (
            window.project_navigation_label.text()
            if index == window.project_page_index
            else window.navigation.item(index).text().splitlines()[0]
        )
        for index in range(window.navigation.count())
    ]


def _visible_page_texts(page) -> tuple[str, ...]:
    """Return human-visible control text for the currently selected page."""

    texts: list[str] = []
    for label in page.findChildren(QLabel):
        if label.isVisibleTo(page) and label.text().strip():
            texts.append(label.text().strip())
    for button in page.findChildren(QAbstractButton):
        if button.isVisibleTo(page) and button.text().strip():
            texts.append(button.text().strip())
    for group in page.findChildren(QGroupBox):
        if group.isVisibleTo(page) and group.title().strip():
            texts.append(group.title().strip())
    for tabs in page.findChildren(QTabWidget):
        if tabs.isVisibleTo(page):
            texts.extend(
                tabs.tabText(index).strip()
                for index in range(tabs.count())
                if tabs.tabText(index).strip()
            )
    for combo in page.findChildren(QComboBox):
        if combo.isVisibleTo(page):
            texts.extend(
                combo.itemText(index).strip()
                for index in range(combo.count())
                if combo.itemText(index).strip()
            )
    return tuple(texts)


def _presentation_texts(root) -> tuple[str, ...]:
    texts: list[str] = []
    objects = (root, *root.findChildren(QObject))
    for obj in objects:
        for getter_name in ("accessibleName", "toolTip", "windowTitle"):
            getter = getattr(obj, getter_name, None)
            if getter is not None:
                value = getter()
                if isinstance(value, str) and value.strip():
                    texts.append(value.strip())
        if isinstance(obj, QLabel):
            texts.append(obj.text().strip())
        elif isinstance(obj, QAbstractButton):
            texts.append(obj.text().strip())
        if isinstance(obj, QGroupBox):
            texts.append(obj.title().strip())
        if isinstance(obj, (QLineEdit, QPlainTextEdit, QTextEdit)):
            texts.append(obj.placeholderText().strip())
        if isinstance(obj, QComboBox):
            texts.extend(obj.itemText(index).strip() for index in range(obj.count()))
        if isinstance(obj, QListWidget):
            texts.extend(obj.item(index).text().strip() for index in range(obj.count()))
        if isinstance(obj, QTabWidget):
            texts.extend(obj.tabText(index).strip() for index in range(obj.count()))
        if isinstance(obj, QTableWidget):
            texts.extend(
                obj.horizontalHeaderItem(index).text().strip()
                for index in range(obj.columnCount())
                if obj.horizontalHeaderItem(index) is not None
            )
    texts.extend(
        action.text().strip()
        for action in root.findChildren(QAction)
        if action.text().strip()
    )
    return tuple(text for text in texts if text)


def test_empty_product_shell_keeps_configuration_available_without_writes(qtbot, tmp_path) -> None:
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    window = build_product_window(services)
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert window.current_context.project_name == ""
    assert window.workspace_stack.count() == 7
    assert window.navigation.currentRow() == window.project_page_index
    assert "尚未打开项目" in window.shell_empty_label.text()
    assert not registry.exists()


def test_qt_main_window_uses_seven_direct_navigation_pages(qtbot, tmp_path) -> None:
    window, services = _window(qtbot, tmp_path)

    assert window.current_context.project_name == "SAMPLE"
    assert window.project_combo.currentText() == "SAMPLE"
    assert window.module_combo.currentData() == "AnatQC"
    assert window.table_workspace.result.matched_total == 3
    assert window.qc_workspace is None
    assert getattr(window, "qc_controller", None) is None
    assert window.config_workspace.configuration is services.configuration_service
    assert _primary_navigation_labels(window) == [
        "项目管理",
        "常量设置",
        "质控名单导入",
        "质控总名单",
        "质控模块",
        "质控结果",
    ]
    assert window.navigation.count() == 6
    assert window.cross_project_settings_page_index == 6
    assert window.project_page_index == 0
    assert window.navigation.item(window.project_page_index).text() == ""
    assert (
        window.navigation.itemWidget(
            window.navigation.item(window.project_page_index)
        )
        is window.project_navigation_content
    )
    assert window.project_navigation_label.text() == "项目管理"
    assert window.project_navigation_context.text() == "SAMPLE"
    assert window.project_navigation_context.isVisibleTo(window.navigation)
    assert window.findChild(QLabel, "activeProjectSummary") is None
    assert window.workspace_stack.count() == 7
    assert window.findChild(QListWidget, "primaryNavigation") is window.navigation
    assert window.findChild(QStackedWidget, "workspaceStack") is window.workspace_stack
    assert window.findChild(QTabWidget, "productWorkspaces") is None
    assert window.findChild(QListWidget, "primaryNavigation").isVisible()
    assert window.findChild(QStackedWidget, "workspaceStack").isVisible()
    assert window.findChild(QToolBar, "shellContextToolbar") is None
    host_font = QFont(window.font())
    assert window.navigation.spacing() == 4
    assert window.navigation.wordWrap()
    if host_font.pointSizeF() > 0:
        assert window.navigation.font().pointSizeF() == host_font.pointSizeF() + 1
    line_height = window.navigation.fontMetrics().lineSpacing()
    assert (
        window.navigation.item(
            window.qc_list_import_page_index
        ).sizeHint().height()
        >= line_height + 16
    )
    assert (
        window.navigation.item(window.project_page_index).sizeHint().height()
        >= 2 * line_height + 16
    )


def test_qt_main_window_navigation_switches_exact_page(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)

    assert window.direct_pages == (
        window.project_page,
        window.constants_page,
        window.qc_list_import_page,
        window.pre_qc_list_page,
        window.modules_page,
        window.results_page,
        window.cross_project_settings_page,
    )
    for row, page in enumerate(window.direct_pages[:-1]):
        window.navigation.setCurrentRow(row)
        assert window.workspace_stack.currentIndex() == row
        assert window.workspace_stack.currentWidget() is page

    qtbot.mouseClick(window.settings_button, Qt.LeftButton)
    assert window.navigation.currentRow() == -1
    assert window.workspace_stack.currentIndex() == (
        window.cross_project_settings_page_index
    )
    assert window.workspace_stack.currentWidget() is (
        window.cross_project_settings_page
    )

    window.navigation.setCurrentRow(window.project_page_index)
    assert window.workspace_stack.currentWidget() is window.project_page


def test_runtime_language_switch_updates_seven_pages_and_preserves_context(
    qtbot,
    tmp_path,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    context = window.current_context
    table = window.table_workspace
    table.begin_filter_edit()
    table.set_filter_draft(
        (
            FilterCondition(
                column="site",
                operator="!=",
                value="C",
                condition_id="site-not-c",
            ),
        )
    )
    assert table.apply_filter_draft()
    assert table.apply_sort_rules((SortRule("site", ascending=False),))
    assert table.apply_column_state(
        ColumnViewState(
            order=("easyqcid", "site", "image"),
            hidden=("image",),
            pinned=("easyqcid",),
        )
    )
    assert table.select_source_position(0)
    applied_state = table.applied_state
    table_result = table.result
    table_model = table.table_model
    selected_row = table.table_view.selectionModel().selectedIndexes()[0].row()
    selected_source_position = table.selected_source_position
    window.navigation.setCurrentRow(window.results_page_index)
    selected_page = window.workspace_stack.currentWidget()

    qtbot.mouseClick(window.settings_button, Qt.LeftButton)
    settings_page = window.cross_project_settings_page
    assert window.workspace_stack.currentWidget() is settings_page
    assert settings_page.language_zh_radio.isChecked()
    settings_page.language_en_radio.click()

    assert isinstance(window.language, LanguageController)
    assert window.language.language == "en"
    assert _primary_navigation_labels(window) == [
        "Project management",
        "Constants",
        "QC list import",
        "Master QC list",
        "QC modules",
        "QC results",
    ]
    assert window.navigation.item(window.project_page_index).text() == ""
    assert window.project_navigation_label.text() == "Project management"
    assert window.project_navigation_context.text() == "SAMPLE"
    assert window.navigation.accessibleName() == "EasyQC feature navigation"
    assert window.settings_button.text() == "Settings"
    assert (
        window.settings_button.accessibleName()
        == "Open cross-project settings"
    )
    assert window.workspace_stack.accessibleName() == "Current EasyQC page"
    assert window.config_workspace.project_state_preview.text() == "Open now"
    assert [
        window.config_workspace.add_score_button.text(),
        window.config_workspace.remove_score_button.text(),
        window.config_workspace.tag_editor.add_button.text(),
    ] == [
        "Add rating item",
        "Delete rating item",
        "Add tag",
    ]
    assert not hasattr(window.config_workspace, "remove_tag_button")
    assert window.current_context is context
    assert window.navigation.currentRow() == -1
    window.navigation.setCurrentRow(window.results_page_index)
    assert window.workspace_stack.currentWidget() is selected_page
    assert window.navigation.currentRow() == window.results_page_index
    assert table.applied_state is applied_state
    assert table.result is table_result
    assert table.table_model is table_model
    assert table.table_view.selectionModel().selectedIndexes()[0].row() == selected_row == 1
    assert table.selected_source_position == selected_source_position == 0
    assert table.applied_state.conditions == applied_state.conditions
    assert table.applied_state.sort_rules == applied_state.sort_rules
    assert table.applied_state.columns == applied_state.columns
    filter_chip = next(
        action
        for action in table.applied_toolbar.actions()
        if action.data() == "site-not-c"
    )
    assert filter_chip.text() == "site Does not equal C  ×"
    assert filter_chip.toolTip() == "Remove filter site Does not equal C"
    assert (
        table.table_model.headerData(1, Qt.Horizontal, Qt.ToolTipRole)
        == "Sort priority 1 · Descending"
    )

    settings_page.language_zh_radio.click()
    assert _primary_navigation_labels(window)[0] == "项目管理"
    assert window.language.language == "zh_CN"
    assert table.applied_state is applied_state
    assert table.result is table_result
    assert table.table_model is table_model
    assert table.table_view.selectionModel().selectedIndexes()[0].row() == selected_row
    assert table.selected_source_position == selected_source_position
    filter_chip = next(
        action
        for action in table.applied_toolbar.actions()
        if action.data() == "site-not-c"
    )
    assert filter_chip.text() == "site 不等于 C  ×"
    assert filter_chip.toolTip() == "移除筛选 site 不等于 C"


def test_navigation_can_collapse_and_restore_current_workspace(
    qtbot,
    tmp_path,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    window.navigation.setCurrentRow(window.results_page_index)
    selected_page = window.workspace_stack.currentWidget()

    assert not window.navigation_collapsed
    assert window.navigation_panel.minimumWidth() >= 202
    assert window.navigation.isVisible()
    expanded_toggle_y = (
        window.navigation_header.y()
        + window.navigation_toggle_button.y()
    )
    qtbot.mouseClick(window.navigation_toggle_button, Qt.LeftButton)

    assert window.navigation_collapsed
    assert window.navigation_panel.maximumWidth() <= 52
    assert window.navigation_toggle_button.isVisible()
    assert not window.navigation.isVisible()
    assert not window.settings_bar.isVisible()
    assert hasattr(window, "settings_button")
    assert not hasattr(window, "language_button")
    assert (
        window.navigation_header.y()
        + window.navigation_toggle_button.y()
        == expanded_toggle_y
    )
    assert window.workspace_stack.currentWidget() is selected_page
    assert window.navigation.currentRow() == window.results_page_index

    window.resize(760, 560)
    qtbot.mouseClick(window.navigation_toggle_button, Qt.LeftButton)

    assert not window.navigation_collapsed
    assert window.navigation_panel.minimumWidth() >= 202
    assert window.navigation.isVisible()
    assert window.settings_bar.isVisible()
    assert window.settings_button.isVisible()
    assert (
        window.navigation_header.y()
        + window.navigation_toggle_button.y()
        == expanded_toggle_y
    )
    assert window.workspace_stack.currentWidget() is selected_page
    assert window.navigation.currentRow() == window.results_page_index


def test_cross_project_settings_page_opens_without_execution_tab(qtbot, tmp_path) -> None:
    settings = QSettings(
        str(tmp_path / "shell-setting.ini"),
        QSettings.IniFormat,
    )
    language = LanguageController(settings=settings)
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    window = QtMainWindow(
        services,
        language=language,
        settings=settings,
    )
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    qtbot.mouseClick(window.settings_button, Qt.LeftButton)
    assert window.workspace_stack.currentWidget() is (
        window.cross_project_settings_page
    )
    page = window.cross_project_settings_page

    language.set_language("en")
    assert window.project_navigation_label.text() == "Project management"
    assert window.settings_button.text() == "Settings"
    assert [page.tabs.tabText(index) for index in range(page.tabs.count())] == [
        "Constant templates",
        "QC module templates",
        "Function library",
        "List code",
        "Column code",
        "QC window",
        "Environment",
        "Language",
    ]


def _run_python_tab(qtbot, dialog, code):
    dialog.mode_tabs.setCurrentWidget(dialog.python_page)
    page = dialog.python_page
    page.code_edit.setPlainText(code)
    assert page.run()
    qtbot.waitUntil(lambda: not page.busy, timeout=5000)
    return page


def test_master_list_python_tab_writes_columns_and_journals_code(qtbot, tmp_path) -> None:
    window, services = _window(qtbot, tmp_path)
    workspace = window.table_workspace
    dialog = workspace.open_derived_column_dialog()
    assert dialog.python_page is not None
    page = _run_python_tab(qtbot, dialog, "df['site_lower'] = df['site'].str.lower()")
    assert page.changes_label.text() == "新增列：site_lower"
    with qtbot.waitSignal(dialog.pythonApplied, timeout=5000):
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)

    config = services.configuration_service
    assert config.subjects()["site_lower"].tolist() == ["a", "b", "c"]
    entry = services.journal_service.load(config.current_project)[-1]
    assert entry.tag == "python.run" and "df['site_lower']" in entry.text
    assert workspace.derive_status_label.text() == "已应用 Python：新增列：site_lower"
    qtbot.waitUntil(
        lambda: "site_lower" in {profile.name for profile in workspace.service.profiles},
        timeout=5000,
    )


def test_generated_column_scrolls_into_view_in_the_master_list(qtbot, tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    config = services.configuration_service
    frame = config.subjects()
    for index in range(12):
        frame[f"long column name {index}"] = [f"some value {index}"] * len(frame)
    config.replace_subjects(frame)
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.resize(1100, 760)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    window.navigation.setCurrentRow(window.pre_qc_list_page_index)
    workspace = window.table_workspace
    table = workspace.table_view
    qtbot.wait(20)
    assert table.horizontalScrollBar().value() == 0

    dialog = workspace.open_derived_column_dialog()
    dialog.name_edit.setText("flag")
    dialog.editor.set_formula('"yes"')
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: "flag" in workspace.table_model.column_names(), timeout=5000
    )
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)
    qtbot.wait(20)

    section = list(workspace.table_model.column_names()).index("flag")
    left = table.horizontalHeader().sectionViewportPosition(section)
    assert 0 <= left < table.viewport().width()
    assert table.horizontalScrollBar().value() > 0


def test_stretched_last_column_width_is_not_stored_in_the_view(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    window.navigation.setCurrentRow(window.pre_qc_list_page_index)
    workspace = window.table_workspace
    qtbot.wait(20)
    columns = [str(column) for column in workspace.table_model.column_names()]
    last = columns[-1]
    header = workspace.table_view.horizontalHeader()
    # Few columns: the last one fills the rest of the table.
    assert header.sectionSize(columns.index(last)) > 300

    captured = dict(
        workspace._columns_with_current_widths(workspace.applied_state.columns).widths
    )
    assert last not in captured
    assert "site" in captured or last == "site"


def test_results_python_tab_adds_view_only_columns_until_refresh(qtbot, tmp_path) -> None:
    window, services = _window(qtbot, tmp_path)
    results = window.results_page
    dialog = results.table_workspace.open_derived_column_dialog()
    page = _run_python_tab(qtbot, dialog, "df['id_len'] = df['easyqcid'].str.len()")
    assert dialog.generate_button.text() == "添加到结果视图"
    with qtbot.waitSignal(dialog.pythonApplied, timeout=5000):
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    assert "id_len" in {profile.name for profile in results.wide_service.profiles}
    assert results.python_columns == ("id_len",)
    assert "id_len" not in services.configuration_service.subjects().columns
    assert results.table_workspace.derive_status_label.text().startswith("已添加到结果视图：id_len")

    assert window.refresh_results()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)
    assert "id_len" not in {profile.name for profile in results.wide_service.profiles}
    assert results.python_columns == ()
    assert results.table_workspace.derive_status_label.text().startswith(
        "结果已刷新，Python 添加的列（id_len）已清除"
    )


def test_opening_settings_refreshes_stale_template_lists(qtbot, tmp_path) -> None:
    window, services = _window(qtbot, tmp_path)
    page = window.cross_project_settings_page
    assert page.module_list.count() == 0

    services.template_service.add_module(
        QCModule(name="AnatQC", label="解剖质控"),
        display_order=10,
    )
    assert page.module_list.count() == 0

    qtbot.mouseClick(window.settings_button, Qt.LeftButton)

    assert window.workspace_stack.currentWidget() is page
    assert page.module_list.count() == 1
    assert page.module_list.item(0).text() == "AnatQC — 解剖质控"


def test_settings_language_toggle_without_losing_page_or_draft(
    qtbot,
    tmp_path,
) -> None:
    window, services = _window(qtbot, tmp_path)
    window.language.set_language("zh_CN")
    window.navigation.setCurrentRow(window.qc_list_import_page_index)
    selected_page = window.workspace_stack.currentWidget()
    draft = pd.DataFrame(
        {"easyqcid": ["DRAFT001", "DRAFT002"], "site": ["A", "B"]}
    )
    window.config_workspace.subjects_tab._install_draft(draft)

    assert window.findChild(QComboBox, "languageSelector") is None
    qtbot.mouseClick(window.settings_button, Qt.LeftButton)
    settings_page = window.cross_project_settings_page
    assert settings_page.language_zh_radio.isChecked()
    settings_page.language_en_radio.click()

    assert window.language.language == "en"
    assert settings_page.language_en_radio.isChecked()
    window.navigation.setCurrentRow(window.qc_list_import_page_index)
    assert window.workspace_stack.currentWidget() is selected_page
    pd.testing.assert_frame_equal(
        window.config_workspace.subjects_tab.draft,
        draft,
    )
    pd.testing.assert_frame_equal(
        services.configuration_service.subjects(),
        window.current_context.subjects,
    )

    settings_page.language_zh_radio.click()
    assert window.language.language == "zh_CN"
    assert settings_page.language_zh_radio.isChecked()
    window.navigation.setCurrentRow(window.qc_list_import_page_index)
    assert window.workspace_stack.currentWidget() is selected_page
    pd.testing.assert_frame_equal(
        window.config_workspace.subjects_tab.draft,
        draft,
    )


def test_runtime_language_switch_preserves_label_and_rater_identity(
    qtbot,
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(
        services,
        tmp_path,
        "SAMPLE",
        module_label="常量设置",
        module_rater="rater_cn",
    )
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    window.language.set_language("en")

    assert window.current_context.project_name == "SAMPLE"
    assert window.project_navigation_context.text() == "SAMPLE"
    assert window.project_combo.currentText() == "SAMPLE"
    module_item = window.config_workspace.module_list.item(0)
    module_row = window.config_workspace.module_list.itemWidget(module_item)
    identity = module_row.findChild(QLabel, "moduleRowIdentity")
    assert identity.text() == "常量设置 · AnatQC · rater_cn"
    assert module_row.findChild(QLabel, "moduleRowTitle") is None
    assert module_row.findChild(QLabel, "moduleRowDetail") is None
    start_button = module_row.findChild(QPushButton, "moduleRowStart")
    assert start_button.text() == "Start QC"
    assert start_button.accessibleName() == "Start QC 常量设置"


def test_all_seven_pages_have_no_untranslated_chinese_in_english_mode(
    qtbot,
    tmp_path,
) -> None:
    get_or_create_language_controller().set_language("en")
    window, _services = _window(qtbot, tmp_path)
    window.language.set_language("en")
    untranslated: dict[int, list[str]] = {}

    for index, page in enumerate(window.direct_pages):
        window.navigation.setCurrentRow(index)
        qtbot.wait(1)
        # Chinese characters and full-width punctuation such as "、" or "："
        # (the language switch's own "中文" label is meant to stay).
        values = [text for text in _chinese_texts(page) if text != "中文"]
        if values:
            untranslated[index] = values

    window.language.set_language("zh_CN")
    assert untranslated == {}


def test_results_navigation_owns_direct_shared_results_page(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    window.navigation.setCurrentRow(window.results_page_index)

    assert isinstance(window.results_page, QtQcResultsPage)
    assert window.results_workspace is window.results_page.table_workspace
    assert window.results_workspace is not window.table_workspace
    assert window.results_workspace.service is window.current_context.table_view_service
    assert window.results_page.wide_service is window.current_context.table_view_service
    assert (
        window.results_page.long_service
        is window.current_context.long_results_table_view_service
    )
    assert window.results_page.current_mode == "wide"
    assert window.results_workspace.row_key_columns == ("easyqcid",)
    assert window.workspace_stack.currentWidget() is window.results_page
    assert window.findChild(QLabel, "qcResultsTitle") is None

    def unexpected_load(*_args, **_kwargs):
        raise AssertionError("results mode switching must not load ratings")

    monkeypatch.setattr(
        type(window.services.rating_service),
        "load_state",
        unexpected_load,
    )
    assert window.results_page.toggle_result_mode() == "long"
    assert (
        window.results_workspace.service
        is window.current_context.long_results_table_view_service
    )
    assert window.results_workspace.row_key_columns == (
        "easyqcid",
        "module_name",
        "rater",
    )
    assert window.results_page.toggle_result_mode() == "wide"


def test_non_first_easyqcid_project_loads_and_module_launch_click_responds(
    qtbot,
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(
        services,
        tmp_path,
        "SAMPLE",
        identity_first=False,
    )
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert window.current_context.project_name == "SAMPLE"
    assert window.table_workspace.applied_state.columns.order[0] == "easyqcid"
    window.navigation.setCurrentRow(window.modules_page_index)
    qtbot.mouseClick(
        window.config_workspace.module_start_buttons["AnatQC"],
        Qt.LeftButton,
    )
    qtbot.waitUntil(lambda: window.qc_controller is not None, timeout=3000)

    assert window.qc_controller.isVisible()
    assert (
        window.config_workspace.module_launch_status_label.text()
        == "已启动质控：AnatQC label"
    )


def test_pre_qc_derived_column_action_persists_and_refreshes_both_tables(
    qtbot,
    tmp_path,
) -> None:
    window, services = _window(qtbot, tmp_path)
    window.resize(1180, 760)
    window.navigation.setCurrentRow(window.pre_qc_list_page_index)
    qtbot.waitUntil(
        lambda: window.table_workspace.pinned_view.width()
        == min(
            window.table_workspace._pinned_content_width(),
            int(
                window.table_workspace.table_surface.contentsRect().width()
                * window.table_workspace.PINNED_SURFACE_FRACTION
            ),
        )
    )
    assert (
        window.table_workspace.pinned_view.geometry().right()
        < window.table_workspace.table_view.geometry().left()
    )

    assert window.table_workspace.derive_action.text() == "新增列"
    assert window.results_workspace.derive_action.text() == "新增列"
    assert window.table_workspace.columns_action.text().startswith("列显示")
    assert window.results_workspace.columns_action.text().startswith("列显示")
    qtbot.mouseClick(window.table_workspace.derive_button, Qt.LeftButton)
    dialog = window.table_workspace.derived_column_dialog
    assert dialog is not None and dialog.isVisible()
    dialog.name_edit.setText("site_copy")
    dialog.editor.set_formula("[site]")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)

    qtbot.waitUntil(
        lambda: "site_copy" in window.current_context.subjects.columns,
        timeout=5000,
    )
    qtbot.waitUntil(
        lambda: not window.context_task_controller.busy,
        timeout=5000,
    )

    assert services.configuration_service.subjects()["site_copy"].tolist() == [
        "A",
        "B",
        "C",
    ]
    assert "site_copy" in {
        profile.name for profile in window.table_workspace.service.profiles
    }
    assert "site_copy" in {
        profile.name for profile in window.results_workspace.service.profiles
    }
    assert window.table_workspace.derive_status_label.text() == "已生成列：site_copy"


def test_results_page_derive_dialog_offers_rating_columns_and_persists(
    qtbot,
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    project = services.configuration_service.current_project
    subjects = services.configuration_service.subjects()
    anat = QcWorkflowService(
        _module_payload(),
        subjects,
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    anat.set_score("1", "Good")
    anat.save()

    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    window.navigation.setCurrentRow(window.results_page_index)

    assert window.results_workspace.derive_button is not None
    qtbot.mouseClick(window.results_workspace.derive_button, Qt.LeftButton)
    dialog = window.results_workspace.derived_column_dialog
    assert dialog is not None and dialog.isVisible()
    combo_columns = [
        dialog.editor.column_combo.itemData(index)
        for index in range(dialog.editor.column_combo.count())
    ]
    assert "site" in combo_columns
    assert "AnatQC.rater1.score1" in combo_columns

    dialog.name_edit.setText("site_from_results")
    dialog.editor.set_formula("[site]")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: "site_from_results" in window.current_context.subjects.columns,
        timeout=5000,
    )
    qtbot.waitUntil(
        lambda: not window.context_task_controller.busy,
        timeout=5000,
    )

    assert services.configuration_service.subjects()["site_from_results"].tolist() == [
        "A",
        "B",
        "C",
    ]


def test_row_context_menus_cover_pre_qc_results_and_active_qc_queue(
    qtbot,
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(
        services,
        tmp_path,
        "SAMPLE",
        second_module=True,
    )
    services.configuration_service.save_module_filter(
        "FuncQC",
        _site_filter("B", operator="=="),
    )
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    pre_index = window.table_workspace.table_model.index(0, 0)
    window.table_workspace._open_row_context_menu(
        window.table_workspace.pinned_view,
        window.table_workspace.pinned_view.visualRect(pre_index).center(),
    )
    pre_menu = window.table_workspace.active_row_context_menu
    assert pre_menu is not None
    assert not pre_menu.module_actions["FuncQC"].isEnabled()

    result_index = window.results_workspace.table_model.index(1, 1)
    window.results_workspace._open_row_context_menu(
        window.results_workspace.table_view,
        window.results_workspace.table_view.visualRect(result_index).center(),
    )
    results_menu = window.results_workspace.active_row_context_menu
    assert results_menu is not None
    assert results_menu.module_actions["FuncQC"].isEnabled()
    results_menu.module_actions["FuncQC"].trigger()
    qtbot.waitUntil(
        lambda: (
            not window.qc_filter_task_controller.busy
            and window.active_workflow is not None
            and window.active_workflow.current_module.name == "FuncQC"
        ),
        timeout=3000,
    )

    assert window.qc_controller is not None
    assert window.active_workflow.current_module.name == "FuncQC"
    assert window.active_workflow.subject_ids == ("SUB002",)
    queue_index = window.qc_workspace.queue_model.index(0, 1)
    window.qc_workspace._open_queue_context_menu(
        window.qc_workspace.queue_table.visualRect(queue_index).center()
    )
    assert window.qc_workspace.active_row_context_menu is not None
    assert (
        window.qc_workspace.active_row_context_menu.context.easyqcid
        == "SUB002"
    )


def test_long_results_row_menu_uses_composite_identity_but_existing_easyqcid_context(
    qtbot,
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE", second_module=True)
    project = services.configuration_service.current_project
    subjects = services.configuration_service.subjects()
    anat = QcWorkflowService(
        _module_payload(),
        subjects,
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    anat.set_score("1", "Good")
    anat.save()
    func = QcWorkflowService(
        _module_payload(name="FuncQC", rater="rater2"),
        subjects,
        rating_dir=project.rating_dir / "FuncQC" / "rater2",
        code_executor=services.code_executor,
    )
    func.set_score("1", "Fair")
    func.save()
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert window.results_page.toggle_result_mode() == "long"
    assert window.results_workspace.result.matched_total == 2
    second = window.results_workspace.table_model.index(1, 0)
    window.results_workspace._open_row_context_menu(
        window.results_workspace.pinned_view,
        window.results_workspace.pinned_view.visualRect(second).center(),
    )

    menu = window.results_workspace.active_row_context_menu
    assert menu is not None
    assert menu.context.easyqcid == "SUB001"
    assert set(menu.record_actions) == {
        ("SUB001", "AnatQC", "rater1"),
        ("SUB001", "FuncQC", "rater2"),
    }


def test_row_record_starts_read_only_and_same_module_dirty_launch_refocuses(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: QMessageBox.Yes,
    )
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

    first_index = window.table_workspace.table_model.index(0, 0)
    window.table_workspace._open_row_context_menu(
        window.table_workspace.pinned_view,
        window.table_workspace.pinned_view.visualRect(first_index).center(),
    )
    record_menu = window.table_workspace.active_row_context_menu
    record_menu.record_actions[("SUB001", "AnatQC", "rater1")].trigger()

    assert window.active_workflow.subject_ids == ("SUB001", "SUB002", "SUB003")
    assert window.active_workflow.initial_read_only
    assert not window.active_workflow.watch_mode
    assert window.active_workflow.current_module.scores["1"].value == "Good"
    assert window.qc_workspace.read_only_box.isChecked()
    assert window.qc_workspace.read_only_box.isEnabled()
    window.qc_workspace.read_only_box.click()
    assert window.qc_workspace.score_buttons["1"]["Fair"].isEnabled()

    window.table_workspace._open_row_context_menu(
        window.table_workspace.pinned_view,
        window.table_workspace.pinned_view.visualRect(first_index).center(),
    )
    window.table_workspace.active_row_context_menu.module_actions[
        "AnatQC"
    ].trigger()
    qtbot.waitUntil(
        lambda: (
            not window.qc_filter_task_controller.busy
            and window.active_workflow is not None
            and not window.active_workflow.watch_mode
        ),
        timeout=3000,
    )
    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Fair"], Qt.LeftButton)
    assert window.active_workflow.dirty
    current_controller = window.qc_controller

    second_index = window.table_workspace.table_model.index(1, 0)
    window.table_workspace._open_row_context_menu(
        window.table_workspace.pinned_view,
        window.table_workspace.pinned_view.visualRect(second_index).center(),
    )
    window.table_workspace.active_row_context_menu.module_actions[
        "AnatQC"
    ].trigger()

    # Multi-instance semantics: the same (module, rater) may open another
    # writable window even while a dirty draft lives in the first one.
    qtbot.waitUntil(
        lambda: window.qc_controller is not current_controller,
        timeout=3000,
    )
    qtbot.waitUntil(lambda: not window.qc_filter_task_controller.busy, timeout=3000)
    assert window.qc_controller is not current_controller
    assert current_controller in window.qc_controllers
    assert current_controller.workflow.current_easyqcid == "SUB001"
    assert current_controller.workflow.dirty
    assert window.shell_error_label.text() == ""


def test_three_requested_pages_present_same_table_action_order(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)

    def root(text: str) -> str:
        return text.split(" (", 1)[0]

    import_page = window.config_workspace.subjects_tab
    import_actions = [
        root(button.text())
        for button in (
            import_page.filter_button,
            import_page.sort_button,
            import_page.columns_button,
            import_page.derive_button,
        )
    ]
    pre_qc_actions = [
        root(action.text())
        for action in (
            window.table_workspace.filter_action,
            window.table_workspace.sort_action,
            window.table_workspace.columns_action,
            window.table_workspace.derive_action,
        )
    ]
    result_actions = [
        root(action.text())
        for action in (
            window.results_workspace.filter_action,
            window.results_workspace.sort_action,
            window.results_workspace.columns_action,
            window.results_workspace.derive_action,
        )
    ]

    expected = ["筛选", "排序", "列显示", "新增列"]
    assert import_actions == expected
    assert pre_qc_actions == expected
    assert result_actions == expected


def test_results_refresh_preserves_clean_qc_controller_and_view_state(
    qtbot,
    tmp_path,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    controller = _start_module_qc(window, qtbot)
    assert window.results_workspace.apply_sort_rules(
        (SortRule("site", ascending=False),)
    )

    window.navigation.setCurrentRow(window.results_page_index)
    qtbot.mouseClick(window.results_page.refresh_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert window.qc_controller is controller
    assert window.results_workspace.applied_state.sort_rules == (
        SortRule("site", ascending=False),
    )
    assert not window.results_page.error_label.isVisible()


def test_results_refresh_error_is_visible_and_later_success_clears_it(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, services = _window(qtbot, tmp_path)
    window.navigation.setCurrentRow(window.results_page_index)
    real_prepare = services.project_context_service.prepare_initial

    def fail_prepare():
        raise ProjectContextError("rating aggregation unavailable")

    monkeypatch.setattr(
        services.project_context_service,
        "prepare_initial",
        fail_prepare,
    )
    qtbot.mouseClick(window.results_page.refresh_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    assert "rating aggregation unavailable" in window.results_page.error_label.text()

    monkeypatch.setattr(
        services.project_context_service,
        "prepare_initial",
        real_prepare,
    )
    qtbot.mouseClick(window.results_page.refresh_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    assert not window.results_page.error_label.isVisible()


def test_results_refresh_rejects_dirty_qc_with_specific_visible_error(
    qtbot,
    tmp_path,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    _start_module_qc(window, qtbot)
    qtbot.mouseClick(
        window.qc_workspace.score_buttons["1"]["Good"],
        Qt.LeftButton,
    )

    window.navigation.setCurrentRow(window.results_page_index)
    qtbot.mouseClick(window.results_page.refresh_button, Qt.LeftButton)

    assert not window.context_task_controller.busy
    assert window.qc_workspace.workflow.dirty
    assert window.results_page.error_label.text() == (
        "请先保存或放弃当前质控修改，再刷新结果"
    )
    assert window.qc_controller.close_discarding_draft()


def test_direct_configuration_pages_have_no_visible_nested_tabs(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)

    assert window.config_workspace.tabs.isHidden()
    assert window.config_workspace.constants_tab.parentWidget() is window.constants_page
    assert isinstance(window.qc_list_import_scroll, QScrollArea)
    assert window.qc_list_import_scroll.widgetResizable()
    assert window.qc_list_import_scroll.widget() is window.config_workspace.subjects_tab
    assert window.config_workspace.subjects_tab.parentWidget() is (
        window.qc_list_import_scroll.viewport()
    )
    assert window.config_workspace.modules_tab.parentWidget() is window.modules_page
    for page_index, page, content in (
        (
            window.qc_list_import_page_index,
            window.qc_list_import_page,
            window.config_workspace.subjects_tab,
        ),
        (
            window.constants_page_index,
            window.constants_page,
            window.config_workspace.constants_tab,
        ),
        (
            window.modules_page_index,
            window.modules_page,
            window.config_workspace.modules_tab,
        ),
    ):
        window.navigation.setCurrentRow(page_index)
        qtbot.waitUntil(page.isVisible)
        assert content.isVisibleTo(page)
        assert content.size().width() > 0
        assert content.size().height() > 0


def test_direct_module_page_keeps_module_filter_transaction_reachable(
    qtbot,
    tmp_path,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    workspace = window.config_workspace
    window.resize(720, 560)
    window.navigation.setCurrentRow(window.modules_page_index)
    qtbot.waitUntil(window.modules_page.isVisible)
    qtbot.waitUntil(
        lambda: not workspace.module_filter_task_controller.busy,
        timeout=3000,
    )
    workspace.module_editor_scroll.ensureWidgetVisible(
        workspace.clear_module_filter_button
    )

    assert workspace.module_filter_section.isVisibleTo(window.modules_page)
    assert workspace.module_filter_summary.text() == "全部名单"
    assert workspace.set_module_filter_button.isVisibleTo(window.modules_page)
    assert workspace.clear_module_filter_button.isVisibleTo(window.modules_page)


def test_shell_uses_neutral_list_language_for_visible_context(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)

    visible_shell_text = " ".join(
        [
            *(
                window.navigation.item(index).text()
                for index in range(window.navigation.count())
            ),
            window.shell_status_label.text(),
            window.shell_empty_label.text(),
        ]
    ).casefold()
    assert not hasattr(window, "qc_placeholder")
    assert not hasattr(window, "qc_page")
    assert "受试者" not in visible_shell_text
    assert "被试" not in visible_shell_text
    assert "变量设置" not in visible_shell_text
    assert "subject" not in visible_shell_text


def test_all_seven_pages_use_approved_runtime_vocabulary_without_repeated_titles(
    qtbot,
    tmp_path,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    forbidden = (
        "受试者",
        "被试",
        "变量设置",
        "项目设置",
        "重新打开图像",
        "查看器已连接",
        "open qc",
        "subject",
    )

    assert window.windowTitle() == "EasyQC"
    assert window.shell_status_label.text() == "已加载项目：SAMPLE"

    def _check_page_vocabulary(navigation_label: str, page) -> None:
        qtbot.waitUntil(page.isVisible)
        visible = _visible_page_texts(page)
        normalized = "\n".join(visible).casefold()
        # The approved destination "跨项目设置" may appear in help text; it
        # must not be mistaken for the obsolete page label "项目设置".
        normalized = normalized.replace("跨项目设置", "")
        assert not any(term.casefold() in normalized for term in forbidden), (
            navigation_label,
            visible,
        )
        assert navigation_label not in visible

    for row, (navigation_label, page) in enumerate(
        zip(
            window.NAVIGATION_LABELS,
            window.direct_pages[: len(window.NAVIGATION_LABELS)],
            strict=True,
        )
    ):
        window.navigation.setCurrentRow(row)
        _check_page_vocabulary(navigation_label, page)

    window._open_cross_project_settings()
    _check_page_vocabulary(
        window.settings_button.text(),
        window.cross_project_settings_page,
    )

    module_header = window.config_workspace.module_list_header.layout()
    project_header = window.config_workspace.project_list_header.layout()
    assert module_header.indexOf(window.config_workspace.module_list_title) < (
        module_header.indexOf(window.config_workspace.module_list_toolbar)
    )
    assert project_header.indexOf(window.config_workspace.project_list_title) < (
        project_header.indexOf(window.config_workspace.project_toolbar)
    )
    assert window.config_workspace.new_module_action.text() == "新建模块"
    assert window.config_workspace.import_module_action.text() == "导入模块"


def test_pre_qc_and_results_share_one_chinese_table_inspector_vocabulary(
    qtbot,
    tmp_path,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    expected_outer = {
        "筛选",
        "排序",
        "列显示",
        "查找",
        "视图设置",
        "关闭",
        "重置",
        "取消",
        "应用",
    }
    expected_filter = {
        "组间关系",
        "添加组",
        "组内关系",
        "删除组",
        "添加条件",
        "启用",
        "列",
        "条件",
        "值",
        "删除",
    }
    forbidden_english_controls = {
        "Filter",
        "Sort",
        "Columns",
        "Find",
        "Export…",
        "Previous",
        "Next",
        "View options",
        "Close",
        "Reset",
        "Cancel",
        "Apply",
        "Across groups",
        "Add group",
        "Within this group",
        "Remove group",
        "Add condition",
        "Use",
        "Column",
        "Operator",
        "Value",
        "Remove",
    }

    for page_index, workspace in (
        (window.pre_qc_list_page_index, window.table_workspace),
        (window.results_page_index, window.results_workspace),
    ):
        window.navigation.setCurrentRow(page_index)
        workspace.open_filter_inspector()
        qtbot.waitUntil(workspace.view_inspector.isVisible)
        visible = set(_visible_page_texts(window.workspace_stack.currentWidget()))
        assert expected_outer <= visible
        assert expected_filter <= visible
        assert forbidden_english_controls.isdisjoint(visible)
        assert workspace.export_action.text() == "导出…"
        assert workspace.export_action in workspace.action_toolbar.actions()
        assert [workspace.inspector_tabs.tabText(index) for index in range(3)] == [
            "筛选",
            "排序",
            "列显示",
        ]
        assert workspace.inspector_filter_panel.top_join_combo.itemText(0) == "满足全部组"
        assert workspace.inspector_filter_panel.group_editors[0].join_combo.itemText(0) == (
            "满足全部"
        )
        assert workspace.inspector_filter_panel.condition_rows[0].operator_combo.itemText(0) == (
            "等于"
        )
        workspace.open_sort_inspector()
        assert workspace.inspector_sort_panel.add_button.text() == "添加排序"
        rule_row = workspace.inspector_sort_panel.add_rule()
        assert rule_row.direction_combo.itemText(0) == "升序"
        workspace.open_columns_inspector()
        assert workspace.inspector_columns_panel.search_label.text() == "搜索列"
        assert workspace.inspector_columns_panel.pin_button.text() == "固定"
        workspace.close_view_inspector()


def test_product_shell_reduced_viewport_keeps_navigation_and_content_reachable(
    qtbot,
    tmp_path,
) -> None:
    long_project = "PROJECT_WITH_A_VERY_LONG_CROSS_PLATFORM_NAME_" + "QC_" * 12
    long_module = "解剖结构质量控制模块_需要完整显示给人工复核人员_" + "模块" * 12
    services = build_app_services(tmp_path / "projects.json")
    _add_project(
        services,
        tmp_path,
        long_project,
        module_label=long_module,
    )
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert window.minimumWidth() <= 720
    window.resize(720, 560)
    qtbot.waitUntil(lambda: window.width() == 720)
    assert window.navigation.isVisible()
    assert window.workspace_stack.isVisible()
    assert window.navigation.width() >= window.navigation.minimumSizeHint().width()
    assert window.reload_action.shortcut().toString()
    assert window.project_combo.toolTip() == long_project
    assert window.module_combo.toolTip() == window.module_combo.currentText()
    assert long_module in window.module_combo.toolTip()


def test_pre_qc_list_has_no_qc_launch_action(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path)
    table = window.table_workspace
    assert table.apply_sort_rules((SortRule("site", ascending=False),))
    assert table.select_source_position(2)

    assert not table.open_qc_action.isVisible()
    assert table.open_qc_action not in table.action_toolbar.actions()
    assert window.qc_workspace is None


def test_module_rows_are_the_sole_visible_qc_launch_and_use_exact_module_name(
    qtbot,
    tmp_path,
) -> None:
    window, _services = _window(qtbot, tmp_path, second_module=True)
    window.navigation.setCurrentRow(window.modules_page_index)
    qtbot.waitUntil(window.modules_page.isVisible)
    qtbot.waitUntil(
        lambda: all(
            button.isVisible()
            for button in window.config_workspace.module_start_buttons.values()
        )
    )

    visible_launch_buttons = [
        button
        for button in window.findChildren(QPushButton)
        if button.isVisible() and button.text() == "启动质控"
    ]
    assert set(visible_launch_buttons) == set(
        window.config_workspace.module_start_buttons.values()
    )
    assert len(visible_launch_buttons) == 2
    assert all(
        any(
            row_widget is not None and row_widget.isAncestorOf(button)
            for row in range(window.config_workspace.module_list.count())
            for row_widget in [
                window.config_workspace.module_list.itemWidget(
                    window.config_workspace.module_list.item(row)
                )
            ]
        )
        for button in visible_launch_buttons
    )

    _start_module_qc(window, qtbot, "FuncQC")

    assert window.qc_workspace.workflow.current_module.name == "FuncQC"
    assert window.qc_controller is not None
    assert window.qc_controller.isWindow()
    assert window.qc_controller.parent() is None
    assert window.qc_controller.windowTitle() == (
        f"EasyQC · FuncQC · rater2 · {window.qc_workspace.workflow.current_easyqcid}[*]"
    )
    central = window.qc_controller.centralWidget().layout()
    assert central.itemAt(0).widget() is window.qc_workspace
    assert central.itemAt(1).widget() is window.qc_controller.command_output_panel
    assert window.qc_controller.command_output_panel.status_only
    assert window.qc_controller.isVisible()
    assert window.module_combo.currentData() == "FuncQC"
    assert window.config_workspace._selected_module_name == "FuncQC"


def test_module_launch_core_error_remains_visible_on_module_page(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    window.navigation.setCurrentRow(window.modules_page_index)

    def fail_launch(*_args, **_kwargs):
        raise ProjectContextError("查看器配置缺少 image 列")

    monkeypatch.setattr(
        window.context_service,
        "create_qc_workflow",
        fail_launch,
    )
    qtbot.mouseClick(
        window.config_workspace.module_start_buttons["AnatQC"],
        Qt.LeftButton,
    )
    qtbot.waitUntil(
        lambda: not window.qc_filter_task_controller.busy,
        timeout=3000,
    )

    assert window.qc_controller is None
    assert window.config_workspace.module_launch_status_label.isVisibleTo(
        window.modules_page
    )
    assert (
        window.config_workspace.module_launch_status_label.text()
        == "启动失败：查看器配置缺少 image 列"
    )


def test_module_launch_supports_multiple_live_controllers(qtbot, tmp_path) -> None:
    window, _services = _window(qtbot, tmp_path, second_module=True)
    first_controller = _start_module_qc(window, qtbot)
    first_workflow = first_controller.workflow
    first_executor = first_workflow._code_executor

    second_controller = _start_module_qc(window, qtbot, "FuncQC")

    # Different modules coexist as independent top-level windows.
    assert window.qc_controller is second_controller
    assert window.qc_workspace.workflow is not first_workflow
    assert isValid(first_controller) and first_controller.isVisible()
    assert second_controller.isVisible()
    assert window.qc_controllers == [first_controller, second_controller]
    # Each window owns a dedicated CodeExecutor (isolated viewers/output).
    assert second_controller.workflow._code_executor is not first_executor

    # Same (module, rater) launch opens ANOTHER independent window
    # (multi-open allowed; last write wins per rating file).
    focused = window.start_qc_module("AnatQC")
    assert focused
    qtbot.waitUntil(lambda: len(window.qc_controllers) == 3, timeout=3000)
    qtbot.waitUntil(lambda: not window.qc_filter_task_controller.busy, timeout=3000)
    assert first_controller in window.qc_controllers

    # Closing one window keeps the others alive; the slot falls back to the
    # most recently opened remaining window (the third one here).
    second_controller.close()
    qtbot.waitUntil(lambda: second_controller not in window.qc_controllers)
    assert first_controller in window.qc_controllers
    assert window.qc_controller is window.qc_controllers[-1]
    assert first_workflow is not None


def test_stale_table_callback_is_rejected_after_same_id_project_switch(qtbot, tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "ALPHA", prefix="alpha/")
    _add_project(services, tmp_path, "BETA", prefix="beta/")
    window = build_product_window(services)
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    qtbot.waitUntil(
        lambda: not window.config_workspace.module_filter_task_controller.busy,
        timeout=3000,
    )
    assert window.load_project("ALPHA")
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    stale_callback = window.table_workspace.on_open_qc

    assert window.load_project("BETA")
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    current_workflow = window.qc_workspace
    stale_callback("SUB001")

    assert window.current_context.project_name == "BETA"
    assert window.qc_workspace is current_workflow
    assert "已失效" in window.shell_error_label.text()


def test_module_filter_save_blocks_project_switch_and_module_launch(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "ALPHA", prefix="alpha/")
    _add_project(services, tmp_path, "BETA", prefix="beta/")
    window = build_product_window(services)
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    qtbot.waitUntil(
        lambda: not window.config_workspace.module_filter_task_controller.busy,
        timeout=3000,
    )
    assert window.load_project("ALPHA")
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    window.navigation.setCurrentRow(window.modules_page_index)
    qtbot.waitUntil(
        lambda: not window.config_workspace.module_filter_task_controller.busy,
        timeout=3000,
    )
    real_save = services.configuration_service.save_module_filter
    save_started = Event()
    save_release = Event()

    def delayed_save(module_name, expression, **kwargs):
        save_started.set()
        assert save_release.wait(2)
        return real_save(module_name, expression, **kwargs)

    monkeypatch.setattr(
        services.configuration_service,
        "save_module_filter",
        delayed_save,
    )
    window.config_workspace._submit_module_filter_save(
        "AnatQC",
        _site_filter("A", operator="=="),
    )
    qtbot.waitUntil(save_started.is_set, timeout=3000)

    switch_accepted = window.load_project("BETA")
    launch_accepted = window.start_qc_module("AnatQC")
    save_release.set()
    qtbot.waitUntil(
        lambda: not window.config_workspace.module_filter_task_controller.busy,
        timeout=3000,
    )
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    qtbot.waitUntil(lambda: not window.qc_filter_task_controller.busy, timeout=3000)

    assert (switch_accepted, launch_accepted) == (False, False)
    assert window.current_context.project_name == "ALPHA"
    assert services.configuration_service.current_project.name == "ALPHA"
    assert services.configuration_service.modules()[0].qc_filter == (
        filter_expression_to_json_object(_site_filter("A", operator="=="))
    )


def test_main_close_is_blocked_while_module_filter_save_is_running(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, services = _window(qtbot, tmp_path)
    window.navigation.setCurrentRow(window.modules_page_index)
    qtbot.waitUntil(
        lambda: not window.config_workspace.module_filter_task_controller.busy,
        timeout=3000,
    )
    real_save = services.configuration_service.save_module_filter
    save_started = Event()
    save_release = Event()
    save_finished = Event()

    def delayed_save(module_name, expression, **kwargs):
        save_started.set()
        assert save_release.wait(2)
        try:
            return real_save(module_name, expression, **kwargs)
        finally:
            save_finished.set()

    monkeypatch.setattr(
        services.configuration_service,
        "save_module_filter",
        delayed_save,
    )
    qtbot.mouseClick(
        window.config_workspace.set_module_filter_button,
        Qt.LeftButton,
    )
    dialog = window.config_workspace._module_filter_dialog
    assert dialog is not None
    expression = _site_filter("A", operator="==")
    dialog.editor.set_expression(expression)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    qtbot.waitUntil(save_started.is_set, timeout=3000)
    assert window.config_workspace.module_filter_write_busy

    first_close = window.close()
    visible_after_first_close = window.isVisible()
    close_feedback = window.shell_error_label.text()
    module_close_feedback = (
        window.config_workspace.module_filter_error_label.text()
    )
    module_close_feedback_is_visible = (
        window.config_workspace.module_filter_error_label.isVisibleTo(window)
    )
    save_release.set()
    qtbot.waitUntil(save_finished.is_set, timeout=3000)
    qtbot.waitUntil(
        lambda: not window.config_workspace.module_filter_task_controller.busy,
        timeout=3000,
    )

    assert first_close is False
    assert visible_after_first_close
    assert close_feedback == "质控名单筛选事务正在完成，请稍候"
    assert module_close_feedback == "质控名单筛选事务正在完成，请稍候"
    assert module_close_feedback_is_visible
    assert services.configuration_service.modules()[0].qc_filter == (
        filter_expression_to_json_object(expression)
    )
    assert window.config_workspace.module_filter_summary.text() == "已筛选：1 条"
    assert window.close() is True


def _idle_import_page(qtbot, page) -> None:
    # Reading, searching, writing and tidying are followed by a debounced
    # match recalculation; wait for that too, so nothing is left in flight.
    qtbot.waitUntil(
        lambda: not page.task_controller.busy
        and not page.tag_controller.busy
        and not page._match_stale,
        timeout=3000,
    )


def _hold_on_worker(monkeypatch, target, name, *, seconds, static=False):
    """Hold the calls of ``target.name`` that run off the GUI thread until
    ``release`` is set (or ``seconds`` pass); calls on the GUI thread go
    straight through. Returns (started, release, finished, errors): the last
    is set once a held call returned, the one before lists what it raised."""
    real = getattr(target, name)
    gui_thread = get_ident()
    started, release, finished = Event(), Event(), Event()
    errors: list[BaseException] = []

    def held(*args, **kwargs):
        if get_ident() == gui_thread:
            return real(*args, **kwargs)
        started.set()
        release.wait(seconds)
        try:
            return real(*args, **kwargs)
        except Exception as exc:
            errors.append(exc)
            raise
        finally:
            finished.set()

    monkeypatch.setattr(target, name, staticmethod(held) if static else held)
    return started, release, finished, errors


@pytest.mark.parametrize("outcome", ["written", "failed"])
def test_main_close_is_blocked_while_the_import_page_writes_the_list(
    qtbot,
    tmp_path,
    monkeypatch,
    outcome,
) -> None:
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.Yes
    )
    window, services = _window(qtbot, tmp_path)
    page = window.config_workspace.subjects_tab
    assert page.configuration is services.configuration_service
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB004"], "site": ["D"]}))
    _idle_import_page(qtbot, page)
    real_import = services.configuration_service.import_subjects
    write_started, write_release, write_finished = Event(), Event(), Event()

    def delayed_import(*args, **kwargs):
        write_started.set()
        try:
            assert write_release.wait(10)
            if outcome == "failed":
                raise OSError("synthetic list write failure")
            return real_import(*args, **kwargs)
        finally:
            write_finished.set()

    monkeypatch.setattr(
        services.configuration_service, "import_subjects", delayed_import
    )
    try:
        assert page.apply_draft() is True
        qtbot.waitUntil(write_started.is_set, timeout=3000)
        assert page.task_controller.busy

        first_close = window.close()
        visible_after_first_close = window.isVisible()
        close_feedback = window.shell_error_label.text()
        page_feedback = page.error_text
    finally:
        write_release.set()
    qtbot.waitUntil(write_finished.is_set, timeout=3000)
    _idle_import_page(qtbot, page)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert first_close is False
    assert visible_after_first_close
    assert close_feedback == "名单写入正在完成，请稍候"
    assert page_feedback == "名单写入正在完成，请稍候"
    # The write was neither cancelled nor repeated: its own result is on show.
    subjects = services.configuration_service.subjects()
    if outcome == "written":
        assert page.status_label.text() == "已写入质控总名单，共 4 条"
        assert page.error_text == ""
        assert subjects["easyqcid"].tolist() == [
            "SUB001",
            "SUB002",
            "SUB003",
            "SUB004",
        ]
        assert subjects["site"].tolist() == ["A", "B", "C", "D"]
    else:
        assert page.status_label.text() == "名单导入任务失败"
        assert page.error_text == "synthetic list write failure"
        assert subjects["easyqcid"].tolist() == ["SUB001", "SUB002", "SUB003"]
    # The refused close left "please wait" in the main window. The write being
    # over, the main window says nothing: the outcome is on show on the page.
    assert window.shell_error_label.text() == ""
    # Nothing in flight any more: closing goes through as before the fix.
    assert window.close() is True


@pytest.mark.parametrize(
    "operation",
    [
        "read",
        "code",
        "search",
        "rename",
        "match",
        "insert_row",
        "delete_rows",
        "delete_columns",
        "derive",
        "python",
        "tag",
    ],
)
def test_main_close_goes_through_while_the_import_page_only_changes_the_draft(
    qtbot,
    tmp_path,
    monkeypatch,
    operation,
) -> None:
    """Every list-import task that only changes the draft (T16 moved the
    tidying onto the worker): closing the main window meanwhile asks nothing,
    closes, and what the task delivers once the window is closed reaches
    the page without an exception."""
    import gui_qt.qc_list_import_page as import_page

    prompts = []

    def answer(_parent, _title, text, *_args, **_kwargs):
        prompts.append(text)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", answer)
    window, services = _window(qtbot, tmp_path)
    page = window.config_workspace.subjects_tab
    table_path = services.configuration_service.current_project.table_dir / (
        "easyqc_all.csv"
    )
    page._install_draft(
        pd.DataFrame({"easyqcid": ["N1", "N2", "N3"], "site": ["A", "B", "A"]})
    )
    _idle_import_page(qtbot, page)
    table_before = table_path.read_bytes()
    before = page.draft
    if operation == "match":
        hold = _hold_on_worker(
            monkeypatch, import_page, "match_import", seconds=8
        )
    else:
        hold = _hold_on_worker(
            monkeypatch,
            import_page.QtQcListImportPage,
            "_prepare_import_preview",
            seconds=8,
            static=True,
        )
    started, release, finished, errors = hold

    def started_rename() -> bool:
        dialog = page.open_rename_column_dialog()
        assert dialog is not None
        dialog.name_edit.setText("session")
        qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
        return page._pending is not None and page._pending[1] == "rename"

    def started_python() -> bool:
        from core.python_table_session import PythonTableChanges

        payload = (
            page._draft_revision,
            before.assign(flag=1).drop(columns=["site"]),
            "df['flag'] = 1",
            PythonTableChanges(
                added=("flag",), dropped=("site",), rows_before=3, rows_after=3
            ),
        )
        page._python_draft_applied(payload)
        return page._pending is not None and page._pending[1] == "python"

    def read_code() -> bool:
        qtbot.mouseClick(page.code_mode_button, Qt.LeftButton)
        page.code_editor.set_code(
            "df = pd.DataFrame({'easyqcid': ['N4', 'N5']})"
        )
        return page.read_preview()

    def read_text() -> bool:
        qtbot.mouseClick(page.text_mode_button, Qt.LeftButton)
        page.direct_text_edit.setPlainText("N4, N5")
        page.single_column_name.setText("easyqcid")
        return page.read_preview()

    def started_derive() -> bool:
        page._derived_draft_result = (
            page._draft_revision,
            "copy",
            before.assign(copy="x"),
            '"x"',
        )
        page._derived_column_committed("copy")
        return page._pending is not None and page._pending[1] == "derive"

    def searched_preview() -> bool:
        page.preview_search.setText("N1")
        return page.run_preview_search()

    def recalculate_match() -> bool:
        page.case_checkbox.setChecked(False)  # the settings changed: a new match
        return True

    start = {
        "read": read_text,
        "code": read_code,
        "search": searched_preview,
        "rename": started_rename,
        "match": recalculate_match,
        "insert_row": lambda: page.insert_blank_draft_row(after_position=None),
        "delete_rows": lambda: page.delete_draft_rows_by_filter(_site_filter("A")),
        "delete_columns": lambda: page.delete_draft_columns(("site",)),
        "derive": started_derive,
        "python": started_python,
        "tag": lambda: page.show_match_rows("new"),
    }[operation]
    busy = (
        (lambda: page.tag_controller.busy)
        if operation == "tag"
        else (lambda: page.task_controller.busy)
    )
    try:
        assert start() is True
        qtbot.waitUntil(started.is_set, timeout=10000)
        assert busy()

        with qtbot.captureExceptions() as exceptions:
            closed = window.close()
            close_feedback = window.shell_error_label.text()
            page_feedback = page.error_text
            assert closed is True
            release.set()
            # The task ends while the window is closed; its result is
            # delivered to the page as after any other change of the draft.
            qtbot.waitUntil(finished.is_set, timeout=3000)
            _idle_import_page(qtbot, page)
    finally:
        release.set()

    assert exceptions == []
    assert errors == []
    assert prompts == []
    assert close_feedback == ""
    assert page_feedback == ""
    assert isValid(page)  # closing the window did not destroy the page
    assert table_path.read_bytes() == table_before
    assert page.error_text == ""


def test_main_window_is_destroyed_while_the_import_page_changes_the_draft(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """The application deletes the window once it is closed. A draft change
    still on the worker must not reach a destroyed page, nor raise, when
    the window tree (the page and its task controllers) goes away."""
    import gui_qt.qc_list_import_page as import_page

    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    # Not registered with qtbot: the test destroys the window itself, as
    # run_qt_application does once the event loop has returned.
    window = build_product_window(services)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    page = window.config_workspace.subjects_tab
    page._install_draft(pd.DataFrame({"easyqcid": ["N1", "N2"], "site": ["A", "B"]}))
    _idle_import_page(qtbot, page)
    started, release, finished, errors = _hold_on_worker(
        monkeypatch,
        import_page.QtQcListImportPage,
        "_prepare_import_preview",
        seconds=0.5,
        static=True,
    )
    destroyed = False
    try:
        assert page.insert_blank_draft_row(after_position=None) is True
        qtbot.waitUntil(started.is_set, timeout=3000)
        assert page.task_controller.busy
        with qtbot.captureExceptions() as exceptions:
            assert window.close() is True
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            destroyed = True
            release.set()
            qtbot.wait(50)
    finally:
        release.set()
        if not destroyed:
            window.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert exceptions == []
    assert errors == []
    assert finished.is_set()
    assert not isValid(window)


def test_product_restart_restores_last_opened_project_and_its_table(qtbot, tmp_path) -> None:
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    _add_project(services, tmp_path, "ALPHA", prefix="alpha/")
    _add_project(services, tmp_path, "BETA", prefix="beta/")
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    assert window.current_context.project_name == "BETA"

    assert window.load_project("ALPHA")
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert window.current_context.project_name == "ALPHA"
    assert json.loads(registry.read_text(encoding="utf-8"))["last_project"] == "ALPHA"
    window.close()

    restarted_services = build_app_services(registry)
    restarted = build_product_window(restarted_services)
    qtbot.addWidget(restarted)
    restarted.show()
    qtbot.waitUntil(lambda: not restarted.context_task_controller.busy, timeout=3000)

    assert restarted.current_context.project_name == "ALPHA"
    assert restarted.current_context.subjects["image"].tolist() == [
        "/alpha/one.nii",
        "/alpha/two.nii",
        "/alpha/three.nii",
    ]
    assert restarted.table_workspace.result.matched_total == 3


def test_failed_qc_replacement_keeps_old_workflow_then_success_closes_it(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, services = _window(qtbot, tmp_path, second_module=True)
    _start_module_qc(window, qtbot)
    previous = window.qc_workspace.workflow
    close_calls = []
    monkeypatch.setattr(
        previous._code_executor,
        "close_current_processes",
        lambda *args, **kwargs: close_calls.append(True),
    )
    real_factory = services.project_context_service.create_qc_workflow

    def fail_func(*args, **kwargs):
        if kwargs.get("module_name") == "FuncQC":
            raise ProjectContextError("replacement failed")
        return real_factory(*args, **kwargs)

    monkeypatch.setattr(services.project_context_service, "create_qc_workflow", fail_func)
    window.navigation.setCurrentRow(window.modules_page_index)
    qtbot.mouseClick(
        window.config_workspace.module_start_buttons["FuncQC"],
        Qt.LeftButton,
    )
    qtbot.waitUntil(
        lambda: not window.qc_filter_task_controller.busy,
        timeout=3000,
    )

    assert window.qc_workspace.workflow is previous
    assert close_calls == []
    assert "replacement failed" in window.shell_error_label.text()

    monkeypatch.setattr(services.project_context_service, "create_qc_workflow", real_factory)
    _start_module_qc(window, qtbot, "FuncQC")
    assert window.qc_workspace.workflow is not previous
    # Multi-instance: the previous window keeps running; no teardown.
    assert close_calls == []


def test_saved_filter_launch_uses_the_filtered_queue(qtbot, tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    expression = _site_filter("A")
    assert services.configuration_service.save_module_filter(
        "AnatQC",
        expression,
        notify=False,
    ) == ("SUB002", "SUB003")
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    window.navigation.setCurrentRow(window.modules_page_index)

    qtbot.mouseClick(
        window.config_workspace.module_start_buttons["AnatQC"],
        Qt.LeftButton,
    )
    qtbot.waitUntil(lambda: window.qc_controller is not None, timeout=3000)
    qtbot.waitUntil(
        lambda: not window.qc_filter_task_controller.busy,
        timeout=3000,
    )

    assert window.qc_workspace.workflow.subject_ids == ("SUB002", "SUB003")
    assert window.qc_workspace.workflow.current_easyqcid == "SUB002"
    # The list filter is set on the QC module page; the QC window has none.
    assert not hasattr(window.qc_workspace, "filter_button")


def test_unfiltered_module_launch_builds_workflow_off_thread_and_controller_on_gui(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    gui_thread = get_ident()
    workflow_threads = []
    controller_threads = []
    real_create = window.context_service.create_qc_workflow
    real_build = window._build_qc_controller

    def tracked_create(*args, **kwargs):
        workflow_threads.append(get_ident())
        return real_create(*args, **kwargs)

    def tracked_build(workflow):
        controller_threads.append(get_ident())
        return real_build(workflow)

    monkeypatch.setattr(
        window.context_service,
        "create_qc_workflow",
        tracked_create,
    )
    monkeypatch.setattr(window, "_build_qc_controller", tracked_build)

    _start_module_qc(window, qtbot)
    qtbot.waitUntil(
        lambda: not window.qc_filter_task_controller.busy,
        timeout=3000,
    )

    assert workflow_threads
    assert all(thread != gui_thread for thread in workflow_threads)
    assert controller_threads == [gui_thread]


def test_dirty_qc_keeps_shell_alive_and_close_still_requires_confirmation(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    _start_module_qc(window, qtbot)
    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)

    # Multi-instance: a dirty draft in one QC window no longer freezes the
    # shell controls (other windows can still be used beside it).
    assert window.qc_workspace.workflow.dirty
    assert window.project_combo.isEnabled()
    assert window.module_combo.isEnabled()
    assert window.config_workspace.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.No)
    assert not window.close()
    assert window.isVisible()

    qtbot.mouseClick(window.qc_workspace.save_button, Qt.LeftButton)
    assert not window.qc_workspace.workflow.dirty
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    assert window.project_combo.isEnabled()
    assert window.config_workspace.isEnabled()


def test_main_close_accepts_dirty_draft_once_and_closes_controller_resources(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, services = _window(qtbot, tmp_path)
    controller = _start_module_qc(window, qtbot)
    close_calls = []
    monkeypatch.setattr(
        window.active_workflow._code_executor,
        "close_current_processes",
        lambda: close_calls.append(True),
    )
    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args, **kwargs: questions.append((args, kwargs)) or QMessageBox.Yes,
    )

    assert window.close()

    assert len(questions) == 1
    assert close_calls == [True]
    assert not isValid(controller) or not controller.isVisible()


def test_rating_save_refreshes_table_and_preserves_view_state_and_qc_session(
    qtbot,
    tmp_path,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    _start_module_qc(window, qtbot)
    table = window.table_workspace
    results = window.results_workspace
    assert table.apply_sort_rules((SortRule("site", ascending=False),))
    assert results.apply_sort_rules((SortRule("site", ascending=True),))
    assert table.find_identity_exact("SUB001")
    qc = window.qc_workspace
    qtbot.mouseClick(qc.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(qc.save_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert window.qc_workspace is qc
    assert window.table_workspace.applied_state.sort_rules == (
        SortRule("site", ascending=False),
    )
    assert window.results_workspace.applied_state.sort_rules == (
        SortRule("site", ascending=True),
    )
    result_frame = window.table_workspace.service.get_window(
        window.table_workspace.result,
        0,
        max(1, window.table_workspace.result.matched_total),
    ).dataframe
    assert "AnatQC.rater1.score1" in result_frame.columns
    row = result_frame.set_index("easyqcid").loc["SUB001"]
    assert row["AnatQC.rater1.score1"] == "Good"
    assert window.table_workspace.find_identity_exact("SUB001")
    results_frame = window.results_workspace.service.get_window(
        window.results_workspace.result,
        0,
        max(1, window.results_workspace.result.matched_total),
    ).dataframe
    assert results_frame.set_index("easyqcid").loc["SUB001", "AnatQC.rater1.score1"] == "Good"


def test_rating_save_refresh_keeps_unsaved_module_edits_on_the_module_page(
    qtbot,
    tmp_path,
) -> None:
    """H-3: the context refresh after a rating save must not reload the form."""

    window, services = _window(qtbot, tmp_path)
    _start_module_qc(window, qtbot)
    workspace = window.config_workspace
    workspace._refresh_modules("AnatQC")
    workspace.module_label.setText("Edited but not saved")
    workspace.module_rater.setText("someone-else")
    assert workspace._module_form_signature() != workspace._module_form_baseline

    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(window.qc_workspace.save_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: window.shell_status_label.text() == "质控结果已刷新",
        timeout=3000,
    )
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    # The refresh really ran: the master list shows the saved rating.
    result_frame = window.table_workspace.service.get_window(
        window.table_workspace.result,
        0,
        max(1, window.table_workspace.result.matched_total),
    ).dataframe
    assert result_frame.set_index("easyqcid").loc["SUB001", "AnatQC.rater1.score1"] == "Good"
    assert workspace.module_label.text() == "Edited but not saved"
    assert workspace.module_rater.text() == "someone-else"
    assert workspace._selected_module_name == "AnatQC"
    assert workspace.has_unsaved_module_edits()
    stored = next(m for m in services.configuration_service.modules() if m.name == "AnatQC")
    assert stored.label == "AnatQC label" and stored.rater == "rater1"

    # Leave no unsaved edits behind: closing the window would ask about them.
    qtbot.mouseClick(workspace.discard_module_button, Qt.LeftButton)
    assert not workspace.has_unsaved_module_edits()


def test_project_switch_is_refused_while_the_module_page_has_unsaved_edits(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """N-4a: while the module form has unsaved edits, another project must not
    replace it. The switch goes through once the edits are dropped; the new
    project's module then fills the form, as before."""

    # Installed before anything can ask: a failed assertion must not leave a
    # real dialog behind when pytest-qt closes the window.
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.No,
    )
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "ALPHA", module_label="Alpha label")
    _add_project(services, tmp_path, "BETA", prefix="beta/", module_label="Beta label")
    window = build_product_window(services)
    qtbot.addWidget(window)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    assert window.load_project("ALPHA")
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    workspace = window.config_workspace
    workspace._refresh_modules("AnatQC")
    workspace.module_label.setText("Edited but not saved")
    assert workspace._module_form_signature() != workspace._module_form_baseline

    assert window.load_project("BETA") is False

    assert window.shell_error_label.text() == "请先保存或放弃当前模块修改，再切换项目"
    assert window.current_context.project_name == "ALPHA"
    assert services.configuration_service.current_project.name == "ALPHA"
    assert workspace.project_combo.currentText() == "ALPHA"
    assert workspace.module_label.text() == "Edited but not saved"
    assert workspace.has_unsaved_module_edits()

    # Input in a new-module form is refused the same way.
    workspace._prepare_new_module()
    workspace.module_name.setText("DraftQC")
    assert workspace.has_unsaved_module_edits()
    assert window.load_project("BETA") is False
    assert window.shell_error_label.text() == "请先保存或放弃当前模块修改，再切换项目"
    assert window.current_context.project_name == "ALPHA"
    assert workspace.module_name.text() == "DraftQC"
    assert workspace.has_unsaved_module_edits()

    # Edits dropped: the same switch succeeds and the new project replaces the form.
    qtbot.mouseClick(workspace.discard_module_button, Qt.LeftButton)
    assert not workspace.has_unsaved_module_edits()
    assert window.load_project("BETA")
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert window.current_context.project_name == "BETA"
    assert workspace.project_combo.currentText() == "BETA"
    assert workspace._selected_module_name == "AnatQC"
    assert workspace.module_label.text() == "Beta label"
    assert not workspace.has_unsaved_module_edits()


def test_main_close_asks_before_unsaved_module_edits_are_dropped(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    workspace = window.config_workspace
    workspace._refresh_modules("AnatQC")
    workspace.module_label.setText("Edited but not saved")

    assert not window.close()

    assert window.isVisible()
    assert unsaved_question.asked == ["AnatQC 的修改还没有保存。要保存吗？"]
    assert workspace.module_label.text() == "Edited but not saved"
    assert workspace.has_unsaved_module_edits()

    unsaved_question.answer = "discard"
    assert window.close()


def test_main_close_can_save_the_module_edits(qtbot, tmp_path, unsaved_question) -> None:
    window, services = _window(qtbot, tmp_path)
    workspace = window.config_workspace
    workspace._refresh_modules("AnatQC")
    stored = lambda: services.configuration_service.modules()[0].label  # noqa: E731
    before = stored()
    window.navigation.setCurrentRow(window.project_page_index)
    unsaved_question.answer = "save"

    # It cannot be saved: the window stays, on the page that says why.
    workspace.module_label.setText("Edited")
    workspace.module_name.setText("")
    assert not window.close()
    assert window.navigation.currentRow() == window.modules_page_index
    assert workspace.error_label.text()
    assert stored() == before

    workspace.module_name.setText("AnatQC")
    assert window.close()
    assert stored() == "Edited"


def test_start_qc_after_saving_from_the_question_runs_the_saved_module(
    qtbot,
    tmp_path,
    unsaved_question,
    viewer_launches,
) -> None:
    """The save refreshes the project; QC starts once that is read in."""

    window, _services = _window(qtbot, tmp_path)
    workspace = window.config_workspace
    workspace._refresh_modules("AnatQC")
    workspace.module_label.setText("Edited")
    unsaved_question.answer = "save"

    workspace.module_start_buttons["AnatQC"].click()

    qtbot.waitUntil(lambda: bool(viewer_launches), timeout=5000)
    assert len(unsaved_question.asked) == 1
    assert len(window.qc_controllers) == 1
    assert [module.label for module in window.current_context.modules] == ["Edited"]
    assert window._queued_qc_start is None


def test_main_close_asks_before_new_module_input_is_dropped(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    """N-4a: input in the "new module" form is unsaved work like any other."""

    window, _services = _window(qtbot, tmp_path)
    workspace = window.config_workspace
    workspace._prepare_new_module()
    workspace.module_name.setText("DraftQC")

    assert not window.close()

    assert window.isVisible()
    assert unsaved_question.asked == ["DraftQC 的修改还没有保存。要保存吗？"]
    assert workspace.module_name.text() == "DraftQC"
    assert workspace.has_unsaved_module_edits()

    unsaved_question.answer = "discard"
    assert window.close()


def test_rating_save_refresh_keeps_new_module_input_on_the_module_page(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """N-4a: input in the "new module" form outlives the context refresh that
    follows a rating save, and still counts as unsaved."""

    # Installed before anything can ask: a failed assertion must not leave a
    # real dialog behind when pytest-qt closes the window.
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.No,
    )
    window, services = _window(qtbot, tmp_path)
    _start_module_qc(window, qtbot)
    workspace = window.config_workspace
    workspace._prepare_new_module()
    workspace.module_name.setText("DraftQC")
    workspace.module_label.setText("Draft label")
    assert workspace.has_unsaved_module_edits()

    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(window.qc_workspace.save_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: window.shell_status_label.text() == "质控结果已刷新",
        timeout=3000,
    )
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    # The refresh really ran: the master list shows the saved rating.
    result_frame = window.table_workspace.service.get_window(
        window.table_workspace.result,
        0,
        max(1, window.table_workspace.result.matched_total),
    ).dataframe
    assert result_frame.set_index("easyqcid").loc["SUB001", "AnatQC.rater1.score1"] == "Good"
    assert workspace.module_name.text() == "DraftQC"
    assert workspace.module_label.text() == "Draft label"
    assert workspace.has_unsaved_module_edits()
    assert workspace._selected_module_name is None
    assert workspace.module_list.currentRow() == -1
    assert [module.name for module in services.configuration_service.modules()] == ["AnatQC"]

    # Leave nothing unsaved behind: closing the window would ask about it.
    qtbot.mouseClick(workspace.discard_module_button, Qt.LeftButton)
    assert not workspace.has_unsaved_module_edits()


def _open_settings_with_a_template(window, services, qtbot):
    services.template_service.add_module(
        QCModule(name="AnatQC", label="解剖模板"),
        display_order=10,
    )
    qtbot.mouseClick(window.settings_button, Qt.LeftButton)
    page = window.cross_project_settings_page
    assert window.workspace_stack.currentWidget() is page
    page.tabs.setCurrentWidget(page.modules_tab)
    assert page.module_editor.module_name.text() == "AnatQC"
    return page


def test_opening_settings_again_asks_before_unsaved_template_edits_are_dropped(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    window, services = _window(qtbot, tmp_path)
    page = _open_settings_with_a_template(window, services, qtbot)
    editor = page.module_editor
    editor.module_label.setText("Edited but not saved")

    # "设置" once more while the page is open: "继续编辑" keeps the edits.
    qtbot.mouseClick(window.settings_button, Qt.LeftButton)
    assert unsaved_question.asked == ["AnatQC — 解剖模板 的修改还没有保存。要保存吗？"]
    assert window.workspace_stack.currentWidget() is page
    assert editor.module_label.text() == "Edited but not saved"
    assert page.has_unsaved_module_template_edits()

    # "不保存": the page refreshes and shows the stored template.
    unsaved_question.answer = "discard"
    qtbot.mouseClick(window.settings_button, Qt.LeftButton)
    assert window.workspace_stack.currentWidget() is page
    assert editor.module_label.text() == "解剖模板"
    assert not page.has_unsaved_module_template_edits()


def test_leaving_settings_asks_before_unsaved_template_edits_are_dropped(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    window, services = _window(qtbot, tmp_path)
    page = _open_settings_with_a_template(window, services, qtbot)
    editor = page.module_editor
    editor.module_label.setText("Edited but not saved")

    window.navigation.setCurrentRow(window.project_page_index)
    assert unsaved_question.asked == ["AnatQC — 解剖模板 的修改还没有保存。要保存吗？"]
    qtbot.waitUntil(lambda: window.navigation.currentRow() == -1)
    assert window.workspace_stack.currentWidget() is page
    assert editor.module_label.text() == "Edited but not saved"
    assert page.has_unsaved_module_template_edits()

    # A real click on a navigation row is refused the same way.
    row = window.navigation.visualItemRect(
        window.navigation.item(window.project_page_index)
    )
    qtbot.mouseClick(window.navigation.viewport(), Qt.LeftButton, pos=row.center())
    assert len(unsaved_question.asked) == 2
    qtbot.waitUntil(lambda: window.navigation.currentRow() == -1)
    assert window.navigation.selectedItems() == []
    assert window.workspace_stack.currentWidget() is page
    assert editor.module_label.text() == "Edited but not saved"

    # "不保存": the other page opens and the editor shows the stored template again.
    unsaved_question.answer = "discard"
    window.navigation.setCurrentRow(window.project_page_index)
    assert window.workspace_stack.currentWidget() is window.project_page
    assert not page.has_unsaved_module_template_edits()
    # "设置" from another page: nothing unsaved, nothing to ask.
    asked = len(unsaved_question.asked)
    qtbot.mouseClick(window.settings_button, Qt.LeftButton)
    assert window.workspace_stack.currentWidget() is page
    assert editor.module_label.text() == "解剖模板"
    assert len(unsaved_question.asked) == asked


def test_main_close_asks_before_unsaved_template_edits_are_dropped(
    qtbot,
    tmp_path,
    unsaved_question,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    qtbot.mouseClick(window.settings_button, Qt.LeftButton)
    editor = window.cross_project_settings_page.module_editor
    editor.module_name.setText("DraftQC")

    assert not window.close()

    assert window.isVisible()
    assert unsaved_question.asked == ["DraftQC 的修改还没有保存。要保存吗？"]
    assert editor.module_name.text() == "DraftQC"

    unsaved_question.answer = "discard"
    assert window.close()


def test_initial_project_materialization_runs_without_blocking_qt(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    started = Event()
    release = Event()
    real_prepare = services.project_context_service.prepare_initial

    def delayed_prepare():
        started.set()
        release.wait(2)
        return real_prepare()

    monkeypatch.setattr(
        services.project_context_service,
        "prepare_initial",
        delayed_prepare,
    )
    event_loop_progress = []
    window = build_product_window(services)
    qtbot.addWidget(window)
    QTimer.singleShot(0, lambda: event_loop_progress.append(True))
    qtbot.waitUntil(started.is_set, timeout=2000)
    qtbot.waitUntil(lambda: bool(event_loop_progress), timeout=2000)

    assert window.context_task_controller.busy
    assert "正在加载" in window.shell_status_label.text()
    release.set()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    assert window.current_context.project_name == "SAMPLE"


def test_pre_qc_row_and_column_deletion_persists_without_touching_rating_files(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, services = _window(qtbot, tmp_path)
    configuration = services.configuration_service
    rating_path = (
        configuration.current_project.path
        / "RatingFiles"
        / "AnatQC"
        / "rater1"
        / "AnatQC-rater1-SUB001.json"
    )
    rating_path.parent.mkdir(parents=True, exist_ok=True)
    rating_path.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "name": "AnatQC",
                "rater": "rater1",
                "easyqcid": "SUB001",
                "scores": {},
                "tags": {},
                "notes": None,
                "time": None,
                "code_exe": {},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    rating_before = rating_path.read_bytes()
    workspace = window.table_workspace
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: QMessageBox.Yes,
    )

    rows_dialog = workspace.open_delete_rows_dialog()
    assert rows_dialog is not None
    rows_dialog.editor.set_expression(_site_filter("A", operator="=="))
    qtbot.mouseClick(rows_dialog.delete_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: window.current_context.subjects["easyqcid"].tolist()
        == ["SUB002", "SUB003"],
        timeout=5000,
    )
    assert configuration.subjects()["easyqcid"].tolist() == ["SUB002", "SUB003"]
    assert rating_path.read_bytes() == rating_before

    columns_dialog = workspace.open_delete_columns_dialog()
    assert columns_dialog is not None
    columns_dialog.item_for_column("site").setCheckState(Qt.Checked)
    qtbot.mouseClick(columns_dialog.delete_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: window.current_context.subjects.columns.tolist()
        == ["easyqcid", "image"],
        timeout=5000,
    )
    assert configuration.subjects().columns.tolist() == ["easyqcid", "image"]
    assert rating_path.read_bytes() == rating_before
    assert window.results_workspace.delete_rows_action is None
    assert window.results_workspace.delete_columns_action is None


def _window_with_module(qtbot, tmp_path, **module_changes):
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    payload = _module_payload()
    payload.update(module_changes)
    services.configuration_service.save_module(payload, original_name="AnatQC")
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    return window


def test_start_qc_opens_the_first_items_viewer(qtbot, tmp_path, viewer_launches):
    """"Start QC" shows the first item, not only after Next."""

    window, _services = _window(qtbot, tmp_path)

    controller = _start_module_qc(window, qtbot)

    assert controller.workflow.current_easyqcid == "SUB001"
    assert viewer_launches == [({0: "freeview /one.nii"}, True)]
    assert controller.workspace.error_label.isHidden()


def test_start_qc_resumes_at_the_items_it_was_last_on(
    qtbot,
    tmp_path,
    viewer_launches,
):
    """The first start begins at the first item; later starts resume where
    this module's QC was last, and open that item's viewer."""

    window, services = _window(qtbot, tmp_path)
    controller = _start_module_qc(window, qtbot)
    assert controller.workflow.current_easyqcid == "SUB001"
    controller.workspace.next_button.click()
    controller.workspace.next_button.click()
    assert controller.workflow.current_easyqcid == "SUB003"
    controller.close()
    qtbot.waitUntil(lambda: controller not in window.qc_controllers, timeout=3000)
    viewer_launches.clear()

    resumed = _start_module_qc(window, qtbot)

    assert resumed.workflow.current_easyqcid == "SUB003"
    assert viewer_launches == [({0: "freeview /three.nii"}, True)]

    # A remembered item that left the queue falls back to the first item.
    resumed.close()
    qtbot.waitUntil(lambda: resumed not in window.qc_controllers, timeout=3000)
    services.configuration_service.replace_subjects(
        pd.DataFrame(
            {
                "easyqcid": ["SUB001", "SUB002"],
                "site": ["A", "B"],
                "image": ["/one.nii", "/two.nii"],
            }
        )
    )
    window.refresh_context()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    assert _start_module_qc(window, qtbot).workflow.current_easyqcid == "SUB001"


def test_resume_position_is_kept_per_module(qtbot, tmp_path):
    window, _services = _window(qtbot, tmp_path, second_module=True)
    anat = _start_module_qc(window, qtbot)
    anat.workspace.next_button.click()
    assert anat.workflow.current_easyqcid == "SUB002"
    anat.close()
    qtbot.waitUntil(lambda: anat not in window.qc_controllers, timeout=3000)

    # FuncQC was never started: its first start begins at the first item.
    func = _start_module_qc(window, qtbot, "FuncQC")
    assert func.workflow.current_easyqcid == "SUB001"
    func.close()
    qtbot.waitUntil(lambda: func not in window.qc_controllers, timeout=3000)

    assert _start_module_qc(window, qtbot).workflow.current_easyqcid == "SUB002"


def test_auto_open_viewer_on_start_can_be_turned_off_in_settings(
    qtbot,
    tmp_path,
    viewer_launches,
) -> None:
    """The settings page holds the "open the current item on start" switch."""

    window, _services = _window(qtbot, tmp_path)
    page = window.cross_project_settings_page
    assert page.auto_open_viewer_box.isChecked()
    page.auto_open_viewer_box.setChecked(False)
    assert auto_open_viewer_on_start(window.settings) is False

    controller = _start_module_qc(window, qtbot)

    assert controller.workflow.current_easyqcid == "SUB001"
    assert viewer_launches == []
    # Double-clicking the current item opens it when needed.
    workspace = controller.workspace
    workspace.queue_table.doubleClicked.emit(workspace.queue_model.index(0, 1))
    assert viewer_launches == [({0: "freeview /one.nii"}, True)]


def test_start_qc_for_module_without_viewer_command_opens_form_only(
    qtbot,
    tmp_path,
    viewer_launches,
) -> None:
    window = _window_with_module(qtbot, tmp_path, code="")

    controller = _start_module_qc(window, qtbot)

    assert controller.workflow.current_easyqcid == "SUB001"
    assert viewer_launches == []
    assert controller.workspace.error_label.isHidden()


def test_missing_rater_can_be_entered_in_the_prompt_and_starts_qc(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """The rater is typed where QC start asks for it."""

    window = _window_with_module(qtbot, tmp_path, rater=None)

    def type_and_save(dialog):
        assert "AnatQC label" in dialog.message_label.text()
        dialog.rater_edit.setText("lcj")
        dialog.save_button.click()
        return dialog.result()

    monkeypatch.setattr(QtMissingRaterDialog, "exec", type_and_save)

    assert window.start_qc_module("AnatQC") is True
    qtbot.waitUntil(lambda: window.qc_controller is not None, timeout=5000)
    qtbot.waitUntil(lambda: not window.qc_filter_task_controller.busy, timeout=3000)

    saved = next(
        module
        for module in window.services.configuration_service.modules()
        if module.name == "AnatQC"
    )
    assert saved.rater == "lcj"
    # QC started after the saved rater reached the project context.
    assert {
        module.name: module.rater for module in window.current_context.modules
    }["AnatQC"] == "lcj"
    workflow = window.qc_controller.workflow
    assert not workflow.watch_mode
    assert workflow.current_module.rater == "lcj"
    assert window.qc_controller.workspace.read_only_banner.isHidden()


def test_missing_rater_prompt_read_only_and_cancel(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window = _window_with_module(qtbot, tmp_path, rater=None)
    asked: list[tuple[str, str]] = []

    def answer(choice):
        def ask(name, label):
            asked.append((name, label))
            return choice, ""

        monkeypatch.setattr(window, "_ask_missing_rater", ask)

    answer("cancel")
    assert window.start_qc_module("AnatQC") is False
    assert asked == [("AnatQC", "AnatQC label")]
    assert window.qc_controller is None
    assert window.config_workspace.module_launch_status_label.text() == "已取消启动质控"
    assert window.shell_error_label.text() == ""

    answer("read_only")
    assert window.start_qc_module("AnatQC") is True
    qtbot.waitUntil(lambda: window.qc_controller is not None, timeout=3000)
    qtbot.waitUntil(lambda: not window.qc_filter_task_controller.busy, timeout=3000)
    assert window.qc_controller.workflow.watch_mode
    assert window.qc_controller.workspace.read_only_banner.isVisible()


def test_missing_rater_prompt_is_skipped_when_rater_is_overridden(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window = _window_with_module(qtbot, tmp_path, rater=None)
    monkeypatch.setattr(
        window,
        "_ask_missing_rater",
        lambda _name, _label: pytest.fail("no prompt expected"),
    )

    assert window.start_qc_module("AnatQC", rater_override="rater9") is True
    qtbot.waitUntil(lambda: window.qc_controller is not None, timeout=3000)
    qtbot.waitUntil(lambda: not window.qc_filter_task_controller.busy, timeout=3000)
    assert not window.qc_controller.workflow.watch_mode


def test_missing_rater_save_rejects_a_filter_saved_after_the_module_was_read(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """The rater save commits against the state captured before it read the
    module: a filter save landing in between is refused, not written back."""

    window = _window_with_module(qtbot, tmp_path, rater=None)
    configuration = window.services.configuration_service
    settings_path = configuration.current_project.settings_path
    real_modules = configuration.modules
    racing = {"on": False}

    def modules_then_filter_save():
        modules = real_modules()
        if racing["on"]:
            racing["on"] = False  # lands once, inside the call under test
            configuration.save_module_filter("AnatQC", _site_filter("B"), notify=False)
        return modules

    monkeypatch.setattr(configuration, "modules", modules_then_filter_save)
    racing["on"] = True

    with pytest.raises(ConfigurationError, match="请再保存一次"):
        window._save_module_rater("AnatQC", "lcj")

    # The new filter is still stored and in memory; the rater was not saved.
    stored = json.loads(settings_path.read_text(encoding="utf-8"))
    anat = next(m for m in stored["qcmodule"].values() if m["name"] == "AnatQC")
    assert anat["qc_filter"] == filter_expression_to_json_object(_site_filter("B"))
    assert anat.get("rater") is None
    assert stored["qcmodule"] == configuration.project_service.settings["qcmodule"]

    # Saving again as told: nothing lands in between, and both changes are kept.
    window._save_module_rater("AnatQC", "lcj")

    saved = next(module for module in real_modules() if module.name == "AnatQC")
    assert saved.rater == "lcj"
    assert saved.qc_filter == filter_expression_to_json_object(_site_filter("B"))


def test_saved_rater_starts_qc_once_the_refresh_is_in_with_a_qc_draft_elsewhere(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """Another QC window's unsaved draft no longer holds the refresh back: the
    saved rater's QC start waits for that refresh and is applied once it is in.
    (Until the sixth round the draft dropped the refresh, so the start had to
    be applied at once; see test_list_change_refreshes_the_pages_around_a_qc_
    window_with_unsaved_edits for what a draft now gets.)"""

    window = _window_with_module(qtbot, tmp_path, rater=None)
    held = {"dirty": True}
    monkeypatch.setattr(window, "_any_qc_dirty", lambda: held["dirty"])

    def type_and_save(dialog):
        dialog.rater_edit.setText("lcj")
        dialog.save_button.click()
        return dialog.result()

    monkeypatch.setattr(QtMissingRaterDialog, "exec", type_and_save)

    assert window.start_qc_module("AnatQC") is True
    qtbot.waitUntil(lambda: window.qc_controller is not None, timeout=10000)
    qtbot.waitUntil(lambda: not window.qc_filter_task_controller.busy, timeout=10000)
    qtbot.waitUntil(
        lambda: not window.context_task_controller.busy
        and window._pending_context is None,
        timeout=10000,
    )
    assert window._queued_qc_start is None
    assert not window.qc_controller.workflow.watch_mode
    assert window.qc_controller.workflow.current_module.rater == "lcj"
    held["dirty"] = False  # let teardown close the window without a prompt


def test_row_command_failure_after_start_opens_the_debugger_on_that_entry(
    qtbot,
    tmp_path,
) -> None:
    """"Execute command only": an error after a successful start still surfaces,
    as the command debugger of that module with that entry selected."""

    from datetime import datetime

    from core.command_output import CommandOutputEvent, ViewerExecutionContext

    window, _services = _window(qtbot, tmp_path)
    watcher = window._ensure_row_command_watcher()
    assert window.shared_debug_dialogs == {}
    module = window.current_context.modules[0]
    identity = str(window.current_context.subjects["easyqcid"].iloc[1])
    context = ViewerExecutionContext(module.name, module.rater or "", identity, 0)

    watcher.failed.emit(
        CommandOutputEvent(9, datetime.now(), "e9", "exit", "", context, returncode=1)
    )

    dialog = window.shared_debug_dialogs[module.name]
    assert dialog.isVisible()
    assert dialog.current_entry_id() == identity
    assert dialog.result_tabs.currentWidget() is dialog.output_stack
    assert dialog.runner.executor is window.context_service.command_executor
    assert dialog.apply_button.text() == "保存到模块"


def test_row_command_running_count_opens_cleanup_for_the_shared_executor(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    window, _services = _window(qtbot, tmp_path)
    module = window.current_context.modules[0]
    identity = str(window.current_context.subjects["easyqcid"].iloc[0])
    dialog = window._open_shared_command_debug(module.name, identity)

    dialog.output_panel.runningCommandsRequested.emit()

    running = dialog.running_commands_dialog
    assert running.provider is window.context_service.command_executor
    assert running.isVisible() and not running.isModal()
    running.reject()
    assert dialog.running_commands_dialog is None


_CHINESE_TEXT = (
    "㐀-䶿一-鿿豈-﫿　-〿"
    "！-／：-＠［-｀｛-･"
)


def _chinese_texts(root) -> list[str]:
    import re

    pattern = re.compile(f"[{_CHINESE_TEXT}]")
    return sorted({text for text in _presentation_texts(root) if pattern.search(text)})


def test_qc_window_and_its_dialogs_show_no_chinese_in_english_mode(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """English mode beyond the main pages.

    The project, module, rater and items are named in English here, so any
    Chinese character or full-width punctuation mark on screen is EasyQC's.
    """

    from gui_qt.running_commands_dialog import QtRunningCommandsDialog

    get_or_create_language_controller().set_language("en")
    window, _services = _window(qtbot, tmp_path)
    window.language.set_language("en")
    controller = _start_module_qc(window, qtbot)
    debugger = controller.open_command_debug()

    found = {"QC window": _chinese_texts(controller), "command debugger": _chinese_texts(debugger)}
    running = QtRunningCommandsDialog(
        controller.workspace.workflow, language=window.language, parent=controller
    )
    qtbot.addWidget(running)
    found["running commands"] = _chinese_texts(running)
    rater = QtMissingRaterDialog(
        "Anatomical QC", save_rater=lambda _name: None, language=window.language
    )
    qtbot.addWidget(rater)
    found["missing rater"] = _chinese_texts(rater)

    window.language.set_language("zh_CN")
    assert {name: texts for name, texts in found.items() if texts} == {}


def test_save_to_module_from_the_qc_debugger_keeps_the_qc_window_and_takes_effect(
    qtbot,
    tmp_path,
    viewer_launches,
) -> None:
    """Saving commands from a QC window's debugger writes only the commands,
    keeps the QC window open and is used from its next viewer launch."""

    window, services = _window(qtbot, tmp_path)
    controller = _start_module_qc(window, qtbot)
    dialog = controller.open_command_debug()
    dialog.focus_group(1)
    dialog.code_edit.setPlainText("viewer --fixed {image}")
    choose_mode(dialog, "direct")

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    from gui_qt.module_command_editor import module_command_groups

    stored = next(m for m in services.configuration_service.modules() if m.name == "AnatQC")
    # One group is stored in the single-command form, as the module page does.
    assert module_command_groups(stored) == [("viewer --fixed {image}", "direct")]
    assert stored.rater == "rater1" and stored.scores  # nothing else changed
    assert window.qc_controller is controller and controller.isVisible()
    assert controller.command_debug_dialog is dialog and not dialog.is_dirty()
    controller.workspace.next_button.click()
    assert viewer_launches[-1][0] == {0: "viewer --fixed /two.nii"}
    assert module_command_groups(
        next(m for m in window.current_context.modules if m.name == "AnatQC")
    ) == [("viewer --fixed {image}", "direct")]


def test_save_to_module_is_refused_while_the_module_page_has_unsaved_edits(
    qtbot,
    tmp_path,
) -> None:
    window, services = _window(qtbot, tmp_path)
    before = next(m for m in services.configuration_service.modules() if m.name == "AnatQC")
    controller = _start_module_qc(window, qtbot)
    window.config_workspace._refresh_modules("AnatQC")
    window.config_workspace.module_label.setText("Edited but not saved")
    dialog = controller.open_command_debug()
    dialog.focus_group(1)
    dialog.code_edit.setPlainText("viewer --other {image}")

    assert dialog.save_to_module() is False
    assert dialog.status_label.text().startswith("保存失败：模块页里这个模块有未保存的修改")
    assert dialog.is_dirty()
    after = next(m for m in services.configuration_service.modules() if m.name == "AnatQC")
    assert after.to_legacy_dict() == before.to_legacy_dict()
    # Leave no unsaved edits behind: closing the window would ask about them.
    window.config_workspace.discard_module_button.click()


def test_module_editors_keep_their_sections_together_in_a_tall_window(qtbot, tmp_path):
    """Maximizing used to spread the module editor's sections apart."""

    window, _services = _window(qtbot, tmp_path)
    config = window.config_workspace
    page = window.cross_project_settings_page
    template_editor = page.module_editor

    def top(widget, root):
        return widget.mapTo(root, widget.rect().topLeft()).y()

    def module_gaps():
        root = config.module_name.window()
        return (
            top(config.module_name, root) - top(config.module_editor_title, root),
            top(config.score_section_label, root) - top(config.module_name, root),
            top(config.module_viewer_section, root) - top(config.score_table, root),
        )

    def template_gaps():
        return (
            top(template_editor.scores_group, template_editor)
            - top(template_editor.editor_title, template_editor),
            top(template_editor.viewer_group, template_editor)
            - top(template_editor.scores_group, template_editor),
        )

    window.navigation.setCurrentRow(window.modules_page_index)
    window.resize(1280, 800)
    qtbot.wait(30)
    normal = module_gaps()
    window.resize(1500, 1500)
    qtbot.wait(30)
    assert module_gaps() == normal

    window.settings_button.click()
    page.tabs.setCurrentIndex(1)
    window.resize(1280, 800)
    qtbot.wait(30)
    assert template_editor.isVisible()
    normal = template_gaps()
    window.resize(1500, 1500)
    qtbot.wait(30)
    assert template_gaps() == normal


def _reopen(tmp_path):
    """Services read from the registry alone: nothing is loaded in memory yet."""
    return build_app_services(tmp_path / "projects.json")


def _constants_in(workspace) -> dict[str, str]:
    table = workspace.constants_table
    return {
        table.item(row, 0).text(): table.item(row, 1).text()
        for row in range(table.rowCount())
    }


def _change_modules_and_constant_on_disk(project_path) -> None:
    """What a file manager and an editor do while the app is open: one module
    file deleted, one valid one added, one constant edited."""
    for candidate in sorted((project_path / "modules").glob("*.json")):
        payload = json.loads(candidate.read_text(encoding="utf-8"))
        if payload["module"]["name"] == "FuncQC":
            candidate.unlink()
        elif payload["module"]["name"] == "AnatQC":
            payload["module_id"] = str(uuid4())
            payload["module"]["name"] = "ExtraQC"
            payload["module"]["label"] = "Extra label"
            (project_path / "modules" / f"{payload['module_id']}.json").write_text(
                json.dumps(payload, ensure_ascii=False),
                encoding="utf-8",
            )
    settings_path = project_path / "settings_SAMPLE.json"
    raw_settings = json.loads(settings_path.read_text(encoding="utf-8"))
    raw_settings.setdefault("constants", {})["SITE"] = "B"
    settings_path.write_text(
        json.dumps(raw_settings, ensure_ascii=False),
        encoding="utf-8",
    )


def refuse_in_memory_candidate(*_args, **_kwargs):
    raise AssertionError("the user's refresh must re-read the project from disk")


def refuse_disk_read(*_args, **_kwargs):
    raise AssertionError("an automatic refresh must not re-read the project from disk")


def test_user_refresh_rereads_modules_and_constants_from_disk(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """R-7：应用开着时 ``modules/`` 被外部改过（加一个、删一个）、常量被手改。
    用户点“刷新项目”后，界面的模块列表、标签、常量与服务层都是磁盘上现在的。"""
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE", second_module=True)
    services.configuration_service.add_constant("SITE", "A")
    reopened = _reopen(tmp_path)
    window = build_product_window(reopened)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    monkeypatch.setattr(
        reopened.project_context_service,
        "prepare_initial",
        refuse_in_memory_candidate,
    )
    # The question about FuncQC, whose file goes, has its own test.
    monkeypatch.setattr(window, "_ask_about_missing_modules", lambda: None)
    workspace = window.config_workspace
    module_names = lambda: [
        window.module_combo.itemData(index)
        for index in range(window.module_combo.count())
    ]
    assert module_names() == ["AnatQC", "FuncQC"]
    assert _constants_in(workspace) == {"SITE": "A"}
    # An intact project loads without any notice.
    assert window.current_context.load_warnings == ()
    assert window.shell_error_label.text() == ""

    _change_modules_and_constant_on_disk(window.current_context.project_path)

    assert window.reload_action.isEnabled()
    window.reload_action.trigger()
    qtbot.waitUntil(lambda: module_names() == ["AnatQC", "ExtraQC"], timeout=3000)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert "Extra label" in window.module_combo.itemText(1)
    rows = [
        workspace.module_list.item(row)
        for row in range(workspace.module_list.count())
    ]
    assert [item.data(Qt.UserRole) for item in rows] == ["AnatQC", "ExtraQC"]
    assert [item.data(workspace.MODULE_LABEL_ROLE) for item in rows] == [
        "AnatQC label",
        "Extra label",
    ]
    assert _constants_in(workspace) == {"SITE": "B"}
    assert [module.name for module in window.current_context.modules] == [
        "AnatQC",
        "ExtraQC",
    ]
    assert window.current_context.constants == {"SITE": "B"}
    assert sorted(
        module.name for module in reopened.project_service.get_modules().values()
    ) == ["AnatQC", "ExtraQC"]
    assert dict(reopened.project_service.settings["constants"]) == {"SITE": "B"}
    assert window.shell_status_label.text() == "已加载项目：SAMPLE"
    assert window.shell_error_label.text() == (
        f"模块文件不见了：FuncQC（{window.current_context.project_path / 'modules'}）。"
    )


def test_user_refresh_is_refused_while_the_module_form_has_unsaved_edits(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """R-7：模块表单有未保存的修改时“刷新项目”被拒绝（刷新会把表单换成磁盘上
    的模块），提示先保存或放弃；修改原样留着。放弃之后同一次刷新通过。"""
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.No,
    )
    window, _services = _window(qtbot, tmp_path)
    workspace = window.config_workspace
    workspace._refresh_modules("AnatQC")
    workspace.module_label.setText("Edited but not saved")
    assert workspace.has_unsaved_module_edits()

    assert window.reload_action.isEnabled()
    window.reload_action.trigger()

    assert window.shell_error_label.text() == "请先保存或放弃当前模块修改，再刷新项目"
    assert not window.context_task_controller.busy
    assert workspace.module_label.text() == "Edited but not saved"
    assert workspace.has_unsaved_module_edits()

    # Edits dropped: the same refresh goes through and nothing is left behind.
    qtbot.mouseClick(workspace.discard_module_button, Qt.LeftButton)
    assert not workspace.has_unsaved_module_edits()
    assert window.refresh_context()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    assert window.shell_error_label.text() == ""
    assert not workspace.has_unsaved_module_edits()


def test_list_change_refresh_keeps_unsaved_module_edits(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """R-7：名单变化后的自动刷新仍用内存里的设置（不读盘），也不会丢未保存的
    模块修改。"""
    # A failed assertion below must not leave a real dialog behind when
    # pytest-qt closes a window that still has unsaved module edits.
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.No,
    )
    window, services = _window(qtbot, tmp_path)
    workspace = window.config_workspace
    workspace._refresh_modules("AnatQC")
    workspace.module_label.setText("Edited but not saved")
    assert workspace.has_unsaved_module_edits()
    monkeypatch.setattr(
        services.project_context_service,
        "prepare_refresh",
        refuse_disk_read,
    )

    services.configuration_service.replace_subjects(
        pd.DataFrame({"easyqcid": ["SUB001"], "site": ["A"], "image": ["/one.nii"]})
    )

    qtbot.waitUntil(
        lambda: window.current_context.subjects["easyqcid"].tolist() == ["SUB001"],
        timeout=3000,
    )
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    assert workspace.module_label.text() == "Edited but not saved"
    assert workspace.has_unsaved_module_edits()
    qtbot.mouseClick(workspace.discard_module_button, Qt.LeftButton)
    assert not workspace.has_unsaved_module_edits()


def test_failed_start_leaves_the_project_selector_unselected(qtbot, tmp_path) -> None:
    """R-14：启动时项目加载失败，状态是“尚未打开项目”；下拉框不能还显示成选中了
    那个项目。"""
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    reopened = _reopen(tmp_path)
    # An emptied folder, as an unmounted disk leaves it.
    shutil.rmtree(reopened.project_service.registry.projects["SAMPLE"].path)
    reopened.project_service.registry.projects["SAMPLE"].path.mkdir()
    window = build_product_window(reopened)
    qtbot.addWidget(window)
    window.show()

    qtbot.waitUntil(lambda: window.initialization_complete, timeout=3000)

    assert window.initialization_succeeded is False
    assert "尚未打开项目" in window.shell_empty_label.text()
    assert window.project_combo.count() == 1
    assert window.project_combo.currentIndex() == -1
    assert window.project_combo.currentText() == ""
    assert not window.reload_action.isEnabled()


@pytest.mark.parametrize("answer", [QMessageBox.Yes, QMessageBox.No])
@pytest.mark.parametrize("whole_folder", [True, False])
def test_opening_a_project_whose_modules_vanished_offers_the_copy_in_the_settings(
    qtbot,
    tmp_path,
    monkeypatch,
    whole_folder,
    answer,
) -> None:
    """``modules/`` 里的文件或整个文件夹被删：项目照常打开，问要不要用设置里留的那份恢复。
    选“是”模块回来，选“否”从项目里去掉；之后都不再问，也不留提示。"""
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE", second_module=True)
    modules_dir = services.configuration_service.current_project.path / "modules"
    if whole_folder:
        shutil.rmtree(modules_dir)
    else:
        for path in modules_dir.glob("*.json"):
            path.unlink()
    asked = []

    def question(_parent, title, text, *_args, **_kwargs):
        asked.append((title, text))
        return answer

    monkeypatch.setattr(QMessageBox, "question", question)
    window = build_product_window(_reopen(tmp_path))
    qtbot.addWidget(window)
    window.show()
    expected = 2 if answer == QMessageBox.Yes else 0

    def settled():
        assert asked
        assert not window.context_task_controller.busy
        assert window.current_context.missing_modules == ()
        assert window.module_combo.count() == expected

    qtbot.waitUntil(lambda: bool(asked), timeout=3000)
    qtbot.waitUntil(settled, timeout=3000)
    assert window.initialization_succeeded is True
    title, text = asked[0]
    assert title == "模块文件不见了"
    assert text.splitlines()[0] == "这些模块的文件不见了：AnatQC、FuncQC。"
    assert window.shell_error_label.text() == ""

    window.reload_action.trigger()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)
    qtbot.wait(50)
    assert len(asked) == 1
    assert len(list(modules_dir.glob("*.json"))) == expected


def test_a_list_file_deleted_during_qc_leaves_the_qc_window_open(qtbot, tmp_path) -> None:
    """评分途中名单文件被删：评分照常保存，质控窗口不会自己关掉，主窗口写明缺了什么。"""
    window, services = _window(qtbot, tmp_path)
    controller = _start_module_qc(window, qtbot)
    window_list = window.current_context.subjects.copy()
    list_file = services.configuration_service.current_project.path / "Table" / "easyqc_all.csv"
    list_file.unlink()

    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(window.qc_workspace.save_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: bool(window.current_context.missing_list_notice), timeout=3000)
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert isValid(controller) and controller.isVisible()
    assert controller in window.qc_controllers
    assert not controller.workflow.dirty
    assert len(window.current_context.ratings) == 1
    notice = window.current_context.missing_list_notice
    assert notice.startswith(f"质控总名单的文件不见了：{list_file}。")
    # On the project page, and on the list page that is empty now.
    assert window.shell_error_label.text() == notice
    assert window.table_workspace.error_text == notice

    services.configuration_service.replace_subjects(window_list)
    qtbot.waitUntil(lambda: not window.current_context.missing_list_notice, timeout=3000)
    assert window.table_workspace.error_text == ""


def test_rating_save_refresh_does_not_reread_the_project_from_disk(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """R-7：保存评分后的自动刷新仍用内存里的设置（不读盘），与名单变化后的
    自动刷新一样；只有用户点的“刷新项目”读盘。"""
    window, services = _window(qtbot, tmp_path)
    monkeypatch.setattr(
        services.project_context_service,
        "prepare_refresh",
        refuse_disk_read,
    )
    _start_module_qc(window, qtbot)

    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    qtbot.mouseClick(window.qc_workspace.save_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: window.shell_status_label.text() == "质控结果已刷新",
        timeout=3000,
    )
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=3000)

    assert window.shell_error_label.text() == ""
    result_frame = window.table_workspace.service.get_window(
        window.table_workspace.result,
        0,
        max(1, window.table_workspace.result.matched_total),
    ).dataframe
    assert result_frame.set_index("easyqcid").loc["SUB001", "AnatQC.rater1.score1"] == "Good"


def _shown_easyqcids(window) -> list[str]:
    return window.table_workspace.service.source_frame()["easyqcid"].tolist()


def _replace_the_list(services) -> None:
    """What the import page does once its write is in: the list on disk, then the event."""
    configuration = services.configuration_service
    configuration.import_subjects(
        pd.DataFrame({"easyqcid": ["NEW001", "NEW002"], "fsrecon_dir": ["S1_01", "S2_01"]}),
        mode="replace",
        conflict_policy=None,
        notify=False,
    )
    configuration.publish_subjects_changed()


def test_list_change_refreshes_the_pages_around_a_qc_window_with_unsaved_edits(
    qtbot,
    tmp_path,
) -> None:
    """名单被替换时质控窗口带着未保存的评分：各页显示新名单，窗口和它的修改都留着。"""
    window, services = _window(qtbot, tmp_path)
    controller = _start_module_qc(window, qtbot)
    qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
    assert window._any_qc_dirty()

    try:
        _replace_the_list(services)

        qtbot.waitUntil(
            lambda: _shown_easyqcids(window) == ["NEW001", "NEW002"], timeout=10000
        )
        qtbot.waitUntil(
            lambda: not window.context_task_controller.busy
            and window._pending_context is None,
            timeout=10000,
        )
        assert window.qc_controller is controller
        assert controller.workflow.dirty
        assert list(window.table_workspace.service.source_frame().columns) == [
            "easyqcid", "fsrecon_dir",
        ]
        assert window.shell_error_label.text() == (
            "项目内容已经更新，各页已刷新。带未保存修改的质控窗口原样保留，"
            "它用的还是更新前的内容：保存或放弃修改后，请重新打开质控。"
        )
    finally:
        # A failed test must not leave a draft for the fixture's close to ask
        # about: that question is a modal dialog nobody answers here.
        controller.close_discarding_draft()


def test_list_change_still_closes_a_qc_window_without_unsaved_edits(
    qtbot,
    tmp_path,
) -> None:
    """没有未保存修改的质控窗口照旧不跨过一次名单变化。"""
    window, services = _window(qtbot, tmp_path)
    _start_module_qc(window, qtbot)

    _replace_the_list(services)

    qtbot.waitUntil(lambda: _shown_easyqcids(window) == ["NEW001", "NEW002"], timeout=10000)
    qtbot.waitUntil(lambda: not window.qc_controllers, timeout=10000)
    assert window.shell_error_label.text() == ""


def test_list_change_during_a_project_task_is_refreshed_after_it(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """另一项项目任务还在跑的时候名单变了：等它跑完立刻补刷，不再丢掉。"""
    window, services = _window(qtbot, tmp_path)
    prepare = services.project_context_service.prepare_initial
    release = Event()
    calls = []

    def held_first_call():
        calls.append(1)
        if len(calls) == 1:
            assert release.wait(10)
        return prepare()

    monkeypatch.setattr(services.project_context_service, "prepare_initial", held_first_call)
    window.refresh_results()
    try:
        qtbot.waitUntil(lambda: len(calls) == 1, timeout=10000)

        _replace_the_list(services)

        assert window._facts_refresh_owed is True
        assert _shown_easyqcids(window) == ["SUB001", "SUB002", "SUB003"]
        release.set()
        qtbot.waitUntil(
            lambda: _shown_easyqcids(window) == ["NEW001", "NEW002"], timeout=10000
        )
        qtbot.waitUntil(
            lambda: not window.context_task_controller.busy
            and window._pending_context is None,
            timeout=10000,
        )
        assert window._facts_refresh_owed is False
        assert len(calls) == 2
        assert window.shell_error_label.text() == ""
    finally:
        release.set()


def test_list_change_keeps_a_qc_window_that_got_a_draft_while_the_refresh_ran(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """名单变化时质控窗口还没有修改，刷新还在读项目时才打了分：窗口和修改都留着，
    提示是刷新那一句，不是“请先保存或关闭它再切换项目”。"""
    window, services = _window(qtbot, tmp_path)
    controller = _start_module_qc(window, qtbot)
    prepare = services.project_context_service.prepare_initial
    release = Event()
    calls = []

    def held_prepare():
        calls.append(1)
        assert release.wait(10)
        return prepare()

    monkeypatch.setattr(services.project_context_service, "prepare_initial", held_prepare)
    try:
        assert not window._any_qc_dirty()
        _replace_the_list(services)
        qtbot.waitUntil(lambda: len(calls) == 1, timeout=10000)

        qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
        assert window._any_qc_dirty()
        release.set()

        qtbot.waitUntil(
            lambda: _shown_easyqcids(window) == ["NEW001", "NEW002"], timeout=10000
        )
        qtbot.waitUntil(
            lambda: not window.context_task_controller.busy
            and window._pending_context is None,
            timeout=10000,
        )
        assert window.qc_controller is controller
        assert controller.workflow.dirty
        assert window.shell_error_label.text() == (
            "项目内容已经更新，各页已刷新。带未保存修改的质控窗口原样保留，"
            "它用的还是更新前的内容：保存或放弃修改后，请重新打开质控。"
        )
    finally:
        release.set()
        controller.close_discarding_draft()


def _journal_notice(reason: str) -> str:
    return f"工作日志文件无法写入，本次运行不会自动记录（{reason}）。打开“工作日志”窗口可查看详情。"


def _wait_for_the_context_task(qtbot, window) -> None:
    qtbot.waitUntil(
        lambda: not window.context_task_controller.busy and window._pending_context is None,
        timeout=10000,
    )


def test_damaged_journal_shows_one_notice_that_survives_the_refreshes(
    qtbot,
    tmp_path,
) -> None:
    """R-15：``journal.json`` 坏了以后自动记录失败，不再只进日志文件：错误区有一句
    不阻断的提示，同一个原因只出现一次，原因变了就换一句；名单变化后的自动刷新、
    保存评分后的自动刷新、用户点的“刷新项目”都不会把它冲掉；文件修好、自动记录
    恢复后提示消失。"""
    window, services = _window(qtbot, tmp_path)
    journal = services.journal_service
    configuration = services.configuration_service
    path = journal.path(configuration.current_project)

    # An intact journal records without any notice.
    configuration.add_constant("SITE", "A")
    assert "constant.add" in [entry.tag for entry in journal.load(configuration.current_project)]
    assert window.shell_error_label.text() == ""

    path.write_text('{"version": 1, "entries": [\n{"id":', encoding="utf-8")
    damaged = path.read_bytes()

    # The change itself is made; only its record in the journal is not.
    configuration.add_constant("OTHER", "1")
    assert dict(services.project_service.settings["constants"]) == {"SITE": "A", "OTHER": "1"}
    reason = journal.last_auto_error
    assert "已损坏" in reason and str(path) in reason
    notice = _journal_notice(reason)
    assert window.shell_error_label.text() == notice
    assert window.shell_error_label.isVisibleTo(window)
    assert path.read_bytes() == damaged

    # A message of the moment is shown above the notice, which remains. (The
    # constants just added asked for a refresh of their own; let it finish.)
    _wait_for_the_context_task(qtbot, window)
    assert window.load_project("") is False
    assert window.shell_error_label.text() == "请选择要打开的项目\n" + notice
    assert window.refresh_context()
    assert window.shell_error_label.text() == notice
    _wait_for_the_context_task(qtbot, window)
    assert window.shell_error_label.text() == notice

    # The next change fails the same way: said once, not once per change.
    configuration.add_constant("THIRD", "2")
    assert window.shell_error_label.text() == notice

    # Another reason takes its place; there is never a second sentence.
    path.write_text('{"version": 2, "entries": []}', encoding="utf-8")
    configuration.add_constant("FOURTH", "3")
    reason = journal.last_auto_error
    assert "更新版本" in reason
    notice = _journal_notice(reason)
    assert window.shell_error_label.text() == notice

    # The automatic refresh after a list change rewrites the error area.
    configuration.replace_subjects(
        pd.DataFrame({"easyqcid": ["SUB001"], "site": ["A"], "image": ["/one.nii"]})
    )
    qtbot.waitUntil(
        lambda: _shown_easyqcids(window) == ["SUB001"],
        timeout=10000,
    )
    _wait_for_the_context_task(qtbot, window)
    assert window.shell_error_label.text() == notice

    controller = _start_module_qc(window, qtbot)
    try:
        # So does the automatic refresh after a saved rating.
        qtbot.mouseClick(window.qc_workspace.score_buttons["1"]["Good"], Qt.LeftButton)
        qtbot.mouseClick(window.qc_workspace.save_button, Qt.LeftButton)
        qtbot.waitUntil(
            lambda: window.shell_status_label.text() == "质控结果已刷新",
            timeout=10000,
        )
        _wait_for_the_context_task(qtbot, window)
        assert window.shell_error_label.text() == notice

        # And the user's own refresh, which reads the project anew.
        window.reload_action.trigger()
        _wait_for_the_context_task(qtbot, window)
        assert window.shell_error_label.text() == notice
    finally:
        # A failed assertion must not leave a draft for the close to ask about.
        # After the user's refresh the QC window is already gone.
        if isValid(controller):
            controller.close_discarding_draft()

    # Repaired by hand while EasyQC is open: the next change is recorded and the
    # notice is gone.
    path.write_text('{"version": 1, "entries": []}', encoding="utf-8")
    configuration.add_constant("FIFTH", "4")
    assert [entry.tag for entry in journal.load(configuration.current_project)] == ["constant.add"]
    assert window.shell_error_label.text() == ""
    assert not window.shell_error_label.isVisibleTo(window)


def test_journal_failure_reported_from_a_worker_thread_reaches_the_error_area(
    qtbot,
    tmp_path,
) -> None:
    """表格操作在工作线程里运行，自动记录也从那里写：从工作线程报上来的失败同样
    到错误区，界面只在主线程上改。"""
    from threading import Thread

    window, services = _window(qtbot, tmp_path)
    report = services.journal_service.on_auto_error
    reason = "项目正被其他程序写入，工作日志暂时无法保存，请稍后再试"

    worker = Thread(target=lambda: report(reason))
    worker.start()
    try:
        qtbot.waitUntil(lambda: window.shell_error_label.text() != "", timeout=10000)
    finally:
        worker.join(10)
    assert window.shell_error_label.text() == _journal_notice(reason)


def test_failed_start_keeps_the_project_selector_unselected_after_a_language_switch(
    qtbot, tmp_path
) -> None:
    """R-14 的残留：启动失败后没有打开的项目。切换界面语言、或在项目列表里点一行
    （那只是预览），下拉框不能借“预览第一行”又显示成选中了第一个登记的项目。"""
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    reopened = _reopen(tmp_path)
    # An emptied folder, as an unmounted disk leaves it.
    shutil.rmtree(reopened.project_service.registry.projects["SAMPLE"].path)
    reopened.project_service.registry.projects["SAMPLE"].path.mkdir()
    window = build_product_window(reopened)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.initialization_complete, timeout=3000)
    assert window.project_combo.currentIndex() == -1

    # Clicking a registered project in the list previews it; it does not open it.
    workspace = window.config_workspace
    assert workspace.project_list.currentRow() == 0
    assert not window.current_context.has_project
    window.language.set_language("en")

    assert window.project_combo.currentIndex() == -1
    assert window.project_combo.currentText() == ""


def test_startup_shows_the_open_project_in_the_project_list(qtbot, tmp_path) -> None:
    """启动时自动打开的是最近打开的项目，而它不是登记表里的第一个（真实登记表里当前项目
    排在最后一个）。项目页的列表要选中和预览打开的那个项目，不能停在“没有打开项目”时
    默认的第一行。"""
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "ALPHA")
    _add_project(services, tmp_path, "OMEGA", prefix="omega/")
    reopened = _reopen(tmp_path)
    window = build_product_window(reopened)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.initialization_complete, timeout=3000)
    workspace = window.config_workspace

    assert window.initialization_succeeded is True
    assert window.current_context.project_name == "OMEGA"
    assert [workspace.project_list.item(row).text() for row in range(workspace.project_list.count())] == [
        "ALPHA",
        "OMEGA",
    ]
    assert workspace.project_list.currentItem().text() == "OMEGA"
    assert workspace.project_state_preview.text() == "当前打开"
    assert workspace.project_combo.currentText() == "OMEGA"


def _rule_filter(column: str, value: str) -> FilterExpression:
    return FilterExpression(
        groups=(
            FilterGroup(
                group_id="rule-filter",
                join="all",
                conditions=(
                    FilterCondition(
                        column=column,
                        operator="==",
                        value=value,
                        condition_id="rule-condition",
                    ),
                ),
            ),
        ),
    )


def _linked_window(qtbot, tmp_path):
    """A window on a project whose rule copies one run's score onto its scan.

    ``AnatQC``'s command prints ``restscore``; the rule copies the score of
    ``SUB_rest`` onto ``SUB_anat``, so only the anatomical row has a value.
    """
    services = build_app_services(tmp_path / "projects.json")
    configuration = services.configuration_service
    configuration.create_project("LINKED", tmp_path)
    configuration.replace_subjects(
        pd.DataFrame(
            {
                "easyqcid": ["SUB_anat", "SUB_rest", "SUB_other"],
                "kind": ["anat", "func", "func"],
                "group": ["01", "01", "02"],
                "image": ["/one.nii", "/two.nii", "/three.nii"],
            }
        )
    )
    configuration.save_module(
        {**_module_payload(), "code": "echo {restscore}"},
        original_name="example",
    )
    window = build_product_window(services)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=30000)
    return window, services


def _rate_from_outside(qtbot, window, services, identity: str, score: str) -> None:
    """Save one rating without a window; the automatic refresh follows it."""
    workflow = services.project_context_service.create_qc_workflow(
        window.current_context,
        module_name="AnatQC",
        initial_easyqcid=identity,
    )
    before = window.current_context
    workflow.set_score("1", score)
    workflow.save()
    qtbot.waitUntil(lambda: window.current_context is not before, timeout=30000)
    _wait_for_the_context_task(qtbot, window)


def _rest_rule() -> dict:
    from models.table_view_state import filter_expression_to_json_object

    return dict(
        rule_id="rest_to_anat",
        name="Rest scores",
        source_module="AnatQC",
        source_rater="rater1",
        source_key="group",
        target_key="group",
        fields=[["score1", "restscore"]],
        source_filter=filter_expression_to_json_object(
            _rule_filter("easyqcid", "SUB_rest")
        ),
        target_filter=filter_expression_to_json_object(_rule_filter("kind", "anat")),
    )


def _linked_values(workflow) -> pd.Series:
    return workflow.debug_variables()[0].set_index("easyqcid")["restscore"]


def test_rating_refresh_updates_associated_values_in_the_open_qc_window(
    qtbot,
    tmp_path,
) -> None:
    from core.qc_workflow_service import QcEmptyValueError

    window, services = _linked_window(qtbot, tmp_path)
    configuration = services.configuration_service
    _rate_from_outside(qtbot, window, services, "SUB_rest", "Good")
    configuration.save_result_associations([_rest_rule()], notify=False)
    assert window.refresh_results()
    _wait_for_the_context_task(qtbot, window)

    controller = _start_module_qc(window, qtbot)
    workflow = controller.workflow
    assert workflow.viewer_plan().commands == {0: "echo Good"}
    queue = workflow.debug_variables()[0]["easyqcid"].tolist()
    assert queue == ["SUB_anat", "SUB_rest", "SUB_other"]

    # Saving the source entry's rating again refreshes the value the open
    # window reads; its queue and current entry stay.
    _rate_from_outside(qtbot, window, services, "SUB_rest", "Poor")
    qtbot.waitUntil(
        lambda: _linked_values(workflow)["SUB_anat"] == "Poor", timeout=30000
    )
    assert window.qc_controller is controller
    assert workflow.current_easyqcid == "SUB_anat"
    assert workflow.debug_variables()[0]["easyqcid"].tolist() == queue
    assert workflow.viewer_plan().commands == {0: "echo Poor"}

    # With the rule gone the column stays, emptied: the command names it.
    configuration.save_result_associations([], notify=False)
    assert window.refresh_results()
    qtbot.waitUntil(
        lambda: pd.isna(_linked_values(workflow)["SUB_anat"]), timeout=30000
    )
    assert workflow.debug_variables()[0]["easyqcid"].tolist() == queue
    with pytest.raises(QcEmptyValueError) as caught:
        workflow.viewer_plan()
    assert caught.value.columns == ("restscore",)
    controller.close_discarding_draft()


def test_deleting_and_renaming_offer_only_the_columns_of_the_list(qtbot, tmp_path) -> None:
    """The page shows ratings beside the list, but they are not stored in it."""

    window = _window_with_module(qtbot, tmp_path, rater="rater1")
    controller = _start_module_qc(window, qtbot)
    controller.workflow.set_score("1", "Good")
    controller.workflow.save()
    controller.workspace.window().close()
    window.reload_action.trigger()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)

    page = window.table_workspace
    own = [str(name) for name in window.services.configuration_service.subjects().columns]
    assert any(name.startswith("AnatQC.rater1.") for name in (p.name for p in page.service.profiles))
    items = page.open_delete_columns_dialog().list_widget
    assert [items.item(row).data(Qt.UserRole) for row in range(items.count())] == own
    assert page._renamable_columns() == tuple(name for name in own if name != "easyqcid")


def test_new_column_from_a_score_compares_it_as_a_number(qtbot, tmp_path) -> None:
    """Scores are stored as text; the window knows from the module that 0-4 are numbers."""

    window = _window_with_module(
        qtbot,
        tmp_path,
        rater="rater1",
        scores={"1": {"label": "Quality", "num": "0,1,2,3,4", "num_": "0,1,2,3,4", "value": None}},
    )
    controller = _start_module_qc(window, qtbot)
    first = controller.workflow.current_easyqcid
    controller.workflow.set_score("1", "3")
    controller.workflow.save()
    controller.workspace.window().close()
    window.reload_action.trigger()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy, timeout=5000)

    dialog = window.table_workspace.open_derived_column_dialog()
    panel = dialog.editor.quick_panel
    panel.set_template("conditional")
    column = "AnatQC.rater1.score1"
    panel.condition_column_combo.setCurrentIndex(panel.condition_column_combo.findData(column))
    assert panel.condition_type_label.text() == "类型：数值（0、1、2、3、4）"
    panel.condition_operator_combo.setCurrentIndex(panel.condition_operator_combo.findData(">="))
    panel.condition_compare_edit.setText("3")
    panel.condition_true_edit.setText("include")
    panel.condition_false_edit.setText("exclude")
    panel.generate_button.click()
    dialog.name_edit.setText("final")
    dialog.generate_button.click()
    services = window.services
    qtbot.waitUntil(
        lambda: "final" in services.configuration_service.subjects().columns, timeout=5000
    )

    frame = services.configuration_service.subjects().set_index("easyqcid")
    assert frame.loc[first, "final"] == "include"
    assert set(frame["final"].drop(first)) == {"exclude"}
