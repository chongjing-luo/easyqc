"""Constant, module and project-clone changes write automatic journal entries;
the journal exports as Markdown or JSON."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timedelta

import pandas as pd
import pytest

from core.configuration_service import ConfigurationService
from core.journal_service import JournalEntry, JournalService
from core.project_clone_service import ProjectCloneOptions, ProjectCloneService
from core.project_service import ProjectService
from core.table_service import TableService
from models.qcmodule import Score
from models.table_view_state import FilterCondition, FilterExpression, FilterGroup


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 20, 9, 0, 0)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def setup(tmp_path):
    projects = ProjectService(tmp_path / "projects.json")
    journal = JournalService(author="lcj", clock=_Clock())
    service = ConfigurationService(projects, TableService(), journal=journal)
    service.create_project("SAMPLE", tmp_path)
    return service, journal, projects


def _entries(service, journal):
    return journal.load(service.current_project)


def test_constant_changes_are_recorded(setup):
    service, journal, _projects = setup
    service.add_constant("DATA_DIR", "/data/demo")
    service.update_constant("DATA_DIR", "DATA_DIR", "/data/demo")  # no change → no entry
    service.update_constant("DATA_DIR", "DATA_DIR", "/mnt/demo")
    service.update_constant("DATA_DIR", "ROOT", "/mnt/demo")
    service.add_constant("THRESHOLDS", {"fd": 0.5})
    assert service.delete_constant("THRESHOLDS")
    assert not service.delete_constant("MISSING")

    entries = _entries(service, journal)
    assert [(e.tag, e.title) for e in entries] == [
        ("constant.add", "DATA_DIR"),
        ("constant.change", "DATA_DIR"),
        ("constant.change", "DATA_DIR → ROOT"),
        ("constant.add", "THRESHOLDS"),
        ("constant.delete", "THRESHOLDS"),
    ]
    assert all(entry.auto and entry.author == "lcj" for entry in entries)
    assert entries[0].text == "值：/data/demo"
    assert entries[1].text == "值：/data/demo → /mnt/demo"
    assert entries[2].text == "改名：DATA_DIR → ROOT"
    assert entries[3].text == '值：{"fd": 0.5}'
    assert entries[4].text == '原来的值：{"fd": 0.5}'


def test_module_changes_are_recorded(setup, tmp_path):
    service, journal, _projects = setup
    module = service.project_service.default_module("anat", "T1 结构像")
    module.scores = {"1": Score(key="1", label="整体质量", num="0-3", num_="")}
    service.create_module(module)

    exported = tmp_path / "anat.json"
    service.export_module("anat", exported)
    payload = json.loads(exported.read_text(encoding="utf-8"))
    payload["name"] = "rest"
    exported.write_text(json.dumps(payload), encoding="utf-8")
    service.import_module_file(exported)

    current = next(m for m in service.modules() if m.name == "anat")
    edited = replace(current, label="T1", rater="lcj")
    service.save_module(edited, original_name="anat")
    service.save_module(edited, original_name="anat")  # nothing changed → no entry
    renamed = replace(edited, name="anat_t1", button={"color": "red"})
    service.save_module(renamed, original_name="anat")
    service.remove_module("rest")

    entries = _entries(service, journal)
    assert [(e.tag, e.title, e.module) for e in entries] == [
        ("module.add", "anat", "anat"),
        ("module.add", "rest", "rest"),
        ("module.change", "anat", "anat"),
        ("module.change", "anat → anat_t1", "anat_t1"),
        ("module.delete", "rest", "rest"),
    ]
    assert entries[0].text == "显示名称：T1 结构像\n评分项：整体质量"
    assert entries[1].text.endswith(f"来源：{exported}")
    assert entries[2].text == "修改了：显示名称、质控员"
    assert entries[3].text == "改名：anat → anat_t1\n修改了：其他设置"


def test_module_filter_is_recorded_with_description_and_count(setup):
    service, journal, _projects = setup
    subjects = pd.DataFrame({"easyqcid": ["S1", "S2", "S3"], "fd": [0.1, 0.6, 0.7]})
    service.import_subjects(subjects, mode="replace", conflict_policy=None, notify=False)
    expression = FilterExpression(
        "all", (FilterGroup("g1", "all", (FilterCondition("fd", ">", 0.5, "c1"),)),)
    )
    service.save_module_filter(
        "example", expression, notify=False, journal_description="[fd] > 0.5"
    )
    service.save_module_filter("example", FilterExpression(), notify=False)

    *_, saved, cleared = _entries(service, journal)
    assert (saved.tag, saved.title, saved.module) == ("module.filter", "example", "example")
    assert saved.text == "筛选：[fd] > 0.5\n匹配 2 条"
    assert cleared.text == "清除了质控名单筛选，名单包含全部 3 条"


def test_english_settings_entries(setup):
    service, journal, _projects = setup
    journal.language = "en"
    service.add_constant("SITE", "A")
    service.update_constant("SITE", "SITE", "B")
    current = service.modules()[0]
    service.save_module(replace(current, label="New label"), original_name=current.name)
    add, change, module = _entries(service, journal)
    assert add.text == "Value: A"
    assert change.text == "Value: A → B"
    assert module.text == "Changed: display name"


def test_project_clone_starts_the_new_journal(setup, tmp_path):
    service, journal, projects = setup
    service.add_constant("ROOT", "/data")
    service.import_subjects(
        pd.DataFrame({"easyqcid": ["S1"]}), mode="replace", conflict_policy=None, notify=False
    )
    source_entries = _entries(service, journal)
    clone_service = ProjectCloneService(projects, TableService(), journal=journal)
    summary = clone_service.inspect("SAMPLE")
    options = ProjectCloneOptions(
        new_name="COPY",
        location=tmp_path / "copies",
        constants={"ROOT": "/data2"},
        module_ids=tuple(module.module_id for module in summary.modules),
        master_list="structure",
    )
    (tmp_path / "copies").mkdir()
    project = clone_service.clone("SAMPLE", options)

    (entry,) = journal.load(project)
    assert (entry.tag, entry.title, entry.auto) == ("project.clone", "SAMPLE", True)
    assert entry.text.splitlines() == [
        f"复制自：{service.current_project.path}",
        "常量：ROOT",
        "质控模块：example",
        "质控总名单：只复制列结构",
        "其他项目设置：复制",
    ]
    # The source project is never written.
    assert _entries(service, journal) == source_entries


def _entry(**values) -> JournalEntry:
    base = dict(id="0000000a", time="2026-11-20 09:00:01", author="lcj", tag="note", title="t")
    base.update(values)
    return JournalEntry(**base)


def test_export_markdown_and_json(tmp_path):
    journal = JournalService(author="lcj", clock=_Clock())
    entries = (
        _entry(
            tag="issue",
            title="rest01 *头动* 偏大",
            text="现象：fd 0.8\n# 不是标题\n1. 不是列表\n- 也不是\n\n状态：<待定>",
            ids=("S1", "S2"),
            module="rest",
        ),
        _entry(
            id="0000000b",
            time="2026-11-20 09:05:00",
            tag="python.run",
            title="Python：site",
            text="代码：\n# 取站点\ndf['site'] = df['easyqcid'].str[:3]",
            auto=True,
        ),
    )
    labels = {"issue": "数据问题", "python.run": "Python 命令"}
    markdown = journal.export_markdown(entries, project_name="DEMO_QC", tag_label=labels.get)
    assert markdown.splitlines() == [
        "# 工作日志 · DEMO\\_QC",
        "",
        "导出时间：2026-11-20 09:00:01 · 共 2 条",
        "",
        "## 2026-11-20 09:00:01 · 数据问题 · rest01 \\*头动\\* 偏大",
        "",
        "- 记录人：lcj",
        "- 关联条目：S1、S2",
        "- 模块：rest",
        "",
        "现象：fd 0.8  ",
        "\\# 不是标题  ",
        "1\\. 不是列表  ",
        "\\- 也不是  ",
        "",
        "状态：&lt;待定>",
        "",
        "## 2026-11-20 09:05:00 · Python 命令 · Python：site",
        "",
        "- 记录人：lcj",
        "- 自动记录",
        "",
        "```text",
        "代码：",
        "# 取站点",
        "df['site'] = df['easyqcid'].str[:3]",
        "```",
    ]

    exported = json.loads(journal.export_json(entries, project_name="DEMO_QC"))
    assert exported["version"] == 1
    assert exported["project"] == "DEMO_QC"
    assert exported["exported"] == "2026-11-20 09:00:02"
    assert [
        JournalEntry.from_json(item, position=index)
        for index, item in enumerate(exported["entries"], 1)
    ] == list(entries)

    journal.language = "en"
    english = journal.export_markdown(entries[1:], project_name="P")
    assert english.splitlines()[:7] == [
        "# Work journal · P",
        "",
        "Exported 2026-11-20 09:00:03 · 1 entries",
        "",
        "## 2026-11-20 09:05:00 · python.run · Python：site",
        "",
        "- Author: lcj",
    ]
    written = journal.write_export(tmp_path / "out.md", english)
    assert written.read_text(encoding="utf-8") == english
