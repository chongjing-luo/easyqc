from __future__ import annotations

from dataclasses import replace
from threading import Event

import pandas as pd
import pytest
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
)

from core.configuration_service import ConfigurationService
from core.event_bus import EventType
from core.project_service import ProjectService
from core.table_service import TableService
from gui_qt.i18n import get_or_create_language_controller
from models.table_view_state import (
    FilterCondition,
    FilterExpression,
    FilterGroup,
    SortRule,
)


def _page(qtbot, tmp_path):
    from gui_qt.qc_list_import_page import QtQcListImportPage

    configuration = ConfigurationService(
        ProjectService(tmp_path / "projects.json"),
        TableService(),
    )
    configuration.create_project("SAMPLE", tmp_path)
    current = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002"],
            "site": ["A", "B"],
        }
    )
    configuration.replace_subjects(current)
    page = QtQcListImportPage(configuration)
    qtbot.addWidget(page)
    page.refresh_current(current)
    page.resize(900, 640)
    page.show()
    return page, configuration, current


def _wait(page, qtbot):
    qtbot.waitUntil(lambda: not page.task_controller.busy, timeout=3000)


def _site_filter(*values: str) -> FilterExpression:
    return FilterExpression(
        groups=(
            FilterGroup(
                group_id="delete-sites",
                join="any",
                conditions=tuple(
                    FilterCondition(
                        "site",
                        "==",
                        value,
                        f"delete-site-{index}",
                    )
                    for index, value in enumerate(values)
                ),
            ),
        )
    )


def _accept_questions(monkeypatch) -> None:
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args, **_kwargs: QMessageBox.Yes,
    )


@pytest.mark.parametrize("source_mode", ["folder", "file", "text"])
def test_each_source_builds_a_preview_draft_without_persistence(
    qtbot,
    tmp_path,
    source_mode,
) -> None:
    page, configuration, current = _page(qtbot, tmp_path)
    table_path = configuration.current_project.table_dir / "easyqc_all.csv"
    before_bytes = table_path.read_bytes()

    if source_mode == "folder":
        source = tmp_path / "folders"
        (source / "SUB004").mkdir(parents=True)
        (source / "SUB003").mkdir()
        qtbot.mouseClick(page.folder_mode_button, Qt.LeftButton)
        page.source_path_edit.setText(str(source))
        page.single_column_name.setText("easyqcid")
        expected = ["SUB003", "SUB004"]
    elif source_mode == "file":
        source = tmp_path / "list.csv"
        pd.DataFrame(
            {"easyqcid": ["SUB003", "SUB004"], "site": ["C", "D"]}
        ).to_csv(source, index=False)
        qtbot.mouseClick(page.file_mode_button, Qt.LeftButton)
        page.source_path_edit.setText(str(source))
        expected = ["SUB003", "SUB004"]
    else:
        qtbot.mouseClick(page.text_mode_button, Qt.LeftButton)
        page.direct_text_edit.setPlainText("SUB003, SUB004")
        page.single_column_name.setText("easyqcid")
        expected = ["SUB003", "SUB004"]

    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)

    assert page.draft["easyqcid"].tolist() == expected
    assert page.preview_model.rowCount() == 2
    pd.testing.assert_frame_equal(configuration.subjects(), current)
    assert table_path.read_bytes() == before_bytes


def test_failed_parse_preserves_last_draft_and_active_list(qtbot, tmp_path) -> None:
    page, configuration, current = _page(qtbot, tmp_path)
    table_path = configuration.current_project.table_dir / "easyqc_all.csv"
    qtbot.mouseClick(page.text_mode_button, Qt.LeftButton)
    page.direct_text_edit.setPlainText("SUB003 SUB004")
    page.single_column_name.setText("easyqcid")
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    before_draft = page.draft
    before_bytes = table_path.read_bytes()

    qtbot.mouseClick(page.file_mode_button, Qt.LeftButton)
    page.source_path_edit.setText(str(tmp_path / "missing.csv"))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)

    pd.testing.assert_frame_equal(page.draft, before_draft)
    pd.testing.assert_frame_equal(configuration.subjects(), current)
    assert table_path.read_bytes() == before_bytes
    assert page.error_text


