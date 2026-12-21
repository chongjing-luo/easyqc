from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
from uuid import uuid4

import pytest

from core.configuration_service import ConfigurationService
from core.module_repository import ModuleRepository
from core.project_service import (
    PreparedProjectLoad,
    ProjectDiskStateConflictError,
    ProjectService,
    ProjectStateConflictError,
)
from core.table_service import TableService
from models.project import Project
from utils.file_utils import FileUtils


def test_project_service_creates_project_registry_and_default_settings(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")

    project = service.create("SAMPLE", tmp_path)

    assert project.path == tmp_path / "easyqc_SAMPLE"
    assert project.settings_path.exists()
    assert json.loads((tmp_path / "projects.json").read_text(encoding="utf-8")) == {
        "projects": {"SAMPLE": str(tmp_path / "easyqc_SAMPLE")},
        "last_project": "SAMPLE",
    }
    assert service.list_all() == ["SAMPLE"]
    assert service.get_modules()["1"].name == "example"


def test_project_service_loads_existing_project_without_recursion(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    loaded_service = ProjectService(tmp_path / "projects.json")

    project = loaded_service.load("SAMPLE")

    assert project.name == "SAMPLE"
    assert loaded_service.current_project == project
    assert loaded_service.settings["qcmodule"]["1"]["name"] == "example"


def test_project_create_publishes_one_file_per_module(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")

    project = service.create("SAMPLE", tmp_path)

    repository = ModuleRepository(project.path / "modules", scope="project")
    snapshot = repository.snapshot()
    assert snapshot.errors == ()
    assert [record.module.name for record in snapshot.records] == ["example"]
    assert len(list(repository.root.glob("*.json"))) == 1


def test_project_load_rejects_schema_v3_project_without_module_directory(
    tmp_path,
) -> None:
    registry = tmp_path / "projects.json"
    creator = ProjectService(registry)
    project = creator.create("SAMPLE", tmp_path)
    shutil.rmtree(project.path / "modules")
    settings_before = project.settings_path.read_bytes()

    loader = ProjectService(registry)
    with pytest.raises(ValueError, match="缺少模块目录"):
        loader.load("SAMPLE")

    assert loader.current_project is None
    assert project.settings_path.read_bytes() == settings_before
    assert not (project.path / "modules").exists()


class _ProcessDied(BaseException):
    """代替进程死在 ``ModuleRepository._replace_records`` 两次 ``os.replace``
    之间：它不是 ``Exception``，进程内的回滚管不到，备份目录留在原处。"""


def _park_module_catalog(monkeypatch: pytest.MonkeyPatch, service: ProjectService):
    """让一次模块发布停在两次 ``os.replace`` 之间，返回留在项目目录里的备份。"""

    project = service.current_project
    modules = project.path / "modules"
    entries_before = set(project.path.iterdir())
    real_replace = os.replace

    def die_before_publication(source, destination, *args, **kwargs):
        if destination == modules:
            raise _ProcessDied()
        return real_replace(source, destination, *args, **kwargs)

    # 只拦这一次发布；离开 with 之后 os.replace 已经复原。
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", die_before_publication)
        with pytest.raises(_ProcessDied):
            service.save()
    appeared = set(project.path.iterdir()) - entries_before
    assert len(appeared) == 1
    parked = appeared.pop()
    assert parked.name.startswith(".modules.backup.")
    assert parked.is_dir()
    assert not modules.exists()
    return parked


def test_project_load_missing_module_dir_names_parked_backup_and_recovery_steps(
    tmp_path,
    monkeypatch,
) -> None:
    """模块目录不在、旁边有备份：报错要点名备份的完整路径，并写明怎么恢复。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    project = service.create("SAMPLE", tmp_path)
    parked = _park_module_catalog(monkeypatch, service)
    entries_before = sorted(path.name for path in project.path.iterdir())
    backup_bytes_before = {
        path.name: path.read_bytes() for path in parked.iterdir()
    }
    settings_before = project.settings_path.read_bytes()

    loader = ProjectService(registry)
    with pytest.raises(ValueError) as refused:
        loader.load("SAMPLE")

    message = str(refused.value)
    assert message.startswith(f"schema-v3 项目缺少模块目录: {project.path / 'modules'}")
    assert str(parked) in message
    assert f"请先关闭所有 EasyQC 窗口，再把 {parked} 改名为 modules" in message
    # 加载只读：备份还在原处、还叫原来的名字，模块目录也没有被造出来。
    assert loader.current_project is None
    assert sorted(path.name for path in project.path.iterdir()) == entries_before
    assert parked.is_dir()
    assert {
        path.name: path.read_bytes() for path in parked.iterdir()
    } == backup_bytes_before
    assert not (project.path / "modules").exists()
    assert project.settings_path.read_bytes() == settings_before


def test_project_load_missing_module_dir_without_backup_keeps_plain_message(
    tmp_path,
) -> None:
    """没有备份时，报错消息与以前一字不差。"""

    registry = tmp_path / "projects.json"
    project = ProjectService(registry).create("SAMPLE", tmp_path)
    shutil.rmtree(project.path / "modules")

    with pytest.raises(ValueError) as refused:
        ProjectService(registry).load("SAMPLE")

    assert str(refused.value) == (
        f"schema-v3 项目缺少模块目录: {project.path / 'modules'}"
    )


def test_project_load_names_every_parked_backup_beside_missing_module_dir(
    tmp_path,
    monkeypatch,
) -> None:
    """旁边不止一个备份时，每一个都点名。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    service.create("SAMPLE", tmp_path)
    parked = _park_module_catalog(monkeypatch, service)
    second = parked.with_name(f".modules.backup.{uuid4()}")
    shutil.copytree(parked, second)

    with pytest.raises(ValueError) as refused:
        ProjectService(registry).load("SAMPLE")

    message = str(refused.value)
    assert str(parked) in message
    assert str(second) in message
    assert "请先关闭所有 EasyQC 窗口" in message
    assert "改名为 modules" in message
    assert parked.is_dir()
    assert second.is_dir()


def test_project_load_with_parked_backup_beside_module_dir_loads_as_before(
    tmp_path,
    monkeypatch,
) -> None:
    """模块目录在、旁边还留着一个旧备份：照常加载，备份原地不动。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    project = service.create("SAMPLE", tmp_path)
    parked = _park_module_catalog(monkeypatch, service)
    # 模块目录后来又被发布了一次，旧的备份还留在旁边。
    shutil.copytree(parked, project.path / "modules")
    entries_before = sorted(path.name for path in project.path.iterdir())

    loader = ProjectService(registry)
    loaded = loader.load("SAMPLE")

    assert loaded.path == project.path
    assert [module.name for module in loader.get_modules().values()] == ["example"]
    assert sorted(path.name for path in project.path.iterdir()) == entries_before
    assert parked.is_dir()


def test_project_load_keeps_plain_message_when_module_dir_path_is_not_a_directory(
    tmp_path,
    monkeypatch,
) -> None:
    """模块目录的位置上是个文件时不提示恢复：改名会把那个文件盖掉。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    project = service.create("SAMPLE", tmp_path)
    _park_module_catalog(monkeypatch, service)
    (project.path / "modules").write_text("not a directory", encoding="utf-8")

    with pytest.raises(ValueError) as refused:
        ProjectService(registry).load("SAMPLE")

    assert str(refused.value) == (
        f"schema-v3 项目缺少模块目录: {project.path / 'modules'}"
    )
    assert (project.path / "modules").read_text(encoding="utf-8") == "not a directory"


@pytest.mark.parametrize(
    "taken_away",
    [
        pytest.param("interrupted-publication", id="backup-left-behind"),
        pytest.param("removed", id="no-backup"),
    ],
)
def test_commit_load_refuses_module_dir_taken_away_after_prepare(
    tmp_path,
    monkeypatch,
    taken_away,
) -> None:
    """prepare 时模块目录还在、commit 时不在了：不能当成零模块接受。"""

    registry = tmp_path / "projects.json"
    writer = ProjectService(registry)
    project = writer.create("SAMPLE", tmp_path)
    loader = ProjectService(registry)
    prepared = loader.prepare_load("SAMPLE")
    assert [m["name"] for m in prepared.settings["qcmodule"].values()] == ["example"]

    if taken_away == "interrupted-publication":
        parked = _park_module_catalog(monkeypatch, writer)
    else:
        shutil.rmtree(project.path / "modules")
    entries_before = sorted(path.name for path in project.path.iterdir())
    settings_before = project.settings_path.read_bytes()

    with pytest.raises(ValueError) as refused:
        loader.commit_load(prepared)

    message = str(refused.value)
    assert message.startswith(f"schema-v3 项目缺少模块目录: {project.path / 'modules'}")
    if taken_away == "interrupted-publication":
        assert str(parked) in message
        assert f"请先关闭所有 EasyQC 窗口，再把 {parked} 改名为 modules" in message
    else:
        assert message == f"schema-v3 项目缺少模块目录: {project.path / 'modules'}"
    # 没有接受空记录：当前项目没有切换，之后的保存写不出空的 modules/。
    assert loader.current_project is None
    loader.save()
    assert not (project.path / "modules").exists()
    assert sorted(path.name for path in project.path.iterdir()) == entries_before
    assert project.settings_path.read_bytes() == settings_before


def test_commit_load_keeps_loaded_modules_when_catalog_vanishes_before_refresh(
    tmp_path,
    monkeypatch,
) -> None:
    """已加载的项目刷新时模块目录不在了：报错，内存里的模块不被清空，
    之后的保存写出的仍是原来的模块，不是空目录。"""

    registry = tmp_path / "projects.json"
    writer = ProjectService(registry)
    project = writer.create("SAMPLE", tmp_path)
    loader = ProjectService(registry)
    loader.load("SAMPLE")
    # 与 ProjectContextService.prepare_initial 相同：当前项目已加载，候选直接
    # 由内存状态构成，不再经过 _prepare_project。
    candidate = PreparedProjectLoad(
        project=loader.current_project,
        settings=deepcopy(dict(loader.settings)),
    )
    parked = _park_module_catalog(monkeypatch, writer)
    entries_before = sorted(path.name for path in project.path.iterdir())

    with pytest.raises(ValueError) as refused:
        loader.commit_load(candidate)

    assert str(parked) in str(refused.value)
    assert [m.name for m in loader.get_modules().values()] == ["example"]
    assert sorted(path.name for path in project.path.iterdir()) == entries_before

    loader.save()

    published = ModuleRepository(project.path / "modules", scope="project").snapshot()
    assert [record.module.name for record in published.records] == ["example"]
    assert parked.is_dir()


@pytest.mark.empty_new_project
def test_commit_load_accepts_project_whose_module_dir_is_empty(tmp_path) -> None:
    """新项目的模块目录是空的、不是不在：prepare 与 commit 照常，模块为空。"""

    registry = tmp_path / "projects.json"
    project = ProjectService(registry).create("SAMPLE", tmp_path)
    assert list((project.path / "modules").iterdir()) == []
    loader = ProjectService(registry)
    prepared = loader.prepare_load("SAMPLE")

    loaded = loader.commit_load(prepared)

    assert loaded.path == project.path
    assert loader.get_modules() == {}
    assert list((project.path / "modules").iterdir()) == []


@pytest.mark.parametrize(
    "taken_away",
    [
        pytest.param("removed", id="no-backup"),
        pytest.param("interrupted-publication", id="backup-left-behind"),
        pytest.param("occupied-by-file", id="path-occupied-by-file"),
    ],
)
@pytest.mark.parametrize(
    "action",
    [
        pytest.param("add_constant", id="add-constant"),
        pytest.param("add_module", id="add-module"),
        pytest.param("save_module", id="save-module"),
    ],
)
def test_module_save_after_the_module_dir_vanished_reports_the_missing_dir(
    tmp_path, monkeypatch, taken_away, action,
) -> None:
    """modules/ 整个不在了之后新增常量、新增模块、保存模块：报第五轮那句
    “schema-v3 项目缺少模块目录…”（有备份带恢复步骤），不再把原因归到评分身份上，
    也不从内存重建模块目录。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    project = service.create("SAMPLE", tmp_path)
    configuration = ConfigurationService(service, TableService())
    # 已加载模块的评分：没有这道守卫时，保存会把它当成“模块名被评分占用”。
    rating = project.rating_dir / "example" / "rater_1" / "example-rater_1-ROW001.json"
    rating.parent.mkdir(parents=True)
    rating.write_text("{}", encoding="utf-8")
    if taken_away == "interrupted-publication":
        parked = _park_module_catalog(monkeypatch, service)
    else:
        shutil.rmtree(project.path / "modules")
        if taken_away == "occupied-by-file":
            (project.path / "modules").write_text("not a directory", encoding="utf-8")
    entries_before = sorted(path.name for path in project.path.iterdir())
    settings_before = project.settings_path.read_bytes()
    modules_before = {
        module.name: module.to_legacy_dict() for module in configuration.modules()
    }

    with pytest.raises(ValueError) as refused:
        if action == "add_constant":
            configuration.add_constant("CENTER", "demo")
        elif action == "add_module":
            configuration.add_module("t1_qc", "T1 QC")
        else:
            edited = deepcopy(next(m for m in configuration.modules() if m.name == "example"))
            edited.label = "Edited label"
            configuration.save_module(edited, original_name="example")

    message = str(refused.value)
    assert message.startswith(f"schema-v3 项目缺少模块目录: {project.path / 'modules'}")
    assert "module name is reserved" not in message
    if taken_away == "interrupted-publication":
        assert str(parked) in message
        assert f"请先关闭所有 EasyQC 窗口，再把 {parked} 改名为 modules" in message
    else:
        assert message == f"schema-v3 项目缺少模块目录: {project.path / 'modules'}"
    # 拒绝得干干净净：目录没有被重建，设置、模块、评分都没动。
    assert sorted(path.name for path in project.path.iterdir()) == entries_before
    assert project.settings_path.read_bytes() == settings_before
    assert {
        module.name: module.to_legacy_dict() for module in configuration.modules()
    } == modules_before
    assert rating.read_text(encoding="utf-8") == "{}"
    if taken_away == "occupied-by-file":
        assert (project.path / "modules").read_text(encoding="utf-8") == "not a directory"
    else:
        assert not (project.path / "modules").exists()


def test_module_save_after_the_project_folder_moved_creates_nothing_at_the_old_path(
    tmp_path,
) -> None:
    """项目文件夹被改名或移走之后保存模块类设置：被拒绝、报错说项目文件夹不在
    原来的位置（不再是裸的 FileNotFoundError），
    旧路径下不重建任何文件或目录（检查在拿评分写锁之前，锁不会把 RatingFiles 建回来）。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    project = service.create("SAMPLE", tmp_path)
    configuration = ConfigurationService(service, TableService())
    old_path = project.path
    old_path.rename(tmp_path / "renamed_project")
    entries_before = sorted(path.name for path in tmp_path.iterdir())

    with pytest.raises(ValueError) as refused:
        configuration.add_constant("CENTER", "demo")

    assert str(refused.value) == (
        f"项目文件夹不在原来的位置：{old_path}。请在“项目管理”里重新导入，或把文件夹改回去"
    )
    assert not old_path.exists()
    assert sorted(path.name for path in tmp_path.iterdir()) == entries_before


def test_reload_settings_after_the_project_folder_moved_creates_nothing(
    tmp_path,
) -> None:
    """项目文件夹被移走之后 reload_settings：在拿写锁（它会把 RatingFiles 和
    锁文件建在旧路径下）之前就拒绝。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    project = service.create("SAMPLE", tmp_path)
    old_path = project.path
    old_path.rename(tmp_path / "renamed_project")
    entries_before = sorted(path.name for path in tmp_path.iterdir())

    with pytest.raises(ValueError) as refused:
        service.reload_settings()

    assert str(refused.value) == (
        f"项目文件夹不在原来的位置：{old_path}。请在“项目管理”里重新导入，或把文件夹改回去"
    )
    assert not old_path.exists()
    assert sorted(path.name for path in tmp_path.iterdir()) == entries_before


def test_project_settings_commit_updates_module_files_and_legacy_snapshot(
    tmp_path,
) -> None:
    service = ProjectService(tmp_path / "projects.json")
    project = service.create("SAMPLE", tmp_path)
    candidate = deepcopy(dict(service.settings))
    candidate["qcmodule"]["1"]["label"] = "Updated label"

    service.commit_settings(candidate, notify=False)

    repository = ModuleRepository(project.path / "modules", scope="project")
    assert repository.snapshot().records[0].module.label == "Updated label"
    stored = json.loads(project.settings_path.read_text(encoding="utf-8"))
    assert stored["qcmodule"]["1"]["label"] == "Updated label"


def test_project_settings_reject_case_only_module_duplicate_before_writing(
    tmp_path,
) -> None:
    service = ProjectService(tmp_path / "projects.json")
    project = service.create("SAMPLE", tmp_path)
    candidate = deepcopy(dict(service.settings))
    duplicate = deepcopy(candidate["qcmodule"]["1"])
    duplicate["name"] = "Example"
    candidate["qcmodule"]["2"] = duplicate
    registry_before = (tmp_path / "projects.json").read_bytes()
    settings_before = project.settings_path.read_bytes()
    modules_before = {
        path.name: path.read_bytes()
        for path in sorted((project.path / "modules").glob("*.json"))
    }

    with pytest.raises(ValueError, match="模块名称不能重复"):
        service.commit_settings(candidate, notify=False)

    assert (tmp_path / "projects.json").read_bytes() == registry_before
    assert project.settings_path.read_bytes() == settings_before
    assert {
        path.name: path.read_bytes()
        for path in sorted((project.path / "modules").glob("*.json"))
    } == modules_before


def test_project_settings_failure_restores_module_files_and_memory(
    tmp_path,
    monkeypatch,
) -> None:
    service = ProjectService(tmp_path / "projects.json")
    project = service.create("SAMPLE", tmp_path)
    repository = ModuleRepository(project.path / "modules", scope="project")
    before_record = repository.snapshot().records[0]
    before_settings = deepcopy(dict(service.settings))
    before_bytes = project.settings_path.read_bytes()
    candidate = deepcopy(before_settings)
    candidate["qcmodule"]["1"]["label"] = "Must roll back"
    real_save = FileUtils.safe_json_save

    def fail_settings(path, payload, *args, **kwargs):
        if path == project.settings_path:
            raise OSError("settings publication failed")
        return real_save(path, payload, *args, **kwargs)

    monkeypatch.setattr(FileUtils, "safe_json_save", fail_settings)

    with pytest.raises(OSError, match="settings publication failed"):
        service.commit_settings(candidate, notify=False)

    restored = repository.snapshot()
    assert restored.errors == ()
    assert restored.records[0].module_id == before_record.module_id
    assert restored.records[0].module.label == before_record.module.label
    assert dict(service.settings) == before_settings
    assert project.settings_path.read_bytes() == before_bytes


def test_settings_conflict_in_memory_says_what_happened_and_what_to_do(tmp_path) -> None:
    """内存冲突的消息要说清：被别的操作改过、这次没有保存、再保存一次。"""

    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    stale = service.capture_settings_state()
    landed = deepcopy(dict(service.settings))
    landed["qcmodule"]["1"]["label"] = "Changed by another operation"
    service.commit_settings(landed, notify=False)  # 另一个操作先落地
    candidate = deepcopy(stale.settings)
    candidate["qcmodule"]["1"]["label"] = "Stale write"

    with pytest.raises(ProjectStateConflictError) as conflict:
        service.commit_settings(candidate, expected_state=stale, notify=False)

    message = str(conflict.value)
    assert "这次没有保存" in message
    assert "请再保存一次" in message
    assert "Project settings changed in memory before commit" not in message
    # 是内存冲突，不是磁盘冲突。
    assert not isinstance(conflict.value, ProjectDiskStateConflictError)
    assert dict(service.settings) == landed


def test_loading_durable_last_project_does_not_rewrite_registry(
    tmp_path,
    monkeypatch,
) -> None:
    registry = tmp_path / "projects.json"
    creator = ProjectService(registry)
    creator.create("SAMPLE", tmp_path)
    loaded_service = ProjectService(registry)

    def fail_redundant_write() -> None:
        raise AssertionError("durable last_project must not be rewritten")

    monkeypatch.setattr(loaded_service, "_save_registry", fail_redundant_write)

    project = loaded_service.load("SAMPLE")

    assert project.name == "SAMPLE"
    assert loaded_service.current_project == project


def test_switch_load_rolls_back_when_last_project_cannot_be_persisted(
    tmp_path,
    monkeypatch,
) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("ALPHA", tmp_path)
    service.create("BETA", tmp_path)
    beta = service.current_project
    beta_settings = dict(service.settings)

    def fail_registry_write() -> None:
        raise OSError("registry is read-only")

    monkeypatch.setattr(service, "_save_registry", fail_registry_write)

    with pytest.raises(OSError, match="registry is read-only"):
        service.load("ALPHA")

    assert service.current_project == beta
    assert service.registry.last_project == "BETA"
    assert dict(service.settings) == beta_settings


def test_project_service_reloads_registry_without_recreating_service(tmp_path) -> None:
    registry_path = tmp_path / "projects.json"
    stale_service = ProjectService(registry_path)
    writer_service = ProjectService(registry_path)
    writer_service.create("SAMPLE", tmp_path)

    assert stale_service.list_all() == []

    stale_service.reload_registry()
    project = stale_service.load("SAMPLE")

    assert stale_service.list_all() == ["SAMPLE"]
    assert project.path == tmp_path / "easyqc_SAMPLE"

    writer_service.remove("SAMPLE")
    stale_service.reload_registry()

    assert stale_service.current_project is None
    assert stale_service.settings == {}


# ---- projects.json edited by hand while the service is running (R-4) ----

def _disk_registry(registry_path) -> dict:
    return json.loads(registry_path.read_text(encoding="utf-8"))


def _by_location(registry: dict) -> dict:
    """The registry with every path as a ``Path``: a folder written by hand in
    POSIX notation and the same folder in the platform's own notation (Windows)
    are one entry."""

    return {
        "projects": {name: Path(path) for name, path in registry["projects"].items()},
        "last_project": registry["last_project"],
    }


def _write_registry_by_hand(registry_path, edit) -> bytes:
    """Apply one hand edit to ``projects.json`` and return the bytes written."""

    hand_written = _disk_registry(registry_path)
    edit(hand_written)
    registry_path.write_text(
        json.dumps(hand_written, indent=4, ensure_ascii=False),
        encoding="utf-8",
    )
    return registry_path.read_bytes()


def _three_projects(service: ProjectService, tmp_path) -> None:
    """ALPHA is the entry every hand edit touches; GAMMA is left current."""

    service.create("ALPHA", tmp_path / "alpha-root")
    service.create("BETA", tmp_path / "beta-root")
    service.create("GAMMA", tmp_path / "gamma-root")


def _drop_entry(registry: dict) -> None:
    del registry["projects"]["ALPHA"]


def _add_entry(registry: dict) -> None:
    registry["projects"]["EPSILON"] = "/elsewhere/easyqc_EPSILON"


def _retarget_entry(registry: dict) -> None:
    registry["projects"]["ALPHA"] = "/moved/easyqc_ALPHA"


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(_drop_entry, id="entry-removed"),
        pytest.param(_add_entry, id="entry-added"),
        pytest.param(_retarget_entry, id="path-changed"),
    ],
)
@pytest.mark.parametrize(
    "session_action",
    [
        pytest.param("switch", id="switch-project"),
        pytest.param("create", id="create-project"),
    ],
)
def test_registry_write_keeps_hand_edits_and_the_sessions_own_changes(
    tmp_path, edit, session_action,
) -> None:
    """服务读过注册表之后 projects.json 被手改：下一次写注册表两边都保留，
    内存里的注册表与磁盘一致。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    _three_projects(service, tmp_path)
    _write_registry_by_hand(registry, edit)

    if session_action == "switch":
        service.load("BETA")
    else:
        service.create("DELTA", tmp_path / "delta-root")

    stored = _disk_registry(registry)
    if edit is _drop_entry:
        assert "ALPHA" not in stored["projects"]
        assert "ALPHA" not in service.list_all()
    elif edit is _add_entry:
        # On disk the path stays as it was written by hand, in POSIX notation
        # on every platform.
        assert stored["projects"]["EPSILON"] == "/elsewhere/easyqc_EPSILON"
        assert service.registry.projects["EPSILON"].path == Path(
            "/elsewhere/easyqc_EPSILON"
        )
    else:
        assert stored["projects"]["ALPHA"] == "/moved/easyqc_ALPHA"
        assert service.registry.projects["ALPHA"].path == Path("/moved/easyqc_ALPHA")
    # Entries nobody touched are as they were.
    assert stored["projects"]["BETA"] == str(tmp_path / "beta-root" / "easyqc_BETA")
    assert stored["projects"]["GAMMA"] == str(tmp_path / "gamma-root" / "easyqc_GAMMA")
    # This session's change is on disk too: the switch, or the new project.
    if session_action == "switch":
        assert stored["last_project"] == "BETA"
    else:
        assert stored["last_project"] == "DELTA"
        assert stored["projects"]["DELTA"] == str(
            tmp_path / "delta-root" / "easyqc_DELTA"
        )
    assert _by_location(service.registry.to_legacy_dict()) == _by_location(stored)


def test_registry_state_follows_a_merged_write(tmp_path) -> None:
    """合并写入之后服务记住的是合并结果：之后删掉手改过的那个项目不算新冲突。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    service.create("ALPHA", tmp_path)
    service.create("BETA", tmp_path)
    _write_registry_by_hand(registry, _retarget_entry)

    service.load("ALPHA")

    assert _disk_registry(registry)["projects"]["ALPHA"] == "/moved/easyqc_ALPHA"
    assert service.registry.projects["ALPHA"].path == Path("/moved/easyqc_ALPHA")

    service.remove("ALPHA")

    assert _disk_registry(registry) == {
        "projects": {"BETA": str(tmp_path / "easyqc_BETA")},
        "last_project": "BETA",
    }


@pytest.mark.parametrize(
    "session_action",
    [
        pytest.param("remove", id="remove-project"),
        pytest.param("switch", id="switch-project"),
        pytest.param("create", id="create-project"),
    ],
)
def test_service_opened_on_an_existing_registry_writes_as_before(
    tmp_path, session_action,
) -> None:
    """最常见的路径：服务启动时读到的是一份已有的 projects.json，之后没有外部改动。
    本会话的删除、切换、新建照常生效——启动时读到的内容就是之后对账的基准。"""

    registry = tmp_path / "projects.json"
    ProjectService(registry).create("ALPHA", tmp_path)
    ProjectService(registry).create("BETA", tmp_path)
    reopened = ProjectService(registry)
    assert reopened.list_all() == ["ALPHA", "BETA"]

    if session_action == "remove":
        reopened.remove("ALPHA")
    elif session_action == "switch":
        reopened.load("ALPHA")
    else:
        reopened.create("GAMMA", tmp_path)

    alpha = str(tmp_path / "easyqc_ALPHA")
    beta = str(tmp_path / "easyqc_BETA")
    gamma = str(tmp_path / "easyqc_GAMMA")
    expected = {
        "remove": ({"BETA": beta}, "BETA"),
        "switch": ({"ALPHA": alpha, "BETA": beta}, "ALPHA"),
        "create": ({"ALPHA": alpha, "BETA": beta, "GAMMA": gamma}, "GAMMA"),
    }[session_action]
    stored = _disk_registry(registry)
    assert stored == {"projects": expected[0], "last_project": expected[1]}
    assert reopened.registry.to_legacy_dict() == stored


def test_create_refuses_a_project_added_to_the_registry_by_hand(tmp_path) -> None:
    """会话里新建的项目和手加的同名但不同路径：不写，点名这个项目。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    alpha = service.create("ALPHA", tmp_path)

    def add_same_name_elsewhere(hand: dict) -> None:
        hand["projects"]["DELTA"] = "/elsewhere/easyqc_DELTA"

    refused_bytes = _write_registry_by_hand(registry, add_same_name_elsewhere)

    with pytest.raises(ValueError) as refused:
        service.create("DELTA", tmp_path / "delta-root")

    message = str(refused.value)
    assert "DELTA" in message
    assert str(registry) in message
    assert registry.read_bytes() == refused_bytes
    assert service.list_all() == ["ALPHA"]
    assert service.current_project == alpha
    assert not (tmp_path / "delta-root" / "easyqc_DELTA").exists()


def test_remove_refuses_a_project_retargeted_by_hand(tmp_path) -> None:
    """磁盘上把 ALPHA 的 path 改了，会话里要删 ALPHA：同一条目两边改得不一样。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    service.create("ALPHA", tmp_path)
    service.create("BETA", tmp_path)
    refused_bytes = _write_registry_by_hand(registry, _retarget_entry)

    with pytest.raises(ValueError) as refused:
        service.remove("ALPHA")

    message = str(refused.value)
    assert "ALPHA" in message
    assert str(registry) in message
    assert registry.read_bytes() == refused_bytes
    assert service.list_all() == ["ALPHA", "BETA"]


@pytest.mark.parametrize(
    "damaged",
    [
        pytest.param(b"", id="emptied"),
        pytest.param(b'{"projects": {"AL', id="truncated"),
        pytest.param(b"[]", id="not-an-object"),
        pytest.param(b'{"projects": []}', id="projects-not-an-object"),
        pytest.param(b'{"projects": {"ALPHA": 5}}', id="path-not-a-string"),
    ],
)
@pytest.mark.parametrize(
    "trigger",
    [
        pytest.param("switch", id="switch-project"),
        pytest.param("create", id="create-project"),
        pytest.param("remove", id="remove-project"),
        pytest.param("save", id="save"),
    ],
)
def test_registry_write_never_replaces_a_damaged_file(tmp_path, damaged, trigger) -> None:
    """projects.json 被清空或写坏之后触发保存：报错说文件改坏了、请手工修复，
    文件一个字节没变，会话的改动随之撤销。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    service.create("ALPHA", tmp_path)
    beta = service.create("BETA", tmp_path)
    beta_settings = dict(service.settings)
    registry.write_bytes(damaged)

    with pytest.raises(ValueError) as refused:
        if trigger == "switch":
            service.load("ALPHA")
        elif trigger == "create":
            service.create("GAMMA", tmp_path)
        elif trigger == "remove":
            service.remove("ALPHA")
        else:
            service.save()

    message = str(refused.value)
    assert str(registry) in message
    assert "被改坏了" in message
    assert "手工修复" in message
    assert registry.read_bytes() == damaged
    assert service.list_all() == ["ALPHA", "BETA"]
    assert service.registry.last_project == "BETA"
    assert service.current_project == beta
    assert dict(service.settings) == beta_settings
    assert not (tmp_path / "easyqc_GAMMA").exists()


def test_registry_emptied_by_hand_to_valid_json_merges_like_other_hand_edits(
    tmp_path,
) -> None:
    """清空成一个合法的空注册表算“条目都手删了”：保留删除，只留会话新建的。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    service.create("ALPHA", tmp_path)
    registry.write_text(
        json.dumps({"projects": {}, "last_project": None}), encoding="utf-8"
    )

    service.create("DELTA", tmp_path)

    assert _disk_registry(registry) == {
        "projects": {"DELTA": str(tmp_path / "easyqc_DELTA")},
        "last_project": "DELTA",
    }
    assert service.list_all() == ["DELTA"]


def test_registry_deleted_by_hand_while_open_is_written_back_from_memory(
    tmp_path,
) -> None:
    """运行期间 projects.json 被整个删掉：磁盘上没有可保留的手改，内存里的
    项目列表是唯一的一份记录，按它写回，不去合并成空列表。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    service.create("ALPHA", tmp_path)
    registry.unlink()

    service.create("BETA", tmp_path)

    assert _disk_registry(registry) == {
        "projects": {
            "ALPHA": str(tmp_path / "easyqc_ALPHA"),
            "BETA": str(tmp_path / "easyqc_BETA"),
        },
        "last_project": "BETA",
    }
    assert service.list_all() == ["ALPHA", "BETA"]


@pytest.mark.parametrize("open_it", [False, True], ids=["prepare", "load"])
def test_opening_an_unregistered_project_names_it_and_says_what_to_do(
    tmp_path, open_it,
) -> None:
    """项目没登记（last_project 悬空）：不再只显示 'demo'。"""

    service = ProjectService(tmp_path / "projects.json")

    with pytest.raises(ValueError) as refused:
        if open_it:
            service.load("demo")
        else:
            service.prepare_load("demo")

    assert str(refused.value) == (
        "项目列表里没有项目“demo”。projects.json 可能被手动改过，"
        "请到“项目管理”里重新导入。"
    )


def test_project_service_rejects_duplicate_and_invalid_names(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)

    with pytest.raises(ValueError):
        service.create("SAMPLE", tmp_path)
    with pytest.raises(ValueError):
        service.create("../bad", tmp_path)


def test_project_create_rejects_nonempty_target_without_mutation(tmp_path) -> None:
    registry_path = tmp_path / "projects.json"
    target = tmp_path / "easyqc_SAMPLE"
    target.mkdir()
    sentinel = target / "keep-me.txt"
    sentinel.write_bytes(b"user data")
    service = ProjectService(registry_path)

    with pytest.raises(ValueError, match="非空"):
        service.create("SAMPLE", target)

    assert sentinel.read_bytes() == b"user data"
    assert sorted(path.name for path in target.iterdir()) == ["keep-me.txt"]
    assert not registry_path.exists()
    assert service.list_all() == []
    assert service.current_project is None


def test_project_service_add_update_remove_module(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)

    module = service.add_module("t1_qc", "T1 QC", index=1)
    service.update_module("t1_qc", label="T1 Quality", rater="rater1", control=True)
    modules = service.get_modules()

    assert module.name == "t1_qc"
    assert modules["1"].name == "t1_qc"
    assert modules["1"].label == "T1 Quality"
    assert modules["1"].rater == "rater1"
    assert modules["2"].name == "example"

    service.remove_module("example")
    assert list(service.get_modules()) == ["1"]
    assert service.get_modules()["1"].name == "t1_qc"


def _module_names(service: ProjectService) -> list[str]:
    return [row[1] for row in service.module_table_rows()]


@pytest.mark.empty_new_project
def test_project_service_add_module_index_zero_inserts_first(tmp_path) -> None:
    """index=0 是排在第一位，不是没给位置；None 仍追加到最后，正数位置不变。"""

    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.add_module("a", "A")
    service.add_module("b", "B")

    service.add_module("c", "C", index=0)
    assert _module_names(service) == ["c", "a", "b"]

    service.add_module("d", "D")
    assert _module_names(service) == ["c", "a", "b", "d"]

    service.add_module("e", "E", index=2)
    assert _module_names(service) == ["c", "e", "a", "b", "d"]


@pytest.mark.empty_new_project
def test_new_project_has_no_modules_and_the_last_module_can_be_removed(tmp_path) -> None:
    """User 2026-12-17: new projects no longer contain an "example" module."""

    service = ProjectService(tmp_path / "projects.json")
    project = service.create("SAMPLE", tmp_path)

    assert service.get_modules() == {}
    assert (project.path / "modules").is_dir()
    assert not service.can_delete_module()
    service.add_module("T1_QC", "T1")
    assert service.can_delete_module()
    service.remove_module("T1_QC")
    assert service.get_modules() == {}

    reopened = ProjectService(tmp_path / "projects.json")
    reopened.load("SAMPLE")
    assert reopened.get_modules() == {}


def test_project_service_update_module_allows_interper(tmp_path) -> None:
    """P1-A / F-MOD-4: module-config keys need a sanctioned mutation path.
    ``interper`` (viewer interpreter type) is module config, so it must be
    updatable; otherwise the GUI back-door mutates the raw dict (ADR-002)."""
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)

    service.update_module("example", interper="shell")

    module = service.get_modules()["1"]
    assert module.interper == "shell"


def test_project_service_update_module_rejects_runtime_keys(tmp_path) -> None:
    """P1-A / F-MOD-4: keys that are rating/runtime state (not module config)
    MUST be rejected by ``update_module`` with a ValueError naming the key, so
    callers are forced to use the correct path (RatingService for scores, the
    QC page controller for runtime state). This prevents accidental persistence
    of per-subject state into the settings schema."""
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)

    # easyqcid/code_exe/notes/time are per-subject rating runtime state
    with pytest.raises(ValueError) as exc_easyqcid:
        service.update_module("example", easyqcid="SUB001")
    assert "easyqcid" in str(exc_easyqcid.value)

    with pytest.raises(ValueError) as exc_notes:
        service.update_module("example", notes="hello")
    assert "notes" in str(exc_notes.value)

    with pytest.raises(ValueError) as exc_scores:
        service.update_module("example", scores={"1": {}})
    assert "scores" in str(exc_scores.value)

    with pytest.raises(ValueError) as exc_time:
        service.update_module("example", time="2024-01-01 00:00:00")
    assert "time" in str(exc_time.value)


def test_project_service_new_settings_uses_schema_version_key(tmp_path) -> None:
    """The seed settings use the sole supported schema-v3 contract."""
    service = ProjectService(tmp_path / "projects.json")
    settings = service.new_settings()

    assert settings["schema_version"] == 3
    assert "version" not in settings


def test_project_service_save_writes_schema_version(tmp_path) -> None:
    """P0-E / AC-11: an explicitly-saved settings file carries schema_version."""
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.save()

    saved = json.loads(service.current.settings_path.read_text(encoding="utf-8"))
    assert saved["schema_version"] == 3


def test_project_service_rejects_settings_without_schema_v3(tmp_path) -> None:
    project_dir = tmp_path / "easyqc_OLD"
    (project_dir / "Table").mkdir(parents=True)
    (project_dir / "RatingFiles").mkdir()
    old_settings = {
        "constants": {}, "variables": {}, "var_select_filter": None,
        "select_filter": None,
        "qcmodule": {"1": {"name": "m", "label": "m", "rater": None,
                           "scores": {}, "tags": {}, "code": None,
                           "code_exe": None, "notes": None, "time": None,
                           "interper": "shell", "control": False,
                           "showing": True, "select_filter": None, "button": {}}},
    }
    settings_path = project_dir / "settings_OLD.json"
    settings_path.write_text(json.dumps(old_settings), encoding="utf-8")
    bytes_before = settings_path.read_bytes()

    registry_path = tmp_path / "projects.json"
    service = ProjectService(registry_path)
    service.registry.projects["OLD"] = Project("OLD", project_dir)
    service._save_registry()

    with pytest.raises(ValueError, match="schema_version 3"):
        service.load("OLD")

    assert service.current_project is None
    assert settings_path.read_bytes() == bytes_before


def test_project_service_save_rejects_non_v3_schema(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    settings_path = service.current.settings_path
    bytes_before = settings_path.read_bytes()
    service._settings["schema_version"] = 4

    with pytest.raises(ValueError, match="schema_version 3"):
        service.save()

    assert settings_path.read_bytes() == bytes_before


def test_project_service_has_event_bus(tmp_path) -> None:
    """P1-C: ProjectService exposes a typed EventBus (AC-10)."""
    from core.event_bus import EventBus

    service = ProjectService(tmp_path / "projects.json")
    assert isinstance(service.event_bus, EventBus)


def test_project_service_injects_event_bus(tmp_path) -> None:
    """P1-C: an externally-supplied EventBus is reused (DI for GUI/testing)."""
    from core.event_bus import EventBus

    bus = EventBus()
    service = ProjectService(tmp_path / "projects.json", event_bus=bus)
    assert service.event_bus is bus


def test_project_service_emits_typed_project_changed(tmp_path) -> None:
    """P1-C: create/load/remove emit Event(PROJECT_CHANGED, source='ProjectService')."""
    from core.event_bus import Event, EventType

    service = ProjectService(tmp_path / "projects.json")
    received: list[Event] = []
    service.event_bus.subscribe(EventType.PROJECT_CHANGED, received.append)

    service.create("SAMPLE", tmp_path)

    assert len(received) == 1
    assert received[0].type is EventType.PROJECT_CHANGED
    assert received[0].source == "ProjectService"


def test_project_service_emits_typed_modules_changed(tmp_path) -> None:
    """P1-C: add_module/remove_module/update_module emit MODULES_CHANGED."""
    from core.event_bus import Event, EventType

    service = ProjectService(tmp_path / "projects.json")
    received: list[Event] = []
    service.event_bus.subscribe(EventType.MODULES_CHANGED, received.append)

    service.create("SAMPLE", tmp_path)
    received.clear()
    service.add_module("t1_qc", "T1 QC")

    assert len(received) == 1
    assert received[0].type is EventType.MODULES_CHANGED
    assert received[0].source == "ProjectService"


def test_project_service_emits_settings_saved(tmp_path) -> None:
    """P1-C: save emits SETTINGS_SAVED (new event the old string bus lacked)."""
    from core.event_bus import Event, EventType

    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    received: list[Event] = []
    service.event_bus.subscribe(EventType.SETTINGS_SAVED, received.append)

    service.save()

    assert len(received) == 1
    assert received[0].type is EventType.SETTINGS_SAVED


def test_project_service_remove_only_updates_registry(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    project = service.create("SAMPLE", tmp_path)

    service.remove("SAMPLE")

    assert service.list_all() == []
    assert project.path.exists()
    assert json.loads((tmp_path / "projects.json").read_text(encoding="utf-8")) == {
        "projects": {},
        "last_project": None,
    }


# ---- P2-A1: ProjectService score/tag/constant CRUD (F-MOD-4 sanctioned paths) ----

def test_project_service_add_score_inserts_empty_score_and_reindexes(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.add_module("t1_qc", "T1 QC", index=1)

    service.add_score("t1_qc", index=2)  # insert at position 2

    modules = service.get_modules()
    module = next(m for m in modules.values() if m.name == "t1_qc")
    assert "1" in module.scores
    assert "2" in module.scores
    assert module.scores["2"].label is None  # empty shell


def test_project_service_delete_score_removes_and_reindexes(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.add_module("t1_qc", "T1 QC", index=1)
    service.add_score("t1_qc", index=1)

    modules = service.get_modules()
    module = next(m for m in modules.values() if m.name == "t1_qc")
    assert len(module.scores) == 2  # default "1" + added "1"(reindexed)

    service.delete_score("t1_qc", index=1)

    modules = service.get_modules()
    module = next(m for m in modules.values() if m.name == "t1_qc")
    assert len(module.scores) == 1


def test_project_service_add_tag_and_delete_tag(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.add_module("t1_qc", "T1 QC", index=1)

    service.add_tag("t1_qc", index=2)
    modules = service.get_modules()
    module = next(m for m in modules.values() if m.name == "t1_qc")
    assert "2" in module.tags
    assert module.tags["2"].value is False

    service.delete_tag("t1_qc", index=2)
    modules = service.get_modules()
    module = next(m for m in modules.values() if m.name == "t1_qc")
    assert "2" not in module.tags


def test_project_service_update_score_fields(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.add_module("t1_qc", "T1 QC", index=1)

    service.update_score_fields("t1_qc", "1", label="overall", num="1-5", num_="1,2,3,4,5")

    modules = service.get_modules()
    module = next(m for m in modules.values() if m.name == "t1_qc")
    assert module.scores["1"].label == "overall"
    assert module.scores["1"].num_ == "1,2,3,4,5"


def test_project_service_update_tag_fields(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.add_module("t1_qc", "T1 QC", index=1)

    service.update_tag_fields("t1_qc", "1", label="needs_review")

    modules = service.get_modules()
    module = next(m for m in modules.values() if m.name == "t1_qc")
    assert module.tags["1"].label == "needs_review"


def test_project_service_set_get_rename_delete_constant(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)

    assert not service.has_constant("SUBJECTS_DIR")
    service.set_constant("SUBJECTS_DIR", "/data/fs")
    assert service.has_constant("SUBJECTS_DIR")
    assert dict(service.constant_items())["SUBJECTS_DIR"] == "/data/fs"

    service.rename_constant("SUBJECTS_DIR", "FS_DIR", "/data/fs")
    assert not service.has_constant("SUBJECTS_DIR")
    assert service.has_constant("FS_DIR")

    service.delete_constant("FS_DIR")
    assert not service.has_constant("FS_DIR")


def test_project_service_score_tag_constant_methods_emit_modules_changed(tmp_path) -> None:
    """P2-A1: the new sanctioned CRUD paths emit typed events so GUI observers
    refresh (AC-10), mirroring add_module/remove_module."""
    from core.event_bus import Event, EventType

    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.add_module("t1_qc", "T1 QC", index=1)
    received: list[Event] = []
    service.event_bus.subscribe(EventType.MODULES_CHANGED, received.append)
    received.clear()

    service.add_score("t1_qc", index=2)
    service.update_score_fields("t1_qc", "1", label="q")
    service.set_constant("K", "V")

    assert len(received) == 3
    assert all(e.type is EventType.MODULES_CHANGED for e in received)


# ---- P2-A gap: project lifecycle + module CRUD helpers for dialogs migration ----

def test_project_service_current_project_name(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    assert service.current_project_name() == "SAMPLE"


def test_project_service_has_project(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    assert service.has_project("SAMPLE")
    assert not service.has_project("OTHER")


def test_project_service_project_display_rows(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    rows = service.project_display_rows()
    assert ("SAMPLE",) == (rows[0][0],)  # first element is name
    assert len(rows) == 1


def test_project_service_module_name_exists(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    assert service.module_name_exists("example")
    assert not service.module_name_exists("nonexistent")


def test_project_service_module_name_exists_with_exclude(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    assert not service.module_name_exists("example", exclude_name="example")


def test_project_service_next_module_index(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.add_module("t1", "T1", index=2)
    assert service.next_module_index() == 3


def test_project_service_module_table_rows(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    rows = service.module_table_rows()
    assert len(rows) == 1
    assert rows[0][1] == "example"  # (index, name, label)


def test_project_service_can_delete_module(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    assert service.can_delete_module()  # the last module can be deleted too
    service.add_module("t1", "T1", index=2)
    assert service.can_delete_module()


def test_project_service_delete_module_by_index(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.add_module("t1", "T1", index=2)
    service.delete_module(index=1)
    modules = service.get_modules()
    assert len(modules) == 1
    assert modules["1"].name == "t1"


def test_project_service_insert_module_with_dict(tmp_path) -> None:
    """insert_module accepts an external module dict (import path)."""
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    external = {"name": "imported", "label": "Imported", "rater": None,
                "scores": {}, "tags": {}, "code": None, "code_exe": None,
                "notes": None, "time": None, "interper": "shell",
                "control": False, "showing": True, "select_filter": None,
                "button": {}, "watch_mode": False, "easyqcid": None}
    service.insert_module(index=2, module=external)
    assert service.module_name_exists("imported")


def test_project_service_export_module(tmp_path) -> None:
    """export_module writes a sanitized copy (rater/easyqcid=None)."""
    import json
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    service.update_module("example", rater="r1")
    out = tmp_path / "exported.json"
    service.export_module("example", out)
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["name"] == "example"
    assert payload["rater"] is None  # sanitized
    assert payload["easyqcid"] is None


def test_project_service_module_index_by_name_returns_none_if_absent(tmp_path) -> None:
    service = ProjectService(tmp_path / "projects.json")
    service.create("SAMPLE", tmp_path)
    assert service.module_index_by_name("nonexistent") is None
    assert service.module_index_by_name("example") == "1"


def test_project_service_import_project_from_dir(tmp_path) -> None:
    """import_project_from_dir scans settings_*.json, registers, loads."""
    # create a project first, then import its dir into a fresh service
    s1 = ProjectService(tmp_path / "projects1.json")
    s1.create("SAMPLE", tmp_path)
    project_dir = s1.current_project.path

    s2 = ProjectService(tmp_path / "projects2.json")
    s2.import_project_from_dir(project_dir)
    assert s2.has_project("SAMPLE")
    assert s2.current_project_name() == "SAMPLE"


def test_project_service_import_invalid_dir_raises(tmp_path) -> None:
    import pytest
    s = ProjectService(tmp_path / "projects.json")
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with pytest.raises(FileNotFoundError):
        s.import_project_from_dir(empty_dir)


def test_project_service_import_rejects_ambiguous_settings_without_state_change(
    tmp_path,
) -> None:
    creator = ProjectService(tmp_path / "source-projects.json")
    source = creator.create("SOURCE", tmp_path / "source-root")
    (source.path / "settings_OTHER.json").write_bytes(
        source.settings_path.read_bytes()
    )

    service = ProjectService(tmp_path / "projects.json")
    active = service.create("ACTIVE", tmp_path / "active-root")
    registry_before = service.registry_path.read_bytes()
    settings_before = dict(service.settings)

    with pytest.raises(ValueError, match="唯一"):
        service.import_project_from_dir(source.path)

    assert service.registry_path.read_bytes() == registry_before
    assert service.current_project == active
    assert dict(service.settings) == settings_before
    assert service.list_all() == ["ACTIVE"]


def test_project_service_import_invalid_schema_rolls_back_registry_and_state(
    tmp_path,
) -> None:
    creator = ProjectService(tmp_path / "source-projects.json")
    source = creator.create("SOURCE", tmp_path / "source-root")
    invalid = json.loads(source.settings_path.read_text(encoding="utf-8"))
    invalid["schema_version"] = 2
    FileUtils.safe_json_save(source.settings_path, invalid)

    service = ProjectService(tmp_path / "projects.json")
    active = service.create("ACTIVE", tmp_path / "active-root")
    registry_before = service.registry_path.read_bytes()
    settings_before = dict(service.settings)

    with pytest.raises(ValueError, match="schema_version 3"):
        service.import_project_from_dir(source.path)

    assert service.registry_path.read_bytes() == registry_before
    assert service.current_project == active
    assert dict(service.settings) == settings_before
    assert service.list_all() == ["ACTIVE"]


def test_project_service_import_rejects_duplicate_name_without_rebinding(
    tmp_path,
) -> None:
    service = ProjectService(tmp_path / "projects.json")
    registered = service.create("SAMPLE", tmp_path / "registered-root")

    creator = ProjectService(tmp_path / "source-projects.json")
    candidate = creator.create("SAMPLE", tmp_path / "candidate-root")
    registry_before = service.registry_path.read_bytes()
    settings_before = dict(service.settings)

    with pytest.raises(ValueError, match="项目已存在"):
        service.import_project_from_dir(candidate.path)

    assert service.registry_path.read_bytes() == registry_before
    assert service.current_project == registered
    assert dict(service.settings) == settings_before
    assert service.registry.projects["SAMPLE"] == registered


def test_project_service_constants_returns_dict(tmp_path) -> None:
    s = ProjectService(tmp_path / "projects.json")
    s.create("SAMPLE", tmp_path)
    s.set_constant("K", "V")
    assert s.constants()["K"] == "V"


def test_new_modules_close_previous_viewers_by_default(tmp_path) -> None:
    """Patterns R2-10(e); loading saved modules keeps their stored value."""

    from models.qcmodule import QCModule

    service = ProjectService(tmp_path / "projects.json")
    assert service.default_module("t1_qc", "T1").control is True
    assert QCModule.from_legacy_dict({"name": "old", "label": "Old"}).control is False


def test_damaged_registry_message_names_the_file_once(tmp_path) -> None:
    """T75：注册表不是合法 JSON 时，解析错误自己也带着路径；这句话里路径只出现一次。"""

    registry = tmp_path / "projects.json"
    service = ProjectService(registry)
    service.create("ALPHA", tmp_path)
    registry.write_bytes(b'{"projects": {"AL')
    with pytest.raises(json.JSONDecodeError) as reference:
        json.loads(b'{"projects": {"AL'.decode("utf-8"))

    with pytest.raises(ValueError) as refused:
        service.save()

    message = str(refused.value)
    assert message.startswith(
        f"项目列表文件 {registry} 被改坏了，读不出来（不是合法的 JSON：{reference.value}）"
    )
    assert message.count(str(registry)) == 1
    # Reading the registry at construction goes another way: the parse error
    # itself is raised, and it names the file.
    with pytest.raises(ValueError) as raised:
        ProjectService(registry)
    assert str(raised.value) == f"无法解析 {registry}：{reference.value}"


def test_project_load_names_the_missing_project_folder_or_settings_file(tmp_path) -> None:
    """项目文件夹整个不在，或文件夹在而设置文件不在：报错说清是哪一种、该怎么办，
    不再只有一个路径；异常类型仍是 FileNotFoundError。"""

    def service_with_missing(case: str) -> tuple[ProjectService, Path, Path]:
        folder = tmp_path / case
        service = ProjectService(folder / "projects.json")
        project = service.create("SAMPLE", folder)
        project_path, settings_path = project.path, project.settings_path
        if case == "folder":
            project_path.rename(folder / "moved")
        else:
            settings_path.unlink()
        return ProjectService(folder / "projects.json"), project_path, settings_path

    gone, gone_path, _ = service_with_missing("folder")
    with pytest.raises(FileNotFoundError) as folder_missing:
        gone.prepare_load("SAMPLE")
    assert str(folder_missing.value) == (
        f"项目文件夹不在原来的位置：{gone_path}。"
        "请在“项目管理”里重新导入，或把文件夹改回去"
    )

    half, _, half_settings = service_with_missing("settings")
    with pytest.raises(FileNotFoundError) as settings_missing:
        half.prepare_load("SAMPLE")
    assert str(settings_missing.value) == (
        f"找不到项目的设置文件：{half_settings}。请到“项目管理”里重新导入这个项目。"
    )
