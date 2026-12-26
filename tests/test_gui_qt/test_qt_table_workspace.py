"""Qt-specific Table workspace interaction tests."""

from __future__ import annotations

import threading

from dataclasses import replace
from threading import Event
import time

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QPoint,
    QSettings,
    QTimer,
    Qt,
)
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QMessageBox,
    QScrollArea,
    QScrollBar,
    QSplitter,
    QTabWidget,
    QToolBar,
    QToolButton,
    QWidget,
)
from shiboken6 import isValid

from core.table_view_service import TableViewError, TableViewService
from core.table_export_service import TableExportCancelled, TableExportError
from gui_qt.i18n import LanguageController
from gui_qt.table_model import (
    FIT_MAX_WIDTH,
    FIT_MIN_WIDTH,
    FIT_PADDING,
    FIT_SAMPLE_ROWS,
    content_column_width,
)
from gui_qt.table_workspace import (
    LEGACY_DEFAULT_COLUMN_WIDTH,
    QtTableWorkspace,
    _BackgroundQuery,
    _run_query,
)
from models.qc_row_context import QcRowContext
from models.table_view_state import (
    ColumnViewState,
    FilterCondition,
    FilterExpression,
    FilterGroup,
    SortRule,
)


def _source() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003", "SUB004", "SUB005"],
            "site": ["A", "B", "A", "B", "A"],
            "age": [29, 31, 27, 30, 35],
            "passed": [True, False, True, False, True],
        }
    )


def _site_filter(value: str, *, operator: str = "==") -> FilterExpression:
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


def _full_result_frame(workspace: QtTableWorkspace) -> pd.DataFrame:
    return workspace.service.get_window(
        workspace.result,
        0,
        max(1, workspace.result.matched_total),
    ).dataframe


def test_applied_filter_chip_switches_operator_tooltip_and_accessible_name_to_english(
    qtbot,
    tmp_path,
):
    controller = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat)
    )
    workspace = QtTableWorkspace(_source(), language=controller)
    qtbot.addWidget(workspace)
    workspace.begin_filter_edit()
    workspace.set_filter_draft(
        (
            FilterCondition(
                column="site",
                operator="==",
                value="A",
                condition_id="site-a",
            ),
        )
    )
    assert workspace.apply_filter_draft()

    controller.set_language("en")
    workspace.retranslate_ui()

    action = next(
        action
        for action in workspace.applied_toolbar.actions()
        if action.data() == "site-a"
    )
    chip = workspace.applied_toolbar.widgetForAction(action)
    assert action.text() == "site Equals A  ×"
    assert action.toolTip() == "Remove filter site Equals A"
    assert chip is not None
    assert chip.accessibleName() == "Remove filter site Equals A"


def test_table_statuses_stay_english_when_state_changes_after_language_switch(
    qtbot,
    tmp_path,
):
    controller = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat)
    )
    workspace = QtTableWorkspace(_source(), page_size=2, language=controller)
    qtbot.addWidget(workspace)
    controller.register_root(workspace)
    controller.set_language("en")

    workspace.begin_filter_edit()
    workspace.set_filter_draft(
        (FilterCondition("site", "==", "A", "site-a"),)
    )
    assert workspace.apply_filter_draft()
    assert workspace.apply_sort_rules((SortRule("age", False),))
    assert workspace.select_source_position(2)

    assert workspace.applied_state.conditions == (
        FilterCondition("site", "==", "A", "site-a"),
    )
    assert workspace.applied_state.sort_rules == (SortRule("age", False),)
    assert workspace.visible_range == (1, 3)
    assert workspace.filter_action.text() == "Filter (1)"
    assert workspace.sort_action.text() == "Sort (1)"
    assert workspace.columns_action.text() == "Columns"
    assert workspace.count_label.text() == "3 / 5 rows"
    assert workspace.columns_status_label.text() == "Columns 4/4"
    assert workspace.selection_status_label.text() == "Selected source row 3"


def test_inspector_column_pin_uses_workspace_language_without_global_controller(
    qapp,
    qtbot,
    tmp_path,
):
    previous = getattr(qapp, "_easyqc_language_controller", None)
    if previous is not None:
        delattr(qapp, "_easyqc_language_controller")
    try:
        controller = LanguageController(
            settings=QSettings(
                str(tmp_path / "language.ini"),
                QSettings.IniFormat,
            )
        )
        workspace = QtTableWorkspace(_source(), language=controller)
        qtbot.addWidget(workspace)
        controller.register_root(workspace)
        controller.set_language("en")
        panel = workspace.inspector_columns_panel
        site = next(
            panel.list_widget.item(row)
            for row in range(panel.list_widget.count())
            if panel.list_widget.item(row).data(Qt.ItemDataRole.UserRole)
            == "site"
        )
        panel.list_widget.setCurrentItem(site)

        assert panel.pin_selected()

        pinned_site = panel.list_widget.item(1)
        assert pinned_site.text() == "site   · pinned"
        assert (
            pinned_site.data(Qt.ItemDataRole.AccessibleTextRole)
            == "site   · pinned"
        )
    finally:
        if previous is not None:
            qapp._easyqc_language_controller = previous


def test_sorted_header_tooltip_switches_language_without_reapplying_sort(
    qtbot,
    tmp_path,
):
    controller = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat)
    )
    workspace = QtTableWorkspace(_source(), language=controller)
    qtbot.addWidget(workspace)
    assert workspace.apply_sort_rules((SortRule("site", ascending=True),))

    controller.set_language("en")
    workspace.retranslate_ui()

    assert (
        workspace.table_model.headerData(
            1,
            Qt.Horizontal,
            Qt.ToolTipRole,
        )
        == "Sort priority 1 · Ascending"
    )


def test_table_uses_standard_overflow_toolbars_without_fixed_chip_geometry(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.resize(280, 560)
    workspace.show()
    qtbot.waitUntil(lambda: workspace.width() == 280)

    action_toolbar = workspace.findChild(QToolBar, "tableToolbar")
    applied_toolbar = workspace.findChild(QToolBar, "appliedFilterChips")
    extension = action_toolbar.findChild(QToolButton, "qt_toolbar_ext_button")

    assert action_toolbar is workspace.action_toolbar
    assert applied_toolbar is workspace.applied_toolbar
    assert extension is not None and extension.isVisible()
    assert action_toolbar.isMovable() is False
    assert applied_toolbar.isMovable() is False
    assert applied_toolbar.minimumHeight() < applied_toolbar.maximumHeight()
    assert workspace.findChild(QScrollArea, "appliedFilterChips") is None
    assert workspace.findChild(QSplitter, "tableWorkspaceSplitter") is workspace.workspace_splitter
    assert workspace.findChild(QTabWidget, "tableInspector") is workspace.inspector_tabs
    assert workspace.view_inspector.isHidden()
    assert len(workspace.critical_shortcuts) == len(workspace.critical_actions)
    assert all(shortcut.key().toString() for shortcut in workspace.critical_shortcuts)
    assert all(
        not workspace.action_toolbar.widgetForAction(action).autoRaise()
        for action in workspace.critical_actions
        if workspace.action_toolbar.widgetForAction(action) is not None
    )
    assert workspace.columns_action.text().startswith("列显示")


def test_derived_dialog_preparation_error_is_visible_instead_of_escaping(
    qtbot,
    monkeypatch,
):
    workspace = QtTableWorkspace(
        _source(),
        derive_column_callback=lambda recipe: recipe.name,
    )
    qtbot.addWidget(workspace)
    workspace.show()

    def fail_source_frame(*_args, **_kwargs):
        raise TableViewError("easyqcid 预览状态无效")

    # The dialog previews the whole table, read through source_frame().
    monkeypatch.setattr(workspace.service, "source_frame", fail_source_frame)

    assert workspace.open_derived_column_dialog() is None
    assert workspace.error_label.isVisibleTo(workspace)
    assert workspace.error_label.text() == "easyqcid 预览状态无效"


def test_applied_filter_actions_use_toolbar_overflow_and_remain_removable(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.resize(300, 560)
    workspace.show()
    workspace.begin_filter_edit()
    workspace.set_filter_draft(
        (
            FilterCondition("site", "==", "A", "site-a"),
            FilterCondition("age", ">", 25, "age-over-25"),
            FilterCondition("passed", "==", True, "passed-only"),
        )
    )
    assert workspace.apply_filter_draft()
    qtbot.waitUntil(lambda: workspace.applied_toolbar.isVisible())

    extension = workspace.applied_toolbar.findChild(
        QToolButton,
        "qt_toolbar_ext_button",
    )
    assert extension is not None and extension.isVisible()
    assert [action.data() for action in workspace.applied_toolbar.actions()] == [
        "site-a",
        "age-over-25",
        "passed-only",
    ]

    workspace.applied_toolbar.actions()[0].trigger()

    assert all(
        condition.condition_id != "site-a"
        for condition in workspace.applied_state.conditions
    )
    assert workspace.filter_count == 2


def test_multi_pinned_width_uses_all_sections_and_caps_at_45_percent(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.resize(640, 560)
    workspace.show()
    assert workspace.apply_column_state(
        ColumnViewState(
            order=("easyqcid", "age", "site", "passed"),
            widths=(("easyqcid", 260), ("age", 240), ("site", 132), ("passed", 132)),
            pinned=("easyqcid", "age"),
        )
    )
    surface_width = workspace.table_surface.contentsRect().width()
    cap = int(surface_width * workspace.PINNED_SURFACE_FRACTION)
    expected_content = (
        workspace.pinned_view.horizontalHeader().sectionSize(0)
        + workspace.pinned_view.horizontalHeader().sectionSize(1)
        + workspace.pinned_view.verticalHeader().width()
        + 2 * workspace.pinned_view.frameWidth()
    )
    qtbot.waitUntil(
        lambda: workspace.pinned_view.width() == min(expected_content, cap)
    )

    assert workspace._pinned_content_width() == expected_content
    assert workspace.pinned_view.width() == min(expected_content, cap)
    assert workspace.pinned_view.width() <= cap
    assert (
        workspace.pinned_view.horizontalScrollBarPolicy()
        == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    )
    assert isinstance(workspace.horizontal_scrollbar, QScrollBar)
    assert (
        workspace.table_view.horizontalScrollBarPolicy()
        == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    )


def test_external_scrollbars_span_surface_and_keep_last_rows_aligned(qtbot):
    rows = 120
    source = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:03d}" for index in range(rows)],
            # Columns are sized to their content, so use enough of them to
            # be wider than the workspace.
            **{
                f"value_{column}": list(range(rows))
                for column in range(16)
            },
        }
    )
    workspace = QtTableWorkspace(source, page_size=200)
    qtbot.addWidget(workspace)
    workspace.resize(1180, 760)
    workspace.show()
    qtbot.waitUntil(lambda: workspace.vertical_scrollbar.maximum() > 0)
    qtbot.waitUntil(lambda: workspace.horizontal_scrollbar.maximum() > 0)
    qtbot.waitUntil(
        lambda: workspace.pinned_view.geometry().right()
        < workspace.table_view.geometry().left()
    )

    surface_rect = workspace.table_surface.contentsRect()
    horizontal_rect = workspace.horizontal_scrollbar.geometry()
    assert horizontal_rect.left() <= workspace.pinned_view.geometry().left()
    assert horizontal_rect.right() >= workspace.table_view.geometry().right() - 1
    assert horizontal_rect.right() <= surface_rect.right()

    workspace.vertical_scrollbar.setValue(workspace.vertical_scrollbar.maximum())

    assert (
        workspace.table_view.verticalScrollBar().value()
        == workspace.pinned_view.verticalScrollBar().value()
        == workspace.vertical_scrollbar.value()
    )
    last_row = workspace.table_model.rowCount() - 1
    assert workspace.table_view.rowViewportPosition(last_row) == (
        workspace.pinned_view.rowViewportPosition(last_row)
    )
    assert workspace.table_view.viewport().height() == workspace.pinned_view.viewport().height()


def test_vertical_scrolling_from_either_view_keeps_rendered_rows_synchronized(qtbot):
    rows = 120
    source = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:03d}" for index in range(rows)],
            "value": list(range(rows)),
        }
    )
    workspace = QtTableWorkspace(source, page_size=200)
    qtbot.addWidget(workspace)
    workspace.resize(900, 520)
    workspace.show()
    qtbot.waitUntil(lambda: workspace.vertical_scrollbar.maximum() > 0)

    workspace.table_view.verticalScrollBar().setValue(60)
    qtbot.waitUntil(
        lambda: workspace.table_view.indexAt(QPoint(1, 1)).row() >= 0
        and workspace.pinned_view.indexAt(QPoint(1, 1)).row() >= 0
    )

    assert workspace.table_view.indexAt(QPoint(1, 1)).row() == (
        workspace.pinned_view.indexAt(QPoint(1, 1)).row()
    )
    assert (
        workspace.table_view.verticalScrollBar().value()
        == workspace.pinned_view.verticalScrollBar().value()
        == workspace.vertical_scrollbar.value()
    )

    workspace.pinned_view.verticalScrollBar().setValue(15)
    qtbot.waitUntil(
        lambda: workspace.table_view.indexAt(QPoint(1, 1)).row() >= 0
        and workspace.pinned_view.indexAt(QPoint(1, 1)).row() >= 0
    )

    assert workspace.table_view.indexAt(QPoint(1, 1)).row() == (
        workspace.pinned_view.indexAt(QPoint(1, 1)).row()
    )
    assert (
        workspace.table_view.verticalScrollBar().value()
        == workspace.pinned_view.verticalScrollBar().value()
        == workspace.vertical_scrollbar.value()
    )


