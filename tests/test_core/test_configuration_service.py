from __future__ import annotations

import codecs
from copy import deepcopy
import json
from pathlib import Path
from typing import Callable, NamedTuple
from uuid import uuid4

import pandas as pd
import pytest

from core.configuration_service import (
    ConfigurationDiskConflictError,
    ConfigurationError,
    ConfigurationService,
)
from core.event_bus import EventType
from core.list_generator import ListGeneratorScript
from core.module_filter import resolve_module_filter_identities
from core.project_service import ProjectDiskStateConflictError, ProjectService
from core.table_service import TableService, TableStateConflictError
from core.table_type_metadata import leading_zero_text_columns
from core.table_view_service import TableViewService
from models.derived_formula import DerivedColumnFormula
from models.qcmodule import CommandGroup, QCModule
from models.table_view_state import (
    FilterCondition,
    FilterExpression,
    FilterGroup,
    filter_expression_to_json_object,
)
from utils.file_utils import FileUtils


def _service(tmp_path):
    projects = ProjectService(tmp_path / "projects.json")
    service = ConfigurationService(projects, TableService())
    service.create_project("SAMPLE", tmp_path)
    return service, projects


def _subjects():
    return pd.DataFrame(
        {"easyqcid": ["SUB001", "SUB002"], "site": ["A", "B"], "age": [29, 31]}
    )


def _filter_expression(
    column: str,
    operator: str,
    value,
    *,
    condition_id: str = "condition-1",
) -> FilterExpression:
    return FilterExpression(
        group_join="all",
        groups=(
            FilterGroup(
                group_id="group-1",
                join="all",
                conditions=(
                    FilterCondition(
                        column,
                        operator,
                        value,
                        condition_id,
                        True,
                    ),
                ),
            ),
        ),
    )


def test_project_and_subject_configuration_use_temporary_atomic_files(tmp_path) -> None:
    service, projects = _service(tmp_path)

    service.replace_subjects(_subjects())

    result = service.subjects()
    pd.testing.assert_frame_equal(result, _subjects())
    assert projects.current_project.name == "SAMPLE"
    assert projects.current_project.settings_path.exists()
    assert (projects.current_project.table_dir / "easyqc_all.csv").exists()


def test_replace_subjects_rejects_a_concurrent_newer_table(
    tmp_path,
    monkeypatch,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    real_validate = service.validate_subjects
    raced = False
    newer = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002"],
            "site": ["NEW", "NEW"],
            "age": [40, 41],
        }
    )

    def validate_during_concurrent_write(frame):
        nonlocal raced
        validated = real_validate(frame)
        if not raced:
            raced = True
            service.table_service.save_table(
                projects.current_project,
                "easyqc_all",
                newer,
            )
        return validated

    monkeypatch.setattr(service, "validate_subjects", validate_during_concurrent_write)

    with pytest.raises(TableStateConflictError, match="stale"):
        service.replace_subjects(_subjects().assign(site=["OLD", "OLD"]))

    pd.testing.assert_frame_equal(service.subjects(), newer)


