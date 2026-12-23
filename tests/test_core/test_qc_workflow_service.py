from __future__ import annotations

import json
import subprocess
import sys
import time
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

from core.command_output import (
    CommandOutputBatch,
    CommandOutputEvent,
    CommandOutputJournal,
    CommandOutputStatus,
    ViewerExecutionContext,
)
from core.code_executor import CodeExecutor, CodeExecutorError
from core.qc_workflow_service import (
    QcEmptyValueError,
    QcIdentityError,
    QcReadOnlyError,
    QcSessionError,
    QcWorkflowService,
)
from core.rating_service import (
    RatingChangedElsewhereError,
    RatingIdentityConflictError,
    RatingService,
)


def _module(
    *,
    rater: str | None = "rater1",
    watch_mode: bool = False,
    interper: str = "shell",
) -> dict:
    module = {
        "name": "AnatQC",
        "label": "Anatomical image quality",
        "rater": rater,
        "easyqcid": None,
        "watch_mode": watch_mode,
        "tags": {"1": {"label": "Motion artifact", "value": False}},
        "scores": {
            "1": {
                "label": "Overall quality",
                "num": "Poor,Fair,Good",
                "num_": "Poor,Fair,Good",
                "value": None,
            }
        },
        "code": "MULTICMD freeview {image};|itksnap {image}",
        "interper": interper,
        "control": True,
        "select_filter": None,
        "showing": True,
        "code_exe": None,
        "time": None,
        "notes": None,
        "button": {"help": "Open SOP"},
    }
    return module


def _subjects() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "easyqcid": ["SUB001", "SUB002", "SUB003"],
            "image": ["/data/1.nii.gz", "/data/2.nii.gz", "/data/3.nii.gz"],
        }
    )


class _FakeExecutor:
    def __init__(self) -> None:
        self.planner = CodeExecutor()
        self.started = []
        self.shells_log = []
        self.close_calls = 0
        self.output_queries = []
        self.output_batch = CommandOutputBatch(
            events=(),
            next_sequence=0,
            truncated=False,
            status=CommandOutputStatus(
                session_id="fake-session",
                file_logging_enabled=False,
                session_log_path=None,
            ),
        )

    def render_command_plan(self, template, variables, **options):
        return self.planner.render_command_plan(template, variables, **options)

    def start_commands(
        self,
        commands,
        control=False,
        cwd=None,
        output_contexts=None,
        shell=None,
        shells=None,
    ):
        self.started.append(
            (
                dict(commands),
                control,
                cwd,
                None if output_contexts is None else dict(output_contexts),
                shell,
            )
        )
        self.shells_log.append(shells)
        return [object() for _ in commands]

    def command_output_since(self, after_sequence):
        self.output_queries.append(after_sequence)
        return self.output_batch

    def close_current_processes(self):
        self.close_calls += 1


def _workflow(
    tmp_path: Path,
    *,
    module=None,
    executor=None,
    queue_summaries=None,
    initial_read_only=False,
) -> QcWorkflowService:
    return QcWorkflowService(
        module or _module(),
        _subjects(),
        rating_dir=tmp_path / "RatingFiles" / "AnatQC" / "rater1",
        constants={"project": "synthetic"},
        code_executor=executor or _FakeExecutor(),
        queue_summaries=queue_summaries,
        initial_read_only=initial_read_only,
    )


def test_queue_tag_flags_give_one_state_per_tag_in_tag_order(tmp_path) -> None:
    module = _module()
    module["tags"] = {
        "1": {"label": "checkdone", "value": False},
        "2": {"label": "anatfailed", "value": False},
        "3": {"label": "motion", "value": False},
    }
    workflow = _workflow(
        tmp_path,
        module=module,
        queue_summaries={
            # Explicit states (as the project context passes them) ...
            "SUB002": ("", "checkdone、motion", (True, False, True)),
        },
    )

    assert workflow.queue_tag_flags("SUB002") == (True, False, True)
    assert workflow.queue_tag_flags("SUB001") == (False, False, False)
    for key in ("1", "2", "3"):
        workflow.set_tag(key, True)
    # ... the current item follows the live draft.
    assert workflow.queue_tag_flags("SUB001") == (True, True, True)
    workflow.save()
    workflow.navigate_to("SUB002")
    assert workflow.queue_tag_flags("SUB001") == (True, True, True)

    # Without states they are read back from the checked labels.
    reread = _workflow(
        tmp_path / "text",
        module=module,
        queue_summaries={"SUB002": ("", "anatfailed、motion")},
    )
    assert reread.queue_tag_flags("SUB002") == (False, True, True)
    with pytest.raises(TypeError, match="one bool per module tag"):
        _workflow(
            tmp_path / "bad",
            module=module,
            queue_summaries={"SUB002": ("", "", (True,))},
        )


def test_queue_summary_combines_seeded_rows_with_live_draft_and_committed_save(
    tmp_path,
) -> None:
    workflow = _workflow(
        tmp_path,
        queue_summaries={
            "SUB001": ("Fair", ""),
            "SUB002": ("Good", "Motion artifact"),
        },
    )

    assert workflow.queue_summary("SUB001") == ("", "")
    assert workflow.queue_summary("SUB002") == ("Good", "Motion artifact")
    workflow.set_score("1", "Good")
    workflow.set_tag("1", True)
    assert workflow.queue_summary("SUB001") == ("Good", "Motion artifact")

    workflow.save()
    workflow.navigate_to("SUB002")

    assert workflow.queue_summary("SUB001") == ("Good", "Motion artifact")
    # Once selected, the live rating-file load is authoritative over the
    # earlier detached aggregate snapshot.
    assert workflow.queue_summary("SUB002") == ("", "")
    with pytest.raises(QcIdentityError, match="Unknown QC easyqcid"):
        workflow.queue_summary("FOREIGN")