def test_preview_search_filter_sort_and_columns_do_not_change_draft(
    qtbot,
    tmp_path,
) -> None:
    page, configuration, _current = _page(qtbot, tmp_path)
    source = tmp_path / "preview.csv"
    pd.DataFrame(
        {
            "easyqcid": ["SUB003", "SUB004", "SUB005"],
            "site": ["A", "B", "A"],
            "scanner_model": ["Prisma", "Skyra", "Prisma"],
        }
    ).to_csv(source, index=False)
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    original = page.draft

    for button, attribute in (
        (page.filter_button, "filter_dialog"),
        (page.sort_button, "sort_dialog"),
        (page.columns_button, "columns_dialog"),
    ):
        qtbot.mouseClick(button, Qt.LeftButton)
        dialog = getattr(page, attribute)
        assert dialog is not None and dialog.isVisible()
        dialog.reject()
        qtbot.waitUntil(lambda name=attribute: getattr(page, name) is None)

    page.preview_search.setText("Prisma")
    page.preview_search.returnPressed.emit()
    _wait(page, qtbot)
    assert page.preview_model.rowCount() == 2
    page.preview_search.clear()
    page.preview_search.returnPressed.emit()
    _wait(page, qtbot)

    assert page.apply_preview_sort((SortRule("site", ascending=False),))
    assert page.preview_model.snapshot()["easyqcid"].tolist() == [
        "SUB004",
        "SUB003",
        "SUB005",
    ]

    expression = FilterExpression(
        groups=(
            FilterGroup(
                group_id="site-a",
                join="all",
                conditions=(FilterCondition("site", "==", "A", "site-a"),),
            ),
        )
    )
    assert page.apply_preview_filter(expression)
    assert page.preview_model.rowCount() == 2
    columns = replace(
        page.preview_columns,
        hidden=("scanner_model",),
    )
    assert page.apply_preview_columns(columns)
    assert tuple(page.preview_model.snapshot().columns) == ("easyqcid", "site")
    pd.testing.assert_frame_equal(page.draft, original)
    pd.testing.assert_frame_equal(configuration.subjects(), _current)
    assert page.filter_button.text().startswith("筛选")
    assert page.sort_button.text().startswith("排序")
    assert page.columns_button.text().startswith("列显示")


def test_derived_column_updates_only_latest_import_draft(
    qtbot,
    tmp_path,
) -> None:
    page, configuration, current = _page(qtbot, tmp_path)
    source = tmp_path / "draft-columns.csv"
    pd.DataFrame(
        {
            "easyqcid": ["NEW001", "NEW002", "NEW003"],
            "batch": ["X", "Y", "Z"],
        }
    ).to_csv(source, index=False)
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    table_path = configuration.current_project.table_dir / "easyqc_all.csv"
    before_bytes = table_path.read_bytes()
    events = []
    configuration.project_service.event_bus.subscribe(
        EventType.SUBJECTS_CHANGED,
        lambda event: events.append(event),
    )

    action_roots = [
        button.text().split(" (", 1)[0]
        for button in (
            page.filter_button,
            page.sort_button,
            page.columns_button,
            page.derive_button,
        )
    ]
    assert action_roots == ["筛选", "排序", "列显示", "新增列"]

    qtbot.mouseClick(page.derive_button, Qt.LeftButton)
    dialog = page.derived_column_dialog
    assert dialog is not None and dialog.isVisible()
    assert [
        dialog.editor.column_combo.itemData(index)
        for index in range(dialog.editor.column_combo.count())
    ] == ["easyqcid", "batch"]

    dialog.name_edit.setText("batch_copy")
    dialog.editor.set_formula("[batch]")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: (
            "batch_copy" in page.draft.columns
            and page.status_label.text()
            == "已生成导入草稿列：batch_copy；尚未写入"
        ),
        timeout=3000,
    )

    assert page.draft["batch_copy"].tolist() == ["X", "Y", "Z"]
    pd.testing.assert_frame_equal(configuration.subjects(), current)
    assert table_path.read_bytes() == before_bytes
    assert events == []


def test_stale_formula_worker_result_cannot_replace_newer_import_draft(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    from core.table_transform import TableTransformEngine

    page, configuration, current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {
                "easyqcid": ["OLD001", "OLD002"],
                "batch": ["A", "B"],
            }
        )
    )
    real_derive = TableTransformEngine.derive_column_from_formula
    started = Event()
    release = Event()

    def delayed_derive(engine, source, request):
        started.set()
        release.wait(2)
        return real_derive(engine, source, request)

    monkeypatch.setattr(
        TableTransformEngine,
        "derive_column_from_formula",
        delayed_derive,
    )

    qtbot.mouseClick(page.derive_button, Qt.LeftButton)
    dialog = page.derived_column_dialog
    assert dialog is not None
    dialog.name_edit.setText("batch_copy")
    dialog.editor.set_formula("[batch]")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(started.is_set, timeout=2000)

    newer = pd.DataFrame(
        {
            "easyqcid": ["NEW001"],
            "batch": ["Z"],
        }
    )
    page._install_draft(newer)
    release.set()
    qtbot.waitUntil(
        lambda: "导入草稿已变化" in page.error_text,
        timeout=3000,
    )

    pd.testing.assert_frame_equal(page.draft, newer)
    pd.testing.assert_frame_equal(configuration.subjects(), current)


