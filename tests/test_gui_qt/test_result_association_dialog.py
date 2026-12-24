"""Result link editor: two filtered groups, join column pairs, columns to show."""

from dataclasses import replace

import pandas as pd
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QDialog, QPlainTextEdit, QScrollArea

from core.table_view_service import TableViewService
from gui_qt.filter_dialog import FilterDialog
from gui_qt.i18n import LanguageController
from gui_qt.result_association_dialog import ResultAssociationDialog, default_output_name
from models.result_association import ResultAssociationRule
from models.table_view_state import (
    FilterCondition, FilterExpression, FilterGroup,
    filter_expression_to_json_object,
)


def _filter(column, value):
    return filter_expression_to_json_object(FilterExpression(groups=(
        FilterGroup("g", "all", (FilterCondition(column, "==", value, "c"),)),
    )))


def _table():
    """A results table: one structural and two functional scans per session."""

    return pd.DataFrame({
        "easyqcid": ["S01_anat", "S01_rest01", "S01_rest02", "S02_anat", "S02_rest01"],
        "subject": ["S01", "S01", "S01", "S02", "S02"],
        "session": [1, 1, 1, 1, 1],
        "kind": ["anat", "func", "func", "anat", "func"],
        "AnatQC.alice.score1": ["Good", None, None, "Poor", None],
        "AnatQC.alice.notes": ["ok", None, None, None, None],
    })


def _rule(**changes):
    return replace(ResultAssociationRule(
        "anat", "Anatomical QC", (("subject", "subject"),),
        (("AnatQC.alice.score1", "anat_quality"),),
        _filter("kind", "anat"), _filter("kind", "func"),
    ), **changes)


def _dialog(qtbot, rules=None, table=None, **kwargs):
    dialog = ResultAssociationDialog(
        _table() if table is None else table, (_rule(),) if rules is None else rules, **kwargs,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def _field_row(dialog, column):
    return next(
        row for row in range(dialog.fields_table.rowCount())
        if dialog.fields_table.item(row, 0).data(Qt.UserRole) == column
    )


def _requests(dialog):
    requested = []
    dialog.applyRequested.connect(requested.append)
    return requested


def test_existing_rule_round_trips_through_the_form(qtbot):
    rule = _rule()
    dialog = _dialog(qtbot, (rule,))
    requested = _requests(dialog)
    assert dialog.rule_list.count() == 1
    assert dialog.name_edit.text() == rule.name
    assert [(row.source_combo.currentData(), row.target_combo.currentData()) for row in dialog.key_rows] == [
        ("subject", "subject"),
    ]
    assert dialog.trim_checkbox.isChecked() and dialog.case_checkbox.isChecked()
    assert not dialog.findChildren(QPlainTextEdit)
    # Every results-table column can be shown, the saved one first and ticked.
    assert dialog.fields_table.item(0, 0).data(Qt.UserRole) == "AnatQC.alice.score1"
    assert dialog.fields_table.item(0, 0).checkState() == Qt.Checked
    assert {dialog.fields_table.item(row, 0).data(Qt.UserRole)
            for row in range(dialog.fields_table.rowCount())} == set(_table().columns)
    assert dialog.source_count_label.text() == "筛选后 2 行"
    assert dialog.target_count_label.text() == "筛选后 3 行"
    assert dialog.match_label.text() == "目标组 3 行中 3 行对上来源组；一对多：1 个来源各对上多个目标行（最多 2 个），不需要区分列"

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested == [(rule,)]
    assert not dialog.apply_button.isEnabled()
    dialog.complete_apply()
    assert dialog.result() == QDialog.Accepted


def test_new_rule_with_two_join_pairs_and_ticked_columns(qtbot):
    dialog = _dialog(qtbot, ())
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.add_button, Qt.LeftButton)
    dialog.name_edit.setText("anat")
    assert dialog.match_label.text() == "请选好对接变量：左边是来源组的列，右边是目标组的列"
    first = dialog.key_rows[0]
    first.source_combo.setCurrentIndex(first.source_combo.findData("subject"))
    # The same column is suggested on the target side.
    assert first.target_combo.currentData() == "subject"
    second = dialog.add_key_pair()
    second.source_combo.setCurrentIndex(second.source_combo.findData("session"))
    assert second.target_combo.currentData() == "session"
    # Without groups every row of a session has two other sources: many-to-one.
    assert dialog.match_label.text() == (
        "目标组 5 行中 2 行对上来源组；3 行对上多个来源（最多 2 个），这样不能应用：选一个区分列把它们分开，或用来源筛选只留一个"
    )
    assert dialog.match_label.property("role") == "error"
    dialog.set_field("AnatQC.alice.score1")
    output = dialog.fields_table.item(_field_row(dialog, "AnatQC.alice.score1"), 1).text()
    assert output == default_output_name("anat", "AnatQC.alice.score1") == "anat_AnatQC_alice_score1"
    dialog.set_field("easyqcid", "anat_id")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert "多个来源" in dialog.error_text and not requested
    # Groups as the filter dialog would set them (covered by its own test).
    dialog._drafts[0].source_filter = _filter("kind", "anat")
    dialog._drafts[0].target_filter = _filter("kind", "func")
    dialog._update_counts()
    assert dialog.match_label.text() == "目标组 3 行中 3 行对上来源组；一对多：1 个来源各对上多个目标行（最多 2 个），不需要区分列"
    assert dialog.match_label.property("role") == "secondary"
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    (rule,) = requested[0]
    assert rule.name == "anat"
    assert rule.keys == (("subject", "subject"), ("session", "session"))
    assert rule.fields == (("easyqcid", "anat_id"), ("AnatQC.alice.score1", "anat_AnatQC_alice_score1"))
    assert rule.source_filter == _filter("kind", "anat")
    dialog.set_error("keep open")


