"""新增列 › 只计算筛选出的行: the option, its wording and what it sends."""

from __future__ import annotations

import threading
import time

import pandas as pd
import pytest
from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from core.configuration_service import ConfigurationService
from core.journal_service import JournalService
from core.project_service import ProjectService
from core.python_table_session import PythonTableRules
from core.row_scope import FilteredRows
from core.table_service import TableService
from gui_qt.derived_column_dialog import DerivedColumnDialog
from gui_qt.i18n import LanguageController
from gui_qt.python_column_page import PythonTabConfig
from gui_qt.table_workspace import QtTableWorkspace
from models.table_view_state import FilterCondition
from tests.test_gui_qt.table_text import cell, cols, header, rows


def _source() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["S1", "S2", "S3", "S4", "S5"],
            "age": [10, 20, 30, 40, 50],
            "site": ["A", "B", "A", "B", "A"],
        }
    )


SITE_A = FilteredRows(active=True, easyqcids=("S1", "S3", "S5"), view_rows=3)


class _Calls:
    def __init__(self) -> None:
        self.formula = []
        self.assignment = []

    def persist(self, request, overwrite=False, **kwargs):
        self.formula.append((request.name, overwrite, kwargs))
        return request.name

    def assignment_handler(self, name, raters, per_item, seed, strata, overwrite, **kwargs):
        self.assignment.append((name, tuple(raters), per_item, overwrite, kwargs))
        return name


def _dialog(qtbot, filtered=SITE_A, calls=None, **options) -> DerivedColumnDialog:
    calls = calls or _Calls()
    dialog = DerivedColumnDialog(
        _source(),
        calls.persist,
        row_count=5,
        allow_overwrite=True,
        assignment_handler=calls.assignment_handler,
        filtered_rows=filtered,
        **options,
    )
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def _commit(qtbot, dialog) -> None:
    with qtbot.waitSignal(dialog.columnCommitted, timeout=5000):
        qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)


def _wait_preview(qtbot, dialog) -> None:
    """A preview is computed off the GUI thread: wait until its result has landed."""

    qtbot.waitUntil(lambda: not dialog.preview_controller.busy, timeout=5000)


def _failing_source() -> pd.DataFrame:
    return _source().assign(raw=["4", "bad", "bad", "8", "x"])


def test_scoped_preview_with_row_errors_shows_what_the_synchronous_dialog_showed(
    qtbot,
) -> None:
    # Texts recorded before the preview moved to the background, once with the
    # option ticked and once without.
    expected = {
        True: (
            [["S1", "4", "4.0", ""], ["S3", "bad", "", "VALUE 无法转换为数值"], ["S5", "x", "", "VALUE 无法转换为数值"]],
            "公式有 2 行无法处理（索引 2: VALUE 无法转换为数值; 索引 4: VALUE 无法转换为数值）",
            "共 3 行 · 出错 2 行 · 结果为空 0 行",
        ),
        False: (
            [
                ["S1", "4", "4.0", ""],
                ["S2", "bad", "", "VALUE 无法转换为数值"],
                ["S3", "bad", "", "VALUE 无法转换为数值"],
                ["S4", "8", "8.0", ""],
                ["S5", "x", "", "VALUE 无法转换为数值"],
            ],
            "公式有 3 行无法处理（索引 1: VALUE 无法转换为数值; 索引 2: VALUE 无法转换为数值; 索引 4: VALUE 无法转换为数值）",
            "共 5 行 · 出错 3 行 · 结果为空 0 行",
        ),
    }
    for ticked, (shown, error, summary) in expected.items():
        dialog = DerivedColumnDialog(
            _failing_source(),
            lambda request, overwrite=False, **kwargs: request.name,
            row_count=5,
            allow_overwrite=True,
            filtered_rows=SITE_A,
        )
        qtbot.addWidget(dialog)
        dialog.show()
        dialog.name_edit.setText("num")
        dialog.editor.set_formula("VALUE([raw])")
        dialog.scope_check.setChecked(ticked)

        assert dialog.preview()
        _wait_preview(qtbot, dialog)

        assert [header(dialog.preview_table, index) for index in range(cols(dialog.preview_table))] == [
            "easyqcid",
            "raw",
            "num",
            "错误",
        ]
        assert [
            [cell(dialog.preview_table, row, column) for column in range(4)]
            for row in range(rows(dialog.preview_table))
        ] == shown
        assert dialog.error_label.text() == error
        assert dialog.preview_summary_label.text() == summary


