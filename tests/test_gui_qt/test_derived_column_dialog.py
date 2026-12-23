from __future__ import annotations

import threading
import time

import pandas as pd
import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
)

from core.formula_engine import FormulaEngine
from core.table_transform import TableTransformEngine
from gui_qt.derived_column_dialog import DerivedColumnDialog
from gui_qt.formula_editor import FormulaEditorWidget
from gui_qt.i18n import LanguageController
from models.derived_formula import DerivedColumnFormula
from tests.test_gui_qt.table_text import cell, cols, header, headers, rows


def _source() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003"],
            "age": [29, 31, 27],
            "score": [2, 4, 3],
        },
        index=[7, 9, 12],
    )


def _wait_preview(qtbot, dialog: DerivedColumnDialog) -> None:
    """A preview is computed off the GUI thread: wait until its result has landed."""

    qtbot.waitUntil(lambda: not dialog.preview_controller.busy, timeout=5000)


def _wait_idle(qtbot, dialog: DerivedColumnDialog) -> None:
    """No preview or commit task is running any more."""

    qtbot.waitUntil(
        lambda: not dialog.preview_controller.busy and not dialog.task_controller.busy,
        timeout=5000,
    )


_REAL_EVALUATE = FormulaEngine.evaluate


class _EvaluationGate:
    """Stand-in for FormulaEngine.evaluate that can hold a background call.

    ``install`` replaces the method. It records the calling thread: a call
    from another thread than the test's (GUI) thread signals ``started`` and
    waits for ``release``; a call on the GUI thread returns at once, so a
    dialog that still evaluates synchronously fails on an assertion instead
    of a hang.
    """

    def __init__(self) -> None:
        self.gui_thread = threading.get_ident()
        self.threads: list[int] = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()

    def install(self, monkeypatch) -> None:
        gate = self

        def evaluate(engine, frame, formula):
            return gate._call(engine, frame, formula)

        monkeypatch.setattr(FormulaEngine, "evaluate", evaluate)

    def _call(self, engine, frame, formula):
        thread = threading.get_ident()
        self.threads.append(thread)
        try:
            if thread != self.gui_thread:
                self.started.set()
                if not self.release.wait(15):
                    raise AssertionError("the background evaluation was never released")
            return _REAL_EVALUATE(engine, frame, formula)
        finally:
            if thread != self.gui_thread:
                self.finished.set()


def test_dialog_previews_only_referenced_inputs_result_and_error(qtbot) -> None:
    commits = []
    dialog = DerivedColumnDialog(_source(), commits.append)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("age next")
    dialog.editor.set_formula("[age] + 1")

    qtbot.mouseClick(dialog.preview_button, Qt.LeftButton)
    _wait_preview(qtbot, dialog)

    assert commits == []
    assert rows(dialog.preview_table) == 3
    assert [
        header(dialog.preview_table, index)
        for index in range(cols(dialog.preview_table))
    ] == ["easyqcid", "age", "age next", "错误"]
    assert cell(dialog.preview_table, 0, 2) == "30.0"
    assert cell(dialog.preview_table, 0, 3) == ""
    assert dialog.error_label.text() == ""


def test_dialog_hosts_formula_editor_and_commits_formula_request_once(
    qtbot,
) -> None:
    commits = []

    def persist(formula_request, overwrite=False):
        commits.append(formula_request)
        return formula_request.name

    dialog = DerivedColumnDialog(_source(), persist)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("age_next")
    dialog.editor.set_formula("ROUND([age] / 2, 1)")

    assert isinstance(dialog.editor, FormulaEditorWidget)
    assert dialog.findChildren(QPlainTextEdit)
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: dialog.result() == QDialog.Accepted, timeout=3000)

    assert commits == [
        DerivedColumnFormula("age_next", "ROUND([age] / 2, 1)")
    ]
    assert dialog.committed_column == "age_next"


def test_preview_renders_missing_values_as_blank(qtbot) -> None:
    source = _source()
    source.loc[9, "age"] = pd.NA
    dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.name_edit.setText("age_copy")
    dialog.editor.set_formula("[age]")

    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert cell(dialog.preview_table, 1, 2) == ""
    assert cell(dialog.preview_table, 1, 3) == ""


def test_row_errors_are_visible_in_preview_and_block_commit(qtbot) -> None:
    source = pd.DataFrame(
        {
            "easyqcid": ["A", "B", "C"],
            "raw": ["4", "bad", pd.NA],
        },
        index=[1, 2, 3],
    )
    commits = []
    dialog = DerivedColumnDialog(source, commits.append)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("number")
    dialog.editor.set_formula("VALUE([raw])")

    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert cell(dialog.preview_table, 1, 3) == "VALUE 无法转换为数值"
    assert "1 行" in dialog.error_label.text()

    # 生成列 checks the formula in the background: wait for that check.
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    _wait_idle(qtbot, dialog)
    assert commits == []
    assert dialog.result() != QDialog.Accepted
    assert dialog.isVisible()


