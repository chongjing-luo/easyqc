from __future__ import annotations

from dataclasses import replace
import threading
from threading import Event

import pandas as pd
import pytest
from PySide6.QtCore import QCoreApplication, QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
)

import gui_qt.qc_list_import_page as import_page
from core.configuration_service import ConfigurationService
from core.event_bus import EventType
from core.project_service import ProjectService
from core.subject_import import SubjectImportError, match_import
from core.table_service import TableService
from core.table_transform import TableTransformEngine
from core.table_view_service import TableViewError, TableViewService
from gui_qt.i18n import get_or_create_language_controller
from models.qcmodule import QCModule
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
    # Reading, searching and writing are followed by a background match
    # recalculation; wait for that too, so what is shown is up to date.
    qtbot.waitUntil(
        lambda: not page.task_controller.busy and not page._match_stale,
        timeout=3000,
    )


def _blocking_match(monkeypatch, *, blocks: int):
    """Hold the next ``blocks`` match recalculations on the worker until the
    test releases them; returns (started, release, seen) event lists."""

    def delayed(draft, current_ids, options, *, list_table=None):
        index = len(seen)
        seen.append(draft)
        if index < blocks:
            started[index].set()
            release[index].wait(2)
        return match_import(draft, current_ids, options, list_table=list_table)

    seen = []
    started = [Event() for _ in range(blocks)]
    release = [Event() for _ in range(blocks)]
    monkeypatch.setattr(import_page, "match_import", delayed)
    return started, release, seen


def _match_texts(page) -> dict[str, str]:
    return {key: button.text() for key, button in page.match_buttons.items()}


def _site_filter(*values: str, column: str = "site") -> FilterExpression:
    return FilterExpression(
        groups=(
            FilterGroup(
                group_id="delete-sites",
                join="any",
                conditions=tuple(
                    FilterCondition(
                        column,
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


def _wait_tag(page, qtbot) -> None:
    # A match tag narrows the preview on the tag's own worker.
    qtbot.waitUntil(lambda: not page.tag_controller.busy, timeout=3000)


def _watch_preview_builds(monkeypatch, *, holds=None):
    """Watch ``_prepare_import_preview`` and ``TableViewService``. A build on
    the GUI thread is recorded in ``work``: it copies the whole table and
    builds the service there. A build on a worker is held until ``release``
    is set when ``holds(frame, keep_draft)`` says so (default: every one);
    ``started`` is set once one is waiting. Returns (work, started, release)."""

    real_build = import_page.QtQcListImportPage._prepare_import_preview
    real_init = import_page.TableViewService.__init__
    gui_thread = threading.get_ident()
    work: list[str] = []
    started, release = Event(), Event()

    def watched_build(frame, *, keep_draft, draft_positions=None):
        if threading.get_ident() == gui_thread:
            work.append("prepare")
        elif holds is None or holds(frame, keep_draft):
            started.set()
            release.wait(2)
        return real_build(
            frame, keep_draft=keep_draft, draft_positions=draft_positions
        )

    def watched_init(service, source, *args, **kwargs):
        if threading.get_ident() == gui_thread:
            work.append("service")
        return real_init(service, source, *args, **kwargs)

    monkeypatch.setattr(
        import_page.QtQcListImportPage,
        "_prepare_import_preview",
        staticmethod(watched_build),
    )
    monkeypatch.setattr(import_page.TableViewService, "__init__", watched_init)
    return work, started, release


def _count_profiling(monkeypatch) -> list[int]:
    """Count the ``nunique`` calls made on the GUI thread: one per column
    when a service computes its profiles there."""

    gui_thread = threading.get_ident()
    calls: list[int] = []
    real_nunique = pd.Series.nunique

    def counting(self, *args, **kwargs):
        if threading.get_ident() == gui_thread:
            calls.append(1)
        return real_nunique(self, *args, **kwargs)

    monkeypatch.setattr(pd.Series, "nunique", counting)
    return calls


def _three_site_rows(qtbot, tmp_path):
    """A page whose draft has three rows, with its match calculated."""

    page, configuration, current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame({"easyqcid": ["N1", "N2", "N3"], "site": ["A", "B", "A"]})
    )
    _wait(page, qtbot)
    return page, configuration, current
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
    _wait(page, qtbot)  # the rows are deleted on the worker
    assert page.draft["easyqcid"].tolist() == ["ROW_A", "ROW_B", "ROW_C"]

    assert page.apply_preview_sort((SortRule("site", ascending=False),))
    assert page.draft_position_for_preview_row(0) == 2
    assert page.draft_position_for_preview_row(2) == 0
    page.preview_table.clearSelection()
    assert page.delete_draft_rows_by_filter(_site_filter("A", "C"))
    _wait(page, qtbot)  # the rows are deleted on the worker
    assert page.draft["easyqcid"].tolist() == ["ROW_B"]
    assert page.draft.columns.tolist() == ["easyqcid", "site"]

    assert page.insert_blank_draft_row(after_position=0)
    _wait(page, qtbot)  # the row is inserted on the worker
    assert page.draft.columns.tolist() == ["easyqcid", "site"]
    assert len(page.draft) == 2
    assert pd.isna(page.draft.iloc[1]["easyqcid"])
    assert page.insert_blank_draft_row(after_position=None)
    _wait(page, qtbot)  # the row is inserted on the worker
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

    _wait(page, qtbot)  # the rows are deleted on the worker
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
    _wait(page, qtbot)  # the mode change asked for a new match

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
    _wait(page, qtbot)  # the mode change asked for a new match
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
    _wait(page, qtbot)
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
    _wait(page, qtbot)
    language = get_or_create_language_controller()
    try:
        language.set_language("en")
        assert "new columns 1" in page.stats_label.text()
        confirmation = page._import_confirmation_text("append", "replace")
        assert "omitted columns" in confirmation and "including blanks" in confirmation
        assert "同名列" not in confirmation and "替换" not in confirmation
        language.set_language("zh_CN")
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
    _wait(page, qtbot)  # the new column asked for a new match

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
    _wait(page, qtbot)  # the column is deleted on the worker
    assert page.draft.columns.tolist() == ["easyqcid", "path"]

    page.preview_table.clearSelection()
    assert page.delete_draft_columns(("easyqcid",))
    _wait(page, qtbot)  # the column is deleted on the worker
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
    _wait(page, qtbot)  # not while the recalculation is on the worker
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
    _wait(page, qtbot)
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
    _wait(page, qtbot)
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
    _wait(page, qtbot)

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
    _wait(page, qtbot)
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
    _wait(page, qtbot)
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
    _wait_tag(page, qtbot)
    assert page.match_buttons["duplicate"].isChecked()
    assert page.preview_model.rowCount() == 2
    assert page.draft_position_for_preview_row(1) == 4
    assert "编号重复" in page.status_label.text()
    qtbot.mouseClick(page.match_buttons["duplicate"], Qt.LeftButton)
    _wait_tag(page, qtbot)
    assert not page.match_buttons["duplicate"].isChecked()
    assert page.preview_model.rowCount() == 6

    page.case_checkbox.setChecked(False)
    _wait(page, qtbot)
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
    _wait(page, qtbot)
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
    _wait(page, qtbot)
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


def _scan_page(qtbot, tmp_path):
    """A list with several scans per subject, for matching by other columns."""

    page, configuration, _current = _page(qtbot, tmp_path)
    scans = pd.DataFrame(
        {
            "easyqcid": ["s1_a", "s1_b", "s2_a", "s3_a"],
            "subject": ["S1", "S1", "S2", "S3"],
            "session": [1, 2, 1, 1],
        }
    )
    configuration.replace_subjects(scans)
    page.refresh_current(configuration.subjects())
    return page, configuration


def test_merge_by_list_columns_like_a_left_join(qtbot, tmp_path, monkeypatch) -> None:
    prompts = []

    def accept(_parent, _title, text, *_args):
        prompts.append(text)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", accept)
    page, configuration = _scan_page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"sub": ["s1", "S2", "S9"], "age": [20, 30, 40]}))
    assert page.write_mode_combo.currentData() == "merge_columns"
    assert page.write_mode_combo.currentText() == "合并列"
    assert page.list_key_combo.isVisible() and page.add_key_pair_button.isVisible()
    assert [page.list_key_combo.itemData(i) for i in range(page.list_key_combo.count())] == [
        "easyqcid",
        "subject",
        "session",
    ]
    assert page.list_key_combo.currentData() == "easyqcid"
    assert page.join_note_label.isHidden() and not page.unmatched_combo.isHidden()

    page.list_key_combo.setCurrentIndex(page.list_key_combo.findData("subject"))
    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("sub"))
    _wait(page, qtbot)
    options = page.match_options()
    assert options.join == (("subject", "sub"),)
    assert not page.join_note_label.isHidden() and page.unmatched_combo.isHidden()
    assert [button.text() for button in page.match_buttons.values()] == [
        "对上 2",
        "没对上 1",
        "匹配值重复 0",
        "匹配值为空 0",
    ]
    assert page.only_in_list_label.text() == "名单中没对上 1"
    assert "s3_a" in page.only_in_list_label.toolTip()
    assert page.match_summary_label.text() == "对上 2 行，写入名单 3 行 · 跳过 1 行"
    # The imported key column is not written.
    assert page.write_columns_button.text() == "写入的列：全部 1 列"

    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)
    assert not page.error_text
    assert "匹配：subject = sub（名单列 = 导入表列）。" in prompts[-1]
    assert "没对上或匹配值为空的 1 行不写入。" in prompts[-1]
    result = configuration.subjects()
    assert result["age"].tolist()[:3] == [20, 20, 30]
    assert pd.isna(result["age"].tolist()[3])

    language = get_or_create_language_controller()
    language.register_root(page)
    try:
        language.set_language("en")
        assert page.write_mode_combo.currentText() == "Merge columns"
        assert page.add_key_pair_button.text() == "Add match column"
        assert page.join_note_label.text().startswith("Matching by other list columns")
        assert page.list_key_combo.currentText() == "subject"
    finally:
        language.set_language("zh_CN")