def test_ticked_preview_of_a_100k_row_table_returns_within_50_ms(qtbot) -> None:
    count = 100_000
    source = pd.DataFrame(
        {
            "easyqcid": [f"S{index:06d}" for index in range(count)],
            "age": [index % 62 + 18 for index in range(count)],
            "site": ["A" if index % 2 else "B" for index in range(count)],
        }
    )
    # Half of the rows: the subset is taken off the GUI thread as well.
    ids = tuple(source.loc[source["site"] == "A", "easyqcid"])
    dialog = DerivedColumnDialog(
        source,
        lambda request, overwrite=False, **kwargs: request.name,
        row_count=count,
        filtered_rows=FilteredRows(active=True, easyqcids=ids, view_rows=len(ids)),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.name_edit.setText("next")
    dialog.editor.set_formula("[age] * 2")
    dialog.scope_check.setChecked(True)

    calls = []
    for _ in range(3):
        started = time.perf_counter()
        assert dialog.preview()
        calls.append((time.perf_counter() - started) * 1000)
        _wait_preview(qtbot, dialog)

    assert min(calls) < 50, calls
    assert rows(dialog.preview_table) == len(ids)
    assert dialog.preview_summary_label.text() == f"共 {len(ids):,} 行 · 出错 0 行 · 结果为空 0 行"


def test_no_option_without_a_filterable_table(qtbot) -> None:
    dialog = _dialog(qtbot, filtered=None)
    assert not dialog.scope_row.isVisible()
    assert dialog._scope_rows() is None


def test_without_a_filter_the_option_says_every_row_is_computed(qtbot) -> None:
    dialog = _dialog(qtbot, filtered=FilteredRows(active=False))
    assert dialog.scope_row.isVisible()
    assert not dialog.scope_check.isEnabled()
    assert dialog.scope_check.text() == "只计算筛选出的行"
    assert dialog.scope_hint_label.text() == "表格当前没有筛选，将对全部 5 行计算。"

    empty = _dialog(qtbot, filtered=FilteredRows(active=True))
    assert not empty.scope_check.isEnabled()
    assert empty.scope_hint_label.text() == "当前筛选没有匹配的行，将对全部 5 行计算。"


def test_option_off_by_default_and_wording_follows_each_mode(qtbot) -> None:
    dialog = _dialog(qtbot)
    assert dialog.scope_check.isEnabled() and not dialog.scope_check.isChecked()
    assert dialog.scope_check.text() == "只计算筛选出的 3 行"
    assert dialog.scope_hint_label.text() == "未勾选：对全部 5 行计算，筛选不影响结果。"
    assert dialog.preview_title_label.text() == "预览（全部行）"

    dialog.scope_check.setChecked(True)
    assert dialog.scope_hint_label.text() == "只计算这 3 行；其余 2 行不计算，新列在这些行留空。"
    assert dialog.preview_title_label.text() == "预览（筛选出的 3 行）"
    assert dialog.preview_hint_label.text() == (
        "点「预览结果」对筛选出的 3 行计算；结果和逐行错误在单独窗口中查看。"
    )
    # Overwriting an existing column keeps the other rows' values.
    dialog.name_edit.setText("age")
    dialog.overwrite_check.setChecked(True)
    assert dialog.scope_hint_label.text() == "只重新计算这 3 行；其余 2 行不计算，保留原值。"
    dialog.name_edit.setText("new_name")
    assert dialog.scope_hint_label.text() == "只计算这 3 行；其余 2 行不计算，新列在这些行留空。"

    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    assert dialog.name_edit.text() == "new_name"  # a typed name is kept
    assert dialog.scope_hint_label.text() == "只给这 3 行分配评分者；其余 2 行留空。"
    dialog.name_edit.setText("site")
    assert dialog.scope_hint_label.text() == (
        "只重新分配这 3 行；其余 2 行保留原来的分配，均衡时计入它们已分到的数量。"
    )


def test_a_filter_that_shows_every_row_says_so(qtbot) -> None:
    dialog = _dialog(
        qtbot, filtered=FilteredRows(active=True, easyqcids=tuple(_source()["easyqcid"]), view_rows=5)
    )
    dialog.scope_check.setChecked(True)
    assert dialog.scope_hint_label.text() == "筛选出的就是全部 5 行，结果与不勾选相同。"


def test_long_table_counts_easyqcids_and_table_rows(qtbot) -> None:
    dialog = _dialog(qtbot, filtered=FilteredRows(active=True, easyqcids=("S1", "S2"), view_rows=6))
    assert dialog.scope_check.text() == "只计算筛选出的 2 个 easyqcid（表格中 6 行）"


def test_formula_preview_and_commit_use_only_the_rows(qtbot) -> None:
    calls = _Calls()
    dialog = _dialog(qtbot, calls=calls)
    dialog.name_edit.setText("age2")
    dialog.editor.set_formula("[age] * 2")
    dialog.scope_check.setChecked(True)

    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    preview = dialog.preview_rows
    assert rows(dialog.preview_table) == 3
    assert [cell(dialog.preview_table, row, 0) for row in range(3)] == ["S1", "S3", "S5"]
    assert dialog.preview_summary_label.text().startswith("共 3 行")

    _commit(qtbot, dialog)
    assert calls.formula == [("age2", False, {"rows": ("S1", "S3", "S5")})]
    assert len(preview) == 3


def test_unticked_commit_sends_no_rows(qtbot) -> None:
    calls = _Calls()
    dialog = _dialog(qtbot, calls=calls)
    dialog.name_edit.setText("age2")
    dialog.editor.set_formula("[age] * 2")
    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert rows(dialog.preview_table) == 5
    _commit(qtbot, dialog)
    assert calls.formula == [("age2", False, {})]


def test_overwrite_confirmation_names_the_rows(qtbot, monkeypatch) -> None:
    calls = _Calls()
    dialog = _dialog(qtbot, calls=calls)
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda _parent, _title, text, *args: questions.append(text) or QMessageBox.StandardButton.Yes,
    )
    dialog.name_edit.setText("site")
    dialog.overwrite_check.setChecked(True)
    dialog.editor.set_formula('LOWER([site])')
    dialog.scope_check.setChecked(True)
    _commit(qtbot, dialog)
    assert questions == [
        "将用当前数据(含最新已保存评分)重新计算筛选出的 3 行，覆盖列“site”在这些行的现有值；"
        "其余 2 行保留原值。该操作不可撤销。继续?"
    ]
    assert calls.formula == [("site", True, {"rows": ("S1", "S3", "S5")})]


