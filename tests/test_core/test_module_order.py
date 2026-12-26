"""The order in which a module's QC list is gone through."""

from __future__ import annotations

import hashlib
import json
from collections import Counter

import pandas as pd
import pytest

from core.app_services import build_app_services
from core.configuration_service import ConfigurationError
from core.journal_text import module_items
from core.module_filter import resolve_module_filter_identities
from core.module_order import ModuleOrder, module_order, new_seed, shuffled
from core.project_clone_service import ProjectCloneOptions, ProjectCloneService
from core.project_context_service import ProjectContextError
from models.qcmodule import QCModule
from models.table_view_state import FilterCondition, FilterExpression, FilterGroup, SortRule


def _list() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["s1", "s2", "s3", "s4", "s5", "s6"],
            "site": ["B", "A", "B", "A", "B", "A"],
            "age": [30, 20, 25, None, 25, 9],
        }
    )


def _site(value: str) -> FilterExpression:
    return FilterExpression(
        groups=(FilterGroup("g1", "all", (FilterCondition("site", "==", value, "c1"),)),)
    )


def _project(tmp_path, *modules: str):
    services = build_app_services(tmp_path / "projects.json")
    config = services.configuration_service
    config.create_project("P", tmp_path / "work")
    config.replace_subjects(_list())
    for name in modules:
        config.add_module(name, name)
    return services, config


def _stored(config, name: str):
    return next(module.qc_order for module in config.modules() if module.name == name)


def _queue(services, name: str) -> tuple[str, ...]:
    context = services.project_context_service
    return context.resolve_module_queue(context.load_project("P"), name)


def test_random_order_depends_on_nothing_but_the_number_and_the_entry() -> None:
    names = [f"sub-{number:03d}" for number in range(200)]
    first = shuffled(names, 482913)
    assert sorted(first) == names and list(first) != names
    # Worked out independently: also another version has to give this order.
    assert list(first) == sorted(
        names, key=lambda name: hashlib.sha256(b"482913:" + name.encode()).hexdigest()
    )
    assert shuffled(reversed(names), 482913) == first
    assert shuffled(names, 482914) != first

    # Entries added or taken out later leave the others in their order.
    more = shuffled([*names, "new-1", "new-2"], 482913)
    assert [name for name in more if not name.startswith("new")] == list(first)
    assert shuffled(names[:50], 482913) == tuple(n for n in first if n in names[:50])

    # Every entry comes first about equally often (expected 500, sd 21).
    starts = Counter(shuffled("abcd", seed)[0] for seed in range(2000))
    assert set(starts) == set("abcd")
    assert all(400 < count < 600 for count in starts.values())
    assert all(100_000 <= new_seed() < 1_000_000 for _ in range(100))


def test_stored_form_and_files_without_an_order() -> None:
    plain = QCModule("M", "M").to_legacy_dict()
    assert "qc_order" not in plain
    assert module_order(plain) == ModuleOrder()
    for order in (
        ModuleOrder("random", seed=482913),
        ModuleOrder("columns", (SortRule("site"), SortRule("", False, "ABS([age] - 25)"))),
    ):
        module = QCModule("M", "M", qc_order=order.to_json_object())
        payload = json.loads(json.dumps(module.to_legacy_dict()))
        assert module_order(QCModule.from_legacy_dict(payload).to_legacy_dict()) == order
    for damaged in (
        "random", {"mode": "random", "seed": 1}, {"schema_version": 1, "mode": "other"},
        {"schema_version": 1, "mode": "random"}, {"schema_version": 1, "mode": "columns"},
        {"schema_version": 1, "mode": "columns", "sort_rules": []},
        {"schema_version": 1, "mode": "random", "seed": -1},
    ):
        with pytest.raises(ValueError):
            module_order({"qc_order": damaged})


def test_the_filter_chooses_and_the_order_arranges() -> None:
    table = _list()
    assert resolve_module_filter_identities(table, _site("B")) == ("s1", "s3", "s5")
    by_age = ModuleOrder("columns", (SortRule("age"),))
    # Equal values keep the order of the list, empty ones come last.
    assert resolve_module_filter_identities(table, FilterExpression(), by_age) == (
        "s6", "s2", "s3", "s5", "s1", "s4"
    )
    down = ModuleOrder("columns", (SortRule("site"), SortRule("age", False)))
    assert resolve_module_filter_identities(table, FilterExpression(), down) == (
        "s2", "s6", "s4", "s1", "s3", "s5"
    )
    formula = ModuleOrder("columns", (SortRule("", True, "ABS([age] - 26)"),))
    assert resolve_module_filter_identities(table, _site("B"), formula) == ("s3", "s5", "s1")
    random = ModuleOrder("random", seed=7)
    assert resolve_module_filter_identities(table, _site("B"), random) == shuffled(
        ("s1", "s3", "s5"), 7
    )


