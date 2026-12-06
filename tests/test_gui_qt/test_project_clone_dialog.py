"""Project clone dialog and its project-page integration."""

from __future__ import annotations

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog

from core.project_clone_service import CloneIssue, ProjectCloneService
from core.table_service import TableService
from gui_qt.i18n import LanguageController
from gui_qt.project_clone_dialog import (
    ProjectCloneDialog,
    format_size,
    grouped_warning_lines,
)
from tests.test_gui_qt.test_qt_project_config_workspace import _workspace


def _dialog(qtbot, config, language=None):
    service = ProjectCloneService(config.project_service, config.table_service)
    dialog = ProjectCloneDialog(service, "SAMPLE", language=language)
    qtbot.addWidget(dialog)
    return dialog


def test_format_size_is_compact():
    assert format_size(0) == "0 B"
    assert format_size(820 * 1024) == "820 KB"
    assert format_size(5 * 1024 * 1024) == "5.0 MB"


def test_dialog_defaults_to_full_copy_with_suggested_name(qtbot, tmp_path):
    _workspace_widget, config = _workspace(qtbot, tmp_path)
    config.add_constant("data_root", str(tmp_path))
    dialog = _dialog(qtbot, config)

    options = dialog.options()
    assert options.new_name == "SAMPLE_copy"
    assert options.location == tmp_path
    assert options.master_list == "full"
    assert options.constants == {"data_root": str(tmp_path)}
    assert options.module_ids and options.keep_raters and options.keep_module_filters
    assert dialog.open_after
    assert dialog.plan.can_clone
    assert dialog.clone_button.isEnabled()
    assert str(tmp_path / "easyqc_SAMPLE_copy") in dialog.target_path_label.text()


def test_edited_constant_and_invalid_name_update_preview(qtbot, tmp_path):
    _workspace_widget, config = _workspace(qtbot, tmp_path)
    config.add_constant("data_root", str(tmp_path))
    dialog = _dialog(qtbot, config)

    dialog.constants_table.item(0, 1).setText("/new/root")
    assert dialog.options().constants == {"data_root": "/new/root"}
    dialog.constants_table.item(0, 0).setCheckState(Qt.CheckState.Unchecked)
    assert dialog.options().constants == {}

    dialog.name_edit.setText("bad name")
    dialog.refresh_preview()
    assert not dialog.clone_button.isEnabled()
    assert "项目名不合法" in dialog.check_label.text()
    dialog.name_edit.setText("SAMPLE")
    dialog.refresh_preview()
    assert "已有同名项目" in dialog.check_label.text()


def test_grouped_warnings_collapse_repeated_kinds(qtbot, tmp_path):
    language = LanguageController(
        settings=QSettings(str(tmp_path / "clone-language.ini"), QSettings.IniFormat)
    )
    lines = grouped_warning_lines(
        language,
        (
            CloneIssue("constant_path_missing", {"name": "a", "path": "/x"}),
            CloneIssue("constant_path_missing", {"name": "b", "path": "/y"}),
            CloneIssue("filter_columns_missing", {"module": "M", "columns": "site"}),
        ),
    )
    assert lines == [
        "2 个常量指向的路径在本机不存在：a, b",
        "模块 M 的质控名单筛选引用了新项目中不存在的列：site",
    ]


def test_dialog_retranslates(qtbot, tmp_path):
    _workspace_widget, config = _workspace(qtbot, tmp_path)
    language = LanguageController(
        settings=QSettings(str(tmp_path / "clone-dialog.ini"), QSettings.IniFormat)
    )
    dialog = _dialog(qtbot, config, language=language)
    language.set_language("en")
    assert dialog.windowTitle() == "Clone project"
    assert dialog.clone_button.text() == "Clone project"
    assert dialog.master_none.text() == "Do not copy the master QC list (start empty)"
    assert dialog.check_label.text().startswith("Ready:")


def test_project_page_clones_in_background_and_opens_result(
    qtbot,
    tmp_path,
    monkeypatch,
):
    workspace, config = _workspace(qtbot, tmp_path)
    assert workspace.clone_project_action.isEnabled()
    service = ProjectCloneService(config.project_service, TableService())
    options = ProjectCloneDialog(service, "SAMPLE").options()

    assert workspace.clone_project("SAMPLE", options, open_after=True)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=5000)
    qtbot.waitUntil(
        lambda: config.current_project is not None
        and config.current_project.name == "SAMPLE_copy",
        timeout=5000,
    )

    assert "SAMPLE_copy" in config.project_service.registry.projects
    assert workspace.project_list.currentItem().text() == "SAMPLE_copy"
    assert workspace.error_text == ""
    copied = config.snapshot()
    assert list(copied.subjects["easyqcid"]) == ["SUB001", "SUB002"]


def test_project_page_prompt_runs_dialog_and_reports_errors(qtbot, tmp_path, monkeypatch):
    workspace, config = _workspace(qtbot, tmp_path)
    (tmp_path / "easyqc_SAMPLE_copy").mkdir()
    (tmp_path / "easyqc_SAMPLE_copy" / "keep.txt").write_text("x", encoding="utf-8")
    captured = {}

    def fake_exec(dialog):
        captured["dialog"] = dialog
        return QDialog.Rejected

    monkeypatch.setattr(ProjectCloneDialog, "exec", fake_exec)
    workspace._prompt_clone_project()
    dialog = captured["dialog"]
    assert dialog.source_name == "SAMPLE"
    assert not dialog.clone_button.isEnabled()
    assert "目标目录已存在且不为空" in dialog.check_label.text()
    assert "SAMPLE_copy" not in config.project_service.registry.projects