def test_derive_subject_column_persists_values_once_and_publishes_change(
    tmp_path,
    monkeypatch,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    save_calls = []
    original_save = service.table_service.save_table

    def tracked_save(*args, **kwargs):
        save_calls.append((args, kwargs))
        return original_save(*args, **kwargs)

    monkeypatch.setattr(service.table_service, "save_table", tracked_save)
    events = []
    service.project_service.event_bus.subscribe(
        EventType.SUBJECTS_CHANGED,
        events.append,
    )
    request = DerivedColumnFormula("age_next", "[age] + 1")

    result = service.derive_subject_column(request)

    assert result == "age_next"
    assert len(save_calls) == 1
    assert service.subjects()["age_next"].tolist() == [30, 32]
    assert events and events[-1].source == "ConfigurationService"
    csv_text = (
        projects.current_project.table_dir / "easyqc_all.csv"
    ).read_text(encoding="utf-8")
    assert "age_next" in csv_text.splitlines()[0]
    assert "age + 1" not in csv_text


@pytest.mark.parametrize(
    ("formula_request", "match"),
    [
        (
            DerivedColumnFormula("age", "[age]"),
            "已存在",
        ),
        (
            DerivedColumnFormula("unsafe", 'PYTHON("[age]")'),
            "未知函数",
        ),
        (
            DerivedColumnFormula("easyqcid", "[age]"),
            "easyqcid",
        ),
        (None, "DerivedColumnFormula"),
    ],
)
def test_derive_subject_column_rejects_invalid_request_without_writing(
    tmp_path,
    formula_request,
    match,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    table_path = projects.current_project.table_dir / "easyqc_all.csv"
    before = table_path.read_bytes()

    with pytest.raises(ConfigurationError, match=match):
        service.derive_subject_column(formula_request)

    assert table_path.read_bytes() == before
    pd.testing.assert_frame_equal(service.subjects(), _subjects())


def test_derive_subject_column_failed_row_policy_keeps_csv_byte_identical(
    tmp_path,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(
        pd.DataFrame(
            {
                "easyqcid": ["SUB001", "SUB002"],
                "label": ["4", "bad"],
            }
        ),
        notify=False,
    )
    table_path = projects.current_project.table_dir / "easyqc_all.csv"
    before = table_path.read_bytes()
    request = DerivedColumnFormula(
        "identifier",
        "VALUE([label])",
    )

    with pytest.raises(ConfigurationError, match=r"1 行"):
        service.derive_subject_column(request)

    assert table_path.read_bytes() == before


@pytest.mark.parametrize(
    "frame",
    [
        pd.DataFrame({"easyqcid": ["SUB001", "SUB001"]}),
        pd.DataFrame({"easyqcid": ["SUB001", " "]}),
        pd.DataFrame({"subject": ["SUB001"]}),
    ],
)
def test_subject_configuration_rejects_unsafe_identity(tmp_path, frame) -> None:
    service, _ = _service(tmp_path)

    with pytest.raises(ConfigurationError):
        service.replace_subjects(frame)


def test_subject_merge_and_constant_column_collisions_fail_loud(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.replace_subjects(_subjects())
    service.set_constant("DATA_ROOT", "/data")

    with pytest.raises(ConfigurationError, match="列重名: site"):
        service.merge_subjects(
            pd.DataFrame({"easyqcid": ["SUB001"], "site": ["changed"]}),
            mode="columns",
        )
    with pytest.raises(ConfigurationError, match="列重名"):
        service.set_constant("site", "bad")
    with pytest.raises(ConfigurationError, match="常量"):
        service.replace_subjects(
            pd.DataFrame({"easyqcid": ["SUB001"], "DATA_ROOT": ["shadow"]})
        )


def test_project_constant_add_and_update_use_first_name_rule(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.replace_subjects(_subjects())
    service.add_constant("DATA_ROOT", "/first")

    with pytest.raises(ConfigurationError, match="DATA_ROOT"):
        service.add_constant("DATA_ROOT", "/second")

    service.update_constant("DATA_ROOT", "DATA_ROOT", "/edited")
    service.add_constant("OUTPUT_ROOT", "/output")
    with pytest.raises(ConfigurationError, match="OUTPUT_ROOT"):
        service.update_constant("DATA_ROOT", "OUTPUT_ROOT", "/renamed")

    assert service.constants() == {
        "DATA_ROOT": "/edited",
        "OUTPUT_ROOT": "/output",
    }


def test_failed_settings_commit_restores_in_memory_and_disk(monkeypatch, tmp_path) -> None:
    service, projects = _service(tmp_path)
    before = projects.current_project.settings_path.read_text(encoding="utf-8")
    real_save = FileUtils.safe_json_save

    def fail_settings(path, data, indent=4):
        if path == projects.current_project.settings_path:
            raise OSError("settings replace failed")
        return real_save(path, data, indent)

    monkeypatch.setattr(FileUtils, "safe_json_save", fail_settings)

    with pytest.raises(OSError, match="settings replace failed"):
        service.set_constant("DATA_ROOT", "/data")
    assert "DATA_ROOT" not in service.constants()
    assert projects.current_project.settings_path.read_text(encoding="utf-8") == before


def test_module_add_move_import_collision_and_atomic_export(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.add_module("AnatQC", "Anatomical QC")
    service.add_module("FuncQC", "Functional QC")

    assert service.move_module("FuncQC", -1)
    assert [module.name for module in service.modules()][1] == "FuncQC"

    imported = {
        "name": "ImportedQC",
        "label": "Imported QC",
        "rater": "external",
        "easyqcid": "SUB999",
        "watch_mode": False,
        "scores": {"1": {"label": "Quality", "num": "A,B", "num_": "A,B", "value": "A"}},
        "tags": {"1": {"label": "Artifact", "value": True}},
        "code": "freeview {image}",
        "interper": "shell",
        "control": True,
        "select_filter": None,
        "showing": True,
        "code_exe": {"0": "old"},
        "time": "2026-01-01 00:00:00",
        "notes": "old",
        "button": {},
    }
    service.import_module_payload(imported)
    module = next(item for item in service.modules() if item.name == "ImportedQC")
    assert module.easyqcid is None
    assert module.notes is None
    assert module.scores["1"].value is None
    assert module.tags["1"].value is False

    with pytest.raises(ConfigurationError, match="模块已存在: "):
        service.import_module_payload(imported)

    output = tmp_path / "exports" / "module.json"
    service.export_module("ImportedQC", output)
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["rater"] is None
    assert payload["easyqcid"] is None


def test_create_module_rejects_duplicate_name_case_insensitively(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.add_module("AnatQC", "Anatomical QC")

    with pytest.raises(ConfigurationError, match="模块已存在: anatqc"):
        service.create_module(QCModule(name="anatqc", label="Same module"))
    assert [module.name for module in service.modules()].count("AnatQC") == 1


def test_suggest_module_name_finds_free_copy_and_strips_numeric_suffix(
    tmp_path,
) -> None:
    service, _ = _service(tmp_path)
    service.add_module("AnatQC", "Anatomical QC")

    assert service.suggest_module_name("AnatQC") == "AnatQC_2"
    service.add_module("AnatQC_2", "Copy")
    assert service.suggest_module_name("AnatQC") == "AnatQC_3"
    assert service.suggest_module_name("AnatQC_2") == "AnatQC_3"
    assert service.suggest_module_name("   ") is None


def _external_service(tmp_path) -> ConfigurationService:
    """Second instance over the same registry: emulates another process."""

    other = ConfigurationService(
        ProjectService(tmp_path / "projects.json"), TableService()
    )
    other.load_project("SAMPLE")
    return other


def test_additive_writes_heal_one_external_disk_write(tmp_path) -> None:
    service, _ = _service(tmp_path)
    # 另一进程改写磁盘后，本实例内存过期：旧实现此时任何提交都会
    # 报 "Project settings changed on disk before commit" 死循环。
    _external_service(tmp_path).add_module("ExternalQC", "External")
    assert "ExternalQC" not in [m.name for m in service.modules()]

    service.import_module_payload(
        {"name": "FromTemplate", "label": "From template"}
    )
    service.add_module("QuickAdd", "Quick")
    service.create_module(QCModule(name="AsNew", label="As new"))
    service.add_constant("EXT_CONST", "value")

    names = [m.name for m in service.modules()]
    assert names[-3:] == ["FromTemplate", "QuickAdd", "AsNew"]
    assert "ExternalQC" in names  # 外部改动原样保留
    assert service.constants() == {"EXT_CONST": "value"}


def test_additive_write_after_heal_still_rejects_external_duplicate(
    tmp_path,
) -> None:
    service, _ = _service(tmp_path)
    _external_service(tmp_path).add_module("Dup", "Duplicated")

    with pytest.raises(ConfigurationError, match="模块已存在: Dup"):
        service.add_module("Dup", "Duplicated")
    assert [m.name for m in service.modules()].count("Dup") == 1


def test_moving_a_constant_changes_only_the_order(tmp_path) -> None:
    service, _ = _service(tmp_path)
    for name in ("a", "b", "c", "d"):
        service.add_constant(name, f"/{name}")
    service.update_constant("b", "b", "{d}/b")
    values = service.constant_values()

    assert service.move_constant("d", 0)
    assert list(service.constants()) == ["d", "a", "b", "c"]
    assert service.move_constant("d", 2)
    assert service.move_constant("a", 99)
    assert list(service.constants()) == ["b", "d", "c", "a"]
    assert not service.move_constant("b", 0)
    assert service.constant_values() == values

    # Another start of EasyQC reads the same order; renaming keeps it.
    assert list(_external_service(tmp_path).constants()) == ["b", "d", "c", "a"]
    service.update_constant("d", "z", "/d")
    assert list(service.constants()) == ["b", "z", "c", "a"]
    with pytest.raises(ConfigurationError, match="gone"):
        service.move_constant("gone", 0)


def test_moving_a_constant_never_overwrites_a_change_made_elsewhere(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.add_constant("a", "/a")
    service.add_constant("b", "/b")
    _external_service(tmp_path).update_constant("a", "a", "/changed")

    with pytest.raises(ProjectDiskStateConflictError):
        service.move_constant("b", 0)
    assert _external_service(tmp_path).constants() == {"a": "/changed", "b": "/b"}


def test_add_constant_after_heal_still_rejects_external_duplicate(
    tmp_path,
) -> None:
    service, _ = _service(tmp_path)
    _external_service(tmp_path).add_constant("TAKEN", "1")

    with pytest.raises(ConfigurationError, match="常量已存在"):
        service.add_constant("TAKEN", "2")
    assert service.constants() == {"TAKEN": "1"}


def test_replace_write_keeps_conflict_loud_without_healing(
    tmp_path,
) -> None:
    service, _ = _service(tmp_path)
    service.add_module("AnatQC", "Anatomical QC")
    _external_service(tmp_path).add_module("ExternalQC", "External")

    # 替换类写入不做自动重载重试：外部同名模块的修改不允许被静默覆盖。
    # 磁盘上的模块目录多了一个，报的是目录变了（镜像本身不参与比对）。
    edited = next(m for m in service.modules() if m.name == "AnatQC")
    edited.label = "Edited"
    with pytest.raises(
        ConfigurationError,
        match="项目的模块目录在这次保存开始之前被改过",
    ):
        service.save_module(edited, original_name="AnatQC")


def test_reload_settings_refreshes_memory_from_disk(tmp_path) -> None:
    service, _ = _service(tmp_path)
    _external_service(tmp_path).add_module("ExternalQC", "External")

    service.project_service.reload_settings()

    assert "ExternalQC" in [m.name for m in service.modules()]
    assert service.project_service.current_project.name == "SAMPLE"


def test_settings_mirror_diverged_from_catalog_no_longer_deadlocks(
    tmp_path,
) -> None:
    """设置 JSON 的 qcmodule 镜像与 modules/ 目录不一致（外部半写/pull
    只重写一侧）时，旧实现即使重启应用、即使 reload 重试也会永久死锁在
    同一句 "Project settings changed on disk before commit"；现在重读时以
    模块目录为准修复镜像，追加写入可以收敛。"""

    service, projects = _service(tmp_path)
    project = projects.current_project
    settings = json.loads(project.settings_path.read_text(encoding="utf-8"))
    settings["qcmodule"]["1"]["label"] = "Mirror-only edit"
    project.settings_path.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 重启应用等价于新实例重新加载
    fresh = ConfigurationService(
        ProjectService(tmp_path / "projects.json"), TableService()
    )
    fresh.load_project("SAMPLE")
    fresh.import_module_payload({"name": "FromTemplate", "label": "T"})

    names = [m.name for m in fresh.modules()]
    assert "example" in names and "FromTemplate" in names
    repaired = json.loads(project.settings_path.read_text(encoding="utf-8"))
    catalog_labels = {
        json.loads(path.read_text(encoding="utf-8"))["module"]["name"]: (
            json.loads(path.read_text(encoding="utf-8"))["module"]["label"]
        )
        for path in sorted((project.path / "modules").glob("*.json"))
    }
    for payload in repaired["qcmodule"].values():
        assert catalog_labels[payload["name"]] == payload["label"]
    assert "Mirror-only edit" not in catalog_labels.values()


def _module_file_of(projects, name) -> Path:
    for path in sorted((projects.current_project.path / "modules").glob("*.json")):
        if json.loads(path.read_text(encoding="utf-8"))["module"]["name"] == name:
            return path
    raise AssertionError(f"no module file named {name}")


def _reread_the_project(projects) -> None:
    """What the user's “刷新项目” does at the service layer: read it from disk again."""

    projects.commit_load(projects.prepare_load("SAMPLE"))


@pytest.mark.parametrize("hand_change", ["deleted", "added"])
def test_module_form_save_goes_through_after_a_refresh_on_a_hand_edited_catalog(
    tmp_path,
    hand_change,
) -> None:
    """R-7 的后半：模块文件被手删 / 手加之后，设置里的 qcmodule 镜像还留着旧目录。
    没刷新时保存照旧被拒，报的是模块目录变了；点了“刷新项目”之后要能存进去。
    原来即使重启应用，保存模块表单也永远报 "Project settings changed on disk
    before commit"。"""

    service, projects = _service(tmp_path)
    service.add_module("AnatQC", "Anatomical QC")
    anat = _module_file_of(projects, "AnatQC")
    if hand_change == "deleted":
        anat.unlink()
        expected_names = {"example"}
    else:
        added = anat.with_name(f"{uuid4()}.json")
        payload = json.loads(anat.read_text(encoding="utf-8"))
        payload["module_id"] = added.stem
        payload["module"]["name"] = "FuncQC"
        payload["display_order"] = 15
        added.write_text(json.dumps(payload, ensure_ascii=False, indent=4), encoding="utf-8")
        expected_names = {"example", "AnatQC", "FuncQC"}
    settings_path = projects.current_project.settings_path
    disk_before = settings_path.read_bytes()

    edited = next(m for m in service.modules() if m.name == "example")
    edited.label = "Edited"
    with pytest.raises(
        ConfigurationError,
        match="项目的模块目录在这次保存开始之前被改过",
    ):
        service.save_module(edited, original_name="example")
    assert settings_path.read_bytes() == disk_before

    _reread_the_project(projects)
    edited = next(m for m in service.modules() if m.name == "example")
    edited.label = "Edited"
    service.save_module(edited, original_name="example")

    assert {m.name for m in service.modules()} == expected_names
    mirror = json.loads(settings_path.read_text(encoding="utf-8"))["qcmodule"]
    assert {payload["name"] for payload in mirror.values()} == expected_names
    assert next(m for m in service.modules() if m.name == "example").label == "Edited"


def test_remove_project_only_unregisters_it(tmp_path) -> None:
    service, projects = _service(tmp_path)
    project_path = projects.current_project.path

    service.remove_project("SAMPLE")

    assert service.projects() == ()
    assert project_path.exists()


def test_project_entries_are_detached_and_include_path_and_open_state(tmp_path) -> None:
    service, projects = _service(tmp_path)
    service.create_project("SECOND", tmp_path)
    service.load_project("SAMPLE")

    entries = service.project_entries()

    assert tuple(entry.name for entry in entries) == ("SAMPLE", "SECOND")
    assert entries[0].path == projects.registry.projects["SAMPLE"].path
    assert entries[0].is_current
    assert entries[0].is_most_recent
    assert not entries[1].is_current
    assert not entries[1].is_most_recent
    assert service.current_project.name == "SAMPLE"
    assert service.projects() == ("SAMPLE", "SECOND")


def test_configuration_snapshot_is_detached_from_authoritative_subjects(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.replace_subjects(_subjects())

    snapshot = service.snapshot()
    snapshot.subjects.loc[0, "site"] = "changed-only-in-snapshot"

    assert snapshot.current_project_name == "SAMPLE"
    assert snapshot.projects == ("SAMPLE",)
    assert len(snapshot.modules) == 1
    assert service.subjects().loc[0, "site"] == "A"


def test_list_import_draft_readers_do_not_mutate_the_active_table(tmp_path) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects())
    table_path = projects.current_project.table_dir / "easyqc_all.csv"
    before_bytes = table_path.read_bytes()

    folder = tmp_path / "incoming-folders"
    (folder / "SUB004").mkdir(parents=True)
    (folder / "SUB003").mkdir()
    (folder / "ignored.txt").write_text("not a directory", encoding="utf-8")
    csv_path = tmp_path / "incoming.csv"
    pd.DataFrame(
        {"easyqcid": ["SUB005"], "site": ["C"], "scanner_model": ["Prisma"]}
    ).to_csv(csv_path, index=False)

    folder_draft = service.draft_from_folder(folder, "easyqcid")
    file_draft = service.draft_from_file(csv_path)
    text_draft = service.draft_from_text("SUB006, SUB007\nSUB008", "easyqcid")

    assert folder_draft.to_dict("list") == {"easyqcid": ["SUB003", "SUB004"]}
    assert file_draft.to_dict("records") == [
        {"easyqcid": "SUB005", "site": "C", "scanner_model": "Prisma"}
    ]
    assert text_draft["easyqcid"].tolist() == ["SUB006", "SUB007", "SUB008"]
    pd.testing.assert_frame_equal(service.subjects(), _subjects())
    assert table_path.read_bytes() == before_bytes


def test_file_import_drafts_preserve_text_easyqcid_for_csv_and_excel(
    tmp_path,
    monkeypatch,
) -> None:
    service, _projects = _service(tmp_path)
    csv_path = tmp_path / "incoming.csv"
    csv_path.write_text(
        "easyqcid,visit\n001,1\n01-A,2\n",
        encoding="utf-8",
    )
    excel_path = tmp_path / "incoming.xlsx"
    excel_path.write_bytes(b"synthetic workbook placeholder")
    read_excel_calls = []

    def fake_read_excel(path, **kwargs):
        read_excel_calls.append((path, kwargs))
        return pd.DataFrame(
            {"easyqcid": ["001", "01-A"], "visit": [1, 2]}
        )

    monkeypatch.setattr(
        "core.configuration_service.pd.read_excel",
        fake_read_excel,
    )

    csv_draft = service.draft_from_file(csv_path)
    excel_draft = service.draft_from_file(excel_path)

    assert csv_draft["easyqcid"].tolist() == ["001", "01-A"]
    assert csv_draft["visit"].tolist() == [1, 2]
    assert excel_draft["easyqcid"].tolist() == ["001", "01-A"]
    assert excel_draft["visit"].tolist() == [1, 2]
    assert read_excel_calls[0][0] == excel_path
    converter = read_excel_calls[0][1]["converters"]["easyqcid"]
    assert converter("NA") == "NA"
    assert converter("001") == "001"
    assert converter(7) == 7


def test_file_import_draft_reads_tsv_with_text_easyqcid(tmp_path) -> None:
    service, _projects = _service(tmp_path)
    tsv_path = tmp_path / "incoming.tsv"
    tsv_path.write_text(
        "easyqcid\tvisit\n001\t1\n01-A\t2\n",
        encoding="utf-8",
    )

    tsv_draft = service.draft_from_file(tsv_path)

    assert tsv_draft["easyqcid"].tolist() == ["001", "01-A"]
    assert tsv_draft["visit"].tolist() == [1, 2]


_TABLE_SUFFIXES = [".csv", ".tsv", ".xlsx"]


def _write_import_table(path, header, rows) -> None:
    """Write text cells as csv, tsv or xlsx; ``None`` marks a blank cell."""

    if path.suffix == ".xlsx":
        openpyxl = pytest.importorskip("openpyxl")
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.append(list(header))
        for row in rows:
            sheet.append(["" if value is None else value for value in row])
        workbook.save(path)
        return
    separator = "," if path.suffix == ".csv" else "\t"
    lines = [separator.join(header)]
    lines.extend(
        separator.join("" if value is None else value for value in row)
        for row in rows
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _plain_read(path) -> pd.DataFrame:
    """What ``draft_from_file`` returned before leading zeros were kept."""

    converters = {"easyqcid": lambda value: value}
    if path.suffix == ".tsv":
        frame = pd.read_csv(path, sep="\t", encoding="utf-8", converters=converters)
    elif path.suffix == ".xlsx":
        frame = pd.read_excel(path, converters=converters)
    else:
        frame = pd.read_csv(path, encoding="utf-8", converters=converters)
    frame.columns = [str(column).strip() for column in frame.columns]
    return frame.reset_index(drop=True)


@pytest.mark.parametrize("suffix", _TABLE_SUFFIXES)
def test_file_import_draft_keeps_leading_zero_codes_as_text(tmp_path, suffix) -> None:
    """M-15: pandas read ``0055`` as 55 in every table format, xlsx text cells too."""
    service, _projects = _service(tmp_path)
    source = tmp_path / f"incoming{suffix}"
    _write_import_table(
        source,
        ["easyqcid", "site", "code", "age"],
        [
            ["S1", "A", "0055", "29"],
            ["S2", "B", "0066", "30"],
            ["S3", "A", "3", "31"],
        ],
    )

    draft = service.draft_from_file(source)

    assert draft["code"].dtype == object
    assert draft["code"].tolist() == ["0055", "0066", "3"]
    assert draft["age"].dtype == "int64"
    assert draft["age"].tolist() == [29, 30, 31]
    assert draft["site"].tolist() == ["A", "B", "A"]
    assert draft["easyqcid"].tolist() == ["S1", "S2", "S3"]


@pytest.mark.parametrize("suffix", _TABLE_SUFFIXES)
def test_file_import_draft_without_leading_zero_tokens_reads_as_before(
    tmp_path, suffix
) -> None:
    service, _projects = _service(tmp_path)
    source = tmp_path / f"plain{suffix}"
    _write_import_table(
        source,
        [
            "easyqcid", "age", "score", "site", "mixed", "blank_age", "blank_site",
            "empty", "decimal", "negative_decimal", "scientific", "zeros",
        ],
        [
            ["S1", "29", "1.5", "A", "1", None, "A", None, "0.55", "-0.5", "0e5", "0"],
            ["S2", "30", "2", "B", "007", "30", None, None, "00.5", "-1.5", "5", "7"],
            ["S3", "31", "3.25", "A", "x", "31", "B", None, "0", "0", "0.5e1", "10"],
        ],
    )

    draft = service.draft_from_file(source)

    # Column by column the same types and values as plain pandas inference,
    # except that integers with a blank among them stay integers.
    expected = _plain_read(source)
    assert expected["blank_age"].dtype == "float64"
    expected["blank_age"] = expected["blank_age"].astype("Int64")
    pd.testing.assert_frame_equal(draft, expected)
    assert draft["age"].dtype == "int64"
    # pandas keeps a column it cannot convert whole as text, zeros included.
    assert draft["mixed"].tolist() == ["1", "007", "x"]
    assert draft["decimal"].dtype == "float64"
    assert draft["zeros"].dtype == "int64"
    assert draft["empty"].dtype == "float64"


def test_file_import_draft_reads_a_number_column_as_text_when_any_cell_keeps_zeros(
    tmp_path,
) -> None:
    """D15-A: one leading-zero integer cell makes its number column text, whole."""
    service, _projects = _service(tmp_path)
    source = tmp_path / "boundaries.csv"
    source.write_text(
        "easyqcid,padded,partial,single,blanks,signed,plus,double_zero,spaced,quoted,"
        "mixed,decimal,negative_decimal,scientific,zeros,empty\n"
        'S1,0055,0055,12,0055,-007,+007,00, 0055,"0055",1,0.55,-0.5,0e5,0,\n'
        'S2,007,12,007,,12,12,12,0066 ,"007",007,00.5,-1.5,0E5,7,\n'
        'S3,0000,007,30,007,-008,3,3,\t0055,12,x,0,0,0.5e1,10,\n',
        encoding="utf-8",
    )

    draft = service.draft_from_file(source)

    # Written zeros pandas would drop: the column becomes text as written.
    assert draft["padded"].tolist() == ["0055", "007", "0000"]
    assert draft["partial"].tolist() == ["0055", "12", "007"]
    assert draft["single"].tolist() == ["12", "007", "30"]
    assert draft["signed"].tolist() == ["-007", "12", "-008"]
    assert draft["plus"].tolist() == ["+007", "12", "3"]
    assert draft["double_zero"].tolist() == ["00", "12", "3"]
    assert draft["spaced"].tolist() == [" 0055", "0066 ", "\t0055"]
    assert draft["quoted"].tolist() == ["0055", "007", "12"]
    assert draft["blanks"].dtype == object
    assert draft["blanks"].iloc[[0, 2]].tolist() == ["0055", "007"]
    assert pd.isna(draft["blanks"].iloc[1])
    assert [
        draft[name].dtype == object
        for name in ("padded", "partial", "single", "signed", "plus", "double_zero")
    ] == [True] * 6
    # No redundant zero, or not an integer: pandas inference stands.
    assert draft["decimal"].dtype == "float64"
    assert draft["decimal"].tolist() == [0.55, 0.5, 0.0]
    assert draft["negative_decimal"].tolist() == [-0.5, -1.5, 0.0]
    assert draft["scientific"].tolist() == [0.0, 0.0, 5.0]
    assert draft["zeros"].dtype == "int64"
    assert draft["zeros"].tolist() == [0, 7, 10]
    assert draft["empty"].dtype == "float64"
    assert draft["empty"].isna().all()
    # A column pandas keeps as text keeps its zeros already; it is left alone.
    assert draft["mixed"].tolist() == ["1", "007", "x"]


def test_file_import_draft_xlsx_reread_sees_written_cells_like_a_text_read(
    tmp_path, monkeypatch
) -> None:
    """The second xlsx read passes only ``converters`` and decides like ``dtype=str``."""
    openpyxl = pytest.importorskip("openpyxl")
    source = tmp_path / "cells.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["easyqcid", "text_code", "blank_code", "number_code", "mixed_cells", "age"])
    sheet.append(["S1", "0055", "0055", 55, 1, 29])
    sheet.append(["S2", "007", None, 7, "007", 30])
    sheet.append(["S3", "3", "007", 3, "x", 31])
    workbook.save(source)
    as_text = pd.read_excel(source, dtype=str)
    service, _projects = _service(tmp_path)
    calls = []
    read_excel = pd.read_excel

    def recording_read_excel(path, **kwargs):
        frame = read_excel(path, **kwargs)
        # A copy: the draft is built by swapping columns of the first frame.
        calls.append((kwargs, frame.copy(deep=True)))
        return frame

    monkeypatch.setattr(pd, "read_excel", recording_read_excel)

    draft = service.draft_from_file(source)

    assert [sorted(kwargs) for kwargs, _frame in calls] == [["converters"], ["converters"]]
    reread = calls[1][1]
    # Text cells arrive as written, number cells as numbers, blank cells as missing.
    assert reread["text_code"].tolist() == ["0055", "007", "3"]
    assert reread["number_code"].dtype == "int64"
    assert reread["number_code"].tolist() == [55, 7, 3]
    assert pd.isna(reread["blank_code"].iloc[1])
    first = calls[0][1]
    numeric = [
        name for name in first.columns
        if pd.api.types.is_numeric_dtype(first[name].dtype)
    ]
    assert (
        leading_zero_text_columns(reread.loc[:, numeric])
        == leading_zero_text_columns(as_text.loc[:, numeric])
        == ("text_code", "blank_code")
    )
    assert draft["text_code"].tolist() == ["0055", "007", "3"]
    assert draft["blank_code"].iloc[[0, 2]].tolist() == ["0055", "007"]
    assert pd.isna(draft["blank_code"].iloc[1])
    assert draft["number_code"].tolist() == [55, 7, 3]
    assert draft["age"].tolist() == [29, 30, 31]
    # Number and text cells in one column: pandas kept the written "007", so
    # the column is left alone, number cell included.
    assert draft["mixed_cells"].tolist() == [1, "007", "x"]
    assert isinstance(draft["mixed_cells"].iloc[0], int)


def test_leading_zero_code_stays_text_when_a_draft_replaces_the_list(tmp_path) -> None:
    service, projects = _service(tmp_path)
    source = tmp_path / "incoming.tsv"
    _write_import_table(
        source,
        ["easyqcid", "site", "code", "age"],
        [["S1", "A", "0055", "29"], ["S2", "B", "0066", "30"]],
    )
    draft = service.draft_from_file(source)

    service.import_subjects(draft, mode="replace", conflict_policy=None, notify=False)

    stored = ConfigurationService(projects, TableService()).subjects()
    assert stored["code"].tolist() == ["0055", "0066"]
    assert stored["age"].tolist() == [29, 30]
    types_path = projects.current_project.table_dir / "easyqc_all.csv.types.json"
    catalog = json.loads(types_path.read_text(encoding="utf-8"))
    assert [
        schema["preserved"].get("code", {}).get("kind")
        for schema in catalog["versions"].values()
    ] == ["text"]


@pytest.mark.parametrize(
    "suffix, reader", [(".csv", "read_csv"), (".tsv", "read_csv"), (".xlsx", "read_excel")]
)
def test_file_import_draft_fails_loud_when_the_text_reread_fails(
    tmp_path, monkeypatch, suffix, reader
) -> None:
    source = tmp_path / f"incoming{suffix}"
    _write_import_table(source, ["easyqcid", "code"], [["S1", "0055"], ["S2", "007"]])
    service, _projects = _service(tmp_path)
    real_reader = getattr(pd, reader)
    calls = []

    def failing_second_read(path, *args, **kwargs):
        calls.append(path)
        if len(calls) == 2:
            raise OSError("injected text reread failure")
        return real_reader(path, *args, **kwargs)

    monkeypatch.setattr(pd, reader, failing_second_read)

    with pytest.raises(ConfigurationError, match="读取导入文件失败"):
        service.draft_from_file(source)


def test_file_import_draft_fails_loud_when_the_text_reread_has_other_rows(
    tmp_path, monkeypatch
) -> None:
    """A file rewritten between the two reads must not give a misaligned draft."""
    source = tmp_path / "incoming.csv"
    source.write_text("easyqcid,code\nS1,0055\nS2,007\nS3,3\n", encoding="utf-8")
    service, _projects = _service(tmp_path)
    read_csv = pd.read_csv

    def shorter_text_reread(*args, **kwargs):
        frame = read_csv(*args, **kwargs)
        return frame.iloc[:-1] if kwargs.get("dtype") is str else frame

    monkeypatch.setattr(pd, "read_csv", shorter_text_reread)

    with pytest.raises(ConfigurationError, match="读取导入文件失败"):
        service.draft_from_file(source)


def test_import_subject_csv_preserves_leading_zero_easyqcid(tmp_path) -> None:
    service, _projects = _service(tmp_path)
    source = tmp_path / "subjects.csv"
    source.write_text(
        "easyqcid,visit\n001,1\n01-A,2\n",
        encoding="utf-8",
    )

    service.import_subject_csv(source)

    result = service.subjects()
    assert result["easyqcid"].tolist() == ["001", "01-A"]
    assert result["visit"].tolist() == [1, 2]


def test_list_import_draft_readers_fail_loud_on_invalid_sources(tmp_path) -> None:
    service, _projects = _service(tmp_path)
    unsupported = tmp_path / "incoming.json"
    unsupported.write_text("{}", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="目录"):
        service.draft_from_folder(tmp_path / "missing", "easyqcid")
    with pytest.raises(ConfigurationError, match="格式"):
        service.draft_from_file(unsupported)
    with pytest.raises(ConfigurationError, match="为空"):
        service.draft_from_text("  , \n", "easyqcid")
    with pytest.raises(ConfigurationError, match="字段名"):
        service.draft_from_text("SUB001", "not a valid field")


def _folder_match_tree(tmp_path):
    root = tmp_path / "pattern-root"
    (root / "direct_T1").mkdir(parents=True)
    (root / "direct_report.txt").write_text("direct", encoding="utf-8")
    (root / "siteA" / "sub01").mkdir(parents=True)
    (root / "siteA" / "sub01" / "scan_T1.nii.gz").write_text(
        "scan",
        encoding="utf-8",
    )
    (root / "siteA" / "sub01" / "notes.txt").write_text(
        "notes",
        encoding="utf-8",
    )
    (root / "siteB" / "sub02" / "QC_T1_folder").mkdir(parents=True)
    (root / "siteB" / "sub02" / "scan_T2.nii").write_text(
        "scan",
        encoding="utf-8",
    )
    return root


def _folder_request(**changes):
    from models.folder_match import FolderMatchRequest

    values = {
        "target_kind": "both",
        "match_kind": "contains",
        "pattern": "T1",
        "scope": "all",
        "exact_depth": 1,
        "item_column": "matched_item",
        "parent_column": "relative_parent",
    }
    values.update(changes)
    return FolderMatchRequest(**values)


@pytest.mark.parametrize(
    ("match_kind", "pattern", "target_kind", "expected"),
    [
        (
            "starts_with",
            "scan_",
            "file",
            {"scan_T1.nii.gz", "scan_T2.nii"},
        ),
        ("ends_with", ".nii.gz", "file", {"scan_T1.nii.gz"}),
        (
            "contains",
            "T1",
            "both",
            {"direct_T1", "scan_T1.nii.gz", "QC_T1_folder"},
        ),
        (
            "wildcard",
            "scan_T?.nii*",
            "file",
            {"scan_T1.nii.gz", "scan_T2.nii"},
        ),
        ("regex", r"^QC_.*_folder$", "directory", {"QC_T1_folder"}),
    ],
)
def test_folder_pattern_reader_supports_all_match_and_target_kinds(
    tmp_path,
    match_kind,
    pattern,
    target_kind,
    expected,
) -> None:
    service, _projects = _service(tmp_path)
    root = _folder_match_tree(tmp_path)
    request = _folder_request(
        match_kind=match_kind,
        pattern=pattern,
        target_kind=target_kind,
    )

    result = service.draft_from_folder_matches(root, request)

    assert set(result["matched_item"]) == expected


def test_folder_pattern_reader_supports_direct_exact_all_and_optional_parent(
    tmp_path,
) -> None:
    service, _projects = _service(tmp_path)
    root = _folder_match_tree(tmp_path)

    direct = service.draft_from_folder_matches(
        root,
        _folder_request(
            scope="direct",
            match_kind="starts_with",
            pattern="direct_",
        ),
    )
    exact = service.draft_from_folder_matches(
        root,
        _folder_request(
            target_kind="file",
            scope="exact",
            exact_depth=3,
            match_kind="ends_with",
            pattern=".nii",
        ),
    )
    all_without_parent = service.draft_from_folder_matches(
        root,
        _folder_request(
            target_kind="file",
            match_kind="starts_with",
            pattern="scan_",
            parent_column=None,
        ),
    )

    assert direct.to_dict("records") == [
        {"relative_parent": "", "matched_item": "direct_T1"},
        {"relative_parent": "", "matched_item": "direct_report.txt"},
    ]
    assert exact.to_dict("records") == [
        {"relative_parent": "siteB/sub02", "matched_item": "scan_T2.nii"}
    ]
    assert all_without_parent.to_dict("records") == [
        {"matched_item": "scan_T1.nii.gz"},
        {"matched_item": "scan_T2.nii"},
    ]


def test_folder_pattern_reader_rejects_invalid_regex_and_empty_result(
    tmp_path,
) -> None:
    service, _projects = _service(tmp_path)
    root = _folder_match_tree(tmp_path)

    with pytest.raises(ConfigurationError, match="正则"):
        service.draft_from_folder_matches(
            root,
            _folder_request(match_kind="regex", pattern="("),
        )
    with pytest.raises(ConfigurationError, match="匹配"):
        service.draft_from_folder_matches(
            root,
            _folder_request(pattern="NEVER_MATCHES"),
        )


def test_folder_pattern_reader_skips_symbolic_links(tmp_path) -> None:
    service, _projects = _service(tmp_path)
    root = _folder_match_tree(tmp_path)
    link = root / "linked_T1"
    try:
        link.symlink_to(root / "siteA", target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are unavailable in this environment")

    result = service.draft_from_folder_matches(
        root,
        _folder_request(pattern="T1"),
    )

    assert "linked_T1" not in set(result["matched_item"])
    assert result["matched_item"].tolist().count("scan_T1.nii.gz") == 1


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"target_kind": "link"}, "目标类型"),
        ({"match_kind": "python"}, "匹配方式"),
        ({"pattern": ""}, "匹配模式"),
        ({"scope": "nearby"}, "查找范围"),
        ({"exact_depth": 0}, "精确层级"),
        ({"item_column": "not a field"}, "字段名"),
        (
            {
                "item_column": "same_name",
                "parent_column": "same_name",
            },
            "不能相同",
        ),
    ],
)
def test_folder_match_request_rejects_ambiguous_or_unsafe_rules(
    changes,
    match,
) -> None:
    with pytest.raises((TypeError, ValueError), match=match):
        _folder_request(**changes)


def test_list_import_merge_columns_and_append_rows_use_exact_validated_easyqcid(
    tmp_path,
) -> None:
    service, _projects = _service(tmp_path)
    service.replace_subjects(
        pd.DataFrame({"easyqcid": ["SUB001", "SUB002"], "site": ["A", "B"]})
    )

    service.merge_subjects(
        pd.DataFrame({"easyqcid": ["SUB001", "SUB003"], "batch": ["X", "Y"]}),
        mode="columns",
    )
    merged = service.subjects().set_index("easyqcid")
    assert list(merged.index) == ["SUB001", "SUB002", "SUB003"]
    assert merged.loc["SUB001", "batch"] == "X"
    assert merged.loc["SUB003", "batch"] == "Y"

    service.merge_subjects(
        pd.DataFrame(
            {
                "easyqcid": ["SUB004"],
                "site": ["D"],
                "batch": ["Z"],
            }
        ),
        mode="rows",
    )
    assert service.subjects()["easyqcid"].tolist() == [
        "SUB001",
        "SUB002",
        "SUB003",
        "SUB004",
    ]


@pytest.mark.parametrize(
    "incoming, mode, match",
    [
        (pd.DataFrame({"easyqcid": ["", "SUB003"], "batch": ["X", "Y"]}), "columns", "空白"),
        (
            pd.DataFrame({"easyqcid": ["SUB003", "SUB003"], "batch": ["X", "Y"]}),
            "columns",
            "重复",
        ),
        (pd.DataFrame({"easyqcid": ["SUB001"], "site": ["changed"]}), "columns", "列重名: site"),
        (pd.DataFrame({"easyqcid": ["SUB001"], "other": ["X"]}), "rows", "重复"),
    ],
)
def test_failed_list_import_preserves_memory_and_atomic_table(
    tmp_path,
    incoming,
    mode,
    match,
) -> None:
    service, projects = _service(tmp_path)
    current = pd.DataFrame({"easyqcid": ["SUB001", "SUB002"], "site": ["A", "B"]})
    service.replace_subjects(current)
    table_path = projects.current_project.table_dir / "easyqc_all.csv"
    before_bytes = table_path.read_bytes()

    with pytest.raises(ConfigurationError, match=match):
        service.merge_subjects(incoming, mode=mode)

    pd.testing.assert_frame_equal(service.subjects(), current)
    assert table_path.read_bytes() == before_bytes


def test_module_filter_resolution_matches_table_positions_in_source_order() -> None:
    subjects = pd.DataFrame(
        {
            "easyqcid": ["SUB003", "SUB001", "SUB002"],
            "site": ["C", "A", "B"],
            "age": [27, 29, 31],
        }
    )
    expression = FilterExpression(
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
                group_id="older",
                join="all",
                conditions=(
                    FilterCondition("age", ">=", 31, "older-condition"),
                ),
            ),
        ),
    )
    table_service = TableViewService(subjects)
    expected_result = table_service.apply_state(
        table_service.default_state().with_filter(expression)
    )
    expected = tuple(
        subjects.iloc[expected_result.source_positions]["easyqcid"].tolist()
    )

    assert resolve_module_filter_identities(subjects, expression) == expected
    assert expected == ("SUB001", "SUB002")
    assert resolve_module_filter_identities(
        subjects,
        _filter_expression("site", "==", "missing"),
    ) == ()


def test_module_filter_does_not_profile_unreferenced_complete_list_columns() -> None:
    subjects = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003"],
            "site": ["A", "B", "A"],
            "unused_object_payload": [["not"], ["hashable"], ["values"]],
        }
    )
    original = subjects.copy(deep=True)

    assert resolve_module_filter_identities(
        subjects,
        _filter_expression("site", "==", "A"),
    ) == ("SUB001", "SUB003")
    pd.testing.assert_frame_equal(subjects, original)


def test_save_module_filters_are_independent_and_clear_only_selected_legacy(
    tmp_path,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    service.add_module("FuncQC", "Functional QC")
    first = next(module for module in service.modules() if module.name == "example")
    first.select_filter = "SELECT * FROM df WHERE site = 'B'"
    service.save_module(first, original_name="example")
    second = next(module for module in service.modules() if module.name == "FuncQC")
    second.select_filter = "SELECT * FROM df WHERE age >= 31"
    service.save_module(second, original_name="FuncQC")
    before = deepcopy(projects.settings["qcmodule"])

    first_matches = service.save_module_filter(
        "example",
        _filter_expression("site", "==", "A"),
    )

    after_first = projects.settings["qcmodule"]
    assert first_matches == ("SUB001",)
    assert after_first["1"]["qc_filter"] == {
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
                        "condition_id": "condition-1",
                        "enabled": True,
                    }
                ],
            }
        ],
    }
    assert after_first["1"]["select_filter"] is None
    assert {
        key: value
        for key, value in after_first["1"].items()
        if key not in {"qc_filter", "select_filter"}
    } == {
        key: value
        for key, value in before["1"].items()
        if key not in {"qc_filter", "select_filter"}
    }
    assert after_first["2"] == before["2"]
    first_after_save = deepcopy(after_first["1"])

    second_matches = service.save_module_filter(
        "FuncQC",
        _filter_expression("age", ">=", 31),
    )

    assert second_matches == ("SUB002",)
    assert projects.settings["qcmodule"]["1"] == first_after_save
    assert projects.settings["qcmodule"]["2"]["select_filter"] is None
    assert projects.settings["qcmodule"]["2"]["qc_filter"] != first_after_save[
        "qc_filter"
    ]
    persisted = json.loads(
        projects.current_project.settings_path.read_text(encoding="utf-8")
    )
    assert persisted["qcmodule"] == projects.settings["qcmodule"]