def test_import_preview_context_actions_edit_correct_draft_rows(
    qtbot,
    tmp_path,
) -> None:
    page, configuration, current = _page(qtbot, tmp_path)
    source = tmp_path / "draft-rows.csv"
    pd.DataFrame(
        {
            "easyqcid": ["ROW_A", "ROW_B", "ROW_C", "ROW_D"],
            "site": ["A", "B", "C", "D"],
        }
    ).to_csv(source, index=False)
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    before_bytes = (
        configuration.current_project.table_dir / "easyqc_all.csv"
    ).read_bytes()

    assert page.preview_table.selectionMode() == QAbstractItemView.ExtendedSelection
    assert page.preview_table.contextMenuPolicy() == Qt.CustomContextMenu

    page.preview_search.setText("ROW_D")
    page.preview_search.returnPressed.emit()
    _wait(page, qtbot)
    assert page.draft_position_for_preview_row(0) == 3
    page.preview_table.clearSelection()
    assert page.delete_draft_rows_by_filter(_site_filter("D"))
    assert page.draft["easyqcid"].tolist() == ["ROW_A", "ROW_B", "ROW_C"]

    assert page.apply_preview_sort((SortRule("site", ascending=False),))
    assert page.draft_position_for_preview_row(0) == 2
    assert page.draft_position_for_preview_row(2) == 0
    page.preview_table.clearSelection()
    assert page.delete_draft_rows_by_filter(_site_filter("A", "C"))
    assert page.draft["easyqcid"].tolist() == ["ROW_B"]
    assert page.draft.columns.tolist() == ["easyqcid", "site"]

    assert page.insert_blank_draft_row(after_position=0)
    assert page.draft.columns.tolist() == ["easyqcid", "site"]
    assert len(page.draft) == 2
    assert pd.isna(page.draft.iloc[1]["easyqcid"])
    assert page.insert_blank_draft_row(after_position=None)
    assert len(page.draft) == 3
    assert pd.isna(page.draft.iloc[-1]["site"])

    menu = page.create_preview_context_menu(after_position=None)
    assert [action.text() for action in menu.actions()] == [
        "复制",
    ]
    language = get_or_create_language_controller()
    language.set_language("en")
    english_menu = page.create_preview_context_menu(after_position=None)
    assert [action.text() for action in english_menu.actions()] == [
        "Copy",
    ]
    language.set_language("zh_CN")
    pd.testing.assert_frame_equal(configuration.subjects(), current)
    assert (
        configuration.current_project.table_dir / "easyqc_all.csv"
    ).read_bytes() == before_bytes


def test_import_row_edits_feed_the_next_derived_column(qtbot, tmp_path) -> None:
    page, configuration, current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {
                "easyqcid": ["NEW001", "NEW002", "NEW003"],
                "batch": ["X", "Y", "Z"],
            }
        )
    )
    assert page.delete_draft_rows_by_filter(
        FilterExpression(
            groups=(
                FilterGroup(
                    group_id="delete-y",
                    join="all",
                    conditions=(
                        FilterCondition(
                            "batch",
                            "==",
                            "Y",
                            "delete-y-condition",
                        ),
                    ),
                ),
            )
        )
    )

    qtbot.mouseClick(page.derive_button, Qt.LeftButton)
    dialog = page.derived_column_dialog
    assert dialog is not None
    dialog.name_edit.setText("batch_copy")
    dialog.editor.set_formula("[batch]")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: "batch_copy" in page.draft.columns, timeout=3000)

    assert page.draft["easyqcid"].tolist() == ["NEW001", "NEW003"]
    assert page.draft["batch_copy"].tolist() == ["X", "Z"]
    pd.testing.assert_frame_equal(configuration.subjects(), current)


def test_merge_columns_applies_once_and_emits_list_change(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    _accept_questions(monkeypatch)
    page, configuration, _current = _page(qtbot, tmp_path)
    source = tmp_path / "columns.csv"
    pd.DataFrame(
        {"easyqcid": ["SUB001", "SUB003"], "batch": ["X", "Y"]}
    ).to_csv(source, index=False)
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    events = []
    configuration.project_service.event_bus.subscribe(
        EventType.SUBJECTS_CHANGED,
        lambda event: events.append(event),
    )

    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)

    merged = configuration.subjects().set_index("easyqcid")
    assert list(merged.index) == ["SUB001", "SUB002", "SUB003"]
    assert merged.loc["SUB001", "batch"] == "X"
    assert len(events) == 1
    assert not page.error_text


def test_append_rows_and_clear_draft_are_explicit(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    _accept_questions(monkeypatch)
    page, configuration, _current = _page(qtbot, tmp_path)
    source = tmp_path / "rows.csv"
    pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}).to_csv(
        source,
        index=False,
    )
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    page.write_mode_combo.setCurrentIndex(
        page.write_mode_combo.findData("append")
    )
    assert page.conflict_policy_combo.currentData() == "deduplicate"

    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)
    assert configuration.subjects()["easyqcid"].tolist() == [
        "SUB001",
        "SUB002",
        "SUB003",
    ]
    qtbot.mouseClick(page.clear_button, Qt.LeftButton)
    assert page.draft.empty
    assert configuration.subjects()["easyqcid"].tolist()[-1] == "SUB003"


def test_failed_apply_preserves_disk_active_list_and_draft(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    _accept_questions(monkeypatch)
    page, configuration, current = _page(qtbot, tmp_path)
    source = tmp_path / "conflict.csv"
    pd.DataFrame({"easyqcid": ["SUB001"], "other": ["changed"]}).to_csv(
        source,
        index=False,
    )
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    page.write_mode_combo.setCurrentIndex(
        page.write_mode_combo.findData("append")
    )
    draft = page.draft
    table_path = configuration.current_project.table_dir / "easyqc_all.csv"
    before_bytes = table_path.read_bytes()

    def fail_save(*_args, **_kwargs):
        raise OSError("synthetic append save failure")

    monkeypatch.setattr(configuration.table_service, "save_table", fail_save)

    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)

    pd.testing.assert_frame_equal(configuration.subjects(), current)
    pd.testing.assert_frame_equal(page.draft, draft)
    assert table_path.read_bytes() == before_bytes
    assert page.error_text