def test_dialog_previews_and_commits_fixed_formula(qtbot) -> None:
    commits = []

    def persist(formula_request, overwrite=False):
        commits.append(formula_request)
        return formula_request.name

    dialog = DerivedColumnDialog(_source(), persist)
    qtbot.addWidget(dialog)
    dialog.name_edit.setText("batch")
    dialog.editor.set_formula('"A"')

    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert cell(dialog.preview_table, 0, 1) == "A"
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: dialog.result() == QDialog.Accepted, timeout=3000)
    assert commits[0] == DerivedColumnFormula("batch", '"A"')


def test_random_quick_template_preview_matches_detached_full_materialization(
    qtbot,
) -> None:
    source = pd.DataFrame(
        {
            "easyqcid": [f"case-{index}" for index in range(25)],
            "site": ["A"] * 25,
        },
        index=range(100, 125),
    )
    materialized = {}

    def persist(request, overwrite=False):
        materialized["frame"] = TableTransformEngine().derive_column_from_formula(
            source,
            request,
        )
        return request.name

    dialog = DerivedColumnDialog(source, persist)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("random_order")
    panel = dialog.editor.quick_panel
    panel.set_template("random")
    panel.random_seed_edit.setText("20260806")

    qtbot.mouseClick(panel.generate_button, Qt.LeftButton)
    assert dialog.editor.formula() == "RANDOM(20260806)"
    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    preview_values = [
        float(cell(dialog.preview_table, row, 1))
        for row in range(rows(dialog.preview_table))
    ]

    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: dialog.result() == QDialog.Accepted, timeout=3000)

    result = materialized["frame"]
    assert result is not source
    assert source.columns.tolist() == ["easyqcid", "site"]
    assert result.index.equals(source.index)
    # The preview covers every row and matches what is written.
    assert len(preview_values) == len(source)
    assert result["random_order"].tolist() == pytest.approx(preview_values)


def test_dialog_can_preview_missing_easyqcid_target(qtbot) -> None:
    source = pd.DataFrame({"raw_id": [" SUB001 ", "SUB002"]})
    dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.name_edit.setText("easyqcid")
    dialog.editor.set_formula("TRIM([raw_id])")

    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert header(dialog.preview_table, 0) == "行"
    assert header(dialog.preview_table, 1) == "raw_id"
    assert header(dialog.preview_table, 2) == "easyqcid"
    assert cell(dialog.preview_table, 0, 2) == "SUB001"


def test_formula_validation_error_clears_when_draft_becomes_valid(qtbot) -> None:
    dialog = DerivedColumnDialog(_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.name_edit.setText("copy")

    dialog.editor.set_formula("[missing]")
    assert "未知列" in dialog.error_label.text()

    dialog.editor.set_formula("[age]")
    assert dialog.error_label.text() == ""
    assert not dialog.error_label.isVisible()


def test_full_source_worker_error_keeps_dialog_open(qtbot) -> None:
    def fail_persist(_request, _overwrite=False):
        raise ValueError("完整名单第 21 行无法处理")

    dialog = DerivedColumnDialog(_source(), fail_persist)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("age_next")
    dialog.editor.set_formula("[age] + 1")

    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(
        lambda: not dialog.task_controller.busy,
        timeout=3000,
    )

    assert dialog.result() != QDialog.Accepted
    assert dialog.isVisible()
    assert dialog.error_label.text() == "完整名单第 21 行无法处理"


def test_dialog_rejects_existing_target_without_calling_worker(qtbot) -> None:
    commits = []
    dialog = DerivedColumnDialog(_source(), commits.append)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("age")
    dialog.editor.set_formula("[score]")

    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)

    assert commits == []
    assert "已存在" in dialog.error_label.text()


