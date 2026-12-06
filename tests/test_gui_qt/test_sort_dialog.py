"""Transactional Sort dialog behavior tests."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialogButtonBox, QLabel

from gui_qt.sort_dialog import SortDialog
from models.table_view_state import SortRule


COLUMNS = ("easyqcid", "site", "age", "passed")


def test_sort_editor_real_buttons_preserve_ordered_priority(qtbot):
    dialog = SortDialog(
        COLUMNS,
        (SortRule("site", True), SortRule("age", False)),
    )
    qtbot.addWidget(dialog)
    dialog.show()

    second = dialog.editor.rule_rows[1]
    qtbot.mouseClick(second.move_up_button, Qt.MouseButton.LeftButton)
    assert dialog.editor.rules() == (
        SortRule("age", False),
        SortRule("site", True),
    )
    assert [row.priority_label.text() for row in dialog.editor.rule_rows] == [
        "1",
        "2",
    ]

    qtbot.mouseClick(
        dialog.editor.rule_rows[1].remove_button,
        Qt.MouseButton.LeftButton,
    )
    qtbot.mouseClick(dialog.editor.add_button, Qt.MouseButton.LeftButton)
    assert dialog.editor.rules() == (
        SortRule("age", False),
        SortRule("easyqcid", True),
    )


def test_duplicate_sort_apply_stays_open_and_emits_nothing(qtbot):
    dialog = SortDialog(COLUMNS, ())
    qtbot.addWidget(dialog)
    dialog.show()
    emitted: list[tuple[SortRule, ...]] = []
    dialog.applyRequested.connect(emitted.append)

    qtbot.mouseClick(dialog.editor.add_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(dialog.editor.add_button, Qt.MouseButton.LeftButton)
    for row in dialog.editor.rule_rows:
        row.column_combo.setCurrentIndex(row.column_combo.findData("site"))
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )

    assert dialog.isVisible()
    assert emitted == []
    assert "只能用于一条排序规则" in dialog.editor.error_text
    assert dialog.editor.error_label.textFormat() == Qt.TextFormat.PlainText


def test_sort_reset_cancel_close_and_apply_are_transactional(qtbot):
    applied = (SortRule("site", True),)
    dialog = SortDialog(COLUMNS, applied)
    qtbot.addWidget(dialog)
    dialog.show()
    emitted: list[tuple[SortRule, ...]] = []
    dialog.applyRequested.connect(emitted.append)

    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Reset),
        Qt.MouseButton.LeftButton,
    )
    assert dialog.editor.rules() == ()
    assert emitted == []
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Cancel),
        Qt.MouseButton.LeftButton,
    )
    assert emitted == []

    close_dialog = SortDialog(COLUMNS, applied)
    qtbot.addWidget(close_dialog)
    close_dialog.show()
    close_emitted: list[tuple[SortRule, ...]] = []
    close_dialog.applyRequested.connect(close_emitted.append)
    close_dialog.editor.set_rules((SortRule("age", False),))
    close_dialog.close()
    assert close_emitted == []

    apply_dialog = SortDialog(COLUMNS, applied)
    qtbot.addWidget(apply_dialog)
    apply_dialog.show()
    accepted: list[tuple[SortRule, ...]] = []
    apply_dialog.applyRequested.connect(accepted.append)
    apply_dialog.editor.set_rules((SortRule("age", False),))
    qtbot.mouseClick(
        apply_dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    assert accepted == [(SortRule("age", False),)]
    assert not apply_dialog.apply_button.isEnabled()
    assert apply_dialog.apply_button.accessibleName() == "应用排序草稿"
    assert apply_dialog.cancel_button.accessibleName() == "取消排序编辑"
    assert apply_dialog.reset_button.accessibleName() == "清空排序草稿"


def test_sort_fields_have_visible_labels_and_invalid_set_is_atomic(qtbot):
    applied = (SortRule("site", True),)
    dialog = SortDialog(COLUMNS, applied)
    qtbot.addWidget(dialog)
    dialog.show()

    labels = {label.text() for label in dialog.editor.findChildren(QLabel)}
    assert {"优先级", "列", "方向"} <= labels
    with pytest.raises(ValueError, match="Unknown sort column"):
        dialog.editor.set_rules((SortRule("missing", False),))
    assert dialog.editor.rules() == applied


def test_sort_rows_can_sort_by_formula(qtbot):
    from gui_qt.sort_panel import MAX_FORMULA_SORT_RULES, SORT_FORMULA_KEY

    formula = SortRule("", False, "ABS([age] - 30)")
    dialog = SortDialog(COLUMNS, (formula, SortRule("site", True)))
    qtbot.addWidget(dialog)
    dialog.show()
    first, second = dialog.editor.rule_rows
    assert first.is_formula
    assert not first.formula_edit.isHidden()
    assert first.formula_edit.text() == "ABS([age] - 30)"
    assert second.formula_edit.isHidden()
    combo = second.column_combo
    assert combo.itemText(combo.count() - 1) == "用公式排序…"

    combo.setCurrentIndex(combo.findData(SORT_FORMULA_KEY))
    assert second.is_formula and not second.formula_edit.isHidden()
    second.formula_edit.setText("  LEN([site]) ")
    assert dialog.editor.rules() == (formula, SortRule("", True, "LEN([site])"))

    # Two formula keys are not "duplicate columns"; the dialog emits them.
    emitted = []
    dialog.applyRequested.connect(emitted.append)
    qtbot.mouseClick(dialog.apply_button, Qt.MouseButton.LeftButton)
    assert emitted == [dialog.editor.rules()]

    # Once every column has a key, "add" adds formula keys up to the limit.
    dialog.editor.set_rules(tuple(SortRule(column) for column in COLUMNS))
    row = dialog.editor.add_rule()
    assert row.is_formula and row.formula_edit.text() == ""
    for _ in range(MAX_FORMULA_SORT_RULES - 1):
        dialog.editor.add_rule()
    assert not dialog.editor.add_button.isEnabled()