def test_pinned_width_recomputes_after_resize_and_section_change(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.resize(1200, 560)
    workspace.show()
    assert workspace.apply_column_state(
        ColumnViewState(
            order=("easyqcid", "age", "site", "passed"),
            widths=(("easyqcid", 220), ("age", 200)),
            pinned=("easyqcid", "age"),
        )
    )
    qtbot.waitUntil(
        lambda: workspace.pinned_view.width() == workspace._pinned_content_width()
    )
    expanded_width = workspace.pinned_view.width()

    workspace.resize(520, 560)
    qtbot.waitUntil(lambda: workspace.pinned_view.width() < expanded_width)
    assert workspace.pinned_view.width() <= int(
        workspace.table_surface.contentsRect().width()
        * workspace.PINNED_SURFACE_FRACTION
    )

    before_section_resize = workspace._pinned_content_width()
    workspace.pinned_view.setColumnWidth(1, 300)
    qtbot.waitUntil(
        lambda: workspace._pinned_content_width() > before_section_resize
    )
    assert workspace.pinned_view.width() <= int(
        workspace.table_surface.contentsRect().width()
        * workspace.PINNED_SURFACE_FRACTION
    )


def test_font_style_and_screen_events_schedule_pinned_width_recompute(
    qtbot,
    monkeypatch,
):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    events = []
    monkeypatch.setattr(
        workspace,
        "_schedule_pinned_width_update",
        lambda: events.append("scheduled"),
    )

    for event_type in (
        QEvent.Type.FontChange,
        QEvent.Type.StyleChange,
        QEvent.Type.ScreenChangeInternal,
    ):
        QCoreApplication.sendEvent(workspace, QEvent(event_type))

    assert events == ["scheduled", "scheduled", "scheduled"]


def test_narrow_toolbar_actions_are_keyboard_reachable(qtbot):
    opened = []
    workspace = QtTableWorkspace(_source(), on_open_qc=opened.append)
    qtbot.addWidget(workspace)
    workspace.resize(280, 560)
    workspace.show()
    qtbot.waitUntil(lambda: workspace.width() == 280)
    workspace.activateWindow()
    workspace.table_view.setFocus()
    qtbot.waitUntil(workspace.table_view.hasFocus)

    qtbot.keyClick(
        workspace.table_view,
        Qt.Key.Key_F,
        Qt.KeyboardModifier.ControlModifier,
    )
    assert "精确的 easyqcid" in workspace.error_text

    qtbot.keyClick(
        workspace.table_view,
        Qt.Key.Key_F,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    assert workspace.view_inspector.isVisible()
    assert workspace.inspector_tabs.currentWidget() is workspace.inspector_filter_panel

    qtbot.keyClick(
        workspace.table_view,
        Qt.Key.Key_S,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    assert workspace.inspector_tabs.currentWidget() is workspace.inspector_sort_panel

    qtbot.keyClick(
        workspace.table_view,
        Qt.Key.Key_C,
        Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
    )
    assert workspace.inspector_tabs.currentWidget() is workspace.inspector_columns_panel

    assert workspace.select_source_position(0)
    qtbot.keyClick(
        workspace.table_view,
        Qt.Key.Key_Return,
        Qt.KeyboardModifier.ControlModifier,
    )
    assert opened == []


def test_export_name_gets_its_ending_and_never_replaces_another_file(
    qtbot, tmp_path, monkeypatch
):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    typed = tmp_path / "qc.xlsx"
    suggested = []
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda _parent, _title, name, _filter: (suggested.append(name) or str(typed), ""),
    )
    workspace._choose_export_destination()
    qtbot.waitUntil(lambda: workspace.last_export_receipt is not None, timeout=3000)
    written = tmp_path / "qc.xlsx.csv"
    assert suggested == ["master_qc_list.csv"]
    assert workspace.last_export_receipt.destination == written
    assert not typed.exists()

    # The file window asked about qc.xlsx, not about this file.
    written.write_text("kept", encoding="utf-8")
    workspace._choose_export_destination()
    assert not workspace.export_task_controller.busy
    assert written.read_text(encoding="utf-8") == "kept"
    assert "qc.xlsx.csv 已经存在" in workspace.error_text


def test_export_action_runs_complete_result_in_background_and_reports_receipt(
    qtbot,
    tmp_path,
    monkeypatch,
):
    workspace = QtTableWorkspace(_source(), page_size=2)
    qtbot.addWidget(workspace)
    workspace.show()
    assert workspace.apply_sort_rules((SortRule("site", True), SortRule("age", False)))
    destination = tmp_path / "applied.csv"
    expected = _full_result_frame(workspace).loc[
        :, workspace.applied_state.columns.visible_columns
    ]
    before_state = workspace.applied_state
    before_result = workspace.result
    progress = []
    event_loop_ticks = []
    workspace.exportProgress.connect(
        lambda revision, completed, total: progress.append(
            (revision, completed, total)
        )
    )
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args, **_kwargs: (str(destination), "CSV files (*.csv)"),
    )
    real_export = workspace.export_service.export_applied_csv

    def delayed_export(*args, **kwargs):
        time.sleep(0.05)
        return real_export(*args, **kwargs)

    monkeypatch.setattr(workspace.export_service, "export_applied_csv", delayed_export)
    QTimer.singleShot(0, lambda: event_loop_ticks.append(True))

    workspace.export_action.trigger()

    assert workspace.export_task_controller.busy
    assert not workspace.export_action.isEnabled()
    assert workspace.cancel_export_action.isVisible()
    qtbot.waitUntil(
        lambda: (
            workspace.last_export_receipt is not None
            and workspace.export_action.isEnabled()
        ),
        timeout=3000,
    )

    actual = pd.read_csv(destination, encoding="utf-8")
    assert_frame_equal(actual, expected)
    assert len(actual) == workspace.result.matched_total
    assert event_loop_ticks == [True]
    assert progress[-1] == (
        before_state.revision,
        before_result.matched_total,
        before_result.matched_total,
    )
    assert workspace.last_export_receipt.rows == before_result.matched_total
    assert workspace.last_export_receipt.state_revision == before_state.revision
    assert "已导出 5 行" in workspace.export_status_label.text()
    assert workspace.export_action.isEnabled()
    assert not workspace.cancel_export_action.isVisible()
    assert workspace.applied_state is before_state
    assert workspace.result is before_result


def test_cancel_export_preserves_destination_and_restores_actions(
    qtbot,
    tmp_path,
    monkeypatch,
):
    source = pd.DataFrame(
        {
            "easyqcid": [f"S{index:04d}" for index in range(200)],
            "value": list(range(200)),
        }
    )
    workspace = QtTableWorkspace(source, page_size=5)
    qtbot.addWidget(workspace)
    workspace.show()
    destination = tmp_path / "existing.csv"
    original = b"trusted\n"
    destination.write_bytes(original)
    before_state = workspace.applied_state
    before_result = workspace.result
    progress = []
    workspace.exportProgress.connect(
        lambda _revision, completed, total: progress.append((completed, total))
    )
    real_get_window = workspace.service.get_window

    def delayed_window(*args, **kwargs):
        time.sleep(0.01)
        return real_get_window(*args, **kwargs)

    monkeypatch.setattr(workspace.service, "get_window", delayed_window)
    assert workspace.start_export(destination, chunk_size=1)
    qtbot.waitUntil(lambda: bool(progress), timeout=2000)

    workspace.cancel_export_action.trigger()

    qtbot.waitUntil(lambda: not workspace.export_task_controller.busy, timeout=3000)
    assert destination.read_bytes() == original
    assert list(tmp_path.glob(f".{destination.name}.*.partial")) == []
    assert "导出已取消" in workspace.export_status_label.text()
    assert workspace.last_export_receipt is None
    assert workspace.export_action.isEnabled()
    assert not workspace.cancel_export_action.isVisible()
    assert workspace.applied_state is before_state
    assert workspace.result is before_result


def test_export_failure_is_visible_and_keeps_existing_destination(
    qtbot,
    tmp_path,
    monkeypatch,
):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    destination = tmp_path / "existing.csv"
    original = b"trusted\n"
    destination.write_bytes(original)

    def fail_export(*_args, **_kwargs):
        raise TableExportError("synthetic export failure")

    monkeypatch.setattr(workspace.export_service, "export_applied_csv", fail_export)
    assert workspace.start_export(destination, chunk_size=1)
    qtbot.waitUntil(lambda: bool(workspace.error_text), timeout=2000)
    qtbot.waitUntil(lambda: not workspace.export_task_controller.busy, timeout=2000)

    assert destination.read_bytes() == original
    assert "synthetic export failure" in workspace.error_text
    assert "导出失败" in workspace.export_status_label.text()
    assert workspace.last_export_receipt is None
    assert workspace.export_action.isEnabled()
    assert not workspace.cancel_export_action.isVisible()


def test_export_keeps_captured_view_when_workspace_changes(
    qtbot,
    tmp_path,
    monkeypatch,
):
    workspace = QtTableWorkspace(_source(), page_size=2)
    qtbot.addWidget(workspace)
    workspace.show()
    assert workspace.apply_sort_rules((SortRule("site", True), SortRule("age", False)))
    destination = tmp_path / "captured.csv"
    captured_result = workspace.result
    captured_columns = workspace.applied_state.columns.visible_columns
    captured_frame = workspace.service.get_window(
        captured_result,
        0,
        captured_result.matched_total,
        captured_columns,
    ).dataframe
    entered = Event()
    release = Event()
    real_export = workspace.export_service.export_applied_csv

    def gated_export(*args, **kwargs):
        entered.set()
        assert release.wait(2)
        return real_export(*args, **kwargs)

    monkeypatch.setattr(workspace.export_service, "export_applied_csv", gated_export)
    assert workspace.start_export(destination, chunk_size=2)
    qtbot.waitUntil(entered.is_set, timeout=2000)

    try:
        assert workspace.apply_column_state(
            replace(workspace.applied_state.columns, hidden=("passed",))
        )
        assert workspace.apply_sort_rules((SortRule("age", True),))
        assert workspace.applied_state.revision > captured_result.state.revision
    finally:
        release.set()
    qtbot.waitUntil(lambda: workspace.last_export_receipt is not None, timeout=3000)

    assert_frame_equal(pd.read_csv(destination), captured_frame)
    assert workspace.last_export_receipt.columns == captured_columns
    assert (
        workspace.last_export_receipt.state_revision
        == captured_result.state.revision
    )
    assert workspace.result.state.revision > captured_result.state.revision


def test_running_export_rejects_second_request_and_disabled_shortcut(
    qtbot,
    tmp_path,
    monkeypatch,
):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    workspace.activateWindow()
    workspace.table_view.setFocus()
    first_destination = tmp_path / "first.csv"
    second_destination = tmp_path / "second.csv"
    entered = Event()
    release = Event()
    real_export = workspace.export_service.export_applied_csv
    dialog_calls = []

    def gated_export(*args, **kwargs):
        entered.set()
        assert release.wait(2)
        return real_export(*args, **kwargs)

    monkeypatch.setattr(workspace.export_service, "export_applied_csv", gated_export)
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args, **_kwargs: (dialog_calls.append(True) or "", ""),
    )
    assert workspace.start_export(first_destination, chunk_size=2)
    qtbot.waitUntil(entered.is_set, timeout=2000)

    try:
        assert not workspace.start_export(second_destination, chunk_size=2)
        assert "仍在运行" in workspace.error_text
        qtbot.keyClick(
            workspace.table_view,
            Qt.Key.Key_E,
            Qt.KeyboardModifier.ControlModifier,
        )
        assert dialog_calls == []
    finally:
        release.set()

    qtbot.waitUntil(lambda: workspace.last_export_receipt is not None, timeout=3000)
    assert workspace.last_export_receipt.destination == first_destination
    assert not second_destination.exists()


def test_closing_workspace_cancels_export_and_cleans_partial(
    qtbot,
    tmp_path,
    monkeypatch,
):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    destination = tmp_path / "existing.csv"
    original = b"trusted\n"
    destination.write_bytes(original)
    entered = Event()
    release = Event()
    real_get_window = workspace.service.get_window

    def gated_window(*args, **kwargs):
        # Only the export worker waits; the table itself also reads rows
        # (continuous scrolling) on the GUI thread while painting.
        if threading.current_thread() is not threading.main_thread():
            entered.set()
            assert release.wait(2)
        return real_get_window(*args, **kwargs)

    monkeypatch.setattr(workspace.service, "get_window", gated_window)
    assert workspace.start_export(destination, chunk_size=1)
    qtbot.waitUntil(entered.is_set, timeout=2000)
    assert list(tmp_path.glob(f".{destination.name}.*.partial"))

    try:
        workspace.close()
        assert not workspace.export_task_controller.busy
    finally:
        release.set()
    qtbot.waitUntil(
        lambda: not list(tmp_path.glob(f".{destination.name}.*.partial")),
        timeout=3000,
    )

    assert destination.read_bytes() == original
    assert workspace.last_export_receipt is None


def test_filter_draft_cancel_apply_and_invalid_input_preserve_last_result(qtbot):
    source = _source()
    original = source.copy(deep=True)
    workspace = QtTableWorkspace(source, page_size=2)
    qtbot.addWidget(workspace)

    workspace.begin_filter_edit()
    workspace.set_filter_draft((FilterCondition("site", "==", "A", "site-a"),))
    workspace.cancel_filter_draft()
    assert workspace.applied_state.conditions == ()

    workspace.begin_filter_edit()
    workspace.set_filter_draft((FilterCondition("site", "==", "A", "site-a"),))
    assert workspace.apply_filter_draft()
    valid_revision = workspace.applied_state.revision
    valid_ids = _full_result_frame(workspace)["easyqcid"].tolist()
    assert valid_ids == ["SUB001", "SUB003", "SUB005"]
    assert workspace.filter_count == 1
    assert workspace.applied_chip_texts == ("site 等于 A",)

    workspace.begin_filter_edit()
    workspace.set_filter_draft((FilterCondition("age", ">", "not-a-number", "bad"),))
    assert not workspace.apply_filter_draft()
    assert workspace.applied_state.revision == valid_revision
    assert _full_result_frame(workspace)["easyqcid"].tolist() == valid_ids
    assert "数值" in workspace.error_text
    assert_frame_equal(source, original)


def test_filter_dialog_cancel_reset_apply_and_inline_error_are_transactional(qtbot):
    source = _source()
    original = source.copy(deep=True)
    workspace = QtTableWorkspace(source, page_size=2)
    qtbot.addWidget(workspace)
    initial_state = workspace.applied_state
    initial_result = workspace.result

    dialog = workspace.open_filter_dialog()
    assert workspace.draft_state is None
    reset_draft = FilterExpression(
        "all",
        (
            FilterGroup(
                "temporary",
                "all",
                (FilterCondition("site", "==", "B", "temporary-site"),),
            ),
        ),
    )
    dialog.editor.set_expression(reset_draft)
    assert workspace.draft_state is None
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Reset),
        Qt.MouseButton.LeftButton,
    )
    assert dialog.editor.expression() == FilterExpression()
    assert workspace.applied_state is initial_state
    assert workspace.result is initial_result
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Cancel),
        Qt.MouseButton.LeftButton,
    )
    assert workspace.applied_state is initial_state
    assert workspace.result is initial_result

    dialog = workspace.open_filter_dialog()
    dialog.editor.set_expression(reset_draft)
    dialog.close()
    assert workspace.filter_dialog is None
    assert workspace.applied_state is initial_state
    assert workspace.result is initial_result

    valid = FilterExpression(
        "any",
        (
            FilterGroup(
                "site-a",
                "all",
                (FilterCondition("site", "==", "A", "site-is-a"),),
            ),
            FilterGroup(
                "older",
                "all",
                (FilterCondition("age", ">", 32, "age-over-32"),),
            ),
        ),
    )
    dialog = workspace.open_filter_dialog()
    dialog.editor.set_expression(valid)
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    assert workspace.applied_state.revision == initial_state.revision + 1
    assert workspace.applied_state.filter == valid
    assert _full_result_frame(workspace)["easyqcid"].tolist() == [
        "SUB001",
        "SUB003",
        "SUB005",
    ]

    before_state = workspace.applied_state
    before_result = workspace.result
    invalid = FilterExpression(
        "all",
        (
            FilterGroup(
                "invalid-values",
                "all",
                (FilterCondition("age", ">", "not-a-number", "bad-age"),),
            ),
        ),
    )
    dialog = workspace.open_filter_dialog()
    dialog.editor.set_expression(invalid)
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    row = dialog.editor.group_editors[0].condition_rows[0]
    assert dialog.isVisible()
    assert "数值" in row.error_text
    assert workspace.applied_state is before_state
    assert workspace.result is before_result
    assert_frame_equal(source, original)