def test_assignment_sends_the_rows(qtbot) -> None:
    calls = _Calls()
    dialog = _dialog(qtbot, calls=calls)
    dialog.scope_check.setChecked(True)
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.assign_raters_edit.setText("r1, r2")
    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert dialog.name_edit.text() == "rater"
    assert dialog.assign_stats_label.text().startswith("预览统计（筛选出的 3 行）: ")
    assert dialog.assign_stats_label.text().endswith("｜ 筛选出的 3 行 × 每条 1 人 ≈ 每人 1.5 条")
    _commit(qtbot, dialog)
    assert calls.assignment == [
        ("rater", ("r1", "r2"), 1, False, {"rows": ("S1", "S3", "S5")})
    ]


def test_reassigning_filtered_rows_counts_the_kept_assignments(qtbot, monkeypatch) -> None:
    calls = _Calls()
    source = _source().assign(rater=["r1", "r2", None, "r1", None])
    dialog = DerivedColumnDialog(
        source,
        calls.persist,
        allow_overwrite=True,
        assignment_handler=calls.assignment_handler,
        filtered_rows=FilteredRows(active=True, easyqcids=("S3", "S5"), view_rows=2),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    questions = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda _parent, _title, text, *args: questions.append(text) or QMessageBox.StandardButton.Yes,
    )
    dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
    dialog.overwrite_check.setChecked(True)
    dialog.scope_check.setChecked(True)
    dialog.assign_raters_edit.setText("r1, r2, r3")
    dialog.assign_seed_edit.setText("4")
    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    text = dialog.assign_stats_label.text()
    # r3 has nothing yet, so it is served first; r1 already has two rows.
    assert text.startswith("预览统计（筛选出的 2 行）: r1: 0, ")
    assert "｜ 连同其余行原来的分配，每人合计 r1: 2, r2: 2, r3: 1" in text or (
        "｜ 连同其余行原来的分配，每人合计 r1: 2, r2: 1, r3: 2" in text
    )
    _commit(qtbot, dialog)
    assert questions == [
        "将重新分配筛选出的 2 行，覆盖列“rater”在这些行的现有值；"
        "其余 3 行保留原来的分配，均衡时计入它们已分到的数量。该操作不可撤销。继续?"
    ]
    assert calls.assignment == [("rater", ("r1", "r2", "r3"), 1, True, {"rows": ("S3", "S5")})]


