"""Synthetic project integration for RI-13; never opens real viewers."""
from copy import deepcopy
from dataclasses import replace

import pandas as pd
import pytest

from core.app_services import build_app_services
from core.project_context_service import ProjectContextError
from tests.test_core.test_project_context_service import _module_payload, _filter_expression
from models.table_view_state import filter_expression_to_json_object


def _project(tmp_path):
    services = build_app_services(tmp_path / "projects.json")
    config = services.configuration_service
    config.create_project("Synthetic", tmp_path)
    config.replace_subjects(pd.DataFrame({
        "easyqcid": ["S01_anat", "S01_rest01", "S01_rest02"],
        "subses": ["01", "01", "01"], "kind": ["anat", "func", "func"],
        "image": ["/synthetic/anat", "/synthetic/rest01", "/synthetic/rest02"],
    }))
    config.save_module(_module_payload(name="RestQC"), original_name="example")
    context = services.project_context_service.open_initial()
    for identity, score in (("S01_anat", "Fair"), ("S01_rest01", "Good"), ("S01_rest02", "Poor")):
        workflow = services.project_context_service.create_qc_workflow(
            context, module_name="RestQC", initial_easyqcid=identity,
        )
        workflow.set_score("1", score)
        workflow.save()
    return services


def _rule():
    # Saved in the earlier format on purpose: it is converted on reading.
    # One run as the source: a target takes only one source (many-to-one
    # needs one rule per run).
    return dict(rule_id="rest_to_anat", name="Rest scores", source_module="RestQC",
                source_rater="rater1", source_key="subses", target_key="subses",
                fields=[["score1", "linked.rest"]],
                source_filter=filter_expression_to_json_object(_filter_expression("easyqcid", "==", "S01_rest01")),
                target_filter=filter_expression_to_json_object(_filter_expression("kind", "==", "anat")))


def _frame(service):
    result = service.apply_state(service.default_state(page_size=100))
    return service.get_window(result, 0, 100).dataframe


def test_association_settings_reload_and_projection_preserve_original_rating_files(tmp_path):
    services = _project(tmp_path)
    project = services.configuration_service.current_project
    before = {str(p): p.read_bytes() for p in (project.path / "RatingFiles").rglob("*.json")}
    services.configuration_service.save_result_associations([_rule()], notify=False)
    snapshot = services.project_context_service.snapshot()
    wide = _frame(snapshot.table_view_service)
    long = _frame(snapshot.long_results_table_view_service)
    assert len(wide) == 3 and len(long) == 3
    # The source's own value, without its easyqcid.
    assert wide.loc[0, "linked.rest"] == "Good"
    assert long.loc[long.easyqcid.eq("S01_anat"), "linked.rest"].iloc[0] == wide.loc[0, "linked.rest"]
    assert "linked.rest" not in snapshot.subjects
    assert snapshot.association_rules[0].rule_id == "rest_to_anat"
    context = services.project_context_service.qc_row_context(snapshot, "S01_anat")
    assert {entry.easyqcid for entry in context.linked_records} == {"S01_rest01"}
    assert {entry.easyqcid for entry in context.records} == {"S01_anat"}
    assert {entry.easyqcid for entry in context.linked_modules} == {"S01_rest01"}
    record = context.linked_records[0]
    workflow = services.project_context_service.create_qc_record_workflow(
        snapshot, easyqcid=record.easyqcid, module_name=record.module_name, rater=record.rater,
    )
    # Saved records open with a user-reversible read-only presentation, not
    # the immutable Core watch-mode guard (the existing workflow contract).
    assert workflow.initial_read_only
    assert workflow.current_easyqcid == record.easyqcid
    after = {str(p): p.read_bytes() for p in (project.path / "RatingFiles").rglob("*.json")}
    assert after == before
    reloaded = build_app_services(tmp_path / "projects.json").project_context_service.open_initial()
    assert _frame(reloaded.table_view_service).equals(wide)