def test_source_replacement_rejects_an_open_filter_draft(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    dialog = workspace.open_filter_dialog()
    dialog.editor.set_expression(
        FilterExpression(
            "all",
            (
                FilterGroup(
                    "temporary",
                    "all",
                    (FilterCondition("site", "==", "B", "temporary-site"),),
                ),
            ),
        )
    )

    refreshed = _source().assign(extra=[1, 2, 3, 4, 5])
    workspace.replace_service(TableViewService(refreshed), preserve_state=True)

    assert workspace.filter_dialog is None
    assert dialog.result() == dialog.DialogCode.Rejected
    assert workspace.draft_state is None
    assert workspace.applied_state.conditions == ()
    assert workspace.result.matched_total == len(refreshed)


def test_source_replacement_preserves_compatible_grouped_filter_semantics(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    expression = FilterExpression(
        "any",
        (
            FilterGroup(
                "site-a",
                "all",
                (FilterCondition("site", "==", "A", "site-is-a"),),
            ),
            FilterGroup(
                "older",
                "all",
                (FilterCondition("age", ">", 32, "age-over-32"),),
            ),
        ),
    )
    dialog = workspace.open_filter_dialog()
    dialog.editor.set_expression(expression)
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )

    refreshed = _source().drop(columns="age")
    workspace.replace_service(TableViewService(refreshed), preserve_state=True)

    assert workspace.applied_state.filter == FilterExpression(
        "any",
        (
            FilterGroup(
                "site-a",
                "all",
                (FilterCondition("site", "==", "A", "site-is-a"),),
            ),
        ),
    )
    assert _full_result_frame(workspace)["easyqcid"].tolist() == [
        "SUB001",
        "SUB003",
        "SUB005",
    ]


def test_filter_dialog_background_failure_preserves_applied_view(qtbot, monkeypatch):
    workspace = QtTableWorkspace(_source(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    before_state = workspace.applied_state
    before_result = workspace.result

    def fail_query(_state):
        raise TableViewError("synthetic filter background failure")

    monkeypatch.setattr(workspace.service, "apply_state", fail_query)
    dialog = workspace.open_filter_dialog()
    dialog.editor.set_expression(
        FilterExpression(
            "all",
            (
                FilterGroup(
                    "site-a",
                    "all",
                    (FilterCondition("site", "==", "A", "site-is-a"),),
                ),
            ),
        )
    )
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    qtbot.waitUntil(lambda: bool(workspace.error_text), timeout=2000)
    qtbot.waitUntil(lambda: not workspace.task_controller.busy, timeout=2000)

    assert workspace.filter_dialog is None
    assert workspace.applied_state is before_state
    assert workspace.result is before_result
    assert "synthetic filter background failure" in workspace.error_text


def test_filter_button_opens_integrated_inspector_and_apply_commits_once(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()

    qtbot.mouseClick(workspace.filter_button, Qt.MouseButton.LeftButton)
    assert workspace.view_inspector.isVisible()
    assert workspace.inspector_tabs.currentWidget() is workspace.inspector_filter_panel
    assert workspace.filter_dialog is None

    expression = FilterExpression(
        "all",
        (
            FilterGroup(
                "site",
                "all",
                (FilterCondition("site", "==", "A", "site-a"),),
            ),
            FilterGroup(
                "age",
                "all",
                (FilterCondition("age", ">", 28, "age-28"),),
            ),
        ),
    )
    workspace.inspector_filter_panel.set_expression(expression)
    qtbot.mouseClick(workspace.inspector_apply_button, Qt.MouseButton.LeftButton)
    assert workspace.view_inspector.isHidden()
    revision = workspace.applied_state.revision

    assert workspace.remove_applied_condition("site-a")
    assert workspace.applied_state.revision == revision + 1
    assert workspace.applied_state.filter == FilterExpression(
        "all",
        (
            FilterGroup(
                "age",
                "all",
                (FilterCondition("age", ">", 28.0, "age-28"),),
            ),
        ),
    )


def test_multi_sort_header_state_and_column_layout_are_applied(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    rules = (SortRule("site", True), SortRule("age", False))
    workspace.table_view.setColumnWidth(1, 211)

    assert workspace.apply_sort_rules(rules)
    assert _full_result_frame(workspace)["easyqcid"].tolist() == [
        "SUB005",
        "SUB001",
        "SUB003",
        "SUB002",
        "SUB004",
    ]
    assert "1 site ↑" in workspace.sort_status_label.text()
    assert "2 age ↓" in workspace.sort_status_label.text()
    assert workspace.table_view.horizontalHeader().sortIndicatorSection() == 1
    assert workspace.table_model.headerData(1, Qt.Horizontal, Qt.ToolTipRole) == "排序优先级 1 · 升序"
    assert workspace.applied_state.columns.width_for("site") == 211

    columns = ColumnViewState(
        order=("easyqcid", "age", "site", "passed"),
        hidden=("passed",),
        pinned=("easyqcid",),
    )
    assert workspace.apply_column_state(columns)
    assert tuple(workspace.table_model.snapshot().columns) == ("easyqcid", "age", "site")
    assert workspace.pinned_view is not None
    assert workspace.pinned_view.isColumnHidden(0) is False
    assert workspace.table_view.isColumnHidden(0) is True
    assert workspace.applied_state.columns.width_for("site") == 211


def test_sort_dialog_cancel_duplicate_and_apply_are_transactional(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    initial_state = workspace.applied_state
    initial_result = workspace.result

    dialog = workspace.open_sort_dialog()
    assert dialog is not None and dialog.isVisible()
    dialog.editor.set_rules((SortRule("site", True),))
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Reset),
        Qt.MouseButton.LeftButton,
    )
    assert dialog.editor.rules() == ()
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Cancel),
        Qt.MouseButton.LeftButton,
    )
    assert workspace.applied_state is initial_state
    assert workspace.result is initial_result

    dialog = workspace.open_sort_dialog()
    dialog.editor.set_rules((SortRule("site", True), SortRule("site", False)))
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    assert dialog.isVisible()
    assert workspace.applied_state is initial_state
    assert workspace.result is initial_result

    dialog.editor.set_rules((SortRule("site", True), SortRule("age", False)))
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    assert workspace.sort_dialog is None
    assert workspace.applied_state.revision == initial_state.revision + 1
    assert workspace.applied_state.sort_rules == (
        SortRule("site", True),
        SortRule("age", False),
    )
    assert _full_result_frame(workspace)["easyqcid"].tolist() == [
        "SUB005",
        "SUB001",
        "SUB003",
        "SUB002",
        "SUB004",
    ]


def test_columns_dialog_cancel_reset_and_apply_are_transactional(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    initial_state = workspace.applied_state
    initial_result = workspace.result

    dialog = workspace.open_columns_dialog()
    modified = ColumnViewState(
        order=("easyqcid", "age", "site", "passed"),
        hidden=("passed",),
        pinned=("easyqcid", "age"),
    )
    dialog.editor.set_state(modified)
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Reset),
        Qt.MouseButton.LeftButton,
    )
    assert dialog.editor.state().order == workspace.initial_state.columns.order
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Cancel),
        Qt.MouseButton.LeftButton,
    )
    assert workspace.applied_state is initial_state
    assert workspace.result is initial_result

    dialog = workspace.open_columns_dialog()
    dialog.editor.set_state(modified)
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    assert workspace.columns_dialog is None
    assert workspace.applied_state.revision == initial_state.revision + 1
    assert workspace.applied_state.columns.order == modified.order
    assert workspace.applied_state.columns.hidden == modified.hidden
    assert workspace.applied_state.columns.pinned == modified.pinned


