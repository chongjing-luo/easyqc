from __future__ import annotations

import json

import pytest

from core.module_repository import (
    ModuleRecord,
    ModuleRepository,
    ModuleRepositoryError,
)
from models.qcmodule import QCModule


def test_removed_module_name_stays_reserved_by_case_variant_json_suffix(
    tmp_path,
) -> None:
    project_root = tmp_path / "easyqc_SAMPLE"
    repository = ModuleRepository(project_root / "modules", scope="project")
    rating = (
        project_root
        / "RatingFiles"
        / "AnatQC"
        / "rater_1"
        / "AnatQC-rater_1-SUB001.JSON"
    )
    rating.parent.mkdir(parents=True)
    rating.write_text("{}", encoding="utf-8")

    with pytest.raises(ModuleRepositoryError, match="reserved"):
        repository.save(
            ModuleRecord.create(
                QCModule(name="anatqc", label="Anatomical"),
                scope="project",
                display_order=10,
            )
        )

    assert rating.exists()
    assert not repository.root.exists()


@pytest.mark.parametrize("scope", ["project", "template"])
@pytest.mark.parametrize("entry", ["uppercase_json", "mixed_case_json", "unknown_file", "unknown_directory"])
def test_catalog_reports_unrecognized_entries_and_refuses_lossy_replace(tmp_path, scope, entry) -> None:
    """EQC-D004: a read snapshot cannot silently omit data later deleted by save."""
    repository = ModuleRepository(tmp_path / "modules", scope=scope)
    first = repository.save(
        ModuleRecord.create(QCModule(name="FirstQC", label="First"), scope=scope, display_order=10)
    )
    second = ModuleRecord.create(
        QCModule(name="SecondQC", label="Second"), scope=scope, display_order=20
    )
    if entry in {"uppercase_json", "mixed_case_json"}:
        suffix = ".JSON" if entry == "uppercase_json" else ".Json"
        extra = repository.root / f"{second.module_id}{suffix}"
        extra.write_text(json.dumps(second.to_json_object()), encoding="utf-8")
    elif entry == "unknown_file":
        extra = repository.root / "notes.txt"
        extra.write_text("user-owned material", encoding="utf-8")
    else:
        extra = repository.root / "additional-material"
        extra.mkdir()
        (extra / "notes.txt").write_text("user-owned material", encoding="utf-8")
    original = {
        str(path.relative_to(repository.root)): path.read_bytes()
        for path in repository.root.rglob("*") if path.is_file()
    }

    snapshot = repository.snapshot()

    assert [record.module.name for record in snapshot.records] == ["FirstQC"]
    assert any(error.path == extra for error in snapshot.errors)
    with pytest.raises(ModuleRepositoryError, match="catalog contains errors"):
        repository.replace_records([first])
    assert {
        str(path.relative_to(repository.root)): path.read_bytes()
        for path in repository.root.rglob("*") if path.is_file()
    } == original


@pytest.mark.parametrize("scope", ["project", "template"])
@pytest.mark.parametrize("name", [".DS_Store", "Thumbs.db", "~$draft.json", "._draft.json"])
def test_catalog_ignores_system_stray_files_and_leaves_them_alone(tmp_path, scope, name) -> None:
    """R-10: files the OS or an office suite drops in a folder hold no data and must not block the catalog."""
    repository = ModuleRepository(tmp_path / "modules", scope=scope)
    first = repository.save(
        ModuleRecord.create(QCModule(name="FirstQC", label="First"), scope=scope, display_order=10)
    )
    stray = repository.root / name
    stray.write_bytes(b"system metadata")

    snapshot = repository.snapshot()

    assert [record.module_id for record in snapshot.records] == [first.module_id]
    assert snapshot.errors == ()
    # Reading the catalog neither deletes nor moves anything.
    assert stray.read_bytes() == b"system metadata"
    # Nor do they stand in the way of the next save.
    repository.replace_records([first])
    assert [record.module_id for record in repository.snapshot().records] == [first.module_id]


@pytest.mark.parametrize("scope", ["project", "template"])
@pytest.mark.parametrize("name", ["notes.txt", "x.bak", "x - 副本.json"])
def test_catalog_names_an_unrecognized_file_and_says_to_move_it_out(tmp_path, scope, name) -> None:
    """R-9: a file that blocks the catalog is named in Chinese, with the way out."""
    repository = ModuleRepository(tmp_path / "modules", scope=scope)
    first = repository.save(
        ModuleRecord.create(QCModule(name="FirstQC", label="First"), scope=scope, display_order=10)
    )
    stray = repository.root / name
    stray.write_bytes((repository.root / f"{first.module_id}.json").read_bytes())

    snapshot = repository.snapshot()

    assert [record.module_id for record in snapshot.records] == [first.module_id]
    assert [error.path for error in snapshot.errors] == [stray]
    assert snapshot.errors[0].message == (
        f"模块目录里有不认识的文件：{name}。EasyQC 只认文件名是模块编号的小写 .json 文件；备份或副本请移出这个目录，改过名的模块文件请改回原名"
    )
    with pytest.raises(ModuleRepositoryError, match="模块目录里有不认识的文件"):
        repository.replace_records([first])


@pytest.mark.parametrize("kind", ["symlink", "directory"])
def test_catalog_does_not_take_a_link_or_folder_for_a_system_scratch_file(tmp_path, kind) -> None:
    """Only a plain scratch file is skipped; anything else with that name is still an error."""
    repository = ModuleRepository(tmp_path / "modules", scope="project")
    first = repository.save(
        ModuleRecord.create(QCModule(name="FirstQC", label="First"), scope="project", display_order=10)
    )
    stray = repository.root / ".DS_Store"
    if kind == "directory":
        stray.mkdir()
        (stray / "notes.txt").write_text("user-owned material", encoding="utf-8")
    else:
        outside = tmp_path / "outside.json"
        outside.write_text("user-owned material", encoding="utf-8")
        try:
            stray.symlink_to(outside)
        except OSError:
            pytest.skip("symlink creation is unavailable")

    snapshot = repository.snapshot()

    assert [record.module_id for record in snapshot.records] == [first.module_id]
    assert [error.path for error in snapshot.errors] == [stray]
    with pytest.raises(ModuleRepositoryError, match="模块目录里有不认识的文件：\\.DS_Store"):
        repository.replace_records([first])


def test_catalog_names_a_module_file_that_cannot_be_parsed_once(tmp_path) -> None:
    """T75：模块文件不是合法 JSON 时报“无法解析 <路径>：原因”，路径只出现一次。"""
    repository = ModuleRepository(tmp_path / "modules", scope="project")
    first = repository.save(
        ModuleRecord.create(QCModule(name="FirstQC", label="First"), scope="project", display_order=10)
    )
    broken = repository.root / f"{first.module_id}.json"
    broken.write_text('{"module": ', encoding="utf-8")
    with pytest.raises(json.JSONDecodeError) as reference:
        json.loads(broken.read_text(encoding="utf-8"))

    snapshot = repository.snapshot()

    assert snapshot.records == ()
    assert snapshot.errors[0].path == broken
    assert snapshot.errors[0].message == f"无法解析 {broken}：{reference.value}"
    with pytest.raises(ModuleRepositoryError) as raised:
        repository.load(first.module_id)
    assert str(raised.value) == snapshot.errors[0].message
