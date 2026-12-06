"""Project cloning: options, preview, atomic publication and source safety."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from core.project_clone_service import (
    ProjectCloneError,
    ProjectCloneOptions,
    ProjectCloneService,
)
from core.project_service import ProjectService
from core.table_service import TableService

FILTER = {
    "schema_version": 1,
    "group_join": "all",
    "groups": [
        {
            "group_id": "group-1",
            "join": "all",
            "conditions": [
                {
                    "column": "site",
                    "operator": "==",
                    "value": "A",
                    "condition_id": "filter-1",
                    "enabled": True,
                }
            ],
        }
    ],
}


def _tree_digest(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture()
def source(tmp_path):
    service = ProjectService(tmp_path / "projects.json")
    project = service.create("SRC", tmp_path / "data")
    service.set_constant("subjects_dir", str(tmp_path / "data"))
    service.set_constant("missing_dir", "/definitely/not/here/xyz")
    service.add_module("Anat", "Anatomy")
    service.update_module("Anat", rater="rater1")
    # Module filters are written by the configuration flow; set one directly.
    for module in service._settings["qcmodule"].values():
        if module["name"] == "Anat":
            module["qc_filter"] = FILTER
    service.add_module("Rest", "Resting")
    service.update_module("Rest", rater="rater2")
    service.save()
    frame = pd.DataFrame(
        {
            "easyqcid": ["S01_01", "S02_01"],
            "site": ["A", "B"],
            "scan": ["02", "007"],
        }
    )
    TableService().save_table(project, "easyqc_all", frame)
    TableService().save_table(project, "easyqc_extra", frame.iloc[:1])
    rating = project.rating_dir / "Anat" / "rater1"
    rating.mkdir(parents=True)
    (rating / "Anat-rater1-S01_01.json").write_text("{}", encoding="utf-8")
    return service, project


def _module_ids(service, *names):
    summary = ProjectCloneService(service).inspect("SRC")
    by_name = {module.name: module.module_id for module in summary.modules}
    return tuple(by_name[name] for name in names)


def _options(service, tmp_path, **overrides):
    summary = ProjectCloneService(service).inspect("SRC")
    values = dict(
        new_name="COPY",
        location=tmp_path / "data",
        constants=dict(summary.constants),
        module_ids=tuple(module.module_id for module in summary.modules),
    )
    values.update(overrides)
    return ProjectCloneOptions(**values)


def test_inspect_summarizes_constants_modules_tables_and_ratings(source):
    service, project = source
    summary = ProjectCloneService(service).inspect("SRC")

    assert summary.project_path == project.path
    assert set(summary.constants) == {"subjects_dir", "missing_dir"}
    names = [module.name for module in summary.modules]
    assert "Anat" in names and "Rest" in names
    anat = next(module for module in summary.modules if module.name == "Anat")
    assert anat.filter_columns == ("site",)
    assert anat.rating_files == 1
    assert summary.master_list.columns == ("easyqcid", "site", "scan")
    assert [table.file_name for table in summary.other_tables] == ["easyqc_extra.csv"]


def test_full_clone_copies_selected_content_and_leaves_source_untouched(
    source,
    tmp_path,
):
    service, project = source
    before = _tree_digest(project.path)
    registry_before = json.loads(service.registry_path.read_text(encoding="utf-8"))
    clone = ProjectCloneService(service)
    options = _options(
        service,
        tmp_path,
        constants={"subjects_dir": "/new/data/root"},
        other_tables=("easyqc_extra.csv",),
        copy_ratings=True,
    )

    created = clone.clone("SRC", options)

    assert created.path == tmp_path / "data" / "easyqc_COPY"
    assert _tree_digest(project.path) == before
    assert service.registry.projects["COPY"].path == created.path
    assert service.registry.last_project == registry_before["last_project"]
    assert not list((tmp_path / "data").glob(".easyqc_clone_*"))

    reloaded = ProjectService(service.registry_path)
    reloaded.load("COPY")
    assert reloaded.constants() == {"subjects_dir": "/new/data/root"}
    copied_modules = {module.name: module for module in reloaded.get_modules().values()}
    assert copied_modules["Anat"].rater == "rater1"
    assert copied_modules["Anat"].qc_filter == FILTER
    source_ids = set(_module_ids(service, "Anat", "Rest"))
    new_ids = {path.stem for path in (created.path / "modules").glob("*.json")}
    assert new_ids and not (new_ids & source_ids)

    table = TableService().load_table(created, "easyqc_all")
    assert list(table["scan"]) == ["02", "007"]
    assert (created.path / "Table" / "easyqc_extra.csv").is_file()
    assert (created.path / "RatingFiles" / "Anat" / "rater1" / "Anat-rater1-S01_01.json").is_file()


def test_structure_only_master_list_keeps_columns_and_types(source, tmp_path):
    service, _project = source
    created = ProjectCloneService(service).clone(
        "SRC",
        _options(service, tmp_path, master_list="structure"),
    )
    table = TableService().load_table(created, "easyqc_all")
    assert list(table.columns) == ["easyqcid", "site", "scan"]
    assert len(table) == 0
    assert (created.path / "Table" / "easyqc_all.csv.types.json").is_file()
    assert not (created.path / "RatingFiles" / "Anat").exists()


def test_module_subset_without_raters_filters_or_list(source, tmp_path):
    service, _project = source
    created = ProjectCloneService(service).clone(
        "SRC",
        _options(
            service,
            tmp_path,
            module_ids=_module_ids(service, "Anat"),
            keep_raters=False,
            keep_module_filters=False,
            master_list="none",
            copy_other_settings=False,
        ),
    )
    reloaded = ProjectService(service.registry_path)
    reloaded.load("COPY")
    modules = list(reloaded.get_modules().values())
    assert [module.name for module in modules] == ["Anat"]
    assert modules[0].rater is None
    assert modules[0].qc_filter is None
    assert not (created.path / "Table" / "easyqc_all.csv").exists()
    settings = json.loads(created.settings_path.read_text(encoding="utf-8"))
    assert settings["variables"] == {}
    assert settings["select_filter"] is None


def test_plan_reports_errors_and_warnings_without_writing(source, tmp_path):
    service, project = source
    clone = ProjectCloneService(service)
    occupied = tmp_path / "data" / "easyqc_BUSY"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("x", encoding="utf-8")

    def codes(issues):
        return [issue.code for issue in issues]

    assert "name_invalid" in codes(
        clone.plan("SRC", _options(service, tmp_path, new_name="bad name")).errors
    )
    assert "name_exists" in codes(
        clone.plan("SRC", _options(service, tmp_path, new_name="SRC")).errors
    )
    assert "target_not_empty" in codes(
        clone.plan("SRC", _options(service, tmp_path, new_name="BUSY")).errors
    )
    assert "location_missing" in codes(
        clone.plan("SRC", _options(service, tmp_path, location=tmp_path / "nope")).errors
    )

    plan = clone.plan("SRC", _options(service, tmp_path, master_list="none"))
    assert plan.can_clone
    warning_codes = codes(plan.warnings)
    assert "filter_columns_missing" in warning_codes
    assert "constant_path_missing" in warning_codes
    assert not (tmp_path / "data" / "easyqc_COPY").exists()

    with pytest.raises(ProjectCloneError) as error:
        clone.clone("SRC", _options(service, tmp_path, new_name="BUSY"))
    assert error.value.issues[0].code == "target_not_empty"
    assert (occupied / "keep.txt").read_text(encoding="utf-8") == "x"


def test_failed_assembly_leaves_no_project_and_no_registration(
    source,
    tmp_path,
    monkeypatch,
):
    service, _project = source
    clone = ProjectCloneService(service)

    def broken_save(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("core.project_clone_service.FileUtils.safe_json_save", broken_save)
    with pytest.raises(OSError):
        clone.clone("SRC", _options(service, tmp_path))

    assert "COPY" not in service.registry.projects
    assert not (tmp_path / "data" / "easyqc_COPY").exists()
    assert not list((tmp_path / "data").glob(".easyqc_clone_*"))


def test_failed_registration_removes_published_clone(source, tmp_path, monkeypatch):
    service, _project = source
    clone = ProjectCloneService(service)
    registry_before = service.registry_path.read_bytes()

    def broken_registry():
        raise OSError("registry is read-only")

    monkeypatch.setattr(service, "_save_registry", broken_registry)
    with pytest.raises(OSError):
        clone.clone("SRC", _options(service, tmp_path))

    assert "COPY" not in service.registry.projects
    assert service.registry_path.read_bytes() == registry_before
    assert not (tmp_path / "data" / "easyqc_COPY").exists()


def test_clone_into_existing_empty_directory(source, tmp_path):
    service, _project = source
    (tmp_path / "data" / "easyqc_COPY").mkdir()
    created = ProjectCloneService(service).clone("SRC", _options(service, tmp_path))
    assert created.settings_path.is_file()
