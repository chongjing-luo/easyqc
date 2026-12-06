from __future__ import annotations

import pandas as pd
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QDialog,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
)

from core.table_transform import TableTransformEngine
from gui_qt.derived_column_dialog import DerivedColumnDialog
from gui_qt.formula_editor import FormulaEditorWidget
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


def test_dialog_previews_only_referenced_inputs_result_and_error(qtbot) -> None:
    commits = []
    dialog = DerivedColumnDialog(_source(), commits.append)
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("age next")
    dialog.editor.set_formula("[age] + 1")

    qtbot.mouseClick(dialog.preview_button, Qt.LeftButton)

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
    assert cell(dialog.preview_table, 1, 3) == "VALUE 无法转换为数值"
    assert "1 行" in dialog.error_label.text()

    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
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


def test_python_and_grouping_previews_show_every_row(qtbot) -> None:
    source = pd.DataFrame({"easyqcid": [f"S{index:03d}" for index in range(120)], "a": range(120)})
    dialog = DerivedColumnDialog(
        source,
        lambda request: request.name,
        row_count=len(source),
        group_handler=lambda *args: "grp",
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.mode_tabs.setCurrentWidget(dialog.group_page)
    dialog.name_edit.setText("grp")
    dialog.group_size_spin.setValue(50)

    assert dialog.preview()
    assert rows(dialog.preview_table) == 120
    assert dialog.preview_summary_label.text() == "共 120 行"
    assert not dialog.preview_filter_combo.isEnabled()


def test_preview_area_guides_until_a_preview_and_belongs_to_its_mode(qtbot) -> None:
    dialog = DerivedColumnDialog(
        _source(),
        lambda request, overwrite=False: request.name,
        group_handler=lambda name, size: name,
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
    assert not dialog.preview_hint_label.isVisibleTo(dialog)
    assert dialog.preview_summary_label.isVisibleTo(dialog)
    assert dialog.preview_summary_label.property("tone") is None

    # Quick template and advanced formula share the formula: keep the preview.
    dialog.mode_tabs.setCurrentWidget(dialog.advanced_page)
    assert rows(dialog.preview_table) == 3
    # Grouping is another kind of result: its tab starts without a preview.
    dialog.mode_tabs.setCurrentWidget(dialog.group_page)
    assert rows(dialog.preview_table) == 0
    assert dialog.preview_hint_label.isVisibleTo(dialog)
    assert not dialog.view_rows_button.isEnabled()
    # Grouping names its column with the same name row, under the tabs.
    assert dialog.group_page.layout().indexOf(dialog.name_row) == 0


def test_preview_summary_turns_red_when_rows_fail(qtbot) -> None:
    dialog = DerivedColumnDialog(_source(), lambda request, overwrite=False: request.name)
    qtbot.addWidget(dialog)
    dialog.name_edit.setText("broken")
    dialog.editor.set_formula('VALUE("x" & [easyqcid])')

    assert dialog.preview()
    assert dialog.preview_summary_label.property("tone") == "danger"
    # The decision bar holds the error next to the buttons.
    assert dialog.error_label.parent() is dialog.generate_button.parent().parent()
