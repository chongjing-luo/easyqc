"""Columns that people add to the QC results table: kept as recipes, not values."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pandas as pd
import pytest

from core.app_services import build_app_services
from core.configuration_service import ConfigurationError
from core.python_table_session import PythonTableRules, run_python_script
from core.qc_workflow_service import QcWorkflowService
from core.result_columns import RESULT_VALUES, add_result_columns
from core.row_scope import SelectedRows
from models.derived_formula import DerivedColumnFormula
from core.result_column import FORMULA, PYTHON, ResultColumn, parse_result_columns
from models.table_view_state import FilterCondition, FilterExpression, FilterGroup

SCORE = "AnatQC.rater1.score1"
PASS = f'IF(VALUE([{SCORE}]) >= 2, "include", "exclude")'
TWICE = f"df['twice'] = df['{SCORE}'].astype(float) * 2"

MODULE = {
    "name": "AnatQC", "label": "Anatomy", "rater": "rater1", "easyqcid": None,
    "watch_mode": False, "tags": {"1": {"label": "Motion", "value": False}},
    "scores": {"1": {"label": "Quality", "num": "0,1,2,3", "num_": "0,1,2,3", "value": None}},
    "code": "freeview {site}", "interper": "shell", "control": True, "select_filter": None,
    "showing": True, "code_exe": None, "time": None, "notes": None, "button": {},
}


class Project:
    """One project on disk with three entries, driven through the real services."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.services = build_app_services(folder / "projects.json")
        self.configuration = self.services.configuration_service
        self.columns = self.services.result_column_service
        self.configuration.create_project("SAMPLE", folder)
        self.subjects = pd.DataFrame(
            {"easyqcid": ["001", "002", "003"], "site": ["A", "B", "A"], "age": [10, 11, 12]}
        )
        self.configuration.replace_subjects(self.subjects)
        self.configuration.save_module(MODULE, original_name="example")

    def rate(self, easyqcid: str, score: str) -> None:
        rating_dir = self.configuration.current_project.rating_dir / "AnatQC" / "rater1"
        workflow = QcWorkflowService(
            MODULE, self.subjects[self.subjects["easyqcid"] == easyqcid], rating_dir=rating_dir,
            code_executor=self.services.code_executor,
        )
        workflow.set_score("1", score)
        workflow.save()

    def snapshot(self):
        return self.services.project_context_service.snapshot()

    def results(self) -> pd.DataFrame:
        return self.snapshot().results_table_view_service.source_frame().set_index("easyqcid")

    def add_python(self, code: str, *, rows=None, replacing=None) -> tuple[str, ...]:
        table = self.columns.frame(replacing)
        result = run_python_script(
            table, code, rules=PythonTableRules.results(),
            constants=self.configuration.constant_values(), rows=rows,
        )
        assert result.applicable, (result.outcome.error, result.rule_error)
        return self.columns.save_python(result, table, replacing=replacing)

    def values_file(self) -> Path:
        return self.configuration.current_project.table_dir / f"{RESULT_VALUES}.csv"


@pytest.fixture
def project(tmp_path) -> Project:
    made = Project(tmp_path)
    made.rate("001", "3")
    made.rate("002", "1")
    return made


def _only(column: str, operator: str, value) -> FilterExpression:
    condition = FilterCondition(column, operator, value, "c1")
    return FilterExpression("all", (FilterGroup("g1", "all", (condition,)),))


def test_a_formula_column_follows_the_ratings_and_never_enters_the_list(project):
    project.columns.save_formula(DerivedColumnFormula("passQC", PASS))

    assert project.results()["passQC"].tolist() == ["include", "exclude", "exclude"]
    project.rate("002", "2")
    project.rate("003", "3")
    assert project.results()["passQC"].tolist() == ["include", "include", "include"]

    snapshot = project.snapshot()
    assert list(project.configuration.subjects().columns) == ["easyqcid", "site", "age"]
    assert "passQC" not in snapshot.table_view_service.source_frame().columns
    assert "passQC" not in snapshot.module_table.columns
    long = snapshot.long_results_table_view_service.source_frame()
    assert long.set_index("easyqcid")["passQC"].tolist() == ["include"] * 3


