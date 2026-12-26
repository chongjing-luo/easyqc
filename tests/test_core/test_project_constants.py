"""Constants built on each other, from the settings to the command that runs."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import pytest

from core.app_services import build_app_services
from core.configuration_service import ConfigurationError
from core.list_generator import ListGeneratorScript
from core.project_clone_service import ProjectCloneOptions, ProjectCloneService
from core.qc_workflow_service import render_viewer_commands
from models.qcmodule import QCModule


@pytest.fixture
def services(tmp_path: Path):
    built = build_app_services(tmp_path / "state" / "projects.json")
    configuration = built.configuration_service
    configuration.create_project("ISYB", tmp_path)
    configuration.replace_subjects(
        pd.DataFrame({"easyqcid": ["A"], "subses": ["001"], "odd": ["{data_dir}"]})
    )
    configuration.add_constant("data_dir", "{project_dir}/../data")
    configuration.add_constant("subjects_dir", "{data_dir}/SUBJECTS_DIR")
    return built


def _settings(services) -> dict:
    project = services.configuration_service.current_project
    return json.loads(project.settings_path.read_text(encoding="utf-8"))["constants"]


def test_commands_get_the_values_and_the_settings_keep_the_text(services, tmp_path):
    data = str(tmp_path / "data")
    snapshot = services.project_context_service.open_initial()

    assert snapshot.constants == {
        "data_dir": "{project_dir}/../data",
        "subjects_dir": "{data_dir}/SUBJECTS_DIR",
    } == _settings(services)
    assert snapshot.constant_values == {
        "data_dir": data,
        "subjects_dir": os.path.join(data, "SUBJECTS_DIR") if os.sep == "/" else f"{data}/SUBJECTS_DIR",
        "project_dir": str(tmp_path / "easyqc_ISYB"),
    }
    row = snapshot.module_table.iloc[0].to_dict()
    rendered = render_viewer_commands(
        QCModule(name="m", label="m", code="view {subjects_dir}/{subses}/T1.mgz {odd}", interper="direct"),
        row,
        snapshot.constant_values,
        code_executor=services.code_executor,
    )
    # A list value that looks like a placeholder is data and stays as it is.
    assert rendered.commands[0] == f"view {data}/SUBJECTS_DIR/001/T1.mgz {{data_dir}}"


def test_a_moved_project_finds_its_data_again(services, tmp_path):
    configuration = services.configuration_service
    old = configuration.current_project.path
    (tmp_path / "elsewhere").mkdir()
    moved = tmp_path / "elsewhere" / old.name
    old.rename(moved)
    other = build_app_services(tmp_path / "other" / "projects.json").configuration_service
    other.project_service.import_project_from_dir(moved)

    assert other.constant_values()["subjects_dir"] == f"{tmp_path / 'elsewhere' / 'data'}/SUBJECTS_DIR"


@pytest.mark.parametrize("language", ["python", "shell"])
def test_list_code_gets_the_values(services, tmp_path, language):
    code = (
        "df = pd.DataFrame({'easyqcid': [const['subjects_dir']]})"
        if language == "python"
        else "echo {subjects_dir}"
    )
    result = services.configuration_service.draft_from_code(
        ListGeneratorScript(name="x", language=language, code=code)
    )

    assert result.error == ""
    assert result.frame.iloc[0, 0] == f"{tmp_path / 'data'}/SUBJECTS_DIR"


def test_a_circle_is_refused_and_nothing_is_written(services):
    configuration = services.configuration_service
    before = _settings(services)

    with pytest.raises(ConfigurationError, match="data_dir → subjects_dir → data_dir"):
        configuration.update_constant("data_dir", "data_dir", "{subjects_dir}/..")
    with pytest.raises(ConfigurationError, match="new → new"):
        configuration.add_constant("new", "{new}/x")

    assert _settings(services) == before


def test_a_circle_written_by_hand_is_reported_and_the_project_opens(services):
    configuration = services.configuration_service
    path = configuration.current_project.settings_path
    settings = json.loads(path.read_text(encoding="utf-8"))
    settings["constants"]["data_dir"] = "{subjects_dir}/.."
    path.write_text(json.dumps(settings), encoding="utf-8")

    other = build_app_services(configuration.project_service.registry_path)
    snapshot = other.project_context_service.open_initial()

    assert any("成了一圈" in warning for warning in snapshot.load_warnings)
    # The way out stays open.
    other.configuration_service.update_constant("data_dir", "data_dir", "/data")
    assert other.configuration_service.constant_values()["subjects_dir"] == "/data/SUBJECTS_DIR"


def test_the_built_in_name_cannot_be_taken(services):
    configuration = services.configuration_service

    with pytest.raises(ConfigurationError, match="软件自带"):
        configuration.add_constant("project_dir", "/x")
    with pytest.raises(ConfigurationError, match="软件自带"):
        configuration.update_constant("data_dir", "project_dir", "/x")


def test_a_list_column_called_project_dir_is_the_one_meant(services):
    configuration = services.configuration_service
    configuration.replace_subjects(pd.DataFrame({"easyqcid": ["A"], "project_dir": ["/list"]}))

    snapshot = services.project_context_service.open_initial()

    assert "project_dir" not in snapshot.constant_values
    assert snapshot.constant_values["data_dir"].endswith("data")


def test_renaming_follows_into_other_constants_and_keeps_the_order(services):
    configuration = services.configuration_service

    configuration.update_constant("data_dir", "root", "/data")

    assert list(_settings(services).items()) == [
        ("root", "/data"),
        ("subjects_dir", "{root}/SUBJECTS_DIR"),
    ]
    journal = configuration.journal.load(configuration.current_project)
    texts = [entry.text for entry in journal]
    assert any("Renamed: data_dir → root" in text for text in texts)
    assert any("{root}/SUBJECTS_DIR" in text for text in texts)


def test_a_clone_checks_the_paths_as_they_will_be(services, tmp_path):
    clone = ProjectCloneService(services.configuration_service.project_service)
    summary = clone.inspect("ISYB")
    options = ProjectCloneOptions(
        new_name="COPY", location=tmp_path / "new place", constants=dict(summary.constants)
    )
    options.location.mkdir()

    warnings = {
        issue.params["name"]: issue.params["path"]
        for issue in clone.plan("ISYB", options).warnings
        if issue.code == "constant_path_missing"
    }

    assert warnings["data_dir"] == str(tmp_path / "new place" / "data")
