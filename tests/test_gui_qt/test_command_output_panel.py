from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication

from core.command_output import (
    CommandOutputBatch,
    CommandOutputEvent,
    CommandOutputStatus,
    ViewerExecutionContext,
)
from gui_qt.command_output_panel import CommandFailureWatcher, QtCommandOutputPanel
from gui_qt.i18n import LanguageController


class _FakeOutputProvider:
    def __init__(self, status: CommandOutputStatus) -> None:
        self.status = status
        self.events: list[CommandOutputEvent] = []
        self.calls: list[int] = []
        self.failures: list[Exception] = []
        self.truncated = False

    def add(self, *events: CommandOutputEvent) -> None:
        self.events.extend(events)

    def command_output_since(self, after_sequence: int) -> CommandOutputBatch:
        self.calls.append(after_sequence)
        if self.failures:
            raise self.failures.pop(0)
        latest_sequence = max(
            (event.sequence for event in self.events),
            default=after_sequence,
        )
        return CommandOutputBatch(
            events=tuple(
                event
                for event in self.events
                if event.sequence > after_sequence
            ),
            next_sequence=latest_sequence,
            truncated=self.truncated,
            status=self.status,
        )


def _status(
    log_path: Path | None = None,
    *,
    enabled: bool = True,
    warning: str | None = None,
) -> CommandOutputStatus:
    return CommandOutputStatus(
        session_id="20260814_120000_42",
        file_logging_enabled=enabled,
        session_log_path=log_path,
        warning_message=warning,
    )


def _event(
    sequence: int,
    kind: str,
    text: str,
    *,
    execution_id: str = "C001",
    returncode: int | None = None,
) -> CommandOutputEvent:
    return CommandOutputEvent(
        sequence=sequence,
        timestamp=datetime(2026, 8, 14, 12, 3, 4, 123000, tzinfo=timezone.utc),
        execution_id=execution_id,
        kind=kind,
        text=text,
        context=ViewerExecutionContext("AnatQC", "rater1", "SUB001", 0),
        returncode=returncode,
    )


def _stopped_panel(qtbot, provider, **kwargs) -> QtCommandOutputPanel:
    panel = QtCommandOutputPanel(provider, **kwargs)
    qtbot.addWidget(panel)
    panel.timer.stop()
    return panel


def test_panel_starts_200ms_timer_and_collects_while_collapsed(qtbot) -> None:
    provider = _FakeOutputProvider(_status())
    provider.add(_event(1, "stdout", "collected while collapsed"))
    panel = QtCommandOutputPanel(provider)
    qtbot.addWidget(panel)
    changes: list[bool] = []
    panel.expandedChanged.connect(changes.append)

    assert panel.timer.isActive()
    assert panel.timer.interval() == 200
    panel.timer.setInterval(60_000)
    panel.set_expanded(False)
    assert panel.body_widget.isHidden()
    assert panel.timer.isActive()

    panel.timer.timeout.emit()

    assert provider.calls == [0]
    assert "collected while collapsed" in panel.output_edit.toPlainText()
    assert panel.last_sequence == 1
    assert panel.timer.isActive()

    panel.set_expanded(False)
    panel.toggle_button.setFocus()
    qtbot.keyClick(panel.toggle_button, Qt.Key_Space)

    assert panel.expanded
    assert changes == [False, True]
    assert panel.timer.isActive()