def test_dialog_remains_reachable_and_accessible_at_640_pixels(qtbot) -> None:
    dialog = DerivedColumnDialog(_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.name_edit.setText("age next")
    dialog.editor.set_formula("[age] + 1")
    assert dialog.preview()
    _wait_preview(qtbot, dialog)

    dialog.resize(640, 680)
    dialog.show()
    qtbot.waitUntil(lambda: dialog.width() == 640)

    assert dialog.minimumSizeHint().width() <= 640
    assert dialog.name_edit.isVisibleTo(dialog)
    assert dialog.editor.formula_edit.isVisibleTo(dialog)
    assert dialog.view_rows_button.isVisibleTo(dialog)
    assert dialog.preview_button.isVisibleTo(dialog)
    assert dialog.generate_button.isVisibleTo(dialog)
    assert dialog.cancel_button.isVisibleTo(dialog)
    assert dialog.preview_button.minimumHeight() >= 34
    assert dialog.editor.quick_panel.generate_button.minimumHeight() >= 34
    assert dialog.generate_button.minimumHeight() >= 34
    assert dialog.cancel_button.minimumHeight() >= 34
    for control_type in (QComboBox, QLineEdit, QPlainTextEdit, QPushButton):
        for control in dialog.findChildren(control_type):
            assert control.accessibleName().strip(), type(control).__name__


def test_overwrite_checkbox_hidden_without_allow_overwrite(qtbot) -> None:
    dialog = DerivedColumnDialog(
        _source(),
        lambda request, overwrite: request.name,
    )
    qtbot.addWidget(dialog)

    assert not dialog.overwrite_check.isVisibleTo(dialog)
    assert not dialog._overwrite_requested()


def test_existing_column_rejected_by_default_and_commits_with_overwrite(
    qtbot,
    monkeypatch,
) -> None:
    commits = []

    def persist(formula_request, overwrite):
        commits.append((formula_request, overwrite))
        return formula_request.name

    dialog = DerivedColumnDialog(
        _source(),
        persist,
        existing_columns=("age",),
        allow_overwrite=True,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("age")
    dialog.editor.set_formula("[score]")

    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    assert commits == []
    assert "已存在" in dialog.error_label.text()

    dialog.overwrite_check.setChecked(True)
    monkeypatch.setattr(
        QMessageBox,
        "question",
        staticmethod(
            lambda *args, **kwargs: QMessageBox.StandardButton.Yes
        ),
    )
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: dialog.result() == QDialog.Accepted, timeout=3000)

    assert commits == [(DerivedColumnFormula("age", "[score]"), True)]
    assert dialog.committed_column == "age"


def test_rating_column_target_rejected_even_with_overwrite(qtbot) -> None:
    source = _source()
    source["AnatQC.rater1.score1"] = ["Good", "Good", "Poor"]
    dialog = DerivedColumnDialog(
        source,
        lambda request, overwrite: request.name,
        existing_columns=("easyqcid", "age", "score"),
        allow_overwrite=True,
    )
    qtbot.addWidget(dialog)
    dialog.overwrite_check.setChecked(True)
    dialog.name_edit.setText("AnatQC.rater1.score1")
    dialog.editor.set_formula("[age]")

    assert not dialog.preview()
    assert "点号" in dialog.error_label.text()


def test_dotted_new_column_name_rejected_in_dialog(qtbot) -> None:
    dialog = DerivedColumnDialog(
        _source(),
        lambda request, overwrite: request.name,
    )
    qtbot.addWidget(dialog)
    dialog.name_edit.setText("qc.pass")
    dialog.editor.set_formula("[age]")

    assert not dialog.preview()
    assert "点号" in dialog.error_label.text()


def test_preview_covers_every_row_with_error_and_empty_counts(qtbot) -> None:
    rows_total = 250
    source = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:04d}" for index in range(rows_total)],
            "raw": [
                "x" if index % 50 == 0 else (None if index % 25 == 0 else str(index))
                for index in range(rows_total)
            ],
        }
    )
    dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("num")
    dialog.editor.set_formula("VALUE([raw])")

    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    table = dialog.preview_table
    assert rows(table) == rows_total
    assert headers(table) == ["easyqcid", "raw", "num", "错误"]
    assert cell(table, rows_total - 1, 0) == "SUB0249"
    # 5 rows hold "x" (errors); 5 more are empty in, so empty out.
    assert dialog.preview_summary_label.text() == "共 250 行 · 出错 5 行 · 结果为空 5 行"

    combo = dialog.preview_filter_combo
    assert combo.isEnabled()
    combo.setCurrentIndex(combo.findData("error"))
    assert rows(table) == 5
    assert all(cell(table, row, 3) for row in range(5))
    combo.setCurrentIndex(combo.findData("empty"))
    assert [cell(table, row, 0) for row in range(rows(table))] == [
        "SUB0025", "SUB0075", "SUB0125", "SUB0175", "SUB0225",
    ]
    combo.setCurrentIndex(combo.findData("all"))
    assert rows(table) == rows_total


def test_modes_sit_on_top_and_rows_open_in_their_own_window(qtbot) -> None:
    source = pd.DataFrame({"easyqcid": [f"S{index}" for index in range(30)], "a": range(30)})
    dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()

    assert dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
    # The mode tabs come first; the name row sits at the top of the mode page.
    assert dialog.mode_tabs.geometry().top() < dialog.name_row.mapTo(
        dialog.mode_tabs, dialog.name_row.rect().topLeft()
    ).y()
    assert dialog.quick_page.layout().indexOf(dialog.name_row) == 0
    dialog.mode_tabs.setCurrentWidget(dialog.advanced_page)
    assert dialog.advanced_page.layout().indexOf(dialog.name_row) == 0
    assert dialog.editor.layout().direction() == QBoxLayout.Direction.LeftToRight

    # No table in the dialog itself: a summary line, an example, a button.
    assert not dialog.preview_table.isVisibleTo(dialog)
    assert not dialog.view_rows_button.isEnabled()
    assert dialog.open_preview_window() is None
    dialog.name_edit.setText("next")
    dialog.editor.set_formula("[a] + 1")
    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert dialog.preview_summary_label.text() == "共 30 行 · 出错 0 行 · 结果为空 0 行"
    assert dialog.preview_sample_label.text() == "示例：S0 → 1.0"
    assert dialog.view_rows_button.isEnabled()
    window = dialog.open_preview_window()
    assert window is dialog.preview_window and window.isVisible()
    assert not window.isModal()
    assert rows(dialog.preview_table) == 30
    assert dialog.preview_window_summary_label.text() == dialog.preview_summary_label.text()

    dialog.resize(720, 560)
    dialog.reject()
    assert not window.isVisible()
    again = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(again)
    again.show()
    assert again.size().toTuple() == (720, 560)