@pytest.mark.parametrize("policy", ["deduplicate", "replace"])
def test_append_different_columns_through_gui(qtbot, tmp_path, monkeypatch, policy):
    _accept_questions(monkeypatch)
    page, configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB002", "SUB003"], "run": ["01", "02"]}))
    page.write_mode_combo.setCurrentIndex(page.write_mode_combo.findData("append"))
    page.conflict_policy_combo.setCurrentIndex(page.conflict_policy_combo.findData(policy))
    assert "字段不一致" not in page.stats_label.text()
    assert "新增列 1" in page.stats_label.text()
    confirmation = page._import_confirmation_text("append", policy)
    assert "同名列对齐" in confirmation
    if policy == "replace":
        assert "未提供的列保留旧值" in confirmation
    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)
    assert not page.error_text
    result = configuration.subjects()
    assert result.easyqcid.tolist() == ["SUB001", "SUB002", "SUB003"]
    assert result.site.iloc[:2].tolist() == ["A", "B"]
    assert pd.isna(result.loc[2, "site"])
    assert result.loc[2, "run"] == "02"
    if policy == "deduplicate":
        assert pd.isna(result.loc[1, "run"])
    else:
        assert result.loc[1, "run"] == "01"


def test_append_union_confirmation_and_stats_are_bilingual(qtbot, tmp_path):
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB002"], "run": ["01"]}))
    page.write_mode_combo.setCurrentIndex(page.write_mode_combo.findData("append"))
    page.conflict_policy_combo.setCurrentIndex(page.conflict_policy_combo.findData("replace"))
    language = get_or_create_language_controller()
    try:
        language.set_language("en")
        page._update_stats()
        assert "new columns 1" in page.stats_label.text()
        confirmation = page._import_confirmation_text("append", "replace")
        assert "omitted columns" in confirmation and "including blanks" in confirmation
        assert "同名列" not in confirmation and "替换" not in confirmation
        language.set_language("zh_CN")
        page._update_stats()
        assert "新增列 1" in page.stats_label.text()
        assert "未提供的列保留旧值" in page._import_confirmation_text("append", "replace")
    finally:
        language.set_language("zh_CN")


def test_preview_load_is_background_responsive_and_visible_language_is_neutral(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, configuration, _current = _page(qtbot, tmp_path)
    source = tmp_path / "slow.csv"
    pd.DataFrame({"easyqcid": ["SUB003"]}).to_csv(source, index=False)
    real_reader = configuration.draft_from_file
    started = Event()
    release = Event()

    def delayed_reader(path, single_column_name=None):
        started.set()
        release.wait(2)
        return real_reader(path, single_column_name)

    monkeypatch.setattr(configuration, "draft_from_file", delayed_reader)
    page.source_path_edit.setText(str(source))
    event_loop_progress = []
    QTimer.singleShot(0, lambda: event_loop_progress.append(True))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    qtbot.waitUntil(started.is_set, timeout=2000)
    qtbot.waitUntil(lambda: bool(event_loop_progress), timeout=2000)
    assert page.task_controller.busy
    assert not page.read_preview_button.isEnabled()

    release.set()
    _wait(page, qtbot)
    assert page.preview_model.rowCount() == 1
    visible_text = " ".join(
        [
            *(widget.text() for widget in page.findChildren(QLabel)),
            *(widget.text() for widget in page.findChildren(QAbstractButton)),
            *(widget.placeholderText() for widget in page.findChildren(QLineEdit)),
            page.accessibleName(),
        ]
    ).casefold()
    assert "受试者" not in visible_text
    assert "被试" not in visible_text
    assert "变量设置" not in visible_text
    assert "subject" not in visible_text


def test_reduced_width_keeps_import_and_apply_actions_reachable(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)

    page.resize(640, 520)
    qtbot.waitUntil(lambda: page.width() == 640)

    assert page.minimumSizeHint().width() <= 640
    assert page.read_preview_button.isVisible()
    assert page.clear_button.isVisible()
    assert page.apply_button.isVisible()
    assert page.preview_table.horizontalScrollBarPolicy() == Qt.ScrollBarAsNeeded


def test_import_preview_actions_share_one_horizontal_layout(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}))
    window = page.open_preview_window()
    window.resize(480, 520)
    qtbot.waitUntil(lambda: window.width() == 480)
    # View, column and row actions, in that order, on one toolbar row.
    action_buttons = (
        page.filter_button,
        page.sort_button,
        page.columns_button,
        page.derive_button,
        page.rename_column_button,
        page.delete_column_button,
        page.delete_rows_button,
        page.add_row_button,
    )

    action_layout = None
    page_layout = window.layout()
    for index in range(page_layout.count()):
        candidate = page_layout.itemAt(index).layout()
        if candidate is not None and candidate.indexOf(action_buttons[0]) >= 0:
            action_layout = candidate
            break

    assert action_layout is not None
    assert isinstance(action_layout, QHBoxLayout)
    positions = [action_layout.indexOf(button) for button in action_buttons]
    assert positions == sorted(positions)
    assert len({button.geometry().top() for button in action_buttons}) == 1
    assert all(button.isVisible() for button in action_buttons)
    assert all(
        button.width() >= button.fontMetrics().horizontalAdvance(button.text())
        for button in action_buttons
    )