def test_the_columns_are_there_after_a_restart(project):
    project.columns.save_formula(DerivedColumnFormula("passQC", PASS))
    project.add_python(TWICE)

    again = build_app_services(project.folder / "projects.json")
    snapshot = again.project_context_service.open_initial()

    table = snapshot.results_table_view_service.source_frame()
    assert table["passQC"].tolist() == ["include", "exclude", "exclude"]
    assert table["twice"].tolist()[:2] == [6.0, 2.0]
    # The values are the ones of this very table: nothing to run again.
    assert [state.stale for state in snapshot.result_columns] == [False, False]
    assert [state.problem for state in snapshot.result_columns] == ["", ""]


def test_python_keeps_its_values_until_it_is_run_again(project):
    project.add_python(TWICE)
    assert not project.snapshot().result_columns[0].stale

    project.rate("002", "3")
    late = project.snapshot()
    assert late.result_columns[0].stale
    assert late.results_table_view_service.source_frame()["twice"].tolist()[:2] == [6.0, 2.0]

    assert project.columns.run_again(late.result_columns[0].column)
    now = project.snapshot()
    assert not now.result_columns[0].stale
    assert now.results_table_view_service.source_frame()["twice"].tolist()[:2] == [6.0, 6.0]
    # Only the values in use are kept.
    assert len(pd.read_csv(project.values_file()).columns) == 2


def test_opening_a_project_runs_no_python(project, tmp_path):
    witness = tmp_path / "ran"
    project.add_python(f"open({str(witness)!r}, 'a').write('x')\ndf['one'] = 1")
    assert witness.read_text() == "x"

    project.rate("003", "1")
    again = build_app_services(project.folder / "projects.json")
    assert again.project_context_service.open_initial().result_columns[0].stale
    assert witness.read_text() == "x"


def test_a_constant_the_code_reads_counts_as_a_change(project):
    project.configuration.add_constant("cutoff", 2)
    project.add_python("df['cut'] = const['cutoff']")
    project.columns.save_formula(DerivedColumnFormula("older", "[age] + 1"))
    project.configuration.add_constant("other", 5)
    state = project.snapshot().result_columns[0]
    # Which constants the code reads is not worked out: any change counts.
    assert state.stale

    project.columns.delete(state.column)
    project.add_python("df['plain'] = 1")
    project.configuration.add_constant("third", 6)
    assert not project.snapshot().result_columns[1].stale


def test_a_filter_is_kept_as_a_condition_not_as_a_list_of_rows(project):
    chosen = _only(SCORE, "in", ("2", "3"))
    project.columns.save_formula(
        DerivedColumnFormula("good", '"yes"'), rows=SelectedRows(("001",), chosen)
    )
    assert project.results()["good"].fillna("").tolist() == ["yes", "", ""]
    project.rate("003", "2")
    assert project.results()["good"].fillna("").tolist() == ["yes", "", "yes"]


def test_a_filter_of_the_long_table_is_refused(project):
    rows = SelectedRows(("001",), _only("module_name", "==", "AnatQC"))
    with pytest.raises(ConfigurationError, match="宽表"):
        project.columns.save_formula(DerivedColumnFormula("x", "1"), rows=rows)
    assert project.configuration.result_columns() == ()


@pytest.mark.parametrize(
    "name, reason",
    [("site", "已存在"), ("passQC", "管理新增列"), ("score1", "长表"), ("rater", "长表")],
)
def test_a_name_that_is_taken_is_refused(project, name, reason):
    project.columns.save_formula(DerivedColumnFormula("passQC", PASS))
    with pytest.raises(ConfigurationError, match=reason):
        project.columns.save_formula(DerivedColumnFormula(name, "1"))
    assert len(project.configuration.result_columns()) == 1


def test_a_formula_that_fails_on_a_row_is_not_kept(project):
    with pytest.raises(ConfigurationError, match="算不出来"):
        project.columns.save_formula(DerivedColumnFormula("n", "VALUE([site])"))
    assert project.configuration.result_columns() == ()