def test_several_match_pairs_and_repeated_keys(qtbot, tmp_path) -> None:
    page, configuration = _scan_page(qtbot, tmp_path)
    before = configuration.subjects()
    page._install_draft(
        pd.DataFrame(
            {"Subject": ["S1", "S1", "S1", "S2"], "session": [1, 2, 2, 1], "fd": [0.1, 0.2, 0.3, 0.4]}
        )
    )
    # Picking a list column picks the imported column of the same name.
    page.list_key_combo.setCurrentIndex(page.list_key_combo.findData("subject"))
    assert page.key_column_combo.currentData() == "Subject"
    row = page.add_key_pair()
    assert (row.list_combo.currentData(), row.draft_combo.currentData()) == ("session", "session")
    assert page.match_options().join == (("subject", "Subject"), ("session", "session"))
    _wait(page, qtbot)
    assert page.match_buttons["duplicate"].text() == "匹配值重复 2"
    assert page.match_buttons["duplicate"].property("tone") == "warning"
    assert "匹配值重复" in page.stats_label.text() and "S1 + 2" in page.stats_label.text()
    assert page.write_columns_button.text() == "写入的列：全部 1 列"
    qtbot.mouseClick(page.apply_button, Qt.LeftButton)
    _wait(page, qtbot)
    assert "匹配值重复" in page.error_text
    pd.testing.assert_frame_equal(configuration.subjects(), before)

    row.draft_combo.setCurrentIndex(-1)
    assert page.match_options() is None
    assert page.stats_label.text() == "请选好每一对匹配列：左边是质控总名单的列，右边是导入表的列"
    row.draft_combo.setCurrentIndex(row.draft_combo.findData("Subject"))
    assert page.stats_label.text() == "匹配列重复：Subject"

    # Appending or replacing needs the easyqcid column only.
    page.write_mode_combo.setCurrentIndex(page.write_mode_combo.findData("append"))
    assert page.list_key_combo.isHidden() and page.add_key_pair_button.isHidden()
    assert row.list_combo.isHidden() and row.remove_button.isHidden()
    assert page.join_note_label.isHidden()
    assert page.match_options().key_column == "Subject"
    page.write_mode_combo.setCurrentIndex(page.write_mode_combo.findData("merge_columns"))
    assert not row.list_combo.isHidden()

    qtbot.mouseClick(row.remove_button, Qt.LeftButton)
    assert page.key_pair_rows == []
    assert page.match_options().join == (("subject", "Subject"),)
    _wait(page, qtbot)
    assert page.match_buttons["duplicate"].text() == "匹配值重复 3"
    page.list_key_combo.setCurrentIndex(page.list_key_combo.findData("easyqcid"))
    assert page.match_options().join == ()
    assert page.join_note_label.isHidden()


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
    _wait(page, qtbot)  # the row is inserted on the worker
    text = page.draft_steps_label.text()
    assert text.startswith("已做的整理（1 步）：1. ")
    assert len(page.draft_steps) == 1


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
    _wait(page, qtbot)
    assert not page.preview_window.isVisible()

    assert page.show_match_rows("new")
    assert page.preview_window.isVisible()
    _wait_tag(page, qtbot)  # the tag's rows are prepared on the worker
    assert page.preview_model.rowCount() == 1


def test_match_setting_change_returns_before_the_match_is_recalculated(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(_match_draft())
    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("subject_id"))
    _wait(page, qtbot)
    before = _match_texts(page)
    assert before == {
        "matched": "匹配 2",
        "new": "新条目 1",
        "duplicate": "编号重复 2",
        "blank": "编号为空 1",
    }
    summary_before = page.match_summary_label.text()
    assert page.apply_button.isEnabled()

    started, release, _seen = _blocking_match(monkeypatch, blocks=1)

    # Unticking "ignore case": the slot returns while the worker still
    # holds the recalculation.
    page.case_checkbox.setChecked(False)

    assert page._match_stale
    # The last counts stay; only the actions that act on the match wait.
    assert _match_texts(page) == before
    assert page.match_summary_label.text() == summary_before
    assert page.stats_label.text() == "正在计算匹配…"
    assert not page.apply_button.isEnabled()
    assert not page.changes_button.isEnabled()
    assert all(not button.isEnabled() for button in page.match_buttons.values())
    assert page.case_checkbox.isEnabled() and page.key_column_combo.isEnabled()
    assert page.show_match_rows("new") is False

    qtbot.waitUntil(started[0].is_set, timeout=2000)
    assert not page.apply_button.isEnabled()
    release[0].set()
    _wait(page, qtbot)

    # What the synchronous calculation used to show at once.
    assert _match_texts(page) == {
        "matched": "匹配 1",
        "new": "新条目 4",
        "duplicate": "编号重复 0",
        "blank": "编号为空 1",
    }
    assert page.match_summary_label.text() == "匹配 1 · 新条目 4 · 编号为空 1"
    assert page.only_in_list_label.text() == "只在名单里 1"
    assert page.stats_label.text() == "重复列 1 · 保留已有值 · 新增列 1"
    assert page.apply_button.isEnabled()
    assert page.match_buttons["matched"].isEnabled()
    assert not page.match_buttons["duplicate"].isEnabled()
    assert not page._match_stale