def test_save_module_filter_can_defer_events_until_gui_thread_publication(
    tmp_path,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    events = []
    projects.event_bus.subscribe(EventType.SETTINGS_SAVED, events.append)
    projects.event_bus.subscribe(EventType.MODULES_CHANGED, events.append)

    matches = service.save_module_filter(
        "example",
        _filter_expression("site", "==", "A"),
        notify=False,
    )

    assert matches == ("SUB001",)
    assert events == []

    service.publish_modules_changed()

    assert [event.type for event in events] == [
        EventType.SETTINGS_SAVED,
        EventType.MODULES_CHANGED,
    ]


def test_save_module_filter_rejects_project_switch_after_state_capture(
    tmp_path,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    captured = service.capture_settings_state()
    sample_path = projects.current_project.settings_path
    sample_before = sample_path.read_bytes()
    service.create_project("SECOND", tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    second_path = projects.current_project.settings_path
    second_before = second_path.read_bytes()

    with pytest.raises(ConfigurationError, match="project.*changed"):
        service.save_module_filter(
            "example",
            _filter_expression("site", "==", "A"),
            notify=False,
            expected_state=captured,
        )

    assert sample_path.read_bytes() == sample_before
    assert second_path.read_bytes() == second_before
    assert service.modules()[0].qc_filter is None


def test_save_module_filter_rejects_settings_change_after_state_capture(
    tmp_path,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    captured = service.capture_settings_state()
    service.set_constant("newer_value", "preserve-me")
    settings_path = projects.current_project.settings_path
    settings_before = settings_path.read_bytes()

    with pytest.raises(ConfigurationError, match="请再保存一次"):
        service.save_module_filter(
            "example",
            _filter_expression("site", "==", "A"),
            notify=False,
            expected_state=captured,
        )

    assert settings_path.read_bytes() == settings_before
    assert service.constants()["newer_value"] == "preserve-me"
    assert service.modules()[0].qc_filter is None


@pytest.mark.parametrize(
    "expression",
    [
        _filter_expression("missing_column", "==", "A"),
        _filter_expression("age", ">=", "not-a-number"),
    ],
)
def test_save_module_filter_rejects_invalid_condition_without_writing(
    tmp_path,
    expression,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    before_settings = deepcopy(dict(projects.settings))
    before_bytes = projects.current_project.settings_path.read_bytes()

    with pytest.raises(ConfigurationError):
        service.save_module_filter("example", expression)

    assert dict(projects.settings) == before_settings
    assert projects.current_project.settings_path.read_bytes() == before_bytes


def test_failed_module_filter_commit_restores_memory_and_disk(
    monkeypatch,
    tmp_path,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    before_settings = deepcopy(dict(projects.settings))
    before_bytes = projects.current_project.settings_path.read_bytes()
    real_save = FileUtils.safe_json_save

    def fail_settings(path, data, indent=4):
        if path == projects.current_project.settings_path:
            raise OSError("module filter replace failed")
        return real_save(path, data, indent)

    monkeypatch.setattr(FileUtils, "safe_json_save", fail_settings)

    with pytest.raises(OSError, match="module filter replace failed"):
        service.save_module_filter(
            "example",
            _filter_expression("site", "==", "A"),
        )

    assert dict(projects.settings) == before_settings
    assert projects.current_project.settings_path.read_bytes() == before_bytes


class _CommitScenario(NamedTuple):
    """One settings write: its precondition, the call, and whether its change landed."""

    setup: Callable[[ConfigurationService], object] | None
    run: Callable[[ConfigurationService], object]
    applied: Callable[[ConfigurationService], bool]


def _save_folders_template(service: ConfigurationService) -> None:
    service.save_code_template(
        ListGeneratorScript("python", "df = 1").named("folders")
    )


def _module_names(service: ConfigurationService) -> list[str]:
    return [module.name for module in service.modules()]


def _relabel_example_module(service: ConfigurationService) -> None:
    """Replace the example module with the copy the caller is holding.

    The copy is taken from the raw settings, not ``service.modules()``, so that
    a hook on ``service.modules`` still catches the service's own read.
    """

    held = next(
        item
        for item in service.project_service.settings["qcmodule"].values()
        if item["name"] == "example"
    )
    service.save_module(
        {**deepcopy(held), "label": "Relabelled"}, original_name="example"
    )


# 从前不带 expected_state 的每一处设置提交（M-9），按公开入口列出；模块类的
# 入口共用 _commit_module_payloads。
_COMMIT_SCENARIOS: dict[str, _CommitScenario] = {
    "add_constant": _CommitScenario(
        None,
        lambda service: service.add_constant("NEW_CONST", "value"),
        lambda service: service.constants() == {"NEW_CONST": "value"},
    ),
    "update_constant": _CommitScenario(
        lambda service: service.add_constant("KEEP", "before"),
        lambda service: service.update_constant("KEEP", "RENAMED", "edited"),
        lambda service: service.constants() == {"RENAMED": "edited"},
    ),
    "delete_constant": _CommitScenario(
        lambda service: service.add_constant("KEEP", "before"),
        lambda service: service.delete_constant("KEEP"),
        lambda service: service.constants() == {},
    ),
    "save_module": _CommitScenario(
        None,
        _relabel_example_module,
        lambda service: [module.label for module in service.modules()] == ["Relabelled"],
    ),
    "remove_module": _CommitScenario(
        lambda service: service.add_module("Extra", "Extra"),
        lambda service: service.remove_module("Extra"),
        lambda service: _module_names(service) == ["example"],
    ),
    "move_module": _CommitScenario(
        lambda service: service.add_module("Extra", "Extra"),
        lambda service: service.move_module("Extra", -1),
        lambda service: _module_names(service) == ["Extra", "example"],
    ),
    "add_module": _CommitScenario(
        None,
        lambda service: service.add_module("Added", "Added"),
        lambda service: _module_names(service) == ["example", "Added"],
    ),
    "create_module": _CommitScenario(
        None,
        lambda service: service.create_module(QCModule(name="Created", label="Created")),
        lambda service: _module_names(service) == ["example", "Created"],
    ),
    "import_module_payload": _CommitScenario(
        None,
        lambda service: service.import_module_payload(
            {"name": "Imported", "label": "Imported"}
        ),
        lambda service: _module_names(service) == ["example", "Imported"],
    ),
    "save_code_template": _CommitScenario(
        None,
        _save_folders_template,
        lambda service: [item.name for item in service.code_templates()]
        == ["folders"],
    ),
    "delete_code_template": _CommitScenario(
        _save_folders_template,
        lambda service: service.delete_code_template("folders"),
        lambda service: service.code_templates() == (),
    ),
}

_NEW_EXAMPLE_FILTER = filter_expression_to_json_object(
    _filter_expression("site", "==", "A")
)


def _save_example_filter(service: ConfigurationService) -> None:
    """The write that lands while another candidate is on its way to the commit:
    the background filter save, which captures its own state first."""

    service.save_module_filter(
        "example", _filter_expression("site", "==", "A"), notify=False,
    )


def _save_filter_and_snapshot(service, projects, landed: dict) -> None:
    if landed:
        return  # already injected; the filter save itself reads the subject table
    landed["injected"] = True
    _save_example_filter(service)
    landed["disk"] = projects.current_project.settings_path.read_bytes()
    landed["memory"] = deepcopy(dict(projects.settings))


def _filter_save_lands_before_next_commit(monkeypatch, service, projects) -> dict:
    """被测提交开始执行之前，先就地完成一次筛选保存。"""

    real_commit = service.project_service.commit_settings
    landed: dict = {}

    def racing_commit(candidate, **kwargs):
        _save_filter_and_snapshot(service, projects, landed)
        return real_commit(candidate, **kwargs)

    monkeypatch.setattr(service.project_service, "commit_settings", racing_commit)
    return landed


def _filter_save_lands_after_next_read(
    monkeypatch, service, projects, read: str
) -> dict:
    """被测提交构建候选的途中要读一次整表或模块列表（``read`` 是
    ``subjects`` 或 ``modules``）；那次读取一返回就落地一次筛选保存。"""

    real_read = getattr(service, read)
    landed: dict = {}

    def racing_read():
        result = real_read()
        _save_filter_and_snapshot(service, projects, landed)
        return result

    monkeypatch.setattr(service, read, racing_read)
    return landed


def _example_filter(settings) -> object:
    return next(
        item for item in settings["qcmodule"].values() if item["name"] == "example"
    ).get("qc_filter")


def _assert_conflict_left_only_the_filter_save(
    service, projects, landed: dict, scenario: _CommitScenario
) -> None:
    settings_path = projects.current_project.settings_path
    # 落盘的是新筛选。
    assert _example_filter(json.loads(settings_path.read_text(encoding="utf-8"))) == (
        _NEW_EXAMPLE_FILTER
    )
    # 除此之外没有别的差异：磁盘与内存都停在筛选保存刚落地的样子，
    # 被测提交自己的改动没有落地。
    assert settings_path.read_bytes() == landed["disk"]
    assert dict(projects.settings) == landed["memory"]
    assert not scenario.applied(service)


@pytest.mark.parametrize("entry_point", sorted(_COMMIT_SCENARIOS))
def test_settings_write_rejects_filter_saved_after_its_candidate_was_built(
    tmp_path,
    monkeypatch,
    entry_point,
) -> None:
    """M-9：不带 expected_state 的提交曾让内存比对恒真，把刚落地的筛选写回
    旧值。现在响亮报错、不自动重试（D9-A）；用户重试后两种改动并存。"""

    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    scenario = _COMMIT_SCENARIOS[entry_point]
    if scenario.setup is not None:
        scenario.setup(service)
    landed = _filter_save_lands_before_next_commit(monkeypatch, service, projects)

    with pytest.raises(ConfigurationError, match="请再保存一次") as conflict:
        scenario.run(service)

    # 是内存冲突，不是追加类写入会据以重载重试的磁盘冲突。
    assert not isinstance(conflict.value, ConfigurationDiskConflictError)
    _assert_conflict_left_only_the_filter_save(service, projects, landed, scenario)

    scenario.run(service)

    assert scenario.applied(service)
    assert _example_filter(projects.settings) == _NEW_EXAMPLE_FILTER
    persisted = json.loads(
        projects.current_project.settings_path.read_text(encoding="utf-8")
    )
    assert _example_filter(persisted) == _NEW_EXAMPLE_FILTER
    assert persisted["qcmodule"] == projects.settings["qcmodule"]


@pytest.mark.parametrize(
    ("entry_point", "read"),
    [
        ("add_constant", "subjects"),
        ("update_constant", "subjects"),
        ("add_module", "modules"),
        ("save_module", "modules"),
        ("remove_module", "modules"),
        ("move_module", "modules"),
    ],
)
def test_settings_write_rejects_filter_saved_while_its_candidate_was_built(
    tmp_path,
    monkeypatch,
    entry_point,
    read,
) -> None:
    """构建候选的途中还要读整表或模块列表的入口：状态必须在那次读取之前
    抓到，否则读完之后落地的筛选会被整段写回旧值。"""

    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    scenario = _COMMIT_SCENARIOS[entry_point]
    if scenario.setup is not None:
        scenario.setup(service)
    landed = _filter_save_lands_after_next_read(monkeypatch, service, projects, read)

    with pytest.raises(ConfigurationError, match="请再保存一次") as conflict:
        scenario.run(service)

    assert not isinstance(conflict.value, ConfigurationDiskConflictError)
    _assert_conflict_left_only_the_filter_save(service, projects, landed, scenario)


def test_save_module_with_the_callers_state_rejects_a_filter_saved_after_its_read(
    tmp_path,
) -> None:
    """调用方先读模块、之后才提交（探针 case B）：调用方把读取之前抓的状态传成
    ``expected_state``，读取之后落地的筛选保存不再被写回旧值。"""

    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    # 调用方在读取模块之前抓状态，然后才读到模块。
    expected_state = service.capture_settings_state()
    held = deepcopy(
        next(module for module in service.modules() if module.name == "example")
    )
    held.label = "Relabelled"
    labels = [module.label for module in service.modules()]
    _save_example_filter(service)  # 读取之后、提交之前落地
    settings_path = projects.current_project.settings_path
    landed_disk = settings_path.read_bytes()
    landed_memory = deepcopy(dict(projects.settings))

    with pytest.raises(ConfigurationError, match="请再保存一次") as conflict:
        service.save_module(held, original_name="example", expected_state=expected_state)

    # 是内存冲突；磁盘与内存都停在筛选保存刚落地的样子，调用方手里那份没有写入。
    assert not isinstance(conflict.value, ConfigurationDiskConflictError)
    assert _example_filter(json.loads(settings_path.read_text(encoding="utf-8"))) == (
        _NEW_EXAMPLE_FILTER
    )
    assert settings_path.read_bytes() == landed_disk
    assert dict(projects.settings) == landed_memory
    assert [module.label for module in service.modules()] == labels

    # 按提示再保存一次：重新抓状态、重新读模块，两种改动并存。
    expected_state = service.capture_settings_state()
    held = deepcopy(
        next(module for module in service.modules() if module.name == "example")
    )
    held.label = "Relabelled"
    service.save_module(held, original_name="example", expected_state=expected_state)
    assert [module.label for module in service.modules()] == ["Relabelled"]
    assert _example_filter(projects.settings) == _NEW_EXAMPLE_FILTER
    assert _example_filter(
        json.loads(settings_path.read_text(encoding="utf-8"))
    ) == _NEW_EXAMPLE_FILTER


def test_save_module_without_the_callers_state_writes_back_a_filter_saved_after_its_read(
    tmp_path,
) -> None:
    """对照：不传 ``expected_state`` 时 ``save_module`` 在被调用时才抓状态，它看不
    见调用方“读取 → 调用”之间的窗口，照旧不报错地把新筛选写回旧值。"""

    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    held = deepcopy(
        next(module for module in service.modules() if module.name == "example")
    )
    held.label = "Relabelled"
    _save_example_filter(service)  # 调用方读取之后、调用 save_module 之前落地
    assert _example_filter(projects.settings) == _NEW_EXAMPLE_FILTER

    service.save_module(held, original_name="example")

    assert [module.label for module in service.modules()] == ["Relabelled"]
    assert _example_filter(projects.settings) != _NEW_EXAMPLE_FILTER
    assert _example_filter(projects.settings) == _example_filter(
        json.loads(projects.current_project.settings_path.read_text(encoding="utf-8"))
    )


@pytest.mark.parametrize(
    "entry_point",
    [
        "update_constant",
        "delete_constant",
        "remove_module",
        "move_module",
        "save_code_template",
        "delete_code_template",
    ],
)
def test_settings_write_keeps_disk_conflict_loud_without_healing(
    tmp_path,
    entry_point,
) -> None:
    """替换/删除类提交遇到外部改写磁盘：照旧响亮报错，不自动重载，也不写盘。"""

    service, projects = _service(tmp_path)
    scenario = _COMMIT_SCENARIOS[entry_point]
    if scenario.setup is not None:
        scenario.setup(service)
    _external_service(tmp_path).add_constant("EXTERNAL", "external")
    settings_path = projects.current_project.settings_path
    disk_before = settings_path.read_bytes()

    with pytest.raises(ValueError, match="项目设置在这次保存开始之前被改过"):
        scenario.run(service)

    assert settings_path.read_bytes() == disk_before
    assert not scenario.applied(service)
    assert "EXTERNAL" not in service.constants()


def test_subject_row_deletion_atomically_persists_and_retains_ratings(
    tmp_path,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    rating_path = (
        projects.current_project.path
        / "RatingFiles"
        / "AnatQC"
        / "rater1"
        / "rating.json"
    )
    rating_path.parent.mkdir(parents=True)
    rating_path.write_bytes(b'{"easyqcid":"SUB001","score":"Good"}')
    rating_before = rating_path.read_bytes()
    events = []
    service.project_service.event_bus.subscribe(
        EventType.SUBJECTS_CHANGED,
        events.append,
    )

    removed = service.delete_subject_rows(("SUB001",))

    assert removed == 1
    assert service.subjects()["easyqcid"].tolist() == ["SUB002"]
    assert rating_path.read_bytes() == rating_before
    assert events and events[-1].type is EventType.SUBJECTS_CHANGED
    table_after = (
        projects.current_project.table_dir / "easyqc_all.csv"
    ).read_bytes()

    with pytest.raises(ConfigurationError, match="不存在"):
        service.delete_subject_rows(("MISSING",))

    assert (
        projects.current_project.table_dir / "easyqc_all.csv"
    ).read_bytes() == table_after
    assert rating_path.read_bytes() == rating_before


def test_subject_column_deletion_protects_identity_and_retains_ratings(
    tmp_path,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    table_path = projects.current_project.table_dir / "easyqc_all.csv"
    rating_path = (
        projects.current_project.path
        / "RatingFiles"
        / "AnatQC"
        / "rater1"
        / "rating.json"
    )
    rating_path.parent.mkdir(parents=True)
    rating_path.write_bytes(b'{"easyqcid":"SUB001","notes":"retain"}')
    rating_before = rating_path.read_bytes()

    removed = service.delete_subject_columns(("site", "age"))

    assert removed == 2
    assert service.subjects().columns.tolist() == ["easyqcid"]
    assert rating_path.read_bytes() == rating_before
    table_before = table_path.read_bytes()

    with pytest.raises(ConfigurationError, match="easyqcid"):
        service.delete_subject_columns(("easyqcid",))
    with pytest.raises(ConfigurationError, match="不存在"):
        service.delete_subject_columns(("missing",))

    assert table_path.read_bytes() == table_before
    assert rating_path.read_bytes() == rating_before


def test_subject_deletion_save_failure_leaves_table_ratings_and_events_unchanged(
    tmp_path,
    monkeypatch,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    table_path = projects.current_project.table_dir / "easyqc_all.csv"
    rating_path = (
        projects.current_project.path
        / "RatingFiles"
        / "AnatQC"
        / "rater1"
        / "rating.json"
    )
    rating_path.parent.mkdir(parents=True)
    rating_path.write_bytes(b'{"easyqcid":"SUB001","tag":true}')
    table_before = table_path.read_bytes()
    rating_before = rating_path.read_bytes()
    events = []
    service.project_service.event_bus.subscribe(
        EventType.SUBJECTS_CHANGED,
        events.append,
    )

    def fail_save(*_args, **_kwargs):
        raise OSError("synthetic table replace failure")

    monkeypatch.setattr(service.table_service, "save_table", fail_save)

    with pytest.raises(OSError, match="synthetic table replace failure"):
        service.delete_subject_rows(("SUB001",))

    assert table_path.read_bytes() == table_before
    assert rating_path.read_bytes() == rating_before
    assert events == []


def test_explicit_subject_import_append_policies_preserve_order_and_report(
    tmp_path,
) -> None:
    service, _projects = _service(tmp_path)
    current = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002"],
            "site": ["A", "B"],
            "age": [20, 30],
        }
    )
    incoming = pd.DataFrame(
        {
            "age": [31, 40],
            "site": ["B2", "C"],
            "easyqcid": ["SUB002", "SUB003"],
        }
    )
    service.replace_subjects(current, notify=False)

    preview = service.preview_subject_import(
        incoming,
        mode="append",
        conflict_policy="deduplicate",
    )
    assert preview.mode == "append"
    assert preview.conflict_policy == "deduplicate"
    assert preview.matching_identities == 1
    assert preview.new_identities == 1
    assert preview.result_rows == 3

    result = service.import_subjects(
        incoming,
        mode="append",
        conflict_policy="deduplicate",
        notify=False,
    )
    assert result == preview
    pd.testing.assert_frame_equal(
        service.subjects(),
        pd.DataFrame(
            {
                "easyqcid": ["SUB001", "SUB002", "SUB003"],
                "site": ["A", "B", "C"],
                "age": [20, 30, 40],
            }
        ),
        check_dtype=False,
    )

    service.replace_subjects(current, notify=False)
    service.import_subjects(
        incoming,
        mode="append",
        conflict_policy="replace",
        notify=False,
    )
    pd.testing.assert_frame_equal(
        service.subjects(),
        pd.DataFrame(
            {
                "easyqcid": ["SUB001", "SUB002", "SUB003"],
                "site": ["A", "B2", "C"],
                "age": [20, 31, 40],
            }
        ),
        check_dtype=False,
    )


def test_explicit_subject_import_merge_policies_avoid_suffixes_and_blank_clears(
    tmp_path,
) -> None:
    service, _projects = _service(tmp_path)
    current = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002"],
            "site": ["A", "B"],
            "age": [20, 30],
            "passed": [True, True],
        }
    )
    incoming = pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003"],
            "site": ["  ", "B2", "C"],
            "age": [0, pd.NA, 40],
            "passed": [False, pd.NA, True],
            "batch": ["X", "Y", "Z"],
        }
    )
    service.replace_subjects(current, notify=False)

    preview = service.preview_subject_import(
        incoming,
        mode="merge_columns",
        conflict_policy="preserve",
    )
    assert preview.overlapping_columns == ("site", "age", "passed")
    service.import_subjects(
        incoming,
        mode="merge_columns",
        conflict_policy="preserve",
        notify=False,
    )
    preserved = service.subjects()
    assert preserved.columns.tolist() == [
        "easyqcid",
        "site",
        "age",
        "passed",
        "batch",
    ]
    assert not any(
        str(column).endswith(("_x", "_y")) for column in preserved.columns
    )
    preserved_by_id = preserved.set_index("easyqcid")
    assert preserved_by_id.loc["SUB001", "site"] == "A"
    assert preserved_by_id.loc["SUB001", "age"] == 20
    assert bool(preserved_by_id.loc["SUB001", "passed"]) is True
    assert preserved_by_id.loc["SUB003", "site"] == "C"
    assert preserved_by_id.loc["SUB003", "batch"] == "Z"

    service.replace_subjects(current, notify=False)
    service.import_subjects(
        incoming,
        mode="merge_columns",
        conflict_policy="update",
        notify=False,
    )
    updated = service.subjects().set_index("easyqcid")
    assert updated.loc["SUB001", "site"] == "A"
    assert updated.loc["SUB001", "age"] == 0
    assert bool(updated.loc["SUB001", "passed"]) is False
    assert updated.loc["SUB002", "site"] == "B2"
    assert updated.loc["SUB002", "age"] == 30
    assert bool(updated.loc["SUB002", "passed"]) is True
    assert updated.loc["SUB003", "site"] == "C"


def test_explicit_subject_import_replace_is_atomic_and_retains_ratings(
    tmp_path,
    monkeypatch,
) -> None:
    service, projects = _service(tmp_path)
    current = pd.DataFrame(
        {"easyqcid": ["SUB001", "SUB002"], "site": ["A", "B"]}
    )
    replacement = pd.DataFrame(
        {"easyqcid": ["NEW001"], "batch": ["X"]}
    )
    service.replace_subjects(current, notify=False)
    table_path = projects.current_project.table_dir / "easyqc_all.csv"
    rating_path = (
        projects.current_project.path
        / "RatingFiles"
        / "AnatQC"
        / "rater1"
        / "rating.json"
    )
    rating_path.parent.mkdir(parents=True)
    rating_path.write_bytes(b'{"easyqcid":"SUB001","score":"Good"}')
    rating_before = rating_path.read_bytes()
    events = []
    service.project_service.event_bus.subscribe(
        EventType.SUBJECTS_CHANGED,
        events.append,
    )

    summary = service.import_subjects(
        replacement,
        mode="replace",
        conflict_policy=None,
    )
    assert summary.current_rows == 2
    assert summary.incoming_rows == 1
    assert summary.result_rows == 1
    pd.testing.assert_frame_equal(service.subjects(), replacement)
    assert rating_path.read_bytes() == rating_before
    assert len(events) == 1

    before_table = table_path.read_bytes()

    def fail_save(*_args, **_kwargs):
        raise OSError("synthetic explicit import failure")

    monkeypatch.setattr(service.table_service, "save_table", fail_save)
    with pytest.raises(OSError, match="synthetic explicit import failure"):
        service.import_subjects(
            current,
            mode="replace",
            conflict_policy=None,
        )

    assert table_path.read_bytes() == before_table
    assert rating_path.read_bytes() == rating_before
    assert len(events) == 1


@pytest.mark.parametrize(
    "incoming, mode, policy, match",
    [
        (
            pd.DataFrame(
                {"easyqcid": ["SUB003", "SUB003"], "site": ["C", "D"]}
            ),
            "append",
            "deduplicate",
            "重复",
        ),
        (
            pd.DataFrame(
                [["SUB003", "C", "D"]],
                columns=["easyqcid", "site", "site"],
            ),
            "replace",
            None,
            "重复字段",
        ),
        (
            pd.DataFrame({"other": ["C"]}),
            "append",
            "replace",
            "缺少 easyqcid",
        ),
        (
            pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}),
            "append",
            "update",
            "冲突策略",
        ),
        (
            pd.DataFrame({"easyqcid": ["SUB003"], "site": ["C"]}),
            "replace",
            "deduplicate",
            "冲突策略",
        ),
    ],
)
def test_explicit_subject_import_rejects_ambiguous_inputs_before_write(
    tmp_path,
    incoming,
    mode,
    policy,
    match,
) -> None:
    service, projects = _service(tmp_path)
    current = pd.DataFrame(
        {"easyqcid": ["SUB001", "SUB002"], "site": ["A", "B"]}
    )
    service.replace_subjects(current, notify=False)
    table_path = projects.current_project.table_dir / "easyqc_all.csv"
    before_bytes = table_path.read_bytes()

    with pytest.raises(ConfigurationError, match=match):
        service.import_subjects(
            incoming,
            mode=mode,
            conflict_policy=policy,
        )

    assert table_path.read_bytes() == before_bytes
    pd.testing.assert_frame_equal(service.subjects(), current)


def test_module_save_rejects_shell_separators_in_direct_mode(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.add_module("AnatQC", "Anatomical QC")
    module = next(item for item in service.modules() if item.name == "AnatQC")
    module.code = "freeview {image}; itksnap {image}"
    module.interper = "direct"

    with pytest.raises(ConfigurationError, match="MULTICMD"):
        service.save_module(module, original_name="AnatQC")
    stored = next(item for item in service.modules() if item.name == "AnatQC")
    assert stored.code is None

    # 同一命令切换到 Shell 解释器即可保存
    module.interper = "shell"
    service.save_module(module, original_name="AnatQC")
    stored = next(item for item in service.modules() if item.name == "AnatQC")
    assert stored.interper == "shell"


def test_module_save_allows_shell_separators_after_acknowledgement(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.add_module("AnatQC", "Anatomical QC")
    module = next(item for item in service.modules() if item.name == "AnatQC")
    module.code = "freeview {image}; itksnap {image}"
    module.interper = "direct"

    # 默认（程序调用）仍拒绝；GUI 弹框确认后带标志保存
    with pytest.raises(ConfigurationError, match="MULTICMD"):
        service.save_module(module, original_name="AnatQC")
    service.save_module(
        module,
        original_name="AnatQC",
        allow_shell_separators=True,
    )
    stored = next(item for item in service.modules() if item.name == "AnatQC")
    assert stored.code == "freeview {image}; itksnap {image}"


_DIRECT_SHELL_WARNING = (
    "直接执行不支持 Shell 分隔符 「;」：多命令请改用 MULTICMD 与 ;| 分隔，"
    "或改用 Shell 或批处理执行（该字符放入引号内可作普通字符）"
)


def _direct_shell_module(name: str, *, grouped: bool) -> QCModule:
    """带未加引号 ``;`` 的直接模式模块。

    ``grouped`` 为真时是两个命令组（第一组干净，第二组带 ``;``），
    否则是旧的单命令写法（code/interper）。
    """

    command = 'printf "%s\\n" "${easyqcid}"; echo "${site}"'
    if grouped:
        return QCModule(
            name=name,
            label="Imported QC",
            code=None,
            commands={
                "1": CommandGroup("1", "viewer {image}", "direct"),
                "2": CommandGroup("2", command, "direct"),
            },
        )
    return QCModule(
        name=name, label="Imported QC", code=command, interper="direct"
    )


@pytest.mark.parametrize("grouped", [False, True])
def test_import_module_payload_rejects_direct_shell_separators_by_default(
    tmp_path, grouped,
) -> None:
    service, _ = _service(tmp_path)
    before = [item.to_legacy_dict() for item in service.modules()]
    module = _direct_shell_module("ImportedQC", grouped=grouped)

    with pytest.raises(ConfigurationError) as info:
        service.import_module_payload(module.to_legacy_dict())

    # 消息与保存门相同：多命令组带「命令组 N」序号，单命令没有前缀
    prefix = "命令组 2: " if grouped else ""
    assert str(info.value) == prefix + _DIRECT_SHELL_WARNING
    assert [item.to_legacy_dict() for item in service.modules()] == before


@pytest.mark.parametrize("grouped", [False, True])
def test_import_module_payload_allows_shell_separators_after_acknowledgement(
    tmp_path, grouped,
) -> None:
    service, _ = _service(tmp_path)
    module = _direct_shell_module("ImportedQC", grouped=grouped)

    # 默认（程序调用）仍拒绝；GUI 弹框确认后带标志导入
    with pytest.raises(ConfigurationError):
        service.import_module_payload(module.to_legacy_dict())
    service.import_module_payload(
        module.to_legacy_dict(), allow_shell_separators=True
    )

    stored = next(item for item in service.modules() if item.name == "ImportedQC")
    assert stored.commands == module.commands
    assert (stored.code, stored.interper) == (module.code, module.interper)


def _write_module_file(path: Path, module: QCModule) -> Path:
    """Write one module file, as "导出模块" does."""

    path.write_text(json.dumps(module.to_legacy_dict()), encoding="utf-8")
    return path


def _file_commands(path: Path) -> list[tuple[str | None, str]]:
    """The commands a module file holds, as ``[(code, mode), …]`` in order."""

    payload = json.loads(path.read_text(encoding="utf-8"))
    groups = payload.get("commands")
    if groups:
        return [(group["code"], group["interper"]) for group in groups.values()]
    return [(payload["code"], payload["interper"])]


def _stored_commands(service: ConfigurationService, name: str) -> list[tuple[str | None, str]]:
    stored = next(item for item in service.modules() if item.name == name)
    if stored.commands:
        return [(group.code, group.interper) for group in stored.commands.values()]
    return [(stored.code, stored.interper)]


@pytest.mark.parametrize("grouped", [False, True])
def test_import_module_file_rejects_direct_shell_separators_by_default(
    tmp_path, grouped,
) -> None:
    service, _ = _service(tmp_path)
    before = [item.to_legacy_dict() for item in service.modules()]
    source = _write_module_file(
        tmp_path / "qcmodule_ImportedQC.json",
        _direct_shell_module("ImportedQC", grouped=grouped),
    )

    with pytest.raises(ConfigurationError) as info:
        service.import_module_file(source)

    # 消息与 import_module_payload 的默认拒绝相同：多命令组带序号，单命令没有前缀
    prefix = "命令组 2: " if grouped else ""
    assert str(info.value) == prefix + _DIRECT_SHELL_WARNING
    assert [item.to_legacy_dict() for item in service.modules()] == before


@pytest.mark.parametrize("grouped", [False, True])
def test_import_module_file_allows_shell_separators_after_acknowledgement(
    tmp_path, grouped,
) -> None:
    service, _ = _service(tmp_path)
    source = _write_module_file(
        tmp_path / "qcmodule_ImportedQC.json",
        _direct_shell_module("ImportedQC", grouped=grouped),
    )

    # 默认（程序调用）仍拒绝；GUI 弹框确认后带标志导入
    with pytest.raises(ConfigurationError):
        service.import_module_file(source)
    service.import_module_file(source, allow_shell_separators=True)

    assert [item.name for item in service.modules()] == ["example", "ImportedQC"]
    # 项目里的命令与文件逐字相同
    assert _stored_commands(service, "ImportedQC") == _file_commands(source)


def test_read_module_file_reads_without_importing(tmp_path) -> None:
    service, _ = _service(tmp_path)
    before = [item.to_legacy_dict() for item in service.modules()]
    source = _write_module_file(
        tmp_path / "qcmodule_ImportedQC.json",
        _direct_shell_module("ImportedQC", grouped=True),
    )

    # 只是读取：带 ; 的命令既不确认也不校验，项目不变
    payload = service.read_module_file(source)

    assert payload == json.loads(source.read_text(encoding="utf-8"))
    assert [item.to_legacy_dict() for item in service.modules()] == before


@pytest.mark.parametrize(
    "content",
    [
        '[{"name": "BrokenQC", "code": "a;b"}]',
        "[]",
        '"text"',
        "not json; at all",
        '{"constants": {}}',
        '{"module": {"label": "no name"}}',
    ],
)
def test_read_module_file_reports_malformed_files_as_import_does(
    tmp_path, content,
) -> None:
    service, _ = _service(tmp_path)
    before = [item.to_legacy_dict() for item in service.modules()]
    source = tmp_path / "qcmodule_BrokenQC.json"
    source.write_text(content, encoding="utf-8")

    with pytest.raises(Exception) as read_info:
        service.read_module_file(source)
    with pytest.raises(Exception) as import_info:
        service.import_module_file(source, allow_shell_separators=True)

    # 读取与导入报同一个错：畸形文件不会因为先读一次而换个说法
    assert type(import_info.value) is type(read_info.value)
    assert str(import_info.value) == str(read_info.value)
    assert [item.to_legacy_dict() for item in service.modules()] == before
    if content.startswith(("[", "{")):
        assert str(read_info.value) == "这个文件不是模块文件"


def test_a_file_from_the_modules_folder_of_a_project_can_be_imported(tmp_path) -> None:
    service, _ = _service(tmp_path)
    stored = next((tmp_path / "easyqc_SAMPLE" / "modules").glob("*.json"))
    record = json.loads(stored.read_text(encoding="utf-8"))
    record["module"]["name"] = "FromFolder"
    source = tmp_path / "FromFolder.json"
    source.write_text(json.dumps(record), encoding="utf-8")

    service.import_module_file(source)

    assert [item.name for item in service.modules()] == ["example", "FromFolder"]


def test_subjects_reject_dotted_column_names(tmp_path) -> None:
    """评分结果列使用 模块.评分者.字段 命名；普通列带点号会在结果合并时
    被 pandas 加 _x/_y 后缀，随后按原名取列直接 KeyError，项目无法加载。"""
    service, _ = _service(tmp_path)

    with pytest.raises(ConfigurationError, match="点号"):
        service.replace_subjects(
            pd.DataFrame({"easyqcid": ["S1"], "AnatQC.r1.score1": [1]})
        )


def test_rename_and_assignment_reject_dotted_column_names(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.replace_subjects(
        pd.DataFrame({"easyqcid": ["S1", "S2"], "grp": [1, 2]})
    )

    with pytest.raises(ConfigurationError, match="点号"):
        service.rename_subject_column("grp", "AnatQC.r1.score1")
    with pytest.raises(ConfigurationError, match="点号"):
        service.add_rater_assignment_column("M.r.score1", ["ra"], per_item=1)
    stored = service._subjects_snapshot().dataframe
    assert "AnatQC.r1.score1" not in stored.columns
    assert "M.r.score1" not in stored.columns


def test_rating_wide_merge_raises_on_column_collision() -> None:
    from core.rating_service import RatingService

    wide = pd.DataFrame({"easyqcid": ["S1"], "M.r.score1": [3]})
    colliding = pd.DataFrame({"easyqcid": ["S1"], "M.r.score1": [9]})

    with pytest.raises(ValueError, match="同名"):
        RatingService.merge_subjects_with_rating_wide(None, wide, colliding)

    clean = pd.DataFrame({"easyqcid": ["S1"], "grp": [1]})
    merged = RatingService.merge_subjects_with_rating_wide(None, wide, clean)
    assert set(merged.columns) == {"easyqcid", "grp", "M.r.score1"}
    assert merged.loc[merged["easyqcid"] == "S1", "M.r.score1"].iloc[0] == 3


def test_draft_from_file_reads_xlsx_list(tmp_path) -> None:
    """xlsx 是文件对话框承诺支持的格式；openpyxl 已登记为正式依赖。"""
    openpyxl = pytest.importorskip("openpyxl")

    source = tmp_path / "list.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["easyqcid", "site"])
    sheet.append(["S001", "A"])
    sheet.append(["S002", "B"])
    workbook.save(source)

    service, _ = _service(tmp_path)
    service.create_project("XLSX", tmp_path / "project")

    draft = service.draft_from_file(source)

    assert list(draft.columns) == ["easyqcid", "site"]
    assert draft["easyqcid"].tolist() == ["S001", "S002"]


def test_module_save_rejects_multicmd_prefix_form_in_direct_mode(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.add_module("AnatQC", "Anatomical QC")
    module = next(item for item in service.modules() if item.name == "AnatQC")
    module.code = "source env.sh MULTICMD freeview {image};|itksnap {image}"
    module.interper = "direct"

    with pytest.raises(ConfigurationError, match="shell"):
        service.save_module(module, original_name="AnatQC")

    stored = next(item for item in service.modules() if item.name == "AnatQC")
    assert stored.code is None

    module.interper = "shell"
    service.save_module(module, original_name="AnatQC")
    stored = next(item for item in service.modules() if item.name == "AnatQC")
    assert stored.interper == "shell"

    leading = next(item for item in service.modules() if item.name == "AnatQC")
    leading.code = "MULTICMD freeview {image};|itksnap {image}"
    leading.interper = "direct"
    service.save_module(leading, original_name="AnatQC")
    stored = next(item for item in service.modules() if item.name == "AnatQC")
    assert stored.code == "MULTICMD freeview {image};|itksnap {image}"


# ---- rater assignment (core/assignment.py integration) ----

def test_rater_assignment_writes_one_column_into_the_list(tmp_path) -> None:
    """x raters, y rows, z raters per row: one list column naming them."""
    service, _ = _service(tmp_path)
    service.replace_subjects(
        pd.DataFrame({"easyqcid": [f"S{i:03d}" for i in range(100)]})
    )

    name = service.add_rater_assignment_column(
        "rater", ["ra", "rb", "rc"], per_item=2, seed=3
    )

    frame = service.subjects()
    assert name == "rater" and len(frame) == 100
    cells = [cell.split("; ") for cell in frame["rater"]]
    assert all(len(set(cell)) == 2 for cell in cells)
    totals = pd.Series([n for cell in cells for n in cell]).value_counts()
    assert totals.max() - totals.min() <= 2
    # Raters find their rows with "包含".
    assert frame["rater"].str.contains("ra").sum() == totals["ra"]


def test_rater_assignment_rejects_bad_inputs_and_existing_columns(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.replace_subjects(_subjects())

    with pytest.raises(ConfigurationError, match="不能为空"):
        service.add_rater_assignment_column("rater", [], per_item=1)
    with pytest.raises(ConfigurationError, match="不能超过评分者数"):
        service.add_rater_assignment_column("rater", ["ra"], per_item=2)
    with pytest.raises(ConfigurationError, match="一部分"):
        service.add_rater_assignment_column("rater", ["r1", "r10"], per_item=1)
    with pytest.raises(ConfigurationError, match="点号"):
        service.add_rater_assignment_column("a.b", ["ra"], per_item=1)
    with pytest.raises(ConfigurationError, match="列已存在"):
        service.add_rater_assignment_column("site", ["ra"], per_item=1)
    service.add_rater_assignment_column("site", ["ra"], per_item=1, overwrite=True)
    assert service.subjects()["site"].tolist() == ["ra", "ra"]


def test_rater_assignment_strata_balance_and_failures(tmp_path) -> None:
    service, _ = _service(tmp_path)
    service.replace_subjects(
        pd.DataFrame(
            {
                "easyqcid": [f"S{i:03d}" for i in range(60)],
                "site": ["A"] * 30 + ["B"] * 30,
            }
        )
    )
    service.add_rater_assignment_column(
        "rater", ["ra", "rb", "rc"], per_item=2, seed=5, strata="site"
    )
    frame = service.subjects()
    for site in ("A", "B"):
        names = [n for cell in frame.loc[frame["site"] == site, "rater"] for n in cell.split("; ")]
        counts = pd.Series(names).value_counts()
        assert set(counts.index) == {"ra", "rb", "rc"}
        assert counts.max() - counts.min() <= 4
    with pytest.raises(ConfigurationError, match="分层列不存在"):
        service.add_rater_assignment_column("r2", ["ra", "rb"], per_item=1, strata="missing")
    service.replace_subjects(
        pd.DataFrame({"easyqcid": ["S1", "S2", "S3"], "site": ["A", None, "B"]})
    )
    with pytest.raises(ConfigurationError, match="空值"):
        service.add_rater_assignment_column("r2", ["ra", "rb"], per_item=1, strata="site")
    assert "r2" not in service.subjects().columns


# M-27: the encoding of an import file is decided by its byte order mark alone.
_T29_MARKS = {
    "utf-8": codecs.BOM_UTF8,
    "utf-16-le": codecs.BOM_UTF16_LE,
    "utf-16-be": codecs.BOM_UTF16_BE,
    "utf-32-le": codecs.BOM_UTF32_LE,
    "utf-32-be": codecs.BOM_UTF32_BE,
}
_T29_SUFFIXES = [".csv", ".tsv", ".txt"]


def _t29_table_text(suffix: str) -> str:
    """csv, tsv or list text with Chinese, blank cells and zero-padded integers."""

    if suffix == ".txt":
        return "  S001  \n\n编号二\r\nS003\n0055\n"
    separator = "," if suffix == ".csv" else "\t"
    rows = [
        ["easyqcid", "site", "姓名", "代码", "备注", "年龄"],
        ["S001", "北京", "张三", "0055", "", "29"],
        ["S002", "上海", "李四", "007", "x", ""],
        ["S003", "广州", "王五", "3", "y", "31"],
    ]
    return "\n".join(separator.join(row) for row in rows) + "\n"


def _t29_expected(suffix: str) -> pd.DataFrame:
    nan = float("nan")
    if suffix == ".txt":
        return pd.DataFrame({"easyqcid": ["S001", "编号二", "S003", "0055"]})
    return pd.DataFrame(
        {
            "easyqcid": ["S001", "S002", "S003"],
            "site": ["北京", "上海", "广州"],
            "姓名": ["张三", "李四", "王五"],
            # M-15: a number column holding a zero-padded integer is text, whole.
            "代码": ["0055", "007", "3"],
            "备注": [nan, "x", "y"],
            "年龄": pd.array([29, None, 31], dtype="Int64"),  # a blank keeps it integer
        }
    )


@pytest.mark.parametrize("suffix", _T29_SUFFIXES)
def test_plain_utf8_import_file_reads_as_before(tmp_path, suffix) -> None:
    """M-27: without a byte order mark nothing changes, column types included."""

    service, _projects = _service(tmp_path)
    source = tmp_path / f"plain{suffix}"
    source.write_bytes(_t29_table_text(suffix).encode("utf-8"))

    draft = service.draft_from_file(source, "easyqcid")

    pd.testing.assert_frame_equal(draft, _t29_expected(suffix))


@pytest.mark.parametrize("suffix", _T29_SUFFIXES)
@pytest.mark.parametrize("marked", sorted(_T29_MARKS))
def test_marked_import_file_reads_like_its_plain_utf8_twin(tmp_path, suffix, marked) -> None:
    """M-27: Excel's “Unicode text” (marked UTF-16) and “CSV UTF-8” (marked UTF-8).

    csv and tsv carry a zero-padded integer column, so the second, text read
    of the file must settle on the same encoding as the first.
    """

    service, _projects = _service(tmp_path)
    text = _t29_table_text(suffix)
    plain, marked_file = tmp_path / f"plain{suffix}", tmp_path / f"marked{suffix}"
    plain.write_bytes(text.encode("utf-8"))
    marked_file.write_bytes(_T29_MARKS[marked] + text.encode(marked))

    pd.testing.assert_frame_equal(
        service.draft_from_file(marked_file, "easyqcid"),
        service.draft_from_file(plain, "easyqcid"),
    )


def _single_non_ascii_text(suffix: str, name: str) -> str:
    """Table or list text whose only non-ASCII text is ``name``."""

    if suffix == ".txt":
        return f"S001\n{name}\nS003\n"
    separator = "," if suffix == ".csv" else "\t"
    rows = [["easyqcid", "name", "code"], ["S001", name, "1"], ["S002", "x", "2"]]
    return "\n".join(separator.join(row) for row in rows) + "\n"


@pytest.mark.parametrize("suffix", _T29_SUFFIXES)
@pytest.mark.parametrize("source_encoding, name", [("gbk", "李四"), ("latin-1", "Zoé")])
def test_import_file_in_another_encoding_fails_with_byte_and_way_out(
    tmp_path, suffix, source_encoding, name
) -> None:
    """M-27 / D16-A: no guessed fallback; the error says where and what to do."""

    service, _projects = _service(tmp_path)
    payload = _single_non_ascii_text(suffix, name).encode(source_encoding)
    with pytest.raises(UnicodeDecodeError) as undecodable:
        payload.decode("utf-8")
    source = tmp_path / f"other{suffix}"
    source.write_bytes(payload)

    with pytest.raises(ConfigurationError) as raised:
        service.draft_from_file(source, "easyqcid")

    message = str(raised.value)
    assert "文件不是 UTF-8 编码" in message
    assert f"第 {undecodable.value.start + 1} 字节起无法解码" in message
    assert "另存为 CSV UTF-8" in message
    assert "codec" not in message


@pytest.mark.parametrize("marked", ["utf-8", "utf-16-le"])
def test_text_import_file_with_a_tab_is_rejected_as_a_probable_table(tmp_path, marked) -> None:
    """M-27 / D17-A: Excel's “Unicode text” is UTF-16, tab-separated, named .txt."""

    service, _projects = _service(tmp_path)
    source = tmp_path / "names.txt"
    source.write_bytes(
        _T29_MARKS[marked] + "easyqcid\tname\nS001\t张三\nS002\t李四\n".encode(marked)
    )

    with pytest.raises(ConfigurationError) as raised:
        service.draft_from_file(source, "easyqcid")

    assert str(raised.value) == (
        "这个文本文件里有制表符，像是一张表；请把扩展名改成 .tsv，或另存为 CSV"
    )


@pytest.mark.parametrize("suffix", [".txt", ".list"])
def test_text_import_list_without_a_tab_reads_lines_as_before(tmp_path, suffix) -> None:
    """M-27 / D17-A: a list is still its stripped lines without the blank ones."""

    service, _projects = _service(tmp_path)
    source = tmp_path / f"ids{suffix}"
    source.write_bytes("  S001  \n\n编号二\r\nS003\n   \n".encode("utf-8"))

    draft = service.draft_from_file(source, "easyqcid")

    pd.testing.assert_frame_equal(
        draft, pd.DataFrame({"easyqcid": ["S001", "编号二", "S003"]})
    )


def _decodes_counted(monkeypatch) -> list:
    """Make ``Path.read_bytes()`` return bytes that record their own decoding."""
    decodes = []
    read_bytes = Path.read_bytes

    class Counted(bytes):
        def decode(self, encoding="utf-8", errors="strict"):
            decodes.append(encoding)
            return super().decode(encoding, errors)

    monkeypatch.setattr(Path, "read_bytes", lambda self: Counted(read_bytes(self)))
    return decodes


@pytest.mark.parametrize("suffix", [".csv", ".tsv"])
def test_table_import_file_is_decoded_whole_only_when_pandas_refuses_it(
    tmp_path, monkeypatch, suffix
) -> None:
    """M-27 hot-path guard (implementation-level on purpose).

    The byte position in the encoding error needs one decode of the whole
    file; it is paid when pandas has refused the bytes, never for a table
    that reads fine.
    """
    service, _projects = _service(tmp_path)
    decodes = _decodes_counted(monkeypatch)
    plain, marked = tmp_path / f"plain{suffix}", tmp_path / f"marked{suffix}"
    plain.write_bytes(_t29_table_text(suffix).encode("utf-8"))
    marked.write_bytes(codecs.BOM_UTF16_BE + _t29_table_text(suffix).encode("utf-16-be"))
    refused = tmp_path / f"gbk{suffix}"
    refused.write_bytes(_single_non_ascii_text(suffix, "李四").encode("gbk"))

    service.draft_from_file(plain)
    service.draft_from_file(marked)

    assert decodes == []
    with pytest.raises(ConfigurationError, match="文件不是 UTF-8 编码"):
        service.draft_from_file(refused)
    assert decodes == ["utf-8"]


def test_text_import_list_is_decoded_whole_once(tmp_path, monkeypatch) -> None:
    """A list file is the one path that needs the text itself."""
    service, _projects = _service(tmp_path)
    decodes = _decodes_counted(monkeypatch)
    source = tmp_path / "ids.txt"
    source.write_bytes("S001\n编号二\n".encode("utf-8"))

    service.draft_from_file(source, "easyqcid")

    assert decodes == ["utf-8"]



def test_save_module_filter_reads_associated_columns_from_the_module_table(
    tmp_path,
) -> None:
    service, projects = _service(tmp_path)
    service.replace_subjects(_subjects(), notify=False)
    service.add_module("LinkQC", "Linked QC")
    subjects = service.subjects()
    scores = {"SUB001": "Good", "SUB002": None, "SUB003": "Poor"}
    module_table = subjects.assign(
        restscore=subjects["easyqcid"].map(scores).astype("string")
    )
    expression = _filter_expression("restscore", "==", "Good")

    # The list alone does not know the column: refused like any unknown column.
    with pytest.raises(ConfigurationError, match="列不存在"):
        service.save_module_filter("LinkQC", expression)
    assert service.save_module_filter(
        "LinkQC",
        expression,
        filter_subjects=module_table,
    ) == ("SUB001",)
    # A column that is neither in the list nor associated is still refused.
    with pytest.raises(ConfigurationError, match="列不存在"):
        service.save_module_filter(
            "LinkQC",
            _filter_expression("nowhere", "==", "x"),
            filter_subjects=module_table,
        )


@pytest.mark.parametrize("suffix", [".csv", ".tsv", ".xlsx"])
def test_an_integer_column_with_blank_cells_stays_integer_in_a_command(tmp_path, suffix) -> None:
    """``run`` 1, blank, 3 was read as 1.0 and a viewer asked for ``run-1.0``."""

    service, projects = _service(tmp_path)
    table = pd.DataFrame({
        "easyqcid": ["a", "b", "c"], "run": pd.array([1, None, 3], dtype="Int64"),
        "fd": [0.5, None, 2.0],
    })
    source = tmp_path / f"list{suffix}"
    if suffix == ".xlsx":
        table.to_excel(source, index=False)
    else:
        table.to_csv(source, index=False, sep="\t" if suffix == ".tsv" else ",")

    draft = service.draft_from_file(source)
    assert [str(value) for value in draft["run"].dropna()] == ["1", "3"]
    assert draft["fd"].dtype == "float64"
    service.replace_subjects(draft, notify=False)
    saved = service.subjects()
    assert [str(value) for value in saved["run"].dropna()] == ["1", "3"]
    stored = projects.current_project.table_dir / "easyqc_all.csv"
    assert stored.read_text(encoding="utf-8").splitlines()[1] == "a,1,0.5"


def test_decimals_written_in_a_file_stay_as_written(tmp_path) -> None:
    source = tmp_path / "list.csv"
    source.write_text("easyqcid,res\na,1.0\nb,\nc,2.0\n", encoding="utf-8")
    draft = _service(tmp_path)[0].draft_from_file(source)
    assert [str(value) for value in draft["res"].dropna()] == ["1.0", "2.0"]


def test_modules_that_lose_columns_names_what_a_new_list_takes_away(tmp_path) -> None:
    service, _projects = _service(tmp_path)
    service.replace_subjects(
        pd.DataFrame({
            "easyqcid": ["S1"], "sub": ["1"], "moddir": ["rest"], "site": ["A"], "unused": ["x"],
        })
    )
    on_site = filter_expression_to_json_object(
        FilterExpression(groups=(FilterGroup(
            group_id="g", join="all", conditions=(FilterCondition("site", "==", "A", condition_id="c"),)
        ),))
    )
    service.create_module(QCModule(name="command", label="command", code="view ${sub} {moddir} ${root}"))
    service.create_module(QCModule(name="filter", label="filter", code="view ${sub}", qc_filter=on_site))
    service.create_module(QCModule(name="groups", label="groups", commands={
        "1": CommandGroup(key="1", code="view $sub"), "2": CommandGroup(key="2", code="view $moddir"),
    }))
    service.create_module(QCModule(name="plain", label="plain", code="view ${sub}"))

    assert service.modules_that_lose_columns(["easyqcid", "sub"]) == {
        "command": ("moddir",), "filter": ("site",), "groups": ("moddir",),
    }
    assert service.modules_that_lose_columns(
        ["easyqcid", "sub", "moddir", "site"]
    ) == {}