def test_later_trouble_leaves_cells_blank_says_so_and_the_project_opens(project):
    project.columns.save_formula(DerivedColumnFormula("next", "VALUE([age]) + 1"))
    project.columns.save_formula(DerivedColumnFormula("place", "LOWER([site])"))
    changed = project.subjects.assign(age=["10", "eleven", "12"]).rename(columns={"site": "centre"})
    project.configuration.replace_subjects(changed)

    snapshot = project.snapshot()
    table = snapshot.results_table_view_service.source_frame()
    first, second = snapshot.result_columns
    assert table["next"].isna().tolist() == [False, True, False]
    assert "1 行" in first.problem
    assert "place" not in table.columns and second.shown == () and "site" in second.problem


def test_a_list_column_of_the_same_name_wins(project):
    project.columns.save_formula(DerivedColumnFormula("group", "LOWER([site])"))
    project.configuration.replace_subjects(project.subjects.assign(group=["x", "y", "z"]))
    snapshot = project.snapshot()
    assert snapshot.results_table_view_service.source_frame()["group"].tolist() == ["x", "y", "z"]
    assert "重名" in snapshot.result_columns[0].problem


def test_a_column_may_use_the_ones_before_it_and_then_protects_them(project):
    project.columns.save_formula(DerivedColumnFormula("passQC", PASS))
    project.columns.save_formula(DerivedColumnFormula("flag", '[passQC] = "include"'))
    assert project.results()["flag"].tolist() == [True, False, False]

    first, second = project.configuration.result_columns()
    with pytest.raises(ConfigurationError, match="flag"):
        project.columns.delete(first)
    with pytest.raises(ConfigurationError, match="flag"):
        project.columns.save_formula(DerivedColumnFormula("ok", PASS), replacing=first)
    # Its place is kept, so it does not see what comes after it.
    with pytest.raises(ConfigurationError, match="flag"):
        project.columns.save_formula(DerivedColumnFormula("passQC", "[flag]"), replacing=first)

    project.columns.save_formula(
        DerivedColumnFormula("passQC", PASS.replace("2", "1")), replacing=first
    )
    assert project.results()["flag"].tolist() == [True, True, False]
    project.columns.delete(second)
    project.columns.delete(project.configuration.result_columns()[0])
    assert "passQC" not in project.results().columns


def test_changing_python_replaces_its_columns_and_values(project):
    project.add_python(TWICE + "\ndf['extra'] = 1")
    old = project.configuration.result_columns()[0]
    project.add_python("df['thrice'] = 3.0", replacing=old)

    assert [column.names for column in project.configuration.result_columns()] == [("thrice",)]
    assert project.results()["thrice"].tolist() == [3.0] * 3
    assert len(pd.read_csv(project.values_file()).columns) == 2
    project.columns.delete(project.configuration.result_columns()[0])
    assert not project.values_file().exists()


def test_new_values_are_never_shown_as_the_work_of_the_old_code(project, monkeypatch):
    project.add_python(TWICE)
    old = project.configuration.result_columns()[0]

    def fail(*_args, **_kwargs):
        raise ConfigurationError("disk full")

    monkeypatch.setattr(project.configuration, "save_result_column", fail)
    with pytest.raises(ConfigurationError, match="disk full"):
        project.add_python("df['twice'] = -1.0", replacing=old)
    state = project.snapshot().result_columns[0]
    assert state.column == old and not state.stale
    assert project.results()["twice"].tolist()[:2] == [6.0, 2.0]


def test_values_that_are_gone_or_damaged_are_asked_for_again(project):
    project.add_python(TWICE)
    path = project.values_file()
    path.write_text("")
    damaged = project.snapshot()
    path.unlink()
    path.with_name(path.name + ".types.json").unlink()
    for snapshot in (damaged, project.snapshot()):
        assert snapshot.result_columns[0].stale
        assert snapshot.results_table_view_service.source_frame()["twice"].isna().all()
    project.columns.run_again(project.configuration.result_columns()[0])
    assert project.results()["twice"].tolist()[:2] == [6.0, 2.0]