def test_panel_formats_one_plain_chronological_timeline_and_running_count(
    qtbot,
) -> None:
    provider = _FakeOutputProvider(_status())
    provider.add(
        _event(1, "start", "module=AnatQC rater=rater1 easyqcid=SUB001 index=0"),
        _event(2, "command", "viewer '<scan>&$HOME'", execution_id="C001"),
        _event(3, "stdout", "外部 OUT 文本\t不翻译", execution_id="C001"),
        _event(
            4,
            "start",
            "module=AnatQC rater=rater2 easyqcid=SUB002 index=1",
            execution_id="C002",
        ),
        _event(5, "stderr", "warning <b>literal</b>", execution_id="C002"),
        _event(6, "warning", "persistence warning", execution_id="C002"),
        _event(7, "exit", "code=7", execution_id="C001", returncode=7),
    )
    panel = _stopped_panel(qtbot, provider)

    panel.refresh_output()

    lines = panel.output_edit.toPlainText().splitlines()
    assert len(lines) == 7
    assert [
        prefix in line
        for prefix, line in zip(
            ("START", "CMD", "OUT", "START", "ERR", "WARN", "EXIT"),
            lines,
        )
    ] == [True] * 7
    assert all("[12:03:04.123]" in line for line in lines)
    assert "[C001]" in lines[0]
    assert "[C002]" in lines[3]
    assert "viewer '<scan>&$HOME'" in lines[1]
    assert "外部 OUT 文本\t不翻译" in lines[2]
    assert "warning <b>literal</b>" in lines[4]
    assert panel.output_edit.isReadOnly()
    assert panel.running_label.text().endswith("1")


def test_semantic_blocks_have_distinct_foregrounds_and_plain_text_prefixes(
    qtbot,
) -> None:
    provider = _FakeOutputProvider(_status())
    provider.add(
        _event(1, "command", "viewer scan.nii.gz"),
        _event(2, "stdout", "loaded volume"),
        _event(3, "stderr", "optional surface missing"),
        _event(4, "exit", "code=2", returncode=2),
    )
    panel = _stopped_panel(qtbot, provider)

    panel.refresh_output()

    document = panel.output_edit.document()
    foregrounds = []
    for block_number in range(4):
        block = document.findBlockByNumber(block_number)
        fragment = block.begin().fragment()
        assert fragment.isValid()
        foregrounds.append(fragment.charFormat().foreground().color().name())

    assert len(set(foregrounds)) == 4
    assert [
        prefix in line
        for prefix, line in zip(
            ("CMD", "OUT", "ERR", "EXIT"),
            panel.output_edit.toPlainText().splitlines(),
        )
    ] == [True] * 4


def test_panel_keeps_exactly_newest_5000_blocks_without_touching_log(
    qtbot,
    tmp_path,
) -> None:
    log_path = tmp_path / "complete-session.log"
    log_path.write_text("complete disk history\n", encoding="utf-8")
    provider = _FakeOutputProvider(_status(log_path))
    provider.add(
        *(
            _event(index, "stdout", f"record-{index:04d}")
            for index in range(1, 5008)
        )
    )
    panel = _stopped_panel(qtbot, provider)

    panel.refresh_output()

    displayed = panel.output_edit.toPlainText().splitlines()
    assert panel.output_edit.document().maximumBlockCount() == 5000
    assert panel.output_edit.document().blockCount() == 5000
    assert len(displayed) == 5000
    assert "record-0008" in displayed[0]
    assert "record-5007" in displayed[-1]
    assert log_path.read_text(encoding="utf-8") == "complete disk history\n"


