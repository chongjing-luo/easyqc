"""筛选后隐藏整列为空的列: a filter that keeps rest scans drops the anat columns."""

from __future__ import annotations

import threading

import pandas as pd
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QFileDialog

from core.table_view_service import TableViewError, TableViewService
from gui_qt.table_workspace import QtTableWorkspace
from models.table_view_state import ColumnViewState, FilterCondition, SortRule


def _results() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["s1_anat", "s1_rest", "s2_anat", "s2_rest"],
            "modality": ["anat", "rest", "anat", "rest"],
            "AnatQC.ra.score1": [2, None, 1, None],
            "AnatQC.ra.notes": ["ok", "", "motion", " "],
            "RestQC.ra.score1": [None, 1, None, 2],
            "site": ["A", "A", "B", "B"],
        }
    )


def _keep_rest(workspace: QtTableWorkspace, value: str = "rest") -> None:
    workspace.set_filter_draft(
        (FilterCondition("modality", "==", value, condition_id="c1"),)
    )
    assert workspace.apply_filter_draft()


def _headers(workspace: QtTableWorkspace) -> list[str]:
    model = workspace.table_model
    return [
        model.headerData(column, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole)
        for column in range(model.columnCount())
    ]


def test_service_finds_columns_blank_in_every_filtered_row() -> None:
    service = TableViewService(_results())
    rest = service.apply_state(
        service.default_state().with_conditions(
            (FilterCondition("modality", "==", "rest", condition_id="c1"),)
        )
    )
    # Missing values and text that is only spaces both count as blank.
    assert service.blank_columns(rest, list(_results().columns)) == (
        "AnatQC.ra.score1",
        "AnatQC.ra.notes",
    )
    nothing = service.apply_state(
        service.default_state().with_conditions(
            (FilterCondition("modality", "==", "dwi", condition_id="c1"),)
        )
    )
    assert service.blank_columns(nothing, list(_results().columns)) == ()


def test_keeping_rest_rows_hides_the_anat_columns(qtbot) -> None:
    workspace = QtTableWorkspace(_results())
    qtbot.addWidget(workspace)
    assert len(_headers(workspace)) == 6  # no filter: every column

    _keep_rest(workspace)

    assert workspace.hidden_empty_columns() == {"AnatQC.ra.score1", "AnatQC.ra.notes"}
    assert "AnatQC.ra.score1" not in _headers(workspace)
    assert "RestQC.ra.score1" in _headers(workspace)
    # The filter column stays even though it is not blank anyway; easyqcid first.
    assert _headers(workspace)[0] == "easyqcid"
    assert workspace.columns_status_label.text() == "列 4/6（2 列筛选后为空，未显示）"
    assert workspace.columns_action.text() == "列显示 (4/6)"

    workspace.set_filter_draft(())
    assert workspace.apply_filter_draft()
    assert len(_headers(workspace)) == 6
    assert workspace.columns_status_label.text() == "列 6/6"


def test_a_filter_that_matches_nothing_hides_nothing(qtbot) -> None:
    workspace = QtTableWorkspace(_results())
    qtbot.addWidget(workspace)
    _keep_rest(workspace, "dwi")
    assert workspace.result.matched_total == 0
    assert workspace.hidden_empty_columns() == frozenset()
    assert len(_headers(workspace)) == 6


def test_columns_used_by_the_filter_and_pinned_columns_stay(qtbot) -> None:
    source = _results().assign(flag=[None, None, None, None])
    workspace = QtTableWorkspace(source)
    qtbot.addWidget(workspace)
    workspace.set_filter_draft(
        (
            FilterCondition("modality", "==", "rest", condition_id="c1"),
            FilterCondition("flag", "isna", None, condition_id="c2"),
        )
    )
    assert workspace.apply_filter_draft()
    # flag is blank everywhere, but the filter is about it, so it is shown.
    assert "flag" in _headers(workspace)
    assert "flag" not in workspace.hidden_empty_columns()

    order = workspace.applied_state.columns.order
    pinned = ("easyqcid", "AnatQC.ra.notes")
    assert workspace.apply_column_state(
        ColumnViewState(
            order=(*pinned, *(column for column in order if column not in pinned)),
            pinned=pinned,
        )
    )
    # A pinned column is shown even when it is blank in the filtered rows.
    assert _headers(workspace)[:2] == ["easyqcid", "AnatQC.ra.notes"]
    assert workspace.hidden_empty_columns() == {"AnatQC.ra.score1"}


