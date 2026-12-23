from __future__ import annotations

import os
import random
import re
import subprocess
import sys
from datetime import datetime, timezone
from itertools import product
from types import SimpleNamespace

import pytest

from core import command_output as command_output_module
from core.command_output import CommandOutputJournal, ViewerExecutionContext
from utils import record_text


def _context(
    *,
    module_name: str = "AnatQC",
    rater: str = "rater1",
    easyqcid: str = "SUB001",
    command_index: int = 0,
) -> ViewerExecutionContext:
    return ViewerExecutionContext(
        module_name=module_name,
        rater=rater,
        easyqcid=easyqcid,
        command_index=command_index,
    )


def test_first_throughput_normalizes_real_subprocess_output_to_session_log(
    tmp_path,
) -> None:
    journal = CommandOutputJournal(log_root=tmp_path, retention_days=14)
    context = ViewerExecutionContext(
        module_name="AnatQC",
        rater="rater1",
        easyqcid="SUB001",
        command_index=0,
    )
    rendered_command = "fixture-viewer --subject SUB001"
    capture = journal.begin_execution(context, rendered_command)

    process = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import sys, time; "
                "print('volume loaded', flush=True); "
                "time.sleep(0.05); "
                "print('surface warning', file=sys.stderr, flush=True)"
            ),
        ],
        stdout=capture.stdout_handle,
        stderr=capture.stderr_handle,
        shell=False,
    )
    journal.mark_started(capture.execution_id, process.pid)
    returncode = process.wait(timeout=5)
    journal.poll()
    journal.finalize(capture.execution_id, returncode)

    first = journal.events_since(0)
    second = journal.events_since(0)
    kinds = [event.kind for event in first.events]

    assert returncode == 0
    assert kinds[:2] == ["start", "command"]
    assert "stdout" in kinds
    assert "stderr" in kinds
    assert kinds[-1] == "exit"
    assert {event.execution_id for event in first.events} == {
        capture.execution_id
    }
    assert first.events == second.events
    assert first.next_sequence == second.next_sequence
    assert any(event.text == "volume loaded" for event in first.events)
    assert any(event.text == "surface warning" for event in first.events)
    assert first.events[0].context == context
    assert first.events[-1].returncode == 0

    status = journal.status()
    assert status.file_logging_enabled is True
    assert status.session_log_path is not None
    log_text = status.session_log_path.read_text(encoding="utf-8")
    assert "fixture-viewer --subject SUB001" in log_text
    assert "volume loaded" in log_text
    assert "surface warning" in log_text
    assert "EXIT" in log_text

    journal.close()


def test_default_log_root_reuses_the_platform_log_resolver(
    tmp_path,
    monkeypatch,
) -> None:
    resolved_root = (tmp_path / "native-log-root").resolve()
    decision = SimpleNamespace(
        path=resolved_root,
        attempted_path=resolved_root,
        problem=None,
        source="platformdirs",
    )
    monkeypatch.setattr(
        command_output_module,
        "resolve_log_dir",
        lambda: decision,
        raising=False,
    )

    journal = CommandOutputJournal()

    assert journal.status().file_logging_enabled is True
    assert journal.status().session_log_path is not None
    assert journal.status().session_log_path.parent == (
        resolved_root / "viewer-commands"
    )
    journal.close()


def test_cleanup_removes_only_expired_owned_command_output_artifacts(
    tmp_path,
    monkeypatch,
) -> None:
    command_dir = tmp_path / "viewer-commands"
    command_dir.mkdir()
    old_log = command_dir / "viewer_commands_20000101_010101_123.log"
    boundary_log = command_dir / "viewer_commands_20000102_010101_123.log"
    recent_log = command_dir / "viewer_commands_20990101_010101_123.log"
    unrelated_log = command_dir / "viewer_commands_manual.log"
    old_spool = command_dir / ".spool_20000101_010101_123"
    recent_spool = command_dir / ".spool_20990101_010101_123"
    unrelated_spool = command_dir / ".spool_manual"
    old_log.write_text("old", encoding="utf-8")
    boundary_log.write_text("boundary", encoding="utf-8")
    recent_log.write_text("recent", encoding="utf-8")
    unrelated_log.write_text("unrelated", encoding="utf-8")
    for directory in (old_spool, recent_spool, unrelated_spool):
        directory.mkdir()
        (directory / "capture.stdout").write_text("output", encoding="utf-8")

    now = 2_000_000_000.0
    monkeypatch.setattr(command_output_module.time, "time", lambda: now)
    boundary_timestamp = now - (14 * 24 * 60 * 60)
    old_timestamp = boundary_timestamp - 1
    recent_timestamp = boundary_timestamp + 1
    for path in (old_log, old_spool):
        os.utime(path, (old_timestamp, old_timestamp))
    for path in (recent_log, recent_spool):
        os.utime(path, (recent_timestamp, recent_timestamp))
    os.utime(boundary_log, (boundary_timestamp, boundary_timestamp))
    os.utime(unrelated_log, (old_timestamp, old_timestamp))
    os.utime(unrelated_spool, (old_timestamp, old_timestamp))

    journal = CommandOutputJournal(log_root=tmp_path, retention_days=14)

    assert not old_log.exists()
    assert not old_spool.exists()
    assert boundary_log.read_text(encoding="utf-8") == "boundary"
    assert recent_log.read_text(encoding="utf-8") == "recent"
    assert recent_spool.is_dir()
    assert unrelated_log.read_text(encoding="utf-8") == "unrelated"
    assert unrelated_spool.is_dir()
    journal.close()