def test_removing_a_pair_and_unticking_trim(qtbot):
    dialog = _dialog(qtbot, (_rule(keys=(("subject", "subject"), ("session", "session"))),))
    requested = _requests(dialog)
    assert len(dialog.key_rows) == 2 and dialog.key_rows[0].remove_button is None
    qtbot.mouseClick(dialog.key_rows[1].remove_button, Qt.LeftButton)
    assert len(dialog.key_rows) == 1
    dialog.trim_checkbox.setChecked(False)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested[0][0].keys == (("subject", "subject"),)
    assert requested[0][0].trim is False and requested[0][0].ignore_case is True
    dialog.set_error("keep open")


def test_search_and_ticked_only_hide_rows(qtbot):
    dialog = _dialog(qtbot)
    dialog.field_search.setText("anatqc")
    shown = [dialog.fields_table.item(row, 0).data(Qt.UserRole)
             for row in range(dialog.fields_table.rowCount()) if not dialog.fields_table.isRowHidden(row)]
    assert shown == ["AnatQC.alice.score1", "AnatQC.alice.notes"]
    dialog.field_search.clear()
    dialog.only_checked_box.setChecked(True)
    shown = [row for row in range(dialog.fields_table.rowCount()) if not dialog.fields_table.isRowHidden(row)]
    assert shown == [0]


def test_many_to_one_is_shown_and_blocks_apply(qtbot):
    # Two functional runs of S01 mapped back to its one anatomical scan.
    rule = _rule(source_filter=_filter("kind", "func"), target_filter=_filter("kind", "anat"))
    dialog = _dialog(qtbot, (rule,))
    requested = _requests(dialog)
    assert dialog.match_label.text() == (
        "目标组 2 行中 1 行对上来源组；1 行对上多个来源（最多 2 个），这样不能应用：选一个区分列把它们分开，或用来源筛选只留一个"
    )
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert not requested
    assert "S01_anat ← S01_rest01, S01_rest02" in dialog.error_text
    assert "选一个区分列把这些来源分开" in dialog.error_text
    # One run per link is fine.
    dialog._drafts[0].source_filter = _filter("easyqcid", "S01_rest01")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested[0][0].source_filter == _filter("easyqcid", "S01_rest01")
    dialog.set_error("keep open")


def test_add_delete_and_cancel_do_not_mutate_inputs(qtbot):
    rule = _rule()
    dialog = _dialog(qtbot, (rule,))
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.add_button, Qt.LeftButton)
    assert dialog.rule_list.count() == 2
    dialog.name_edit.setText("New temporary rule")
    qtbot.mouseClick(dialog.delete_button, Qt.LeftButton)
    assert dialog.rule_list.count() == 1
    assert dialog.name_edit.text() == rule.name
    dialog.reject()
    assert not requested
    assert rule == _rule()