def test_the_option_can_be_turned_off_in_column_settings(qtbot) -> None:
    workspace = QtTableWorkspace(_results())
    qtbot.addWidget(workspace)
    workspace.show()
    _keep_rest(workspace)

    workspace.open_columns_inspector()
    panel = workspace.inspector_columns_panel
    assert panel.hide_empty_check.isChecked()
    texts = [panel.list_widget.item(row).text() for row in range(panel.list_widget.count())]
    assert "AnatQC.ra.score1   · 筛选后为空，未显示" in texts
    panel.hide_empty_check.setChecked(False)
    texts = [panel.list_widget.item(row).text() for row in range(panel.list_widget.count())]
    assert "AnatQC.ra.score1" in texts  # the mark follows the draft
    assert workspace.apply_view_inspector()

    assert workspace.hide_empty_columns is False
    assert len(_headers(workspace)) == 6
    assert workspace.columns_status_label.text() == "列 6/6"

    workspace.open_columns_inspector()
    assert not workspace.inspector_columns_panel.hide_empty_check.isChecked()
    workspace.reset_view_inspector()
    assert workspace.inspector_columns_panel.hide_empty_check.isChecked()


def test_columns_dialog_carries_the_option_too(qtbot) -> None:
    workspace = QtTableWorkspace(_results())
    qtbot.addWidget(workspace)
    _keep_rest(workspace)
    dialog = workspace.open_columns_dialog()
    assert dialog.editor.hide_empty_check.isChecked()
    dialog.editor.hide_empty_check.setChecked(False)
    dialog.apply_button.click()
    assert workspace.hide_empty_columns is False
    assert len(_headers(workspace)) == 6


def _settled(qtbot, workspace: QtTableWorkspace) -> None:
    """Wait for the background query to come back and be applied (or refused)."""
    qtbot.waitUntil(lambda: not workspace.task_controller.busy, timeout=5000)


def _blank_by_a_fresh_service(source: pd.DataFrame, state) -> frozenset[str]:
    """What a service that scanned nothing yet answers for ``state``.

    The columns it may name follow the rule of the option: every shown column
    except easyqcid, the pinned ones and those a condition reads.
    """
    service = TableViewService(source)
    result = service.apply_state(state)
    keep = {"easyqcid", *state.columns.pinned}
    keep.update(condition.column for condition in state.conditions if condition.column)
    candidates = tuple(
        column for column in state.columns.visible_columns if column not in keep
    )
    return frozenset(service.blank_columns(result, candidates))


def test_a_large_table_finds_its_blank_columns_in_the_background(qtbot, monkeypatch) -> None:
    # flag is blank in every row, but the second condition is about it.
    source = _results().assign(flag=[None, None, None, None])
    workspace = QtTableWorkspace(source, background_row_threshold=1)
    qtbot.addWidget(workspace)
    asked_on_gui_thread: list[bool] = []
    blank_columns = workspace.service.blank_columns

    def counting_blank_columns(*args):
        asked_on_gui_thread.append(threading.current_thread() is threading.main_thread())
        return blank_columns(*args)

    monkeypatch.setattr(workspace.service, "blank_columns", counting_blank_columns)

    workspace.set_filter_draft(
        (
            FilterCondition("modality", "==", "rest", condition_id="c1"),
            FilterCondition("flag", "isna", None, condition_id="c2"),
        )
    )
    assert workspace.apply_filter_draft()
    assert workspace.task_controller.busy  # the commit returned before the work was done
    _settled(qtbot, workspace)

    # Only the background query asked the service (whose first answer for a
    # column scans all of it). Applying the result and the render that follows
    # use that answer instead of asking again.
    assert asked_on_gui_thread and not any(asked_on_gui_thread)
    assert workspace.hidden_empty_columns() == {"AnatQC.ra.score1", "AnatQC.ra.notes"}
    assert workspace.hidden_empty_columns() == _blank_by_a_fresh_service(
        source,
        workspace.applied_state,
    )
    assert "flag" in _headers(workspace)
    assert "AnatQC.ra.score1" not in _headers(workspace)
    assert workspace.columns_status_label.text() == "列 5/7（2 列筛选后为空，未显示）"
    assert not any(asked_on_gui_thread)