def test_unavailable_persistent_root_degrades_to_temp_with_one_warning(
    tmp_path,
) -> None:
    unavailable_root = tmp_path / "not-a-directory"
    unavailable_root.write_text("occupied", encoding="utf-8")

    journal = CommandOutputJournal(log_root=unavailable_root)
    first = journal.begin_execution(_context(), "viewer first")
    second = journal.begin_execution(
        _context(easyqcid="SUB002", command_index=1),
        "viewer second",
    )
    first.stdout_handle.write(b"first output\n")
    second.stderr_handle.write(b"second warning\n")
    first.close_parent_handles()
    second.close_parent_handles()
    journal.finalize(first.execution_id, 0)
    journal.finalize(second.execution_id, 0)

    status = journal.status()
    warnings = [
        event for event in journal.events_since(0).events
        if event.kind == "warning" and "日志文件" in event.text
    ]
    assert status.file_logging_enabled is False
    assert status.session_log_path is None
    assert status.warning_message is not None
    assert "没有日志文件" in status.warning_message
    assert len(warnings) == 1
    assert first.stdout_path.exists()
    assert not str(first.stdout_path).startswith(str(unavailable_root))
    assert any(
        event.kind == "stdout" and event.text == "first output"
        for event in journal.events_since(0).events
    )
    journal.close()


def test_invalid_utf8_controls_partial_and_long_lines_normalize_without_loss(
    tmp_path,
) -> None:
    journal = CommandOutputJournal(
        log_root=tmp_path,
        read_budget_bytes=8 * 1024,
        max_events=100,
    )
    capture = journal.begin_execution(_context(), "viewer unsafe-output")
    capture.stdout_handle.write(
        b"\x1b[31mred\x1b[0m\tok\x00bell\x07bad:\xff\npartial"
    )

    initial = journal.poll()

    assert [event.text for event in initial if event.kind == "stdout"] == [
        "red\tok bell bad:\ufffd"
    ]
    long_tail = "x" * 200_000
    capture.stdout_handle.write((" tail-" + long_tail).encode("utf-8"))
    capture.close_parent_handles()
    journal.finalize(capture.execution_id, 0)
    valid_replacement = journal.begin_execution(
        _context(easyqcid="SUB002", command_index=1),
        "viewer valid-replacement-character",
    )
    valid_replacement.stdout_handle.write(
        "literal \ufffd character\n".encode("utf-8")
    )
    valid_replacement.close_parent_handles()
    journal.finalize(valid_replacement.execution_id, 0)

    events = journal.events_since(0).events
    output_texts = [
        event.text for event in events
        if event.execution_id == capture.execution_id
        and event.kind == "stdout"
    ]
    decode_warnings = [
        event for event in events
        if event.kind == "warning" and "utf-8" in event.text.lower()
    ]
    assert "\x1b" not in "".join(output_texts)
    assert "\x00" not in "".join(output_texts)
    assert "\x07" not in "".join(output_texts)
    assert output_texts[0] == "red\tok bell bad:\ufffd"
    assert "".join(output_texts[1:]) == "partial tail-" + long_tail
    assert len(output_texts) > 3
    assert max(len(text) for text in output_texts) <= 64 * 1024
    assert len(decode_warnings) == 1
    assert decode_warnings[0].execution_id == capture.execution_id
    journal.close()


def test_only_cr_lf_delimit_records_and_other_line_controls_do_not_drop_text(
    tmp_path,
) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    capture = journal.begin_execution(_context(), "viewer line-controls")
    capture.stdout_handle.write(
        "alpha\x0bbeta\x0cgamma\u0085delta\n".encode("utf-8")
    )
    capture.close_parent_handles()
    journal.finalize(capture.execution_id, 0)

    output_texts = [
        event.text
        for event in journal.events_since(0).events
        if event.kind == "stdout"
    ]
    assert output_texts == ["alpha beta gamma delta"]
    journal.close()


def test_newline_terminated_long_record_is_chunked_without_loss(
    tmp_path,
) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    capture = journal.begin_execution(_context(), "viewer long-record")
    long_record = "z" * 200_000
    capture.stdout_handle.write((long_record + "\n").encode("utf-8"))
    capture.close_parent_handles()
    journal.finalize(capture.execution_id, 0)

    output_texts = [
        event.text
        for event in journal.events_since(0).events
        if event.kind == "stdout"
    ]
    assert "".join(output_texts) == long_record
    assert len(output_texts) > 3
    assert max(len(text) for text in output_texts) <= 64 * 1024
    journal.close()


def test_start_and_command_are_canonical_safe_text_without_mutating_command(
    tmp_path,
) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    context = _context(module_name="Anat\x0bQC")
    rendered_command = "\x1b[31mviewer\x1b[0m first\nsecond\x00"

    capture = journal.begin_execution(context, rendered_command)
    capture.close_parent_handles()
    journal.finalize(capture.execution_id, 0)

    events = journal.events_since(0).events
    start_event = next(event for event in events if event.kind == "start")
    command_event = next(event for event in events if event.kind == "command")
    assert start_event.text.startswith("module=Anat QC ")
    assert command_event.text == "viewer first second "
    assert journal._executions[capture.execution_id].command == rendered_command
    log_text = journal.status().session_log_path.read_text(encoding="utf-8")
    assert "\x1b" not in log_text
    assert "\x0b" not in log_text
    assert "\x00" not in log_text
    assert "COMMAND viewer first second " in log_text
    journal.close()