def test_unticking_a_rule_keeps_it_and_applies_without_checking_its_columns(qtbot):
    on = _rule()
    # Reads a column that is gone, and names its column like the first rule.
    broken = _rule(rule_id="old", name="Old", keys=(("site", "site"),))
    dialog = _dialog(qtbot, (on, broken))
    requested = _requests(dialog)
    first, second = dialog.rule_list.item(0), dialog.rule_list.item(1)
    assert first.checkState() == second.checkState() == Qt.Checked
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert not requested and dialog.error_text

    # The box at the left of the name, as a user clicks it.
    dialog.rule_list.setCurrentRow(1)
    box = dialog.rule_list.visualItemRect(second)
    qtbot.mouseClick(
        dialog.rule_list.viewport(), Qt.LeftButton, pos=QPoint(box.left() + 16, box.center().y()),
    )
    assert second.checkState() == Qt.Unchecked
    assert second.foreground().color() != first.foreground().color()
    # Typing a name, or switching rules, does not tick it again.
    dialog.name_edit.setText("Older")
    dialog.rule_list.setCurrentRow(0)
    assert second.text() == "Older" and second.checkState() == Qt.Unchecked
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested == [(on, replace(broken, name="Older", enabled=False))]


def test_a_saved_rule_that_is_off_opens_unticked_and_can_be_ticked(qtbot):
    dialog = _dialog(qtbot, (_rule(enabled=False),))
    requested = _requests(dialog)
    item = dialog.rule_list.item(0)
    assert item.checkState() == Qt.Unchecked
    # Its settings are all there to look at and to change.
    assert dialog.name_edit.text() == "Anatomical QC" and dialog.match_label.text()
    item.setCheckState(Qt.Checked)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested == [(_rule(),)]


def test_switching_rules_retains_even_incomplete_drafts(qtbot):
    dialog = _dialog(qtbot, (
        _rule(), _rule(rule_id="other", name="Other", fields=(("AnatQC.alice.notes", "other_notes"),)),
    ))
    dialog.name_edit.clear()
    dialog.fields_table.item(_field_row(dialog, "AnatQC.alice.score1"), 1).setText("changed_output")
    dialog.key_rows[0].target_combo.setCurrentIndex(-1)
    dialog.rule_list.setCurrentRow(1)
    dialog.name_edit.setText("Second edited")
    dialog.rule_list.setCurrentRow(0)
    assert dialog.name_edit.text() == ""
    assert dialog.fields_table.item(_field_row(dialog, "AnatQC.alice.score1"), 1).text() == "changed_output"
    assert dialog.key_rows[0].target_combo.currentIndex() == -1
    dialog.rule_list.setCurrentRow(1)
    assert dialog.name_edit.text() == "Second edited"


def test_apply_failure_unfreezes_and_preserves_full_draft(qtbot):
    dialog = _dialog(qtbot)
    requested = _requests(dialog)
    dialog.name_edit.setText("Updated rule")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert len(requested) == 1
    assert not dialog.name_edit.isEnabled()
    dialog.reject()
    assert dialog.isVisible()
    dialog.set_error("synthetic atomic save failure")
    assert dialog.error_text == "synthetic atomic save failure"
    assert dialog.name_edit.isEnabled() and dialog.apply_button.isEnabled()
    assert dialog.name_edit.text() == "Updated rule"
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested[0] == requested[1]
    dialog.set_error("retry later")


@pytest.mark.parametrize("side", ("source", "target"))
def test_filter_dialog_sets_a_group_and_updates_its_count(qtbot, side):
    other = "target" if side == "source" else "source"
    dialog = _dialog(qtbot, (_rule(**{f"{side}_filter": None}),))
    label = getattr(dialog, f"{side}_count_label")
    assert label.text() == "全部 5 行"
    qtbot.mouseClick(getattr(dialog, f"{side}_filter_button"), Qt.LeftButton)
    editor = dialog.findChild(FilterDialog)
    assert editor is not None and editor.isVisible()
    expression = FilterExpression(groups=(FilterGroup("kinds", "all", (
        FilterCondition("kind", "==", "anat" if side == "source" else "func", "kind"),
    )),))
    editor.editor.set_expression(expression)
    qtbot.mouseClick(editor.apply_button, Qt.LeftButton)
    assert editor.result() == QDialog.Accepted
    assert label.text() == ("筛选后 2 行" if side == "source" else "筛选后 3 行")
    assert getattr(dialog, f"{other}_count_label").text().startswith("筛选后")
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert getattr(requested[0][0], f"{side}_filter") == filter_expression_to_json_object(expression)
    dialog.set_error("keep open")


def test_groups_can_be_filtered_on_result_columns(qtbot):
    dialog = _dialog(qtbot, (_rule(source_filter=_filter("AnatQC.alice.score1", "Good")),))
    assert dialog.source_count_label.text() == "筛选后 1 行"
    assert dialog.match_label.text() == "目标组 3 行中 2 行对上来源组；一对多：1 个来源各对上多个目标行（最多 2 个），不需要区分列"