def test_assignment_preview_shows_every_row(qtbot) -> None:
    source = pd.DataFrame({"easyqcid": [f"S{index:03d}" for index in range(120)], "a": range(120)})
    dialog = DerivedColumnDialog(
        source,
        lambda request: request.name,
        row_count=len(source),
        assignment_handler=lambda *args, **kwargs: "rater",
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.assign_raters_edit.setText("ra, rb")

    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert rows(dialog.preview_table) == 120
    assert dialog.preview_summary_label.text() == "共 120 行"
    assert not dialog.preview_filter_combo.isEnabled()


def test_preview_area_guides_until_a_preview_and_belongs_to_its_mode(qtbot) -> None:
    dialog = DerivedColumnDialog(
        _source(),
        lambda request, overwrite=False: request.name,
        assignment_handler=lambda *args, **kwargs: "rater",
    )
    qtbot.addWidget(dialog)
    dialog.show()
    # Before a preview: a one-line hint instead of an empty table.
    assert dialog.preview_hint_label.isVisibleTo(dialog)
    assert not dialog.preview_summary_label.isVisibleTo(dialog)
    assert dialog.preview_empty_state.title

    dialog.name_edit.setText("age next")
    dialog.editor.set_formula("[age] + 1")
    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert not dialog.preview_hint_label.isVisibleTo(dialog)
    assert dialog.preview_summary_label.isVisibleTo(dialog)
    assert dialog.preview_summary_label.property("tone") is None

    # Quick template and advanced formula share the formula: keep the preview.
    dialog.mode_tabs.setCurrentWidget(dialog.advanced_page)
    assert rows(dialog.preview_table) == 3
    # Rater assignment is another kind of result: its tab starts without a preview.
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    assert rows(dialog.preview_table) == 0
    assert dialog.preview_hint_label.isVisibleTo(dialog)
    assert not dialog.view_rows_button.isEnabled()
    # Rater assignment names its column with the same name row, under the tabs.
    assert dialog.assignment_page.layout().indexOf(dialog.name_row) == 0


def test_preview_summary_turns_red_when_rows_fail(qtbot) -> None:
    dialog = DerivedColumnDialog(_source(), lambda request, overwrite=False: request.name)
    qtbot.addWidget(dialog)
    dialog.name_edit.setText("broken")
    dialog.editor.set_formula('VALUE("x" & [easyqcid])')

    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert dialog.preview_summary_label.property("tone") == "danger"
    # The decision bar holds the error next to the buttons.
    assert dialog.error_label.parent() is dialog.generate_button.parent().parent()


def _failing_source() -> pd.DataFrame:
    return pd.DataFrame(
        {"easyqcid": ["A", "B", "C"], "raw": ["4", "bad", pd.NA]},
        index=[1, 2, 3],
    )


# What the dialog showed for this table while it still evaluated on the GUI
# thread (recorded before the preview moved to the background).
FAILING_PREVIEW_ROWS = [
    ["A", "4", "4.0", ""],
    ["B", "bad", "", "VALUE 无法转换为数值"],
    ["C", "", "", ""],
]
ROW_ERROR_SUMMARY = "公式有 1 行无法处理（索引 2: VALUE 无法转换为数值）"


def _shown_rows(table) -> list[list[str]]:
    return [
        [cell(table, row, column) for column in range(cols(table))]
        for row in range(rows(table))
    ]


# ---- the preview and the commit check run off the GUI thread (M-2) ----


def test_preview_returns_before_the_table_is_evaluated_and_disables_the_dialog_while_busy(
    qtbot,
    monkeypatch,
) -> None:
    dialog = DerivedColumnDialog(_failing_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("number")
    dialog.editor.set_formula("VALUE([raw])")
    gate = _EvaluationGate()
    gate.install(monkeypatch)
    busy: list[bool] = []
    dialog.busyChanged.connect(busy.append)

    try:
        assert dialog.preview()
        assert threading.get_ident() not in gate.threads, (
            "the formula was evaluated before 预览结果 returned"
        )
        qtbot.waitUntil(gate.started.is_set, timeout=5000)
        # While the table is computed elsewhere the dialog is busy, not frozen.
        assert busy == [True]
        for control in (
            dialog.preview_button,
            dialog.generate_button,
            dialog.cancel_button,
            dialog.name_edit,
            dialog.mode_tabs,
            dialog.overwrite_check,
        ):
            assert not control.isEnabled()
        assert rows(dialog.preview_table) == 0
        assert not dialog.view_rows_button.isEnabled()

        gate.release.set()
        _wait_preview(qtbot, dialog)
    finally:
        gate.release.set()

    assert busy == [True, False]
    assert dialog.preview_button.isEnabled()
    assert dialog.generate_button.isEnabled()
    assert headers(dialog.preview_table) == ["easyqcid", "raw", "number", "错误"]
    assert _shown_rows(dialog.preview_table) == FAILING_PREVIEW_ROWS
    assert dialog.error_label.text() == ROW_ERROR_SUMMARY
    assert dialog.preview_summary_label.text() == "共 3 行 · 出错 1 行 · 结果为空 1 行"
    assert dialog.preview_sample_label.text() == "示例：A → 4.0"


def test_preview_of_a_100k_row_table_returns_within_50_ms(qtbot) -> None:
    count = 100_000
    source = pd.DataFrame(
        {
            "easyqcid": [f"SUB{index:06d}" for index in range(count)],
            "age": [index % 62 + 18 for index in range(count)],
            "score": [index / 1000 for index in range(count)],
        }
    )
    dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("next")
    dialog.editor.set_formula("[age] * 2 + [score]")

    calls = []
    for _ in range(3):
        started = time.perf_counter()
        assert dialog.preview()
        calls.append((time.perf_counter() - started) * 1000)
        _wait_preview(qtbot, dialog)

    assert min(calls) < 50, calls
    assert rows(dialog.preview_table) == count
    assert dialog.preview_summary_label.text() == f"共 {count:,} 行 · 出错 0 行 · 结果为空 0 行"


def test_stale_preview_is_dropped_after_the_formula_changes(qtbot, monkeypatch) -> None:
    dialog = DerivedColumnDialog(_failing_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("number")
    dialog.editor.set_formula("VALUE([raw])")
    gate = _EvaluationGate()
    gate.install(monkeypatch)

    try:
        assert dialog.preview()
        qtbot.waitUntil(gate.started.is_set, timeout=5000)
        dialog.editor.set_formula("UPPER([easyqcid])")
        gate.release.set()
        _wait_preview(qtbot, dialog)
    finally:
        gate.release.set()

    # The result belongs to a formula that is no longer in the editor.
    assert rows(dialog.preview_table) == 0
    assert not dialog.view_rows_button.isEnabled()
    assert "无法处理" not in dialog.error_label.text()

    # 预览结果 again: this time for the formula in the editor.
    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert headers(dialog.preview_table) == ["easyqcid", "number", "错误"]
    assert [cell(dialog.preview_table, row, 1) for row in range(3)] == ["A", "B", "C"]
    assert dialog.error_label.text() == ""


def test_stale_preview_is_dropped_when_the_mode_page_changes(qtbot, monkeypatch) -> None:
    dialog = DerivedColumnDialog(
        _failing_source(),
        lambda request: request.name,
        assignment_handler=lambda *args, **kwargs: "rater",
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("number")
    dialog.editor.set_formula("UPPER([easyqcid])")
    gate = _EvaluationGate()
    gate.install(monkeypatch)

    try:
        assert dialog.preview()
        qtbot.waitUntil(gate.started.is_set, timeout=5000)
        # Rater assignment is another kind of result.
        dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
        gate.release.set()
        _wait_preview(qtbot, dialog)
    finally:
        gate.release.set()
    assert rows(dialog.preview_table) == 0
    assert not dialog.view_rows_button.isEnabled()

    dialog.mode_tabs.setCurrentWidget(dialog.quick_page)
    second = _EvaluationGate()
    second.install(monkeypatch)
    try:
        assert dialog.preview()
        qtbot.waitUntil(second.started.is_set, timeout=5000)
        # The quick and advanced pages share the formula: the preview lands.
        dialog.mode_tabs.setCurrentWidget(dialog.advanced_page)
        second.release.set()
        _wait_preview(qtbot, dialog)
    finally:
        second.release.set()
    assert [cell(dialog.preview_table, row, 1) for row in range(3)] == ["A", "B", "C"]


def test_preview_errors_show_the_text_the_synchronous_dialog_showed(qtbot) -> None:
    dialog = DerivedColumnDialog(_failing_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("number")

    for expression, error in (
        ("[raw] +", "公式语法错误（第 1 行，第 7 列）"),
        ("[missing]", "未知列: missing"),
        ("VALUE([raw])", ROW_ERROR_SUMMARY),
    ):
        dialog.editor.set_formula(expression)
        # The editor reports syntax errors and unknown columns while typing;
        # clear that, so the text checked below comes from the preview.
        dialog._set_error("")
        dialog.preview()
        _wait_preview(qtbot, dialog)
        assert dialog.error_label.text() == error, expression
        assert dialog.error_label.isVisibleTo(dialog)

    assert _shown_rows(dialog.preview_table) == FAILING_PREVIEW_ROWS


def test_commit_evaluates_in_the_background_and_writes_nothing_for_a_failing_formula(
    qtbot,
    monkeypatch,
) -> None:
    commits: list[str] = []
    dialog = DerivedColumnDialog(
        _failing_source(),
        lambda request, overwrite=False: commits.append(request) or request.name,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    gate = _EvaluationGate()
    gate.install(monkeypatch)
    dialog.name_edit.setText("number")
    dialog.editor.set_formula("VALUE([raw])")

    try:
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
        assert threading.get_ident() not in gate.threads, (
            "the formula was checked on the GUI thread"
        )
        qtbot.waitUntil(gate.started.is_set, timeout=5000)
        assert not dialog.generate_button.isEnabled()
        gate.release.set()
        qtbot.waitUntil(lambda: not dialog.task_controller.busy, timeout=5000)
    finally:
        gate.release.set()

    assert commits == []
    assert dialog.isVisible()
    assert dialog.error_label.text() == ROW_ERROR_SUMMARY

    # Without row errors the same check lets the write through, once.
    dialog.editor.set_formula("UPPER([easyqcid])")
    with qtbot.waitSignal(dialog.columnCommitted, timeout=5000):
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)

    assert commits == [DerivedColumnFormula("number", "UPPER([easyqcid])")]
    assert dialog.committed_column == "number"
    assert dialog.result() == QDialog.Accepted
    assert len(gate.threads) == 2
    assert threading.get_ident() not in gate.threads


def test_commit_reports_syntax_and_unknown_column_errors_without_writing(
    qtbot,
) -> None:
    commits: list[str] = []
    dialog = DerivedColumnDialog(
        _failing_source(),
        lambda request, overwrite=False: commits.append(request) or request.name,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("number")

    for expression, error in (
        ("[raw] +", "公式语法错误（第 1 行，第 7 列）"),
        ("[missing]", "未知列: missing"),
    ):
        dialog.editor.set_formula(expression)
        dialog._set_error("")
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
        qtbot.waitUntil(lambda error=error: dialog.error_label.text() == error, timeout=5000)
        _wait_idle(qtbot, dialog)
        assert commits == []
        assert dialog.isVisible()


def test_overwrite_question_keeps_its_text_and_defaults_to_no(qtbot, monkeypatch) -> None:
    commits: list[str] = []
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *args: questions.append(args) or QMessageBox.StandardButton.No,
    )
    evaluations = []

    def counting_evaluate(engine, frame, formula):
        evaluations.append(threading.get_ident())
        return _REAL_EVALUATE(engine, frame, formula)

    monkeypatch.setattr(FormulaEngine, "evaluate", counting_evaluate)
    dialog = DerivedColumnDialog(
        _source(),
        lambda request, overwrite: commits.append(request) or request.name,
        existing_columns=("age",),
        allow_overwrite=True,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("age")
    dialog.editor.set_formula("[score]")
    dialog.overwrite_check.setChecked(True)

    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)

    assert questions == [
        (
            dialog,
            "覆盖确认",
            "将用当前数据(含最新已保存评分)重新计算并覆盖列“age”的现有值;该操作不可撤销。继续?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
    ]
    # Answered No: nothing is evaluated and nothing is written.
    assert evaluations == []
    assert commits == []
    assert dialog.isVisible()


def test_closing_the_dialog_drops_a_running_preview(qtbot, monkeypatch) -> None:
    dialog = DerivedColumnDialog(_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("age next")
    dialog.editor.set_formula("[age] + 1")
    gate = _EvaluationGate()
    gate.install(monkeypatch)
    busy: list[bool] = []
    dialog.busyChanged.connect(busy.append)

    assert dialog.preview()
    qtbot.waitUntil(gate.started.is_set, timeout=5000)
    try:
        dialog.reject()
        assert not dialog.isVisible()
        # The owner is told the window is no longer busy.
        assert busy == [True, False]
    finally:
        gate.release.set()
    qtbot.waitUntil(gate.finished.is_set, timeout=5000)
    qtbot.wait(50)  # the pool reports the finished task
    assert not dialog.isVisible()
    assert rows(dialog.preview_table) == 0


# ---- what the dialog shows while a preview is being computed ----


def test_running_preview_says_so_in_the_result_line_and_restores_what_was_there(
    qtbot,
    monkeypatch,
    tmp_path,
) -> None:
    dialog = DerivedColumnDialog(_failing_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("number")
    dialog.editor.set_formula("UPPER([easyqcid])")
    gate = _EvaluationGate()
    gate.install(monkeypatch)

    # While the table is computed the line says so instead of showing the hint.
    assert dialog.preview()
    qtbot.waitUntil(gate.started.is_set, timeout=5000)
    try:
        assert dialog.preview_busy_label.isVisibleTo(dialog)
        assert dialog.preview_busy_label.text() == "正在计算…"
        assert not dialog.preview_hint_label.isVisibleTo(dialog)
        # The notice is translated for the English UI like every other text.
        english = LanguageController(
            settings=QSettings(str(tmp_path / "language.ini"), QSettings.Format.IniFormat)
        )
        english.set_language("en")
        assert english.translate_source("正在计算…") == "Calculating…"
        assert dialog.cursor().shape() == Qt.CursorShape.WaitCursor
        gate.release.set()
        _wait_preview(qtbot, dialog)
    finally:
        gate.release.set()
    assert not dialog.preview_busy_label.isVisibleTo(dialog)
    assert dialog.preview_busy_label.text() == ""
    assert dialog.preview_summary_label.isVisibleTo(dialog)
    assert dialog.preview_summary_label.text() == "共 3 行 · 出错 0 行 · 结果为空 0 行"
    assert dialog.cursor().shape() != Qt.CursorShape.WaitCursor

    # Over the last preview: its counts are not left showing meanwhile.
    second = _EvaluationGate()
    second.install(monkeypatch)
    assert dialog.preview()
    qtbot.waitUntil(second.started.is_set, timeout=5000)
    try:
        assert dialog.preview_busy_label.isVisibleTo(dialog)
        assert not dialog.preview_summary_label.isVisibleTo(dialog)
        second.release.set()
        _wait_preview(qtbot, dialog)
    finally:
        second.release.set()
    assert not dialog.preview_busy_label.isVisibleTo(dialog)
    assert dialog.preview_summary_label.isVisibleTo(dialog)


def test_failed_preview_clears_the_result_line_notice(qtbot, monkeypatch) -> None:
    dialog = DerivedColumnDialog(_failing_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("number")
    dialog.editor.set_formula("[missing]")
    gate = _EvaluationGate()
    gate.install(monkeypatch)
    dialog._set_error("")

    assert dialog.preview()
    qtbot.waitUntil(gate.started.is_set, timeout=5000)
    try:
        assert dialog.preview_busy_label.isVisibleTo(dialog)
        gate.release.set()
        _wait_preview(qtbot, dialog)
    finally:
        gate.release.set()

    # Nothing was computed: the hint is back and only the error is new.
    assert not dialog.preview_busy_label.isVisibleTo(dialog)
    assert dialog.preview_hint_label.isVisibleTo(dialog)
    assert dialog.cursor().shape() != Qt.CursorShape.WaitCursor
    assert dialog.error_label.text() == "未知列: missing"


def test_closing_the_dialog_while_a_preview_runs_clears_the_wait_cursor(
    qtbot,
    monkeypatch,
) -> None:
    dialog = DerivedColumnDialog(_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("age next")
    dialog.editor.set_formula("[age] + 1")
    gate = _EvaluationGate()
    gate.install(monkeypatch)
    assert dialog.preview()
    qtbot.waitUntil(gate.started.is_set, timeout=5000)
    assert dialog.cursor().shape() == Qt.CursorShape.WaitCursor

    try:
        dialog.reject()
    finally:
        gate.release.set()

    assert not dialog.isVisible()
    assert dialog.cursor().shape() != Qt.CursorShape.WaitCursor
    qtbot.waitUntil(gate.finished.is_set, timeout=5000)
    qtbot.wait(50)  # the pool reports the finished task
    assert dialog.cursor().shape() != Qt.CursorShape.WaitCursor


# ---- opening the window does not copy the whole table (M-3) ----


def test_opening_the_dialog_does_not_deep_copy_the_source_table(
    qtbot,
    monkeypatch,
) -> None:
    # Opening the window runs on the GUI thread, and a deep copy of a table
    # of 100,000 rows x 300 columns takes hundreds of milliseconds there.
    source = _source()
    deep_copies = []
    real_copy = pd.DataFrame.copy

    def counting_copy(frame, *args, **kwargs):
        deep = kwargs.get("deep", args[0] if args else True)
        if frame is source and deep is not False:
            deep_copies.append(deep)
        return real_copy(frame, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(pd.DataFrame, "copy", counting_copy)
        dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)

    assert deep_copies == [], "opening the window deep-copied the whole source table"


def test_dialog_reads_the_handed_over_table_itself_and_leaves_it_unchanged(
    qtbot,
    monkeypatch,
) -> None:
    """No copy is taken, so the dialog must treat that table as read-only.

    The import page shares the table it hands over with the Python tab and
    with the write of a new column.
    """

    source = pd.DataFrame(
        {
            "easyqcid": ["A", "B", "C"],
            "site": ["s1", "s2", None],
            "raw": ["4", "bad", pd.NA],
        },
        index=[1, 2, 3],
    )
    before = source.copy(deep=True)
    commits = []
    dialog = DerivedColumnDialog(
        source,
        lambda request, overwrite=False: commits.append(request) or request.name,
        assignment_handler=lambda *args, **kwargs: "rater",
    )
    qtbot.addWidget(dialog)
    evaluated = []

    def recording_evaluate(engine, frame, formula):
        evaluated.append(frame)
        return _REAL_EVALUATE(engine, frame, formula)

    monkeypatch.setattr(FormulaEngine, "evaluate", recording_evaluate)

    # A preview with a row error, the same check before a write that it
    # blocks, a rater-assignment preview, and a write that goes through.
    dialog.name_edit.setText("number")
    dialog.editor.set_formula("VALUE([raw])")
    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    _wait_idle(qtbot, dialog)
    assert commits == []

    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.assign_raters_edit.setText("ra, rb")
    assert dialog.preview()
    _wait_preview(qtbot, dialog)

    dialog.mode_tabs.setCurrentWidget(dialog.quick_page)
    dialog.name_edit.setText("upper")
    dialog.editor.set_formula("UPPER([easyqcid])")
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: dialog.result() == QDialog.Accepted, timeout=3000)
    _wait_idle(qtbot, dialog)
    assert commits == [DerivedColumnFormula("upper", "UPPER([easyqcid])")]

    # Every evaluation ran on the table that was handed over, and nothing
    # the dialog did changed it.
    assert evaluated and all(frame is source for frame in evaluated), (
        "the dialog evaluated a table of its own, not the one it was given"
    )
    pd.testing.assert_frame_equal(source, before)


def _render_conditional(
    dialog: DerivedColumnDialog,
    column: str,
    operator: str,
    compare_text: str,
) -> None:
    """Fill in the 条件生成 quick template with ``y``/``n`` and press 生成公式."""
    panel = dialog.editor.quick_panel
    panel.set_template("conditional")
    panel.condition_column_combo.setCurrentIndex(
        panel.condition_column_combo.findData(column)
    )
    panel.condition_operator_combo.setCurrentIndex(
        panel.condition_operator_combo.findData(operator)
    )
    panel.condition_compare_edit.setText(compare_text)
    panel.condition_true_edit.setText("y")
    panel.condition_false_edit.setText("n")
    panel.generate_button.click()


@pytest.mark.parametrize(
    ("operator", "compare_text", "expected"),
    (
        # Before the fix: a row error ("< 无法比较") on every row.
        ("<", "3", ["y", "n", "n"]),
        # Before the fix: "n" on every row and no error anywhere.
        ("=", "2", ["y", "n", "n"]),
    ),
)
def test_conditional_template_compares_a_numeric_column_by_number(
    qtbot,
    operator,
    compare_text,
    expected,
) -> None:
    source = pd.DataFrame(
        {"easyqcid": ["A", "B", "C"], "age": [2, 31, 3]},
        index=[1, 2, 3],
    )
    dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()

    _render_conditional(dialog, "age", operator, compare_text)

    assert dialog.editor.formula() == f'IF([age] {operator} {compare_text}, "y", "n")'
    engine = FormulaEngine()
    generated = engine.evaluate(source, dialog.editor.formula())
    hand_written = engine.evaluate(
        source,
        f'IF([age] {operator} {compare_text}, "y", "n")',
    )
    assert not generated.has_errors
    assert generated.values.tolist() == expected
    assert hand_written.values.tolist() == expected


@pytest.mark.parametrize(
    ("values", "kind", "compare_text", "literal"),
    (
        (pd.Series([29, 31, 27], dtype="int64"), "i", "3", "3"),
        (pd.Series([29, 31, 27], dtype="uint8"), "u", "3", "3"),
        (pd.Series([2.5, 4.0, 3.0], dtype="float64"), "f", "2.5", "2.5"),
        (pd.Series([29, None, 27], dtype="Int64"), "i", "3", "3"),
        (pd.Series([2.5, None, 3.0], dtype="Float64"), "f", "2.5", "2.5"),
        # Only the column's dtype decides: these are not numeric columns.
        # Yes and no are compared as such; "1" as text was never equal to them.
        (pd.Series([True, False, True], dtype="bool"), "b", "1", "TRUE"),
        (pd.Series([1, 2, None], dtype=object), "O", "1", '"1"'),
        (pd.Series(["0055", "0056", "0057"], dtype=object), "O", "0055", '"0055"'),
        (pd.Series(pd.to_datetime(["2026-01-01"] * 3)), "M", "2026", '"2026"'),
    ),
)
def test_dialog_tells_the_editor_which_columns_are_numeric(
    qtbot,
    values,
    kind,
    compare_text,
    literal,
) -> None:
    source = pd.DataFrame({"easyqcid": ["A", "B", "C"], "col": values})
    assert source["col"].dtype.kind == kind
    before = source.copy(deep=True)
    dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()

    _render_conditional(dialog, "col", "=", compare_text)

    assert dialog.editor.formula() == f'IF([col] = {literal}, "y", "n")'
    assert dialog.editor.status_label.property("state") == "valid"
    pd.testing.assert_frame_equal(source, before)


def test_conditional_template_keeps_the_text_of_a_text_column(qtbot) -> None:
    source = pd.DataFrame(
        {"easyqcid": ["A", "B"], "id": ["0055", "56"], "age": [55, 56]},
        index=[1, 2],
    )
    dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()

    _render_conditional(dialog, "id", "=", "0055")

    assert dialog.editor.formula() == 'IF([id] = "0055", "y", "n")'
    result = FormulaEngine().evaluate(source, dialog.editor.formula())
    assert result.values.tolist() == ["y", "n"]


def test_conditional_template_refuses_a_non_number_on_a_numeric_column(
    qtbot,
) -> None:
    dialog = DerivedColumnDialog(_source(), lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.editor.set_formula("[age] * 2")
    validation_errors = []
    dialog.editor.validationError.connect(validation_errors.append)

    _render_conditional(dialog, "age", "<", "abc")

    assert dialog.editor.formula() == "[age] * 2"
    assert dialog.editor.status_label.property("state") == "invalid"
    assert dialog.editor.status_label.text() == "数值列的比较值必须是数字"
    assert dialog.error_label.text() == "数值列的比较值必须是数字"
    assert dialog.error_label.isVisibleTo(dialog)
    assert validation_errors[-1] == "数值列的比较值必须是数字"


def test_dialog_names_numeric_columns_the_way_the_editor_sees_them(qtbot) -> None:
    """A column label that is not text reaches the editor as text."""
    source = pd.DataFrame({5: [29, 31, 27], "id": ["A", "B", "C"]}, index=[1, 2, 3])
    dialog = DerivedColumnDialog(source, lambda request: request.name)
    qtbot.addWidget(dialog)
    dialog.show()

    _render_conditional(dialog, "5", "=", "3")

    assert dialog.editor.formula() == 'IF([5] = 3, "y", "n")'