def test_transient_capture_read_failure_warns_once_and_retries(
    tmp_path,
) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    capture = journal.begin_execution(_context(), "viewer retry")
    capture.close_parent_handles()
    capture.stdout_path.unlink()

    journal.poll()
    journal.poll()
    capture.stdout_path.write_bytes(b"recovered output\n")
    journal.finalize(capture.execution_id, 0)

    events = journal.events_since(0).events
    read_warnings = [
        event for event in events
        if event.kind == "warning" and "stdout" in event.text.lower()
    ]
    assert len(read_warnings) == 1
    assert any(
        event.kind == "stdout" and event.text == "recovered output"
        for event in events
    )
    journal.close()


def test_high_volume_concurrent_processes_do_not_deadlock_and_poll_is_bounded(
    tmp_path,
) -> None:
    budget = 4096
    journal = CommandOutputJournal(
        log_root=tmp_path,
        read_budget_bytes=budget,
        max_events=5000,
    )
    captures = [
        journal.begin_execution(
            _context(easyqcid=f"SUB00{index}", command_index=index),
            f"fixture-viewer {token}",
        )
        for index, token in enumerate(("A", "B"), start=1)
    ]
    processes = []
    for capture, token in zip(captures, ("A", "B"), strict=True):
        process = subprocess.Popen(
            [
                sys.executable,
                "-c",
                (
                    "import sys; token=sys.argv[1]; "
                    "sys.stdout.write((token * 64 + '\\n') * 1200); "
                    "sys.stdout.flush(); "
                    "sys.stderr.write(token + '-done\\n'); "
                    "sys.stderr.flush()"
                ),
                token,
            ],
            stdout=capture.stdout_handle,
            stderr=capture.stderr_handle,
            shell=False,
        )
        journal.mark_started(capture.execution_id, process.pid)
        processes.append(process)

    returncodes = [process.wait(timeout=10) for process in processes]
    first_poll = journal.poll()
    first_poll_bytes = sum(
        len(event.text.encode("utf-8")) + 1
        for event in first_poll
        if event.kind in {"stdout", "stderr"}
    )
    for capture, returncode in zip(captures, returncodes, strict=True):
        journal.finalize(capture.execution_id, returncode)

    events = journal.events_since(0).events
    stdout_by_execution = {
        capture.execution_id: "".join(
            event.text
            for event in events
            if event.execution_id == capture.execution_id
            and event.kind == "stdout"
        )
        for capture in captures
    }
    assert returncodes == [0, 0]
    assert first_poll_bytes <= budget
    assert set(stdout_by_execution[captures[0].execution_id]) == {"A"}
    assert set(stdout_by_execution[captures[1].execution_id]) == {"B"}
    assert all(len(text) == 64 * 1200 for text in stdout_by_execution.values())
    assert {
        event.execution_id for event in events if event.kind == "exit"
    } == {capture.execution_id for capture in captures}
    journal.close()


def test_memory_truncation_is_explicit_while_session_log_remains_complete(
    tmp_path,
) -> None:
    journal = CommandOutputJournal(log_root=tmp_path, max_events=5)
    capture = journal.begin_execution(_context(), "viewer many-lines")
    source_lines = [f"unique-line-{index:02d}" for index in range(20)]
    capture.stdout_handle.write(
        ("\n".join(source_lines) + "\n").encode("utf-8")
    )
    capture.close_parent_handles()
    journal.finalize(capture.execution_id, 0)

    batch = journal.events_since(0)
    log_text = batch.status.session_log_path.read_text(encoding="utf-8")
    assert batch.truncated is True
    assert len(batch.events) == 5
    assert all(line in log_text for line in source_lines)
    assert "START" in log_text
    assert "EXIT" in log_text
    journal.close()


def test_finalize_is_idempotent_and_rejects_invalid_return_codes(
    tmp_path,
) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    capture = journal.begin_execution(_context(), "viewer finalize")
    capture.stdout_handle.write(b"tail without newline")
    capture.close_parent_handles()

    first = journal.finalize(capture.execution_id, 7)
    second = journal.finalize(capture.execution_id, 7)

    assert any(event.kind == "stdout" for event in first)
    assert [event.kind for event in first][-1] == "exit"
    assert second == ()
    assert len(
        [event for event in journal.events_since(0).events if event.kind == "exit"]
    ) == 1
    with pytest.raises(ValueError, match="another code"):
        journal.finalize(capture.execution_id, 8)
    with pytest.raises(TypeError, match="returncode"):
        journal.finalize("missing", "0")
    with pytest.raises(TypeError, match="returncode"):
        journal.finalize("missing", True)
    with pytest.raises(KeyError, match="unknown execution_id"):
        journal.finalize("missing", 0)
    journal.close()


def test_context_allows_explicit_empty_rater_and_identity_but_rejects_nontext(
    tmp_path,
) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    context = _context(rater="", easyqcid="")

    capture = journal.begin_execution(context, "viewer no-rater-yet")
    capture.close_parent_handles()
    journal.finalize(capture.execution_id, 0)

    assert journal.events_since(0).events[0].context == context
    with pytest.raises(TypeError, match="context.rater"):
        journal.begin_execution(_context(rater=None), "viewer invalid-rater")
    with pytest.raises(TypeError, match="context.easyqcid"):
        journal.begin_execution(
            _context(easyqcid=None),
            "viewer invalid-identity",
        )
    journal.close()