def test_import_draft_can_generate_missing_easyqcid_then_merge(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    _accept_questions(monkeypatch)
    page, configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {
                "raw_id": ["SUB003", "SUB004"],
                "batch": ["C", "D"],
            }
        )
    )

    qtbot.mouseClick(page.derive_button, Qt.LeftButton)
    dialog = page.derived_column_dialog
    assert dialog is not None
    dialog.name_edit.setText("easyqcid")
    dialog.editor.set_formula("TRIM([raw_id])")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: "easyqcid" in page.draft.columns, timeout=3000)

    assert page.draft["easyqcid"].tolist() == ["SUB003", "SUB004"]
    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)
    assert configuration.subjects()["easyqcid"].tolist() == [
        "SUB001",
        "SUB002",
        "SUB003",
        "SUB004",
    ]


def _pattern_tree(tmp_path):
    root = tmp_path / "folder-pattern-ui"
    (root / "siteA" / "sub01").mkdir(parents=True)
    (root / "siteB" / "sub02").mkdir(parents=True)
    (root / "siteA" / "sub01" / "scan_T1.nii.gz").write_text(
        "a",
        encoding="utf-8",
    )
    (root / "siteB" / "sub02" / "scan_T2.nii.gz").write_text(
        "b",
        encoding="utf-8",
    )
    return root


def test_folder_pattern_controls_create_two_or_one_column_draft(
    qtbot,
    tmp_path,
) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    root = _pattern_tree(tmp_path)
    qtbot.mouseClick(page.folder_mode_button, Qt.LeftButton)

    assert page.folder_default_button.isChecked()
    assert not page.folder_match_panel.isVisible()
    qtbot.mouseClick(page.folder_match_button, Qt.LeftButton)
    assert page.folder_match_panel.isVisible()

    page.source_path_edit.setText(str(root))
    page.single_column_name.setText("matched_item")
    page.parent_column_name_edit.setText("relative_parent")
    page.folder_target_combo.setCurrentIndex(
        page.folder_target_combo.findData("file")
    )
    page.folder_match_kind_combo.setCurrentIndex(
        page.folder_match_kind_combo.findData("ends_with")
    )
    page.folder_pattern_edit.setText(".nii.gz")
    page.folder_scope_combo.setCurrentIndex(
        page.folder_scope_combo.findData("exact")
    )
    assert page.folder_exact_depth_spin.isEnabled()
    page.folder_exact_depth_spin.setValue(3)
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)

    assert page.draft.to_dict("records") == [
        {"relative_parent": "siteA/sub01", "matched_item": "scan_T1.nii.gz"},
        {"relative_parent": "siteB/sub02", "matched_item": "scan_T2.nii.gz"},
    ]

    page.include_parent_column_checkbox.setChecked(False)
    assert not page.parent_column_name_edit.isEnabled()
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    assert not page.parent_column_name_edit.isEnabled()
    assert page.draft.to_dict("records") == [
        {"matched_item": "scan_T1.nii.gz"},
        {"matched_item": "scan_T2.nii.gz"},
    ]


def test_folder_pattern_controls_translate_without_losing_request_state(
    qtbot,
    tmp_path,
) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    language = get_or_create_language_controller()
    language.register_root(page)
    qtbot.mouseClick(page.folder_mode_button, Qt.LeftButton)
    qtbot.mouseClick(page.folder_match_button, Qt.LeftButton)
    page.folder_pattern_edit.setText("scan_*")
    page.folder_scope_combo.setCurrentIndex(
        page.folder_scope_combo.findData("all")
    )
    page.include_parent_column_checkbox.setChecked(False)

    language.set_language("en")
    try:
        assert page.folder_match_button.text() == "Pattern matching"
        assert page.folder_target_combo.itemText(0) == "Folder"
        assert page.folder_match_kind_combo.itemText(3) == "Wildcard"
        assert page.folder_scope_combo.currentText() == "All levels"
        assert page.folder_pattern_edit.text() == "scan_*"
        assert not page.include_parent_column_checkbox.isChecked()
        assert not page.parent_column_name_edit.isEnabled()
        presentation = [
            *(widget.text() for widget in page.findChildren(QLabel)),
            *(widget.text() for widget in page.findChildren(QAbstractButton)),
            *(
                combo.itemText(index)
                for combo in page.findChildren(QComboBox)
                for index in range(combo.count())
            ),
            *(
                widget.placeholderText()
                for widget in page.findChildren(QLineEdit)
            ),
        ]
        assert not {
            text
            for text in presentation
            if any("\u3400" <= char <= "\u9fff" for char in text)
        }
    finally:
        language.set_language("zh_CN")