def test_filter_cancel_does_not_change_rule(qtbot):
    dialog = _dialog(qtbot)
    qtbot.mouseClick(dialog.source_filter_button, Qt.LeftButton)
    editor = dialog.findChild(FilterDialog)
    editor.editor.add_group()
    editor.reject()
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested == [(_rule(),)]
    dialog.set_error("keep open")


@pytest.mark.parametrize("invalid", ("name", "key", "repeated_key", "field", "none_ticked", "conflict", "reserved"))
def test_invalid_draft_has_visible_error_and_does_not_emit(qtbot, invalid):
    dialog = _dialog(qtbot)
    requested = _requests(dialog)
    row = _field_row(dialog, "AnatQC.alice.score1")
    if invalid == "name":
        dialog.name_edit.clear()
    elif invalid == "key":
        dialog.key_rows[0].target_combo.setCurrentIndex(-1)
    elif invalid == "repeated_key":
        extra = dialog.add_key_pair()
        extra.source_combo.setCurrentIndex(extra.source_combo.findData("subject"))
        extra.target_combo.setCurrentIndex(extra.target_combo.findData("session"))
    elif invalid == "field":
        dialog.fields_table.item(row, 1).setText("")
    elif invalid == "none_ticked":
        dialog.fields_table.item(row, 0).setCheckState(Qt.Unchecked)
    elif invalid == "conflict":
        dialog.fields_table.item(row, 1).setText("kind")
    else:
        dialog.fields_table.item(row, 1).setText("Other.rater.score1")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert dialog.error_text and dialog.error_label.isVisible()
    assert not requested
    assert dialog.apply_button.isEnabled()


def test_deleting_all_rules_emits_empty_tuple(qtbot):
    dialog = _dialog(qtbot)
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.delete_button, Qt.LeftButton)
    assert not dialog.name_edit.isEnabled()
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested == [()]
    dialog.set_error("keep open")


def test_missing_saved_columns_are_not_silently_replaced(qtbot):
    saved = _rule(
        keys=(("old_key", "subject"),), fields=(("Removed.former.score9", "old_score"),),
    )
    dialog = _dialog(qtbot, (saved,))
    assert dialog.key_rows[0].source_combo.currentData() == "old_key"
    assert dialog.fields_table.item(0, 0).data(Qt.UserRole) == "Removed.former.score9"
    assert dialog.fields_table.item(0, 0).toolTip() == "总表中暂时没有这一列"
    assert dialog.match_label.text() == "结果关联用到的列不在总表中：old_key"
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    # Not applied, and the saved choice is still there to fix.
    assert not requested and "old_key" in dialog.error_text
    assert dialog.key_rows[0].source_combo.currentData() == "old_key"


def test_duplicate_source_fields_in_saved_rule_round_trip_without_loss(qtbot):
    rule = _rule(fields=(("AnatQC.alice.score1", "first_output"), ("AnatQC.alice.score1", "second_output")))
    dialog = _dialog(qtbot, (rule,))
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested == [(rule,)]
    dialog.set_error("keep open")


def test_output_names_must_be_unique_across_all_rules(qtbot):
    dialog = _dialog(qtbot, (_rule(), _rule(rule_id="second")))
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert "anat_quality" in dialog.error_text
    assert not requested


def test_invalid_filter_remains_open_without_replacing_saved_filter(qtbot):
    dialog = _dialog(qtbot, table=_table().assign(age=[10, 20, 30, 40, 50]))
    qtbot.mouseClick(dialog.source_filter_button, Qt.LeftButton)
    editor = dialog.findChild(FilterDialog)
    editor.editor.set_expression(FilterExpression(groups=(FilterGroup("g", "all", (
        FilterCondition("age", ">", "-", "partial-number"),
    )),)))
    qtbot.mouseClick(editor.apply_button, Qt.LeftButton)
    assert editor.isVisible()
    assert editor.editor.error_text
    editor.reject()
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested == [(_rule(),)]
    dialog.set_error("keep open")


def test_stale_saved_filter_shows_error_without_discarding_rule(qtbot):
    rule = _rule(source_filter=_filter("removed_column", "x"))
    dialog = _dialog(qtbot, (rule,))
    qtbot.mouseClick(dialog.source_filter_button, Qt.LeftButton)
    assert dialog.error_text
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert not requested and "removed_column" in dialog.error_text
    assert dialog._drafts[0].source_filter == rule.source_filter