def test_toggling_the_option_drops_the_old_preview(qtbot) -> None:
    dialog = _dialog(qtbot)
    dialog.name_edit.setText("age2")
    dialog.editor.set_formula("[age] * 2")
    assert dialog.preview()
    _wait_preview(qtbot, dialog)
    assert rows(dialog.preview_table) == 5
    dialog.scope_check.setChecked(True)
    assert rows(dialog.preview_table) == 0
    assert not dialog.view_rows_button.isEnabled()


def test_changed_table_rows_show_a_warning(qtbot) -> None:
    dialog = _dialog(qtbot)
    assert not dialog.scope_warning_label.isVisible()
    dialog.set_filter_changed(True)
    assert dialog.scope_warning_label.isVisible()
    assert dialog.scope_warning_label.text() == (
        "表格现在筛选出的行和打开本窗口时不同；这里仍按打开时的行计算。"
        "要按现在的筛选计算，请重新打开本窗口。"
    )
    dialog.set_filter_changed(False)
    assert not dialog.scope_warning_label.isVisible()


def test_python_runs_on_the_rows_and_previews_them(qtbot) -> None:
    frame = _source()
    applied = []
    config = PythonTabConfig(
        target="master",
        source=lambda: (frame, PythonTableRules.master(), "rev"),
        apply=lambda result, code, token: applied.append(result) or "done",
    )
    dialog = _dialog(qtbot, python=config)
    dialog.mode_tabs.setCurrentWidget(dialog.python_page)
    dialog.scope_check.setChecked(True)
    assert dialog.scope_hint_label.text() == (
        "df 只含这 3 行，均值、排名等整列运算也只在这些行内算；"
        "其余 2 行：新增的列留空，修改的列保留原值。"
    )
    page = dialog.python_page
    page.code_edit.setPlainText("df['n'] = len(df)")
    assert page.run()
    qtbot.waitUntil(lambda: not page.busy, timeout=5000)
    assert page.result.scoped_rows == 3
    assert rows(dialog.preview_table) == 3
    assert page.result.frame["n"].tolist() == [3, pd.NA, 3, pd.NA, 3]

    # Changing the rows forgets the run: it was computed on other rows.
    dialog.scope_check.setChecked(False)
    assert page.result is None and not dialog.generate_button.isEnabled()