def test_session_log_append_failure_degrades_once_while_capture_continues(
    tmp_path,
) -> None:
    class FailingLogHandle:
        def __init__(self) -> None:
            self.closed = False

        def write(self, _text: str) -> None:
            raise OSError("controlled disk-full failure")

        def flush(self) -> None:
            raise AssertionError("flush must not follow a failed write")

        def close(self) -> None:
            self.closed = True

    journal = CommandOutputJournal(log_root=tmp_path)
    journal._log_handle.close()
    failing_handle = FailingLogHandle()
    journal._log_handle = failing_handle

    capture = journal.begin_execution(_context(), "viewer disk-full")
    capture.stdout_handle.write(b"still visible in memory\n")
    capture.close_parent_handles()
    journal.finalize(capture.execution_id, 0)

    batch = journal.events_since(0)
    persistence_warnings = [
        event for event in batch.events
        if event.kind == "warning" and "日志文件" in event.text
    ]
    assert failing_handle.closed is True
    assert batch.status.file_logging_enabled is False
    assert batch.status.session_log_path is None
    assert len(persistence_warnings) == 1
    assert any(
        event.kind == "stdout" and event.text == "still visible in memory"
        for event in batch.events
    )
    journal.close()


def test_easyqc_notes_are_english_in_the_file_and_program_output_is_as_printed(
    tmp_path, monkeypatch,
) -> None:
    """The log file is a record; the output panel shows the note in the
    interface language, so the event keeps its source text."""

    monkeypatch.setattr(
        record_text, "_translation",
        {"命令启动失败: x": "Could not start the command: x"}.__getitem__,
    )
    journal = CommandOutputJournal(log_root=tmp_path)
    capture = journal.begin_execution(_context(), "viewer 图像.nii.gz")
    os.write(capture.stderr_handle.fileno(), "错误：文件不存在\n".encode())
    capture.close_parent_handles()
    journal.record_execution_warning(capture.execution_id, "命令启动失败: x")
    journal.finalize(capture.execution_id, 127)

    warning = next(e for e in journal.events_since(0).events if e.kind == "warning")
    assert warning.text == "命令启动失败: x"
    log_text = journal.status().session_log_path.read_text(encoding="utf-8")
    assert "WARNING Could not start the command: x\n" in log_text
    assert "COMMAND viewer 图像.nii.gz\n" in log_text
    assert "STDERR  错误：文件不存在\n" in log_text
    journal.close()


def test_exit_after_requested_stop_is_flagged_and_logged(tmp_path) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    try:
        capture = journal.begin_execution(
            ViewerExecutionContext(
                module_name="AnatQC",
                rater="rater1",
                easyqcid="SUB001",
                command_index=0,
            ),
            "viewer scan.nii.gz",
        )
        for handle in (capture.stdout_handle, capture.stderr_handle):
            handle.close()
        journal.mark_started(capture.execution_id, 4321)
        journal.mark_stop_requested(capture.execution_id)
        events = journal.finalize(capture.execution_id, -15)
        exit_event = events[-1]
        assert exit_event.kind == "exit"
        assert exit_event.returncode == -15
        assert exit_event.stop_requested is True
        assert exit_event.text == "code=-15 stopped-by-easyqc"

        second = journal.begin_execution(
            ViewerExecutionContext(
                module_name="AnatQC",
                rater="rater1",
                easyqcid="SUB002",
                command_index=0,
            ),
            "viewer scan.nii.gz",
        )
        for handle in (second.stdout_handle, second.stderr_handle):
            handle.close()
        normal_exit = journal.finalize(second.execution_id, 3)[-1]
        assert normal_exit.stop_requested is False
        assert normal_exit.text == "code=3"
    finally:
        journal.close()


def test_journals_created_in_the_same_second_get_separate_files(tmp_path) -> None:
    """Each QC window has its own executor and journal; several can start
    within one second and must not share (or fail on) the same files."""

    journals = [CommandOutputJournal(log_root=tmp_path) for _ in range(3)]
    try:
        assert len({journal.session_id for journal in journals}) == 3
        assert all(journal.status().file_logging_enabled for journal in journals)
        paths = {journal.status().session_log_path for journal in journals}
        assert len(paths) == 3
    finally:
        for journal in journals:
            journal.close()


def test_osc_title_sequences_ended_by_bel_or_st_are_removed_whole() -> None:
    """OSC 标题设置整段清洗（BEL 或 ESC \\ 结尾），不再漏出标题文字（L-36）。"""

    sanitize = CommandOutputJournal._sanitize

    assert sanitize("\x1b]0;title abc\x07") == ""
    assert sanitize("\x1b]0;title abc\x1b\\") == ""
    assert sanitize("before\x1b]0;title abc\x07after") == "beforeafter"
    assert sanitize("before\x1b]0;title abc\x1b\\after") == "beforeafter"
    assert sanitize("\x1b]0;window title\x07 after-osc") == " after-osc"


@pytest.mark.parametrize(
    "text, expected",
    (
        # OSC 8 超链接的开、标签、关：标签保留
        ("\x1b]8;;http://x\x1b\\link\x1b]8;;\x1b\\", "link"),
        # 两个 ESC \ 结尾的 OSC 夹着可见文字
        ("\x1b]0;a\x1b\\ visible \x1b]0;b\x1b\\", " visible "),
        # ESC \ 结尾的 OSC 之后还有 BEL 结尾的 OSC
        ("\x1b]0;a\x1b\\b\x1b]1;c\x07", "b"),
        # 两个 BEL 结尾的 OSC
        ("\x1b]0;a\x07b\x1b]1;c\x07", "b"),
        # 正文里夹着别的转义：OSC 在那里被打断，后面的可见文字不能被吞掉
        ("\x1b]0;a\x1b[31m red\x1b]0;b\x07", "0;a red"),
    ),
    ids=("osc8-hyperlink", "st-st-around-text", "st-then-bel", "bel-bel", "interrupted"),
)
def test_osc_body_stops_at_its_first_terminator(text, expected) -> None:
    """OSC 正文到第一个结束符为止，结束符之后的可见文字原样保留。"""

    assert CommandOutputJournal._sanitize(text) == expected