def test_failed_folder_pattern_preserves_previous_import_draft(
    qtbot,
    tmp_path,
) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    root = _pattern_tree(tmp_path)
    previous = pd.DataFrame({"raw_id": ["KEEP001"]})
    page._install_draft(previous)
    qtbot.mouseClick(page.folder_mode_button, Qt.LeftButton)
    qtbot.mouseClick(page.folder_match_button, Qt.LeftButton)
    page.source_path_edit.setText(str(root))
    page.single_column_name.setText("matched_item")
    page.folder_target_combo.setCurrentIndex(
        page.folder_target_combo.findData("file")
    )
    page.folder_match_kind_combo.setCurrentIndex(
        page.folder_match_kind_combo.findData("regex")
    )
    page.folder_pattern_edit.setText("(")

    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)

    pd.testing.assert_frame_equal(page.draft, previous)
    assert "正则" in page.error_text


def test_import_draft_column_deletion_is_discoverable_and_never_writes_project_data(
    qtbot,
    tmp_path,
) -> None:
    page, configuration, current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {
                "easyqcid": ["NEW001", "NEW002"],
                "site": ["A", "B"],
                "path": ["/a/one.nii", "/b/two.nii"],
            }
        )
    )
    table_path = configuration.current_project.table_dir / "easyqc_all.csv"
    table_before = table_path.read_bytes()
    rating_path = (
        configuration.current_project.path
        / "RatingFiles"
        / "AnatQC"
        / "rater1"
        / "rating.json"
    )
    rating_path.parent.mkdir(parents=True)
    rating_path.write_bytes(b'{"easyqcid":"NEW001","score":"Good"}')
    rating_before = rating_path.read_bytes()

    assert page.delete_rows_button.text() == "删除行"
    assert page.delete_column_button.text() == "删除列"
    page.preview_table.clearSelection()
    assert page.delete_draft_columns(("site",))
    assert page.draft.columns.tolist() == ["easyqcid", "path"]

    page.preview_table.clearSelection()
    assert page.delete_draft_columns(("easyqcid",))
    assert page.draft.columns.tolist() == ["path"]
    assert "easyqcid" in page.stats_label.text()
    assert table_path.read_bytes() == table_before
    assert rating_path.read_bytes() == rating_before
    pd.testing.assert_frame_equal(configuration.subjects(), current)


def test_import_delete_controls_follow_busy_state_and_language(
    qtbot,
    tmp_path,
) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["NEW001"], "site": ["A"]}))
    language = get_or_create_language_controller()
    try:
        page.preview_table.clearSelection()
        assert page.delete_rows_button.isEnabled()
        assert page.delete_column_button.isEnabled()

        page._set_busy(True)
        assert not page.delete_rows_button.isEnabled()
        assert not page.delete_column_button.isEnabled()
        page._set_busy(False)

        language.set_language("en")
        language.localize_widget_tree(page)
        assert page.delete_rows_button.text() == "Delete rows"
        assert page.delete_column_button.text() == "Delete columns"
    finally:
        language.set_language("zh_CN")


def test_import_row_deletion_confirmation_names_scope_and_retained_ratings(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame({"easyqcid": ["NEW001", "NEW002"], "site": ["A", "B"]})
    )
    page.preview_table.clearSelection()
    prompts = []

    def cancel(_parent, title, text, _buttons, _default):
        prompts.append((title, text))
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", cancel)

    dialog = page.open_delete_rows_dialog()
    assert dialog is not None
    dialog.editor.set_expression(_site_filter("A"))
    qtbot.mouseClick(dialog.delete_button, Qt.LeftButton)
    assert page.draft["easyqcid"].tolist() == ["NEW001", "NEW002"]
    assert prompts
    assert prompts[0][0] == "确认删除"
    assert "1" in prompts[0][1]
    assert "评分记录" in prompts[0][1]


def test_import_write_modes_expose_contextual_conflict_policies(
    qtbot,
    tmp_path,
) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {"easyqcid": ["SUB001", "SUB003"], "site": ["changed", "C"]}
        )
    )

    assert page.write_mode_combo.currentData() == "merge_columns"
    assert [
        page.conflict_policy_combo.itemData(index)
        for index in range(page.conflict_policy_combo.count())
    ] == ["preserve", "update"]
    assert "重复列" in page.stats_label.text()

    page.write_mode_combo.setCurrentIndex(
        page.write_mode_combo.findData("append")
    )
    assert [
        page.conflict_policy_combo.itemData(index)
        for index in range(page.conflict_policy_combo.count())
    ] == ["deduplicate", "replace"]
    # The write settings stay on the page now that the rows have a window.
    assert page.write_details.isVisible()
    assert page.conflict_policy_combo.isVisible()

    page.write_mode_combo.setCurrentIndex(
        page.write_mode_combo.findData("replace")
    )
    assert page.current_import_policy() == ("replace", None)
    assert not page.conflict_policy_combo.isVisible()
    assert "替换" in page.stats_label.text()


