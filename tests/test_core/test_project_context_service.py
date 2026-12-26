from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
import json
import threading
import time
from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest

import core.project_context_service as project_context_module
from core.app_services import build_app_services
from core.project_context_service import ProjectContextError
from core.qc_workflow_service import QcWorkflowService
from core.event_bus import EventType
from models.qc_row_context import QcRowContext
from models.table_view_state import (
    FilterCondition,
    FilterExpression,
    FilterGroup,
    filter_expression_to_json_object,
)
from utils.file_utils import FileUtils


def _module_payload(*, name: str = "AnatQC", rater: str | None = "rater1") -> dict:
    return {
        "name": name,
        "label": f"{name} label",
        "rater": rater,
        "easyqcid": None,
        "watch_mode": False,
        "tags": {"1": {"label": "Motion", "value": False}},
        "scores": {
            "1": {
                "label": "Quality",
                "num": "Poor,Fair,Good",
                "num_": "Poor,Fair,Good",
                "value": None,
            }
        },
        "code": "freeview {image}",
        "interper": "shell",
        "control": True,
        "select_filter": None,
        "showing": True,
        "code_exe": None,
        "time": None,
        "notes": None,
        "button": {},
    }


def _subjects(prefix: str = "") -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003"],
            "site": ["A", "B", "C"],
            "image": [f"/{prefix}one.nii", f"/{prefix}two.nii", f"/{prefix}three.nii"],
        }
    )


def _filter_expression(
    column: str,
    operator: str,
    value,
) -> FilterExpression:
    return FilterExpression(
        group_join="all",
        groups=(
            FilterGroup(
                group_id="module-filter",
                join="all",
                conditions=(
                    FilterCondition(
                        column,
                        operator,
                        value,
                        "module-filter-condition",
                        True,
                    ),
                ),
            ),
        ),
    )


def _add_project(services, tmp_path, name: str, *, prefix: str = "", second_module=False):
    configuration = services.configuration_service
    configuration.create_project(name, tmp_path)
    configuration.replace_subjects(_subjects(prefix))
    configuration.save_module(_module_payload(), original_name="example")
    if second_module:
        configuration.add_module("FuncQC", "Functional QC")
        configuration.save_module(
            _module_payload(name="FuncQC", rater="rater2"),
            original_name="FuncQC",
        )
    return configuration.current_project


def test_empty_context_is_detached_and_does_not_create_registry(tmp_path) -> None:
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)

    snapshot = services.project_context_service.open_initial()

    assert snapshot.project_name == ""
    assert snapshot.project_path is None
    assert snapshot.context_revision == 0
    assert snapshot.project_names == ()
    assert snapshot.subjects.empty
    assert snapshot.table_view_service.source_total == 0
    assert snapshot.long_results_table_view_service.source_total == 0
    assert not registry.exists()


def test_startup_names_the_project_missing_from_the_registry(tmp_path) -> None:
    """R-9：``last_project`` 指向的条目被手删了。启动时报出是哪个项目、该怎么办，
    不再只显示裸的 ``'demo'``；注册表文件不动。"""

    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    _add_project(services, tmp_path, "SAMPLE")
    hand_written = json.loads(registry.read_text(encoding="utf-8"))
    hand_written["last_project"] = "demo"
    registry.write_text(json.dumps(hand_written), encoding="utf-8")
    hand_bytes = registry.read_bytes()
    reopened = build_app_services(registry)

    with pytest.raises(ValueError) as refused:
        reopened.project_context_service.open_initial()

    assert str(refused.value) == (
        "项目列表里没有项目“demo”。projects.json 可能被手动改过，"
        "请到“项目管理”里重新导入。"
    )
    assert registry.read_bytes() == hand_bytes
    assert reopened.project_service.current_project is None


def test_project_switch_through_the_context_keeps_hand_edits_to_the_registry(
    tmp_path,
) -> None:
    """应用开着的时候 projects.json 被手改（删条目、加条目、改路径）：主窗口的
    切换项目（prepare_project → activate）写注册表时，手改和这次切换都在。"""

    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    _add_project(services, tmp_path, "SAMPLE")
    other = _add_project(services, tmp_path, "OTHER")
    third = _add_project(services, tmp_path, "THIRD")
    hand_written = json.loads(registry.read_text(encoding="utf-8"))
    del hand_written["projects"]["SAMPLE"]
    hand_written["projects"]["ADDED"] = "/elsewhere/easyqc_ADDED"
    hand_written["projects"]["OTHER"] = "/moved/easyqc_OTHER"
    registry.write_text(json.dumps(hand_written), encoding="utf-8")

    snapshot = services.project_context_service.load_project("OTHER")

    assert snapshot.project_path == other.path.resolve()
    stored = json.loads(registry.read_text(encoding="utf-8"))
    # On disk the hand-written paths stay in POSIX notation on every platform.
    assert stored == {
        "projects": {
            "ADDED": "/elsewhere/easyqc_ADDED",
            "OTHER": "/moved/easyqc_OTHER",
            "THIRD": str(third.path),
        },
        "last_project": "OTHER",
    }
    # In memory a path is a Path, in the platform's own notation: compare by location.
    in_memory = services.project_service.registry.to_legacy_dict()
    assert {name: Path(path) for name, path in in_memory["projects"].items()} == {
        name: Path(path) for name, path in stored["projects"].items()
    }
    assert in_memory["last_project"] == stored["last_project"]