def test_bilingual_layout_fits_desktop_and_protects_user_text(qtbot):
    language = LanguageController(language="en")
    dialog = _dialog(qtbot, (_rule(name="取消"),), language=language)
    dialog.resize(860, 680)
    assert dialog.windowTitle() == "Result associations"
    assert dialog.name_edit.text() == "取消"
    assert dialog.findChild(QScrollArea) is not None
    assert dialog.minimumSizeHint().width() <= 860
    assert dialog.source_count_label.text() == "2 rows after filtering"
    assert dialog.match_label.text() == "3 of 3 target rows match the source group; one-to-many (source rows feeding several target rows: 1, up to 2 each), no discriminator column needed"
    assert dialog.add_key_button.text() == "Add join column"
    for control in (dialog.rule_list, dialog.name_edit, dialog.fields_table,
                    dialog.source_filter_button, dialog.add_key_button, dialog.apply_button):
        assert control.accessibleName()
        assert control.focusPolicy() != Qt.NoFocus
    language.set_language("zh_CN")
    assert dialog.windowTitle() == "结果关联"
    assert dialog.name_edit.text() == "取消"
    assert dialog.rule_list.item(0).text() == "取消"
    assert dialog.add_key_button.text() == "添加对接变量"


def _count_nunique(monkeypatch):
    """Record the column of every ``Series.nunique`` call (the costly half of profiling)."""
    calls = []
    real = pd.Series.nunique

    def counted(self, *args, **kwargs):
        calls.append(str(self.name))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pd.Series, "nunique", counted)
    return calls


@pytest.mark.parametrize("side", ("source", "target"))
def test_filter_button_opens_the_editor_without_profiling_the_table(qtbot, monkeypatch, side):
    # The dialog profiles its table while it opens: the cost never lands on
    # the first "来源筛选…" / "目标筛选…" click.
    dialog = _dialog(qtbot)
    profiling_calls = _count_nunique(monkeypatch)

    qtbot.mouseClick(getattr(dialog, f"{side}_filter_button"), Qt.LeftButton)
    editor = dialog.findChild(FilterDialog)

    assert editor is not None and editor.isVisible()
    assert profiling_calls == []
    # The editor still edits that side's group as before.
    editor.editor.set_expression(FilterExpression(groups=(FilterGroup("kinds", "all", (
        FilterCondition("kind", "==", "anat", "kind"),
    )),)))
    qtbot.mouseClick(editor.apply_button, Qt.LeftButton)
    assert editor.result() == QDialog.Accepted
    assert getattr(dialog, f"{side}_count_label").text() == "筛选后 2 行"
    assert profiling_calls == []
    # The stub counts any profiling; opening the editor simply did none.
    TableViewService(_table()).profiles
    assert profiling_calls == list(_table().columns)


# ---- many-to-one with a discriminator column --------------------------------

_RUNS = [
    ("S01_anat", "S01", "anat", None, None), ("S01_rest01", "S01", "func", 1, "Good"),
    ("S01_rest02", "S01", "func", 2, "Poor"), ("S02_anat", "S02", "anat", None, None),
    ("S02_rest02", "S02", "func", 2, "Fair"),
]


def _runs_table(rows=None, **extra):
    """(easyqcid, subject, kind, run, score) rows: S01 has runs 1 and 2, S02 only run 2."""

    frame = pd.DataFrame(
        rows if rows is not None else _RUNS,
        columns=["easyqcid", "subject", "kind", "run", "RestQC.alice.score1"],
    )
    for column, value in extra.items():
        frame[column] = value
    return frame


def _runs_rule(**changes):
    return replace(ResultAssociationRule(
        "runs", "Rest runs", (("subject", "subject"),),
        (("RestQC.alice.score1", "rest"),),
        _filter("kind", "func"), _filter("kind", "anat"),
    ), **changes)


def _tick(qtbot, dialog, column):
    """Click one row of the discriminator list as a user does (``None``: no column)."""

    combo = dialog.discriminator_combo
    combo.showPopup()
    row = combo.findData(column)
    assert row >= 0, column
    combo.view().scrollTo(combo.model().index(row, 0))
    rect = combo.view().visualRect(combo.model().index(row, 0))
    qtbot.mouseClick(combo.view().viewport(), Qt.LeftButton, pos=rect.center())
    combo.hidePopup()