def test_osc_without_a_terminator_keeps_the_result_from_before_the_fix() -> None:
    """没有结束符的 ESC ] 仍按两字符转义处理，与修复前相同。"""

    sanitize = CommandOutputJournal._sanitize

    assert sanitize("\x1b]0;title") == "0;title"
    assert sanitize("x\x1b]0;title") == "x0;title"


def test_csi_and_two_character_escapes_are_cleaned_as_before() -> None:
    """L-36 只让 OSC 分支可达：CSI 序列与双字符转义的清洗结果不变。"""

    sanitize = CommandOutputJournal._sanitize

    assert sanitize("\x1b[31mred\x1b[0m plain") == "red plain"
    assert sanitize("\x1b[2J\x1b[H\x1b[1;32mclear\x1b[0m") == "clear"
    assert sanitize("\x1bM\x1b^\x1b_") == ""
    assert sanitize("\x1b^x\x1b_y\x1b\\z") == "xyz"


def test_osc_title_output_does_not_leak_into_events_or_session_log(tmp_path) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    capture = journal.begin_execution(_context(), "viewer osc-title")
    capture.stdout_handle.write(
        b"\x1b]0;secret-title-one\x07loaded\n\x1b]2;secret-title-two\x1b\\done\n"
    )
    capture.close_parent_handles()
    journal.finalize(capture.execution_id, 0)

    events = journal.events_since(0).events
    assert [event.text for event in events if event.kind == "stdout"] == [
        "loaded",
        "done",
    ]
    log_text = journal.status().session_log_path.read_text(encoding="utf-8")
    assert "secret-title" not in log_text
    journal.close()


# ---------------------------------------------------------------------------
# M-25: the batched journal must behave exactly like the per-character one
# ---------------------------------------------------------------------------

# Verbatim copies of the code CommandOutputJournal had before M-25.  They are
# the oracle of the tests below; do not "improve" them.  One deliberate
# exception: the escape pattern was changed with L-36 (2026-12-18) and must
# stay identical to the product's ``_ANSI_ESCAPE``; everything else here is
# still the verbatim pre-M-25 code.
_REFERENCE_ANSI_ESCAPE = re.compile(
    r"\x1B(?:[@-Z\\\^_]|\[[0-?]*[ -/]*[@-~]|\][^\x07\x1B]*(?:\x07|\x1B\\)|\])"
)


def _reference_split_cr_lf_records(
    text: str,
    *,
    final: bool,
) -> tuple[list[str], str]:
    records: list[str] = []
    record_start = 0
    index = 0
    while index < len(text):
        character = text[index]
        if character not in {"\r", "\n"}:
            index += 1
            continue
        if character == "\r" and index == len(text) - 1 and not final:
            break
        records.append(text[record_start:index])
        if (
            character == "\r"
            and index + 1 < len(text)
            and text[index + 1] == "\n"
        ):
            index += 2
        else:
            index += 1
        record_start = index
    return records, text[record_start:]


def _reference_sanitize(text: str) -> str:
    without_ansi = _REFERENCE_ANSI_ESCAPE.sub("", text)
    return "".join(
        character if character.isprintable() or character == "\t" else " "
        for character in without_ansi
    )


_LONG_RECORD = "x" * (64 * 1024 + 3584)  # longer than one event text

_RECORD_CORPUS = [
    ("empty", ""),
    ("ascii-lines", "alpha\nbeta\ngamma\n"),
    ("crlf", "alpha\r\nbeta\r\n"),
    ("lone-cr", "alpha\rbeta\r"),
    ("chinese", "读取\n测试\r\n数据"),
    ("tabs", "a\tb\nc\td\r\n"),
    ("empty-lines", "a\n\n\nb\n\n"),
    ("only-terminators", "\r\n\r\n\r\r\n"),
    ("trailing-lone-cr", "line\r"),
    ("trailing-lone-cr-after-crlf", "a\r\nb\r"),
    ("trailing-crlf", "line\r\n"),
    ("trailing-lf", "line\n"),
    ("no-terminator", "no terminator at all"),
    ("long-records", _LONG_RECORD + "\n" + _LONG_RECORD + "\r"),
    ("ansi-and-osc", "\x1b[31mred\x1b[0m\r\x1b]0;title\x07\n\x1b]8;;u\x1b\\\n"),
    ("control-characters", "a\x00b\x07c\x7f\xa0\u200b\xad\r\n"),
    ("c1-controls", "\x80\x85\x9b\x9f\n"),
    ("other-line-controls", "a\x0bb\x0cc\x1cd\x85e\n"),
    ("cr-between-crlf", "a\r\n\rb\r\n\r\n"),
]
_RECORD_TEXTS = [text for _, text in _RECORD_CORPUS]
_RECORD_IDS = [name for name, _ in _RECORD_CORPUS]