def test_switching_language_redraws_the_tags_without_recalculating(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    calls = []

    def counting(*args, **kwargs):
        calls.append(1)
        return match_import(*args, **kwargs)

    monkeypatch.setattr(import_page, "match_import", counting)
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(_match_draft())  # no match column chosen yet: no match
    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("subject_id"))
    _wait(page, qtbot)
    assert len(calls) == 1

    language = get_or_create_language_controller()
    language.register_root(page)
    try:
        language.set_language("en")
        assert _match_texts(page) == {
            "matched": "Matched 2",
            "new": "New 1",
            "duplicate": "Duplicate IDs 2",
            "blank": "Blank IDs 1",
        }
        assert page.match_summary_label.text() == "Matched 2 · new 1 · Duplicate IDs 2 · Blank IDs 1"
        assert page.only_in_list_label.text() == "Only in list 0"
        assert page.stats_label.text() == (
            "Shared columns 1 · Keep existing values · new columns 1"
        )
        # Longer than the debounce: nothing was queued either.
        qtbot.wait(400)
        assert len(calls) == 1
        assert page.apply_button.isEnabled()
    finally:
        language.set_language("zh_CN")
    assert page.match_buttons["matched"].text() == "匹配 2"
    qtbot.wait(400)
    assert len(calls) == 1


def test_rapid_match_setting_changes_debounce_into_one_background_match(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    calls = []

    def counting(*args, **kwargs):
        calls.append(1)
        return match_import(*args, **kwargs)

    monkeypatch.setattr(import_page, "match_import", counting)
    page, _configuration, current = _page(qtbot, tmp_path)
    # The window must not run out between the three changes, however slow the
    # machine is (the full matrix failed here under a load of 300): it is
    # ended by hand below.
    page._match_timer.setInterval(60_000)
    page._install_draft(_match_draft())

    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("subject_id"))
    QCoreApplication.processEvents()  # the changes arrive one loop turn apart
    page.case_checkbox.setChecked(False)
    QCoreApplication.processEvents()
    page.conflict_policy_combo.setCurrentIndex(
        page.conflict_policy_combo.findData("update")
    )

    assert calls == []  # inside the debounce window nothing is computed yet
    assert not page.task_controller.busy
    assert page.apply_button.isEnabled() is False
    # QTimer restarts an active timer with its new interval: the window is over.
    page._match_timer.setInterval(0)
    _wait(page, qtbot)

    assert len(calls) == 1
    assert page.match_options() == import_page.ImportMatchOptions(
        key_column="subject_id",
        trim=True,
        ignore_case=False,
    )
    assert page._match == match_import(
        page.draft,
        current["easyqcid"].astype(str).tolist(),
        page.match_options(),
        list_table=current,
    )
    assert _match_texts(page) == {
        "matched": "匹配 1",
        "new": "新条目 4",
        "duplicate": "编号重复 0",
        "blank": "编号为空 1",
    }
    assert page.stats_label.text() == "重复列 1 · 用导入值更新 · 新增列 1"
    assert page.apply_button.isEnabled()


def test_write_is_refused_while_the_match_is_being_recalculated(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    prompts = []
    writes = []

    def accept(*_args, **_kwargs):
        prompts.append(1)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", accept)
    page, configuration, current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}))
    _wait(page, qtbot)
    table_path = configuration.current_project.table_dir / "easyqc_all.csv"
    before_bytes = table_path.read_bytes()
    real_import = configuration.import_subjects
    monkeypatch.setattr(
        configuration,
        "import_subjects",
        lambda *args, **kwargs: writes.append(1) or real_import(*args, **kwargs),
    )
    started, release, _seen = _blocking_match(monkeypatch, blocks=1)

    page.case_checkbox.setChecked(False)
    # Still debouncing, then computing on the worker: either way the write
    # must not run on the counts of the previous settings.
    assert page.apply_draft() is False
    qtbot.waitUntil(started[0].is_set, timeout=2000)
    assert page.apply_draft() is False
    assert prompts == []
    assert writes == []
    assert page.error_text and "匹配" in page.error_text
    assert page.draft["easyqcid"].tolist() == ["SUB003"]
    assert table_path.read_bytes() == before_bytes
    pd.testing.assert_frame_equal(configuration.subjects(), current)

    release[0].set()
    _wait(page, qtbot)
    # The up-to-date match arrived: the "wait" error is gone, writing works.
    assert not page.error_text
    assert page.apply_button.isEnabled()
    assert page.apply_draft() is True
    _wait(page, qtbot)
    # The write went through once the match was up to date.
    assert writes == [1]
    assert configuration.subjects()["easyqcid"].tolist() == [
        "SUB001",
        "SUB002",
        "SUB003",
    ]
    assert not page.error_text


def test_write_is_refused_when_the_list_changes_behind_the_confirmation(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, configuration, current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}))
    _wait(page, qtbot)
    table_path = configuration.current_project.table_dir / "easyqc_all.csv"
    before_bytes = table_path.read_bytes()

    def agree_while_the_list_refreshes(*_args, **_kwargs):
        page.refresh_current(current)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", agree_while_the_list_refreshes)
    assert page.apply_draft() is False
    assert page.error_text and "匹配" in page.error_text
    assert table_path.read_bytes() == before_bytes
    pd.testing.assert_frame_equal(configuration.subjects(), current)


@pytest.mark.parametrize("replaced_during_run", [False, True])
def test_match_result_of_a_replaced_draft_is_discarded(
    qtbot,
    tmp_path,
    monkeypatch,
    replaced_during_run,
) -> None:
    """The old result arrives either before the new draft's recalculation is
    submitted (the page drops it) or after (the controller drops it)."""

    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.No)
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame({"easyqcid": [" sub001", "SUB002"], "site": ["x", "y"]})
    )
    _wait(page, qtbot)
    assert _match_texts(page)["matched"] == "匹配 2"
    started, release, seen = _blocking_match(monkeypatch, blocks=2)

    page.case_checkbox.setChecked(False)  # would make it "匹配 1"
    qtbot.waitUntil(started[0].is_set, timeout=2000)

    newer = pd.DataFrame({"easyqcid": ["SUB009", "SUB010"], "site": ["x", "y"]})
    page._install_draft(newer)  # another file was read
    assert page.apply_draft() is False
    if replaced_during_run:
        # Long enough for the debounce to submit the new draft's
        # recalculation, which replaces the running one.
        qtbot.wait(300)
        assert page.task_controller.busy

    release[0].set()
    qtbot.waitUntil(started[1].is_set, timeout=2000)
    # The old draft's result has arrived and must not have been adopted:
    # "匹配 2" is what the page showed before, not "匹配 1".
    assert [frame["easyqcid"].tolist() for frame in seen[:2]] == [
        [" sub001", "SUB002"],
        ["SUB009", "SUB010"],
    ]
    assert page._match_stale
    assert _match_texts(page)["matched"] == "匹配 2"
    assert page.stats_label.text() == "正在计算匹配…"
    assert page.apply_draft() is False

    release[1].set()
    _wait(page, qtbot)
    assert _match_texts(page) == {
        "matched": "匹配 0",
        "new": "新条目 2",
        "duplicate": "编号重复 0",
        "blank": "编号为空 0",
    }
    assert page.apply_button.isEnabled()


@pytest.mark.parametrize("replaced_during_run", [False, True])
def test_match_result_of_superseded_settings_is_discarded(
    qtbot,
    tmp_path,
    monkeypatch,
    replaced_during_run,
) -> None:
    """Unticking and re-ticking "ignore case": the unticked result arrives
    late and must not show up."""

    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.No)
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(_match_draft())
    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("subject_id"))
    _wait(page, qtbot)
    assert _match_texts(page)["matched"] == "匹配 2"
    started, release, seen = _blocking_match(monkeypatch, blocks=2)

    page.case_checkbox.setChecked(False)  # would make it "匹配 1"
    qtbot.waitUntil(started[0].is_set, timeout=2000)
    page.case_checkbox.setChecked(True)  # the last setting wins
    if replaced_during_run:
        qtbot.wait(300)  # the debounce submits the recalculation for it
        assert page.task_controller.busy
    release[0].set()
    qtbot.waitUntil(started[1].is_set, timeout=2000)

    assert len(seen) == 2
    assert page._match_stale
    assert _match_texts(page)["matched"] == "匹配 2"  # what it showed before
    assert page.stats_label.text() == "正在计算匹配…"
    assert page.apply_draft() is False

    release[1].set()
    _wait(page, qtbot)
    assert page.match_options().ignore_case is True
    assert _match_texts(page) == {
        "matched": "匹配 2",
        "new": "新条目 1",
        "duplicate": "编号重复 2",
        "blank": "编号为空 1",
    }
    assert page.apply_button.isEnabled()