def test_sort_and_columns_buttons_share_one_draft_inspector_and_cancel(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()

    initial_state = workspace.applied_state
    assert workspace.view_inspector.isHidden()
    qtbot.mouseClick(workspace.sort_button, Qt.MouseButton.LeftButton)
    assert workspace.view_inspector.isVisible()
    assert workspace.inspector_tabs.currentWidget() is workspace.inspector_sort_panel
    workspace.inspector_sort_panel.set_rules((SortRule("site", True),))
    qtbot.mouseClick(workspace.columns_button, Qt.MouseButton.LeftButton)
    assert workspace.inspector_tabs.currentWidget() is workspace.inspector_columns_panel
    assert workspace.inspector_sort_panel.rules() == (SortRule("site", True),)
    qtbot.mouseClick(workspace.inspector_cancel_button, Qt.MouseButton.LeftButton)
    assert workspace.view_inspector.isHidden()
    assert workspace.applied_state is initial_state


def test_integrated_inspector_applies_all_three_drafts_in_one_revision(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    initial_revision = workspace.applied_state.revision

    qtbot.mouseClick(workspace.filter_button, Qt.MouseButton.LeftButton)
    workspace.inspector_filter_panel.set_expression(
        FilterExpression(
            "all",
            (
                FilterGroup(
                    "site-a",
                    "all",
                    (FilterCondition("site", "==", "A", "site-a"),),
                ),
            ),
        )
    )
    workspace.inspector_sort_panel.set_rules((SortRule("age", False),))
    workspace.inspector_columns_panel.set_state(
        ColumnViewState(
            order=("easyqcid", "age", "site", "passed"),
            hidden=("passed",),
            pinned=("easyqcid",),
        )
    )

    qtbot.mouseClick(workspace.inspector_apply_button, Qt.MouseButton.LeftButton)

    assert workspace.applied_state.revision == initial_revision + 1
    assert workspace.applied_state.sort_rules == (SortRule("age", False),)
    assert workspace.applied_state.columns.hidden == ("passed",)
    assert _full_result_frame(workspace)["easyqcid"].tolist() == [
        "SUB005",
        "SUB001",
        "SUB003",
    ]


def test_source_replacement_closes_inspector_and_rebuilds_its_schema(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    qtbot.mouseClick(workspace.sort_button, Qt.MouseButton.LeftButton)
    workspace.inspector_sort_panel.set_rules((SortRule("age", False),))

    refreshed = _source().drop(columns="age")
    workspace.replace_service(TableViewService(refreshed), preserve_state=True)

    assert workspace.view_inspector.isHidden()
    assert workspace.inspector_columns_panel.state().order == (
        "easyqcid",
        "site",
        "passed",
    )
    assert workspace.inspector_sort_panel.rules() == ()


def test_integrated_inspector_reset_close_and_no_table_qc_launch_surface(qtbot):
    opened = []
    workspace = QtTableWorkspace(_source(), on_open_qc=opened.append)
    qtbot.addWidget(workspace)
    workspace.resize(760, 560)
    workspace.show()

    assert workspace.findChild(QLabel, "tableTitle") is None
    assert not workspace.open_qc_action.isVisible()
    assert workspace.open_qc_action not in workspace.action_toolbar.actions()
    qtbot.mouseClick(workspace.filter_button, Qt.MouseButton.LeftButton)
    workspace.inspector_filter_panel.set_expression(
        FilterExpression(
            "all",
            (
                FilterGroup(
                    "site-a",
                    "all",
                    (FilterCondition("site", "==", "A", "site-a"),),
                ),
            ),
        )
    )
    qtbot.mouseClick(workspace.inspector_reset_button, Qt.MouseButton.LeftButton)
    assert workspace.inspector_filter_panel.expression() == FilterExpression()
    qtbot.mouseClick(workspace.inspector_close_button, Qt.MouseButton.LeftButton)
    assert workspace.view_inspector.isHidden()
    assert workspace.applied_state == workspace.initial_state

    index = workspace.table_model.index(0, 0)
    workspace.table_view.doubleClicked.emit(index)
    workspace.pinned_view.doubleClicked.emit(index)
    assert opened == []

    workspace.resize(640, 520)
    qtbot.waitUntil(lambda: workspace.width() == 640)
    qtbot.mouseClick(workspace.columns_button, Qt.MouseButton.LeftButton)
    assert workspace.workspace_splitter.isVisible()
    assert workspace.view_inspector.isVisible()
    assert workspace.inspector_apply_button.isVisible()


def test_a_refresh_keeps_open_drafts_while_the_columns_are_the_same(qtbot):
    """A rating saved in a QC window replaces the table; what is half typed
    in another window of it is not lost to that."""

    workspace = QtTableWorkspace(_source(), derive_column_callback=lambda *_a: "x")
    qtbot.addWidget(workspace)
    sort_dialog = workspace.open_sort_dialog()
    sort_dialog.editor.set_rules((SortRule("age", False),))
    derived = workspace.open_derived_column_dialog()
    derived.name_edit.setText("half_typed")
    workspace.open_filter_inspector()

    workspace.replace_service(TableViewService(_source()), preserve_state=True)
    assert workspace.sort_dialog is sort_dialog and sort_dialog.isVisible()
    assert workspace.derived_column_dialog is derived
    assert derived.name_edit.text() == "half_typed"
    assert not workspace.view_inspector.isHidden()
    assert workspace.apply_view_inspector()
    sort_dialog.applyRequested.emit(sort_dialog.editor.rules())
    assert workspace.applied_state.sort_rules == (SortRule("age", False),)

    # Another project's table is something else.
    workspace.replace_service(TableViewService(_source()), preserve_state=False)
    assert workspace.derived_column_dialog is None


def test_a_closed_new_column_window_is_destroyed(qtbot):
    workspace = QtTableWorkspace(_source(), derive_column_callback=lambda *_a: "x")
    qtbot.addWidget(workspace)
    dialog = workspace.open_derived_column_dialog()
    dialog.reject()
    qtbot.waitUntil(lambda: not isValid(dialog), timeout=3000)


def test_two_changes_while_a_query_runs_both_count(qtbot):
    source = _source()
    workspace = QtTableWorkspace(source, background_row_threshold=1)
    qtbot.addWidget(workspace)
    workspace.set_filter_draft((FilterCondition("site", "notna", None, "c1"),))
    assert workspace.apply_filter_draft()
    assert workspace.task_controller.busy
    assert workspace.apply_sort_rules((SortRule("age", False),))
    qtbot.waitUntil(lambda: not workspace.task_controller.busy, timeout=3000)
    assert workspace.applied_state.sort_rules == (SortRule("age", False),)
    assert [item.column for item in workspace.applied_state.conditions] == ["site"]


def test_source_replacement_rejects_open_sort_and_columns_drafts(qtbot):
    other = _source().assign(extra=1)
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    sort_dialog = workspace.open_sort_dialog()
    sort_dialog.editor.set_rules((SortRule("age", False),))

    workspace.replace_service(TableViewService(other), preserve_state=True)
    assert workspace.sort_dialog is None
    assert sort_dialog.result() == sort_dialog.DialogCode.Rejected

    columns_dialog = workspace.open_columns_dialog()
    columns_dialog.editor.set_state(
        ColumnViewState(
            order=("easyqcid", "age", "site", "passed", "extra"),
            pinned=("easyqcid",),
        )
    )
    workspace.replace_service(TableViewService(_source()), preserve_state=True)
    assert workspace.columns_dialog is None
    assert columns_dialog.result() == columns_dialog.DialogCode.Rejected


def test_header_click_and_shift_click_keep_the_fast_sort_path(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.resize(900, 600)
    workspace.show()
    header = workspace.table_view.horizontalHeader()

    site_position = header.sectionViewportPosition(1) + 8
    age_position = header.sectionViewportPosition(2) + 8
    qtbot.mouseClick(
        header.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        header.viewport().rect().topLeft() + QPoint(site_position, 8),
    )
    qtbot.mouseClick(
        header.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
        header.viewport().rect().topLeft() + QPoint(age_position, 8),
    )

    assert workspace.applied_state.sort_rules == (
        SortRule("site", True),
        SortRule("age", True),
    )


def test_sort_dialog_background_failure_preserves_applied_view(qtbot, monkeypatch):
    workspace = QtTableWorkspace(_source(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    before_state = workspace.applied_state
    before_result = workspace.result

    def fail_query(_state):
        raise TableViewError("synthetic sort dialog background failure")

    monkeypatch.setattr(workspace.service, "apply_state", fail_query)
    dialog = workspace.open_sort_dialog()
    dialog.editor.set_rules((SortRule("age", False),))
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    qtbot.waitUntil(lambda: bool(workspace.error_text), timeout=2000)
    qtbot.waitUntil(lambda: not workspace.task_controller.busy, timeout=2000)

    assert workspace.sort_dialog is None
    assert workspace.applied_state is before_state
    assert workspace.result is before_result
    assert "synthetic sort dialog background failure" in workspace.error_text


def test_easyqcid_cannot_be_hidden_or_unpinned(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    before = workspace.applied_state

    hidden = replace(before.columns, hidden=("easyqcid",))
    assert not workspace.apply_column_state(hidden)
    assert workspace.applied_state == before
    assert "easyqcid" in workspace.error_text

    unpinned = replace(before.columns, pinned=())
    assert not workspace.apply_column_state(unpinned)
    assert workspace.applied_state == before


def test_exact_find_and_selection_restore_use_full_result(qtbot):
    workspace = QtTableWorkspace(_source(), page_size=2)
    qtbot.addWidget(workspace)

    # Every row scrolls; the old page size no longer limits what is shown.
    assert workspace.visible_range == (1, 5)
    assert workspace.table_model.rowCount() == 5
    assert workspace.find_identity_exact("SUB005")
    assert workspace.selected_source_position == 4
    assert workspace.table_view.selectionModel().selectedIndexes()[0].row() == 4
    assert workspace.table_view.selectionModel().selectedIndexes()

    assert workspace.apply_sort_rules((SortRule("age", False),))
    assert workspace.selected_source_position == 4
    assert workspace.table_model.row_reference(0).easyqcid == "SUB005"
    assert workspace.table_view.selectionModel().selectedIndexes()[0].row() == 0
    assert "5 / 5" in workspace.count_label.text()


def test_filtered_out_selection_never_moves_to_another_subject(qtbot):
    workspace = QtTableWorkspace(_source(), page_size=5)
    qtbot.addWidget(workspace)
    assert workspace.select_source_position(1)
    assert workspace.table_model.row_reference(1).easyqcid == "SUB002"

    workspace.begin_filter_edit()
    workspace.set_filter_draft((FilterCondition("site", "==", "A", "site-a"),))
    assert workspace.apply_filter_draft()

    assert workspace.selected_source_position == 1
    assert workspace.selection_outside_view
    assert workspace.table_view.selectionModel().selectedIndexes() == []
    assert not workspace.open_selected_qc()


def test_open_qc_accepts_only_current_unique_nonblank_identity(qtbot):
    opened: list[str] = []
    workspace = QtTableWorkspace(_source(), on_open_qc=opened.append)
    qtbot.addWidget(workspace)
    assert workspace.select_source_position(2)
    old_reference = workspace.table_model.row_reference(2)

    assert workspace.open_selected_qc()
    assert opened == ["SUB003"]

    assert workspace.apply_sort_rules((SortRule("age", False),))
    assert not workspace.open_qc_reference(old_reference)
    assert opened == ["SUB003"]
    assert "失效" in workspace.error_text


def test_open_qc_blocks_blank_and_duplicate_easyqcid(qtbot):
    for source, expected in (
        (pd.DataFrame({"easyqcid": ["  "], "value": [1]}), "为空"),
        (pd.DataFrame({"easyqcid": ["SUB001", "SUB001"], "value": [1, 2]}), "不唯一"),
    ):
        opened: list[str] = []
        workspace = QtTableWorkspace(source, on_open_qc=opened.append)
        qtbot.addWidget(workspace)
        assert workspace.select_source_position(0)

        assert not workspace.open_selected_qc()
        assert expected in workspace.error_text
        assert opened == []


def test_large_table_apply_runs_revision_safe_background_query(qtbot):
    workspace = QtTableWorkspace(
        _source(),
        page_size=2,
        background_row_threshold=1,
    )
    qtbot.addWidget(workspace)
    workspace.begin_filter_edit()
    workspace.set_filter_draft((FilterCondition("site", "==", "A", "site-a"),))

    assert workspace.apply_filter_draft()
    qtbot.waitUntil(lambda: workspace.result.matched_total == 3, timeout=2000)
    qtbot.waitUntil(lambda: not workspace.task_controller.busy, timeout=2000)

    assert workspace.applied_state.conditions[0].value == "A"
    assert not workspace.task_controller.busy
    assert "3 / 5" in workspace.count_label.text()


def test_large_table_validation_error_stays_synchronous_and_preserves_result(qtbot):
    workspace = QtTableWorkspace(_source(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    before_state = workspace.applied_state
    before_result = workspace.result
    invalid_columns = replace(before_state.columns, pinned=())

    assert not workspace.apply_column_state(invalid_columns)

    assert workspace.applied_state == before_state
    assert workspace.result is before_result
    assert not workspace.task_controller.busy
    assert "easyqcid" in workspace.error_text


def test_large_table_background_error_preserves_last_applied_result(qtbot, monkeypatch):
    workspace = QtTableWorkspace(_source(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    before_state = workspace.applied_state
    before_result = workspace.result

    def fail_query(_state):
        raise TableViewError("synthetic background failure")

    monkeypatch.setattr(workspace.service, "apply_state", fail_query)

    assert workspace.apply_sort_rules((SortRule("age", False),))
    assert workspace.task_controller.busy
    assert "正在应用" in workspace.count_label.text()
    qtbot.waitUntil(lambda: bool(workspace.error_text), timeout=2000)
    qtbot.waitUntil(lambda: not workspace.task_controller.busy, timeout=2000)

    assert workspace.applied_state == before_state
    assert workspace.result is before_result
    assert "synthetic background failure" in workspace.error_text


def test_small_table_query_error_preserves_last_applied_result(qtbot, monkeypatch):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    before_state = workspace.applied_state
    before_result = workspace.result

    def fail_query(_state):
        raise TableViewError("synthetic synchronous failure")

    monkeypatch.setattr(workspace.service, "apply_state", fail_query)

    assert not workspace.apply_sort_rules((SortRule("age", False),))
    assert workspace.applied_state == before_state
    assert workspace.result is before_result
    assert "synthetic synchronous failure" in workspace.error_text


def test_prepared_source_replacement_preserves_compatible_view_and_identity(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.begin_filter_edit()
    workspace.set_filter_draft((FilterCondition("site", "==", "A", "site-a"),))
    assert workspace.apply_filter_draft()
    assert workspace.apply_sort_rules((SortRule("age", False),))
    assert workspace.apply_column_state(
        ColumnViewState(
            order=("easyqcid", "age", "site", "passed"),
            hidden=("passed",),
            pinned=("easyqcid", "age"),
        )
    )
    assert workspace.find_identity_exact("SUB003")

    refreshed = _source().copy()
    refreshed["AnatQC.rater1.score1"] = ["Good", None, "Fair", None, "Poor"]
    workspace.replace_service(TableViewService(refreshed), preserve_state=True)

    assert workspace.applied_state.conditions == (
        FilterCondition("site", "==", "A", "site-a"),
    )
    assert workspace.applied_state.sort_rules == (SortRule("age", False),)
    assert workspace.applied_state.columns.pinned == ("easyqcid", "age")
    assert workspace.applied_state.columns.hidden == ("passed",)
    assert workspace.applied_state.columns.order[:2] == ("easyqcid", "age")
    assert _full_result_frame(workspace)["easyqcid"].tolist() == [
        "SUB005",
        "SUB001",
        "SUB003",
    ]
    assert "AnatQC.rater1.score1" in workspace.applied_state.columns.order
    assert workspace.table_model.row_reference(2).easyqcid == "SUB003"


def test_workspace_composite_row_key_allows_repeated_easyqcid_for_exact_menu(
    qtbot,
) -> None:
    source = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB001", "SUB002"],
            "module_name": ["AnatQC", "FuncQC", "AnatQC"],
            "rater": ["rater1", "rater2", "rater1"],
            "score1": ["Good", "Fair", "Poor"],
        }
    )
    provided = []
    workspace = QtTableWorkspace(
        source,
        row_key_columns=("easyqcid", "module_name", "rater"),
        row_context_provider=lambda identity: provided.append(identity)
        or QcRowContext(identity, (), ()),
        on_open_qc_module=lambda _identity, _entry: None,
        on_open_qc_record=lambda _entry: None,
    )
    qtbot.addWidget(workspace)
    workspace.resize(900, 600)
    workspace.show()

    index = workspace.table_model.index(1, 0)
    workspace._open_row_context_menu(
        workspace.pinned_view,
        workspace.pinned_view.visualRect(index).center(),
    )

    assert workspace.row_key_columns == ("easyqcid", "module_name", "rater")
    assert provided == ["SUB001"]
    assert workspace.active_row_context_menu is not None
    assert workspace.active_row_context_menu.context.easyqcid == "SUB001"
    assert workspace.error_text == ""


def test_workspace_composite_row_key_rejects_duplicate_or_stale_exact_row(
    qtbot,
) -> None:
    duplicate = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB001"],
            "module_name": ["AnatQC", "AnatQC"],
            "rater": ["rater1", "rater1"],
        }
    )
    calls = []
    workspace = QtTableWorkspace(
        duplicate,
        row_key_columns=("easyqcid", "module_name", "rater"),
        row_context_provider=lambda identity: calls.append(identity)
        or QcRowContext(identity, (), ()),
        on_open_qc_module=lambda _identity, _entry: None,
        on_open_qc_record=lambda _entry: None,
    )
    qtbot.addWidget(workspace)
    workspace.resize(900, 600)
    workspace.show()
    index = workspace.table_model.index(0, 0)

    workspace._open_row_context_menu(
        workspace.pinned_view,
        workspace.pinned_view.visualRect(index).center(),
    )

    assert calls == []
    assert workspace.active_row_context_menu is None
    assert "不唯一" in workspace.error_text


def test_workspace_captures_width_aware_state_and_updates_row_key_contract(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.table_view.setColumnWidth(1, 211)

    captured = workspace.capture_state()
    workspace.set_row_key_columns(("easyqcid", "site"))

    assert captured.columns.width_for("site") == 211
    assert workspace.row_key_columns == ("easyqcid", "site")
    with pytest.raises(ValueError, match="easyqcid"):
        workspace.set_row_key_columns(("site",))


# ---- The column fit: the first screen at once, the rest between frames (H-4) ----

WIDE_ROWS = 200  # more than the 120 rows the fit samples
WIDE_COLUMNS = 301


def _pre_fix_column_width(view, section: int) -> int:
    """``content_column_width`` as it was before the fix, on the view it is given.

    Copied from the baseline snapshot (audit_fix_baseline_20261217): every
    sampled cell is read on its own through ``model.data()``. It is computed
    here and now on the same view, so it follows the platform's font, and no
    test below asserts a pixel count. For the record only: on Linux/offscreen
    ("Sans Serif" 9pt, horizontalAdvance("0123456789") == 67) the baseline
    gave 108 for easyqcid and then 337, 340, 119, 117, 107, 181 repeating
    for ``_wide_source``.
    """

    model = view.model()
    if model is None or not 0 <= section < model.columnCount():
        return FIT_MIN_WIDTH
    header_metrics = view.horizontalHeader().fontMetrics()
    header_text = str(model.headerData(section, Qt.Horizontal, Qt.DisplayRole) or "")
    # Header text is semibold and may carry a sort arrow.
    widest = int(header_metrics.horizontalAdvance(header_text) * 1.08) + 18
    metrics = view.fontMetrics()
    for row in range(min(FIT_SAMPLE_ROWS, model.rowCount())):
        text = model.data(model.index(row, section), Qt.DisplayRole)
        if text:
            widest = max(widest, metrics.horizontalAdvance(str(text)))
            if widest >= FIT_MAX_WIDTH:
                break
    return max(FIT_MIN_WIDTH, min(FIT_MAX_WIDTH, widest + FIT_PADDING))


def _pre_fix_widths(workspace: QtTableWorkspace) -> list[int]:
    """What the pre-fix fit gives every column of the table, computed here and now."""

    return [
        _pre_fix_column_width(workspace.table_view, section)
        for section in range(workspace.table_model.columnCount())
    ]


def _wide_source(columns: int = WIDE_COLUMNS, rows: int = WIDE_ROWS) -> pd.DataFrame:
    """A table wide enough to run off any screen, with every kind of content the fit must tell apart."""

    data = {"easyqcid": [f"SUB{index:04d}" for index in range(rows)]}
    for column in range(1, columns):
        kind = column % 6
        if kind == 0:  # short cells: the header decides
            data[f"header_decides_{column:03d}"] = [
                "x" if index % 2 else "" for index in range(rows)
            ]
        elif kind == 1:  # the widest text is in row 99; rows 120+ are wider but never sampled
            data[f"text_{column:03d}"] = [
                "v" + "x" * (index % 50 + (50 if index >= 120 else 0))
                for index in range(rows)
            ]
        elif kind == 2:  # longer than the maximum: clamped
            data[f"long_{column:03d}"] = ["W" * (100 + column)] * rows
        elif kind == 3:  # whole numbers
            data[f"count_{column:03d}"] = [index * column for index in range(rows)]
        elif kind == 4:  # numbers with gaps
            data[f"score_{column:03d}"] = [
                index / 4 if index % 3 else float("nan") for index in range(rows)
            ]
        else:  # True / False
            data[f"flag_{column:03d}"] = [index % 2 == 0 for index in range(rows)]
    return pd.DataFrame(data)


def _shown_workspace(qtbot, source, *, size=(1200, 760), initial_state=None):
    workspace = QtTableWorkspace(source, initial_state=initial_state)
    qtbot.addWidget(workspace)
    workspace.resize(*size)
    workspace.show()
    return workspace


def _column_widths(workspace: QtTableWorkspace) -> list[int]:
    """Every column's width, read from the view that shows it."""

    pinned = set(workspace.applied_state.columns.pinned)
    return [
        (workspace.pinned_view if str(column) in pinned else workspace.table_view).columnWidth(
            section
        )
        for section, column in enumerate(workspace.table_model.column_names())
    ]


def _off_screen_sections(workspace: QtTableWorkspace) -> list[int]:
    """Table columns that are not inside the viewport: scrolled past, or right of its edge."""

    view = workspace.table_view
    pinned = set(workspace.applied_state.columns.pinned)
    header = view.horizontalHeader()
    width = view.viewport().width()
    return [
        section
        for section, column in enumerate(workspace.table_model.column_names())
        if str(column) not in pinned
        and not 0 <= header.sectionViewportPosition(section) < width
    ]


def _waiting_sections(workspace: QtTableWorkspace) -> list[int]:
    """Off-screen columns that have not been fitted yet: still at the placeholder."""

    view = workspace.table_view
    return [
        section
        for section in _off_screen_sections(workspace)
        if view.columnWidth(section) == LEGACY_DEFAULT_COLUMN_WIDTH
    ]


def _let_the_fit_finish(qtbot, workspace: QtTableWorkspace) -> None:
    """Run the event loop until every column has its fitted width."""

    qtbot.waitUntil(
        lambda: not workspace._column_fit_timer.isActive(), timeout=15000
    )


def _slow_column_reads(
    monkeypatch, workspace: QtTableWorkspace, seconds: float = 0.004
) -> list[int]:
    """Make every column the fit reads from now on cost ``seconds`` of real time.

    Returns the columns read so far, so a test can count the fit's work.
    """

    read: list[int] = []
    real = workspace.table_model.display_texts

    def slow(column: int, rows: int) -> list[str]:
        read.append(column)
        time.sleep(seconds)
        return real(column, rows)

    monkeypatch.setattr(workspace.table_model, "display_texts", slow)
    return read


def test_wide_table_shows_the_first_screen_at_its_pre_fix_widths(qtbot):
    workspace = _shown_workspace(qtbot, _wide_source())
    off_screen = _off_screen_sections(workspace)
    assert off_screen, "the table has to run off the screen"

    widths = _column_widths(workspace)
    on_screen = [section for section in range(WIDE_COLUMNS) if section not in off_screen]
    assert [widths[section] for section in on_screen] == [
        _pre_fix_column_width(workspace.table_view, section) for section in on_screen
    ]
    # The render did not measure the whole table: off-screen columns wait.
    assert _waiting_sections(workspace)


def test_narrow_table_fits_every_column_in_the_render(qtbot):
    workspace = _shown_workspace(qtbot, _wide_source(columns=7), size=(1600, 760))
    assert not _off_screen_sections(workspace)
    assert not workspace._column_fit_timer.isActive()
    # The last column stretches to the table's edge; the others are as before.
    widths = _column_widths(workspace)
    expected = _pre_fix_widths(workspace)
    assert widths[:-1] == expected[:-1]
    assert widths[-1] >= expected[-1]


def test_off_screen_columns_arrive_in_bounded_frames_after_the_render(
    qtbot,
    monkeypatch,
):
    from gui_qt.table_workspace import COLUMN_FIT_FRAME_BUDGET_MS

    workspace = _shown_workspace(qtbot, _wide_source(columns=61))
    # Hold the fit while the first layout settles, then count from a steady screen.
    workspace._column_fit_timer.stop()
    QCoreApplication.processEvents()
    waiting = _waiting_sections(workspace)
    limit = COLUMN_FIT_FRAME_BUDGET_MS // 4 + 1  # what one frame can hold at 4 ms a column
    assert len(waiting) > limit
    read = _slow_column_reads(monkeypatch, workspace)
    fitted_after_frame: list[int] = []
    workspace._column_fit_timer.timeout.connect(lambda: fitted_after_frame.append(len(read)))
    workspace._column_fit_timer.start(0)

    _let_the_fit_finish(qtbot, workspace)

    per_frame = [
        after - before
        for before, after in zip([0] + fitted_after_frame[:-1], fitted_after_frame)
    ]
    assert sum(per_frame) == len(read) == len(waiting)  # every read happened in a frame
    assert max(per_frame) <= limit  # no frame holds the GUI thread for long
    assert len(per_frame) >= -(-len(waiting) // limit)  # so the work spans several frames
    assert _column_widths(workspace) == _pre_fix_widths(workspace)


def test_column_fit_reads_whole_columns_and_never_cell_by_cell(qtbot, monkeypatch):
    from gui_qt.table_model import QtTableModel

    columns = 40
    column_reads: list[tuple[int, int]] = []
    cell_reads: list[object] = []
    real_texts = QtTableModel.display_texts
    real_data = QtTableModel.data

    def recording_texts(self, column: int, rows: int) -> list[str]:
        column_reads.append((column, rows))
        return real_texts(self, column, rows)

    def recording_data(self, index, role=Qt.DisplayRole):
        cell_reads.append(index)
        return real_data(self, index, role)

    monkeypatch.setattr(QtTableModel, "display_texts", recording_texts)
    monkeypatch.setattr(QtTableModel, "data", recording_data)

    # Never shown, so nothing paints: only the fit can ask the model for text.
    workspace = QtTableWorkspace(_wide_source(columns=columns))
    qtbot.addWidget(workspace)
    assert cell_reads == []

    _let_the_fit_finish(qtbot, workspace)
    assert sorted(column_reads) == [(column, FIT_SAMPLE_ROWS) for column in range(columns)]
    monkeypatch.undo()  # the reference below reads cell by cell itself
    assert _column_widths(workspace) == _pre_fix_widths(workspace)


def _stepping_texts(view, header: str, budget: int) -> tuple[str, str, str]:
    """Three texts one visible step apart, the widest still within ``budget``
    pixels of this view's font.

    Whatever font a platform measures with, ``v`` plus dots widens by whole
    dots: a count is taken only when it measures strictly wider than the one
    before it.  The middle text sits past the header's own width and around
    the middle of the budget, so the step above it stays below the maximum.
    """

    metrics = view.fontMetrics()

    def text(dots: int) -> str:
        return "v" + "." * dots

    header_floor = (
        int(view.horizontalHeader().fontMetrics().horizontalAdvance(header) * 1.08) + 18
    )
    middle = (header_floor + budget) // 2
    dots = 1
    while metrics.horizontalAdvance(text(dots)) < middle:
        dots += 1
    below = dots - 1
    while below > 0 and metrics.horizontalAdvance(text(below)) >= metrics.horizontalAdvance(
        text(dots)
    ):
        below -= 1
    above = dots + 1
    while metrics.horizontalAdvance(text(above)) <= metrics.horizontalAdvance(text(dots)):
        above += 1
    assert metrics.horizontalAdvance(text(above)) <= budget, (
        "one dot wider than the middle of the budget already exceeds the maximum: "
        "this font leaves the fit no room to grow"
    )
    return text(below), text(dots), text(above)


def test_column_fit_samples_the_first_rows_and_no_more(qtbot):
    # No pixel is asserted: every comparison is between widths of one view.
    # The fit's constants are a contract, not a setting: the widths people see
    # depend on them, so a change must be a deliberate one.
    assert (FIT_SAMPLE_ROWS, FIT_MIN_WIDTH, FIT_MAX_WIDTH, FIT_PADDING) == (120, 56, 340, 38)
    # The texts follow the font the view measures with.  Fixed ones do not:
    # 35 dots were below the maximum on Linux/offscreen and reached it on the
    # Windows runner (platform verification run 88).
    probe = _shown_workspace(
        qtbot, pd.DataFrame({"easyqcid": ["SUB0000"], "growing": ["v"]}), size=(1600, 760)
    )
    shorter, sampled_last, wider = _stepping_texts(
        probe.table_view, "growing", FIT_MAX_WIDTH - FIT_PADDING
    )
    probe.close()
    rows = WIDE_ROWS
    source = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:04d}" for index in range(rows)],
            # Rows 0 to 118 hold the same text; the 120th row (index 119) is
            # one step wider and the 121st one step more.
            "growing": [shorter] * 119 + [sampled_last] + [wider] * (rows - 120),
        }
    )
    workspace = _shown_workspace(qtbot, source, size=(1600, 760))
    view = workspace.table_view
    section = 1

    assert content_column_width(view, section) == _pre_fix_column_width(view, section)
    # The fit samples exactly the first 120 rows (FIT_SAMPLE_ROWS), whichever
    # font measures them: one row less of them is narrower, one row more wider.
    sampled = [
        content_column_width(view, section, sample_rows=count) for count in (119, 120, 121)
    ]
    assert sampled[0] < sampled[1] < sampled[2]
    assert content_column_width(view, section) == sampled[1]

    # The same over every kind of column of the wide table: sampling more rows
    # never narrows a column, and the wider text past row 120 does not count.
    wide = _shown_workspace(qtbot, _wide_source(columns=13), size=(1600, 760))
    view = wide.table_view
    for section in range(1, 13):
        widths = [
            content_column_width(view, section, sample_rows=count)
            for count in (5, 60, 120, 180)
        ]
        assert widths == sorted(widths)
    text = list(wide.table_model.column_names()).index("text_001")
    fitted = content_column_width(view, text)
    assert fitted == content_column_width(view, text, sample_rows=FIT_SAMPLE_ROWS)
    # With a wide font the sampled rows alone already reach the maximum, and
    # nothing can be wider; the "growing" column above shows the cut at row
    # 120 whatever the font. Below the maximum the wider rows past 120 would
    # widen this column too, had they been sampled.
    if fitted < FIT_MAX_WIDTH:
        assert fitted < content_column_width(view, text, sample_rows=150)


def test_placeholder_width_is_not_kept_as_a_persons_width(qtbot):
    source = _wide_source(columns=61)
    workspace = _shown_workspace(qtbot, source)
    waiting = _waiting_sections(workspace)
    assert len(waiting) > 1
    resized = waiting[0]
    names = [str(column) for column in workspace.table_model.column_names()]
    workspace.table_view.setColumnWidth(resized, 211)  # resized while its fit is still waiting
    captured = workspace.capture_state()

    assert captured.columns.width_for(names[resized]) == 211
    assert captured.columns.width_for(names[waiting[1]]) == LEGACY_DEFAULT_COLUMN_WIDTH

    _let_the_fit_finish(qtbot, workspace)
    assert _column_widths(workspace) == [
        211 if section == resized else width
        for section, width in enumerate(_pre_fix_widths(workspace))
    ]

    # A workspace built from the state captured mid-fit fits those columns too.
    second = _shown_workspace(qtbot, source, initial_state=captured)
    _let_the_fit_finish(qtbot, second)
    assert _column_widths(second) == _column_widths(workspace)


def test_a_resized_column_is_kept_when_a_wider_viewport_uncovers_it(qtbot):
    workspace = _shown_workspace(qtbot, _wide_source(columns=61))
    resized = _waiting_sections(workspace)[0]
    workspace.table_view.setColumnWidth(resized, 211)  # resized while its fit is still waiting

    workspace.resize(1700, 760)  # no event loop runs: the column is uncovered at once
    assert resized not in _off_screen_sections(workspace)
    _let_the_fit_finish(qtbot, workspace)
    assert _column_widths(workspace) == [
        211 if section == resized else width
        for section, width in enumerate(_pre_fix_widths(workspace))
    ]


def test_replacing_the_service_drops_the_interrupted_off_screen_fit(
    qtbot,
    monkeypatch,
):
    workspace = _shown_workspace(qtbot, _wide_source(columns=61))
    waiting = _waiting_sections(workspace)
    read = _slow_column_reads(monkeypatch, workspace)
    with qtbot.waitSignal(workspace._column_fit_timer.timeout, timeout=5000):
        pass
    assert 0 < len(read) < len(waiting)  # the fit is under way

    read.clear()
    workspace.replace_service(
        TableViewService(_wide_source(columns=31)), preserve_state=False
    )
    # What the new table shows is fitted at once.
    on_screen = [
        section for section in range(31) if section not in _off_screen_sections(workspace)
    ]
    widths = _column_widths(workspace)
    expected = _pre_fix_widths(workspace)
    assert [widths[section] for section in on_screen] == [
        expected[section] for section in on_screen
    ]

    _let_the_fit_finish(qtbot, workspace)
    assert sorted(read) == list(range(31))  # every column of the new table once, none twice
    assert _column_widths(workspace) == expected


def test_re_rendering_drops_the_interrupted_off_screen_fit(qtbot, monkeypatch):
    workspace = _shown_workspace(qtbot, _wide_source(columns=61))
    read = _slow_column_reads(monkeypatch, workspace)
    with qtbot.waitSignal(workspace._column_fit_timer.timeout, timeout=5000):
        pass
    assert read
    still_waiting = _waiting_sections(workspace)
    assert still_waiting

    read.clear()
    workspace._render_result()

    _let_the_fit_finish(qtbot, workspace)
    assert sorted(read) == still_waiting  # only what was still waiting: none twice
    assert _column_widths(workspace) == _pre_fix_widths(workspace)


def test_a_viewport_resize_inside_a_re_render_never_meets_the_old_fit(qtbot):
    workspace = _shown_workspace(qtbot, _wide_source(columns=61))
    old_fit = _waiting_sections(workspace)
    assert old_fit[-1] >= 31  # section numbers a 31-column table does not have
    viewport = workspace.table_view.viewport()
    size = viewport.size()

    # The model is swapped inside the render. A viewport resize that arrives at
    # that moment must not act on the fit the render is replacing.
    workspace.table_model.modelReset.connect(
        lambda: QCoreApplication.sendEvent(viewport, QResizeEvent(size, size))
    )
    workspace.replace_service(
        TableViewService(_wide_source(columns=31)), preserve_state=False
    )

    _let_the_fit_finish(qtbot, workspace)
    assert _column_widths(workspace) == _pre_fix_widths(workspace)


def test_closing_the_workspace_stops_the_off_screen_fit(qtbot, monkeypatch):
    workspace = _shown_workspace(qtbot, _wide_source(columns=61))
    assert _waiting_sections(workspace)
    read = _slow_column_reads(monkeypatch, workspace)
    before = _column_widths(workspace)

    workspace.close()

    assert not workspace._column_fit_timer.isActive()
    for _ in range(5):
        QCoreApplication.processEvents()
    assert read == []
    assert _column_widths(workspace) == before


def test_off_screen_columns_end_at_their_pre_fix_widths(qtbot):
    workspace = _shown_workspace(qtbot, _wide_source())
    assert _waiting_sections(workspace)

    _let_the_fit_finish(qtbot, workspace)

    assert _column_widths(workspace) == _pre_fix_widths(workspace)


def test_first_screen_widths_hold_right_after_replacing_the_service(qtbot):
    source = _wide_source(columns=61)
    workspace = _shown_workspace(qtbot, source)
    _let_the_fit_finish(qtbot, workspace)
    view = workspace.table_view
    header = view.horizontalHeader()

    # Scrolled well past a screen's worth: what is in the viewport there is the
    # first screen, and nothing to its left may shrink under it later.
    view.horizontalScrollBar().setValue(3000)
    workspace.replace_service(TableViewService(source), preserve_state=False)
    on_screen = [section for section in range(61) if section not in _off_screen_sections(workspace)]
    assert on_screen and on_screen[1] > 5  # several table columns are scrolled past
    widths = _column_widths(workspace)
    expected = _pre_fix_widths(workspace)
    assert [widths[section] for section in on_screen] == [
        expected[section] for section in on_screen
    ]
    assert _waiting_sections(workspace)  # the rest still waits for its frames

    # Finishing the fit does not move what the person is looking at.
    positions = {section: header.sectionViewportPosition(section) for section in on_screen}
    _let_the_fit_finish(qtbot, workspace)
    assert {section: header.sectionViewportPosition(section) for section in on_screen} == positions
    assert _column_widths(workspace) == expected


def test_columns_a_wider_viewport_uncovers_are_fitted_before_the_paint(qtbot):
    workspace = _shown_workspace(qtbot, _wide_source(columns=61), size=(420, 760))
    assert _waiting_sections(workspace)

    workspace.resize(1600, 760)  # no event loop runs before the next paint

    on_screen = [section for section in range(61) if section not in _off_screen_sections(workspace)]
    widths = _column_widths(workspace)
    expected = _pre_fix_widths(workspace)
    assert [widths[section] for section in on_screen] == [
        expected[section] for section in on_screen
    ]
    assert _waiting_sections(workspace)  # what is still off-screen still waits


def test_revealed_column_scrolls_into_view_and_stays_there(qtbot):
    workspace = _shown_workspace(qtbot, _wide_source(columns=61))
    # Hold the fit while the first layout settles: only the reveal widens the table.
    workspace._column_fit_timer.stop()
    for _ in range(3):
        QCoreApplication.processEvents()
    names = [str(column) for column in workspace.table_model.column_names()]
    target = 50
    assert target in _waiting_sections(workspace)
    view = workspace.table_view
    header = view.horizontalHeader()

    workspace.reveal_column(names[target])

    widths = _column_widths(workspace)
    expected = _pre_fix_widths(workspace)
    assert widths[: target + 1] == expected[: target + 1]  # what places it is final
    left = header.sectionViewportPosition(target)
    assert 0 <= left and left + view.columnWidth(target) <= view.viewport().width()
    workspace._column_fit_timer.start(0)
    _let_the_fit_finish(qtbot, workspace)
    assert header.sectionViewportPosition(target) == left
    assert _column_widths(workspace) == expected


def test_the_stretched_last_column_is_fitted_in_the_render(qtbot):
    # The table stretches its last column to the viewport's edge as soon as
    # the table fits: a placeholder there would no longer read as one.
    workspace = QtTableWorkspace(_wide_source(columns=61))
    qtbot.addWidget(workspace)

    last = workspace.table_model.columnCount() - 1
    assert _column_widths(workspace)[-1] == _pre_fix_column_width(
        workspace.table_view, last
    )
    assert _waiting_sections(workspace)  # the columns in between still wait


def test_columns_of_an_empty_result_are_fitted_again_once_it_has_rows(qtbot):
    # A width measured while the table had no rows only knows the header, so
    # the fit must not remember it: once rows come, the column is fitted again.
    workspace = _shown_workspace(qtbot, _wide_source(columns=31))
    expected = _pre_fix_widths(workspace)
    # A view that stores no width at all: what the fit remembered is all there is.
    columns = ColumnViewState(
        order=tuple(workspace.table_model.column_names()),
        hidden=(),
        widths=(),
        pinned=("easyqcid",),
    )
    nothing = FilterExpression(
        "all",
        (
            FilterGroup(
                "none",
                "all",
                (FilterCondition("header_decides_006", "==", "no such value", "nothing"),),
            ),
        ),
    )
    workspace.open_filter_inspector()
    workspace.inspector_columns_panel.set_state(columns)
    workspace.inspector_filter_panel.set_expression(nothing)
    assert workspace.apply_view_inspector()
    _let_the_fit_finish(qtbot, workspace)
    assert workspace.table_model.rowCount() == 0
    assert _column_widths(workspace) != expected  # headers only, or not remembered yet

    workspace.close_view_inspector()
    workspace.open_filter_inspector()
    workspace.inspector_columns_panel.set_state(columns)
    workspace.inspector_filter_panel.set_expression(FilterExpression("all", ()))
    assert workspace.apply_view_inspector()
    _let_the_fit_finish(qtbot, workspace)
    assert _column_widths(workspace) == expected


def _no_match_filter(column: str) -> FilterExpression:
    """A filter no row satisfies: the table opens with nothing but its headers."""

    return FilterExpression(
        "all",
        (
            FilterGroup(
                "none",
                "all",
                (FilterCondition(column, "==", "no such value", "nothing"),),
            ),
        ),
    )


def _opened_on_no_match(qtbot, source) -> QtTableWorkspace:
    """A shown workspace opened on a filter no row satisfies; every column fits on the first screen."""

    service = TableViewService(source)
    return _shown_workspace(
        qtbot,
        source,
        size=(1600, 760),
        initial_state=service.default_state().with_filter(_no_match_filter("text_001")),
    )


def _clear_the_filter(workspace: QtTableWorkspace, how: str) -> None:
    """Clear the one applied condition the way a person does: its chip, or the view inspector."""

    if how == "chip":
        assert workspace.remove_applied_condition("nothing")
    else:
        workspace.open_filter_inspector()
        workspace.inspector_filter_panel.set_expression(FilterExpression("all", ()))
        assert workspace.apply_view_inspector()


@pytest.mark.parametrize("how", ["chip", "inspector"])
def test_columns_fitted_to_headers_alone_are_fitted_again_once_rows_come(qtbot, how):
    # Opened on a filter nothing matches, a column is as wide as its header
    # alone. That is the fit's doing, not the person's: stored as their width it
    # would stay that narrow once rows come.
    workspace = _opened_on_no_match(qtbot, _wide_source(columns=7))
    names = [str(column) for column in workspace.table_model.column_names()]
    text = names.index("text_001")
    view = workspace.table_view
    assert workspace.table_model.rowCount() == 0
    headers_only = _column_widths(workspace)

    _clear_the_filter(workspace, how)
    _let_the_fit_finish(qtbot, workspace)

    assert workspace.table_model.rowCount() == WIDE_ROWS
    fitted = [content_column_width(view, section) for section in range(len(names))]
    assert fitted[text] > headers_only[text]  # the rows are wider than the header
    # The last column stretches to the table's edge; the others are as fitted.
    assert _column_widths(workspace)[:-1] == fitted[:-1]
    assert _column_widths(workspace)[-1] >= fitted[-1]
    assert "text_001" not in dict(workspace.applied_state.columns.widths)


def test_a_column_resized_while_the_table_is_empty_keeps_its_width(qtbot):
    workspace = _opened_on_no_match(qtbot, _wide_source(columns=7))
    names = [str(column) for column in workspace.table_model.column_names()]
    resized = names.index("text_001")
    workspace.table_view.setColumnWidth(resized, 211)  # resized while no row is shown

    # The person's width is captured; the header-only widths of the others are not.
    captured = workspace.capture_state()
    assert captured.columns.width_for("text_001") == 211
    assert [column for column, _width in captured.columns.widths] == ["text_001"]

    _clear_the_filter(workspace, "chip")
    _let_the_fit_finish(qtbot, workspace)
    view = workspace.table_view
    widths = _column_widths(workspace)
    # The last column stretches to the table's edge; the others are as fitted.
    assert widths[:-1] == [
        211 if section == resized else content_column_width(view, section)
        for section in range(len(names) - 1)
    ]
    assert widths[-1] >= content_column_width(view, len(names) - 1)


def test_a_column_fitted_again_once_rows_came_is_captured_like_any_other(qtbot):
    # A column whose header is wider than any of its cells ("count_003") gets
    # the same width from the second fit. Rows are shown now, so it is a width
    # to capture again.
    workspace = _opened_on_no_match(qtbot, _wide_source(columns=7))
    names = [str(column) for column in workspace.table_model.column_names()]
    decided = names.index("count_003")
    assert "count_003" not in dict(workspace.capture_state().columns.widths)
    headers_only = workspace.table_view.columnWidth(decided)

    _clear_the_filter(workspace, "chip")

    assert workspace.table_model.rowCount() == WIDE_ROWS
    assert content_column_width(workspace.table_view, decided) == headers_only
    assert workspace.capture_state().columns.width_for("count_003") == headers_only


def test_off_screen_columns_fitted_to_headers_alone_are_fitted_again_too(qtbot):
    # The columns past the first screen are fitted between frames while the
    # table is empty. Their header-only widths are not the person's either.
    source = _wide_source(columns=61)
    service = TableViewService(source)
    workspace = _shown_workspace(
        qtbot,
        source,
        initial_state=service.default_state().with_filter(_no_match_filter("text_001")),
    )
    _let_the_fit_finish(qtbot, workspace)
    assert workspace.table_model.rowCount() == 0
    assert not _waiting_sections(workspace)

    _clear_the_filter(workspace, "chip")
    _let_the_fit_finish(qtbot, workspace)

    assert workspace.table_model.rowCount() == WIDE_ROWS
    assert _column_widths(workspace) == _pre_fix_widths(workspace)


def test_workspace_service_replacement_cancels_active_export(
    qtbot,
    monkeypatch,
    tmp_path,
) -> None:
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    started = Event()
    cancelled = Event()

    def wait_for_cancel(
        _result,
        _columns,
        _destination,
        cancel_event,
        _progress,
        *,
        chunk_size,
    ):
        assert chunk_size == 1
        started.set()
        if not cancel_event.wait(2):
            raise AssertionError("service replacement did not cancel the export")
        cancelled.set()
        raise TableExportCancelled("cancelled by service replacement")

    monkeypatch.setattr(
        workspace.export_service,
        "export_applied_csv",
        wait_for_cancel,
    )
    assert workspace.start_export(tmp_path / "stale.csv", chunk_size=1)
    qtbot.waitUntil(started.is_set, timeout=2000)
    # A refresh (a rating was saved) lets it finish; it writes what was shown.
    workspace.replace_service(TableViewService(_source()), preserve_state=True)
    assert workspace.export_task_controller.busy and not cancelled.is_set()
    replacement = TableViewService(_source().assign(extra=range(5)))

    workspace.replace_service(replacement, preserve_state=False)

    qtbot.waitUntil(cancelled.is_set, timeout=2000)
    assert workspace.service is replacement
    assert not workspace.export_task_controller.busy
    assert workspace._export_cancel_event is None


def test_optional_list_deletion_actions_use_filter_and_multi_column_dialogs(
    qtbot,
    monkeypatch,
) -> None:
    deleted_rows = []
    deleted_columns = []
    workspace = QtTableWorkspace(
        _source(),
        delete_rows_callback=lambda identities: deleted_rows.append(identities)
        or len(identities),
        delete_columns_callback=lambda columns: deleted_columns.append(columns)
        or len(columns),
        protected_delete_columns=("easyqcid",),
    )
    qtbot.addWidget(workspace)
    prompts = []

    def accept(_parent, title, text, _buttons, _default):
        prompts.append((title, text))
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", accept)

    assert workspace.table_view.selectionMode() == QAbstractItemView.ExtendedSelection
    assert workspace.delete_rows_action.text() == "删除行"
    assert workspace.delete_columns_action.text() == "删除列"
    workspace.table_view.clearSelection()
    workspace.table_view.setCurrentIndex(workspace.table_model.index(-1, -1))
    assert workspace.delete_rows_action.isEnabled()
    assert workspace.delete_columns_action.isEnabled()

    rows_dialog = workspace.open_delete_rows_dialog()
    assert rows_dialog is not None
    rows_dialog.editor.set_expression(_site_filter("A"))
    qtbot.mouseClick(rows_dialog.delete_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: bool(deleted_rows), timeout=2000)
    qtbot.waitUntil(
        lambda: not workspace.mutation_task_controller.busy,
        timeout=2000,
    )
    assert deleted_rows == [("SUB001", "SUB003", "SUB005")]
    assert "3" in workspace.mutation_status_label.text()
    assert workspace.delete_rows_dialog is None

    columns_dialog = workspace.open_delete_columns_dialog()
    assert columns_dialog is not None
    assert not bool(
        columns_dialog.item_for_column("easyqcid").flags() & Qt.ItemIsEnabled
    )
    columns_dialog.item_for_column("site").setCheckState(Qt.Checked)
    columns_dialog.item_for_column("age").setCheckState(Qt.Checked)
    qtbot.mouseClick(columns_dialog.delete_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: bool(deleted_columns), timeout=2000)
    qtbot.waitUntil(
        lambda: not workspace.mutation_task_controller.busy,
        timeout=2000,
    )
    assert deleted_columns == [("site", "age")]
    assert workspace.delete_columns_dialog is None
    assert len(prompts) == 2
    assert "3" in prompts[0][1]
    assert "2" in prompts[1][1]
    assert "site" in prompts[1][1]
    assert "age" in workspace.mutation_status_label.text()


def test_list_deletion_zero_match_and_confirmation_cancel_write_nothing(
    qtbot,
    monkeypatch,
) -> None:
    deleted = []
    workspace = QtTableWorkspace(
        _source(),
        delete_rows_callback=lambda identities: deleted.append(identities)
        or len(identities),
        delete_columns_callback=lambda columns: len(columns),
        protected_delete_columns=("easyqcid",),
    )
    qtbot.addWidget(workspace)
    prompts = []

    def cancel(_parent, title, text, _buttons, _default):
        prompts.append((title, text))
        return QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", cancel)

    dialog = workspace.open_delete_rows_dialog()
    assert dialog is not None
    dialog.editor.set_expression(_site_filter("Z"))
    qtbot.mouseClick(dialog.delete_button, Qt.LeftButton)
    assert deleted == []
    assert prompts == []
    assert "没有匹配" in dialog.error_text
    assert dialog.isVisible()

    dialog.editor.set_expression(_site_filter("A"))
    qtbot.mouseClick(dialog.delete_button, Qt.LeftButton)
    assert deleted == []
    assert prompts
    assert "3" in prompts[0][1]
    assert "评分记录" in prompts[0][1]
    assert dialog.delete_button.isEnabled()
    assert dialog.isVisible()


def test_list_deletion_write_failure_stays_in_dialog_and_can_retry(
    qtbot,
    monkeypatch,
) -> None:
    calls = []

    def fail_delete(identities):
        calls.append(identities)
        raise OSError("list storage unavailable")

    workspace = QtTableWorkspace(
        _source(),
        delete_rows_callback=fail_delete,
        delete_columns_callback=lambda columns: len(columns),
        protected_delete_columns=("easyqcid",),
    )
    qtbot.addWidget(workspace)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: QMessageBox.Yes,
    )

    dialog = workspace.open_delete_rows_dialog()
    assert dialog is not None
    dialog.editor.set_expression(_site_filter("A"))
    qtbot.mouseClick(dialog.delete_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: not workspace.mutation_task_controller.busy,
        timeout=3000,
    )

    assert calls == [("SUB001", "SUB003", "SUB005")]
    assert workspace.delete_rows_dialog is dialog
    assert dialog.isVisible()
    assert dialog.delete_button.isEnabled()
    assert "list storage unavailable" in dialog.error_text
    assert "list storage unavailable" in workspace.error_text


def test_list_deletion_actions_disable_during_unsafe_state_and_translate(
    qtbot,
    tmp_path,
) -> None:
    controller = LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat)
    )
    workspace = QtTableWorkspace(
        _source(),
        delete_rows_callback=lambda identities: len(identities),
        delete_columns_callback=lambda columns: len(columns),
        protected_delete_columns=("easyqcid",),
        language=controller,
    )
    qtbot.addWidget(workspace)
    controller.register_root(workspace)

    workspace.set_data_mutation_enabled(False)
    assert not workspace.delete_rows_action.isEnabled()
    assert not workspace.delete_columns_action.isEnabled()
    workspace.set_data_mutation_enabled(True)
    assert workspace.delete_rows_action.isEnabled()
    assert workspace.delete_columns_action.isEnabled()

    controller.set_language("en")
    workspace.retranslate_ui()
    assert workspace.delete_rows_action.text() == "Delete rows"
    assert workspace.delete_columns_action.text() == "Delete columns"


def test_list_deletion_runs_core_write_off_the_qt_thread(
    qtbot,
    monkeypatch,
) -> None:
    started = Event()
    release = Event()
    ui_progress = []

    def delayed_delete(identities):
        started.set()
        release.wait(2)
        return len(identities)

    workspace = QtTableWorkspace(
        _source(),
        delete_rows_callback=delayed_delete,
        delete_columns_callback=lambda columns: len(columns),
        protected_delete_columns=("easyqcid",),
    )
    qtbot.addWidget(workspace)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *_args: QMessageBox.Yes,
    )
    dialog = workspace.open_delete_rows_dialog()
    assert dialog is not None
    dialog.editor.set_expression(_site_filter("A"))
    QTimer.singleShot(0, lambda: ui_progress.append(True))

    started_at = time.monotonic()
    qtbot.mouseClick(dialog.delete_button, Qt.LeftButton)
    elapsed = time.monotonic() - started_at

    assert elapsed < 0.5
    qtbot.waitUntil(started.is_set, timeout=1000)
    qtbot.waitUntil(lambda: bool(ui_progress), timeout=1000)
    assert workspace.mutation_task_controller.busy
    assert not workspace.delete_rows_action.isEnabled()
    dialog.reject()
    assert dialog.isVisible()

    release.set()
    qtbot.waitUntil(
        lambda: not workspace.mutation_task_controller.busy,
        timeout=3000,
    )
    assert "3" in workspace.mutation_status_label.text()
    assert workspace.delete_rows_dialog is None


def test_every_row_scrolls_without_pages(qtbot) -> None:
    rows = 3_000
    source = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:05d}" for index in range(rows)],
            "age": list(range(rows)),
            "site": ["A" if index % 2 else "B" for index in range(rows)],
        }
    )
    workspace = QtTableWorkspace(source, page_size=50)
    qtbot.addWidget(workspace)
    workspace.resize(900, 500)
    workspace.show()

    model = workspace.table_model
    assert model.is_result
    assert model.rowCount() == rows
    for name in ("next_button", "previous_button", "page_size_edit"):
        assert not hasattr(workspace, name)
    last = model.index(rows - 1, model.column_names().index("easyqcid"))
    assert model.data(last) == "SUB02999"
    assert model.headerData(rows - 1, Qt.Vertical) == str(rows)
    assert model.row_reference(rows - 1).source_position == rows - 1

    # Scrolling to the end and finding a row work across the whole table.
    workspace.table_view.scrollToBottom()
    assert workspace.find_identity_exact("SUB01234")
    assert workspace.table_view.selectionModel().selectedIndexes()[0].row() == 1234
    workspace.set_filter_draft((FilterCondition("site", "==", "A", "site-a"),))
    assert workspace.apply_filter_draft()
    qtbot.waitUntil(lambda: not workspace.task_controller.busy, timeout=3000)
    assert model.rowCount() == rows // 2
    assert workspace.table_view.verticalScrollBar().value() == 0