_SANITIZE_CORPUS = [
    ("empty", ""),
    ("ascii", "plain ascii line"),
    ("tabs", "with\ttwo\ttabs"),
    ("chinese", "读取 测试 数据 µs ∑ ok"),
    ("chinese-and-tab", "中文\t混合"),
    ("csi-colours", "\x1b[31mred\x1b[0m plain"),
    ("csi-parameters", "\x1b[2J\x1b[H\x1b[1;32mclear\x1b[0m"),
    ("osc-bel", "\x1b]0;window title\x07 after-osc"),
    ("osc-st", "\x1b]8;;http://x\x1b\\link\x1b]8;;\x1b\\"),
    ("esc-single-character", "\x1bM\x1b7\x1b8\x1b="),
    ("unterminated-csi", "\x1b[31m"),
    ("unterminated-osc", "\x1b]0;unterminated osc"),
    ("bel", "bell\x07"),
    ("nul-c0-del", "nul\x00soh\x01\x1fdel\x7f"),
    ("c1-controls", "\x80\x85\x9b\x9f C1"),
    ("nbsp-zwsp-soft-hyphen", "nbsp\xa0zwsp\u200bshy\xad"),
    ("printable-non-ascii", "combining e\u0301 emoji 😀"),
    ("line-separators", "\u2028line\u2029sep"),
    ("cr-and-lf", "a\rb\nc\r\nd"),
    ("everything-at-once", "\x1b[31m\t\x1b[0m\x00"),
    ("ansi-long-record", "\x1b[31m" + _LONG_RECORD + "\x1b[0m"),
    ("long-record-with-tab", _LONG_RECORD + "\t" + "y" * 10),
]
_SANITIZE_TEXTS = [text for _, text in _SANITIZE_CORPUS]
_SANITIZE_IDS = [name for name, _ in _SANITIZE_CORPUS]


@pytest.mark.parametrize("final", [True, False])
@pytest.mark.parametrize("text", _RECORD_TEXTS, ids=_RECORD_IDS)
def test_split_cr_lf_records_equals_the_per_character_reference(
    text,
    final,
) -> None:
    assert CommandOutputJournal._split_cr_lf_records(text, final=final) == (
        _reference_split_cr_lf_records(text, final=final)
    )


@pytest.mark.parametrize("text", _SANITIZE_TEXTS, ids=_SANITIZE_IDS)
def test_sanitize_equals_the_per_character_reference(text) -> None:
    assert CommandOutputJournal._sanitize(text) == _reference_sanitize(text)


def _stream_steps(split, pieces: list[str]) -> list[tuple[list[str], str]]:
    """Feed ``pieces`` the way _read_stream does: carry the tail, cut at each
    non-final piece, flush once with final=True.  Return every intermediate
    (records, tail) pair."""
    pending = ""
    steps: list[tuple[list[str], str]] = []
    for piece in pieces:
        records, pending = split(pending + piece, final=False)
        steps.append((records, pending))
    records, pending = split(pending, final=True)
    steps.append((records, pending))
    return steps


def test_split_cr_lf_records_in_streamed_pieces_equals_the_reference() -> None:
    split = CommandOutputJournal._split_cr_lf_records

    # Every text over {a, CR, LF} up to length 6, cut at every possible place.
    for length in range(7):
        for characters in product("a\r\n", repeat=length):
            text = "".join(characters)
            for cuts in range(1 << max(length - 1, 0)):
                pieces, start = [], 0
                for position in range(1, length):
                    if cuts >> (position - 1) & 1:
                        pieces.append(text[start:position])
                        start = position
                pieces.append(text[start:])
                assert _stream_steps(split, pieces) == _stream_steps(
                    _reference_split_cr_lf_records, pieces
                ), (pieces,)

    # Longer texts with multi-byte characters, tabs and escapes.
    generator = random.Random(25)
    alphabet = "a中\t\r\n\x1b[0m\x07 "
    for _ in range(300):
        text = "".join(
            generator.choice(alphabet) for _ in range(generator.randrange(1, 80))
        )
        for _ in range(5):
            count = min(len(text) - 1, generator.randrange(0, 4))
            cuts = sorted(generator.sample(range(1, len(text)), count))
            pieces = [
                text[start:stop]
                for start, stop in zip([0] + cuts, cuts + [len(text)])
            ]
            assert _stream_steps(split, pieces) == _stream_steps(
                _reference_split_cr_lf_records, pieces
            ), (pieces,)


def test_sanitize_of_control_character_mixtures_equals_the_reference() -> None:
    sanitize = CommandOutputJournal._sanitize
    generator = random.Random(25)
    alphabet = "ab中\t\r\n\x1b[]0;m\x07\x00\x7f\xa0\u200b\xad\x85"
    for _ in range(3000):
        text = "".join(
            generator.choice(alphabet) for _ in range(generator.randrange(0, 24))
        )
        assert sanitize(text) == _reference_sanitize(text), (text,)


class _FrozenClock(datetime):
    """A wall clock that stands still, in UTC: the recorded session log is
    byte-for-byte the same on every machine."""

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 17, 12, 0, 0, 123456, tzinfo=timezone.utc)

    def astimezone(self, tz=None):
        return self


def _rows(events) -> list[tuple]:
    return [
        (
            event.sequence,
            event.execution_id,
            event.kind,
            event.text,
            event.returncode,
            event.stop_requested,
        )
        for event in events
    ]


def _drive_recorded_scenario(journal: CommandOutputJournal):
    """Writes, polls and finalizes whose output was recorded from the
    per-character implementation before M-25 was changed."""
    first = journal.begin_execution(
        _context(), "viewer \x1b[31mrun\x1b[0m\t--verbose\x07"
    )
    second = journal.begin_execution(
        _context(easyqcid="SUB002", command_index=1), "viewer second"
    )
    writes = [
        (first.stdout_handle, "甲乙\r\n丙\r".encode()),
        (first.stderr_handle, b"w\x1b[31m!\x1b[0m\n\n"),
        (first.stdout_handle, b"\nline1\r"),
        (second.stdout_handle, "中文\tok\x00\n".encode()),
        (second.stderr_handle, b"\r\n"),
        (first.stdout_handle, b"\nline2\r\n\n"),
        (first.stderr_handle, b"\xff bad utf8\n"),
        (second.stdout_handle, b"z" * 70),
        (second.stdout_handle, b"\n"),
        (first.stdout_handle, b"tail"),
        (second.stderr_handle, b"no newline at end"),
    ]
    calls = []
    for handle, data in writes:
        handle.write(data)
        calls.append(("poll", _rows(journal.poll())))
    journal.mark_stop_requested(second.execution_id)
    calls.append(("finalize C001", _rows(journal.finalize(first.execution_id, 0))))
    calls.append(("finalize C002", _rows(journal.finalize(second.execution_id, -15))))
    calls.append(
        ("finalize C002 again", _rows(journal.finalize(second.execution_id, -15)))
    )
    calls.append(("poll", _rows(journal.poll())))
    for capture in (first, second):
        capture.close_parent_handles()
    log_text = journal.status().session_log_path.read_text(encoding="utf-8")
    return calls, log_text, journal.status().warning_message