def test_background_match_does_not_block_reading_searching_or_tidying(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}))
    _wait(page, qtbot)
    started, release, _seen = _blocking_match(monkeypatch, blocks=3)

    def idle() -> None:
        # The read/search/rename task on the controller, not the match.
        qtbot.waitUntil(lambda: not page.task_controller.busy)

    page.case_checkbox.setChecked(False)
    qtbot.waitUntil(started[0].is_set, timeout=2000)
    assert page.task_controller.busy
    # The match is being recalculated; the rest of the page stays usable.
    assert page.read_preview_button.isEnabled()
    assert page.preview_search.isEnabled()
    assert page.rename_column_button.isEnabled()

    # Tidying the draft goes through and asks for a new match.
    assert page.insert_blank_draft_row(after_position=None)
    release[0].set()
    qtbot.waitUntil(started[1].is_set, timeout=2000)

    # A search replaces the running recalculation instead of being refused.
    page.preview_search.setText("SUB003")
    assert page.run_preview_search() is True
    release[1].set()
    idle()
    assert page.preview_model.rowCount() == 1
    assert page._match_stale
    qtbot.waitUntil(started[2].is_set, timeout=2000)

    # So does a rename.
    dialog = page.open_rename_column_dialog()
    assert dialog is not None
    dialog.name_edit.setText("session")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    release[2].set()
    idle()
    assert page.draft.columns.tolist() == ["session", "site"]
    assert page.rename_column_dialog is None  # it closed: nothing failed
    assert not page.error_text

    # And a read, with nothing blocked any more.
    source = tmp_path / "next.csv"
    pd.DataFrame({"easyqcid": ["SUB004", "SUB005"]}).to_csv(source, index=False)
    page.source_path_edit.setText(str(source))
    assert page.read_preview() is True
    _wait(page, qtbot)
    assert page.draft["easyqcid"].tolist() == ["SUB004", "SUB005"]
    assert not page.error_text
    assert _match_texts(page) == {
        "matched": "匹配 0",
        "new": "新条目 2",
        "duplicate": "编号重复 0",
        "blank": "编号为空 0",
    }
    assert page.apply_button.isEnabled()


@pytest.mark.parametrize("running", ["read", "search"])
def test_match_recalculation_waits_for_a_running_task(
    qtbot,
    tmp_path,
    monkeypatch,
    running,
) -> None:
    """The list changes while a task holds the worker: the recalculation is
    neither submitted nor refused with an error, and runs once the task ends.
    A search installs no new draft, so nothing but the end of the task asks
    for it again."""

    page, configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}))
    _wait(page, qtbot)
    source = tmp_path / "slow.csv"
    pd.DataFrame({"easyqcid": ["SUB003"]}).to_csv(source, index=False)
    started, release = Event(), Event()

    if running == "read":
        real_reader = configuration.draft_from_file

        def delayed_reader(path, single_column_name=None):
            started.set()
            release.wait(2)
            return real_reader(path, single_column_name)

        monkeypatch.setattr(configuration, "draft_from_file", delayed_reader)
    else:
        real_prepare = import_page.QtQcListImportPage._prepare_import_preview

        def delayed_prepare(frame, *, keep_draft, draft_positions=None):
            started.set()
            release.wait(2)
            return real_prepare(
                frame, keep_draft=keep_draft, draft_positions=draft_positions
            )

        monkeypatch.setattr(
            import_page.QtQcListImportPage,
            "_prepare_import_preview",
            staticmethod(delayed_prepare),
        )
    calls = []
    real_match = import_page.match_import

    def counting(*args, **kwargs):
        calls.append(1)
        return real_match(*args, **kwargs)

    monkeypatch.setattr(import_page, "match_import", counting)
    if running == "read":
        page.source_path_edit.setText(str(source))
        qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    else:
        page.preview_search.setText("SUB")
        assert page.run_preview_search() is True
    qtbot.waitUntil(started.is_set, timeout=2000)

    # The list changes while the task is running.
    configuration.replace_subjects(pd.DataFrame({"easyqcid": ["SUB001", "SUB009"]}))
    page.refresh_current(configuration.subjects())
    qtbot.wait(300)  # past the debounce
    assert calls == []
    assert not page.error_text
    assert page.task_controller.busy
    assert not page.read_preview_button.isEnabled()

    release.set()
    _wait(page, qtbot)
    assert page.draft["easyqcid"].tolist() == ["SUB003"]
    assert len(calls) == 1
    assert _match_texts(page) == {
        "matched": "匹配 0",
        "new": "新条目 1",
        "duplicate": "编号重复 0",
        "blank": "编号为空 0",
    }
    assert page.apply_button.isEnabled()


@pytest.mark.parametrize("replaced_during_run", [False, True])
def test_match_error_of_a_replaced_draft_is_discarded(
    qtbot,
    tmp_path,
    monkeypatch,
    replaced_during_run,
) -> None:
    """A late failure belongs to the draft it was computed for, like a late
    result: it is dropped by the page when it arrives before the new draft's
    recalculation is submitted, and by the controller when it arrives after."""

    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.No)
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}))
    _wait(page, qtbot)
    started, release = [Event(), Event()], [Event(), Event()]
    seen = []

    def delayed(draft, current_ids, options, *, list_table=None):
        index = len(seen)
        seen.append(draft)
        if index < 2:
            started[index].set()
            release[index].wait(2)
        if index == 0:
            raise SubjectImportError("合成匹配失败")  # the old draft's match
        return match_import(draft, current_ids, options, list_table=list_table)

    monkeypatch.setattr(import_page, "match_import", delayed)
    page.case_checkbox.setChecked(False)
    qtbot.waitUntil(started[0].is_set, timeout=2000)

    page._install_draft(pd.DataFrame({"easyqcid": ["SUB004"], "site": ["D"]}))
    if replaced_during_run:
        qtbot.wait(300)  # the debounce submits the new draft's recalculation
        assert page.task_controller.busy
    release[0].set()
    qtbot.waitUntil(started[1].is_set, timeout=2000)

    # The old draft's failure has arrived: still waiting, not "failed".
    assert [frame["easyqcid"].tolist() for frame in seen[:2]] == [
        ["SUB003"],
        ["SUB004"],
    ]
    assert page._match_stale
    assert page.stats_label.text() == "正在计算匹配…"
    assert not page.error_text
    assert page.apply_draft() is False

    release[1].set()
    _wait(page, qtbot)
    assert _match_texts(page) == {
        "matched": "匹配 0",
        "new": "新条目 1",
        "duplicate": "编号重复 0",
        "blank": "编号为空 0",
    }
    assert page.apply_button.isEnabled()


@pytest.mark.parametrize("error", [SubjectImportError("合成匹配失败"), RuntimeError("合成匹配失败")])
def test_failed_match_is_shown_and_does_not_leave_the_page_waiting(
    qtbot,
    tmp_path,
    monkeypatch,
    error,
) -> None:
    def failing(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(import_page, "match_import", failing)
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(_match_draft())

    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("subject_id"))
    _wait(page, qtbot)

    assert page.stats_label.text() == "合成匹配失败"
    assert all(button.isHidden() for button in page.match_buttons.values())
    assert not page._match_stale
    qtbot.wait(300)
    assert page.stats_label.text() == "合成匹配失败"
    # "Cannot match with these options" is said on the write bar, as before;
    # anything else is an error too.
    assert bool(page.error_text) is (type(error) is not SubjectImportError)