def test_formula_filter_applies_from_dialog_and_follows_columns(qtbot):
    workspace = QtTableWorkspace(_source(), page_size=10)
    qtbot.addWidget(workspace)
    formula = FilterExpression(
        "all",
        (
            FilterGroup(
                "g1",
                "all",
                (FilterCondition("", "formula", '[age] >= 30 AND [site] = "B"', "f1"),),
            ),
        ),
    )
    dialog = workspace.open_filter_dialog()
    dialog.editor.set_expression(formula)
    assert dialog.editor.condition_rows[0].is_formula
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    assert _full_result_frame(workspace)["easyqcid"].tolist() == ["SUB002", "SUB004"]
    (action,) = workspace.applied_toolbar.actions()
    assert action.text() == '[age] >= 30 AND [site] = "B"  ×'

    # A row error points at the formula condition and keeps the last result.
    before = workspace.result
    broken = FilterExpression(
        "all",
        (
            FilterGroup(
                "g1",
                "all",
                (
                    FilterCondition("site", "==", "A", "plain"),
                    FilterCondition("", "formula", "VALUE([site]) > 1", "bad-formula"),
                ),
            ),
        ),
    )
    dialog = workspace.open_filter_dialog()
    dialog.editor.set_expression(broken)
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    rows = dialog.editor.group_editors[0].condition_rows
    assert rows[0].error_text == ""
    assert rows[1].error_text.startswith("公式条件有 5 行出错，例如 SUB001：")
    assert workspace.result is before
    dialog.reject()

    # Refreshing the source keeps the formula while its columns exist ...
    refreshed = _source().assign(extra=1)
    workspace.replace_service(TableViewService(refreshed), preserve_state=True)
    assert workspace.applied_state.filter == formula
    # ... and drops it when a referenced column disappears.
    workspace.replace_service(
        TableViewService(_source().drop(columns=["site"])),
        preserve_state=True,
    )
    assert workspace.applied_state.filter.groups == ()