def test_refresh_follows_bottom_but_preserves_manual_scroll_position(
    qtbot,
    qapp,
) -> None:
    provider = _FakeOutputProvider(_status())
    provider.add(
        *(
            _event(index, "stdout", f"scroll-{index:03d}")
            for index in range(1, 121)
        )
    )
    panel = _stopped_panel(qtbot, provider)
    panel.resize(680, 220)
    panel.show()
    panel.refresh_output()
    qapp.processEvents()
    scrollbar = panel.output_edit.verticalScrollBar()

    assert scrollbar.maximum() > 0
    assert scrollbar.value() == scrollbar.maximum()

    manual_position = max(1, scrollbar.maximum() // 3)
    scrollbar.setValue(manual_position)
    provider.add(
        *(
            _event(index, "stdout", f"scroll-{index:03d}")
            for index in range(121, 126)
        )
    )
    panel.refresh_output()
    qapp.processEvents()

    assert scrollbar.value() == manual_position

    scrollbar.setValue(scrollbar.maximum())
    provider.add(_event(126, "stdout", "follow-bottom"))
    panel.refresh_output()
    qapp.processEvents()

    assert scrollbar.value() == scrollbar.maximum()


def test_copy_all_and_clear_display_use_only_the_display_cursor(qtbot) -> None:
    provider = _FakeOutputProvider(_status())
    provider.add(_event(1, "stdout", "first displayed"))
    panel = _stopped_panel(qtbot, provider)
    panel.refresh_output()
    displayed = panel.output_edit.toPlainText()

    qtbot.mouseClick(panel.copy_button, Qt.LeftButton)

    assert QApplication.clipboard().text() == displayed

    provider.add(_event(2, "stderr", "arrived before clear"))
    qtbot.mouseClick(panel.clear_button, Qt.LeftButton)

    assert provider.calls == [0, 1]
    assert panel.last_sequence == 2
    assert panel.clear_baseline == 2
    assert panel.output_edit.toPlainText() == ""

    provider.add(_event(3, "stdout", "arrived after clear"))
    panel.refresh_output()

    assert provider.calls[-1] == 2
    assert "arrived after clear" in panel.output_edit.toPlainText()
    assert "arrived before clear" not in panel.output_edit.toPlainText()


def test_open_log_uses_system_service_and_reports_recoverable_failure(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    log_path = tmp_path / "viewer.log"
    provider = _FakeOutputProvider(_status(log_path))
    panel = QtCommandOutputPanel(provider)
    qtbot.addWidget(panel)
    panel.timer.setInterval(60_000)
    opened: list[Path] = []
    monkeypatch.setattr(
        QDesktopServices,
        "openUrl",
        lambda url: opened.append(Path(url.toLocalFile())) or True,
    )
    panel.refresh_output()

    assert panel.open_log_button.isEnabled()
    qtbot.mouseClick(panel.open_log_button, Qt.LeftButton)
    assert opened == [log_path]

    monkeypatch.setattr(QDesktopServices, "openUrl", lambda _url: False)
    qtbot.mouseClick(panel.open_log_button, Qt.LeftButton)

    assert "无法打开" in panel.status_label.text()
    assert panel.timer.isActive()


def test_failed_open_log_note_outlives_polls_until_the_next_try(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """The poll used to wipe the note within one tick (200 ms)."""

    log_path = tmp_path / "viewer.log"
    provider = _FakeOutputProvider(_status(log_path))
    panel = _stopped_panel(qtbot, provider)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda _url: False)
    panel.refresh_output()
    assert panel.status_label.text() == "文件日志可用"

    qtbot.mouseClick(panel.open_log_button, Qt.LeftButton)

    assert panel.status_label.text() == "无法打开命令日志"
    for _ in range(3):  # three polls of a healthy provider
        panel.refresh_output()
    assert panel.status_label.text() == "无法打开命令日志"

    # The note being up does not freeze the log path and the button.
    provider.status = _status(enabled=False)
    panel.refresh_output()
    assert not panel.open_log_button.isEnabled()
    assert panel.status_label.text() == "无法打开命令日志"
    provider.status = _status(log_path)
    panel.refresh_output()
    assert panel.open_log_button.isEnabled()

    # A new try that fails again leaves its own note, detail included.
    def refuse(_url):
        raise OSError("no program is registered for .log")

    monkeypatch.setattr(QDesktopServices, "openUrl", refuse)
    qtbot.mouseClick(panel.open_log_button, Qt.LeftButton)
    assert (
        panel.status_label.text()
        == "无法打开命令日志：no program is registered for .log"
    )
    panel.refresh_output()
    assert (
        panel.status_label.text()
        == "无法打开命令日志：no program is registered for .log"
    )

    # While the note is up the provider's state is still followed: a try that
    # works shows that state at once, not the one from before the note.
    provider.status = _status(log_path, warning="disk almost full")
    panel.refresh_output()
    assert (
        panel.status_label.text()
        == "无法打开命令日志：no program is registered for .log"
    )
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda _url: True)
    qtbot.mouseClick(panel.open_log_button, Qt.LeftButton)
    assert panel.status_label.text() == "disk almost full"

    # From there the polls update the status again.
    provider.status = _status(log_path)
    panel.refresh_output()
    assert panel.status_label.text() == "文件日志可用"


def test_clear_display_drops_the_failed_open_log_note(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    provider = _FakeOutputProvider(_status(tmp_path / "viewer.log"))
    panel = _stopped_panel(qtbot, provider)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda _url: False)
    panel.refresh_output()
    qtbot.mouseClick(panel.open_log_button, Qt.LeftButton)
    assert panel.status_label.text() == "无法打开命令日志"

    qtbot.mouseClick(panel.clear_button, Qt.LeftButton)

    assert panel.status_label.text() == "文件日志可用"


def test_failed_open_log_note_gives_way_to_a_refresh_failure(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """A provider that fails is newer news than the note, and is not hidden."""

    provider = _FakeOutputProvider(_status(tmp_path / "viewer.log"))
    panel = _stopped_panel(qtbot, provider)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda _url: False)
    panel.refresh_output()
    qtbot.mouseClick(panel.open_log_button, Qt.LeftButton)

    provider.failures.append(RuntimeError("query broke"))
    panel.refresh_output()
    assert "query broke" in panel.status_label.text()

    panel.refresh_output()
    assert panel.status_label.text() == "文件日志可用"


def test_successful_open_log_leaves_a_refresh_failure_on_screen(
    qtbot,
    tmp_path,
    monkeypatch,
) -> None:
    """Opening the log is not a poll: it must not hide that the provider fails."""

    provider = _FakeOutputProvider(_status(tmp_path / "viewer.log"))
    panel = _stopped_panel(qtbot, provider)
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda _url: True)
    panel.refresh_output()
    provider.failures.append(RuntimeError("query broke"))
    panel.refresh_output()
    assert "query broke" in panel.status_label.text()

    qtbot.mouseClick(panel.open_log_button, Qt.LeftButton)

    assert "query broke" in panel.status_label.text()