_RECORDED_CALLS = [
    ("poll", []),
    ("poll", []),
    ("poll", []),
    ("poll", []),
    ("poll", [(5, "C002", "stderr", "", None, False)]),
    ("poll", []),
    ("poll", [(6, "C001", "stderr", "w!", None, False)]),
    (
        "poll",
        [
            (7, "C001", "stdout", "甲乙", None, False),
            (
                8,
                "C001",
                "warning",
                "Invalid UTF-8 bytes in stderr were replaced.",
                None,
                False,
            ),
            (9, "C001", "stderr", "", None, False),
        ],
    ),
    ("poll", [(10, "C002", "stdout", "中文\tok ", None, False)]),
    ("poll", []),
    ("poll", []),
    (
        "finalize C001",
        [
            (11, "C001", "stdout", "丙", None, False),
            (12, "C001", "stdout", "line1", None, False),
            (13, "C001", "stdout", "line2", None, False),
            (14, "C001", "stdout", "", None, False),
            (15, "C001", "stdout", "tail", None, False),
            (16, "C001", "stderr", "\ufffd bad utf8", None, False),
            (17, "C001", "exit", "code=0", 0, False),
        ],
    ),
    (
        "finalize C002",
        [
            (18, "C002", "stdout", "z" * 70, None, False),
            (19, "C002", "stderr", "no newline at end", None, False),
            (20, "C002", "exit", "code=-15 stopped-by-easyqc", -15, True),
        ],
    ),
    ("finalize C002 again", []),
    ("poll", []),
]
_RECORDED_TIMESTAMP = "[2026-12-17T12:00:00.123+00:00]"
_RECORDED_SESSION_LOG_LINES = tuple(
    _RECORDED_TIMESTAMP + " " + line
    for line in (
        "[C001] START   module=AnatQC rater=rater1 easyqcid=SUB001 index=0",
        "[C001] COMMAND viewer run\t--verbose ",
        "[C002] START   module=AnatQC rater=rater1 easyqcid=SUB002 index=1",
        "[C002] COMMAND viewer second",
        "[C002] STDERR  ",
        "[C001] STDERR  w!",
        "[C001] STDOUT  甲乙",
        "[C001] WARNING Invalid UTF-8 bytes in stderr were replaced.",
        "[C001] STDERR  ",
        "[C002] STDOUT  中文\tok ",
        "[C001] STDOUT  丙",
        "[C001] STDOUT  line1",
        "[C001] STDOUT  line2",
        "[C001] STDOUT  ",
        "[C001] STDOUT  tail",
        "[C001] STDERR  \ufffd bad utf8",
        "[C001] EXIT    code=0",
        "[C002] STDOUT  " + "z" * 70,
        "[C002] STDERR  no newline at end",
        "[C002] EXIT    code=-15 stopped-by-easyqc",
    )
)
_RECORDED_WARNING_MESSAGE = "Invalid UTF-8 bytes in stderr were replaced."