def test_formula_sort_applies_and_follows_columns(qtbot):
    workspace = QtTableWorkspace(_source(), page_size=10)
    qtbot.addWidget(workspace)
    rule = SortRule("", True, "ABS([age] - 30)")
    assert workspace.apply_sort_rules((rule, SortRule("easyqcid", False)))
    ages = _full_result_frame(workspace)["age"].tolist()
    assert [abs(age - 30) for age in ages] == sorted(abs(age - 30) for age in ages)
    assert workspace.sort_status_label.text() == "1 ABS([age] - 30) ↑ · 2 easyqcid ↓"

    # A bad formula keeps the applied view and reports the error.
    before = workspace.result
    assert not workspace.apply_sort_rules((SortRule("", True, "[nope]"),))
    assert workspace.result is before
    assert "排序公式无效" in workspace.error_text

    workspace.replace_service(TableViewService(_source().assign(extra=1)), preserve_state=True)
    assert workspace.applied_state.sort_rules[0] == rule
    workspace.replace_service(
        TableViewService(_source().drop(columns=["age"])),
        preserve_state=True,
    )
    assert workspace.applied_state.sort_rules == (SortRule("easyqcid", False),)


class _NoIndexExpansionSelectionModel(QItemSelectionModel):
    """Selection model that fails loudly if anything expands the selection per cell."""

    def selectedIndexes(self):  # noqa: N802
        raise AssertionError("selectedIndexes() expands every selected cell")


