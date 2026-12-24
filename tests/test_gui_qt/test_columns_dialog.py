"""Transactional Columns dialog behavior tests."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QDialogButtonBox

from gui_qt.columns_dialog import ColumnsDialog
from models.table_view_state import ColumnViewState


DEFAULT = ColumnViewState(
    order=("easyqcid", "site", "age", "passed"),
    pinned=("easyqcid",),
)


def _item(editor, column: str):
    for row in range(editor.list_widget.count()):
        item = editor.list_widget.item(row)
        if item.data(Qt.ItemDataRole.UserRole) == column:
            return item
    raise AssertionError(f"missing column item: {column}")


def test_column_search_filters_without_mutating_the_draft(qtbot):
    dialog = ColumnsDialog(DEFAULT, DEFAULT)
    qtbot.addWidget(dialog)
    dialog.show()
    before = dialog.editor.state()

    dialog.editor.search_edit.setText("AGE")
    visible = [
        str(dialog.editor.list_widget.item(row).data(Qt.ItemDataRole.UserRole))
        for row in range(dialog.editor.list_widget.count())
        if not dialog.editor.list_widget.item(row).isHidden()
    ]

    assert visible == ["age"]
    assert dialog.editor.state() == before
    assert dialog.editor.search_edit.accessibleName() == "搜索表格列"


def test_column_visibility_pin_unpin_and_move_keep_one_leading_block(qtbot):
    dialog = ColumnsDialog(DEFAULT, DEFAULT)
    qtbot.addWidget(dialog)
    dialog.show()
    editor = dialog.editor

    site = _item(editor, "site")
    site.setCheckState(Qt.CheckState.Unchecked)
    editor.list_widget.setCurrentItem(site)
    qtbot.mouseClick(editor.pin_button, Qt.MouseButton.LeftButton)
    assert editor.state().pinned == ("easyqcid", "site")
    assert "site" not in editor.state().hidden

    age = _item(editor, "age")
    editor.list_widget.setCurrentItem(age)
    qtbot.mouseClick(editor.pin_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(editor.move_up_button, Qt.MouseButton.LeftButton)
    assert editor.state().order == ("easyqcid", "age", "site", "passed")
    assert editor.state().pinned == ("easyqcid", "age", "site")

    age = _item(editor, "age")
    editor.list_widget.setCurrentItem(age)
    qtbot.mouseClick(editor.unpin_button, Qt.MouseButton.LeftButton)
    assert editor.state().order == ("easyqcid", "site", "age", "passed")
    assert editor.state().pinned == ("easyqcid", "site")
    pinned_count = len(editor.state().pinned)
    assert editor.state().order[:pinned_count] == editor.state().pinned

    passed = _item(editor, "passed")
    passed.setCheckState(Qt.CheckState.Unchecked)
    assert editor.state().hidden == ("passed",)


def test_selected_columns_move_to_the_front_together(qtbot):
    names = ("easyqcid", "site", "age", "sex", "anat_a", "group", "anat_b")
    state = ColumnViewState(order=names, hidden=("anat_b",), pinned=("easyqcid", "site"))
    dialog = ColumnsDialog(state, ColumnViewState(order=names, pinned=("easyqcid",)))
    qtbot.addWidget(dialog)
    dialog.show()
    editor = dialog.editor
    assert not editor.move_front_button.isEnabled()  # easyqcid is selected

    # Search, take all that is found, one click.
    editor.search_edit.setText("anat")
    first, second = _item(editor, "anat_a"), _item(editor, "anat_b")
    view = editor.list_widget
    for item, key in ((first, Qt.KeyboardModifier.NoModifier), (second, Qt.KeyboardModifier.ControlModifier)):
        qtbot.mouseClick(
            view.viewport(), Qt.MouseButton.LeftButton, key,
            view.visualItemRect(item).center() + QPoint(40, 0),
        )
    assert not editor.move_up_button.isEnabled()  # one column at a time
    qtbot.mouseClick(editor.move_front_button, Qt.MouseButton.LeftButton)
    assert editor.state().order == (
        "easyqcid", "site", "anat_a", "anat_b", "age", "sex", "group",
    )
    # A hidden column stays hidden, and the choice is still there.
    assert editor.state().hidden == ("anat_b",)
    assert {item.text() for item in view.selectedItems()} == {"anat_a", "anat_b"}


def _drag_row(qtbot, view, row: int, y: int) -> None:
    port, start = view.viewport(), view.visualItemRect(view.item(row)).center()
    qtbot.mousePress(port, Qt.MouseButton.LeftButton, pos=start)
    for step in (0.5, 1.0):
        qtbot.mouseMove(port, QPoint(start.x(), round(start.y() + (y - start.y()) * step)))
    qtbot.mouseRelease(port, Qt.MouseButton.LeftButton, pos=QPoint(start.x(), y))
    qtbot.wait(10)


def test_columns_are_dragged_within_their_own_area(qtbot):
    names = ("easyqcid", "site", "age", "sex", "group")
    state = ColumnViewState(order=names, pinned=("easyqcid", "site"))
    dialog = ColumnsDialog(state, ColumnViewState(order=names, pinned=("easyqcid",)))
    qtbot.addWidget(dialog)
    dialog.show()
    editor, view = dialog.editor, dialog.editor.list_widget

    _drag_row(qtbot, view, 4, view.visualItemRect(view.item(2)).top() + 2)
    assert editor.state().order == ("easyqcid", "site", "group", "age", "sex")
    # Above the pinned ones: it stops right after them.
    _drag_row(qtbot, view, 4, 1)
    assert editor.state().order == ("easyqcid", "site", "sex", "group", "age")
    assert editor.state().pinned == ("easyqcid", "site")
    _drag_row(qtbot, view, 0, view.visualItemRect(view.item(3)).bottom())
    assert editor.state().order[0] == "easyqcid" and editor.error_text

    # A search hides the columns in between: no dragging then.
    editor.search_edit.setText("s")
    before = editor.state()
    _drag_row(qtbot, view, 2, view.visualItemRect(view.item(1)).top() + 1)
    assert editor.state() == before


def test_easyqcid_controls_cannot_hide_unpin_or_move_identity(qtbot):
    dialog = ColumnsDialog(DEFAULT, DEFAULT)
    qtbot.addWidget(dialog)
    dialog.show()
    editor = dialog.editor
    identity = _item(editor, "easyqcid")
    editor.list_widget.setCurrentItem(identity)

    assert not bool(identity.flags() & Qt.ItemFlag.ItemIsUserCheckable)
    assert not editor.move_up_button.isEnabled()
    assert not editor.move_down_button.isEnabled()
    assert not editor.unpin_button.isEnabled()
    assert not editor.move_selected(1)
    assert not editor.unpin_selected()
    assert editor.state().order[0] == "easyqcid"
    assert "easyqcid" not in editor.state().hidden
    assert editor.state().pinned[0] == "easyqcid"


def test_bulk_visibility_uses_complete_draft_and_preserves_pinned_identity(qtbot):
    dialog = ColumnsDialog(DEFAULT, DEFAULT)
    qtbot.addWidget(dialog)
    dialog.show()
    emitted: list[ColumnViewState] = []
    dialog.applyRequested.connect(emitted.append)
    editor = dialog.editor
    editor.search_edit.setText("age")

    qtbot.mouseClick(editor.deselect_all_button, Qt.MouseButton.LeftButton)

    assert editor.state().hidden == ("site", "age", "passed")
    assert _item(editor, "easyqcid").checkState() == Qt.CheckState.Checked
    assert editor.state().pinned == ("easyqcid",)
    assert emitted == []

    qtbot.mouseClick(editor.select_all_button, Qt.MouseButton.LeftButton)

    assert editor.state().hidden == ()
    assert emitted == []


def test_bulk_visibility_requires_exact_bool_and_is_atomic(qtbot):
    dialog = ColumnsDialog(DEFAULT, DEFAULT)
    qtbot.addWidget(dialog)
    before = dialog.editor.state()

    with pytest.raises(TypeError, match="bool"):
        dialog.editor.set_all_visible(1)

    assert dialog.editor.state() == before


def test_columns_reset_cancel_close_and_apply_are_transactional(qtbot):
    applied = ColumnViewState(
        order=("easyqcid", "age", "site", "passed"),
        hidden=("passed",),
        pinned=("easyqcid", "age"),
    )
    dialog = ColumnsDialog(applied, DEFAULT)
    qtbot.addWidget(dialog)
    dialog.show()
    emitted: list[ColumnViewState] = []
    dialog.applyRequested.connect(emitted.append)

    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Reset),
        Qt.MouseButton.LeftButton,
    )
    assert dialog.editor.state() == DEFAULT
    assert emitted == []
    qtbot.mouseClick(
        dialog.button_box.button(QDialogButtonBox.StandardButton.Cancel),
        Qt.MouseButton.LeftButton,
    )
    assert emitted == []

    close_dialog = ColumnsDialog(applied, DEFAULT)
    qtbot.addWidget(close_dialog)
    close_dialog.show()
    close_emitted: list[ColumnViewState] = []
    close_dialog.applyRequested.connect(close_emitted.append)
    close_dialog.editor.set_state(DEFAULT)
    close_dialog.close()
    assert close_emitted == []

    apply_dialog = ColumnsDialog(applied, DEFAULT)
    qtbot.addWidget(apply_dialog)
    apply_dialog.show()
    accepted: list[ColumnViewState] = []
    apply_dialog.applyRequested.connect(accepted.append)
    qtbot.mouseClick(
        apply_dialog.button_box.button(QDialogButtonBox.StandardButton.Apply),
        Qt.MouseButton.LeftButton,
    )
    assert accepted == [applied]
    assert not apply_dialog.apply_button.isEnabled()
    assert apply_dialog.apply_button.accessibleName() == "应用列设置草稿"
    assert apply_dialog.cancel_button.accessibleName() == "取消列设置编辑"
    assert apply_dialog.reset_button.accessibleName() == "恢复默认列设置"
    apply_dialog.set_error("<b>unsafe</b>")
    assert apply_dialog.editor.error_label.textFormat() == Qt.TextFormat.PlainText
    assert apply_dialog.editor.error_text == "<b>unsafe</b>"


def test_search_has_a_visible_label_and_invalid_state_is_atomic(qtbot):
    dialog = ColumnsDialog(DEFAULT, DEFAULT)
    qtbot.addWidget(dialog)
    dialog.show()
    before = dialog.editor.state()

    assert dialog.editor.search_label.text() == "搜索列"
    assert dialog.editor.search_label.buddy() is dialog.editor.search_edit
    with pytest.raises(ValueError, match="同时隐藏和固定"):
        dialog.editor.set_state(
            ColumnViewState(
                order=DEFAULT.order,
                hidden=("site",),
                pinned=("easyqcid", "site"),
            )
        )
    assert dialog.editor.state() == before
    with pytest.raises(ValueError, match="连续的前置列区"):
        dialog.editor.set_state(
            ColumnViewState(
                order=DEFAULT.order,
                pinned=("easyqcid", "age"),
            )
        )
    assert dialog.editor.state() == before