@pytest.mark.parametrize("bad_change", [
    {"target_key": "missing"}, {"fields": [["score1", "subses"]]},
    {"fields": [["score1", "RestQC.rater1.score1"]]}, {"fields": [["time", "linked"]]},
    {"source_key": "missing_list_column"},
])
def test_invalid_association_never_changes_persisted_settings(tmp_path, bad_change):
    services = _project(tmp_path)
    config = services.configuration_service
    before = config.current_project.settings_path.read_bytes()
    rule = {**_rule(), **bad_change}
    with pytest.raises(ValueError):
        config.save_result_associations([rule], notify=False)
    assert config.current_project.settings_path.read_bytes() == before


def test_stale_association_settings_do_not_overwrite_newer_changes(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    token = config.capture_settings_state()
    config.add_constant("root", "/changed")
    with pytest.raises(Exception, match="请再保存一次"):
        config.save_result_associations([_rule()], expected_state=token, notify=False)
    assert "result_associations" not in services.project_service.settings


def test_existing_association_prevents_deleting_its_key_before_list_write(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    config.save_result_associations([_rule()], notify=False)
    before = config.subjects()
    with pytest.raises(ValueError, match="关联|association"):
        config.delete_subject_columns(("subses",), notify=False)
    pd.testing.assert_frame_equal(config.subjects(), before)


def test_rule_without_groups_is_many_to_one_and_never_links_a_row_to_itself(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    rule = _rule()
    rule["source_filter"] = rule["target_filter"] = None
    # Three rows share the key: leaving each row itself out, every row
    # still has two sources, which is many-to-one.
    with pytest.raises(Exception, match="多个来源"):
        config.save_result_associations([rule], notify=False)
    assert services.project_service.settings.get("result_associations", []) == []
    # With two rows each is the other's only source, never its own.
    subjects = config.subjects()
    subjects.loc[2, "subses"] = "02"
    config.replace_subjects(subjects, notify=False)
    config.save_result_associations([rule], notify=False)
    snapshot = services.project_context_service.snapshot()
    wide = _frame(snapshot.table_view_service)
    assert wide["linked.rest"].tolist()[:2] == ["Good", "Fair"]
    assert pd.isna(wide["linked.rest"].tolist()[2])
    context = services.project_context_service.qc_row_context(snapshot, "S01_anat")
    keys = [record.key for record in context.records + context.linked_records]
    assert len(keys) == len(set(keys))
    assert {entry.easyqcid for entry in context.linked_records} == {"S01_rest01"}


def test_projection_updates_from_original_rating_and_rules_can_be_removed(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    rule = _rule()
    reverse = deepcopy(rule)
    reverse.update(rule_id="anat_to_rest", name="Anat scores")
    reverse["source_filter"], reverse["target_filter"] = rule["target_filter"], rule["source_filter"]
    reverse["fields"] = [["score1", "linked.anat"]]
    config.save_result_associations([rule, reverse], notify=False)
    context = services.project_context_service
    before = context.snapshot()
    workflow = context.create_qc_workflow(before, module_name="RestQC", initial_easyqcid="S01_rest01")
    workflow.set_score("1", "Poor")
    workflow.save()
    after = _frame(context.snapshot().table_view_service)
    assert after.loc[0, "linked.rest"] == "Poor"
    assert after.loc[1, "linked.anat"] == "Fair"
    assert "linked.anat" not in config.subjects()
    config.save_result_associations([], notify=False)
    config.delete_subject_columns(("subses",), notify=False)
    final = _frame(context.snapshot().table_view_service)
    assert "linked.rest" not in final and "linked.anat" not in final


@pytest.mark.parametrize("output", ["master.score1", "master.master.notes"])
def test_outputs_cannot_occupy_long_table_reserved_namespace(tmp_path, output):
    services = _project(tmp_path)
    config = services.configuration_service
    subjects = config.subjects()
    subjects["score1"] = "ordinary metadata"
    config.replace_subjects(subjects, notify=False)
    rule = _rule()
    rule["fields"] = [["score1", output]]
    before = config.current_project.settings_path.read_bytes()
    with pytest.raises(ValueError, match="保留的名字"):
        config.save_result_associations([rule], notify=False)
    assert config.current_project.settings_path.read_bytes() == before


class _Commands:
    def __init__(self):
        self.commands = []
        self.closed = False

    def render_command_plan(self, template, variables, **options):
        command = template.replace("{image}", variables["image"])
        return command, {0: command}

    def start_commands(self, commands, **kwargs):
        self.commands.append((commands, kwargs))
        return []

    def close_current_processes(self):
        self.closed = True


def test_direct_command_uses_source_variables_without_shared_qc_executor_or_rating_write(tmp_path):
    services = _project(tmp_path)
    context_service = services.project_context_service
    snapshot = context_service.snapshot()
    executor = _Commands()
    context_service._command_executor = executor
    project = services.configuration_service.current_project
    before = {str(p): p.read_bytes() for p in (project.path / "RatingFiles").rglob("*.json")}
    context_service.launch_row_command(snapshot, "S01_rest02", "RestQC", rater_override="rater1")
    assert executor.commands[0][0] == {0: "freeview /synthetic/rest02"}
    assert executor.commands[0][1]["output_contexts"][0].easyqcid == "S01_rest02"
    assert executor.commands[0][1]["shell"] is True
    assert not executor.closed
    assert services.code_executor.current_processes == []
    assert {str(p): p.read_bytes() for p in (project.path / "RatingFiles").rglob("*.json")} == before


def test_direct_command_rejects_stale_project_and_module_filter(tmp_path):
    services = _project(tmp_path)
    svc = services.project_context_service
    executor = _Commands()
    svc._command_executor = executor
    services.configuration_service.save_module_filter("RestQC", _filter_expression("kind", "==", "func"))
    snapshot = svc.snapshot()
    with pytest.raises((ValueError, ProjectContextError)):
        svc.launch_row_command(snapshot, "S01_anat", "RestQC")
    services.configuration_service.create_project("Other", tmp_path)
    svc.snapshot()
    with pytest.raises(ProjectContextError):
        svc.launch_row_command(snapshot, "S01_rest02", "RestQC")
    assert not executor.commands


def test_new_format_rule_joins_by_two_columns_and_shows_the_one_source(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    subjects = config.subjects()
    subjects["session"] = [1, "1", 2]
    config.replace_subjects(subjects, notify=False)
    rule = {
        "rule_id": "anat_to_rest", "name": "Anat", "trim": True, "ignore_case": True,
        "keys": [["subses", "subses"], ["session", "session"]],
        "fields": [["RestQC.rater1.score1", "anat_score"], ["easyqcid", "anat_id"]],
        "source_filter": _rule()["target_filter"], "target_filter": _rule()["source_filter"],
    }
    config.save_result_associations([rule], notify=False)
    saved = services.project_service.settings["result_associations"]
    assert saved[0]["keys"] == [["subses", "subses"], ["session", "session"]]
    wide = _frame(services.project_context_service.snapshot().table_view_service)
    assert [None if pd.isna(v) else v for v in wide["anat_score"]] == [None, "Fair", None]
    assert [None if pd.isna(v) else v for v in wide["anat_id"]] == [None, "S01_anat", None]
    # A list column the rule reads cannot be deleted while the rule exists.
    with pytest.raises(Exception, match="session"):
        config.delete_subject_columns(("session",), notify=False)



def test_association_output_named_like_a_constant_is_refused_before_saving(tmp_path):
    """模块代码把关联列和常量当成同一组名字读；两边重名时，保存关联规则就要拦住，
    项目文件不变。"""
    from core.configuration_service import ConfigurationError

    services = _project(tmp_path)
    config = services.configuration_service
    config.add_constant("linked_rest", "x")
    before = config.current_project.settings_path.read_bytes()
    rule = {**_rule(), "fields": [["score1", "linked_rest"]]}
    with pytest.raises(ConfigurationError, match="关联列与常量重名"):
        config.save_result_associations([rule], notify=False)
    assert config.current_project.settings_path.read_bytes() == before


# ---- many-to-one with a discriminator column --------------------------------


def _runs_rule(**changes):
    """Both functional runs as sources of the anatomical row, told apart by ``run``."""

    return dict(
        rule_id="rest_runs", name="Rest runs", keys=[["subses", "subses"]],
        fields=[["RestQC.rater1.score1", "rest"]], discriminator="run", output_suffix="_{value}",
        source_filter=filter_expression_to_json_object(_filter_expression("kind", "==", "func")),
        target_filter=filter_expression_to_json_object(_filter_expression("kind", "==", "anat")),
        **changes,
    )


def _with_run_column(config, runs):
    subjects = config.subjects()
    subjects["run"] = runs
    config.replace_subjects(subjects, notify=False)


def test_many_to_one_needs_one_rule_when_run_tells_the_sources_apart(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    _with_run_column(config, [None, 1, 2])
    config.save_result_associations([_runs_rule()], notify=False)
    snapshot = services.project_context_service.snapshot()
    wide = _frame(snapshot.table_view_service)
    row = wide.loc[wide.easyqcid.eq("S01_anat")]
    assert row["rest_1"].tolist() == ["Good"] and row["rest_2"].tolist() == ["Poor"]
    # Like any association column, the new ones are part of what modules may
    # use, and the row menu offers every source row matched.
    assert snapshot.association_columns == ("rest_1", "rest_2")
    context = services.project_context_service.qc_row_context(snapshot, "S01_anat")
    assert {record.easyqcid for record in context.linked_records} == {"S01_rest01", "S01_rest02"}
    assert {entry.easyqcid for entry in context.linked_modules} == {"S01_rest01", "S01_rest02"}
    saved = services.project_service.settings["result_associations"][0]
    assert (saved["discriminator"], saved["output_suffix"]) == (["run"], "_{value}")
    reloaded = build_app_services(tmp_path / "projects.json").project_context_service.open_initial()
    assert _frame(reloaded.table_view_service).equals(wide)


def test_a_repeated_discriminator_value_is_refused_and_leaves_settings_untouched(tmp_path):
    from core.configuration_service import ConfigurationError

    services = _project(tmp_path)
    config = services.configuration_service
    _with_run_column(config, [None, 1, "1"])          # both runs numbered 1
    before = config.current_project.settings_path.read_bytes()
    # The message names the target row, the repeated value and the source rows.
    with pytest.raises(ConfigurationError, match="Rest runs.*S01_anat ← 1: S01_rest01, S01_rest02"):
        config.save_result_associations([_runs_rule()], notify=False)
    assert config.current_project.settings_path.read_bytes() == before
    assert services.project_service.settings.get("result_associations", []) == []


@pytest.mark.parametrize("clash, expected", [
    ("column", "关联列与现有结果列重名.*rest_1"), ("constant", "关联列与常量重名.*rest_1"),
    ("other_rule", "Rest runs.*新列名重复.*rest_1"),
])
def test_a_generated_name_clashing_with_a_column_constant_or_other_rule_is_refused(
    tmp_path, clash, expected,
):
    from core.configuration_service import ConfigurationError

    services = _project(tmp_path)
    config = services.configuration_service
    if clash == "constant":
        config.add_constant("rest_1", "x")
    _with_run_column(config, [None, 1, 2])
    if clash == "column":
        subjects = config.subjects()
        subjects["rest_1"] = "ordinary metadata"
        config.replace_subjects(subjects, notify=False)
    rules = [_runs_rule()]
    if clash == "other_rule":
        rules.append({**_rule(), "fields": [["score1", "rest_1"]]})
    before = config.current_project.settings_path.read_bytes()
    with pytest.raises(ConfigurationError, match=expected):
        config.save_result_associations(rules, notify=False)
    assert config.current_project.settings_path.read_bytes() == before


def test_source_rows_with_a_blank_discriminator_are_left_out(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    _with_run_column(config, [None, 1, None])
    config.save_result_associations([_runs_rule()], notify=False)
    snapshot = services.project_context_service.snapshot()
    assert snapshot.association_columns == ("rest_1",)
    wide = _frame(snapshot.table_view_service)
    assert wide.loc[wide.easyqcid.eq("S01_anat"), "rest_1"].tolist() == ["Good"]


def test_loading_hides_a_generated_name_that_clashes_with_a_column(tmp_path):
    """名单里后来多了一列，恰好和生成的列名同名：项目照常打开，名单的列照常显示，
    这一个关联列不显示，并在提示里说明。以前项目会打不开，而改关联要先打开项目。"""
    services = _project(tmp_path)
    config = services.configuration_service
    _with_run_column(config, [None, 1, 2])
    config.save_result_associations([_runs_rule()], notify=False)
    assert services.project_context_service.snapshot().association_columns == ("rest_1", "rest_2")
    # A list column with a generated name appears afterwards, e.g. from an import.
    subjects = config.subjects()
    subjects["rest_1"] = "ordinary metadata"
    config.replace_subjects(subjects, notify=False)

    snapshot = services.project_context_service.snapshot()

    assert snapshot.has_project
    assert any(
        "Rest runs" in notice and "这次没有生成新列" in notice and "rest_1" in notice
        for notice in snapshot.load_warnings
    )
    wide = _frame(snapshot.table_view_service)
    assert wide.loc[wide.easyqcid.eq("S01_anat"), "rest_1"].tolist() == ["ordinary metadata"]


def test_loading_hides_a_generated_name_that_clashes_with_a_constant(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    _with_run_column(config, [None, 1, 2])
    config.save_result_associations([_runs_rule()], notify=False)
    # A constant with a generated name is saved afterwards, as an edit outside
    # EasyQC would do.
    expected = config.capture_settings_state()
    candidate = deepcopy(expected.settings)
    candidate["constants"] = {**(candidate.get("constants") or {}), "rest_1": "x"}
    services.project_service.commit_settings(
        candidate, expected_state=expected, change_event="settings_saved", notify=False,
    )

    snapshot = services.project_context_service.snapshot()

    # The constant wins; module code would otherwise see two values for one name.
    assert snapshot.association_columns == ("rest_2",)
    assert any("rest_1" in notice and "重名" in notice for notice in snapshot.load_warnings)


def test_loading_reports_a_target_that_now_matches_repeated_values(tmp_path):
    """保存后数据变了（两个来源的 run 都成了 1）：项目照常打开，这些目标行留空，并提示。"""
    services = _project(tmp_path)
    config = services.configuration_service
    _with_run_column(config, [None, 1, 2])
    config.save_result_associations([_runs_rule()], notify=False)
    _with_run_column(config, [None, 1, 1])

    snapshot = services.project_context_service.snapshot()

    assert any(
        "S01_anat ← 1: S01_rest01, S01_rest02" in notice and "暂时留空" in notice
        for notice in snapshot.load_warnings
    )


def test_a_list_column_may_share_a_discriminated_rules_bare_output_name(tmp_path):
    """带区分列的规则生成的是“新列名 + 后缀”，裸名不会出现在总表里。往名单里加一列
    恰好和裸名同名，不应被拦；规则真正依赖的列（对接列、来源列、区分列）被删仍要拦。"""
    services = _project(tmp_path)
    config = services.configuration_service
    _with_run_column(config, [None, 1, 2])
    config.save_result_associations([_runs_rule()], notify=False)      # makes rest_1, rest_2
    bare = _runs_rule()["fields"][0][1]

    with_name = config.subjects()
    with_name[bare] = "added by hand"
    config.replace_subjects(with_name)                                  # not refused
    assert bare in config.subjects().columns

    with pytest.raises(ValueError, match="请先修改结果关联"):
        config.replace_subjects(with_name.drop(columns=["run"]))


def test_two_discriminator_columns_save_as_a_list_and_reload(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    subjects = config.subjects()
    subjects["session"] = [None, "02", "02"]
    subjects["run"] = [None, 1, 2]
    config.replace_subjects(subjects, notify=False)
    config.save_result_associations([{**_runs_rule(), "discriminator": ["session", "run"]}], notify=False)
    snapshot = services.project_context_service.snapshot()
    assert snapshot.association_columns == ("rest_02_1", "rest_02_2")
    saved = services.project_service.settings["result_associations"][0]
    assert saved["discriminator"] == ["session", "run"]
    reloaded = build_app_services(tmp_path / "projects.json").project_context_service.open_initial()
    assert _frame(reloaded.table_view_service).equals(_frame(snapshot.table_view_service))
    # A rule reads every discriminator column: deleting either from the list is refused.
    for column in ("session", "run"):
        with pytest.raises(ValueError, match="请先修改结果关联"):
            config.replace_subjects(config.subjects().drop(columns=[column]))


def test_a_repeated_combination_of_discriminator_values_is_refused(tmp_path):
    from core.configuration_service import ConfigurationError

    services = _project(tmp_path)
    config = services.configuration_service
    subjects = config.subjects()
    subjects["session"] = [None, "02", "02"]
    subjects["run"] = [None, 1, 1]            # both runs numbered 1 in session 02
    config.replace_subjects(subjects, notify=False)
    before = config.current_project.settings_path.read_bytes()
    # The message names the target row, the repeated values and the source rows.
    with pytest.raises(ConfigurationError, match="Rest runs.*S01_anat ← 02_1: S01_rest01, S01_rest02"):
        config.save_result_associations([{**_runs_rule(), "discriminator": ["session", "run"]}], notify=False)
    assert config.current_project.settings_path.read_bytes() == before
    assert services.project_service.settings.get("result_associations", []) == []


@pytest.mark.parametrize("mode", ["none", "structure", "full"])
def test_a_clone_opens_whatever_the_link_columns_and_can_be_repaired(tmp_path, mode):
    """A clone keeps the links; without the list their columns are missing."""

    from core.project_clone_service import ProjectCloneOptions, ProjectCloneService

    services = _project(tmp_path)
    config = services.configuration_service
    config.save_result_associations([_rule()], notify=False)
    clone = ProjectCloneService(services.project_service)
    options = ProjectCloneOptions(
        new_name="Copy", location=tmp_path, master_list=mode,
        module_ids=tuple(module.module_id for module in clone.inspect("Synthetic").modules),
    )
    warned = [
        issue.params for issue in clone.plan("Synthetic", options).warnings
        if issue.code == "association_columns_missing"
    ]
    clone.clone("Synthetic", options)
    snapshot = services.project_context_service.load_project("Copy")
    assert [rule.name for rule in snapshot.association_rules] == ["Rest scores"]
    notices = "\n".join(snapshot.load_warnings)
    if mode != "none":
        assert not warned and not notices
        return
    assert warned == [{"name": "Rest scores", "columns": "kind, subses"}]
    assert "关联“Rest scores”这次没有生成新列：结果关联用到的列不在总表中：kind, subses" in notices
    assert "或取消勾选" in notices
    assert snapshot.association_columns == ()

    # Another list without those columns can be imported; the link stays idle.
    config.replace_subjects(pd.DataFrame({"easyqcid": ["N01"], "age": [30]}), notify=False)
    assert services.project_context_service.load_project("Copy").association_columns == ()
    # With the columns the link works again, and protects them again.
    config.replace_subjects(
        pd.DataFrame({"easyqcid": ["N01"], "subses": ["01"], "kind": ["anat"]}), notify=False,
    )
    snapshot = services.project_context_service.load_project("Copy")
    assert snapshot.load_warnings == () and snapshot.association_columns == ("linked.rest",)
    with pytest.raises(ValueError, match="请先修改结果关联"):
        config.delete_subject_columns(("subses",), notify=False)


def test_deleting_the_unusable_link_clears_the_notice(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    config.save_result_associations([_rule()], notify=False)
    services.table_service.save_table(
        config.current_project, "easyqc_all", config.subjects().drop(columns=["subses"]),
    )
    assert services.project_context_service.load_project("Synthetic").load_warnings
    config.save_result_associations([], notify=False)
    snapshot = services.project_context_service.load_project("Synthetic")
    assert snapshot.load_warnings == () and snapshot.association_rules == ()


def test_a_link_turned_off_keeps_its_settings_and_makes_no_columns(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    config.save_result_associations([_rule()], notify=False)
    rule = config.result_associations()[0]
    config.save_result_associations([replace(rule, enabled=False)], notify=False)
    snapshot = services.project_context_service.load_project("Synthetic")
    assert snapshot.association_rules == (replace(rule, enabled=False),)
    assert snapshot.association_columns == () and not snapshot.association_sources["S01_anat"]
    for table in (snapshot.table_view_service, snapshot.long_results_table_view_service):
        assert "linked.rest" not in _frame(table)
    frame, columns, _revision = services.project_context_service.python_master_source()
    assert "linked.rest" not in frame and "linked.rest" not in columns

    config.save_result_associations(
        [replace(rule, enabled=True) for rule in snapshot.association_rules], notify=False,
    )
    snapshot = services.project_context_service.load_project("Synthetic")
    assert _frame(snapshot.table_view_service).loc[0, "linked.rest"] == "Good"


def test_a_module_reading_a_link_turned_off_says_which_column_is_missing(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    config.save_result_associations([_rule()], notify=False)
    rule = config.result_associations()[0]
    context = services.project_context_service.load_project("Synthetic")
    config.save_module_filter(
        "RestQC", _filter_expression("linked.rest", "==", "Good"),
        filter_subjects=context.module_table, notify=False,
    )
    config.save_result_associations([replace(rule, enabled=False)], notify=False)
    context = services.project_context_service.load_project("Synthetic")
    with pytest.raises(ProjectContextError, match="列不存在: linked.rest"):
        services.project_context_service.create_qc_workflow(
            context, module_name="RestQC", initial_easyqcid="S01_anat",
        )
    config.save_result_associations([rule], notify=False)
    context = services.project_context_service.load_project("Synthetic")
    assert services.project_context_service.create_qc_workflow(
        context, module_name="RestQC", initial_easyqcid="S01_anat",
    ).current_easyqcid == "S01_anat"


def test_a_link_turned_off_does_not_hold_on_to_list_columns(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    config.save_result_associations([_rule()], notify=False)
    with pytest.raises(ValueError, match="请先修改结果关联"):
        config.delete_subject_columns(("subses",), notify=False)
    off = replace(
        config.result_associations()[0], enabled=False,
        fields=(("RestQC.rater1.score1", "linked_rest"),),
    )
    config.save_result_associations([off], notify=False)
    config.delete_subject_columns(("subses",), notify=False)
    # A list column may even take the name of what the link would make.
    config.replace_subjects(config.subjects().assign(linked_rest="own"), notify=False)
    snapshot = services.project_context_service.load_project("Synthetic")
    assert snapshot.load_warnings == ()
    assert _frame(snapshot.table_view_service)["linked_rest"].tolist() == ["own"] * 3
    # It can stay saved as it is, but not be turned on without its columns.
    config.save_result_associations([off], notify=False)
    with pytest.raises(ValueError, match="subses"):
        config.save_result_associations([replace(off, enabled=True)], notify=False)


def test_two_links_may_share_a_column_name_while_one_is_off(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    config.save_result_associations([_rule()], notify=False)
    first = config.result_associations()[0]
    second = replace(
        first, rule_id="second", name="Second run",
        source_filter=filter_expression_to_json_object(
            _filter_expression("easyqcid", "==", "S01_rest02")
        ),
    )
    with pytest.raises(ValueError, match="新列名重复"):
        config.save_result_associations([first, second], notify=False)
    for on, off, value in ((first, second, "Good"), (second, first, "Poor")):
        config.save_result_associations([on, replace(off, enabled=False)], notify=False)
        snapshot = services.project_context_service.load_project("Synthetic")
        assert _frame(snapshot.table_view_service).loc[0, "linked.rest"] == value


def test_one_unusable_link_leaves_the_others_working(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    other = {**_rule(), "rule_id": "broken", "name": "Broken",
             "source_key": "session", "target_key": "session", "fields": [["score1", "linked.other"]]}
    subjects = config.subjects()
    config.replace_subjects(subjects.assign(session="01"), notify=False)
    config.save_result_associations([other, _rule()], notify=False)
    services.table_service.save_table(config.current_project, "easyqc_all", subjects)
    snapshot = services.project_context_service.load_project("Synthetic")
    assert snapshot.association_columns == ("linked.rest",)
    assert _frame(snapshot.table_view_service).loc[0, "linked.rest"] == "Good"
    assert "Broken" in snapshot.load_warnings[0] and "Rest scores" not in "".join(snapshot.load_warnings)


def test_a_list_column_named_like_a_link_output_does_not_stop_opening(tmp_path):
    services = _project(tmp_path)
    config = services.configuration_service
    config.save_result_associations([_rule()], notify=False)
    services.table_service.save_table(
        config.current_project, "easyqc_all", config.subjects().assign(**{"linked.rest": "own"}),
    )
    snapshot = services.project_context_service.load_project("Synthetic")
    assert "重名" in snapshot.load_warnings[0]
    assert _frame(snapshot.table_view_service)["linked.rest"].tolist() == ["own"] * 3


def _derive(services, name, formula, **options):
    from models.derived_formula import DerivedColumnFormula

    return services.project_context_service.derive_rating_aware_subject_column(
        DerivedColumnFormula(name, formula),
        expected_context_revision=services.project_context_service.snapshot().context_revision,
        notify=False, **options,
    )


def _anat_to_rest_rule():
    # The structural score on every functional row of the same scan.
    return dict(rule_id="anat_to_rest", name="Anat scores", source_module="RestQC",
                source_rater="rater1", source_key="subses", target_key="subses",
                fields=[["score1", "anat_score"]],
                source_filter=filter_expression_to_json_object(_filter_expression("kind", "==", "anat")),
                target_filter=filter_expression_to_json_object(_filter_expression("kind", "==", "func")))


def test_formula_combines_an_associated_column_with_the_rows_own_rating(tmp_path):
    services = _project(tmp_path)
    services.configuration_service.save_result_associations([_anat_to_rest_rule()], notify=False)
    formula = ('=IF(ISBLANK([anat_score]), BLANK(), '
               'IF([anat_score] = "Fair" AND [RestQC.rater1.score1] = "Good", "include", "exclude"))')

    preview = services.project_context_service.rating_aware_preview_frame(None)
    assert preview.set_index("easyqcid").loc["S01_rest01", "anat_score"] == "Fair"

    assert _derive(services, "decision", formula) == "decision"

    subjects = services.configuration_service.subjects().set_index("easyqcid")
    assert subjects.loc["S01_rest01", "decision"] == "include"
    assert subjects.loc["S01_rest02", "decision"] == "exclude"
    assert pd.isna(subjects.loc["S01_anat", "decision"])
    # Only the new column is saved; the associated one stays computed.
    assert "anat_score" not in subjects.columns


def test_formula_on_filtered_rows_reads_associated_columns(tmp_path):
    services = _project(tmp_path)
    services.configuration_service.save_result_associations([_anat_to_rest_rule()], notify=False)

    _derive(services, "copy", "=[anat_score]", rows=("S01_rest02",))

    subjects = services.configuration_service.subjects().set_index("easyqcid")
    assert subjects.loc["S01_rest02", "copy"] == "Fair"
    assert pd.isna(subjects.loc["S01_rest01", "copy"])


def test_a_new_column_cannot_take_the_name_of_an_associated_column(tmp_path):
    from core.configuration_service import ConfigurationError

    services = _project(tmp_path)
    services.configuration_service.save_result_associations([_anat_to_rest_rule()], notify=False)
    before = services.configuration_service.subjects()

    with pytest.raises(ConfigurationError):
        _derive(services, "anat_score", '="x"', overwrite=True)

    assert services.configuration_service.subjects().equals(before)


def test_python_reads_associated_columns_but_cannot_write_them(tmp_path):
    services = _project(tmp_path)
    services.configuration_service.save_result_associations([_anat_to_rest_rule()], notify=False)

    frame, readonly, _ = services.project_context_service.python_master_source()

    assert frame.set_index("easyqcid").loc["S01_rest01", "anat_score"] == "Fair"
    assert "anat_score" in readonly and "subses" not in readonly