def test_degraded_and_query_failures_stay_visible_and_timer_recovers(qtbot) -> None:
    provider = _FakeOutputProvider(
        _status(
            enabled=False,
            warning="persistent storage unavailable: permission denied",
        )
    )
    provider.truncated = True
    provider.failures.append(RuntimeError("temporary query failure"))
    panel = QtCommandOutputPanel(provider)
    qtbot.addWidget(panel)
    panel.timer.setInterval(60_000)

    panel.refresh_output()

    assert "temporary query failure" in panel.status_label.text()
    assert panel.timer.isActive()
    assert panel.last_sequence == 0
    assert provider.calls == [0]

    provider.add(_event(1, "warning", "memory capture continues"))
    panel.refresh_output()

    assert "persistent storage unavailable: permission denied" in (
        panel.status_label.text()
    )
    assert "较早" in panel.status_label.text()
    assert "memory capture continues" in panel.output_edit.toPlainText()
    assert not panel.open_log_button.isEnabled()
    assert panel.timer.isActive()
    assert provider.calls == [0, 0]


def test_public_controls_and_output_are_accessible_and_keyboard_focusable(
    qtbot,
) -> None:
    panel = _stopped_panel(qtbot, _FakeOutputProvider(_status()))

    assert panel.accessibleName()
    for control in (
        panel.toggle_button,
        panel.copy_button,
        panel.clear_button,
        panel.open_log_button,
        panel.output_edit,
        panel.status_label,
        panel.running_label,
    ):
        assert control.accessibleName(), type(control).__name__
    for control in (
        panel.toggle_button,
        panel.copy_button,
        panel.clear_button,
        panel.open_log_button,
        panel.output_edit,
    ):
        assert control.focusPolicy() != Qt.NoFocus, type(control).__name__