def test_viewer_plan_launch_navigation_and_close_use_code_executor(tmp_path) -> None:
    executor = _FakeExecutor()
    workflow = _workflow(tmp_path, executor=executor)

    plan = workflow.viewer_plan()
    assert plan.commands == {
        0: "freeview /data/1.nii.gz",
        1: "itksnap /data/1.nii.gz",
    }
    assert plan.control is True

    workflow.launch_viewer()
    first_contexts = executor.started[0][3]
    assert executor.started[0][:3] == (plan.commands, True, None)
    assert tuple(first_contexts) == tuple(plan.commands)
    assert first_contexts == {
        0: ViewerExecutionContext("AnatQC", "rater1", "SUB001", 0),
        1: ViewerExecutionContext("AnatQC", "rater1", "SUB001", 1),
    }
    assert workflow.navigate_to("SUB002")
    assert executor.close_calls == 1
    assert workflow.current_easyqcid == "SUB002"

    workflow.launch_viewer()
    second_contexts = executor.started[1][3]
    assert tuple(second_contexts) == tuple(plan.commands)
    assert second_contexts == {
        0: ViewerExecutionContext("AnatQC", "rater1", "SUB002", 0),
        1: ViewerExecutionContext("AnatQC", "rater1", "SUB002", 1),
    }

    workflow.close()
    assert executor.close_calls == 2