def test_a_run_that_fails_or_is_stopped_keeps_the_old_values(project):
    project.add_python(TWICE)
    project.configuration.replace_subjects(project.subjects.assign(twice2=1))
    column = project.configuration.result_columns()[0]
    stop = threading.Event()
    stop.set()
    assert project.columns.run_again(column, stop) is False
    broken = ResultColumn(("twice",), PYTHON, "df['twice'] = df['gone']", None, column.run)
    project.configuration.save_result_column(broken, replacing=column)
    with pytest.raises(ConfigurationError, match="gone"):
        project.columns.run_again(broken)
    assert project.results()["twice"].tolist()[:2] == [6.0, 2.0]


def test_writing_to_the_list_fixes_the_values(project):
    project.columns.save_formula(DerivedColumnFormula("passQC", PASS))
    project.columns.save_formula(DerivedColumnFormula("flag", '[passQC] = "include"'))
    project.add_python(TWICE)
    first, _flag, python = project.configuration.result_columns()

    project.columns.write_to_list(python)
    project.columns.write_to_list(first)
    project.rate("002", "3")

    subjects = project.configuration.subjects()
    assert subjects["passQC"].tolist() == ["include", "exclude", "exclude"]
    assert subjects["twice"].tolist()[:2] == [6.0, 2.0]
    snapshot = project.snapshot()
    # What used the column goes on with the one in the list.
    assert [state.column.names for state in snapshot.result_columns] == [("flag",)]
    assert project.results()["flag"].tolist() == [True, False, False]


def test_python_values_out_of_date_are_not_written_to_the_list(project):
    project.add_python(TWICE)
    project.rate("002", "3")
    with pytest.raises(ConfigurationError, match="重新运行"):
        project.columns.write_to_list(project.configuration.result_columns()[0])
    assert "twice" not in project.configuration.subjects().columns


def test_a_result_column_nobody_has_rated_yet_is_blank(project):
    later = SCORE.replace("AnatQC", "FuncQC")
    table = project.columns.frame()
    state = add_result_columns(
        table, (ResultColumn(("x",), FORMULA, f"ISBLANK([{later}])"),)
    )
    assert state.table["x"].tolist() == [True] * 3 and state.states[0].problem == ""


def test_the_list_page_hides_the_ratings_by_default_and_the_results_do_not(project):
    snapshot = project.snapshot()
    assert set(snapshot.table_view_service.default_state().columns.hidden) == {
        name for name in snapshot.table_view_service.source_frame().columns
        if name.startswith("AnatQC.")
    }
    assert snapshot.results_table_view_service.default_state().columns.hidden == ()


def test_the_journal_says_how_a_column_is_made(project):
    project.columns.save_formula(DerivedColumnFormula("passQC", PASS))
    project.add_python(TWICE)
    project.rate("003", "3")
    project.columns.run_again(project.configuration.result_columns()[1])
    project.columns.delete(project.configuration.result_columns()[0])

    path = project.configuration.current_project.path / "journal.json"
    entries = [
        entry for entry in json.loads(path.read_text(encoding="utf-8"))["entries"]
        if entry["tag"].startswith("result_column.")
    ]
    assert [(entry["tag"].split(".")[1], entry["title"]) for entry in entries] == [
        ("add", "passQC"), ("add", "twice"), ("change", "twice"), ("delete", "passQC"),
    ]
    assert PASS in entries[0]["text"] and TWICE in entries[1]["text"]
    assert "Run again" in entries[2]["text"]
    assert all(entry["text"].isascii() for entry in entries)


def test_a_recipe_survives_the_settings_file_and_a_malformed_one_is_refused():
    column = ResultColumn(("a", "b"), PYTHON, "df['a'] = 1", _only("site", "==", "A"), "ff")
    assert parse_result_columns(json.loads(json.dumps([column.to_dict()]))) == (column,)
    for payload in ({}, [{"names": "a"}], [column.to_dict()] * 2, [{**column.to_dict(), "kind": "sql"}]):
        with pytest.raises(ValueError):
            parse_result_columns(payload)