def test_language_switch_retranslates_fixed_ui_without_touching_output(
    qtbot,
    tmp_path,
) -> None:
    provider = _FakeOutputProvider(_status(tmp_path / "viewer.log"))
    provider.add(
        _event(1, "start", "module=解剖质控 rater=评分员甲"),
        _event(2, "stdout", "外部输出 🧠\t不翻译 <scan>&$HOME"),
    )
    language = LanguageController(
        settings=QSettings(str(tmp_path / "panel-language.ini"), QSettings.IniFormat)
    )
    panel = QtCommandOutputPanel(provider, language=language)
    qtbot.addWidget(panel)
    panel.timer.stop()
    panel.refresh_output()
    rendered = panel.output_edit.toPlainText()

    language.set_language("en")

    assert panel.title_label.text() == "Command output"
    assert panel.toggle_button.text() == "Collapse"
    assert panel.running_label.text() == "Running 1"
    assert panel.copy_button.text() == "Copy all"
    assert panel.clear_button.text() == "Clear display"
    assert panel.open_log_button.text() == "Open log"
    assert panel.status_label.text() == "File log available"
    assert panel.accessibleName() == "Command output panel"
    assert panel.output_edit.accessibleName() == "Viewer command output timeline"
    assert panel.output_edit.toPlainText() == rendered

    provider.status = _status(enabled=False, warning="permission denied")
    provider.truncated = True
    panel.refresh_output()
    assert "File log unavailable; in-memory display continues" in (
        panel.status_label.text()
    )
    assert "permission denied" in panel.status_label.text()
    assert "Earlier in-memory output is no longer available" in (
        panel.status_label.text()
    )

    panel.set_expanded(False)
    assert panel.toggle_button.text() == "Expand"
    assert panel.toggle_button.accessibleName() == "Expand command output"
    language.set_language("zh_CN")

    assert panel.title_label.text() == "命令输出"
    assert panel.toggle_button.text() == "展开"
    assert panel.running_label.text() == "运行中 1"
    assert "文件日志不可用；内存显示仍在继续" in panel.status_label.text()
    assert "permission denied" in panel.status_label.text()
    assert "较早的内存输出已不可用" in panel.status_label.text()
    assert panel.output_edit.toPlainText() == rendered


def test_failed_exit_is_signalled_once_per_failure(qtbot) -> None:
    """A command exiting with an error asks the owner to reveal the output."""

    provider = _FakeOutputProvider(_status())
    panel = _stopped_panel(qtbot, provider)
    failures: list[None] = []
    panel.commandFailed.connect(lambda: failures.append(None))

    provider.add(
        _event(1, "start", "", execution_id="OK"),
        _event(2, "exit", "", execution_id="OK", returncode=0),
    )
    panel.refresh_output()
    assert failures == []

    provider.add(
        _event(3, "start", "", execution_id="STOP"),
        replace(
            _event(4, "exit", "", execution_id="STOP", returncode=-15),
            stop_requested=True,
        ),
    )
    panel.refresh_output()
    assert failures == []  # EasyQC closing a viewer is not a failure

    provider.add(
        _event(5, "start", "", execution_id="BAD"),
        _event(6, "stderr", "freeview: command not found", execution_id="BAD"),
        _event(7, "exit", "", execution_id="BAD", returncode=127),
    )
    panel.refresh_output()
    assert failures == [None]
    panel.refresh_output()
    assert failures == [None]