def test_the_option_is_disabled_while_python_runs(qtbot) -> None:
    # A run belongs to the rows it started on, and the page forgets a result
    # only once it is idle (M-17): for the whole run the option can't change.
    gate = threading.Event()
    frame = _source()

    def source():
        gate.wait(20)  # the run stays busy until the test opens the gate
        return frame, PythonTableRules.master(), "rev"

    config = PythonTabConfig(
        target="master",
        source=source,
        apply=lambda result, code, token: "done",
    )
    dialog = _dialog(qtbot, python=config)
    dialog.mode_tabs.setCurrentWidget(dialog.python_page)
    dialog.scope_check.setChecked(True)
    page = dialog.python_page
    page.code_edit.setPlainText("df['n'] = len(df)")
    # The option is as wide as the dialog, but only its box and text take
    # a click: click the box.
    box = QPoint(6, dialog.scope_check.height() // 2)
    try:
        assert page.run()
        assert page.busy  # held at the gate
        assert not dialog.scope_check.isEnabled()
        qtbot.mouseClick(dialog.scope_check, Qt.LeftButton, pos=box)
        assert dialog.scope_check.isChecked()
        assert not dialog.scope_check.isEnabled()
        gate.set()
        qtbot.waitUntil(lambda: not page.busy, timeout=5000)
        assert dialog.scope_check.isEnabled()
        assert dialog.scope_check.isChecked()
    finally:
        gate.set()
        qtbot.waitUntil(lambda: not page.busy, timeout=5000)
        page.clear_result()
    # Enabled again, so the same click now unticks it.
    qtbot.mouseClick(dialog.scope_check, Qt.LeftButton, pos=box)
    qtbot.waitUntil(lambda: not dialog.scope_check.isChecked(), timeout=2000)


def test_scope_texts_in_english(qtbot, tmp_path) -> None:
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    controller = LanguageController(settings=settings)
    dialog = _dialog(qtbot)
    controller.register_root(dialog)
    controller.set_language("en")
    try:
        assert dialog.scope_check.text() == "Compute only the 3 filtered rows"
        assert dialog.scope_hint_label.text() == (
            "Not ticked: all 5 rows are computed; the filter does not change the result."
        )
        dialog.scope_check.setChecked(True)
        # In the app, texts set later are localized when they are painted.
        controller.localize_widget_tree(dialog)
        assert dialog.scope_hint_label.text() == (
            "Only these 3 rows are computed; the other 2 rows are not, "
            "and the new column stays blank there."
        )
        assert dialog.preview_title_label.text() == "Preview (3 filtered rows)"
        dialog.mode_tabs.setCurrentWidget(dialog.assignment_page)
        controller.localize_widget_tree(dialog)
        assert dialog.scope_hint_label.text() == (
            "Raters are assigned to these 3 rows only; the other 2 rows stay blank."
        )
        dialog.set_filter_changed(True)
        assert dialog.scope_warning_label.text().startswith(
            "The rows the table's filter shows now differ"
        )
    finally:
        controller.set_language("zh_CN")


# ---- the table workspace -------------------------------------------------


def _config(tmp_path) -> ConfigurationService:
    config = ConfigurationService(
        ProjectService(tmp_path / "projects.json"), TableService(), journal=JournalService()
    )
    config.create_project("SAMPLE", tmp_path / "project")
    config.replace_subjects(_source(), notify=False)
    return config


def test_workspace_hands_the_filtered_rows_and_warns_when_they_change(qtbot, tmp_path) -> None:
    config = _config(tmp_path)
    workspace = QtTableWorkspace(
        config.subjects(),
        derive_column_callback=lambda request, overwrite=False, rows=None: (
            config.derive_subject_column_from_results(
                request, config.subjects()[["easyqcid"]], overwrite=overwrite,
                notify=False, rows=rows,
            )
        ),
    )
    qtbot.addWidget(workspace)
    assert workspace.derive_filtered_rows() == FilteredRows(active=False)

    workspace.set_filter_draft((FilterCondition("site", "==", "A", condition_id="c1"),))
    assert workspace.apply_filter_draft()
    filtered = workspace.derive_filtered_rows()
    assert filtered.active and set(filtered.easyqcids) == {"S1", "S3", "S5"}
    assert filtered.view_rows == 3

    dialog = workspace.open_derived_column_dialog()
    assert dialog is not None
    assert dialog.scope_check.text() == "只计算筛选出的 3 行"
    assert not dialog.scope_warning_label.isVisible()

    workspace.set_filter_draft((FilterCondition("site", "==", "B", condition_id="c1"),))
    assert workspace.apply_filter_draft()
    assert dialog.scope_warning_label.isVisible()
    assert dialog.scope_check.text() == "只计算筛选出的 3 行"  # still the rows it opened with

    workspace.set_filter_draft((FilterCondition("site", "==", "A", condition_id="c1"),))
    assert workspace.apply_filter_draft()
    assert not dialog.scope_warning_label.isVisible()

    dialog.name_edit.setText("older")
    dialog.editor.set_formula('IF([age] > 20, "yes", "no")')
    dialog.scope_check.setChecked(True)
    qtbot.mouseClick(dialog.generate_button, Qt.LeftButton)
    qtbot.waitUntil(lambda: not dialog.isVisible(), timeout=5000)
    values = config.subjects()["older"].tolist()
    assert values[0::2] == ["no", "yes", "yes"]
    assert all(pd.isna(value) for value in values[1::2])
    # The condition reaches the work journal, not only the number of rows.
    assert config.journal.load(config.current_project)[-1].text.splitlines()[1:] == [
        "Computed only the 3 filtered rows (of 5); the other rows were left blank",
        'Filter: [site] = "A"',
    ]
    assert workspace.derived_column_dialog is None