def test_last_project_snapshot_prepares_subjects_ratings_and_table_service(tmp_path) -> None:
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    project = _add_project(services, tmp_path, "SAMPLE")
    workflow = QcWorkflowService(
        _module_payload(),
        _subjects(),
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    workflow.set_score("1", "Good")
    workflow.save()

    reopened = build_app_services(registry)
    snapshot = reopened.project_context_service.open_initial()

    assert snapshot.project_name == "SAMPLE"
    assert snapshot.project_path == project.path.resolve()
    assert snapshot.context_revision == 1
    assert tuple(snapshot.subjects["easyqcid"]) == ("SUB001", "SUB002", "SUB003")
    assert [module.name for module in snapshot.modules] == ["AnatQC"]
    assert "AnatQC.rater1.score1" in {
        profile.name for profile in snapshot.table_view_service.profiles
    }
    assert "AnatQC.rater1.button" not in {
        profile.name for profile in snapshot.table_view_service.profiles
    }
    result = snapshot.table_view_service.apply_state(
        snapshot.table_view_service.default_state()
    )
    window = snapshot.table_view_service.get_window(result, 0, 1)
    assert window.dataframe.loc[0, "AnatQC.rater1.score1"] == "Good"


def test_context_prepares_wide_and_professional_long_services_from_one_rating_load(
    tmp_path,
    monkeypatch,
) -> None:
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    project = _add_project(services, tmp_path, "SAMPLE")
    workflow = QcWorkflowService(
        _module_payload(),
        _subjects(),
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    workflow.set_score("1", "Good")
    workflow.set_tag("1", True)
    workflow.save()
    real_load_state = project_context_module.RatingService.load_state
    real_professional_long = (
        project_context_module.RatingService.professional_long_results
    )
    real_attach_master = (
        project_context_module.RatingService.attach_master_columns_to_long
    )
    loads = []
    loaded_states = []
    projected_sources = []
    projected_results = []
    attached_sources = []

    def counted_load_state(service, subjects):
        loads.append(subjects)
        state = real_load_state(service, subjects)
        loaded_states.append(state)
        return state

    def capture_professional_long(long_frame):
        projected_sources.append(long_frame)
        result = real_professional_long(long_frame)
        projected_results.append(result)
        return result

    def capture_attach_master(long_frame, master_frame):
        attached_sources.append((long_frame, master_frame))
        return real_attach_master(long_frame, master_frame)

    monkeypatch.setattr(
        project_context_module.RatingService,
        "load_state",
        counted_load_state,
    )
    monkeypatch.setattr(
        project_context_module.RatingService,
        "professional_long_results",
        capture_professional_long,
    )
    monkeypatch.setattr(
        project_context_module.RatingService,
        "attach_master_columns_to_long",
        capture_attach_master,
    )

    snapshot = services.project_context_service.snapshot()

    assert len(loads) == 1
    assert len(loaded_states) == 1
    assert len(projected_sources) == 1
    assert len(projected_results) == 1
    assert len(attached_sources) == 1
    assert projected_sources[0] is loaded_states[0].original_table
    assert attached_sources[0][0] is projected_results[0]
    assert attached_sources[0][1] is loads[0]
    assert loads[0] is not snapshot.subjects
    assert snapshot.table_view_service.source_total == 3
    assert snapshot.long_results_table_view_service.source_total == 1
    assert tuple(
        profile.name for profile in snapshot.long_results_table_view_service.profiles
    ) == (
        "easyqcid",
        "site",
        "image",
        "module_name",
        "rater",
        "score1",
        "tag1",
        "notes",
        "time",
    )
    long_result = snapshot.long_results_table_view_service.apply_state(
        snapshot.long_results_table_view_service.default_state()
    )
    long_frame = snapshot.long_results_table_view_service.get_window(
        long_result,
        0,
        1,
    ).dataframe
    assert long_frame.loc[0, ["easyqcid", "module_name", "rater"]].tolist() == [
        "SUB001",
        "AnatQC",
        "rater1",
    ]
    assert long_frame.loc[0, ["site", "image"]].tolist() == [
        "A",
        "/one.nii",
    ]


def test_qc_factory_uses_snapshot_order_directory_and_emits_rating_event(tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    project = _add_project(services, tmp_path, "SAMPLE")
    snapshot = services.project_context_service.snapshot()
    received = []
    services.event_bus.subscribe(EventType.RATING_SAVED, received.append)

    workflow = services.project_context_service.create_qc_workflow(
        snapshot,
        module_name="AnatQC",
        initial_easyqcid="SUB003",
        navigation_ids=("SUB003", "SUB001"),
    )

    assert workflow.subject_ids == ("SUB003", "SUB001")
    assert workflow.current_easyqcid == "SUB003"
    workflow.set_score("1", "Fair")
    saved = workflow.save()
    assert saved.parent == project.rating_dir / "AnatQC" / "rater1"
    assert len(received) == 1
    assert received[0].data == {
        "context_revision": snapshot.context_revision,
        "project_name": "SAMPLE",
        "project_path": str(project.path.resolve()),
        "module_name": "AnatQC",
        "rater": "rater1",
        "easyqcid": "SUB003",
        "path": str(saved),
    }


def test_qc_factory_accepts_detached_cli_rater_override(tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    project = _add_project(services, tmp_path, "SAMPLE")
    snapshot = services.project_context_service.snapshot()

    workflow = services.project_context_service.create_qc_workflow(
        snapshot,
        module_name="AnatQC",
        rater_override="cli_rater",
        initial_easyqcid="SUB002",
    )

    assert snapshot.modules[0].rater == "rater1"
    assert workflow.current_module.rater == "cli_rater"
    workflow.set_score("1", "Good")
    saved = workflow.save()
    assert saved.parent == project.rating_dir / "AnatQC" / "cli_rater"


@pytest.mark.parametrize("rater", ["bad-rater", "", "名字"])
def test_qc_factory_rejects_invalid_cli_rater_override(tmp_path, rater) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    snapshot = services.project_context_service.snapshot()

    with pytest.raises(ProjectContextError):
        services.project_context_service.create_qc_workflow(
            snapshot,
            module_name="AnatQC",
            rater_override=rater,
            initial_easyqcid="SUB001",
        )


def test_qc_factory_projects_existing_score_and_tag_summaries_for_exact_queue(
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    project = _add_project(services, tmp_path, "SAMPLE")
    seed = QcWorkflowService(
        _module_payload(),
        _subjects(),
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    seed.set_score("1", "Good")
    seed.set_tag("1", True)
    seed.save()
    snapshot = services.project_context_service.snapshot()

    workflow = services.project_context_service.create_qc_workflow(
        snapshot,
        module_name="AnatQC",
        initial_easyqcid="SUB002",
        navigation_ids=("SUB002", "SUB001"),
    )

    assert workflow.queue_summary("SUB002") == ("", "")
    assert workflow.queue_summary("SUB001") == ("Good", "Motion")
    # One state per module tag, in tag order, for the queue's tag column.
    tag_count = len(workflow.current_module.tags)
    assert workflow.queue_tag_flags("SUB001") == (True,) + (False,) * (tag_count - 1)
    assert workflow.queue_tag_flags("SUB002") == (False,) * tag_count


@pytest.mark.parametrize(
    "navigation_ids, message",
    [
        (("SUB001", "SUB001"), "duplicate"),
        (("SUB001", "FOREIGN"), "not in"),
        ((), "at least one"),
    ],
)
def test_qc_factory_rejects_unsafe_navigation_queue(
    tmp_path,
    navigation_ids,
    message,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    snapshot = services.project_context_service.snapshot()

    with pytest.raises(ProjectContextError, match=message):
        services.project_context_service.create_qc_workflow(
            snapshot,
            module_name="AnatQC",
            initial_easyqcid="SUB001",
            navigation_ids=navigation_ids,
        )


def test_qc_factory_rejects_snapshot_after_project_switch_even_for_same_id(tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "ALPHA", prefix="alpha/")
    alpha = services.project_context_service.snapshot()
    _add_project(services, tmp_path, "BETA", prefix="beta/")
    beta = services.project_context_service.snapshot()

    assert beta.context_revision > alpha.context_revision
    with pytest.raises(ProjectContextError, match="请刷新项目后再试"):
        services.project_context_service.create_qc_workflow(
            alpha,
            module_name="AnatQC",
            initial_easyqcid="SUB001",
            navigation_ids=("SUB001",),
        )


def test_failed_project_load_preserves_current_project_and_settings(tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    configuration = services.configuration_service
    alpha_project = _add_project(services, tmp_path, "ALPHA")
    alpha_settings = deepcopy(dict(services.project_service.settings))
    beta_project = _add_project(services, tmp_path, "BETA")
    services.project_service.load("ALPHA")
    beta_project.settings_path.write_text("{broken", encoding="utf-8")

    with pytest.raises(Exception):
        services.project_service.load("BETA")

    assert services.project_service.current_project == alpha_project
    assert dict(services.project_service.settings) == alpha_settings
    assert configuration.current_project == alpha_project


def test_context_resolves_empty_and_grouped_module_queues_in_source_order(
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    empty_snapshot = services.project_context_service.snapshot()

    assert services.project_context_service.resolve_module_queue(
        empty_snapshot,
        "AnatQC",
    ) == ("SUB001", "SUB002", "SUB003")

    grouped = FilterExpression(
        group_join="any",
        groups=(
            FilterGroup(
                group_id="site-a",
                join="all",
                conditions=(
                    FilterCondition("site", "==", "A", "site-a-condition"),
                ),
            ),
            FilterGroup(
                group_id="site-c",
                join="all",
                conditions=(
                    FilterCondition("site", "==", "C", "site-c-condition"),
                ),
            ),
        ),
    )
    saved_matches = services.configuration_service.save_module_filter(
        "AnatQC",
        grouped,
    )
    filtered_snapshot = services.project_context_service.snapshot()

    assert saved_matches == ("SUB001", "SUB003")
    assert services.project_context_service.resolve_module_queue(
        filtered_snapshot,
        "AnatQC",
    ) == ("SUB001", "SUB003")


def test_qc_factory_uses_module_queue_by_default_and_preserves_explicit_queue(
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    services.configuration_service.save_module_filter(
        "AnatQC",
        _filter_expression("site", "==", "C"),
    )
    snapshot = services.project_context_service.snapshot()

    filtered = services.project_context_service.create_qc_workflow(
        snapshot,
        module_name="AnatQC",
        initial_easyqcid="SUB003",
    )
    transitional = services.project_context_service.create_qc_workflow(
        snapshot,
        module_name="AnatQC",
        initial_easyqcid="SUB001",
        navigation_ids=("SUB001", "SUB002"),
    )

    assert filtered.subject_ids == ("SUB003",)
    assert transitional.subject_ids == ("SUB001", "SUB002")


def test_zero_match_filter_can_save_and_resolve_but_default_launch_rejects(
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")

    assert services.configuration_service.save_module_filter(
        "AnatQC",
        _filter_expression("site", "==", "missing"),
    ) == ()
    snapshot = services.project_context_service.snapshot()
    assert services.project_context_service.resolve_module_queue(
        snapshot,
        "AnatQC",
    ) == ()

    with pytest.raises(ProjectContextError, match="没有匹配的条目"):
        services.project_context_service.create_qc_workflow(
            snapshot,
            module_name="AnatQC",
            initial_easyqcid="SUB001",
        )


def test_failed_filter_save_preserves_detached_context(
    monkeypatch,
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    project = _add_project(services, tmp_path, "SAMPLE")
    snapshot = services.project_context_service.snapshot()
    before_settings = deepcopy(dict(services.project_service.settings))
    before_bytes = project.settings_path.read_bytes()
    real_save = FileUtils.safe_json_save

    def fail_settings(path, data, indent=4):
        if path == project.settings_path:
            raise OSError("module filter replace failed")
        return real_save(path, data, indent)

    monkeypatch.setattr(FileUtils, "safe_json_save", fail_settings)

    with pytest.raises(OSError, match="module filter replace failed"):
        services.configuration_service.save_module_filter(
            "AnatQC",
            _filter_expression("site", "==", "A"),
        )

    assert dict(services.project_service.settings) == before_settings
    assert project.settings_path.read_bytes() == before_bytes
    assert snapshot.modules[0].qc_filter is None
    assert services.project_context_service.resolve_module_queue(
        snapshot,
        "AnatQC",
    ) == ("SUB001", "SUB002", "SUB003")


def test_qc_row_context_respects_each_module_queue_and_exact_snapshot_records(
    tmp_path,
    monkeypatch,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    project = _add_project(
        services,
        tmp_path,
        "SAMPLE",
        second_module=True,
    )
    services.configuration_service.save_module_filter(
        "AnatQC",
        _filter_expression("site", "==", "A"),
    )
    seed = QcWorkflowService(
        _module_payload(),
        _subjects(),
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    seed.set_score("1", "Good")
    seed.save()
    snapshot = services.project_context_service.snapshot()

    def unexpected_scan(_self):
        raise AssertionError("right-click facts must not scan rating files")

    monkeypatch.setattr(
        type(services.rating_service),
        "scan_rating_files",
        unexpected_scan,
    )
    first = services.project_context_service.qc_row_context(
        snapshot,
        "SUB001",
    )
    second = services.project_context_service.qc_row_context(
        snapshot,
        "SUB002",
    )

    assert isinstance(first, QcRowContext)
    assert [(entry.module_name, entry.enabled) for entry in first.modules] == [
        ("AnatQC", True),
        ("FuncQC", True),
    ]
    assert [(entry.module_name, entry.rater) for entry in first.records] == [
        ("AnatQC", "rater1")
    ]
    assert [(entry.module_name, entry.enabled) for entry in second.modules] == [
        ("AnatQC", False),
        ("FuncQC", True),
    ]
    assert "独立质控名单" in second.modules[0].disabled_reason
    assert second.records == ()


def test_qc_row_context_evaluates_filters_against_only_the_clicked_row(
    tmp_path,
    monkeypatch,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE", second_module=True)
    snapshot = services.project_context_service.snapshot()
    observed_sizes = []
    original = project_context_module.resolve_module_filter_identities

    def observe(subjects, expression):
        observed_sizes.append(len(subjects))
        return original(subjects, expression)

    monkeypatch.setattr(
        project_context_module,
        "resolve_module_filter_identities",
        observe,
    )

    context = services.project_context_service.qc_row_context(snapshot, "SUB002")

    assert len(context.modules) == 2
    assert observed_sizes == [1, 1]


def test_qc_row_context_and_record_workflow_use_the_snapshot_rating_index(
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    project = _add_project(services, tmp_path, "SAMPLE")
    seed = QcWorkflowService(
        _module_payload(),
        _subjects(),
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    seed.set_score("1", "Good")
    seed.save()
    snapshot = services.project_context_service.snapshot()

    class IndexedOnlyRatings(tuple):
        def __iter__(self):
            raise AssertionError("row actions must not scan every snapshot rating")

    indexed_snapshot = replace(
        snapshot,
        ratings=IndexedOnlyRatings(snapshot.ratings),
    )
    context = services.project_context_service.qc_row_context(
        indexed_snapshot,
        "SUB001",
    )
    record = context.records[0]
    workflow = services.project_context_service.create_qc_record_workflow(
        indexed_snapshot,
        easyqcid=record.easyqcid,
        module_name=record.module_name,
        rater=record.rater,
    )

    assert record.key == ("SUB001", "AnatQC", "rater1")
    assert workflow.current_module.scores["1"].value == "Good"


def test_rating_history_is_read_from_the_file_as_it_is_now(tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    project = _add_project(services, tmp_path, "SAMPLE")
    context = services.project_context_service
    session = QcWorkflowService(
        _module_payload(),
        _subjects(),
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    session.set_score("1", "Good")
    session.save()
    snapshot = context.snapshot()
    session.set_score("1", "Fair")
    session.save()  # after the snapshot
    key = {"easyqcid": "SUB001", "module_name": "AnatQC", "rater": "rater1"}
    (visit,) = context.rating_history(snapshot, **key)
    assert [save["changes"][0]["to"] for save in visit["saves"]] == ["Good", "Fair"]
    assert context.rating_history(snapshot, **{**key, "easyqcid": "SUB002"}) == []
    with pytest.raises(ProjectContextError):
        context.rating_history(snapshot, **{**key, "rater": "../x"})


def test_historical_record_workflow_uses_saved_schema_complete_queue_and_ratings(
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    project = _add_project(services, tmp_path, "SAMPLE")
    saved_module = _module_payload()
    saved_module["qc_filter"] = filter_expression_to_json_object(
        _filter_expression("site", "!=", "B")
    )
    seed = QcWorkflowService(
        saved_module,
        _subjects(),
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    seed.set_score("1", "Good")
    seed.set_tag("1", True)
    seed.set_notes("saved note")
    seed.save()
    seed.navigate_to("SUB003")
    seed.set_score("1", "Poor")
    seed.set_notes("third note")
    seed.save()

    changed = _module_payload()
    changed["scores"]["1"]["label"] = "Changed quality"
    changed["scores"]["1"]["num"] = "No,Yes"
    changed["scores"]["1"]["num_"] = "No,Yes"
    changed["qc_filter"] = filter_expression_to_json_object(
        _filter_expression("site", "==", "B")
    )
    services.configuration_service.save_module(
        changed,
        original_name="AnatQC",
    )
    snapshot = services.project_context_service.snapshot()
    context = services.project_context_service.qc_row_context(
        snapshot,
        "SUB001",
    )
    record = context.records[0]

    workflow = services.project_context_service.create_qc_record_workflow(
        snapshot,
        easyqcid=record.easyqcid,
        module_name=record.module_name,
        rater=record.rater,
    )

    assert workflow.subject_ids == ("SUB001", "SUB003")
    assert workflow.current_easyqcid == "SUB001"
    assert workflow.initial_read_only
    assert not workflow.watch_mode
    assert workflow.read_only_reason == ""
    assert workflow.current_module.scores["1"].label == "Quality"
    assert workflow.current_module.scores["1"].allowed_values == [
        "Poor",
        "Fair",
        "Good",
    ]
    assert workflow.current_module.scores["1"].value == "Good"
    assert workflow.current_module.tags["1"].value is True
    assert workflow.current_module.notes == "saved note"

    assert workflow.navigate_to("SUB003")
    assert workflow.current_module.scores["1"].value == "Poor"
    assert workflow.current_module.tags["1"].value is False
    assert workflow.current_module.notes == "third note"
    workflow.set_score("1", "Fair")
    workflow.set_notes("edited third note")
    saved = workflow.save()

    assert saved.parent == project.rating_dir / "AnatQC" / "rater1"
    assert workflow.current_module.scores["1"].value == "Fair"
    assert workflow.current_module.notes == "edited third note"


def test_historical_record_remains_available_after_module_is_removed(
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    project = _add_project(
        services,
        tmp_path,
        "SAMPLE",
        second_module=True,
    )
    seed = QcWorkflowService(
        _module_payload(),
        _subjects(),
        rating_dir=project.rating_dir / "AnatQC" / "rater1",
        code_executor=services.code_executor,
    )
    seed.set_score("1", "Good")
    seed.save()
    services.configuration_service.remove_module("AnatQC")
    snapshot = services.project_context_service.snapshot()

    context = services.project_context_service.qc_row_context(
        snapshot,
        "SUB001",
    )
    workflow = services.project_context_service.create_qc_record_workflow(
        snapshot,
        easyqcid="SUB001",
        module_name="AnatQC",
        rater="rater1",
    )

    assert [entry.module_name for entry in context.modules] == ["FuncQC"]
    assert [entry.module_name for entry in context.records] == ["AnatQC"]
    assert workflow.subject_ids == ("SUB001", "SUB002", "SUB003")
    assert workflow.initial_read_only
    assert not workflow.watch_mode
    assert workflow.current_module.name == "AnatQC"
    assert workflow.current_module.scores["1"].value == "Good"


def test_qc_row_context_and_record_factory_reject_stale_or_unknown_facts(
    tmp_path,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "ALPHA")
    stale = services.project_context_service.snapshot()
    _add_project(services, tmp_path, "BETA")
    services.project_context_service.snapshot()

    with pytest.raises(ProjectContextError, match="请刷新项目后再试"):
        services.project_context_service.qc_row_context(stale, "SUB001")

    current = services.project_context_service.snapshot()
    with pytest.raises(ProjectContextError, match="没有这一条"):
        services.project_context_service.qc_row_context(current, "UNKNOWN")
    with pytest.raises(ProjectContextError, match="找不到这条质控记录"):
        services.project_context_service.create_qc_record_workflow(
            current,
            easyqcid="SUB001",
            module_name="AnatQC",
            rater="missing",
        )


def _rating_context(tmp_path):
    services = build_app_services(tmp_path / "projects.json")
    services.configuration_service.create_project("SAMPLE", tmp_path)
    return (
        services.project_context_service,
        services.configuration_service.current_project,
    )


def _count_rating_loads(monkeypatch) -> list:
    real_load_state = project_context_module.RatingService.load_state
    loads = []

    def counted_load_state(service, subjects):
        loads.append(subjects)
        return real_load_state(service, subjects)

    monkeypatch.setattr(
        project_context_module.RatingService,
        "load_state",
        counted_load_state,
    )
    return loads


def _subjects_fingerprint(context, project, frame) -> int:
    context._load_rating_state(project, frame)
    return context._rating_state_cache[0][1]


def _six_dtype_subjects() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003"],
            "num": [1.5, 2.5, 3.5],
            "txt": ["a", "b", "c"],
            "bool": [True, False, True],
            "dt": pd.to_datetime(["2024-01-01", "2024-06-05", "2025-02-10"]),
            "nullable_int": pd.array([1, None, 3], dtype="Int64"),
            "cat": pd.Categorical(
                ["red", "blue", "red"], categories=["blue", "green", "red"]
            ),
        }
    )


_OTHER_CELL_VALUES = {
    "easyqcid": "SUB999",
    "num": 9.5,
    "txt": "zzz",
    "dt": pd.Timestamp("2030-12-31"),
    "nullable_int": 7,
    "cat": "green",
}
_MISSING_CELL_VALUES = {
    "num": float("nan"),
    "txt": None,
    "dt": pd.NaT,
    "nullable_int": pd.NA,
    "cat": pd.NA,
}


def _cell_changes(base: pd.DataFrame) -> list[tuple[str, int, str, object]]:
    # Every cell once with another value of the same dtype, and every present
    # value of a nullable column once as missing. bool has no missing value
    # and easyqcid is required, so neither gets a "missing" change.
    changes = []
    for column in base.columns:
        for row in range(len(base)):
            value = (
                not base.at[row, column]
                if column == "bool"
                else _OTHER_CELL_VALUES[column]
            )
            changes.append((column, row, "changed", value))
            if column in _MISSING_CELL_VALUES and not pd.isna(base.at[row, column]):
                changes.append((column, row, "missing", _MISSING_CELL_VALUES[column]))
    return changes


def test_subjects_fingerprint_is_hashed_from_the_subjects_frame_as_loaded(
    tmp_path,
) -> None:
    # Guard of the cache key definition: the hash is taken from the frame with
    # its native dtypes. Boxing every cell first with astype(object) gives an
    # equivalent key but costs two orders of magnitude more on numeric columns.
    context, project = _rating_context(tmp_path)
    frame = _six_dtype_subjects()

    assert _subjects_fingerprint(context, project, frame) == int(
        pd.util.hash_pandas_object(frame, index=True).sum()
    )


def test_subjects_fingerprint_is_stable_for_equal_content(
    tmp_path,
    monkeypatch,
) -> None:
    context, project = _rating_context(tmp_path)
    loads = _count_rating_loads(monkeypatch)
    base = _six_dtype_subjects()

    expected = _subjects_fingerprint(context, project, base)
    assert len(loads) == 1

    for same_content in (_six_dtype_subjects(), base.copy(deep=True)):
        assert _subjects_fingerprint(context, project, same_content) == expected

    # Equal content is served from the cache: the rating files are not re-read.
    assert len(loads) == 1


def test_subjects_fingerprint_changes_with_any_changed_cell(tmp_path) -> None:
    context, project = _rating_context(tmp_path)
    base = _six_dtype_subjects()
    expected = _subjects_fingerprint(context, project, base)

    for column, row, change, value in _cell_changes(base):
        changed = base.copy(deep=True)
        changed.loc[row, column] = value
        assert changed.dtypes.equals(base.dtypes), (column, row, change)

        fingerprint = _subjects_fingerprint(context, project, changed)
        assert fingerprint != expected, f"{column}[{row}] {change}"


def test_subjects_fingerprint_changes_with_row_order_and_index(tmp_path) -> None:
    context, project = _rating_context(tmp_path)
    base = _six_dtype_subjects()
    expected = _subjects_fingerprint(context, project, base)

    shuffled = base.iloc[[2, 0, 1]].reset_index(drop=True)
    assert _subjects_fingerprint(context, project, shuffled) != expected

    reindexed = base.copy(deep=True)
    reindexed.index = pd.Index([10, 11, 12])
    assert _subjects_fingerprint(context, project, reindexed) != expected


def test_subjects_fingerprint_change_invalidates_cached_rating_state(
    tmp_path,
    monkeypatch,
) -> None:
    context, project = _rating_context(tmp_path)
    loads = _count_rating_loads(monkeypatch)
    base = _six_dtype_subjects()

    cached = context._load_rating_state(project, base)
    assert context._load_rating_state(project, base.copy(deep=True)) is cached
    assert len(loads) == 1

    changed = base.copy(deep=True)
    changed.loc[0, "num"] = 9.5
    reloaded = context._load_rating_state(project, changed)
    assert len(loads) == 2
    assert reloaded.qctable.loc[0, "num"] == 9.5


@pytest.mark.parametrize(
    "cell",
    [[1, 2], {"k": 1}, {1, 2}],
    ids=["list", "dict", "set"],
)
def test_subjects_fingerprint_raises_on_unhashable_cells(tmp_path, cell) -> None:
    context, project = _rating_context(tmp_path)
    frame = pd.DataFrame({"easyqcid": ["SUB001"], "payload": [cell]})

    with pytest.raises(TypeError, match="unhashable"):
        context._load_rating_state(project, frame)

    # The failure left no fallback fingerprint behind.
    assert context._rating_state_cache is None


# --- Column profiles are handed to the GUI thread ready-made -----------------
# ``TableViewService`` profiles its columns lazily. Every ``prepare_*`` reads
# ``.profiles`` before returning, so the GUI thread never profiles a table.


def _count_column_profiling(monkeypatch) -> list[str]:
    """Record the column of every ``Series.nunique`` call (the costly half of profiling)."""

    calls = []
    real = pd.Series.nunique

    def counted(self, *args, **kwargs):
        calls.append(str(self.name))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pd.Series, "nunique", counted)
    return calls


_WIDE_COLUMNS = {"easyqcid", "site", "image"}
_LONG_COLUMNS = {"easyqcid", "module_name", "rater"}


@pytest.mark.parametrize(
    "load",
    [
        pytest.param(lambda context: context.load_project("SAMPLE"), id="load_project"),
        pytest.param(lambda context: context.snapshot(), id="snapshot"),
        pytest.param(lambda context: context.open_initial(), id="open_initial"),
    ],
)
def test_loaded_contexts_carry_ready_made_profiles(tmp_path, monkeypatch, load) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")

    snapshot = load(services.project_context_service)

    calls = _count_column_profiling(monkeypatch)
    wide = {profile.name for profile in snapshot.table_view_service.profiles}
    long = {profile.name for profile in snapshot.long_results_table_view_service.profiles}

    assert calls == []
    assert _WIDE_COLUMNS <= wide
    assert _LONG_COLUMNS <= long


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(lambda context: context.prepare_project("SAMPLE"), id="prepare_project"),
        pytest.param(lambda context: context.prepare_initial(), id="prepare_initial"),
    ],
)
def test_activation_and_profile_reads_on_the_gui_thread_do_not_profile(
    tmp_path, monkeypatch, prepare,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    # The window submits this to its background task controller.
    prepared = prepare(services.project_context_service)

    # From here on everything runs on the GUI thread (_handle_context_result).
    calls = _count_column_profiling(monkeypatch)
    snapshot = services.project_context_service.activate(prepared)
    wide = {profile.name for profile in snapshot.table_view_service.profiles}
    long = {profile.name for profile in snapshot.long_results_table_view_service.profiles}

    assert calls == []
    assert _WIDE_COLUMNS <= wide
    assert _LONG_COLUMNS <= long


def test_empty_context_also_carries_ready_made_profiles(tmp_path, monkeypatch) -> None:
    services = build_app_services(tmp_path / "projects.json")

    snapshot = services.project_context_service.open_initial()

    calls = _count_column_profiling(monkeypatch)
    wide = [profile.name for profile in snapshot.table_view_service.profiles]
    long = {profile.name for profile in snapshot.long_results_table_view_service.profiles}

    assert calls == []
    assert wide == ["easyqcid"]
    assert _LONG_COLUMNS <= long


def test_background_preparation_warms_profiles_while_another_thread_reads(
    tmp_path, monkeypatch,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    calls = []
    computing = threading.Event()
    release = threading.Event()
    real = pd.Series.nunique

    def parked(self, *args, **kwargs):
        # Hold every profiling call open: the preparing thread keeps the
        # profile lock while a second reader arrives.
        calls.append(str(self.name))
        computing.set()
        assert release.wait(5), "the parked profiling call was never released"
        return real(self, *args, **kwargs)

    monkeypatch.setattr(pd.Series, "nunique", parked)
    created = []
    real_service = project_context_module.TableViewService

    class Recording(real_service):
        def __init__(self, source, *args, **kwargs):
            created.append(self)
            super().__init__(source, *args, **kwargs)

    monkeypatch.setattr(project_context_module, "TableViewService", Recording)
    prepared = []
    reads = []
    failures = []

    def prepare():
        try:
            prepared.append(services.project_context_service.prepare_project("SAMPLE"))
        except Exception as exc:
            failures.append(exc)

    def read():
        try:
            reads.append(created[0].profiles)
        except Exception as exc:
            failures.append(exc)

    worker = threading.Thread(target=prepare)
    worker.start()
    assert computing.wait(5)
    # A profile read that lands while the preparing thread is still warming
    # the first service (what the GUI thread would do with a shared service).
    gui = threading.Thread(target=read)
    gui.start()
    # A check-then-compute implementation starts a second computation here.
    deadline = time.monotonic() + 0.2
    while calls.count("easyqcid") < 2 and time.monotonic() < deadline:
        time.sleep(0.001)
    release.set()
    worker.join(5)
    gui.join(5)

    assert not worker.is_alive() and not gui.is_alive()
    assert failures == []
    assert len(prepared) == 1
    profiles = prepared[0].table_view_service.profiles
    # Both services (wide, long) profile easyqcid once; the concurrent reader
    # did not add a pass of its own.
    assert calls.count("easyqcid") == 2
    assert reads == [profiles]
    assert reads[0] is profiles


def _header_only(*columns: str) -> pd.DataFrame:
    """A list that has nothing but its header."""
    return pd.DataFrame({column: pd.Series(dtype=object) for column in columns})


def _write_rating(project, module_name: str = "AnatQC") -> None:
    path = (
        project.rating_dir
        / module_name
        / "rater1"
        / f"{module_name}-rater1-SUB001.json"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema_version": 3,
                "name": module_name,
                "rater": "rater1",
                "easyqcid": "SUB001",
                "scores": {},
                "tags": {},
                "notes": None,
                "time": None,
                "code_exe": {},
            }
        ),
        encoding="utf-8",
    )


def _module_file(project_path: Path, name: str) -> Path:
    """The ``modules/`` catalog file of the module called ``name``."""
    for candidate in sorted((project_path / "modules").glob("*.json")):
        if json.loads(candidate.read_text(encoding="utf-8"))["module"]["name"] == name:
            return candidate
    raise AssertionError(f"{project_path} has no module file for {name!r}")


def _add_module_file_by_hand(project_path: Path, name: str, label: str) -> None:
    """Write one more valid module file the way an editor outside the app would."""
    payload = json.loads(_module_file(project_path, "AnatQC").read_text(encoding="utf-8"))
    payload["module_id"] = str(uuid4())
    payload["module"]["name"] = name
    payload["module"]["label"] = label
    (project_path / "modules" / f"{payload['module_id']}.json").write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )


def test_header_only_list_with_ratings_accepts_a_new_column(tmp_path) -> None:
    """R-6：名单只有表头、评分目录里有评分。外部给名单加一列之后再准备上下文，
    不能再拿按旧列算出的评分状态去对（原来界面显示 ``['app_col'] not in index``）。"""
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    _add_project(services, tmp_path, "SAMPLE")
    configuration = services.configuration_service
    _write_rating(configuration.current_project)
    configuration.replace_subjects(_header_only("easyqcid", "app_col"))
    context = services.project_context_service
    context.open_initial()

    configuration.replace_subjects(_header_only("easyqcid", "app_col", "age"))

    refreshed = context.snapshot()
    columns = list(refreshed.table_view_service.source_frame().columns)
    assert columns[:3] == ["easyqcid", "app_col", "age"]
    assert refreshed.table_view_service.source_total == 0


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(
            _header_only("easyqcid", "app_col"),
            _header_only("easyqcid", "age"),
            id="header_only",
        ),
        pytest.param(
            pd.DataFrame({"easyqcid": ["SUB001"], "app_col": [1]}),
            pd.DataFrame({"easyqcid": ["SUB001"], "age": [1]}),
            id="column_renamed",
        ),
    ],
)
def test_lists_that_differ_only_by_columns_do_not_share_the_rating_cache(
    tmp_path,
    monkeypatch,
    before,
    after,
) -> None:
    """R-6：评分状态缓存认名单的列。两份名单只差列名就是两份名单，各读各的评分；
    同一份名单连续准备两次仍复用缓存。"""
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    _add_project(services, tmp_path, "SAMPLE")
    _write_rating(services.configuration_service.current_project)
    real_load_state = project_context_module.RatingService.load_state
    loaded_columns: list[list[str]] = []

    def counting_load_state(self, subjects):
        loaded_columns.append([str(column) for column in subjects.columns])
        return real_load_state(self, subjects)

    monkeypatch.setattr(
        project_context_module.RatingService,
        "load_state",
        counting_load_state,
    )
    context = services.project_context_service

    services.configuration_service.replace_subjects(before)
    context.snapshot()
    context.snapshot()
    services.configuration_service.replace_subjects(after)
    context.snapshot()

    assert loaded_columns == [["easyqcid", "app_col"], ["easyqcid", "age"]]


def test_user_refresh_rereads_the_open_project_from_disk(tmp_path) -> None:
    """R-7：用户点的“刷新项目”从磁盘重读当前项目。应用开着时 ``modules/`` 被外部
    改过（删一个、加一个）、常量被手改：刷新后的快照与服务层是同一份磁盘内容；
    ``prepare_initial`` 仍按原来的约定用内存里的设置。"""
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    _add_project(services, tmp_path, "SAMPLE", second_module=True)
    services.configuration_service.add_constant("SITE", "A")
    context = services.project_context_service
    loaded = context.open_initial()
    assert [module.name for module in loaded.modules] == ["AnatQC", "FuncQC"]
    assert loaded.constants == {"SITE": "A"}

    _module_file(loaded.project_path, "FuncQC").unlink()
    _add_module_file_by_hand(loaded.project_path, "ExtraQC", "Extra label")
    settings_path = loaded.project_path / "settings_SAMPLE.json"
    raw_settings = json.loads(settings_path.read_text(encoding="utf-8"))
    raw_settings.setdefault("constants", {})["SITE"] = "B"
    settings_path.write_text(
        json.dumps(raw_settings, ensure_ascii=False),
        encoding="utf-8",
    )

    in_memory = context.prepare_initial()
    assert [module.name for module in in_memory.modules] == ["AnatQC", "FuncQC"]
    assert in_memory.constants == {"SITE": "A"}

    refreshed = context.activate(context.prepare_refresh())

    assert [module.name for module in refreshed.modules] == ["AnatQC", "ExtraQC"]
    assert refreshed.constants == {"SITE": "B"}
    assert refreshed.missing_modules == ("FuncQC",)
    assert refreshed.load_warnings == (
        f"模块文件不见了：FuncQC（{loaded.project_path / 'modules'}）。",
    )
    service_modules = sorted(
        module.name for module in services.project_service.get_modules().values()
    )
    assert service_modules == ["AnatQC", "ExtraQC"]
    assert dict(services.project_service.settings["constants"]) == {"SITE": "B"}


def test_user_refresh_without_an_open_project_prepares_the_last_one(tmp_path) -> None:
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    _add_project(services, tmp_path, "SAMPLE")
    reopened = build_app_services(registry)

    prepared = reopened.project_context_service.prepare_refresh()

    assert reopened.project_service.current_project is None
    assert [module.name for module in prepared.modules] == ["AnatQC"]


def test_load_reports_module_files_that_vanished_without_blocking(tmp_path) -> None:
    """R-8：``modules/`` 里的模块文件被删光、目录还在。项目照常加载、0 个模块，
    快照带着一条提示：是哪几个模块、目录在哪里。"""
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    project = _add_project(services, tmp_path, "SAMPLE", second_module=True)
    modules_dir = project.path / "modules"
    for module_file in modules_dir.glob("*.json"):
        module_file.unlink()
    reopened = build_app_services(registry)

    snapshot = reopened.project_context_service.open_initial()

    assert snapshot.modules == ()
    assert snapshot.load_warnings == (
        f"模块文件不见了：AnatQC、FuncQC（{modules_dir}）。",
    )


def test_load_reports_nothing_for_an_intact_or_a_module_less_project(tmp_path) -> None:
    """R-8：模块齐全的项目、本来就没有模块的新项目，都没有提示。"""
    registry = tmp_path / "projects.json"
    services = build_app_services(registry)
    _add_project(services, tmp_path, "INTACT")
    services.configuration_service.create_project("FRESH", tmp_path)
    context = services.project_context_service

    assert context.open_initial().load_warnings == ()
    assert context.load_project("INTACT").load_warnings == ()


def _association_project(tmp_path):
    """A project whose rule copies one run's score onto its anatomical row.

    ``restscore`` is the score of ``S01_rest01`` on ``S01_anat`` and is empty
    on every other entry. ``RestQC`` is the module the score comes from and
    ``LinkQC`` the one whose command reads it.
    """
    services = build_app_services(tmp_path / "projects.json")
    configuration = services.configuration_service
    configuration.create_project("LINKED", tmp_path)
    configuration.replace_subjects(
        pd.DataFrame(
            {
                "easyqcid": ["S01_anat", "S01_rest01", "S01_rest02"],
                "kind": ["anat", "func", "func"],
                "group": ["01", "01", "01"],
                "image": ["/synthetic/anat", "/synthetic/rest01", "/synthetic/rest02"],
            }
        )
    )
    configuration.save_module(_module_payload(name="RestQC"), original_name="example")
    context = services.project_context_service.open_initial()
    for identity, score in (
        ("S01_anat", "Poor"),
        ("S01_rest01", "Good"),
        ("S01_rest02", "Fair"),
    ):
        workflow = services.project_context_service.create_qc_workflow(
            context,
            module_name="RestQC",
            initial_easyqcid=identity,
        )
        workflow.set_score("1", score)
        workflow.save()
    linked = _module_payload(name="LinkQC")
    linked["code"] = "echo {restscore}"
    configuration.add_module("LinkQC", "Linked QC")
    configuration.save_module(linked, original_name="LinkQC")
    configuration.save_result_associations(
        [
            dict(
                rule_id="rest_to_anat",
                name="Rest scores",
                source_module="RestQC",
                source_rater="rater1",
                source_key="group",
                target_key="group",
                fields=[["score1", "restscore"]],
                source_filter=filter_expression_to_json_object(
                    _filter_expression("easyqcid", "==", "S01_rest01")
                ),
                target_filter=filter_expression_to_json_object(
                    _filter_expression("kind", "==", "anat")
                ),
            )
        ],
        notify=False,
    )
    return services


def test_snapshot_keeps_the_list_and_carries_associated_columns_beside_it(
    tmp_path,
) -> None:
    services = _association_project(tmp_path)
    snapshot = services.project_context_service.snapshot()

    assert "restscore" not in snapshot.subjects
    assert snapshot.association_columns == ("restscore",)
    assert snapshot.module_table.columns.tolist() == [
        *snapshot.subjects.columns.tolist(),
        "restscore",
    ]
    values = snapshot.association_values
    assert list(values.columns) == ["restscore"]
    assert values.index.name == "easyqcid"
    assert values.loc["S01_anat", "restscore"] == "Good"
    assert pd.isna(values.loc["S01_rest01", "restscore"])
    assert pd.isna(values.loc["S01_rest02", "restscore"])


def test_project_without_rules_reads_the_list_itself_and_joins_nothing(
    tmp_path,
    monkeypatch,
) -> None:
    services = build_app_services(tmp_path / "projects.json")
    _add_project(services, tmp_path, "SAMPLE")
    joins: list[pd.DataFrame] = []
    original = project_context_module.module_variable_table

    def counted(subjects, values):
        joins.append(values)
        return original(subjects, values)

    monkeypatch.setattr(project_context_module, "module_variable_table", counted)
    snapshot = services.project_context_service.snapshot()

    assert snapshot.association_columns == ()
    assert snapshot.module_table is snapshot.subjects
    assert snapshot.association_values.empty
    assert joins == [None]  # asked once, with no columns to join
    assert services.project_context_service.resolve_module_queue(
        snapshot,
        "AnatQC",
    ) == ("SUB001", "SUB002", "SUB003")


def test_associated_columns_are_joined_once_per_snapshot_however_many_modules_read_them(
    tmp_path,
    monkeypatch,
) -> None:
    services = _association_project(tmp_path)
    context = services.project_context_service
    joins: list[pd.DataFrame] = []
    original = project_context_module.module_variable_table

    def counted(subjects, values):
        joins.append(values)
        return original(subjects, values)

    monkeypatch.setattr(project_context_module, "module_variable_table", counted)
    snapshot = context.snapshot()
    assert len(joins) == 1
    for name in ("RestQC", "LinkQC"):
        context.resolve_module_queue(snapshot, name)
    context.create_qc_workflow(
        snapshot,
        module_name="LinkQC",
        initial_easyqcid="S01_anat",
    )
    context.qc_row_context(snapshot, "S01_anat")
    assert len(joins) == 1


def test_module_filters_and_module_code_read_associated_columns(tmp_path) -> None:
    from core.qc_workflow_service import QcEmptyValueError

    services = _association_project(tmp_path)
    context = services.project_context_service
    snapshot = context.snapshot()

    # The rule is saved against the module table: the list plus the column.
    assert services.configuration_service.save_module_filter(
        "LinkQC",
        _filter_expression("restscore", "==", "Good"),
        filter_subjects=snapshot.module_table,
    ) == ("S01_anat",)
    snapshot = context.snapshot()

    assert context.resolve_module_queue(snapshot, "LinkQC") == ("S01_anat",)
    workflow = context.create_qc_workflow(
        snapshot,
        module_name="LinkQC",
        initial_easyqcid="S01_anat",
    )
    assert workflow.subject_ids == ("S01_anat",)
    assert workflow.viewer_plan().commands == {0: "echo Good"}

    def enabled_for(identity: str) -> dict[str, bool]:
        row = context.qc_row_context(snapshot, identity)
        return {entry.module_name: entry.enabled for entry in row.modules}

    # The same rule decides which rows offer the module in their menu.
    assert enabled_for("S01_anat") == {"RestQC": True, "LinkQC": True}
    assert enabled_for("S01_rest01") == {"RestQC": True, "LinkQC": False}

    # A saved record of the module opens on the same values.
    workflow.set_score("1", "Good")
    workflow.save()
    snapshot = context.snapshot()
    record = context.create_qc_record_workflow(
        snapshot,
        easyqcid="S01_anat",
        module_name="LinkQC",
        rater="rater1",
    )
    assert record.current_easyqcid == "S01_anat"
    assert record.viewer_plan().commands == {0: "echo Good"}

    # An entry the column is empty on: the command names it and does not run.
    run = context.create_qc_workflow(
        snapshot,
        module_name="LinkQC",
        initial_easyqcid="S01_rest01",
        navigation_ids=("S01_rest01",),
    )
    with pytest.raises(QcEmptyValueError) as caught:
        run.viewer_plan()
    assert caught.value.columns == ("restscore",)


def test_snapshot_reports_an_associated_column_named_like_a_constant(tmp_path):
    """关联列和常量重名在项目加载时就提示，不要等到启动质控时才出错；项目照常打开，
    常量照常可用，这一个关联列不显示（模块代码里同一个名字不能有两个值）。"""
    services = _association_project(tmp_path)
    services.configuration_service.add_constant("restscore", "1")

    snapshot = services.project_context_service.snapshot()

    assert "restscore" not in snapshot.association_columns
    assert "restscore" not in snapshot.module_table.columns
    assert any("restscore" in notice and "重名" in notice for notice in snapshot.load_warnings)