def test_import_append_replace_and_full_replace_follow_selected_policy(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    _accept_questions(monkeypatch)
    page, configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {"easyqcid": ["SUB002", "SUB003"], "site": ["B2", "C"]}
        )
    )
    page.write_mode_combo.setCurrentIndex(
        page.write_mode_combo.findData("append")
    )
    page.conflict_policy_combo.setCurrentIndex(
        page.conflict_policy_combo.findData("replace")
    )

    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)
    assert configuration.subjects().to_dict("records") == [
        {"easyqcid": "SUB001", "site": "A"},
        {"easyqcid": "SUB002", "site": "B2"},
        {"easyqcid": "SUB003", "site": "C"},
    ]

    page._install_draft(
        pd.DataFrame({"easyqcid": ["NEW001"], "batch": ["X"]})
    )
    page.write_mode_combo.setCurrentIndex(
        page.write_mode_combo.findData("replace")
    )
    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)
    assert configuration.subjects().to_dict("records") == [
        {"easyqcid": "NEW001", "batch": "X"}
    ]


def _match_draft() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "subject_id": [" sub001", "SUB002", "new01", "new02", "NEW02", None],
            "site": ["A1", "B", "N1", "N2", "N3", "X"],
            "age": [20, 21, 22, 23, 24, 25],
        }
    )


def test_match_column_tags_filter_the_preview(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB001"], "site": ["A"]}))
    assert page.key_column_combo.currentData() == "easyqcid"

    page._install_draft(_match_draft())
    assert page.key_column_combo.currentIndex() == -1
    assert page.match_options() is None
    assert page.stats_label.text() == "请选择匹配列（对应 easyqcid）"
    assert all(button.isHidden() for button in page.match_buttons.values())

    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("subject_id"))
    assert [button.text() for button in page.match_buttons.values()] == [
        "匹配 2",
        "新条目 1",
        "编号重复 2",
        "编号为空 1",
    ]
    assert page.match_buttons["duplicate"].property("tone") == "warning"
    assert page.only_in_list_label.text() == "只在名单里 0"
    assert page.write_columns_button.text() == "写入的列：全部 2 列"
    assert page.stats_label.text() == "重复列 1 · 保留已有值 · 新增列 1"

    qtbot.mouseClick(page.match_buttons["duplicate"], Qt.LeftButton)
    assert page.match_buttons["duplicate"].isChecked()
    assert page.preview_model.rowCount() == 2
    assert page.draft_position_for_preview_row(1) == 4
    assert "编号重复" in page.status_label.text()
    qtbot.mouseClick(page.match_buttons["duplicate"], Qt.LeftButton)
    assert not page.match_buttons["duplicate"].isChecked()
    assert page.preview_model.rowCount() == 6

    page.case_checkbox.setChecked(False)
    assert page.match_buttons["matched"].text() == "匹配 1"
    assert page.match_buttons["duplicate"].text() == "编号重复 0"
    assert not page.match_buttons["duplicate"].isEnabled()
    assert page.only_in_list_label.text() == "只在名单里 1"
    assert "SUB001" in page.only_in_list_label.toolTip()

    page.write_mode_combo.setCurrentIndex(page.write_mode_combo.findData("append"))
    assert page.unmatched_combo.isHidden()
    page.write_mode_combo.setCurrentIndex(page.write_mode_combo.findData("merge_columns"))
    assert not page.unmatched_combo.isHidden()


def test_write_with_match_column_columns_and_ignored_rows(qtbot, tmp_path, monkeypatch) -> None:
    prompts = []

    def accept(_parent, title, text, *_args):
        prompts.append(text)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", accept)
    page, configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(_match_draft().iloc[:3])
    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    assert page.error_text == "请先选择匹配列：导入表中哪一列对应 easyqcid"
    assert not prompts

    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("subject_id"))
    page.conflict_policy_combo.setCurrentIndex(page.conflict_policy_combo.findData("update"))
    page.unmatched_combo.setCurrentIndex(page.unmatched_combo.findData("ignore"))
    assert not page.changes_button.isHidden()

    dialog = page.open_write_columns_dialog()
    assert [dialog.list_widget.item(i).text() for i in range(dialog.list_widget.count())] == [
        "site",
        "age",
    ]
    dialog.list_widget.item(1).setCheckState(Qt.CheckState.Unchecked)
    dialog.accept()
    assert page.write_columns_button.text() == "写入的列：1/2 列"
    assert page.match_options().columns == ("site",)

    changes = page.open_changes_dialog()
    assert changes.summary_label.text() == "共 1 处：site 1 处"
    assert changes.table.rowCount() == 1
    assert [changes.table.item(0, column).text() for column in range(4)] == [
        "SUB001",
        "site",
        "A",
        "A1",
    ]
    changes.reject()

    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)
    assert not page.error_text
    assert "将改动已有值 1 处：site 1 处" in prompts[-1]
    assert "例如 SUB001 的 site：A → A1" in prompts[-1]
    assert prompts[-1].endswith("是否继续？")
    assert configuration.subjects().to_dict("list") == {
        "easyqcid": ["SUB001", "SUB002"],
        "site": ["A1", "B"],
    }


def test_match_controls_are_translated(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(_match_draft())
    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("subject_id"))
    language = get_or_create_language_controller()
    language.register_root(page)
    try:
        language.set_language("en")
        assert page.match_buttons["matched"].text() == "Matched 2"
        assert page.only_in_list_label.text() == "Only in list 0"
        assert page.write_columns_button.text() == "Columns written: all 2"
        assert page.case_checkbox.text() == "Ignore case"
        assert page.unmatched_combo.itemText(1) == "Ignore"
        assert page.stats_label.text() == "Shared columns 1 · Keep existing values · new columns 1"
    finally:
        language.set_language("zh_CN")