def test_changing_the_write_mode_recalculates_the_match(
    qtbot,
    tmp_path,
) -> None:
    """Merging matches by the chosen list column; appending by easyqcid."""

    page, _configuration = _scan_page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"sub": ["s1", "S2", "s9"], "age": [20, 30, 40]}))
    page.list_key_combo.setCurrentIndex(page.list_key_combo.findData("subject"))
    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("sub"))
    _wait(page, qtbot)
    assert _match_texts(page) == {
        "matched": "对上 2",
        "new": "没对上 1",
        "duplicate": "匹配值重复 0",
        "blank": "匹配值为空 0",
    }

    page.write_mode_combo.setCurrentIndex(page.write_mode_combo.findData("append"))
    _wait(page, qtbot)
    assert page.match_options().key_column == "sub"
    assert _match_texts(page) == {
        "matched": "匹配 0",
        "new": "新条目 3",
        "duplicate": "编号重复 0",
        "blank": "编号为空 0",
    }
    assert page.match_summary_label.text() == "匹配 0 · 新条目 3"
    assert page.apply_button.isEnabled()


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


def test_generated_column_is_visible_and_the_old_last_column_is_not_kept_stretched(
    qtbot,
    tmp_path,
) -> None:
    """A single-column draft stretches easyqcid to the table's edge; that
    width must not be remembered, or easyqcid stays that wide after a new
    column is generated and pushes the new column off-screen."""

    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame({"easyqcid": [f"SUB{index:04d}_ses-01" for index in range(30)]})
    )
    page.open_preview_window()
    page.preview_window.resize(700, 600)
    qtbot.wait(20)
    table = page.preview_table
    viewport = table.viewport().width()
    assert table.columnWidth(0) == viewport  # stretched, not dragged

    qtbot.mouseClick(page.derive_button, Qt.LeftButton)
    dialog = page.derived_column_dialog
    dialog.name_edit.setText("site2")
    dialog.editor.set_formula('"A"')
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: "site2" in page.draft.columns, timeout=3000)
    qtbot.wait(20)

    header = table.horizontalHeader()
    identity_text = table.fontMetrics().horizontalAdvance("SUB0000_ses-01")
    assert identity_text < table.columnWidth(0) < viewport // 2
    new_section = page.preview_model.column_names().index("site2")
    left = header.sectionViewportPosition(new_section)
    assert 0 <= left < table.viewport().width()


def test_generated_column_scrolls_into_view_in_a_wide_draft(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    frame = pd.DataFrame({"easyqcid": ["SUB001", "SUB002"]})
    for index in range(12):
        frame[f"long column name {index}"] = [f"some value {index}"] * 2
    page._install_draft(frame)
    page.open_preview_window()
    page.preview_window.resize(700, 600)
    qtbot.wait(20)

    qtbot.mouseClick(page.derive_button, Qt.LeftButton)
    dialog = page.derived_column_dialog
    dialog.name_edit.setText("flag")
    dialog.editor.set_formula('"yes"')
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: "flag" in page.draft.columns, timeout=3000)
    qtbot.wait(20)

    table = page.preview_table
    header = table.horizontalHeader()
    section = page.preview_model.column_names().index("flag")
    left = header.sectionViewportPosition(section)
    assert 0 <= left < table.viewport().width()
    assert table.horizontalScrollBar().value() > 0


def test_preview_columns_fit_their_content_and_keep_dragged_widths(qtbot, tmp_path) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {
                "easyqcid": ["SUB0001_01_rest01", "SUB0001_01_rest02"],
                "n": [1, 2],
                "site": ["A", "B"],  # the last column stretches to the edge
            }
        )
    )
    table = page.preview_table
    long_text = table.fontMetrics().horizontalAdvance("SUB0001_01_rest01")
    assert table.columnWidth(0) > long_text
    assert table.columnWidth(1) < table.columnWidth(0)

    table.setColumnWidth(0, 90)
    page.preview_search.setText("rest01")
    assert page.run_preview_search()
    _wait(page, qtbot)
    assert table.columnWidth(0) == 90


# ---- T16 (M-5): tidying the draft and the match tags are prepared on a worker


@pytest.mark.parametrize("change", ["insert", "delete rows", "delete columns"])
def test_tidying_the_draft_is_prepared_on_the_worker(
    qtbot,
    tmp_path,
    monkeypatch,
    change,
) -> None:
    """Inserting a row and deleting rows or columns no longer copy the table
    and build the preview service on the GUI thread: the slot returns while
    the worker is still busy, the page says so and waits, and what comes out
    is what the synchronous change produced."""

    page, configuration, current = _three_site_rows(qtbot, tmp_path)
    table_path = configuration.current_project.table_dir / "easyqc_all.csv"
    table_before = table_path.read_bytes()
    before = page.draft
    tidy = {
        "insert": lambda: page.insert_blank_draft_row(after_position=None),
        "delete rows": lambda: page.delete_draft_rows_by_filter(_site_filter("A")),
        "delete columns": lambda: page.delete_draft_columns(("site",)),
    }[change]
    work, started, release = _watch_preview_builds(monkeypatch)

    assert tidy() is True
    assert work == []
    qtbot.waitUntil(started.is_set, timeout=2000)
    # The slot returned while the worker still held the change.
    assert page.task_controller.busy
    assert "正在" in page.status_label.text()
    for button in (
        page.add_row_button,
        page.delete_rows_button,
        page.delete_column_button,
        page.read_preview_button,
        page.apply_button,
    ):
        assert not button.isEnabled()
    pd.testing.assert_frame_equal(page.draft, before)

    release.set()
    _wait(page, qtbot)
    assert not page.error_text
    assert page.add_row_button.isEnabled()
    assert page.apply_button.isEnabled()
    if change == "insert":
        assert len(page.draft) == 4
        assert pd.isna(page.draft.iloc[-1]["site"])
        assert page.draft_steps == ("插入 1 个空行",)
        assert page.status_label.text() == "已增加 1 行导入草稿；尚未写入"
    elif change == "delete rows":
        assert page.draft["easyqcid"].tolist() == ["N2"]
        assert page.draft_steps == ('按条件删除 2 行：[site] = "A"',)
        assert page.status_label.text() == "已删除 2 行导入草稿；尚未写入"
    else:
        assert page.draft.columns.tolist() == ["easyqcid"]
        assert page.draft_steps == ("删除变量 site",)
        assert page.status_label.text() == "已删除 1 个导入草稿列：site；尚未写入"
    assert table_path.read_bytes() == table_before
    pd.testing.assert_frame_equal(configuration.subjects(), current)


def test_inserted_row_is_selected_once_the_new_draft_is_installed(qtbot, tmp_path) -> None:
    page, _configuration, _current = _three_site_rows(qtbot, tmp_path)
    page.preview_table.setCurrentIndex(page.preview_model.index(0, 0))

    assert page.insert_blank_draft_row(after_position=0) is True
    _wait(page, qtbot)

    assert pd.isna(page.draft.iloc[1]["easyqcid"])
    assert page.preview_table.currentIndex().row() == 1