def test_discriminator_and_suffix_can_be_chosen_applied_and_loaded_back(qtbot):
    dialog = _dialog(qtbot, (_runs_rule(),), table=_runs_table())
    requested = _requests(dialog)
    assert dialog.discriminator_combo.currentIndex() == 0
    assert dialog.discriminator_combo.currentData() is None
    assert dialog.discriminator_combo.itemText(0) == "不区分（一个目标行只对一个来源）"
    assert [
        dialog.discriminator_combo.itemData(row)
        for row in range(1, dialog.discriminator_combo.count())
    ] == ["subject", "kind", "run", "RestQC.alice.score1"]
    # Without a discriminator the suffix has no meaning.
    assert not dialog.suffix_edit.isEnabled() and dialog.suffix_edit.text() == ""
    _tick(qtbot, dialog, "run")
    assert dialog.suffix_edit.isEnabled()
    dialog.suffix_edit.setText("_{index}")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    (rule,) = requested[0]
    assert (rule.discriminator, rule.output_suffix) == (("run",), "_{index}")
    dialog.set_error("keep open")
    # The saved rule comes back in the two fields.
    reopened = _dialog(qtbot, (rule,), table=_runs_table())
    assert reopened.discriminator_combo.currentData() == "run"
    assert reopened.suffix_edit.text() == "_{index}"
    assert reopened.suffix_edit.isEnabled()
    # A rule whose saved discriminator column is gone stays visible.
    gone = _dialog(qtbot, (_runs_rule(discriminator="vanished"),), table=_runs_table())
    assert gone.discriminator_combo.currentData() == "vanished"
    assert gone.discriminator_combo.itemText(gone.discriminator_combo.currentIndex()) == "vanished"


def test_discriminator_counts_sources_and_new_columns_and_follows_the_form(qtbot):
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run"),), table=_runs_table())
    assert dialog.match_label.text() == "目标组 2 行中 2 行对上来源组；共对上 3 个来源行，新列名将生成 2 列"
    assert dialog.match_label.property("role") == "secondary"
    # Three different runs over all target rows give three columns.
    table = _runs_table(_RUNS[:4] + [("S02_rest02", "S02", "func", 3, "Fair")])
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run"),), table=table)
    assert dialog.match_label.text() == "目标组 2 行中 2 行对上来源组；共对上 3 个来源行，新列名将生成 3 列"
    # Switching the discriminator off brings the usual many-to-one message
    # back: the structural row with two sources no longer counts as matched.
    _tick(qtbot, dialog, None)
    assert dialog.match_label.text() == (
        "目标组 2 行中 1 行对上来源组；1 行对上多个来源（最多 2 个），这样不能应用：选一个区分列把它们分开，或用来源筛选只留一个"
    )
    assert dialog.match_label.property("role") == "error"
    # A value with a dot is written with "_": run 1.5 gives rest_1_5.
    table = _runs_table(_RUNS[:2] + [("S01_rest02", "S01", "func", "1.5", "Poor")])
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run"),), table=table)
    assert dialog.match_label.property("role") == "secondary"
    assert dialog.discriminator_advice.text() == "将生成：rest_1、rest_1_5"


def test_one_source_per_target_row_needs_no_discriminator_and_hides_it(qtbot):
    """一对一时根本不出现区分列，摘要写明是一对一、不需要区分列。"""
    dialog = _dialog(qtbot, (_runs_rule(source_filter=_filter("run", "2")),), table=_runs_table())
    assert dialog.match_label.text() == "目标组 2 行中 2 行对上来源组；一对一，不需要区分列"
    assert dialog.discriminator_box.isHidden()
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested[0][0].discriminator == ()


def test_many_to_one_offers_the_discriminator_with_a_suggested_column(qtbot):
    """多对一时才出现区分列，并推荐能把来源分开的列；点一下就选上，规则随即可以应用。"""
    dialog = _dialog(qtbot, (_runs_rule(),), table=_runs_table())
    assert not dialog.discriminator_box.isHidden()
    assert dialog.match_label.property("role") == "error"
    advice = dialog.discriminator_advice.text()
    # run tells S01's two runs apart (2 column groups); the score column too,
    # but it is a rating result column and never suggested.
    assert advice.startswith("点一列用来区分：") and '<a href="pick:0">run</a>（2 组新列）' in advice
    assert "RestQC" not in advice

    dialog.discriminator_advice.linkActivated.emit("pick:0")

    assert dialog.discriminator_combo.checked() == ("run",)
    assert dialog.match_label.property("role") == "secondary"
    assert dialog.discriminator_advice.text() == "将生成：rest_1、rest_2"
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested[0][0].discriminator == ("run",)


def test_a_discriminator_no_longer_needed_is_kept_but_can_be_dropped_in_one_click(qtbot):
    """保存时需要区分列，后来数据变成一对一：规则照旧（列名不变），但提示用不着了，可以一键去掉。"""
    single = _runs_table(_RUNS[:2] + _RUNS[3:])          # S01 keeps run 1 only
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run"),), table=single)
    assert not dialog.discriminator_box.isHidden()
    assert "现在每个目标行只对上一个来源，用不着区分列。" in dialog.discriminator_advice.text()

    dialog.discriminator_advice.linkActivated.emit("none")

    assert dialog.discriminator_combo.checked() == ()
    assert dialog.discriminator_box.isHidden()
    assert dialog.match_label.text().endswith("；一对一，不需要区分列")