def test_navigation_keeps_previous_viewers_when_module_control_is_disabled(
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    module = _module()
    module["control"] = False
    workflow = _workflow(tmp_path, module=module, executor=executor)

    assert workflow.viewer_plan().control is False
    workflow.launch_viewer()
    assert executor.close_calls == 0

    assert workflow.navigate_to("SUB002")
    assert executor.close_calls == 0
    workflow.launch_viewer()
    assert executor.close_calls == 0
    assert executor.started[0][1] is False
    assert executor.started[1][1] is False

    workflow.close()
    assert executor.close_calls == 1


def test_viewer_plan_control_uses_template_not_saved_case_snapshot(
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    enabled = _module()
    enabled["control"] = True
    workflow = _workflow(tmp_path, module=enabled, executor=executor)
    workflow.set_score("1", "Good")
    workflow.save()
    workflow.close()
    assert executor.close_calls == 1

    disabled = _module()
    disabled["control"] = False
    reopened = _workflow(tmp_path, module=disabled, executor=executor)
    assert reopened.viewer_plan().control is False
    assert reopened.navigate_to("SUB002")
    assert reopened.navigate_to("SUB001")
    assert reopened.current_easyqcid == "SUB001"
    assert reopened.viewer_plan().control is False
    reopened.launch_viewer()
    assert executor.close_calls == 1


def test_viewer_plan_shell_mode_follows_module_interper(tmp_path) -> None:
    shell_executor = _FakeExecutor()
    shell_workflow = _workflow(
        tmp_path,
        module=_module(interper="shell"),
        executor=shell_executor,
    )
    direct_executor = _FakeExecutor()
    direct_workflow = _workflow(
        tmp_path,
        module=_module(interper="direct"),
        executor=direct_executor,
    )

    assert shell_workflow.viewer_plan().shell is True
    assert direct_workflow.viewer_plan().shell is False

    shell_workflow.launch_viewer()
    direct_workflow.launch_viewer()

    assert shell_executor.started[0][4] is True
    assert direct_executor.started[0][4] is False


def test_viewer_context_keeps_an_explicit_empty_rater(tmp_path) -> None:
    executor = _FakeExecutor()
    workflow = _workflow(tmp_path, module=_module(rater=None), executor=executor)

    workflow.launch_viewer()

    contexts = executor.started[0][3]
    assert contexts
    assert {context.rater for context in contexts.values()} == {""}


def test_viewer_context_uses_sparse_integer_plan_keys_as_command_indices(
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    executor.render_command_plan = lambda *_args, **_options: (
        "viewer three; viewer seven",
        {3: "viewer three", 7: "viewer seven"},
    )
    workflow = _workflow(tmp_path, executor=executor)

    workflow.launch_viewer()

    commands, _control, _cwd, contexts, _shell = executor.started[0]
    assert tuple(commands) == (3, 7)
    assert tuple(contexts) == (3, 7)
    assert contexts == {
        3: ViewerExecutionContext("AnatQC", "rater1", "SUB001", 3),
        7: ViewerExecutionContext("AnatQC", "rater1", "SUB001", 7),
    }


def test_viewer_plan_rejects_non_integer_command_keys_before_launch(tmp_path) -> None:
    executor = _FakeExecutor()
    executor.render_command_plan = lambda *_args, **_options: (
        "viewer invalid",
        {"first": "viewer invalid"},
    )
    workflow = _workflow(tmp_path, executor=executor)

    with pytest.raises(QcSessionError, match="command ind"):
        workflow.launch_viewer()

    assert executor.started == []
    assert workflow.current_module.code_exe is None


def test_command_output_query_is_exact_non_destructive_and_requires_active_workflow(
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    context = ViewerExecutionContext("AnatQC", "rater1", "SUB001", 0)
    event = CommandOutputEvent(
        sequence=4,
        timestamp=datetime.now().astimezone(),
        execution_id="C001",
        kind="stdout",
        text="same retained event",
        context=context,
    )
    batch = CommandOutputBatch(
        events=(event,),
        next_sequence=4,
        truncated=False,
        status=CommandOutputStatus(
            session_id="fake-session",
            file_logging_enabled=False,
            session_log_path=None,
        ),
    )
    executor.output_batch = batch
    workflow = _workflow(tmp_path, executor=executor)

    first = workflow.command_output_since(3)
    second = workflow.command_output_since(3)

    assert first is batch
    assert second is batch
    assert first.events[0] is second.events[0]
    assert executor.output_queries == [3, 3]

    workflow.close()
    with pytest.raises(QcSessionError, match="已关闭"):
        workflow.command_output_since(3)
    assert executor.output_queries == [3, 3]


def test_real_subprocess_output_crosses_workflow_with_qc_context_and_log(
    tmp_path,
) -> None:
    script = (
        "import sys;"
        "print('workflow-out',flush=True);"
        "print('workflow-err',file=sys.stderr,flush=True)"
    )
    module = _module()
    module["code"] = subprocess.list2cmdline([sys.executable, "-c", script])
    module["control"] = False
    module["interper"] = "direct"
    journal = CommandOutputJournal(log_root=tmp_path / "viewer-logs")
    executor = CodeExecutor(command_output_journal=journal)
    workflow = _workflow(tmp_path, module=module, executor=executor)

    try:
        processes = workflow.launch_viewer()
        first = workflow.command_output_since(0)
        second = workflow.command_output_since(0)

        assert len(processes) == 1
        assert {event.kind for event in first.events} >= {
            "start",
            "command",
            "stdout",
            "stderr",
            "exit",
        }
        assert any(
            event.kind == "stdout" and event.text == "workflow-out"
            for event in first.events
        )
        assert any(
            event.kind == "stderr" and event.text == "workflow-err"
            for event in first.events
        )
        assert any(
            event.kind == "exit" and event.returncode == 0
            for event in first.events
        )
        assert {
            event.context for event in first.events
        } == {ViewerExecutionContext("AnatQC", "rater1", "SUB001", 0)}
        assert first.events == second.events
        assert all(
            left is right for left, right in zip(first.events, second.events)
        )

        log_path = first.status.session_log_path
        assert log_path is not None
        log_text = log_path.read_text(encoding="utf-8")
        assert "module=AnatQC rater=rater1 easyqcid=SUB001 index=0" in log_text
        assert "workflow-out" in log_text
        assert "workflow-err" in log_text
        assert "EXIT    code=0" in log_text
    finally:
        workflow.close()
        journal.close()


def test_viewer_plan_rejects_project_constant_row_column_collision(tmp_path) -> None:
    subjects = _subjects().assign(project=["row-a", "row-b", "row-c"])
    workflow = QcWorkflowService(
        _module(),
        subjects,
        rating_dir=tmp_path / "ratings",
        constants={"project": "constant-value"},
        code_executor=_FakeExecutor(),
    )

    with pytest.raises(QcSessionError, match="project"):
        workflow.viewer_plan()

    assert workflow.current_module.code_exe is None


def test_viewer_plan_stops_when_a_used_column_is_empty(tmp_path) -> None:
    subjects = _subjects().assign(
        image=["/data/1.nii.gz", float("nan"), "  "],
        note=[None, None, None],
    )
    subjects["count"] = pd.array([1, None, 3], dtype="Int64")
    module = _module()
    module["code"] = "freeview {image} --n $count"
    executor = _FakeExecutor()
    workflow = QcWorkflowService(
        module,
        subjects,
        rating_dir=tmp_path / "ratings",
        code_executor=executor,
    )

    # Unused empty columns (note) never block; the first entry is complete.
    assert workflow.viewer_plan().commands == {0: "freeview /data/1.nii.gz --n 1"}

    workflow.navigate_to("SUB002")
    with pytest.raises(QcEmptyValueError) as caught:
        workflow.launch_viewer()
    assert caught.value.columns == ("image", "count")
    assert str(caught.value) == "这一条的列 image、count 为空，命令要用到它，没有启动查看器"
    assert executor.started == []
    assert workflow.current_module.code_exe is None

    workflow.navigate_to("SUB003")  # whitespace-only text counts as empty
    with pytest.raises(QcEmptyValueError, match="image"):
        workflow.viewer_plan()


def test_viewer_plan_checks_every_command_group_for_empty_columns(tmp_path) -> None:
    subjects = _subjects().assign(mask=["/m/1.nii.gz", None, "/m/3.nii.gz"])
    module = _module()
    module["code"] = None
    module["commands"] = {
        "first": {"code": "freeview {image}", "interper": "direct"},
        "second": {"code": "fsleyes ${mask}", "interper": "direct"},
    }
    workflow = QcWorkflowService(
        module,
        subjects,
        rating_dir=tmp_path / "ratings",
        initial_easyqcid="SUB002",
        code_executor=_FakeExecutor(),
    )

    with pytest.raises(QcEmptyValueError) as caught:
        workflow.viewer_plan()
    assert caught.value.columns == ("mask",)


def test_partial_viewer_launch_failure_cleans_started_processes(tmp_path) -> None:
    executor = _FakeExecutor()
    module_source = _module()
    subjects_source = _subjects()
    original_module_source = deepcopy(module_source)
    original_subjects_source = subjects_source.copy(deep=True)

    def fail_start(*_args, **_kwargs):
        raise OSError("second viewer failed")

    executor.start_commands = fail_start
    workflow = QcWorkflowService(
        module_source,
        subjects_source,
        rating_dir=tmp_path / "RatingFiles" / "AnatQC" / "rater1",
        constants={"project": "synthetic"},
        code_executor=executor,
    )
    workflow.set_notes("unsaved draft must survive")
    before_module = workflow.current_module
    before_index = workflow.current_index
    before_dirty = workflow.dirty

    with pytest.raises(OSError, match="second viewer failed"):
        workflow.launch_viewer()
    assert executor.close_calls == 1
    assert workflow.current_module == before_module
    assert workflow.current_index == before_index
    assert workflow.dirty is before_dirty
    assert not (tmp_path / "RatingFiles").exists()
    assert module_source == original_module_source
    pd.testing.assert_frame_equal(subjects_source, original_subjects_source)


def test_watch_mode_without_rater_rejects_edits_and_writes_nothing(tmp_path) -> None:
    target = tmp_path / "should-not-exist"
    workflow = QcWorkflowService(
        _module(rater=""),
        _subjects(),
        rating_dir=target,
        code_executor=_FakeExecutor(),
    )

    assert workflow.watch_mode
    assert "rater" in workflow.read_only_reason.lower()
    with pytest.raises(QcReadOnlyError):
        workflow.set_score("1", "Good")
    with pytest.raises(QcReadOnlyError):
        workflow.save()
    assert not target.exists()
    assert workflow.viewer_plan().commands


def test_initial_read_only_is_a_presentation_hint_not_a_core_write_block(
    tmp_path,
) -> None:
    workflow = _workflow(tmp_path, initial_read_only=True)

    assert workflow.initial_read_only
    assert not workflow.watch_mode
    assert workflow.read_only_reason == ""

    workflow.set_score("1", "Good")
    workflow.set_tag("1", True)
    workflow.set_notes("corrected after review")
    saved = workflow.save()

    assert saved.exists()
    assert workflow.current_module.scores["1"].value == "Good"
    assert workflow.current_module.tags["1"].value is True
    assert workflow.current_module.notes == "corrected after review"


def test_save_preserves_full_module_payload_and_schema_version(tmp_path) -> None:
    workflow = _workflow(tmp_path)
    workflow.set_score("1", "Good")
    workflow.set_tag("1", True)
    workflow.set_notes("Reviewed carefully")

    path = workflow.save()
    payload = json.loads(path.read_text(encoding="utf-8"))

    assert payload["schema_version"] == 3
    assert payload["name"] == "AnatQC"
    assert payload["label"] == "Anatomical image quality"
    assert payload["button"] == {"help": "Open SOP"}
    assert payload["code"] == _module()["code"]
    assert payload["scores"]["1"]["value"] == "Good"
    assert payload["tags"]["1"]["value"] is True
    assert payload["notes"] == "Reviewed carefully"


def test_failed_save_does_not_advance_or_delete_previous_rating(monkeypatch, tmp_path) -> None:
    workflow = _workflow(tmp_path)
    workflow.set_score("1", "Good")
    target = tmp_path / "RatingFiles" / "AnatQC" / "rater1"
    target.mkdir(parents=True)
    old = target / "unrelated-sentinel.json"
    old.write_text("{}", encoding="utf-8")

    def fail_save(*_args, **_kwargs):
        raise OSError("atomic write failed")

    monkeypatch.setattr(RatingService, "save_rating_to_rater_dir", fail_save)

    with pytest.raises(OSError, match="atomic write failed"):
        workflow.save_and_move(1)
    assert workflow.current_index == 0
    assert workflow.current_easyqcid == "SUB001"
    assert old.exists()


def test_save_refuses_to_overwrite_a_rating_edited_outside_while_open(tmp_path) -> None:
    workflow = _workflow(tmp_path)
    workflow.set_score("1", "Good")
    path = workflow.save()
    # Leave the case and come back: the rating is loaded from disk again.
    assert workflow.move(1)
    assert workflow.move(-1)
    edited = json.loads(path.read_text(encoding="utf-8"))
    edited["notes"] = "edited outside EasyQC"
    path.write_text(json.dumps(edited), encoding="utf-8")
    edited_bytes = path.read_bytes()

    workflow.set_score("1", "Poor")
    with pytest.raises(RatingIdentityConflictError) as exc_info:
        workflow.save()

    assert str(exc_info.value) == (
        "这个评分文件在打开之后被改过（可能是在外部编辑，或另一个窗口保存的），这次没有保存："
        f"{path}。请关闭并重新打开质控窗口，或先刷新项目。"
    )
    assert path.read_bytes() == edited_bytes


def test_save_does_not_rebuild_a_project_folder_that_moved_away(tmp_path) -> None:
    project_folder = tmp_path / "easyqc_SYNTHETIC"
    workflow = QcWorkflowService(
        _module(),
        _subjects(),
        rating_dir=project_folder / "RatingFiles" / "AnatQC" / "rater1",
        constants={"project": "synthetic"},
        code_executor=_FakeExecutor(),
    )
    workflow.set_score("1", "Good")
    workflow.save()
    assert (project_folder / "RatingFiles").is_dir()
    project_folder.rename(tmp_path / "easyqc_moved_away")
    entries_before = sorted(tmp_path.rglob("*"))
    workflow.set_score("1", "Poor")

    with pytest.raises(RatingIdentityConflictError) as exc_info:
        workflow.save()

    assert str(exc_info.value) == (
        f"项目文件夹不在原来的位置：{project_folder}。请在“项目管理”里重新导入，或把文件夹改回去"
    )
    assert not project_folder.exists()
    assert sorted(tmp_path.rglob("*")) == entries_before


def test_schema_drift_forces_read_only_but_keeps_saved_rating_visible(tmp_path) -> None:
    target = tmp_path / "RatingFiles" / "AnatQC" / "rater1"
    target.mkdir(parents=True)
    saved = _module()
    saved.update({"easyqcid": "SUB001", "rater": "rater1"})
    saved["schema_version"] = 3
    saved["scores"]["1"]["num_"] = "Reject,Accept"
    saved["scores"]["1"]["value"] = "Accept"
    (target / "AnatQC-rater1-SUB001.json").write_text(
        json.dumps(saved), encoding="utf-8"
    )

    workflow = _workflow(tmp_path)

    assert workflow.watch_mode
    assert "schema" in workflow.read_only_reason.lower()
    assert workflow.current_module.scores["1"].value == "Accept"
    with pytest.raises(QcReadOnlyError):
        workflow.set_score("1", "Good")
    with pytest.raises(QcReadOnlyError):
        workflow.save()


@pytest.mark.parametrize(
    "change",
    ["removed_score", "removed_tag", "renamed_score", "added_score", "added_tag", "renamed_tag"],
)
def test_schema_drift_blocks_overwrite_and_preserves_original_bytes(tmp_path, change) -> None:
    """EQC-D001: schema comparison must protect both sides of the snapshot."""
    saved = _module()
    saved.update({"schema_version": 3, "easyqcid": "SUB001"})
    saved["scores"]["1"]["value"] = "Good"
    current = _module()
    if change == "removed_score":
        saved["scores"]["2"] = {**saved["scores"]["1"], "label": "Old dimension"}
    elif change == "removed_tag":
        saved["tags"]["2"] = {"label": "Old artifact", "value": True}
    elif change == "renamed_score":
        current["scores"]["1"]["label"] = "Different dimension"
    elif change == "added_score":
        current["scores"]["2"] = {**current["scores"]["1"], "label": "New dimension"}
    elif change == "added_tag":
        current["tags"]["2"] = {"label": "New artifact", "value": False}
    elif change == "renamed_tag":
        current["tags"]["1"]["label"] = "Different artifact"
    path = tmp_path / "RatingFiles" / "AnatQC" / "rater1" / "AnatQC-rater1-SUB001.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(saved), encoding="utf-8")
    original = path.read_bytes()

    workflow = _workflow(tmp_path, module=current)

    assert workflow.watch_mode
    assert "schema" in workflow.read_only_reason.lower()
    with pytest.raises(QcReadOnlyError):
        workflow.set_score("1", "Poor")
    with pytest.raises(QcReadOnlyError):
        workflow.save_and_move(1)
    assert workflow.current_easyqcid == "SUB001"
    assert path.read_bytes() == original
    assert workflow.navigate_to("SUB002")
    assert not workflow.watch_mode


def test_viewer_change_with_identical_rating_schema_remains_editable(tmp_path) -> None:
    saved = _module()
    saved.update({"schema_version": 3, "easyqcid": "SUB001"})
    saved["scores"]["1"]["value"] = "Good"
    path = tmp_path / "RatingFiles" / "AnatQC" / "rater1" / "AnatQC-rater1-SUB001.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(saved), encoding="utf-8")
    current = _module()
    current["code"] = "viewer {image} --new-layout"

    workflow = _workflow(tmp_path, module=current)

    assert not workflow.watch_mode
    workflow.set_score("1", "Fair")
    assert workflow.save() == path
    assert json.loads(path.read_text(encoding="utf-8"))["scores"]["1"]["value"] == "Fair"


def test_schema_drift_reason_clears_after_successful_case_navigation(tmp_path) -> None:
    target = tmp_path / "RatingFiles" / "AnatQC" / "rater1"
    target.mkdir(parents=True)
    saved = _module()
    saved.update({"easyqcid": "SUB001", "rater": "rater1"})
    saved["schema_version"] = 3
    saved["scores"]["1"]["num_"] = "Reject,Accept"
    saved["scores"]["1"]["value"] = "Accept"
    (target / "AnatQC-rater1-SUB001.json").write_text(
        json.dumps(saved), encoding="utf-8"
    )

    workflow = _workflow(tmp_path)
    assert workflow.watch_mode
    assert "schema" in workflow.read_only_reason.lower()

    assert workflow.navigate_to("SUB002")

    assert not workflow.watch_mode
    assert workflow.read_only_reason == ""
    assert workflow.current_module.scores["1"].value is None
    workflow.set_score("1", "Good")
    assert workflow.dirty


def test_session_watch_reason_survives_case_reason_clear(tmp_path) -> None:
    target = tmp_path / "RatingFiles" / "AnatQC" / "rater1"
    target.mkdir(parents=True)
    saved = _module(watch_mode=True)
    saved.update({"easyqcid": "SUB001", "rater": "rater1"})
    saved["schema_version"] = 3
    saved["scores"]["1"]["num_"] = "Reject,Accept"
    saved["scores"]["1"]["value"] = "Accept"
    (target / "AnatQC-rater1-SUB001.json").write_text(
        json.dumps(saved), encoding="utf-8"
    )

    workflow = _workflow(tmp_path, module=_module(watch_mode=True))
    assert "watch mode" in workflow.read_only_reason.lower()
    assert "schema" in workflow.read_only_reason.lower()

    assert workflow.navigate_to("SUB002")

    assert workflow.watch_mode
    assert "watch mode" in workflow.read_only_reason.lower()
    assert "schema" not in workflow.read_only_reason.lower()
    with pytest.raises(QcReadOnlyError):
        workflow.set_score("1", "Good")
    with pytest.raises(QcReadOnlyError):
        workflow.save()


def test_failed_target_load_restores_prior_case_draft_and_reasons(
    monkeypatch,
    tmp_path,
) -> None:
    workflow = _workflow(tmp_path)
    workflow.set_score("1", "Good")
    workflow.set_notes("draft remains")
    before = workflow.current_module
    before_reason = workflow.read_only_reason

    target = tmp_path / "RatingFiles" / "AnatQC" / "rater1"
    target.mkdir(parents=True)
    saved = _module()
    saved.update({"easyqcid": "SUB002", "rater": "rater1"})
    saved["schema_version"] = 3
    (target / "AnatQC-rater1-SUB002.json").write_text(
        json.dumps(saved),
        encoding="utf-8",
    )
    rating_files_before = {
        path.name: path.read_bytes() for path in sorted(target.glob("*.json"))
    }

    def fail_target_load(_path):
        raise OSError("target rating unavailable")

    monkeypatch.setattr(
        RatingService,
        "load_rating_payload",
        staticmethod(fail_target_load),
    )

    with pytest.raises(OSError, match="target rating unavailable"):
        workflow.navigate_to("SUB002", discard_changes=True)

    assert workflow.current_index == 0
    assert workflow.current_easyqcid == "SUB001"
    assert workflow.current_module == before
    assert workflow.current_module.scores["1"].value == "Good"
    assert workflow.current_module.notes == "draft remains"
    assert workflow.dirty
    assert workflow.read_only_reason == before_reason
    assert not workflow.watch_mode
    assert {
        path.name: path.read_bytes() for path in sorted(target.glob("*.json"))
    } == rating_files_before


@pytest.mark.parametrize(
    "identities",
    [(["SUB001", "SUB001"]), (["SUB001", "  "])],
)
def test_session_rejects_duplicate_or_blank_qc_identity(tmp_path, identities) -> None:
    source = pd.DataFrame({"easyqcid": identities, "image": ["a", "b"]})

    with pytest.raises(QcIdentityError):
        QcWorkflowService(
            _module(),
            source,
            rating_dir=tmp_path,
            code_executor=_FakeExecutor(),
        )


def test_unsaved_draft_blocks_plain_navigation(tmp_path) -> None:
    workflow = _workflow(tmp_path)
    workflow.set_notes("draft")

    with pytest.raises(QcSessionError, match="还没有保存"):
        workflow.navigate_to("SUB002")
    assert workflow.current_easyqcid == "SUB001"


def test_closed_workflow_rejects_late_mutation_and_save(tmp_path) -> None:
    workflow = _workflow(tmp_path)
    workflow.close()

    with pytest.raises(QcSessionError, match="已关闭"):
        workflow.set_score("1", "Good")
    with pytest.raises(QcSessionError, match="已关闭"):
        workflow.save()


def test_has_viewer_command_reflects_the_module_template(tmp_path) -> None:
    """QC start opens the viewer only when one exists."""

    assert _workflow(tmp_path / "with").has_viewer_command is True
    module = _module()
    module["code"] = "   "
    assert _workflow(tmp_path / "without", module=module).has_viewer_command is False


@pytest.mark.parametrize(("control", "closes"), [(True, 1), (False, 0)])
def test_relaunch_viewer_reruns_current_item_like_navigation(
    tmp_path,
    control,
    closes,
) -> None:
    """Reopening the current item follows the module's close-before-launch policy."""

    executor = _FakeExecutor()
    module = _module()
    module["control"] = control
    workflow = _workflow(tmp_path, module=module, executor=executor)
    workflow.launch_viewer()

    workflow.relaunch_viewer()

    assert executor.close_calls == closes
    assert len(executor.started) == 2
    assert executor.started[1][0] == executor.started[0][0]
    assert workflow.current_easyqcid == "SUB001"


def _failing_viewer_module() -> dict:
    """A direct-mode command that exits with an error right after starting."""

    script = "import sys; print('debug viewer broke', file=sys.stderr); sys.exit(5)"
    module = _module()
    module["code"] = subprocess.list2cmdline([sys.executable, "-c", script])
    module["interper"] = "direct"
    return module


def test_debug_launch_checks_the_startup_window_by_default(tmp_path) -> None:
    """A debugger run keeps the checked start unless the caller defers it."""

    executor = CodeExecutor()
    workflow = _workflow(tmp_path, module=_failing_viewer_module(), executor=executor)
    try:
        with pytest.raises(CodeExecutorError, match="debug viewer broke"):
            workflow.debug_launch("SUB002", workflow.current_module)
        assert executor.current_processes == []
        assert not workflow.viewer_startup_pending
    finally:
        workflow.close()


def test_debug_launch_without_waiting_reports_a_failed_start_later(
    tmp_path, monkeypatch
) -> None:
    """Like moving to an item: the start returns once the commands are
    started and the startup window is checked afterwards; the session stays."""

    monkeypatch.setattr("core.code_executor._VIEWER_STARTUP_TIMEOUT", 1.0)
    executor = CodeExecutor()
    workflow = _workflow(tmp_path, module=_failing_viewer_module(), executor=executor)
    try:
        started = time.monotonic()
        processes = workflow.debug_launch(
            "SUB002", workflow.current_module, wait_for_startup=False
        )
        assert time.monotonic() - started < 0.6
        assert len(processes) == 1
        assert workflow.viewer_startup_pending
        assert workflow.current_easyqcid == "SUB001"
        # Not due yet: nothing is reported, nothing waits.
        assert workflow.check_viewer_startup() == ()
        assert workflow.viewer_startup_pending

        time.sleep(1.1)
        messages = workflow.check_viewer_startup()
        assert len(messages) == 1 and "debug viewer broke" in messages[0]
        assert not workflow.viewer_startup_pending
        assert executor.current_processes == []
        events = workflow.command_output_since(0).events
        assert any(event.kind == "exit" and event.returncode == 5 for event in events)
        assert {event.context.easyqcid for event in events} == {"SUB002"}
    finally:
        workflow.close()


def test_debug_launch_leaves_executors_without_the_deferred_check_alone(tmp_path) -> None:
    """A duck-typed executor is not asked for the keyword it does not know."""

    executor = _FakeExecutor()
    workflow = _workflow(tmp_path, executor=executor)

    workflow.debug_launch("SUB003", workflow.current_module, wait_for_startup=False)

    assert len(executor.started) == 1
    assert not workflow.viewer_startup_pending
    assert workflow.check_viewer_startup() == ()
    workflow.close()


def test_running_commands_and_stop_are_delegated_to_the_executor(tmp_path) -> None:
    class Tracking(_FakeExecutor):
        def __init__(self):
            super().__init__()
            self.stopped = []

        def running_commands(self):
            return ("one", "two")

        def stop_commands(self, execution_ids):
            self.stopped.append(tuple(execution_ids))
            return len(self.stopped[-1])

    executor = Tracking()
    workflow = _workflow(tmp_path, executor=executor)

    assert workflow.running_commands() == ("one", "two")
    assert workflow.stop_commands(["C001"]) == 1
    assert executor.stopped == [("C001",)]
    workflow.close()
    with pytest.raises(QcSessionError):
        workflow.running_commands()


def _linked_subjects() -> pd.DataFrame:
    subjects = _subjects()
    subjects["restscore"] = pd.array(["Good", None, "Poor"], dtype="string")
    return subjects


def _plain(series: pd.Series) -> list:
    """Column values with missing cells as None, whatever their dtype."""
    return [None if pd.isna(value) else value for value in series]


def _linked_workflow(
    tmp_path: Path,
    *,
    subjects=None,
    constants=None,
    initial_easyqcid=None,
    association_columns=("restscore",),
    executor=None,
) -> QcWorkflowService:
    module = _module()
    module["code"] = "MULTICMD echo {restscore};|itksnap ${restscore} $image"
    return QcWorkflowService(
        module,
        subjects if subjects is not None else _linked_subjects(),
        rating_dir=tmp_path / "ratings",
        constants=constants,
        code_executor=executor or _FakeExecutor(),
        initial_easyqcid=initial_easyqcid,
        association_columns=association_columns,
    )


def test_associated_columns_are_variables_in_every_placeholder_form(tmp_path) -> None:
    workflow = _linked_workflow(tmp_path)

    assert workflow.viewer_plan().commands == {
        0: "echo Good",
        1: "itksnap Good /data/1.nii.gz",
    }
    rows, _constants = workflow.debug_variables()
    assert _plain(rows["restscore"]) == ["Good", None, "Poor"]
    workflow.navigate_to("SUB003")
    assert workflow.viewer_plan().commands == {
        0: "echo Poor",
        1: "itksnap Poor /data/3.nii.gz",
    }


def test_associated_column_that_is_empty_or_shares_a_constant_name_stops_the_launch(
    tmp_path,
) -> None:
    executor = _FakeExecutor()
    workflow = _linked_workflow(
        tmp_path, initial_easyqcid="SUB002", executor=executor
    )

    with pytest.raises(QcEmptyValueError) as caught:
        workflow.launch_viewer()
    assert caught.value.columns == ("restscore",)
    assert str(caught.value) == "这一条的列 restscore 为空，命令要用到它，没有启动查看器"
    assert executor.started == []

    # The rule for list columns: a name that is also a project constant is an error.
    clashing = _linked_workflow(tmp_path, constants={"restscore": "constant-value"})
    with pytest.raises(QcSessionError, match="restscore"):
        clashing.viewer_plan()


def test_refresh_association_values_matches_rows_by_easyqcid_and_keeps_the_queue(
    tmp_path,
) -> None:
    workflow = _linked_workflow(tmp_path, initial_easyqcid="SUB002")
    before, _ = workflow.debug_variables()

    # Keys in another order than the queue: a value follows its entry.
    workflow.refresh_association_values(
        pd.DataFrame(
            {"restscore": pd.array(["Poor", None, "Fair"], dtype="string")},
            index=pd.Index(["SUB003", "SUB002", "SUB001"], name="easyqcid"),
        )
    )
    rows, _ = workflow.debug_variables()
    assert rows["easyqcid"].tolist() == before["easyqcid"].tolist()
    assert _plain(rows["restscore"]) == ["Fair", None, "Poor"]
    assert workflow.current_easyqcid == "SUB002"


def test_refresh_blanks_a_removed_associated_column_and_adds_a_new_one(
    tmp_path,
) -> None:
    from models.qcmodule import QCModule

    workflow = _linked_workflow(tmp_path)
    workflow.refresh_association_values(
        pd.DataFrame(
            {"mask": ["/m/1.nii.gz", "/m/2.nii.gz", "/m/3.nii.gz"]},
            index=pd.Index(["SUB001", "SUB002", "SUB003"], name="easyqcid"),
        )
    )
    rows, _ = workflow.debug_variables()
    assert rows.columns.tolist() == ["easyqcid", "image", "restscore", "mask"]
    assert rows["restscore"].isna().all()
    assert rows["mask"].tolist() == ["/m/1.nii.gz", "/m/2.nii.gz", "/m/3.nii.gz"]

    workflow.replace_viewer_commands(
        QCModule.from_legacy_dict({**_module(), "code": "freeview {mask}"})
    )
    assert workflow.viewer_plan().commands == {0: "freeview /m/1.nii.gz"}
    # A command that still uses the removed column names it and does not run.
    workflow.replace_viewer_commands(
        QCModule.from_legacy_dict({**_module(), "code": "freeview {restscore}"})
    )
    with pytest.raises(QcEmptyValueError) as caught:
        workflow.viewer_plan()
    assert caught.value.columns == ("restscore",)


def test_session_rejects_unknown_association_columns_and_unkeyed_values(
    tmp_path,
) -> None:
    with pytest.raises(QcSessionError, match="restscore"):
        _linked_workflow(tmp_path, subjects=_subjects())

    workflow = _linked_workflow(tmp_path)
    with pytest.raises(TypeError, match="easyqcid"):
        workflow.refresh_association_values(
            pd.DataFrame({"easyqcid": ["SUB001"], "restscore": ["Good"]})
        )
    with pytest.raises(TypeError):
        workflow.refresh_association_values("restscore")
    rows, _ = workflow.debug_variables()
    assert _plain(rows["restscore"]) == ["Good", None, "Poor"]


# --- Several sessions on the same module and rater ------------------------------


def _stored_score(path):
    return json.loads(path.read_text(encoding="utf-8"))["scores"]["1"]["value"]


def test_a_session_that_shows_an_old_state_never_overwrites_a_newer_rating(tmp_path) -> None:
    """Both sessions open on an unrated item; one of them rates it."""

    first, second = _workflow(tmp_path), _workflow(tmp_path)
    first.set_score("1", "Good")
    path = first.save()

    with pytest.raises(RatingChangedElsewhereError):
        second.save()  # untouched: would have blanked the rating
    second.set_score("1", "Poor")
    with pytest.raises(RatingChangedElsewhereError):
        second.save()
    assert _stored_score(path) == "Good"
    assert second.dirty and second.current_module.scores["1"].value == "Poor"
    assert second.stored_summary()[0] == "Good"

    second.save(overwrite=True)
    assert _stored_score(path) == "Poor"
    # Now the first one is behind; it can also take over what is stored.
    first.set_notes("x")
    with pytest.raises(RatingChangedElsewhereError):
        first.save()
    first.reload_current()
    assert not first.dirty and first.current_module.scores["1"].value == "Poor"
    first.set_score("1", "Good")
    first.save()
    first.set_score("1", "Fair")
    first.save()  # its own saves are never in its way
    assert _stored_score(path) == "Fair"


def test_an_idle_session_takes_over_what_another_one_saved(tmp_path) -> None:
    first, second = _workflow(tmp_path), _workflow(tmp_path)
    first.set_score("1", "Good")
    path = first.save()
    assert second.holds_rating(path) and not second.holds_rating(tmp_path / "x.json")
    assert second.rating_saved_elsewhere("SUB001")
    assert second.current_module.scores["1"].value == "Good"
    assert not second.rating_saved_elsewhere("SUB001")  # nothing new
    second.save()

    # Another item: only its status in the queue changes.
    first.move(1)
    first.set_score("1", "Poor")
    first.save()
    assert not second.rating_saved_elsewhere("SUB002")
    assert second.queue_summary("SUB002")[0] == "Poor"
    assert second.current_easyqcid == "SUB001"

    # Unsaved changes are kept; saving them then asks.
    second.set_score("1", "Fair")
    first.move(-1)
    first.set_notes("again")
    first.save()
    assert not second.rating_saved_elsewhere("SUB001")
    assert second.dirty and second.current_module.scores["1"].value == "Fair"
    with pytest.raises(RatingChangedElsewhereError):
        second.save()


def test_the_viewer_opened_here_stays_on_the_record_after_a_reload(tmp_path) -> None:
    first, second = _workflow(tmp_path), _workflow(tmp_path)
    second.launch_viewer()
    commands = second.current_module.code_exe
    assert commands
    first.set_notes("no viewer")
    first.save()
    assert second.rating_saved_elsewhere("SUB001")
    assert second.current_module.code_exe == commands
    assert second.current_module.notes == "no viewer"