@pytest.mark.parametrize(
    ("case", "message", "accepted", "status"),
    [
        ("no conditions", "至少添加一个删除条件", False, "untouched"),
        ("not an expression", "删除导入草稿行需要筛选表达式", False, "untouched"),
        ("nothing matches", "删除条件没有匹配任何导入草稿行", True, "名单导入任务失败"),
        ("unknown column", "列不存在: nope", True, "名单导入任务失败"),
        ("engine fails", "合成删除失败", True, "名单导入任务失败"),
    ],
)
def test_failed_tidying_shows_the_error_and_keeps_the_draft(
    qtbot,
    tmp_path,
    monkeypatch,
    case,
    message,
    accepted,
    status,
) -> None:
    """The error texts are those of the synchronous change. What can be
    checked at once still is (no task starts); what is found on the worker
    ends the task with the same words, and the draft is never touched."""

    page, _configuration, _current = _three_site_rows(qtbot, tmp_path)
    before = page.draft
    status_before = page.status_label.text()
    if case == "engine fails":

        def failing(*_args, **_kwargs):
            raise ValueError("合成删除失败")

        monkeypatch.setattr(TableTransformEngine, "drop_columns", failing)
    tidy = {
        "no conditions": lambda: page.delete_draft_rows_by_filter(
            FilterExpression()
        ),
        "not an expression": lambda: page.delete_draft_rows_by_filter("site == A"),
        "nothing matches": lambda: page.delete_draft_rows_by_filter(
            _site_filter("ZZZ")
        ),
        "unknown column": lambda: page.delete_draft_rows_by_filter(
            _site_filter("x", column="nope")
        ),
        "engine fails": lambda: page.delete_draft_columns(("site",)),
    }[case]

    assert tidy() is accepted
    _wait(page, qtbot)

    assert page.error_text == message
    assert page.status_label.text() == (
        status_before if status == "untouched" else status
    )
    pd.testing.assert_frame_equal(page.draft, before)
    assert page.draft_steps == ()
    assert page.add_row_button.isEnabled()
    assert page.delete_rows_button.isEnabled()


def test_tidy_up_of_a_replaced_draft_is_discarded(qtbot, tmp_path, monkeypatch) -> None:
    page, _configuration, _current = _three_site_rows(qtbot, tmp_path)
    work, started, release = _watch_preview_builds(monkeypatch)

    assert page.insert_blank_draft_row(after_position=None) is True
    qtbot.waitUntil(started.is_set, timeout=2000)
    newer = pd.DataFrame({"easyqcid": ["SUB009"], "site": ["x"]})
    page._install_draft(newer)  # another file was read meanwhile
    release.set()
    _wait(page, qtbot)

    pd.testing.assert_frame_equal(page.draft, newer)
    assert page.draft_steps == ()
    assert page.error_text == "导入草稿已变化，请重新整理"
    assert page.status_label.text() == "名单导入任务失败"
    assert page.add_row_button.isEnabled()
    assert work == ["prepare", "service"]  # only the newer draft was built here


def test_generated_column_is_installed_on_the_worker(qtbot, tmp_path, monkeypatch) -> None:
    page, _configuration, _current = _three_site_rows(qtbot, tmp_path)
    before = page.draft
    work, started, release = _watch_preview_builds(monkeypatch)
    page._derived_draft_result = (
        page._draft_revision,
        "copy",
        before.assign(copy="x"),
        '"x"',
    )

    page._derived_column_committed("copy")

    assert work == []
    qtbot.waitUntil(started.is_set, timeout=2000)
    assert page.task_controller.busy
    pd.testing.assert_frame_equal(page.draft, before)
    release.set()
    _wait(page, qtbot)
    assert page.draft.columns.tolist() == ["easyqcid", "site", "copy"]
    assert page.draft_steps == ("新增变量 copy = \"x\"",)
    assert page.status_label.text() == "已生成导入草稿列：copy；尚未写入"
    assert not page.error_text


def test_python_result_is_installed_on_the_worker(qtbot, tmp_path, monkeypatch) -> None:
    from core.python_table_session import PythonTableChanges

    page, _configuration, _current = _three_site_rows(qtbot, tmp_path)
    before = page.draft
    work, started, release = _watch_preview_builds(monkeypatch)
    payload = (
        page._draft_revision,
        before.assign(flag=1).drop(columns=["site"]),
        "df['flag'] = 1",
        PythonTableChanges(
            added=("flag",), dropped=("site",), rows_before=3, rows_after=3
        ),
    )

    page._python_draft_applied(payload)

    assert work == []
    qtbot.waitUntil(started.is_set, timeout=2000)
    assert page.task_controller.busy
    pd.testing.assert_frame_equal(page.draft, before)
    release.set()
    _wait(page, qtbot)
    assert page.draft.columns.tolist() == ["easyqcid", "flag"]
    assert page.status_label.text().startswith("已在临时表应用 Python：新增列：flag；删除列：site")
    assert page.draft_steps[-1].startswith(
        "运行 Python（新增列：flag；删除列：site）：\ndf['flag'] = 1"
    )
    assert not page.error_text


def _hold_preview_build(monkeypatch):
    """Hold the ``_prepare_import_preview`` calls that run on a worker until
    ``release`` is set (or 10 s pass); returns (started, release, finished)."""
    real_build = import_page.QtQcListImportPage._prepare_import_preview
    gui_thread = threading.get_ident()
    started, release, finished = Event(), Event(), Event()

    def held_build(frame, *, keep_draft, draft_positions=None):
        on_worker = threading.get_ident() != gui_thread
        if on_worker:
            started.set()
            release.wait(10)
        try:
            return real_build(
                frame, keep_draft=keep_draft, draft_positions=draft_positions
            )
        finally:
            if on_worker:
                finished.set()

    monkeypatch.setattr(
        import_page.QtQcListImportPage,
        "_prepare_import_preview",
        staticmethod(held_build),
    )
    return started, release, finished