def test_one_to_many_is_named_and_needs_no_discriminator(qtbot):
    """一个来源带到几个目标行上（一对多）：摘要写明一对多和最多带到几行，
    选错对接变量（太粗）时一眼能看出来；同样不出现区分列。"""
    table = _runs_table([
        ("S01_anat", "S01", "anat", None, "Good"), ("S01_rest01", "S01", "func", 1, None),
        ("S01_rest02", "S01", "func", 2, None), ("S01_rest03", "S01", "func", 3, None),
        ("S02_anat", "S02", "anat", None, "Fair"), ("S02_rest01", "S02", "func", 1, None),
    ])
    rule = _runs_rule(source_filter=_filter("kind", "anat"), target_filter=_filter("kind", "func"))
    dialog = _dialog(qtbot, (rule,), table=table)
    assert dialog.match_label.text() == (
        "目标组 4 行中 4 行对上来源组；一对多：1 个来源各对上多个目标行（最多 3 个），不需要区分列"
    )
    assert dialog.discriminator_box.isHidden()


def test_source_rows_left_out_for_a_blank_discriminator_are_counted(qtbot):
    table = _runs_table(_RUNS[:2] + [("S01_rest02", "S01", "func", None, "Poor")] + _RUNS[3:])
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run"),), table=table)
    assert dialog.match_label.text().endswith("；1 个来源行的区分列为空，没有带过去")


def test_a_rank_suffix_warns_that_new_values_move_the_columns(qtbot):
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run", output_suffix="_{index}"),), table=_runs_table())
    assert "以后来源里多出新的区分值时，同一列可能换成别的来源" in dialog.suffix_hint.text()
    dialog.suffix_edit.setText("_{value}")
    assert "同一列可能换成别的来源" not in dialog.suffix_hint.text()


def test_repeated_discriminator_values_show_in_red_and_block_apply(qtbot):
    table = _runs_table(_RUNS[:4] + [
        ("S02_rest01", "S02", "func", 1, "Fair"), ("S02_rest02", "S02", "func", 1, "Poor"),
    ])
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run"),), table=table)
    requested = _requests(dialog)
    assert dialog.match_label.text() == (
        "目标组 2 行中 1 行对上来源组；1 行对上的来源行在区分列上重复，不能应用："
        "同一个目标行对上的来源行，区分列的值要互不相同"
    )
    assert dialog.match_label.property("role") == "error"
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert not requested
    assert "S02_anat ← 1: S02_rest01, S02_rest02" in dialog.error_text
    assert "区分列" in dialog.error_text


def test_generated_names_are_checked_before_apply(qtbot):
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run"),), table=_runs_table(rest_1="existing"))
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert not requested
    assert "rest_1" in dialog.error_text
    assert "新列名不能重复" in dialog.error_text


def test_an_invalid_suffix_is_shown_and_nothing_is_applied(qtbot):
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run"),), table=_runs_table())
    requested = _requests(dialog)
    dialog.suffix_edit.setText("_{value}{index}")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert not requested
    assert "Rest runs" in dialog.error_text and "无效" in dialog.error_text


def test_discriminator_fields_are_english_in_english_mode(qtbot):
    language = LanguageController(language="en")
    dialog = _dialog(
        qtbot, (_runs_rule(discriminator="run", output_suffix="_{index}"),),
        table=_runs_table(), language=language,
    )
    assert dialog.discriminator_combo.itemText(0) == "No discriminator (one source per target row)"
    assert dialog.discriminator_combo.accessibleName() == "Discriminator column"
    assert dialog.suffix_edit.accessibleName() == "Output name suffix"
    # The placeholders are the same in every interface language.
    assert dialog.suffix_edit.text() == "_{index}"
    assert dialog.suffix_edit.placeholderText() == "_{value}"
    shown = dialog.match_label.text() + dialog.suffix_hint.text() + dialog.hint_label.text()
    assert not any("\u4e00" <= character <= "\u9fff" for character in shown)
    assert "giving 2 new columns" in dialog.match_label.text()
    dialog.suffix_edit.setText("_{value}")
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested[0][0].output_suffix == "_{value}"
    dialog.set_error("keep open")
    language.set_language("zh_CN")
    assert dialog.discriminator_combo.itemText(0) == "不区分（一个目标行只对一个来源）"
    assert dialog.suffix_edit.text() == "_{value}"
    assert dialog.suffix_edit.placeholderText() == "_{value}"


