"""Derived-column dialog integration: formula and rater assignment."""

from __future__ import annotations

import threading

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from core.assignment import assign_rater_column
from core.configuration_service import ConfigurationService
from core.project_service import ProjectService
from core.table_service import TableService
from gui_qt.table_workspace import QtTableWorkspace
from tests.test_gui_qt.table_text import cols, header, rows


def _wait_preview(qtbot, dialog) -> None:
    """A preview is computed off the GUI thread: wait until its result has landed."""

    qtbot.waitUntil(lambda: not dialog.preview_controller.busy, timeout=5000)


_REAL_ASSIGN = assign_rater_column


class _AssignmentGate:
    """Stand-in for assign_rater_column: records the calling thread, holds a
    background call until released; a call on the GUI thread returns at once."""

    def __init__(self) -> None:
        self.gui_thread = threading.get_ident()
        self.threads: list[int] = []
        self.started = threading.Event()
        self.release = threading.Event()

    def __call__(self, *args, **kwargs):
        thread = threading.get_ident()
        self.threads.append(thread)
        if thread != self.gui_thread:
            self.started.set()
            if not self.release.wait(15):
                raise AssertionError("the background assignment was never released")
        return _REAL_ASSIGN(*args, **kwargs)


def config_for(tmp_path):
    config = ConfigurationService(ProjectService(tmp_path / "projects.json"), TableService())
    config.create_project("SAMPLE", tmp_path / "project")
    config.replace_subjects(
        pd.DataFrame({"easyqcid": [f"S{i:02d}" for i in range(5)], "site": ["A"] * 5})
    )
    return config


def _workspace(tmp_path, config):
    ws = QtTableWorkspace(
        config._subjects_snapshot().dataframe,
        derive_column_callback=lambda request: config.derive_subject_column(request, notify=False),
        rater_assignment_callback=_assignment_callback(config),
    )
    return ws


def _assignment_callback(config):
    def assign(column, raters, per_item, seed, strata=None, overwrite=False, rows=None):
        return config.add_rater_assignment_column(
            column, raters, per_item=per_item,
            seed=int(seed) if seed is not None else None,
            strata=strata, overwrite=overwrite, notify=False, rows=rows,
        )

    return assign


# ---- assignment tab ----

def test_assignment_tab_writes_one_column_end_to_end(qtbot, tmp_path):
    config = config_for(tmp_path)
    ws = _workspace(tmp_path, config)
    qtbot.addWidget(ws)

    dialog = ws.open_derived_column_dialog()
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    assert dialog.name_edit.isVisible() and dialog.name_edit.text() == "rater"
    dialog.assign_raters_edit.setText("ra, rb, rc, rd")
    dialog.assign_per_item_spin.setValue(2)
    dialog.assign_seed_edit.setText("11")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: dialog.task_controller.busy is False and not dialog.isVisible())

    frame = config._subjects_snapshot().dataframe
    cells = [cell.split("; ") for cell in frame["rater"]]
    assert len(cells) == 5 and all(len(set(cell)) == 2 for cell in cells)
    totals = pd.Series([name for cell in cells for name in cell]).value_counts()
    assert totals.max() - totals.min() <= 2
    assert ws.derive_status_label.text() == "已生成列：rater"


def test_assignment_tab_rejects_empty_or_clashing_raters(qtbot, tmp_path):
    config = config_for(tmp_path)
    ws = _workspace(tmp_path, config)
    qtbot.addWidget(ws)

    dialog = ws.open_derived_column_dialog()
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.assign_raters_edit.setText("   ")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    assert dialog.error_label.text() == "请输入评分者名单"
    dialog.assign_raters_edit.setText("r1, r10")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    assert "一部分" in dialog.error_label.text()
    dialog.name_edit.setText("site")
    dialog.assign_raters_edit.setText("ra, rb")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    assert dialog.error_label.text() == "列已存在: site(勾选“覆盖同名列”可重新分配)"
    assert "rater" not in config._subjects_snapshot().dataframe.columns


def test_assignment_tab_preview_shows_the_column_and_stats(qtbot, tmp_path):
    config = config_for(tmp_path)
    ws = _workspace(tmp_path, config)
    qtbot.addWidget(ws)

    dialog = ws.open_derived_column_dialog()
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.assign_raters_edit.setText("ra, rb")
    dialog.assign_seed_edit.setText("1")
    qtbot.mouseClick(dialog.preview_button, Qt.LeftButton)
    _wait_preview(qtbot, dialog)

    assert rows(dialog.preview_table) == 5
    assert [header(dialog.preview_table, c) for c in range(cols(dialog.preview_table))] == [
        "easyqcid",
        "rater",
    ]
    text = dialog.assign_stats_label.text()
    assert text.startswith("预览统计（全部 5 行）: ra: ")
    assert text.endswith("｜ 5 行 × 每条 1 人 ≈ 每人 2.5 条")


def test_assignment_overwrite_asks_first(qtbot, tmp_path, monkeypatch):
    config = config_for(tmp_path)
    ws = _workspace(tmp_path, config)
    qtbot.addWidget(ws)
    questions = []
    monkeypatch.setattr(
        QMessageBox, "question",
        lambda _parent, _title, text, *args: questions.append(text) or QMessageBox.StandardButton.Yes,
    )

    dialog = ws.open_derived_column_dialog()
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.name_edit.setText("site")
    dialog.overwrite_check.setChecked(True)
    dialog.assign_raters_edit.setText("ra")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: dialog.task_controller.busy is False and not dialog.isVisible())

    assert questions == ["将重新分配并覆盖列“site”的现有值；该操作不可撤销。继续?"]
    assert config._subjects_snapshot().dataframe["site"].tolist() == ["ra"] * 5