def _click(workspace: QtTableWorkspace, row: int, column: int, *, ctrl: bool = False) -> None:
    """Click one cell (Ctrl+click toggles it); it becomes the current cell."""

    flags = QItemSelectionModel.Toggle if ctrl else QItemSelectionModel.ClearAndSelect
    workspace.table_view.selectionModel().setCurrentIndex(
        workspace.table_model.index(row, column),
        flags,
    )


def _drag(workspace: QtTableWorkspace, top: int, left: int, bottom: int, right: int) -> None:
    """Drag-select a rectangle; the pressed top-left cell stays the current cell."""

    model = workspace.table_model
    selection_model = workspace.table_view.selectionModel()
    selection_model.setCurrentIndex(
        model.index(top, left),
        QItemSelectionModel.ClearAndSelect,
    )
    selection_model.select(
        QItemSelection(model.index(top, left), model.index(bottom, right)),
        QItemSelectionModel.ClearAndSelect,
    )


def _ctrl_drag(workspace: QtTableWorkspace, top: int, left: int, bottom: int, right: int) -> None:
    """Ctrl+drag adds a rectangle without moving the current cell."""

    model = workspace.table_model
    workspace.table_view.selectionModel().select(
        QItemSelection(model.index(top, left), model.index(bottom, right)),
        QItemSelectionModel.Select,
    )


def _large_workspace(qtbot) -> QtTableWorkspace:
    """A 10,000 x 20 table over the production model."""

    rows = 10_000
    source = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:05d}" for index in range(rows)],
            **{f"column{index}": list(range(rows)) for index in range(19)},
        }
    )
    workspace = QtTableWorkspace(source)
    qtbot.addWidget(workspace)
    assert (workspace.table_model.rowCount(), workspace.table_model.columnCount()) == (10_000, 20)
    return workspace


def _install_no_expansion_model(workspace: QtTableWorkspace) -> _NoIndexExpansionSelectionModel:
    """Share one guarded selection model between the frozen and the main view."""

    selection_model = _NoIndexExpansionSelectionModel(
        workspace.table_model,
        workspace,
    )
    workspace.table_view.setSelectionModel(selection_model)
    workspace.pinned_view.setSelectionModel(selection_model)
    return selection_model


def test_select_all_on_large_table_updates_the_selection_without_expanding_it(
    qtbot,
    qapp,
):
    workspace = _large_workspace(qtbot)
    selection_model = _install_no_expansion_model(workspace)
    # The workspace wires this slot to the selection model it was built with;
    # the replacement model gets the same production slot, timed.
    durations: list[float] = []

    def timed_selection_changed(*_args) -> None:
        started = time.perf_counter()
        workspace._selection_changed(*_args)
        durations.append(time.perf_counter() - started)

    selection_model.selectionChanged.connect(timed_selection_changed)

    with qtbot.captureExceptions() as exceptions:
        workspace.table_view.selectAll()
        qapp.processEvents()

    assert exceptions == []
    assert selection_model.hasSelection()
    assert durations
    assert max(durations) < 0.1
    assert workspace.selected_source_position == 0
    assert workspace.selection_status_label.text() == "已选原始第 1 行"


def test_row_queries_answer_from_selection_ranges_without_expanding_them(qtbot):
    opened: list[str] = []
    workspace = QtTableWorkspace(_source(), on_open_qc=opened.append)
    qtbot.addWidget(workspace)
    _install_no_expansion_model(workspace)

    with qtbot.captureExceptions() as exceptions:
        assert workspace.select_source_position(2)
        assert workspace.open_selected_qc()

    assert exceptions == []
    assert opened == ["SUB003"]


