"""A project whose files were partly deleted opens, says what is gone, and loses nothing more."""

from __future__ import annotations

import json
import shutil

import pandas as pd
import pytest

from core.app_services import build_app_services
from models.qcmodule import QCModule


ITEMS = pd.DataFrame({"easyqcid": ["S1", "S2"], "path": ["/data/1", "/data/2"]})


def _module(name: str) -> QCModule:
    return QCModule.from_legacy_dict(
        {
            "name": name, "label": name, "rater": "rater1", "easyqcid": None, "watch_mode": False,
            "tags": {"1": {"label": "review", "value": False}},
            "scores": {"1": {"label": "quality", "num": "0-3", "num_": "0,1,2,3", "value": None}},
            "code": f"viewer_{name} $path", "interper": "shell", "control": True,
            "select_filter": None, "qc_filter": None, "showing": True, "code_exe": None,
            "time": None, "notes": None, "button": {},
        }
    )


@pytest.fixture
def project(tmp_path):
    """Two modules, a constant, a list, and one rating of module ``anat``."""

    services = build_app_services(tmp_path / "projects.json")
    services.journal_service.author = "rater1"
    configuration = services.configuration_service
    made = configuration.create_project("DEMO", tmp_path)
    for module in configuration.modules():
        configuration.remove_module(module.name)
    configuration.create_module(_module("anat"))
    configuration.create_module(_module("func"))
    configuration.add_constant("data_dir", "/data")
    configuration.replace_subjects(ITEMS)
    context = services.project_context_service
    workflow = context.create_qc_workflow(
        context.snapshot(), module_name="anat", initial_easyqcid="S1"
    )
    workflow.set_score("1", "2")
    workflow.save()
    workflow.close()
    return made


def _reopen(project):
    services = build_app_services(project.path.parent / "projects.json")
    services.journal_service.author = "rater1"
    return services, services.project_context_service.open_initial()


def _names(snapshot) -> list[str]:
    return [module.name for module in snapshot.modules]


def _module_file(project, name):
    for path in (project.path / "modules").glob("*.json"):
        if json.loads(path.read_text(encoding="utf-8"))["module"]["name"] == name:
            return path
    raise AssertionError(name)


@pytest.mark.parametrize(
    "gone",
    ["settings_DEMO.json", "modules", "Table", "Table/easyqc_all.csv",
     "Table/easyqc_all.csv.types.json", "RatingFiles", "journal.json"],
)
def test_the_project_opens_and_can_be_changed_without_any_one_part(project, gone) -> None:
    target = project.path / gone
    shutil.rmtree(target) if target.is_dir() else target.unlink()

    services, snapshot = _reopen(project)

    assert snapshot.project_name == "DEMO"
    services.configuration_service.add_constant("later", "/later")
    services.configuration_service.create_module(_module("later_qc"))
    _, again = _reopen(project)
    assert again.constants["later"] == "/later"
    assert "later_qc" in _names(again)


def test_without_the_settings_file_the_rest_is_there_and_the_notice_says_so(project) -> None:
    project.settings_path.unlink()

    services, snapshot = _reopen(project)

    assert _names(snapshot) == ["anat", "func"]
    assert list(snapshot.subjects["easyqcid"]) == ["S1", "S2"]
    assert len(snapshot.ratings) == 1
    assert snapshot.constants == {}
    assert snapshot.missing_modules == ()
    assert len(snapshot.load_warnings) == 1
    assert snapshot.load_warnings[0].startswith(f"设置文件不见了：{project.settings_path}。")
    # Opening only reads.
    assert not project.settings_path.exists()
    services.configuration_service.add_constant("data_dir", "/data")
    assert services.project_context_service.snapshot().load_warnings == ()


def test_settings_deleted_while_the_project_is_open_are_written_again(project) -> None:
    services, _ = _reopen(project)
    project.settings_path.unlink()

    context = services.project_context_service
    refreshed = context.activate(context.prepare_refresh())

    assert refreshed.constants == {"data_dir": "/data"}
    assert refreshed.load_warnings[0].startswith("设置文件不见了：")
    services.configuration_service.add_constant("later", "/later")
    _, again = _reopen(project)
    assert again.constants == {"data_dir": "/data", "later": "/later"}
    assert _names(again) == ["anat", "func"]