def test_a_large_table_without_a_filter_hides_nothing(qtbot) -> None:
    source = _results().assign(flag=[None, None, None, None])
    workspace = QtTableWorkspace(source, background_row_threshold=1)
    qtbot.addWidget(workspace)

    assert workspace.apply_sort_rules((SortRule("site", True),))
    _settled(qtbot, workspace)

    assert workspace.hidden_empty_columns() == frozenset()
    assert "flag" in _headers(workspace)


def test_a_pinned_column_is_kept_by_a_background_commit(qtbot) -> None:
    workspace = QtTableWorkspace(_results(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    _keep_rest(workspace)
    _settled(qtbot, workspace)

    order = workspace.applied_state.columns.order
    pinned = ("easyqcid", "AnatQC.ra.notes")
    assert workspace.apply_column_state(
        ColumnViewState(
            order=(*pinned, *(column for column in order if column not in pinned)),
            pinned=pinned,
        )
    )
    _settled(qtbot, workspace)

    # Blank in the rest rows, but pinned: it stays.
    assert _headers(workspace)[:2] == ["easyqcid", "AnatQC.ra.notes"]
    assert workspace.hidden_empty_columns() == {"AnatQC.ra.score1"}


def test_a_superseded_query_that_returns_late_never_decides_the_blank_columns(
    qtbot,
    monkeypatch,
) -> None:
    workspace = QtTableWorkspace(_results(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    apply_state = workspace.service.apply_state
    started = {"rest": threading.Event(), "anat": threading.Event()}
    release = {"rest": threading.Event(), "anat": threading.Event()}

    def gated_apply(state):
        # Each query returns only when the test lets it.
        value = state.conditions[0].value
        started[value].set()
        release[value].wait(60)
        return apply_state(state)

    monkeypatch.setattr(workspace.service, "apply_state", gated_apply)
    try:
        _keep_rest(workspace)
        assert started["rest"].wait(60)
        _keep_rest(workspace, "anat")  # supersedes the first query before it returns
        release["rest"].set()
        assert started["anat"].wait(60)  # the first query has returned; the pool moved on
        QCoreApplication.sendPostedEvents()

        # Its late answer was dropped: nothing of it reached the table.
        assert workspace.applied_state.conditions == ()
        assert workspace.hidden_empty_columns() == frozenset()
        assert len(_headers(workspace)) == 6

        release["anat"].set()
        _settled(qtbot, workspace)
        assert workspace.hidden_empty_columns() == {"RestQC.ra.score1"}
        assert _headers(workspace) == [
            "easyqcid",
            "modality",
            "AnatQC.ra.score1",
            "AnatQC.ra.notes",
            "site",
        ]
    finally:
        for gate in release.values():
            gate.set()


def test_an_answer_for_another_revision_is_ignored(qtbot, monkeypatch) -> None:
    workspace = QtTableWorkspace(_results(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    before_state = workspace.applied_state
    controller = workspace.task_controller
    # Nothing runs: the test announces each query's answer itself.
    submitted: list[tuple[int, object]] = []
    monkeypatch.setattr(
        controller,
        "submit",
        lambda revision, query: submitted.append((revision, query)),
    )
    _keep_rest(workspace)
    _keep_rest(workspace, "anat")
    (_, rest_query), (anat_revision, anat_query) = submitted
    assert anat_revision != before_state.revision

    # The controller drops a superseded query's answer before it gets this
    # far; the slots must still not take one that carries another revision.
    controller.resultReady.emit(before_state.revision, rest_query())
    controller.errorRaised.emit(before_state.revision, TableViewError("stale failure"))
    assert workspace.applied_state is before_state
    assert workspace.error_text == ""
    assert workspace.hidden_empty_columns() == frozenset()

    controller.resultReady.emit(anat_revision, anat_query())
    assert workspace.hidden_empty_columns() == {"RestQC.ra.score1"}


def test_a_failed_background_blank_scan_keeps_the_hidden_columns(qtbot, monkeypatch) -> None:
    workspace = QtTableWorkspace(_results(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    _keep_rest(workspace)
    _settled(qtbot, workspace)
    before_state = workspace.applied_state
    before_result = workspace.result
    shown = _headers(workspace)

    def fail_scan(*_args):
        raise TableViewError("synthetic blank column failure")

    monkeypatch.setattr(workspace.service, "blank_columns", fail_scan)
    _keep_rest(workspace, "anat")

    qtbot.waitUntil(lambda: bool(workspace.error_text), timeout=5000)
    _settled(qtbot, workspace)
    assert "synthetic blank column failure" in workspace.error_text
    assert workspace.applied_state is before_state
    assert workspace.result is before_result
    # Still the view from before, hidden columns included: the answer already
    # in hand is kept (a fresh scan would raise here), and nothing is cleared.
    assert _headers(workspace) == shown
    assert workspace.hidden_empty_columns() == {"AnatQC.ra.score1", "AnatQC.ra.notes"}
    assert workspace.columns_status_label.text() == "列 4/6（2 列筛选后为空，未显示）"


def test_a_background_query_that_returns_something_invalid_is_refused(
    qtbot,
    monkeypatch,
) -> None:
    workspace = QtTableWorkspace(_results(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    before_state = workspace.applied_state
    before_result = workspace.result

    monkeypatch.setattr("gui_qt.table_workspace._query_state", lambda service, state: object())
    _keep_rest(workspace)

    qtbot.waitUntil(lambda: bool(workspace.error_text), timeout=5000)
    _settled(qtbot, workspace)
    assert workspace.error_text == "后台表格查询返回了无效结果"
    assert workspace.applied_state is before_state
    assert workspace.result is before_result


def test_a_replaced_service_decides_the_blank_columns_afresh(qtbot) -> None:
    workspace = QtTableWorkspace(_results(), background_row_threshold=1)
    qtbot.addWidget(workspace)
    _keep_rest(workspace)
    _settled(qtbot, workspace)
    assert workspace.hidden_empty_columns() == {"AnatQC.ra.score1", "AnatQC.ra.notes"}

    # Same filter after a refresh, but the notes are filled and the site is not.
    refreshed = _results().assign(
        **{
            "AnatQC.ra.notes": ["ok", "fine", "motion", "fine"],
            "site": [None, None, None, None],
        }
    )
    workspace.replace_service(TableViewService(refreshed), preserve_state=True)

    assert workspace.hidden_empty_columns() == {"AnatQC.ra.score1", "site"}
    assert _headers(workspace) == ["easyqcid", "modality", "AnatQC.ra.notes", "RestQC.ra.score1"]


def test_export_leaves_out_the_hidden_blank_columns(qtbot, tmp_path, monkeypatch) -> None:
    workspace = QtTableWorkspace(_results())
    qtbot.addWidget(workspace)
    workspace.show()
    _keep_rest(workspace)
    destination = tmp_path / "rest.csv"
    monkeypatch.setattr(
        QFileDialog,
        "getSaveFileName",
        lambda *_args, **_kwargs: (str(destination), "CSV files (*.csv)"),
    )
    workspace.export_action.trigger()
    qtbot.waitUntil(lambda: workspace.last_export_receipt is not None, timeout=3000)
    exported = pd.read_csv(destination, encoding="utf-8")
    assert list(exported.columns) == ["easyqcid", "modality", "RestQC.ra.score1", "site"]
    assert exported["easyqcid"].tolist() == ["s1_rest", "s2_rest"]


def test_status_in_english(qtbot, tmp_path) -> None:
    from PySide6.QtCore import QSettings

    from gui_qt.i18n import LanguageController

    controller = LanguageController(
        settings=QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    )
    controller.set_language("en")
    try:
        workspace = QtTableWorkspace(_results(), language=controller)
        qtbot.addWidget(workspace)
        _keep_rest(workspace)
        assert workspace.columns_status_label.text() == (
            "Columns 4/6 (2 blank after filtering, not shown)"
        )
    finally:
        controller.set_language("zh_CN")