def test_discriminator_columns_are_ticked_in_order_and_come_back(qtbot):
    dialog = _dialog(qtbot, (_runs_rule(),), table=_runs_table())
    assert dialog.discriminator_summary.text() == ""
    _tick(qtbot, dialog, "run")
    _tick(qtbot, dialog, "subject")
    assert dialog.discriminator_combo.checked() == ("run", "subject")
    assert dialog.discriminator_summary.text() == "run、subject"
    assert dialog.suffix_edit.isEnabled()
    dialog.suffix_edit.setText("_s{value:subject}_r{value:run}")
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    (rule,) = requested[0]
    assert rule.discriminator == ("run", "subject")
    assert rule.output_suffix == "_s{value:subject}_r{value:run}"
    dialog.set_error("keep open")
    reopened = _dialog(qtbot, (rule,), table=_runs_table())
    assert reopened.discriminator_combo.checked() == ("run", "subject")
    assert reopened.discriminator_summary.text() == "run、subject"
    # Unticking keeps the order of the others; the last one gone disables the suffix.
    _tick(qtbot, reopened, "run")
    assert reopened.discriminator_combo.checked() == ("subject",)
    assert reopened.discriminator_summary.text() == "subject"
    _tick(qtbot, reopened, "subject")
    assert reopened.discriminator_combo.checked() == ()
    assert reopened.discriminator_summary.text() == ""
    assert not reopened.suffix_edit.isEnabled()
    # The first choice clears every column.
    _tick(qtbot, reopened, "kind")
    _tick(qtbot, reopened, "subject")
    assert reopened.discriminator_combo.checked() == ("kind", "subject")
    _tick(qtbot, reopened, None)
    assert reopened.discriminator_combo.checked() == ()
    assert not reopened.suffix_edit.isEnabled()


def test_saved_discriminator_columns_missing_from_the_table_stay_listed(qtbot):
    dialog = _dialog(qtbot, (_runs_rule(discriminator=("run", "vanished")),), table=_runs_table())
    assert dialog.discriminator_combo.checked() == ("run", "vanished")
    assert dialog.discriminator_summary.text() == "run、vanished"
    row = dialog.discriminator_combo.findData("vanished")
    assert dialog.discriminator_combo.itemText(row) == "vanished"
    assert dialog.discriminator_combo.itemData(row, Qt.ToolTipRole) == "总表中暂时没有这一列"


def test_a_repeated_combination_shows_in_red_and_blocks_apply(qtbot):
    table = _runs_table([
        ("S01_anat", "S01", "anat", None, None), ("S01_rest01", "S01", "func", 1, "Good"),
        ("S01_rest02", "S01", "func", 1, "Poor"),
    ], session=[None, "02", "02"])           # both runs numbered 1 in session 02
    dialog = _dialog(qtbot, (_runs_rule(discriminator=("session", "run")),), table=table)
    requested = _requests(dialog)
    assert "1 行对上的来源行在区分列上重复，不能应用" in dialog.match_label.text()
    assert dialog.match_label.property("role") == "error"
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert not requested
    assert "S01_anat ← 02_1: S01_rest01, S01_rest02" in dialog.error_text


def test_a_suffix_naming_a_column_that_is_no_discriminator_is_refused(qtbot):
    dialog = _dialog(qtbot, (_runs_rule(discriminator="run"),), table=_runs_table())
    requested = _requests(dialog)
    dialog.suffix_edit.setText("_{value:kind}")
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert not requested
    assert "不是这条规则的区分列" in dialog.error_text and "'kind'" in dialog.error_text


def test_the_multi_column_suffix_hint_is_english_in_english_mode(qtbot):
    language = LanguageController(language="en")
    dialog = _dialog(
        qtbot, (_runs_rule(discriminator=("run", "subject"), output_suffix="_{value:run}"),),
        table=_runs_table(_RUNS[:4]), language=language,      # runs 1 and 2 only
    )
    assert dialog.suffix_edit.text() == "_{value:run}"
    hint = dialog.suffix_hint.text()
    for placeholder in ("{value}", "{value:column}", "{index}"):
        assert placeholder in hint
    shown = hint + dialog.match_label.text() + dialog.hint_label.text() + dialog.discriminator_summary.text()
    assert not any("\u4e00" <= character <= "\u9fff" for character in shown)
    assert dialog.discriminator_summary.text() == "run, subject"
    dialog.suffix_edit.setText("_{value:run}")
    requested = _requests(dialog)
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert requested[0][0].output_suffix == "_{value:run}"