def test_qc_goes_through_the_saved_order(tmp_path) -> None:
    services, config = _project(tmp_path, "Anat", "Func")
    config.save_module_filter("Anat", _site("B"))
    assert config.save_module_order("Anat", ModuleOrder("random", seed=11)) == 3
    assert _queue(services, "Anat") == shuffled(("s1", "s3", "s5"), 11)
    assert _queue(services, "Func") == ("s1", "s2", "s3", "s4", "s5", "s6")

    context = services.project_context_service
    snapshot = context.load_project("P")
    workflow = context.create_qc_workflow(
        snapshot, module_name="Anat", initial_easyqcid="s1", rater_override="r1"
    )
    assert tuple(workflow.subject_ids) == shuffled(("s1", "s3", "s5"), 11)

    # Another start of the program, and the same list plus an entry.
    config.replace_subjects(
        pd.concat([_list(), pd.DataFrame({"easyqcid": ["s7"], "site": ["B"], "age": [1]})])
    )
    again = build_app_services(tmp_path / "projects.json")
    queue = _queue(again, "Anat")
    assert tuple(name for name in queue if name != "s7") == shuffled(("s1", "s3", "s5"), 11)
    assert set(queue) == {"s1", "s3", "s5", "s7"}

    # Back to the list: nothing of it stays in the file.
    config.save_module_order("Anat", ModuleOrder())
    assert _queue(services, "Anat") == ("s1", "s3", "s5", "s7")
    settings = json.loads(next((tmp_path / "work").rglob("settings_*.json")).read_text("utf-8"))
    assert "qc_order" not in json.dumps(settings)


def test_an_order_that_cannot_be_used_is_refused_and_reported(tmp_path) -> None:
    services, config = _project(tmp_path, "Anat")
    for rules in ((SortRule("gone"),), (SortRule("", True, "[age] +"),)):
        with pytest.raises(ConfigurationError):
            config.save_module_order("Anat", ModuleOrder("columns", rules))
    assert _stored(config, "Anat") is None
    with pytest.raises(ConfigurationError, match="Other"):
        config.save_module_order("Other", ModuleOrder("random", seed=1))

    config.save_module_order("Anat", ModuleOrder("columns", (SortRule("age"),)))
    config.replace_subjects(_list().drop(columns="age"))
    with pytest.raises(ProjectContextError, match="age"):
        _queue(services, "Anat")


def test_the_journal_names_the_order() -> None:
    def text(order: ModuleOrder) -> str:
        payload = QCModule("M", "M", qc_order=order.to_json_object()).to_legacy_dict()
        items = [item for item in module_items(payload) if "order" in item.key]
        assert len(items) == 1
        return items[0].text

    assert text(ModuleOrder()) == ""
    assert text(ModuleOrder("random", seed=482913)) == "random (seed 482913)"
    assert text(
        ModuleOrder("columns", (SortRule("site"), SortRule("", False, "ABS([age])")))
    ) == "[site] ascending, ABS([age]) descending"


@pytest.mark.parametrize("keep", (True, False))
def test_a_cloned_project_keeps_the_order_with_the_filter(tmp_path, keep) -> None:
    services, config = _project(tmp_path, "Anat")
    config.save_module_order("Anat", ModuleOrder("random", seed=5))
    clone = ProjectCloneService(services.project_service)
    module_ids = tuple(module.module_id for module in clone.inspect("P").modules)
    clone.clone(
        "P",
        ProjectCloneOptions(
            new_name="Q", location=tmp_path, module_ids=module_ids, keep_module_filters=keep
        ),
    )
    config.load_project("Q")
    stored = _stored(config, "Anat")
    assert stored == ({"schema_version": 1, "mode": "random", "seed": 5} if keep else None)


def test_the_order_is_kept_with_a_rating_but_is_no_result_column(tmp_path) -> None:
    services, config = _project(tmp_path, "Anat")
    config.save_module_order("Anat", ModuleOrder("random", seed=5))
    context = services.project_context_service
    workflow = context.create_qc_workflow(
        context.load_project("P"), module_name="Anat", initial_easyqcid="s1", rater_override="r1"
    )
    workflow.set_notes("seen")
    workflow.save()
    stored = json.loads(next((tmp_path / "work").rglob("RatingFiles/**/*.json")).read_text("utf-8"))
    assert stored["qc_order"]["seed"] == 5
    snapshot = context.load_project("P")
    for service in (snapshot.table_view_service, snapshot.long_results_table_view_service):
        assert not [column for column in service.profiles if "qc_order" in column.name]