def test_page_close_is_ignored_while_the_list_is_being_written(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """Closing the page cancels its task and drops its result. While the
    Master QC list is being written that would lose the write's outcome, so
    the close is refused and the write is delivered as if nothing happened."""
    _accept_questions(monkeypatch)
    page, configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB003"], "site": ["D"]}))
    _wait(page, qtbot)
    real_import = configuration.import_subjects
    started, release, finished = Event(), Event(), Event()

    def delayed_import(*args, **kwargs):
        started.set()
        try:
            assert release.wait(10)
            return real_import(*args, **kwargs)
        finally:
            finished.set()

    monkeypatch.setattr(configuration, "import_subjects", delayed_import)
    assert page.apply_draft() is True
    qtbot.waitUntil(started.is_set, timeout=3000)
    pending, revision = page._pending, page._revision
    try:
        assert page.close() is False
        assert page.isVisible()
        assert page._pending == pending
        assert page._revision == revision
        assert page.task_controller.busy
    finally:
        release.set()
    qtbot.waitUntil(finished.is_set, timeout=3000)
    _wait(page, qtbot)
    assert page.status_label.text() == "已写入质控总名单，共 3 条"
    assert configuration.subjects()["easyqcid"].tolist() == [
        "SUB001",
        "SUB002",
        "SUB003",
    ]
    assert page.close() is True


def test_page_close_without_a_write_in_flight_cancels_the_task_as_before(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """Only a write is held back: any other task is still cancelled by closing
    the page, and what it was preparing is dropped."""
    page, _configuration, _current = _three_site_rows(qtbot, tmp_path)
    started, release, finished = _hold_preview_build(monkeypatch)
    assert page.insert_blank_draft_row(after_position=None) is True
    qtbot.waitUntil(started.is_set, timeout=2000)
    status = page.status_label.text()
    try:
        assert page.close() is True
    finally:
        release.set()
    assert page._pending is None
    assert page._pending_edit is None
    assert not page.task_controller.busy
    qtbot.waitUntil(finished.is_set, timeout=3000)
    assert len(page.draft) == 3
    assert page.status_label.text() == status


def test_column_committed_while_a_search_runs_is_prepared_after_it(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """A generated column is never dropped with "another task is running":
    it waits for the read, search or write on the worker and is installed
    once that has ended."""

    page, configuration, current = _page(qtbot, tmp_path)
    source = tmp_path / "draft-columns.csv"
    pd.DataFrame(
        {"easyqcid": ["NEW001", "NEW002", "NEW003"], "batch": ["X", "Y", "Z"]}
    ).to_csv(source, index=False)
    page.source_path_edit.setText(str(source))
    qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    _wait(page, qtbot)
    qtbot.mouseClick(page.derive_button, Qt.LeftButton)
    dialog = page.derived_column_dialog
    assert dialog is not None
    dialog.name_edit.setText("batch_copy")
    dialog.editor.set_formula("[batch]")
    real_derive = TableTransformEngine.derive_column_from_formula
    deriving, derived = Event(), Event()

    def delayed_derive(engine, source, request):
        deriving.set()
        derived.wait(2)
        return real_derive(engine, source, request)

    monkeypatch.setattr(
        TableTransformEngine, "derive_column_from_formula", delayed_derive
    )
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(deriving.is_set, timeout=2000)

    # A search is running on the page's worker when the column is done.
    work, searching, release = _watch_preview_builds(
        monkeypatch, holds=lambda frame, keep_draft: not keep_draft
    )
    page.preview_search.setText("X")
    assert page.run_preview_search() is True
    qtbot.waitUntil(searching.is_set, timeout=2000)
    derived.set()
    qtbot.waitUntil(lambda: page.derived_column_dialog is None, timeout=2000)
    assert not page.error_text
    assert "batch_copy" not in page.draft.columns
    assert page.task_controller.busy
    # A busy signal that comes again meanwhile must not start the change too
    # early: the worker would refuse it and it would be lost.
    page._set_busy(True)
    assert not page.error_text

    release.set()
    qtbot.waitUntil(lambda: "batch_copy" in page.draft.columns, timeout=3000)
    _wait(page, qtbot)
    assert page.draft["batch_copy"].tolist() == ["X", "Y", "Z"]
    assert page.draft_steps == ("新增变量 batch_copy = [batch]",)
    assert page.status_label.text() == "已生成导入草稿列：batch_copy；尚未写入"
    assert work == []
    pd.testing.assert_frame_equal(configuration.subjects(), current)


def test_row_deletion_reads_the_whole_draft_service_without_building_one(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """The filter positions and the delete-rows dialog use the service of
    the whole draft that the page keeps, whatever subset the preview shows:
    nothing is copied, built or profiled on the GUI thread."""

    page, _configuration, _current = _three_site_rows(qtbot, tmp_path)
    page.preview_search.setText("N2")  # the preview shows one row of the draft
    assert page.run_preview_search() is True
    _wait(page, qtbot)
    assert page.preview_model.rowCount() == 1
    profiles = _count_profiling(monkeypatch)
    work, started, release = _watch_preview_builds(monkeypatch)

    assert page._draft_positions_for_filter(_site_filter("A")) == (0, 2)
    dialog = page.open_delete_rows_dialog()

    assert dialog is not None
    assert work == []
    assert profiles == []
    dialog.reject()
    # The stubs are live: a service nobody warmed profiles on first read, and
    # a build made on the GUI thread is seen.
    TableViewService(pd.DataFrame({"a": [1, 2]})).profiles
    assert len(profiles) == 1 and work == ["service"]
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB009"]}))
    assert work == ["service", "prepare", "service"]
    # No draft on show, no draft service to evaluate a filter on.
    page.clear_draft()
    with pytest.raises(TableViewError, match="当前没有可删除的导入草稿行"):
        page._draft_positions_for_filter(_site_filter("A"))


@pytest.mark.parametrize("built_by", ["read", "inserted row", "match tag"])
def test_filter_dialog_opens_without_profiling_on_the_gui_thread(
    qtbot,
    tmp_path,
    monkeypatch,
    built_by,
) -> None:
    """The service behind the preview is built on a worker, which reads its
    profiles too: opening the filter dialog finds them computed."""

    page, _configuration, _current = _page(qtbot, tmp_path)
    frame = pd.DataFrame(
        {"easyqcid": ["N1", "N2", "N3"], "site": ["A", "B", "A"], "n": [1, 2, 3]}
    )
    if built_by == "read":
        source = tmp_path / "profile.csv"
        frame.to_csv(source, index=False)
        page.source_path_edit.setText(str(source))
        qtbot.mouseClick(page.read_preview_button, Qt.LeftButton)
    else:
        page._install_draft(frame)
    _wait(page, qtbot)
    if built_by == "inserted row":
        assert page.insert_blank_draft_row(after_position=None)
        _wait(page, qtbot)
    elif built_by == "match tag":
        assert page.show_match_rows("new")
        _wait_tag(page, qtbot)
    profiles = _count_profiling(monkeypatch)

    page.open_filter_dialog()
    dialog = page.filter_dialog

    assert dialog is not None and dialog.isVisible()
    assert profiles == []
    dialog.reject()
    # The stub is live: a service nobody warmed profiles on first read.
    TableViewService(pd.DataFrame({"a": [1, 2]})).profiles
    assert len(profiles) == 1


def test_match_tag_narrows_the_preview_on_its_own_worker(qtbot, tmp_path, monkeypatch) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {"easyqcid": ["SUB001", "SUB009", "SUB010"], "site": ["x", "y", "z"]}
        )
    )
    _wait(page, qtbot)
    assert page.match_buttons["new"].text() == "新条目 2"
    work, started, release = _watch_preview_builds(monkeypatch)

    assert page.show_match_rows("new") is True
    assert work == []
    qtbot.waitUntil(started.is_set, timeout=2000)
    assert page.match_buttons["new"].isChecked()
    assert "正在" in page.status_label.text()
    # The tags wait while their rows are built; the window comes up at once.
    assert all(not button.isEnabled() for button in page.match_buttons.values())
    assert page.preview_window.isVisible()
    assert page.preview_model.rowCount() == 3
    # The tag does not hold the page's worker: reading and writing go through.
    assert not page.task_controller.busy
    assert page.read_preview_button.isEnabled()
    assert page.apply_button.isEnabled()

    release.set()
    _wait_tag(page, qtbot)
    assert page.preview_model.rowCount() == 2
    assert page.draft_position_for_preview_row(1) == 2
    assert page.status_label.text() == "预览只显示“新条目”的 2 行；再点一次显示全部"
    assert not page.error_text
    assert page.match_buttons["new"].isEnabled()

    # The same tag again: every row.
    assert page.show_match_rows("new") is True
    _wait_tag(page, qtbot)
    assert not page.match_buttons["new"].isChecked()
    assert page.preview_model.rowCount() == 3


def test_match_tag_of_a_replaced_draft_is_discarded(qtbot, tmp_path, monkeypatch) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {"easyqcid": ["SUB001", "SUB009", "SUB010"], "site": ["x", "y", "z"]}
        )
    )
    _wait(page, qtbot)
    work, started, release = _watch_preview_builds(monkeypatch)

    assert page.show_match_rows("new") is True
    qtbot.waitUntil(started.is_set, timeout=2000)
    newer = pd.DataFrame(
        {"easyqcid": ["SUB020", "SUB021", "SUB022", "SUB023"], "site": ["w", "x", "y", "z"]}
    )
    page._install_draft(newer)  # a read finished meanwhile
    release.set()
    _wait_tag(page, qtbot)
    _wait(page, qtbot)

    assert page.preview_model.rowCount() == 4  # the new draft, every row
    assert page._match_category is None
    assert not any(button.isChecked() for button in page.match_buttons.values())
    assert not page.error_text
    assert work == ["prepare", "service"]  # only the newer draft was built here


def test_match_tag_asked_for_before_a_search_yields_to_it(qtbot, tmp_path, monkeypatch) -> None:
    """The search was asked for later: the tag's rows may arrive after the
    search's, and must not replace them."""

    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {"easyqcid": ["SUB001", "SUB009", "SUB010"], "site": ["x", "y", "z"]}
        )
    )
    _wait(page, qtbot)
    # Hold the tag's own build (its two "new" rows); the search's goes through.
    work, started, release = _watch_preview_builds(
        monkeypatch, holds=lambda frame, keep_draft: len(frame) == 2
    )

    assert page.show_match_rows("new") is True
    qtbot.waitUntil(started.is_set, timeout=2000)
    page.preview_search.setText("SUB0")
    assert page.run_preview_search() is True
    _wait(page, qtbot)
    assert page.preview_model.rowCount() == 3
    assert page.status_label.text() == "预览搜索完成，匹配 3 条"

    release.set()  # the tag's rows are ready, after the search's
    _wait_tag(page, qtbot)
    assert page.preview_model.rowCount() == 3
    assert page._match_category is None
    assert not any(button.isChecked() for button in page.match_buttons.values())
    assert page.status_label.text() == "预览搜索完成，匹配 3 条"