def _read_csv_draft(page, qtbot, tmp_path, frame: pd.DataFrame, name: str = "big.csv"):
    source = tmp_path / name
    frame.to_csv(source, index=False)
    qtbot.mouseClick(page.file_mode_button, Qt.LeftButton)
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    return source


def test_settings_stay_on_the_page_and_rows_open_in_the_draft_window(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    rows = 1_300
    frame = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:05d}" for index in range(rows)],
            "site": ["A" if index % 2 else "B" for index in range(rows)],
        }
    )
    # Before reading: source, an empty draft card, write settings, the dock.
    assert page.source_panel.isVisible()
    assert page.write_details.isVisible()
    assert page.apply_button.isVisible()
    assert not page.open_window_button.isEnabled()
    assert page.open_preview_window() is None
    assert "读取并预览" in page.draft_summary_label.text()
    for name in ("source_summary_bar", "write_settings_button", "collapse_source_button"):
        assert not hasattr(page, name)

    _read_csv_draft(page, qtbot, tmp_path, frame)

    # Reading opens the draft window: every row, with the tidy-up tools.
    window = page.preview_window
    assert window.isVisible() and not window.isModal()
    assert window.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
    assert window.isAncestorOf(page.preview_table)
    assert window.isAncestorOf(page.derive_button)
    assert window.windowTitle() == "导入草稿 — big.csv"
    for name in ("previous_button", "next_button", "preview_range_label"):
        assert not hasattr(page, name)
    assert page.preview_model.rowCount() == rows
    model = page.preview_model
    assert model.data(model.index(rows - 1, 0)) == "SUB01299"
    assert page.draft_position_for_preview_row(rows - 1) == rows - 1
    assert page.preview_count_label.text() == "共 1,300 行"

    # The page keeps the settings and a short account of the draft.
    assert page.source_panel.isVisible()
    assert page.draft_summary_label.text() == "来源：big.csv · 1,300 行 × 2 列"
    assert page.draft_steps_label.text().startswith("还没有整理")
    assert page.match_summary_label.text() == "匹配 0 · 新条目 1,300"
    window.close()
    qtbot.mouseClick(page.open_window_button, Qt.LeftButton)
    assert window.isVisible()

    # A filter narrows the count; clearing the draft closes the window.
    page.preview_search.setText("SUB0000")
    assert page.run_preview_search()
    _wait(page, qtbot)
    assert page.preview_model.rowCount() == 10
    assert page.preview_count_label.text() == "显示 10 / 1,300 行"
    page.clear_draft()
    assert not window.isVisible()
    assert page.preview_count_label.text() == ""


def test_draft_card_lists_the_tidy_up_steps(qtbot, tmp_path, monkeypatch) -> None:
    _accept_questions(monkeypatch)
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB003", "SUB004"], "site": ["C", "D"]}))
    page.open_preview_window()
    page._insert_blank_row_after_current()
    text = page.draft_steps_label.text()
    assert text.startswith("已做的整理（1 步）：1. ")
    assert len(page.journal_steps) == 1


def test_duplicate_keys_are_flagged_on_the_folded_write_bar(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    frame = pd.DataFrame({"easyqcid": ["SUB001", "sub001", "SUB009", None], "site": ["x", "y", "z", "w"]})
    _read_csv_draft(page, qtbot, tmp_path, frame, "dupes.csv")

    text = page.match_summary_label.text()
    assert "编号重复 2" in text and "编号为空 1" in text
    assert page.match_summary_label.property("tone") == "warning"


def test_match_tag_opens_the_draft_window_on_those_rows(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB001", "SUB009"], "site": ["x", "y"]}))
    assert not page.preview_window.isVisible()

    assert page.show_match_rows("new")
    assert page.preview_window.isVisible()
    assert page.preview_model.rowCount() == 1


def test_commit_dock_lights_up_only_while_a_draft_waits(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    assert page.dock.property("state") == "idle"

    page._install_draft(pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}))
    page.open_preview_window()
    assert page.dock.property("state") == "ready"
    assert not page.preview_empty_state.isVisible()
    # Untouched views read as plain labels, not a row of zero counts.
    assert page.filter_button.text() == "筛选"
    assert page.columns_button.text() == "列显示"

    page.clear_draft()
    assert page.dock.property("state") == "idle"
    assert not page.preview_window.isVisible()


def test_preview_columns_fit_their_content_and_keep_dragged_widths(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {
                "easyqcid": ["CCNPPEK0001_01_rest01", "CCNPPEK0001_01_rest02"],
                "n": [1, 2],
                "site": ["A", "B"],  # the last column stretches to the edge
            }
        )
    )
    table = page.preview_table
    long_text = table.fontMetrics().horizontalAdvance("CCNPPEK0001_01_rest01")
    assert table.columnWidth(0) > long_text
    assert table.columnWidth(1) < table.columnWidth(0)

    table.setColumnWidth(0, 90)
    page.preview_search.setText("rest01")
    assert page.run_preview_search()
    _wait(page, qtbot)
    assert table.columnWidth(0) == 90