def test_row_context_menu_answers_from_selection_ranges_without_expanding_them(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    _install_no_expansion_model(workspace)
    workspace.resize(1000, 700)
    workspace.show()
    view = workspace.table_view
    view.selectAll()

    with qtbot.captureExceptions() as exceptions:
        point = view.visualRect(workspace.table_model.index(0, 1)).center()
        workspace._open_row_context_menu(view, point)

    assert exceptions == []
    menu_actions = workspace.active_row_context_menu.actions()
    # Every cell is selected: the menu can only offer Copy, enabled.
    assert [action.text() for action in menu_actions] == ["复制"]
    assert menu_actions[0].isEnabled()


def test_selection_status_follows_the_current_cell_else_the_first_selected_cell(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)

    assert workspace.selected_source_position is None
    assert workspace.selection_status_label.text() == "未选择记录"

    _click(workspace, 2, 1)
    assert workspace.selected_source_position == 2
    assert workspace.selection_status_label.text() == "已选原始第 3 行"

    _drag(workspace, 1, 1, 3, 2)
    assert workspace.selected_source_position == 1

    _click(workspace, 4, 3, ctrl=True)
    assert workspace.selected_source_position == 4

    # Ctrl+click again toggles the current cell off: the first selected cell
    # of the rectangle, (1, 1), is the reference again.
    _click(workspace, 4, 3, ctrl=True)
    assert workspace.selected_source_position == 1
    assert workspace.selection_status_label.text() == "已选原始第 2 行"


def test_ctrl_areas_reference_the_current_area_else_the_first_one(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)

    _click(workspace, 4, 1)
    _ctrl_drag(workspace, 0, 2, 1, 3)
    assert workspace.selected_source_position == 4

    _click(workspace, 2, 0, ctrl=True)
    assert workspace.selected_source_position == 2

    _click(workspace, 2, 0, ctrl=True)
    assert workspace.selected_source_position == 4


def test_open_selected_qc_without_a_selection_says_why(qtbot):
    opened: list[str] = []
    workspace = QtTableWorkspace(_source(), on_open_qc=opened.append)
    qtbot.addWidget(workspace)

    assert not workspace.open_selected_qc()
    assert workspace.error_text == "请先选择一行"

    assert workspace.select_source_position(2)
    workspace.table_view.clearSelection()
    # The row is no longer named as the selected one either.
    assert workspace.selected_source_position is None
    assert not workspace.open_selected_qc()
    assert workspace.error_text == "请先选择一行"
    assert opened == []


@pytest.mark.parametrize(
    ("select", "expected"),
    [
        (lambda workspace: _click(workspace, 2, 1), (True, ["SUB003"], "")),
        (
            lambda workspace: (_click(workspace, 2, 0), _click(workspace, 2, 3, ctrl=True)),
            (True, ["SUB003"], ""),
        ),
        (
            lambda workspace: _drag(workspace, 0, 0, 1, 1),
            (False, [], "请先选择一行"),
        ),
        (
            lambda workspace: (_click(workspace, 4, 1), _ctrl_drag(workspace, 0, 0, 1, 3)),
            (False, [], "请先选择一行"),
        ),
    ],
    ids=["single-cell", "two-areas-on-one-row", "rectangle-over-two-rows", "areas-across-rows"],
)
def test_open_selected_qc_needs_exactly_one_selected_row(qtbot, select, expected):
    opened: list[str] = []
    workspace = QtTableWorkspace(_source(), on_open_qc=opened.append)
    qtbot.addWidget(workspace)

    select(workspace)
    assert workspace.open_selected_qc() is expected[0]
    assert (opened, workspace.error_text) == (expected[1], expected[2])


def test_row_context_menu_targets_the_clicked_row_for_each_selection_shape(qtbot):
    asked: list[str] = []

    def provider(identity: str) -> QcRowContext:
        asked.append(identity)
        return QcRowContext(identity, modules=(), records=())

    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.resize(1000, 700)
    workspace.show()
    workspace.set_row_context_actions(provider, lambda *_args: None, lambda *_args: None)
    view = workspace.table_view
    model = workspace.table_model

    def right_click(row: int, column: int) -> list[str]:
        point = view.visualRect(model.index(row, column)).center()
        workspace._open_row_context_menu(view, point)
        return [action.text() for action in workspace.active_row_context_menu.actions()]

    # One selected cell: the menu is about that row.
    _click(workspace, 1, 1)
    row_menu = right_click(1, 1)
    assert row_menu != ["复制"]
    assert asked == ["SUB002"]

    # Several cells: only Copy, and no row is resolved.
    _drag(workspace, 1, 1, 3, 2)
    assert right_click(2, 2) == ["复制"]
    assert asked == ["SUB002"]

    # A right-click outside the selection selects that cell instead.
    assert right_click(4, 2) == row_menu
    assert asked == ["SUB002", "SUB005"]

    # Ctrl areas are a multi-cell selection too.
    _click(workspace, 4, 1)
    _ctrl_drag(workspace, 0, 2, 1, 3)
    assert right_click(0, 3) == ["复制"]
    assert asked == ["SUB002", "SUB005"]

    # Without a row provider a single cell still offers Copy, enabled.
    workspace.set_row_context_actions(None, None, None)
    _click(workspace, 3, 1)
    assert right_click(3, 1) == ["复制"]
    assert workspace.active_row_context_menu.actions()[0].isEnabled()


def test_inspector_applies_two_formula_sort_rules(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    initial_revision = workspace.applied_state.revision

    qtbot.mouseClick(workspace.sort_button, Qt.MouseButton.LeftButton)
    # The second key breaks the tie of the first against table order.
    rules = (SortRule("", True, "ABS([age] - 30)"), SortRule("", False, "[age]"))
    workspace.inspector_sort_panel.set_rules(rules)

    qtbot.mouseClick(workspace.inspector_apply_button, Qt.MouseButton.LeftButton)

    assert workspace.inspector_sort_panel.error_text == ""
    assert workspace.view_inspector.isHidden()
    assert workspace.error_text == ""
    assert workspace.applied_state.revision == initial_revision + 1
    assert workspace.applied_state.sort_rules == rules
    assert workspace.sort_status_label.text() == "1 ABS([age] - 30) ↑ · 2 [age] ↓"
    assert _full_result_frame(workspace)["easyqcid"].tolist() == [
        "SUB004",
        "SUB002",
        "SUB001",
        "SUB003",
        "SUB005",
    ]


def test_inspector_still_reports_one_column_in_two_sort_rules(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    initial_state = workspace.applied_state
    initial_result = workspace.result

    # Opened on the Filter tab, so a switch to the sort tab is visible.
    qtbot.mouseClick(workspace.filter_button, Qt.MouseButton.LeftButton)
    workspace.inspector_sort_panel.set_rules(
        (SortRule("site", True), SortRule("site", False))
    )

    qtbot.mouseClick(workspace.inspector_apply_button, Qt.MouseButton.LeftButton)

    assert workspace.inspector_sort_panel.error_text == "每一列只能用于一条排序规则：site"
    assert workspace.view_inspector.isVisible()
    assert workspace.inspector_tabs.currentWidget() is workspace.inspector_sort_panel
    assert workspace.applied_state is initial_state
    assert workspace.result is initial_result


def test_inspector_applies_a_formula_and_a_column_sort_rule(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()
    initial_revision = workspace.applied_state.revision

    qtbot.mouseClick(workspace.sort_button, Qt.MouseButton.LeftButton)
    rules = (SortRule("", True, "ABS([age] - 30)"), SortRule("easyqcid", False))
    workspace.inspector_sort_panel.set_rules(rules)

    qtbot.mouseClick(workspace.inspector_apply_button, Qt.MouseButton.LeftButton)

    assert workspace.inspector_sort_panel.error_text == ""
    assert workspace.view_inspector.isHidden()
    assert workspace.error_text == ""
    assert workspace.applied_state.revision == initial_revision + 1
    assert workspace.applied_state.sort_rules == rules
    assert workspace.sort_status_label.text() == "1 ABS([age] - 30) ↑ · 2 easyqcid ↓"
    assert _full_result_frame(workspace)["easyqcid"].tolist() == [
        "SUB004",
        "SUB002",
        "SUB001",
        "SUB003",
        "SUB005",
    ]


@pytest.mark.parametrize(
    ("rules", "message"),
    [
        (
            (SortRule("", True, "LEN([site])"), SortRule("", False, "LEN([site])")),
            "多列排序不能重复使用同一个公式",
        ),
        (
            (SortRule("", True, ""), SortRule("", False, "")),
            "排序公式不能为空",
        ),
    ],
    ids=["same-formula-twice", "two-unfinished-formula-rows"],
)
def test_inspector_reports_formula_sort_rules_like_the_sort_dialog(
    qtbot,
    rules,
    message,
):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    workspace.show()

    dialog = workspace.open_sort_dialog()
    dialog.editor.set_rules(rules)
    qtbot.mouseClick(dialog.apply_button, Qt.MouseButton.LeftButton)
    assert dialog.editor.error_text == message
    dialog.reject()

    qtbot.mouseClick(workspace.sort_button, Qt.MouseButton.LeftButton)
    initial_state = workspace.applied_state
    initial_result = workspace.result
    workspace.inspector_sort_panel.set_rules(rules)

    qtbot.mouseClick(workspace.inspector_apply_button, Qt.MouseButton.LeftButton)

    assert workspace.inspector_sort_panel.error_text == ""
    assert workspace.inspector_error_label.text() == message
    assert workspace.view_inspector.isVisible()
    assert workspace.applied_state is initial_state
    assert workspace.result is initial_result


def _blank_scan_source() -> pd.DataFrame:
    """score2 is blank in every row; notes only in the rest rows."""

    return pd.DataFrame(
        {
            "easyqcid": ["a1", "a2", "b1", "b2"],
            "modality": ["anat", "anat", "rest", "rest"],
            "score1": [1, 2, 3, 4],
            "score2": [None, None, None, None],
            "site": ["A", "A", "B", "B"],
            "notes": ["x", "", " ", None],
        }
    )


def _apply_modality(workspace: QtTableWorkspace, value: str) -> None:
    workspace.set_filter_draft(
        (FilterCondition("modality", "==", value, condition_id="c1"),)
    )
    assert workspace.apply_filter_draft()


def _hold_first_column(monkeypatch, workspace: QtTableWorkspace):
    """Park the background query inside its first column scan.

    Returns ``(reached, release, scanned)``. ``reached`` is set once the
    query has asked the service for ``scanned[0]``, and that scan returns only
    when ``release`` is set. ``scanned`` lists every column the service was
    asked about, in order.
    """

    reached, release = Event(), Event()
    scanned: list[str] = []
    blank_columns = workspace.service.blank_columns

    def held_blank_columns(result, columns):
        blank: list[str] = []
        for column in columns:
            scanned.append(column)
            if len(scanned) == 1:
                reached.set()
                release.wait(60)
            blank.extend(blank_columns(result, (column,)))
        return tuple(blank)

    monkeypatch.setattr(workspace.service, "blank_columns", held_blank_columns)
    return reached, release, scanned


def _wait_for_the_pool(qtbot, workspace: QtTableWorkspace) -> None:
    """Return once every query queued before now has left the pool's one thread."""

    answered = []
    workspace.task_controller.resultReady.connect(
        lambda revision, result: answered.append(revision)
    )
    workspace.task_controller.submit(-1, lambda: None)
    qtbot.waitUntil(lambda: bool(answered), timeout=5000)


def test_closing_the_workspace_stops_a_running_query_at_its_next_column(
    qtbot,
    monkeypatch,
):
    workspace = QtTableWorkspace(_blank_scan_source(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    errors = []
    workspace.task_controller.errorRaised.connect(
        lambda revision, error: errors.append(error)
    )
    reached, release, scanned = _hold_first_column(monkeypatch, workspace)
    before_state = workspace.applied_state
    before_result = workspace.result
    try:
        _apply_modality(workspace, "anat")
        qtbot.waitUntil(reached.is_set, timeout=5000)
        assert workspace.task_controller.busy

        assert workspace.close()
        release.set()
        _wait_for_the_pool(qtbot, workspace)
    finally:
        release.set()
        _wait_for_the_pool(qtbot, workspace)

    # It left after the column it was in: the other three were never scanned.
    assert scanned == ["score1"]
    assert workspace.applied_state is before_state
    assert workspace.result is before_result
    assert workspace.error_text == ""
    assert errors == []
    assert not workspace.task_controller.busy


def test_destroying_the_window_tree_does_not_wait_for_the_rest_of_a_cancelled_query(
    qtbot,
    monkeypatch,
):
    """Once the event loop has returned, the application closes the window
    and deletes the window tree (gui_qt/application.py:140-144). The query's
    task controller and the pool's one thread go away with it."""
    # A plain parent, as the main window is: no Python event() override.
    holder = QWidget()
    workspace = QtTableWorkspace(
        _blank_scan_source(),
        background_row_threshold=1,
        parent=holder,
    )
    reached, release, scanned = _hold_first_column(monkeypatch, workspace)
    destroying = Event()

    def release_once_destroying():
        destroying.wait(10)
        release.set()

    releaser = threading.Thread(target=release_once_destroying, daemon=True)
    try:
        with qtbot.captureExceptions() as exceptions:
            _apply_modality(workspace, "anat")
            qtbot.waitUntil(reached.is_set, timeout=5000)
            assert workspace.close()
            releaser.start()
            holder.deleteLater()
            destroying.set()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    finally:
        release.set()
        if releaser.is_alive():
            releaser.join(5000)
        if isValid(holder):
            holder.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    assert exceptions == []
    assert not isValid(holder)
    # The tree is gone while three columns of the cancelled query are unscanned.
    assert scanned == ["score1"]


def test_a_query_superseded_before_the_window_closes_stops_before_the_next_one_starts(
    qtbot,
    monkeypatch,
):
    workspace = QtTableWorkspace(_blank_scan_source(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    applied = []
    apply_state = workspace.service.apply_state

    def counting_apply_state(state):
        applied.append(state.conditions[0].value)
        return apply_state(state)

    monkeypatch.setattr(workspace.service, "apply_state", counting_apply_state)
    reached, release, scanned = _hold_first_column(monkeypatch, workspace)
    errors = []
    workspace.task_controller.errorRaised.connect(
        lambda revision, error: errors.append(error)
    )
    try:
        _apply_modality(workspace, "anat")
        qtbot.waitUntil(reached.is_set, timeout=5000)
        # The pool has one thread: the second query waits for the first to go.
        _apply_modality(workspace, "rest")
        assert workspace.task_controller.busy

        assert workspace.close()
        release.set()
        _wait_for_the_pool(qtbot, workspace)
    finally:
        release.set()
        _wait_for_the_pool(qtbot, workspace)

    assert scanned == ["score1"]  # the first query left after its first column
    assert applied == ["anat"]  # the second saw the close before it began
    assert workspace.applied_state.conditions == ()
    assert workspace.error_text == ""
    assert errors == []
    assert not workspace.task_controller.busy


def test_a_superseded_query_leaves_at_its_next_column_and_the_new_one_applies(
    qtbot,
    monkeypatch,
):
    workspace = QtTableWorkspace(_blank_scan_source(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    before_revision = workspace.applied_state.revision
    reached, release, scanned = _hold_first_column(monkeypatch, workspace)
    errors = []
    workspace.task_controller.errorRaised.connect(
        lambda revision, error: errors.append(error)
    )
    try:
        _apply_modality(workspace, "anat")
        qtbot.waitUntil(reached.is_set, timeout=5000)
        _apply_modality(workspace, "rest")
        release.set()
        qtbot.waitUntil(
            lambda: bool(
                workspace.applied_state.conditions
                and workspace.applied_state.conditions[0].value == "rest"
            ),
            timeout=5000,
        )
        qtbot.waitUntil(lambda: not workspace.task_controller.busy, timeout=5000)
    finally:
        release.set()
        _wait_for_the_pool(qtbot, workspace)

    # The first query scanned one column; the second, which nobody cancelled,
    # scanned all four and is the only one that decided the view.
    assert scanned == ["score1", "score1", "score2", "site", "notes"]
    # The second is built on the first, which was asked for before it.
    assert workspace.applied_state.revision == before_revision + 2
    assert workspace.hidden_empty_columns() == {"score2", "notes"}
    assert workspace.error_text == ""
    assert errors == []


def test_a_query_nobody_cancels_applies_what_a_synchronous_commit_does(qtbot):
    source = _blank_scan_source()
    background = QtTableWorkspace(source, background_row_threshold=1)
    synchronous = QtTableWorkspace(source, background_row_threshold=len(source) + 1)
    qtbot.addWidget(background)
    qtbot.addWidget(synchronous)

    for workspace in (background, synchronous):
        _apply_modality(workspace, "anat")
    qtbot.waitUntil(lambda: not background.task_controller.busy, timeout=5000)

    assert background.applied_state.conditions == synchronous.applied_state.conditions
    assert background.applied_state.revision == synchronous.applied_state.revision
    assert background.hidden_empty_columns() == synchronous.hidden_empty_columns()
    assert background.hidden_empty_columns() == {"score2"}
    assert background.result.matched_total == synchronous.result.matched_total == 2
    assert background.error_text == synchronous.error_text == ""


def _anat_state(service: TableViewService):
    return replace(
        service.default_state(),
        conditions=(FilterCondition("modality", "==", "anat", condition_id="c1"),),
    )


def test_a_query_cancelled_before_it_starts_asks_the_service_for_nothing(monkeypatch):
    service = TableViewService(_blank_scan_source())
    asked = []
    monkeypatch.setattr(service, "apply_state", lambda state: asked.append("apply"))
    monkeypatch.setattr(
        service, "blank_columns", lambda result, columns: asked.append(columns)
    )
    cancel_event = Event()
    cancel_event.set()

    assert _run_query(service, _anat_state(service), cancel_event) is None
    assert asked == []


def test_a_query_cancelled_while_it_applies_the_state_scans_no_column(monkeypatch):
    service = TableViewService(_blank_scan_source())
    cancel_event = Event()
    apply_state = service.apply_state
    columns_asked = []
    blank_columns = service.blank_columns

    def apply_state_then_cancel(state):
        cancel_event.set()
        return apply_state(state)

    def record_columns(result, columns):
        columns_asked.extend(columns)
        return blank_columns(result, columns)

    monkeypatch.setattr(service, "apply_state", apply_state_then_cancel)
    monkeypatch.setattr(service, "blank_columns", record_columns)

    assert _run_query(service, _anat_state(service), cancel_event) is None
    assert columns_asked == []


def test_a_query_cancelled_between_two_columns_answers_nothing_and_goes_no_further(
    monkeypatch,
):
    service = TableViewService(_blank_scan_source())
    cancel_event = Event()
    scanned = []
    blank_columns = service.blank_columns

    def cancel_during_the_second_column(result, columns):
        scanned.extend(columns)
        if len(scanned) >= 2:
            cancel_event.set()
        return blank_columns(result, columns)

    monkeypatch.setattr(service, "blank_columns", cancel_during_the_second_column)

    assert _run_query(service, _anat_state(service), cancel_event) is None
    assert scanned == ["score1", "score2"]


def test_a_query_nobody_cancels_answers_what_the_query_found():
    service = TableViewService(_blank_scan_source())

    answer = _run_query(service, _anat_state(service), Event())

    assert isinstance(answer, _BackgroundQuery)
    assert answer.result.source_positions.tolist() == [0, 1]
    assert answer.blank_columns == frozenset({"score2"})


def _drag_header(qtbot, workspace: QtTableWorkspace, column: str, x: int) -> None:
    header = workspace.table_view.horizontalHeader()
    section = [str(name) for name in workspace.table_model.column_names()].index(column)
    start = QPoint(
        header.sectionViewportPosition(section) + header.sectionSize(section) // 2, 10,
    )
    port = header.viewport()
    qtbot.mousePress(port, Qt.LeftButton, pos=start)
    for step in (0.3, 0.7, 1.0):
        qtbot.mouseMove(port, QPoint(round(start.x() + (x - start.x()) * step), 10))
    qtbot.mouseRelease(port, Qt.LeftButton, pos=QPoint(x, 10))
    qtbot.wait(20)


def test_dragging_a_header_changes_the_order_and_a_click_still_sorts(qtbot):
    workspace = QtTableWorkspace(_source().assign(notes="n"))
    qtbot.addWidget(workspace)
    workspace.resize(900, 400)
    workspace.show()
    columns = workspace.applied_state.columns
    assert workspace.apply_column_state(replace(columns, hidden=("age",)))
    changes = []
    workspace.viewChanged.connect(lambda: changes.append(workspace.applied_state.columns.order))
    header = workspace.table_view.horizontalHeader()

    _drag_header(qtbot, workspace, "passed", 2)
    # Pinned easyqcid stays in front; hidden "age" keeps its place.
    assert workspace.applied_state.columns.order == ("easyqcid", "passed", "site", "age", "notes")
    assert changes == [workspace.applied_state.columns.order]
    # The table was drawn again in that order; the header holds none of its own.
    names = [str(name) for name in workspace.table_model.column_names()]
    assert names == ["easyqcid", "passed", "site", "notes"]
    assert [header.visualIndex(section) for section in range(header.count())] == [0, 1, 2, 3]

    _drag_header(qtbot, workspace, "passed", header.viewport().width() - 3)
    assert workspace.applied_state.columns.order == ("easyqcid", "site", "age", "notes", "passed")

    section = names.index("site") - 1
    qtbot.mouseClick(
        header.viewport(), Qt.LeftButton,
        pos=QPoint(header.sectionViewportPosition(section) + 12, 10),
    )
    assert [rule.column for rule in workspace.applied_state.sort_rules] == ["site"]


def test_a_filter_that_no_longer_works_is_removed_with_a_message(qtbot):
    workspace = QtTableWorkspace(_source())
    qtbot.addWidget(workspace)
    state = workspace.applied_state
    kept = replace(
        state,
        columns=replace(state.columns, order=("easyqcid", "passed", "age", "site")),
    ).with_filter(FilterExpression(groups=(FilterGroup("g", "all", (
        FilterCondition("", "formula", "VALUE([site]) > 1", "c"),
    )),)))
    workspace.replace_service(
        TableViewService(_source()), preserve_state=False, preferred_state=kept,
    )
    assert "原来的筛选和排序用不了" in workspace.error_text
    assert workspace.filter_count == 0 and workspace.result.matched_total == 5
    # The columns are as they were set.
    assert workspace.applied_state.columns.order == ("easyqcid", "passed", "age", "site")