def test_recorded_events_and_session_log_are_unchanged(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(command_output_module, "datetime", _FrozenClock)
    journal = CommandOutputJournal(log_root=tmp_path, read_budget_bytes=7)
    try:
        calls, log_text, warning_message = _drive_recorded_scenario(journal)
        events = journal.events_since(0).events
    finally:
        journal.close()

    assert calls == _RECORDED_CALLS
    assert log_text == "\n".join(_RECORDED_SESSION_LOG_LINES) + "\n"
    assert warning_message == _RECORDED_WARNING_MESSAGE
    for execution_id in ("C001", "C002"):
        own = [event for event in events if event.execution_id == execution_id]
        exits = [event for event in own if event.kind == "exit"]
        assert len(exits) == 1
        assert exits[0] is own[-1]


class _TickingClock(datetime):
    """A wall clock that moves one millisecond ahead every time it is read."""

    ticks = 0

    @classmethod
    def now(cls, tz=None):
        cls.ticks += 1
        return datetime(
            2026, 12, 17, 12, 0, 0, cls.ticks * 1000, tzinfo=timezone.utc
        )


def test_one_call_shares_one_timestamp_between_its_events(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(command_output_module, "datetime", _TickingClock)
    _TickingClock.ticks = 0
    journal = CommandOutputJournal(log_root=tmp_path)
    try:
        first = journal.begin_execution(_context(), "viewer batched")
        second = journal.begin_execution(
            _context(easyqcid="SUB002", command_index=1), "viewer second"
        )
        first.stdout_handle.write(b"one\ntwo\nthree\n")
        first.stderr_handle.write(b"err\n")
        second.stdout_handle.write("中文\n".encode())
        command_time = journal.events_since(0).events[1].timestamp

        polled = journal.poll()

        assert [event.text for event in polled] == [
            "one",
            "two",
            "three",
            "err",
            "中文",
        ]
        assert {event.timestamp for event in polled} == {polled[0].timestamp}
        assert polled[0].timestamp > command_time

        # Outside poll()/finalize() every event still reads the clock itself.
        journal.begin_execution(
            _context(easyqcid="SUB003", command_index=2), "viewer outside a call"
        )
        assert journal.events_since(0).events[-1].timestamp > polled[0].timestamp

        first.stdout_handle.write(b"last line without newline")
        for capture in (first, second):
            capture.close_parent_handles()
        finalized = journal.finalize(first.execution_id, 7)

        assert [event.kind for event in finalized] == ["stdout", "exit"]
        assert {event.timestamp for event in finalized} == {finalized[0].timestamp}
        assert finalized[0].timestamp > polled[0].timestamp
    finally:
        journal.close()


def _formatted(event) -> str:
    return (
        f"[{event.timestamp.isoformat(timespec='milliseconds')}] "
        f"[{event.execution_id}] {event.kind.upper():7s} {event.text}\n"
    )


def _assert_session_log_on_disk_holds_every_event(
    journal: CommandOutputJournal,
) -> None:
    """Read the log through a separate handle: only flushed lines are visible."""
    on_disk = journal.status().session_log_path.read_text(encoding="utf-8")
    assert on_disk == "".join(
        _formatted(event) for event in journal.events_since(0).events
    )


class _FlushCountingHandle:
    """The real session-log handle, counting flush() calls."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.flush_calls = 0

    def write(self, text: str) -> None:
        self._inner.write(text)

    def flush(self) -> None:
        self.flush_calls += 1
        self._inner.flush()

    def close(self) -> None:
        self._inner.close()


def test_log_lines_of_one_call_are_flushed_once_before_it_returns(tmp_path) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    try:
        journal._log_handle = _FlushCountingHandle(journal._log_handle)
        handle = journal._log_handle
        first = journal.begin_execution(_context(), "viewer batched")
        second = journal.begin_execution(
            _context(easyqcid="SUB002", command_index=1), "viewer second"
        )
        first.stdout_handle.write(b"one\ntwo\nthree\n")
        first.stderr_handle.write(b"err\n")
        second.stdout_handle.write("中文\n".encode())

        flushes = handle.flush_calls
        polled = journal.poll()

        assert len(polled) == 5
        assert handle.flush_calls - flushes == 1
        _assert_session_log_on_disk_holds_every_event(journal)

        # Outside poll()/finalize() a line is still flushed as soon as written.
        journal.begin_execution(
            _context(easyqcid="SUB003", command_index=2), "viewer outside a call"
        )
        _assert_session_log_on_disk_holds_every_event(journal)

        flushes = handle.flush_calls
        assert journal.poll() == ()
        assert handle.flush_calls == flushes

        first.stdout_handle.write(b"last line without newline")
        for capture in (first, second):
            capture.close_parent_handles()
        flushes = handle.flush_calls
        finalized = journal.finalize(first.execution_id, 7)

        assert [event.kind for event in finalized] == ["stdout", "exit"]
        assert handle.flush_calls - flushes == 1
        _assert_session_log_on_disk_holds_every_event(journal)
    finally:
        journal.close()


_PERSISTENCE_FAILURE_MESSAGE = (
    "命令输出的日志文件写不进去（OSError），"
    "这次运行的输出只留在内存里"
)


class _FlushFailingHandle:
    """A disk that accepts the lines but cannot store them: flush() fails."""

    def __init__(self) -> None:
        self.writes = 0
        self.closed = False

    def write(self, _text: str) -> None:
        self.writes += 1

    def flush(self) -> None:
        raise OSError("controlled disk-full failure")

    def close(self) -> None:
        self.closed = True


class _WriteFailingHandle:
    """A disk that fills up in the middle of one call."""

    def __init__(self, successful_writes: int) -> None:
        self.successful_writes = successful_writes
        self.writes = 0
        self.failed = False
        self.closed = False

    def write(self, _text: str) -> None:
        self.writes += 1
        if self.writes > self.successful_writes:
            self.failed = True
            raise OSError("controlled disk-full failure")

    def flush(self) -> None:
        if self.failed:
            raise AssertionError("flush must not follow a failed write")

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    "make_handle",
    [
        pytest.param(_FlushFailingHandle, id="flush-fails-at-the-end-of-the-call"),
        pytest.param(
            lambda: _WriteFailingHandle(successful_writes=1),
            id="write-fails-inside-the-call",
        ),
    ],
)
def test_persistence_failure_inside_a_call_closes_the_log_with_the_same_message(
    tmp_path,
    make_handle,
) -> None:
    journal = CommandOutputJournal(log_root=tmp_path)
    try:
        first = journal.begin_execution(_context(), "viewer disk-full")
        second = journal.begin_execution(
            _context(easyqcid="SUB002", command_index=1), "viewer second"
        )
        journal._log_handle.close()
        failing = make_handle()
        journal._log_handle = failing
        first.stdout_handle.write(b"first\nsecond\n")
        first.stderr_handle.write(b"third")
        for capture in (first, second):
            capture.close_parent_handles()

        finalized = journal.finalize(first.execution_id, 0)

        assert failing.closed is True
        assert [
            event.text
            for event in finalized
            if event.kind in ("stdout", "stderr")
        ] == ["first", "second", "third"]
        assert [
            event.text
            for event in finalized
            if event.kind == "warning" and "日志文件" in event.text
        ] == [_PERSISTENCE_FAILURE_MESSAGE]
        status = journal.status()
        assert status.file_logging_enabled is False
        assert status.session_log_path is None
        assert status.warning_message == _PERSISTENCE_FAILURE_MESSAGE

        later = journal.finalize(second.execution_id, 0)

        assert [event.kind for event in later] == ["exit"]
        assert journal.status().warning_message == _PERSISTENCE_FAILURE_MESSAGE
    finally:
        journal.close()