def test_an_emptied_folder_is_refused_and_stays_empty(project) -> None:
    for path in list(project.path.iterdir()):
        shutil.rmtree(path) if path.is_dir() else path.unlink()

    with pytest.raises(FileNotFoundError, match="磁盘没有挂上"):
        _reopen(project)

    assert list(project.path.iterdir()) == []


@pytest.mark.parametrize("whole_folder", [True, False])
def test_modules_are_restored_from_the_settings_with_their_ratings(project, whole_folder) -> None:
    before = {
        module["name"]: module
        for module in json.loads(project.settings_path.read_text(encoding="utf-8"))["qcmodule"].values()
    }
    if whole_folder:
        shutil.rmtree(project.path / "modules")
    else:
        _module_file(project, "anat").unlink()

    services, snapshot = _reopen(project)
    missing = ("anat", "func") if whole_folder else ("anat",)
    assert snapshot.missing_modules == missing
    assert snapshot.load_warnings == (
        f"模块文件不见了：{'、'.join(missing)}（{project.path / 'modules'}）。",
    )

    services.configuration_service.settle_missing_modules(restore=True)

    again_services, again = _reopen(project)
    assert _names(again) == ["anat", "func"]
    assert again.missing_modules == () and again.load_warnings == ()
    assert {module.name: module.to_legacy_dict() for module in again.modules} == before
    # The name is reserved by the ratings, and they still belong to it.
    workflow = again_services.project_context_service.create_qc_workflow(
        again, module_name="anat", initial_easyqcid="S1"
    )
    assert workflow.current_module.scores["1"].value == "2"
    workflow.close()


def test_modules_taken_off_are_not_asked_about_again_and_stay_in_the_journal(project) -> None:
    _module_file(project, "anat").unlink()
    services, _ = _reopen(project)

    services.configuration_service.settle_missing_modules(restore=False)

    _, again = _reopen(project)
    assert _names(again) == ["func"]
    assert again.missing_modules == () and again.load_warnings == ()
    assert len(again.ratings) == 1
    journal = (project.path / "journal.json").read_text(encoding="utf-8")
    assert "viewer_anat $path" in journal


def test_a_module_added_by_another_window_is_not_reported_as_missing(project) -> None:
    mine, _ = _reopen(project)
    other, _ = _reopen(project)
    other.configuration_service.create_module(_module("added"))

    snapshot = mine.project_context_service.snapshot()

    assert snapshot.missing_modules == ()
    assert snapshot.load_warnings == ()


def test_a_missing_list_is_named_and_an_import_finds_the_ratings_again(project) -> None:
    list_file = project.path / "Table" / "easyqc_all.csv"
    shutil.rmtree(list_file.parent)

    services, snapshot = _reopen(project)
    assert snapshot.missing_list_notice.startswith(f"质控总名单的文件不见了：{list_file}。")
    assert snapshot.load_warnings == (snapshot.missing_list_notice,)

    services.configuration_service.replace_subjects(ITEMS)

    _, again = _reopen(project)
    assert again.missing_list_notice == "" and again.load_warnings == ()
    table = again.table_view_service.source_frame().set_index("easyqcid")
    assert table.loc["S1", "anat.rater1.score1"] == "2"


def test_a_new_project_without_a_list_has_nothing_missing(tmp_path) -> None:
    services = build_app_services(tmp_path / "projects.json")
    services.configuration_service.create_project("NEW", tmp_path)

    snapshot = services.project_context_service.snapshot()

    assert snapshot.missing_list_notice == ""
    assert snapshot.load_warnings == ()


@pytest.mark.parametrize(
    "change",
    [
        lambda configuration: configuration.add_constant("later", "/later"),
        lambda configuration: configuration.create_module(_module("later_qc")),
        lambda configuration: configuration.add_module("later_qc", "later"),
    ],
    ids=["constant", "new-module", "add-module"],
)
def test_a_save_does_not_wipe_the_last_copy_of_a_module_deleted_meanwhile(project, change) -> None:
    services, _ = _reopen(project)
    for path in (project.path / "modules").glob("*.json"):
        path.unlink()

    with pytest.raises(ValueError, match="刷新项目"):
        change(services.configuration_service)

    context = services.project_context_service
    refreshed = context.activate(context.prepare_refresh())
    assert refreshed.missing_modules == ("anat", "func")
    services.configuration_service.settle_missing_modules(restore=True)
    assert _names(context.snapshot()) == ["anat", "func"]