def test_search_asked_for_before_a_match_tag_yields_to_it(qtbot, tmp_path, monkeypatch) -> None:
    """The other way round: a tag asked for while a search is running (its
    buttons are disabled then, but the slot can be called)."""

    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(
        pd.DataFrame(
            {"easyqcid": ["SUB001", "SUB009", "SUB010"], "site": ["x", "y", "z"]}
        )
    )
    _wait(page, qtbot)
    # Hold the search's build (its three rows); the tag's goes through.
    work, started, release = _watch_preview_builds(
        monkeypatch, holds=lambda frame, keep_draft: len(frame) == 3
    )
    page.preview_search.setText("SUB0")
    assert page.run_preview_search() is True
    qtbot.waitUntil(started.is_set, timeout=2000)

    assert page.show_match_rows("new") is True
    _wait_tag(page, qtbot)
    assert page.preview_model.rowCount() == 2
    assert page.match_buttons["new"].isChecked()

    release.set()  # the search's rows are ready, after the tag's
    qtbot.waitUntil(lambda: not page.task_controller.busy)
    assert page.preview_model.rowCount() == 2
    assert page.match_buttons["new"].isChecked()
    assert page.status_label.text() == "预览只显示“新条目”的 2 行；再点一次显示全部"


def test_failed_match_tag_shows_the_error_and_keeps_the_preview(qtbot, tmp_path, monkeypatch) -> None:
    page, _configuration, _current = _page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"easyqcid": ["SUB001", "SUB009"], "site": ["x", "y"]}))
    _wait(page, qtbot)

    def failing(frame, *, keep_draft, draft_positions=None):
        raise TableViewError("合成预览失败")

    monkeypatch.setattr(
        import_page.QtQcListImportPage, "_prepare_import_preview", staticmethod(failing)
    )
    assert page.show_match_rows("new") is True
    _wait_tag(page, qtbot)

    assert page.error_text == "合成预览失败"
    assert page.status_label.text() == "名单导入任务失败"
    assert page.preview_model.rowCount() == 2  # the view that was on show
    assert page.match_buttons["new"].isEnabled()

def test_tidy_up_asked_for_while_another_runs_is_refused_with_a_reason(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """While a change is on the worker the tidy-up buttons are disabled, and
    so is the Delete button of a delete dialog opened before. Asked all the
    same, the change is refused with a reason, never silently."""

    page, _configuration, _current = _three_site_rows(qtbot, tmp_path)
    dialog = page.open_delete_rows_dialog()
    assert dialog is not None
    dialog.editor.set_expression(_site_filter("A"))
    work, started, release = _watch_preview_builds(monkeypatch)
    assert page.insert_blank_draft_row(after_position=None) is True
    qtbot.waitUntil(started.is_set, timeout=2000)
    for button in (
        page.add_row_button,
        page.delete_rows_button,
        page.delete_column_button,
        dialog.delete_button,
    ):
        assert not button.isEnabled()

    assert page.delete_draft_columns(("site",)) is False
    assert page.delete_draft_rows_by_filter(_site_filter("A")) is False
    assert page.insert_blank_draft_row(after_position=None) is False
    assert page.error_text == "另一项名单导入任务仍在运行"
    # A request the dialog had already made is answered the same way.
    _accept_questions(monkeypatch)
    page._delete_rows_from_dialog(dialog, _site_filter("A"))
    assert dialog.error_text == "另一项名单导入任务仍在运行"
    assert dialog.isVisible()

    release.set()
    _wait(page, qtbot)
    assert len(page.draft) == 4  # the first change went through, nothing else
    assert not page.error_text
    assert dialog.delete_button.isEnabled()  # back once the task has ended
    assert page.delete_rows_button.isEnabled()
    dialog.reject()


def test_changing_the_write_mode_clears_the_chosen_match_tag(qtbot, tmp_path) -> None:
    """A tag shows rows of the match they were counted in. Another write mode
    matches another way: the tag is let go and the preview shows every row."""

    page, _configuration = _scan_page(qtbot, tmp_path)
    page._install_draft(pd.DataFrame({"sub": ["s1", "S2", "s9"], "age": [20, 30, 40]}))
    page.list_key_combo.setCurrentIndex(page.list_key_combo.findData("subject"))
    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("sub"))
    _wait(page, qtbot)
    assert page.show_match_rows("new")  # the one row that did not match: s9
    _wait_tag(page, qtbot)
    assert page.match_buttons["new"].isChecked()
    assert page.preview_model.snapshot()["sub"].tolist() == ["s9"]

    page.write_mode_combo.setCurrentIndex(page.write_mode_combo.findData("append"))
    assert not page.match_buttons["new"].isChecked()
    _wait(page, qtbot)
    _wait_tag(page, qtbot)  # every row is shown again on the tag's worker

    assert not any(button.isChecked() for button in page.match_buttons.values())
    assert page.preview_model.snapshot()["sub"].tolist() == ["s1", "S2", "s9"]
    assert page.status_label.text() == "预览显示全部 3 行"
    assert _match_texts(page) == {
        "matched": "匹配 0",
        "new": "新条目 3",
        "duplicate": "编号重复 0",
        "blank": "编号为空 0",
    }
    assert not page.error_text


def test_changing_the_write_mode_keeps_the_preview_when_no_tag_is_chosen(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """Without a chosen tag the write mode changes the match only: the preview
    on show is not built again and the status line keeps what it said."""

    page, _configuration = _scan_page(qtbot, tmp_path)
    _read_csv_draft(
        page,
        qtbot,
        tmp_path,
        pd.DataFrame({"sub": ["s1", "S2", "s9"], "age": [20, 30, 40]}),
        "scans.csv",
    )
    page.list_key_combo.setCurrentIndex(page.list_key_combo.findData("subject"))
    page.key_column_combo.setCurrentIndex(page.key_column_combo.findData("sub"))
    _wait(page, qtbot)
    status_before = page.status_label.text()
    assert status_before == "已读取 3 条、2 列；尚未写入"
    _work, started, _release = _watch_preview_builds(monkeypatch)

    page.write_mode_combo.setCurrentIndex(page.write_mode_combo.findData("append"))
    _wait(page, qtbot)
    _wait_tag(page, qtbot)

    assert not started.is_set()  # the preview was not built again
    assert page.status_label.text() == status_before
    assert page.preview_model.rowCount() == 3
    assert _match_texts(page) == {
        "matched": "匹配 0",
        "new": "新条目 3",
        "duplicate": "编号重复 0",
        "blank": "编号为空 0",
    }


def test_replacing_the_list_says_which_modules_lose_a_column(qtbot, tmp_path):
    page, configuration, _current = _page(qtbot, tmp_path)
    configuration.create_module(QCModule(name="reg", label="reg", code="view ${easyqcid} ${site}"))
    language = get_or_create_language_controller()
    try:
        page._install_draft(pd.DataFrame({"easyqcid": ["SUB001"], "run": ["01"]}))
        _wait(page, qtbot)
        language.set_language("en")
        assert "these modules use: reg (site)" in page._import_confirmation_text("replace", None)
        language.set_language("zh_CN")
        text = page._import_confirmation_text("replace", None)
        assert "新名单里没有这些模块要用的列：reg (site)" in text
        assert text.endswith("是否继续？")
        assert "reg" not in page._import_confirmation_text("merge_columns", "preserve")

        page._install_draft(pd.DataFrame({"easyqcid": ["SUB001"], "site": ["A"]}))
        _wait(page, qtbot)
        assert "reg" not in page._import_confirmation_text("replace", None)
    finally:
        language.set_language("zh_CN")