def test_assignment_preview_runs_off_the_gui_thread(qtbot, tmp_path, monkeypatch):
    config = config_for(tmp_path)
    ws = _workspace(tmp_path, config)
    qtbot.addWidget(ws)

    dialog = ws.open_derived_column_dialog()
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.assign_raters_edit.setText("ra, rb")
    gate = _AssignmentGate()
    monkeypatch.setattr("gui_qt.derived_column_dialog.assign_rater_column", gate)
    busy = []
    dialog.busyChanged.connect(busy.append)

    try:
        assert dialog.preview()
        assert threading.get_ident() not in gate.threads, (
            "the raters were assigned before 预览结果 returned"
        )
        qtbot.waitUntil(gate.started.is_set, timeout=5000)
        assert busy == [True]
        assert not dialog.preview_button.isEnabled()
        assert not dialog.generate_button.isEnabled()
        assert rows(dialog.preview_table) == 0
        gate.release.set()
        _wait_preview(qtbot, dialog)
    finally:
        gate.release.set()

    assert busy == [True, False]
    assert dialog.preview_button.isEnabled()
    assert [header(dialog.preview_table, c) for c in range(cols(dialog.preview_table))] == [
        "easyqcid",
        "rater",
    ]
    assert rows(dialog.preview_table) == 5
    text = dialog.assign_stats_label.text()
    assert text.startswith("预览统计（全部 5 行）: ra: ")
    assert text.endswith("｜ 5 行 × 每条 1 人 ≈ 每人 2.5 条")
    assert dialog.error_label.text() == ""
    assert "rater" not in config._subjects_snapshot().dataframe.columns


# ---- assignment stratification ----

def test_assignment_strata_combo_lists_subject_columns(qtbot, tmp_path):
    config = config_for(tmp_path)
    ws = _workspace(tmp_path, config)
    qtbot.addWidget(ws)

    dialog = ws.open_derived_column_dialog()
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)

    assert dialog.assign_strata_combo.currentData() is None
    assert dialog.assign_strata_combo.itemText(0) == "（不分层）"
    data = [
        dialog.assign_strata_combo.itemData(i)
        for i in range(dialog.assign_strata_combo.count())
    ]
    assert "easyqcid" in data and "site" in data


def test_assignment_strata_preview_mentions_stratum_and_shows_it(qtbot, tmp_path):
    config = config_for(tmp_path)
    ws = _workspace(tmp_path, config)
    qtbot.addWidget(ws)

    dialog = ws.open_derived_column_dialog()
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.assign_raters_edit.setText("ra, rb")
    combo = dialog.assign_strata_combo
    combo.setCurrentIndex(combo.findData("site"))
    qtbot.mouseClick(dialog.preview_button, Qt.LeftButton)
    _wait_preview(qtbot, dialog)

    assert "按 site 分层" in dialog.assign_stats_label.text()
    assert rows(dialog.preview_table) == 5
    # The preview shows the stratum column, to check balance within strata.
    headers = [
        header(dialog.preview_table, c)
        for c in range(cols(dialog.preview_table))
    ]
    assert headers == ["easyqcid", "site", "rater"]


def test_assignment_tab_writes_stratified_column_end_to_end(qtbot, tmp_path):
    config = ConfigurationService(
        ProjectService(tmp_path / "projects.json"), TableService()
    )
    config.create_project("STRATA", tmp_path / "project")
    config.replace_subjects(
        pd.DataFrame(
            {
                "easyqcid": [f"S{i:02d}" for i in range(12)],
                "site": ["A"] * 6 + ["B"] * 6,
            }
        )
    )
    ws = QtTableWorkspace(
        config._subjects_snapshot().dataframe,
        derive_column_callback=lambda request: config.derive_subject_column(
            request, notify=False
        ),
        rater_assignment_callback=_assignment_callback(config),
    )
    qtbot.addWidget(ws)

    dialog = ws.open_derived_column_dialog()
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.assign_raters_edit.setText("ra, rb, rc")
    dialog.assign_per_item_spin.setValue(2)
    dialog.assign_seed_edit.setText("11")
    combo = dialog.assign_strata_combo
    combo.setCurrentIndex(combo.findData("site"))
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: dialog.task_controller.busy is False and not dialog.isVisible()
    )

    frame = config._subjects_snapshot().dataframe
    for site in ("A", "B"):
        names = [
            name
            for cell in frame.loc[frame["site"] == site, "rater"]
            for name in cell.split("; ")
        ]
        counts = pd.Series(names).value_counts()
        assert counts.max() - counts.min() <= 4
    assert all(len(cell.split("; ")) == 2 for cell in frame["rater"])


# ---- tab availability ----

def test_mode_tabs_hidden_without_handlers(qtbot, tmp_path):
    config = config_for(tmp_path)
    ws = QtTableWorkspace(  # formula-only callbacks
        config._subjects_snapshot().dataframe,
        derive_column_callback=lambda request: config.derive_subject_column(request, notify=False),
    )
    qtbot.addWidget(ws)
    dialog = ws.open_derived_column_dialog()
    assert dialog.mode_tabs.indexOf(dialog.assignment_page) == -1
    assert [dialog.mode_tabs.tabText(i) for i in range(dialog.mode_tabs.count())] == [
        "快捷模板",
        "高级公式",
    ]