def test_running_count_is_clickable_without_toggling_the_panel(qtbot) -> None:
    provider = _FakeOutputProvider(_status())
    panel = _stopped_panel(qtbot, provider)
    panel.show()
    panel.set_expanded(False)
    requests: list[None] = []
    panel.runningCommandsRequested.connect(lambda: requests.append(None))
    provider.add(_event(1, "start", "", execution_id="C1"))
    panel.refresh_output()
    assert panel.running_label.isVisible()
    assert panel.running_label.toolTip() == "点击查看或结束正在运行的命令"

    qtbot.mouseClick(panel.running_label, Qt.LeftButton)

    assert requests == [None]
    assert not panel.expanded  # the strip itself did not toggle
    panel.running_label.setFocus()
    qtbot.keyClick(panel.running_label, Qt.Key_Return)
    assert requests == [None, None]


def test_easyqc_warnings_follow_english_but_program_output_does_not(
    qtbot,
    tmp_path,
) -> None:
    """Patterns R2-8: EasyQC's own notes in the output read as English."""

    provider = _FakeOutputProvider(_status(tmp_path / "viewer.log"))
    provider.add(
        _event(1, "start", "module=解剖质控 rater=评分员甲"),
        _event(2, "warning", "命令启动失败: fsleyes /d/a.nii: [Errno 2] No such file"),
        _event(3, "stderr", "错误：文件不存在"),
    )
    language = LanguageController(
        settings=QSettings(str(tmp_path / "en.ini"), QSettings.IniFormat),
        language="en",
    )
    panel = _stopped_panel(qtbot, provider, language=language)
    panel.refresh_output()
    lines = panel.output_edit.toPlainText().splitlines()

    assert lines[1].endswith(
        "WARN  Could not start the command: fsleyes /d/a.nii: [Errno 2] No such file"
    )
    # The program's own output and the recorded context are data: unchanged.
    assert lines[2].endswith("错误：文件不存在")
    assert lines[0].endswith("module=解剖质控 rater=评分员甲")


def test_failure_watcher_logs_polling_errors_at_the_first_and_every_50th(
    qtbot,
    monkeypatch,
) -> None:
    """A provider that keeps raising is heard of, without flooding the log."""

    logged = []
    monkeypatch.setattr(
        "gui_qt.command_output_panel.log_error",
        lambda message, *_args, **_kwargs: logged.append(message),
    )
    provider = _FakeOutputProvider(_status())
    watcher = CommandFailureWatcher(provider, poll_interval_ms=60_000)
    provider.failures.extend(RuntimeError("journal is closed") for _ in range(102))
    failures = []
    watcher.failed.connect(failures.append)

    for _ in range(50):
        watcher.poll()
    assert len(logged) == 1
    assert "journal is closed" in logged[0]
    for _ in range(50):
        watcher.poll()
    assert len(logged) == 2
    for _ in range(2):
        watcher.poll()
    assert len(logged) == 3
    assert watcher.timer.isActive()  # polling goes on
    assert failures == []

    # The provider works again: nothing more is logged and a command that
    # failed is reported as before.
    watcher.poll()
    assert len(logged) == 3
    provider.add(_event(1, "exit", "code=3", returncode=3))
    watcher.poll()
    assert len(failures) == 1

    # A new run of failures counts from the start: its first one is logged,
    # its second is not.
    provider.failures.extend([RuntimeError("blip"), RuntimeError("blip again")])
    watcher.poll()
    assert len(logged) == 4
    assert "blip" in logged[3]
    watcher.poll()
    assert len(logged) == 4


def test_failure_watcher_logs_a_first_read_that_failed(qtbot, monkeypatch) -> None:
    logged = []
    monkeypatch.setattr(
        "gui_qt.command_output_panel.log_error",
        lambda message, *_args, **_kwargs: logged.append(message),
    )
    provider = _FakeOutputProvider(_status())
    provider.failures.append(RuntimeError("journal is closed"))

    watcher = CommandFailureWatcher(provider, poll_interval_ms=60_000)

    assert ["journal is closed" in message for message in logged] == [True]
    assert watcher.timer.isActive()
    # It still watches, from the start of the output.
    failures = []
    watcher.failed.connect(failures.append)
    provider.add(_event(1, "exit", "code=3", returncode=3))
    watcher.poll()
    assert len(failures) == 1
