"""Project clone dialog and its project-page integration."""

from __future__ import annotations

import dataclasses

from PySide6.QtCore import QSettings, Qt

from core.project_clone_service import CloneIssue, ProjectCloneService
from core.table_service import TableService
from gui_qt.i18n import LanguageController
from gui_qt.project_clone_dialog import (
    ProjectCloneDialog,
    format_size,
    grouped_warning_lines,
)
from tests.test_core.test_project_clone_service import (
    _FsSpy,
    _UNREADABLE_DIR,
    _unreadable,
    _write,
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
        "模块 M 的质控名单筛选或排序引用了新项目中不存在的列：site",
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

    workspace._prompt_clone_project()
    dialog = workspace.project_clone_dialog
    # An ordinary window: the project page stays usable while it is open.
    assert dialog.isVisible() and not dialog.isModal()
    assert dialog.windowHandle().transientParent() is None
    assert dialog.source_name == "SAMPLE"
    assert not dialog.clone_button.isEnabled()
    assert "目标目录已存在且不为空" in dialog.check_label.text()
    # Asking again brings the same window back instead of opening a second.
    workspace._prompt_clone_project()
    assert workspace.project_clone_dialog is dialog
    dialog.reject()
    assert workspace.project_clone_dialog is None
    assert "SAMPLE_copy" not in config.project_service.registry.projects


def test_project_page_clone_dialog_accept_starts_the_clone(qtbot, tmp_path, monkeypatch):
    workspace, config = _workspace(qtbot, tmp_path)
    started = []
    monkeypatch.setattr(
        workspace,
        "clone_project",
        lambda source, options, *, open_after=False: started.append((source, open_after)),
    )
    workspace._prompt_clone_project()
    dialog = workspace.project_clone_dialog
    dialog.accept()
    assert started == [("SAMPLE", dialog.open_after)]


def test_dialog_rating_preview_reuses_inspected_numbers(qtbot, tmp_path, monkeypatch):
    workspace, config = _workspace(qtbot, tmp_path)
    config.add_module("AnatQC", "Anatomical QC")
    rating = tmp_path / "easyqc_SAMPLE" / "RatingFiles"
    _write(rating / "AnatQC" / "rater1" / "AnatQC-rater1-SUB001.json", 40)
    _write(rating / "AnatQC" / ".DS_Store", 10)

    dialog = _dialog(qtbot, config)
    assert dialog.ratings_box.isEnabled()
    dialog.ratings_box.setChecked(True)
    assert "50 B" in dialog.ratings_box.text()
    service = ProjectCloneService(config.project_service, config.table_service)
    without = service.plan(
        "SAMPLE",
        dataclasses.replace(dialog.options(), copy_ratings=False),
        summary=dialog.summary,
    )
    spy = _FsSpy()
    spy.start(monkeypatch)

    for _ in range(5):
        dialog.refresh_preview()

    # The JSON file and .DS_Store, as recounting the directory used to report.
    assert dialog.plan.file_count == without.file_count + 2
    assert dialog.plan.total_bytes == without.total_bytes + 50
    assert f"将创建 {without.file_count + 2} 个文件" in dialog.check_label.text()
    assert spy.listings_below(rating) == {}
    assert spy.stats_below(rating) == {}


def test_dialog_offers_ratings_only_when_the_source_has_rating_files(qtbot, tmp_path):
    _workspace_widget, config = _workspace(qtbot, tmp_path)
    rating = tmp_path / "easyqc_SAMPLE" / "RatingFiles"
    # The two lock files the application keeps in the rating root.
    _write(rating / ".easyqc-rating-write.lock", 1)
    _write(rating / ".journal-transaction.json", 1)

    dialog = _dialog(qtbot, config)

    assert dialog.summary.rating_bytes == 0
    assert not dialog.ratings_box.isEnabled()
    dialog.ratings_box.setChecked(True)
    assert not dialog.options().copy_ratings

    config.add_module("AnatQC", "Anatomical QC")
    _write(rating / "AnatQC" / "rater1" / "AnatQC-rater1-SUB001.json", 40)
    assert _dialog(qtbot, config).ratings_box.isEnabled()


@_UNREADABLE_DIR
def test_dialog_shows_an_unreadable_rating_directory_in_the_preview(qtbot, tmp_path):
    _workspace_widget, config = _workspace(qtbot, tmp_path)
    config.add_module("AnatQC", "Anatomical QC")
    rating = tmp_path / "easyqc_SAMPLE" / "RatingFiles"
    _write(rating / "AnatQC" / "rater1" / "AnatQC-rater1-SUB001.json", 40)
    locked = rating / "AnatQC" / "locked"
    _write(locked / "AnatQC-rater2-SUB001.json", 30)
    language = LanguageController(
        settings=QSettings(str(tmp_path / "clone-language.ini"), QSettings.IniFormat)
    )

    def lines_naming(directory):
        return [
            line for line in dialog.check_label.text().splitlines() if str(directory) in line
        ]

    with _unreadable(locked):
        dialog = _dialog(qtbot, config, language=language)
        assert dialog.ratings_box.isEnabled()
        # Ratings are not copied: the preview says its rating size is short.
        assert [line[:2] for line in lines_naming(locked)] == ["! "]
        assert "无法读取" in lines_naming(locked)[0]
        assert dialog.clone_button.isEnabled()

        dialog.ratings_box.setChecked(True)
        dialog.refresh_preview()
        # Copying them would stop on that directory: the clone is blocked.
        assert [line[:2] for line in lines_naming(locked)] == ["✕ "]
        assert "无法读取" in lines_naming(locked)[0]
        assert not dialog.clone_button.isEnabled()

        language.set_language("en")
        assert [line[:2] for line in lines_naming(locked)] == ["✕ "]
        assert "cannot be read" in lines_naming(locked)[0]
        dialog.ratings_box.setChecked(False)
        dialog.refresh_preview()
        assert [line[:2] for line in lines_naming(locked)] == ["! "]
        assert "cannot be read" in lines_naming(locked)[0]
        # Translated text, not the finding's code and parameters.
        assert "rating_" not in dialog.check_label.text()
