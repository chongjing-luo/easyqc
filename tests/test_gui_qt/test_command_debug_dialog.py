"""Command-group debug window: entries, expanded command, run, apply."""

from __future__ import annotations

import sys
import time
from types import SimpleNamespace

import pandas as pd
import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QSettings, Qt
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox, QVBoxLayout, QWidget

from core.code_executor import CodeExecutor, CodeExecutorError
from core.command_output import CommandOutputBatch, CommandOutputStatus
from core.configuration_service import ConfigurationService
from core.project_service import ProjectService
from core.qc_workflow_service import QcWorkflowService, render_viewer_commands
from core.table_service import TableService
from gui_qt import project_config_workspace as workspace_module
from gui_qt.command_debug_dialog import (
    ALL_GROUPS,
    MAX_LISTED_ENTRIES,
    CommandDebugSource,
    DraftRunner,
    QtCommandDebugDialog,
    SessionRunner,
    SharedRunner,
    _WrappingFrame,
)
from gui_qt.i18n import LanguageController
from gui_qt.module_command_editor import ModuleCommandGroupsEditor
from gui_qt.project_config_workspace import QtProjectConfigWorkspace
from gui_qt.theme import apply_easyqc_theme
from models.qcmodule import CommandGroup, QCModule
from models.table_view_state import (
    FilterCondition,
    FilterExpression,
    FilterGroup,
    filter_expression_to_json_object,
)

# Captured before the autouse ``viewer_launches`` fixture replaces it.
REAL_START_COMMANDS = CodeExecutor.start_commands


@pytest.fixture(autouse=True)
def _close_debug_windows():
    """Debug windows delete themselves on close, so qtbot cannot own them."""

    yield
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, QtCommandDebugDialog) and shiboken6.isValid(widget):
            widget.discard()

SUBJECTS = pd.DataFrame(
    {
        "easyqcid": ["SUB0001_01", "SUB0002_01", "SUB0003_01"],
        "path": ["/data/a b/T1.nii.gz", "/data/b/T1.nii.gz", ""],
        "site": ["A", "B", "A"],
    }
)


def choose_mode(dialog, mode: str) -> None:
    """Choose how the shown group runs, as with the drop-down."""

    index = dialog.mode_combo.findData(mode)
    assert index >= 0 and dialog.mode_combo.isVisibleTo(dialog)
    dialog.mode_combo.setCurrentIndex(index)


def _language(tmp_path, language="zh_CN") -> LanguageController:
    apply_easyqc_theme(QApplication.instance())
    return LanguageController(
        settings=QSettings(str(tmp_path / "language.ini"), QSettings.IniFormat),
        language=language,
    )


def _dialog(qtbot, tmp_path, *, code='viewer "{path}" --site {site}', interper="direct",
            source="default", language="zh_CN", executor_factory=CodeExecutor):
    if source == "default":
        source = CommandDebugSource(
            subjects=SUBJECTS,
            constants={"viewer_dir": "/opt"},
            module_identities=("SUB0002_01", "SUB0003_01"),
            module_name="T1",
            module_label="T1 structural",
        )
    dialog = QtCommandDebugDialog(
        _language(tmp_path, language),
        groups=[(1, code, interper)],
        source=source,
        runner=DraftRunner(executor_factory),
    )
    return dialog


def _entries(dialog) -> list[str]:
    return [dialog.entry_list.item(row).text() for row in range(dialog.entry_list.count())]


def test_entries_come_from_the_module_list_or_the_master_list(qtbot, tmp_path):
    dialog = _dialog(qtbot, tmp_path)
    assert dialog.source_combo.currentText() == "本模块质控名单（2 条）"
    assert _entries(dialog) == ["SUB0002_01", "SUB0003_01"]
    assert dialog.current_entry_id() == "SUB0002_01"

    dialog.source_combo.setCurrentIndex(0)
    assert dialog.source_combo.currentText() == "质控总名单（3 条）"
    assert _entries(dialog) == ["SUB0001_01", "SUB0002_01", "SUB0003_01"]
    # The selected entry stays selected when it is in the other list too.
    assert dialog.current_entry_id() == "SUB0002_01"

    dialog.search_edit.setText("a b")
    assert _entries(dialog) == ["SUB0001_01"]
    assert dialog.match_label.text() == "共 1 条"
    dialog.search_edit.setText("nothing-like-this")
    assert dialog.entry_stack.currentWidget() is dialog.no_entry_label
    assert dialog.no_entry_label.text() == "没有匹配的条目"


def test_module_list_is_disabled_with_its_reason(qtbot, tmp_path):
    source = CommandDebugSource(
        subjects=SUBJECTS,
        module_identities=None,
        module_list_reason="本模块没有设质控名单筛选，质控名单就是总名单",
    )
    dialog = _dialog(qtbot, tmp_path, source=source)
    item = dialog.source_combo.model().item(1)
    assert not item.isEnabled()
    assert dialog.source_combo.currentIndex() == 0
    assert dialog.source_combo.itemText(1) == "本模块质控名单（无）"
    assert dialog.source_combo.itemData(1, Qt.ItemDataRole.ToolTipRole) == source.module_list_reason


def test_long_lists_are_capped_until_searched(qtbot, tmp_path):
    many = pd.DataFrame({"easyqcid": [f"SUB{i:05d}" for i in range(MAX_LISTED_ENTRIES + 20)]})
    dialog = _dialog(qtbot, tmp_path, source=CommandDebugSource(subjects=many))
    assert dialog.entry_list.count() == MAX_LISTED_ENTRIES
    assert dialog.match_label.text() == (
        f"显示前 {MAX_LISTED_ENTRIES} 条，共 {MAX_LISTED_ENTRIES + 20} 条；输入搜索可缩小范围"
    )
    # An entry beyond the first ones is found by searching for it.
    assert dialog.select_entry(f"SUB{MAX_LISTED_ENTRIES + 5:05d}") is True
    assert _entries(dialog) == [f"SUB{MAX_LISTED_ENTRIES + 5:05d}"]


def test_expanded_command_is_what_qc_would_run(qtbot, tmp_path):
    dialog = _dialog(qtbot, tmp_path)
    dialog.source_combo.setCurrentIndex(0)
    dialog.select_entry("SUB0001_01")
    module = QCModule(
        name="T1", label="T1",
        commands={"1": CommandGroup("1", 'viewer "{path}" --site {site}', "direct")},
    )
    expected = render_viewer_commands(
        module, SUBJECTS.iloc[0].to_dict(), {"viewer_dir": "/opt"}, code_executor=CodeExecutor()
    )
    assert dialog._rendered[1].commands == expected.commands
    text = dialog.result_edit.toPlainText()
    assert 'viewer "/data/a b/T1.nii.gz" --site A' in text
    assert "    [1] /data/a b/T1.nii.gz" in text
    assert dialog.status_label.text() == "可以运行：展开为 1 条命令"
    assert dialog.run_button.isEnabled()
    # Used variables are listed first, in bold; constants are listed too.
    names = [dialog.variables_table.item(row, 0).text() for row in range(dialog.variables_table.rowCount())]
    assert set(names[:2]) == {"path", "site"} and "viewer_dir" in names
    assert dialog.variables_table.item(0, 0).font().bold()


def test_shell_mode_notes_and_errors(qtbot, tmp_path):
    dialog = _dialog(
        qtbot, tmp_path,
        code='TMP="{path}.scene"; viewer "$TMP" {unknown_name}',
        interper="shell",
    )
    text = dialog.result_edit.toPlainText()
    assert dialog.language.tr("debug.result.shell_note") in text
    # A name the script assigns itself is not reported; a real unknown one is.
    assert "变量 unknown_name 既不是名单列也不是常量" in text
    assert "变量 TMP" not in text
    assert dialog.status_label.text() == "可以运行，有 1 条提示，见下方"

    # A used column that is empty for this entry stops the run, as in QC.
    dialog.select_entry("SUB0003_01")
    assert dialog.status_label.text().startswith("无法运行：这一条的列 path 为空")
    assert not dialog.run_button.isEnabled()

    # Direct execution with an unclosed quote cannot be split.
    dialog.select_entry("SUB0002_01")
    dialog.code_edit.setPlainText('viewer "{path}')
    choose_mode(dialog, "direct")
    dialog.refresh_result()
    assert dialog.status_label.text().startswith("无法运行：无法拆分参数：")
    assert not dialog.run_button.isEnabled()


def test_template_without_project_checks_the_command_only(qtbot, tmp_path):
    dialog = _dialog(qtbot, tmp_path, source=None, code="viewer {image} | report")
    assert not dialog.source_combo.isEnabled()
    assert dialog.entry_stack.currentWidget() is dialog.no_entry_label
    assert dialog.status_label.text() == "模板没有条目可代入：下面只检查命令本身，不能运行"
    text = dialog.result_edit.toPlainText()
    assert "命令用到的变量：image" in text
    assert "直接执行不支持 Shell 分隔符" in text
    assert not dialog.run_button.isEnabled()


def test_run_starts_the_expanded_commands_for_the_entry(qtbot, tmp_path, viewer_launches):
    dialog = _dialog(qtbot, tmp_path, code="MULTICMD\nviewer {path};|echo {site}", interper="shell")
    dialog.run()
    assert viewer_launches == [
        ({0: "viewer /data/b/T1.nii.gz", 1: "echo B"}, True),
    ]
    assert dialog.result_tabs.currentWidget() is dialog.output_stack
    assert dialog.status_label.text() == "已对 SUB0002_01 启动 2 条命令，输出见「运行输出」"


@pytest.mark.skipif(sys.platform == "win32", reason="uses a POSIX echo")
def test_real_run_shows_output_and_window_close_stops_programs(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(CodeExecutor, "start_commands", REAL_START_COMMANDS)
    executors = []

    def factory():
        executor = CodeExecutor()
        executors.append(executor)
        return executor

    dialog = _dialog(qtbot, tmp_path, code="echo hello {easyqcid}", executor_factory=factory)
    dialog.show()
    assert dialog.output_panel is None  # nothing is logged before the first run
    assert dialog.runner.executor is None
    dialog.run()
    qtbot.waitUntil(
        lambda: "hello SUB0002_01" in dialog.output_panel.output_edit.toPlainText(),
        timeout=5000,
    )
    dialog.code_edit.setPlainText("sleep 30")
    dialog.refresh_result()
    dialog.run()
    assert executors[0].running_commands()
    qtbot.waitUntil(dialog.stop_button.isEnabled, timeout=2000)
    dialog.discard()
    assert executors[0]._closed
    assert executors[0].current_processes == []


class _ExecutorThatCannotClose:
    """An executor whose ``close()`` raises, as ``CodeExecutor.close()`` does
    for a viewer process it could not stop."""

    def __init__(self, error: Exception | None) -> None:
        self.error = error

    def close(self) -> None:
        if self.error is not None:
            raise self.error


def test_window_closes_and_logs_the_viewers_its_executor_could_not_stop(
    qtbot, tmp_path, monkeypatch
):
    """Closing goes on; what was left running is written to the error log."""
    logged = []
    monkeypatch.setattr(
        "gui_qt.command_debug_dialog.log_error",
        lambda message, *_args, **_kwargs: logged.append(message),
    )
    error = CodeExecutorError(
        "viewer process cleanup is incomplete for PID(s): [4242]"
    )
    dialog = _dialog(
        qtbot, tmp_path, executor_factory=lambda: _ExecutorThatCannotClose(error)
    )
    dialog.runner.provider(create=True)
    dialog.show()
    assert dialog.isVisible()

    dialog.discard()

    assert not dialog.isVisible()
    assert len(logged) == 1
    assert "PID(s): [4242]" in logged[0]


def test_an_unexpected_error_closing_the_executor_is_not_swallowed(
    qtbot, tmp_path
):
    executor = _ExecutorThatCannotClose(RuntimeError("close broke"))
    dialog = _dialog(qtbot, tmp_path, executor_factory=lambda: executor)
    dialog.runner.provider(create=True)
    try:
        with pytest.raises(RuntimeError, match="close broke"):
            dialog.discard()
    finally:
        # The window is still open: let the close in teardown succeed.
        executor.error = None


class _TimedExecutor(CodeExecutor):
    """A real executor that notes the wall time of each ``start_commands``."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.start_ms: list[float] = []

    def start_commands(self, *args, **kwargs):
        began = time.monotonic()
        try:
            return super().start_commands(*args, **kwargs)
        finally:
            self.start_ms.append((time.monotonic() - began) * 1000)


def _failing_viewer_command(tmp_path, message: str = "debug-broke") -> str:
    """A direct-mode command that exits with an error right after starting.

    The viewer prints ``message`` (one word: direct mode splits on spaces)
    to stderr and exits with code 5.
    """

    script = tmp_path / "failing_viewer.py"
    script.write_text("import sys\nprint(sys.argv[1], file=sys.stderr)\nsys.exit(5)\n")
    return f'"{sys.executable}" "{script}" {message}'


def _real_debug_window(qtbot, tmp_path, kind, code):
    """A debug window on a real executor, opened the way ``kind`` opens it.

    ``window.executors[0]`` is the executor that ran the command once ``run``
    was called; ``window.teardown()`` closes everything the test started. The
    QC window (``window.controller``) is kept here: qtbot holds it weakly and
    the session's debug window dies with it.
    """

    if kind == "session":
        from gui_qt.qc_workspace import QtQcControllerWindow
        from tests.test_gui_qt.test_qt_qc_workspace import _module, _rating_dir

        module = _module()
        module["code"] = code
        module["interper"] = "direct"
        executors = [_TimedExecutor()]
        workflow = QcWorkflowService(
            module,
            pd.DataFrame(
                {"easyqcid": ["SUB001", "SUB002", "SUB003"], "image": ["1.nii", "2.nii", "3.nii"]}
            ),
            rating_dir=_rating_dir(tmp_path),
            code_executor=executors[0],
        )
        controller = QtQcControllerWindow(workflow, language=_language(tmp_path))
        qtbot.addWidget(controller)
        controller.show()
        dialog = controller.open_command_debug()

        def teardown():
            dialog.discard()
            workflow.close()

        return SimpleNamespace(
            dialog=dialog, executors=executors, teardown=teardown, controller=controller
        )

    controller = None
    if kind == "shared":
        executors = [_TimedExecutor()]
        runner = SharedRunner(executors[0], control=False)
    else:
        executors = []

        def factory():
            executors.append(_TimedExecutor())
            return executors[-1]

        runner = DraftRunner(factory)

    dialog = QtCommandDebugDialog(
        _language(tmp_path),
        groups=[(1, code, "direct")],
        source=CommandDebugSource(
            subjects=SUBJECTS,
            constants={},
            module_identities=("SUB0002_01", "SUB0003_01"),
            module_name="T1",
            module_label="T1",
        ),
        runner=runner,
    )

    def teardown():
        dialog.discard()
        # The draft executor is closed by the window; a shared executor's
        # programs would stay open, so the test closes it.
        for executor in executors:
            executor.close()

    return SimpleNamespace(
        dialog=dialog, executors=executors, teardown=teardown, controller=controller
    )


@pytest.mark.skipif(sys.platform == "win32", reason="uses a POSIX sleep")
@pytest.mark.parametrize("kind", ["draft", "shared", "session"])
def test_run_does_not_wait_for_the_viewer_startup_window(
    qtbot, tmp_path, monkeypatch, kind
):
    """Run does not hold the GUI thread for the startup window, however the
    window was opened: the viewers start with the check deferred, as in the
    QC main flow (audit M-1 measured about 0.35 s per run)."""

    monkeypatch.setattr(CodeExecutor, "start_commands", REAL_START_COMMANDS)
    window = _real_debug_window(qtbot, tmp_path, kind, "sleep 30")
    dialog = window.dialog
    try:
        dialog.show()
        began = time.monotonic()
        dialog.run()
        handler_ms = (time.monotonic() - began) * 1000
        executor = window.executors[0]
        # The start itself, and the whole click handler, return well inside
        # the 0.35 s window the synchronous check waits out.
        assert executor.start_ms[0] < 100, (kind, executor.start_ms)
        assert handler_ms < 300, (kind, handler_ms)
        assert len(executor.running_commands()) == 1
        # The check after the window finds a viewer that is running: no error.
        qtbot.wait(600)
        assert not executor.startup_check_pending
        assert dialog.status_label.text().startswith("已对")
        assert len(executor.running_commands()) == 1
    finally:
        window.teardown()
    assert executor.current_processes == []


@pytest.mark.skipif(sys.platform == "win32", reason="uses a POSIX sleep")
def test_the_default_start_waits_out_the_startup_window(monkeypatch):
    """Contrast to the test above: the same start with the default
    (synchronous) check waits out the shared startup window (0.35 s)."""

    monkeypatch.setattr(CodeExecutor, "start_commands", REAL_START_COMMANDS)
    executor = _TimedExecutor()
    try:
        executor.start_commands({0: "sleep 30"}, defer_startup_check=False)
        assert executor.start_ms[0] >= 300
    finally:
        executor.close()


@pytest.mark.parametrize("kind", ["draft", "shared", "session"])
def test_a_viewer_that_fails_at_start_is_reported_in_the_debug_window(
    qtbot, tmp_path, monkeypatch, kind
):
    """Deferring the check does not drop it: a viewer that exits with an
    error right after starting is reported in the debug window's status line,
    with the viewer's own error text, shortly after the startup window."""

    monkeypatch.setattr(CodeExecutor, "start_commands", REAL_START_COMMANDS)
    window = _real_debug_window(qtbot, tmp_path, kind, _failing_viewer_command(tmp_path))
    dialog = window.dialog
    try:
        dialog.show()
        began = time.monotonic()
        dialog.run()
        executor = window.executors[0]
        qtbot.waitUntil(
            lambda: dialog.status_label.text().startswith("运行失败")
            and "debug-broke" in dialog.status_label.text(),
            timeout=3000,
        )
        reported_ms = (time.monotonic() - began) * 1000
        # The startup window and the check timer; well before the 2.35 s
        # after which the plain output poll would finalize the command.
        assert reported_ms < 1500, (kind, reported_ms)
        assert "debug-broke" in dialog.output_panel.output_edit.toPlainText()
        assert "EXIT  code=5" in dialog.output_panel.output_edit.toPlainText()
        assert executor.running_commands() == ()
        if kind == "session":
            # Reported by the debug window, not on the QC window's error line.
            assert window.controller.workspace.error_label.isHidden()
    finally:
        window.teardown()


def test_startup_check_waits_while_output_is_paused(qtbot, tmp_path, monkeypatch):
    """While the owner starts commands in another thread the window must not
    touch the executor: the check waits for the resume and then reports."""

    monkeypatch.setattr(CodeExecutor, "start_commands", REAL_START_COMMANDS)
    window = _real_debug_window(qtbot, tmp_path, "draft", _failing_viewer_command(tmp_path))
    dialog = window.dialog
    try:
        dialog.show()
        dialog.run()
        executor = window.executors[0]
        dialog.pause_output(True)
        # Past the startup window and the check timer: still unchecked.
        qtbot.wait(600)
        assert executor.startup_check_pending
        assert dialog.status_label.text().startswith("已对")
        dialog.pause_output(False)
        qtbot.waitUntil(
            lambda: "debug-broke" in dialog.status_label.text(), timeout=3000
        )
        assert dialog.status_label.text().startswith("运行失败")
    finally:
        window.teardown()


def test_qc_window_and_debug_window_each_report_their_own_failed_start(
    qtbot, tmp_path, monkeypatch
):
    """Both windows share the session's executor and check it on their own
    timer: a viewer QC started when moving to an entry and one started from
    the debug window are each reported where they were started."""

    from gui_qt.qc_workspace import QtQcControllerWindow
    from tests.test_gui_qt.test_qt_qc_workspace import _module, _rating_dir

    monkeypatch.setattr(CodeExecutor, "start_commands", REAL_START_COMMANDS)
    module = _module()
    module["code"] = _failing_viewer_command(tmp_path, "navigation-broke")
    module["interper"] = "direct"
    module["control"] = False
    workflow = QcWorkflowService(
        module,
        pd.DataFrame({"easyqcid": ["SUB001", "SUB002"], "image": ["1.nii", "2.nii"]}),
        rating_dir=_rating_dir(tmp_path),
        code_executor=CodeExecutor(),
    )
    controller = QtQcControllerWindow(workflow, language=_language(tmp_path))
    qtbot.addWidget(controller)
    controller.show()
    workspace = controller.workspace
    dialog = controller.open_command_debug()
    try:
        # The debug window will run another command; it is typed before QC
        # moves on, so that the run below is not delayed by the editing.
        dialog.focus_group(1)
        dialog.code_edit.setPlainText(_failing_viewer_command(tmp_path, "debug-broke"))
        # Moving to the next entry starts its viewer without waiting (the QC
        # window checks it 0.38 s later); the debug window follows the entry.
        workspace.next_button.click()
        # A quarter of the startup window later, well after the move and
        # well before QC's check: the debug window starts its own viewer.
        qtbot.wait(250)
        began = time.monotonic()
        dialog.run()
        qtbot.waitUntil(
            lambda: "navigation-broke" in workspace.error_label.text(), timeout=3000
        )
        qtbot.waitUntil(
            lambda: "debug-broke" in dialog.status_label.text(), timeout=3000
        )
        assert time.monotonic() - began < 2.5
        # Each failure is shown by the window that started it, not the other.
        assert "debug-broke" not in workspace.error_label.text()
        assert "navigation-broke" not in dialog.status_label.text()
    finally:
        dialog.discard()
        workflow.close()


class _SharedExecutorStub:
    """The shared executor, with its deferred starts under the test's control.

    ``start_commands`` starts nothing: it files one batch per call with the
    owner it was started for and the message its check reports once the test
    marks the batch due. As in ``CodeExecutor``, a check without an owner
    takes every due batch; a check with one takes only that owner's.
    """

    def __init__(self) -> None:
        self.batches: list[dict] = []
        self.checks: list[object | None] = []

    def start_commands(
        self,
        commands,
        *,
        control=False,
        output_contexts=None,
        shell=None,
        shells=None,
        defer_startup_check=False,
        startup_owner=None,
    ):
        assert defer_startup_check
        self.batches.append(
            {
                "owner": startup_owner,
                "due": False,
                "message": f"viewer failed for entry {output_contexts[0].easyqcid}",
            }
        )
        return []

    def make_due(self, start: int | None = None) -> None:
        """End the startup window of batch ``start`` (of every batch without
        it): its check reports it from now on."""

        for index, batch in enumerate(self.batches):
            if start is None or index == start:
                batch["due"] = True

    @property
    def startup_check_pending(self) -> bool:
        return bool(self.batches)

    def startup_check_pending_for(self, startup_owner=None) -> bool:
        return any(
            startup_owner is None or batch["owner"] == startup_owner
            for batch in self.batches
        )

    def confirm_pending_startup(self, startup_owner=None) -> list[str]:
        self.checks.append(startup_owner)

        def taken(batch) -> bool:
            return batch["due"] and (
                startup_owner is None or batch["owner"] == startup_owner
            )

        messages = [batch["message"] for batch in self.batches if taken(batch)]
        self.batches = [batch for batch in self.batches if not taken(batch)]
        return messages

    def running_commands(self) -> tuple:
        return ()

    def close_current_processes(self) -> None:
        """Nothing runs: the stub starts no process."""

    def command_output_since(self, after_sequence):
        return CommandOutputBatch(
            events=(),
            next_sequence=after_sequence,
            truncated=False,
            status=CommandOutputStatus(
                session_id="test-session",
                file_logging_enabled=False,
                session_log_path=None,
                warning_message=None,
            ),
        )


def _shared_debug_window(tmp_path, executor) -> QtCommandDebugDialog:
    """A window opened from the list's context menu on ``executor``."""

    return QtCommandDebugDialog(
        _language(tmp_path),
        groups=[(1, 'viewer "{path}" --site {site}', "direct")],
        source=CommandDebugSource(
            subjects=SUBJECTS,
            constants={},
            module_identities=None,
            module_name="T1",
            module_label="T1",
        ),
        runner=SharedRunner(executor, control=False),
    )


def test_two_shared_debug_windows_each_report_only_their_own_failed_start(
    qtbot, tmp_path
):
    """Two debug windows opened from the list's context menu share the
    executor of "Run command only". Both run inside the startup window, so
    the check that comes due first finds two failed starts: each is reported
    by the window that ran it, not by whichever window checked first."""

    executor = _SharedExecutorStub()
    first = _shared_debug_window(tmp_path, executor)
    second = _shared_debug_window(tmp_path, executor)
    try:
        first.select_entry("SUB0001_01")
        first.run()
        second.select_entry("SUB0002_01")
        second.run()
        assert len(executor.batches) == 2
        # Both startup windows end; the window that ran first checks first.
        executor.make_due()
        first._check_viewer_startup()
        assert first.status_label.text().startswith("运行失败")
        assert "viewer failed for entry SUB0001_01" in first.status_label.text()
        assert "viewer failed for entry SUB0002_01" not in first.status_label.text()
        # The other window's start is still waiting for its own check.
        assert second.status_label.text().startswith("已对")
        second._check_viewer_startup()
        assert second.status_label.text().startswith("运行失败")
        assert "viewer failed for entry SUB0002_01" in second.status_label.text()
        assert "viewer failed for entry SUB0001_01" not in second.status_label.text()
        assert executor.batches == []
    finally:
        first.discard()
        second.discard()


def test_a_shared_debug_window_checks_only_while_its_own_start_is_pending(
    qtbot, tmp_path
):
    """A window goes on checking only while one of its own starts is pending:
    another window's start on the same executor, still inside its startup
    window, does not keep this window's check timer running."""

    executor = _SharedExecutorStub()
    theirs = _shared_debug_window(tmp_path, executor)
    mine = _shared_debug_window(tmp_path, executor)
    try:
        theirs.run()
        mine.run()
        # Mine fails at once; theirs is still inside its startup window.
        executor.make_due(1)
        qtbot.waitUntil(
            lambda: mine.status_label.text().startswith("运行失败"), timeout=3000
        )
        # Mine is checked; theirs is not, and is not mine: my timer is not
        # started again, theirs still waits for its own check.
        assert len(executor.batches) == 1
        assert not mine._startup_check_timer.isActive()
        assert theirs._startup_check_timer.isActive()
    finally:
        mine.discard()
        theirs.discard()


def test_apply_returns_values_and_cancel_asks_before_dropping_edits(qtbot, tmp_path, monkeypatch):
    dialog = _dialog(qtbot, tmp_path, code="viewer {path}")
    applied = []
    dialog.applied.connect(applied.append)
    dialog.code_edit.setPlainText("  viewer2 {path}\n")
    choose_mode(dialog, "shell")
    answers = []
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: answers.append(args) or QMessageBox.No),
    )
    dialog.show()
    dialog.reject()
    assert len(answers) == 1 and dialog.isVisible()
    dialog.apply()
    assert applied == [((1, "viewer2 {path}", "shell"),)]
    assert len(answers) == 1


def test_english_dialog_shows_no_chinese_interface_text(qtbot, tmp_path):
    dialog = _dialog(qtbot, tmp_path, language="en", code="viewer {path} {nope}")
    dialog.show()
    texts = [dialog.windowTitle(), dialog.result_edit.toPlainText(), dialog.match_label.text()]
    texts += [label.text() for label in dialog.findChildren(QLabel) if label is not dialog.module_label]
    texts += [dialog.source_combo.itemText(index) for index in range(dialog.source_combo.count())]
    texts += [dialog.result_tabs.tabText(index) for index in range(dialog.result_tabs.count())]
    texts += [
        dialog.variables_table.horizontalHeaderItem(column).text() for column in range(3)
    ] + [dialog.variables_table.item(row, 2).text() for row in range(dialog.variables_table.rowCount())]
    texts += [button.text() for button in (dialog.run_button, dialog.stop_button, dialog.apply_button, dialog.cancel_button)]
    assert not [text for text in texts if any("一" <= char <= "鿿" for char in text)]
    dialog.select_entry("SUB0003_01")
    assert dialog.status_label.text().startswith("Cannot run: Column path is empty")


def _workspace(qtbot, tmp_path):
    config = ConfigurationService(ProjectService(tmp_path / "projects.json"), TableService())
    config.create_project("SAMPLE", tmp_path)
    config.replace_subjects(SUBJECTS)
    config.add_constant("viewer_dir", "/opt")
    site_a = FilterExpression(
        group_join="all",
        groups=(FilterGroup("g1", "all", (FilterCondition("site", "==", "A", "c1"),)),),
    )
    config.create_module(QCModule(
        name="Filtered", label="Filtered", commands=None, code="viewer {path}",
        qc_filter=filter_expression_to_json_object(site_a),
    ))
    config.create_module(QCModule(name="Whole", label="Whole", code="viewer {path}"))
    workspace = QtProjectConfigWorkspace(config, language=_language(tmp_path))
    qtbot.addWidget(workspace)
    qtbot.waitUntil(lambda: not workspace.io_task_controller.busy, timeout=2000)
    qtbot.waitUntil(lambda: not workspace.module_filter_task_controller.busy, timeout=2000)
    workspace.tabs.setCurrentWidget(workspace.modules_tab)
    return workspace, config


def test_module_page_offers_the_module_list_and_constants(qtbot, tmp_path):
    workspace, _config = _workspace(qtbot, tmp_path)
    workspace._refresh_modules("Filtered")
    source = workspace._command_debug_source()
    assert source.module_identities == ("SUB0001_01", "SUB0003_01")
    # What commands get: the values, and the folder of the project.
    assert source.constants == {
        "viewer_dir": "/opt",
        "project_dir": str(tmp_path / "easyqc_SAMPLE"),
    }
    assert (source.module_name, source.module_label) == ("Filtered", "Filtered")

    dialog = workspace.command_editor.open_debug(workspace.command_editor.cards[0])
    assert dialog.source_combo.currentText() == "本模块质控名单（2 条）"
    assert dialog.windowTitle() == "调试命令 · Filtered"
    assert dialog.module_label.text().startswith("模块：Filtered · 「应用并保存模块」")
    assert "viewer /data/a b/T1.nii.gz" in dialog.result_edit.toPlainText().replace('"', "")

    # Reloading the same module (after saving) keeps the window; another closes it.
    workspace._refresh_modules("Filtered")
    assert workspace.command_editor.debug_window(workspace.command_editor.cards[0]) is dialog
    workspace._refresh_modules("Whole")
    assert not dialog.isVisible()

    source = workspace._command_debug_source()
    assert source.module_identities is None
    assert source.module_list_reason == "本模块没有设质控名单筛选，质控名单就是总名单"
    workspace._prepare_new_module()
    assert workspace._command_debug_source().module_list_reason == "模块还没有保存，没有质控名单筛选"


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        (
            "zh_CN",
            "保存失败：项目设置在这次保存开始之后被另一个操作改过，这次没有保存。请再保存一次。",
        ),
        (
            "en",
            "Could not save: The project settings were changed by another operation after "
            "this save began, so it was not saved. Save again.",
        ),
    ],
)
def test_conflicting_save_keeps_the_window_and_the_edit_and_says_why(
    qtbot, tmp_path, monkeypatch, language, expected
):
    """保存撞上并发写入：窗口不关、输入还在，状态栏说明原因（英文界面显示译文）。"""
    workspace, config = _workspace(qtbot, tmp_path)
    site_b = FilterExpression(
        group_join="all",
        groups=(FilterGroup("g1", "all", (FilterCondition("site", "==", "B", "c1"),)),),
    )

    def save_filter_while_confirming(*_args, **_kwargs):
        config.save_module_filter("Filtered", site_b, notify=False)
        return False

    monkeypatch.setattr(
        workspace_module, "confirm_command_group_syntax", save_filter_while_confirming
    )
    dialog = QtCommandDebugDialog(
        _language(tmp_path, language),
        groups=[(1, "viewer {path}", "direct")],
        source=None,
        save=lambda groups, software: workspace.save_module_commands("Filtered", groups, software=software),
    )
    dialog.show()
    dialog.code_edit.setPlainText("viewer --debug {path}")

    assert dialog.save_to_module() is False

    assert dialog.isVisible()
    assert dialog.is_dirty()
    assert dialog.code_edit.toPlainText() == "viewer --debug {path}"
    assert dialog.status_label.text() == expected


def test_cross_project_template_editor_has_no_entries(qtbot, tmp_path):
    from gui_qt.module_template_editor import QtModuleTemplateEditor

    form = QtModuleTemplateEditor(_language(tmp_path))
    qtbot.addWidget(form)
    form.command_editor.set_groups([("viewer {image}", "direct")])
    dialog = form.command_editor.open_debug(form.command_editor.cards[0])
    assert dialog.source is None
    assert not dialog.run_button.isEnabled()
    dialog.discard()


def test_editor_signals_changes_for_the_unsaved_form(qtbot, tmp_path):
    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.set_groups([("a", "direct"), ("b", "shell")])
    with qtbot.waitSignal(editor.groupsChanged):
        dialog = editor.open_debug(editor.cards[1])
        assert dialog.current_key() == id(editor.cards[1])
        dialog.code_edit.setPlainText("c")
        dialog.apply()
    assert editor.groups() == (("a", "direct"), ("c", "shell"))
    with qtbot.waitSignal(editor.groupsChanged):
        editor._move_card(editor.cards[1], -1)
    with qtbot.waitSignal(editor.groupsChanged):
        editor._confirm_remove = lambda _card, _number: True  # answered: remove
        editor._remove_card(editor.cards[0])
    assert editor.groups() == (("a", "direct"),)


def test_all_tab_expands_and_runs_every_group_one_tab_only_its_own(
    qtbot, tmp_path, viewer_launches
):
    dialog = QtCommandDebugDialog(
        _language(tmp_path),
        groups=[("a", "viewer {path}", "direct"), ("b", "echo {site}", "shell")],
        source=CommandDebugSource(subjects=SUBJECTS, module_identities=None),
        runner=DraftRunner(),
        focus=ALL_GROUPS,
    )
    assert [dialog.group_tabs.tabText(i) for i in range(dialog.group_tabs.count())] == [
        "命令组 1", "命令组 2", "全部"
    ]
    assert dialog.code_edit is dialog.all_view and dialog.all_view.isReadOnly()
    shell = dialog.language.tr("debug.result.mode.shell")
    assert f"# 命令组 2（{shell}）" in dialog.all_view.toPlainText()
    assert not dialog.mode_combo.isVisible()
    text = dialog.result_edit.toPlainText()
    assert "## 命令组 1" in text and "## 命令组 2" in text
    dialog.run()
    assert viewer_launches[-1] == ({0: "viewer /data/a b/T1.nii.gz", 1: "echo A"}, True)

    dialog.focus_group("b")
    dialog.run()
    assert viewer_launches[-1] == ({0: "echo A"}, True)
    # An edit marks its tab until applied.
    dialog.code_edit.setPlainText("echo {easyqcid}")
    assert dialog.group_tabs.tabText(1) == "命令组 2 *"
    assert dialog.is_dirty()


def _session(tmp_path):
    from tests.test_gui_qt.test_qt_qc_workspace import _FakeExecutor, _workflow

    executor = _FakeExecutor()
    workflow = _workflow(
        tmp_path,
        executor=executor,
        subjects=pd.DataFrame(
            {"easyqcid": ["SUB001", "SUB002", "SUB003"], "image": ["1.nii", "2.nii", "3.nii"]}
        ),
    )
    return workflow, executor


def test_session_debugger_follows_the_qc_entry_runs_through_the_session_and_saves(
    qtbot, tmp_path
):
    from gui_qt.qc_workspace import QtQcControllerWindow

    workflow, executor = _session(tmp_path)
    controller = QtQcControllerWindow(workflow, language=_language(tmp_path))
    qtbot.addWidget(controller)
    saved = []
    controller.command_debug_save = lambda module, groups, dialog, _software: saved.append((module, groups))
    controller.show()
    dialog = controller.open_command_debug()
    assert dialog.current_key() == ALL_GROUPS
    assert dialog.follow_check.isVisible() and dialog.follow_check.isChecked()
    assert dialog.apply_button.text() == "保存到模块"
    assert _entries(dialog) == ["SUB001", "SUB002", "SUB003"]

    # The QC window moves: the debugger follows.
    controller.workspace.next_button.click()
    assert dialog.current_entry_id() == "SUB002"
    # Picking another entry by hand stops following.
    dialog.entry_list.setCurrentRow(2)
    assert not dialog.follow_check.isChecked()
    controller.workspace.previous_button.click()
    assert dialog.current_entry_id() == "SUB003"

    # Run: the session's executor, the edited command, the session stays put.
    dialog.focus_group(1)
    dialog.code_edit.setPlainText("viewer --debug {image}")
    dialog.run()
    commands, control, contexts, _shell = executor.started[-1]
    assert commands == {0: "viewer --debug 3.nii"}
    assert contexts[0].easyqcid == "SUB003"
    assert workflow.current_easyqcid == "SUB001"
    dialog.stop()
    assert executor.close_calls >= 1

    # Save to module: the window stays open and the edit is no longer pending.
    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
    assert [(module, [code for code, _mode in groups]) for module, groups in saved] == [
        ("AnatQC", ["viewer --debug {image}"])
    ]
    assert dialog.isVisible() and not dialog.is_dirty()
    assert dialog.status_label.text().startswith("已保存到模块")

    # A queue right-click on another entry selects it in the same window.
    assert controller.open_command_debug("SUB002") is dialog
    assert dialog.current_entry_id() == "SUB002"


def test_session_debugger_without_save_callback_only_runs(qtbot, tmp_path):
    from gui_qt.qc_workspace import QtQcControllerWindow

    workflow, _executor = _session(tmp_path)
    controller = QtQcControllerWindow(workflow, language=_language(tmp_path))
    qtbot.addWidget(controller)
    dialog = controller.open_command_debug()
    assert isinstance(dialog.runner, SessionRunner)
    assert dialog.apply_button.text() == "应用"


# T67：调试窗口的「应用并保存模块」＝回填表单，再保存表单；保存成功才关窗。
def _apply_save_dialog(tmp_path, apply_save, *, language="zh_CN"):
    controller = _language(tmp_path, language)
    dialog = QtCommandDebugDialog(
        controller,
        groups=[("a", "viewer {path}", "direct")],
        source=None,
        runner=DraftRunner(),
        apply_save=apply_save,
    )
    return controller, dialog


def _record_how_the_window_ends(dialog) -> tuple[list, list]:
    """``finished`` 的结果与 ``runner.close`` 被调用的次数（结束一次只关一次）。"""

    results = []
    closes = []
    close_runner = dialog.runner.close
    dialog.runner.close = lambda: (closes.append("close"), close_runner())
    dialog.finished.connect(results.append)
    return results, closes


def test_apply_and_save_hands_the_edits_back_then_saves_and_ends_once(qtbot, tmp_path):
    calls = []
    _controller, dialog = _apply_save_dialog(
        tmp_path, lambda: calls.append("save") or True
    )
    dialog.show()
    dialog.applied.connect(lambda groups: calls.append(("applied", groups)))
    dialog.code_edit.setPlainText("viewer --edited {path}")
    results, closes = _record_how_the_window_ends(dialog)
    rejected = []
    dialog.rejected.connect(lambda: rejected.append(1))

    qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)

    assert calls == [
        ("applied", (("a", "viewer --edited {path}", "direct"),)),
        "save",
    ]
    assert results == [QDialog.DialogCode.Accepted]
    assert rejected == []
    assert closes == ["close"]


def test_apply_and_save_keeps_the_window_when_the_form_was_not_saved(
    qtbot, tmp_path, monkeypatch,
):
    _controller, dialog = _apply_save_dialog(tmp_path, lambda: False)
    dialog.show()
    dialog.code_edit.setPlainText("viewer --edited {path}")
    results, _closes = _record_how_the_window_ends(dialog)
    questions = []
    monkeypatch.setattr(
        QMessageBox, "question",
        staticmethod(lambda *args, **kwargs: questions.append(args) or QMessageBox.No),
    )

    dialog.apply()

    assert results == []
    assert dialog.isVisible()
    assert dialog.code_edit.toPlainText() == "viewer --edited {path}"
    # 修改已经交回表单：标签页不再带 *，关窗不再问“放弃未应用的修改”
    assert [
        dialog.group_tabs.tabText(index) for index in range(dialog.group_tabs.count())
    ] == ["命令组 1", "全部"]
    assert not dialog.is_dirty()
    dialog.reject()
    assert questions == []
    assert results == [QDialog.DialogCode.Rejected]


def test_apply_and_save_shows_an_error_that_escapes_the_form_and_stays_open(
    qtbot, tmp_path,
):
    def broken_save():
        raise OSError("disk full")

    _controller, dialog = _apply_save_dialog(tmp_path, broken_save)
    dialog.show()
    dialog.code_edit.setPlainText("viewer --edited {path}")
    results, _closes = _record_how_the_window_ends(dialog)

    dialog.apply()

    assert results == []
    assert dialog.isVisible()
    assert dialog.code_edit.toPlainText() == "viewer --edited {path}"
    assert dialog.status_label.text() == "保存失败：disk full"


def test_apply_and_save_button_names_the_save_in_both_languages(qtbot, tmp_path):
    controller, dialog = _apply_save_dialog(tmp_path, lambda: True)
    assert dialog.apply_button.text() == "应用并保存模块"
    assert dialog.apply_button.toolTip() == (
        "把命令和执行方式写回表单，并按表单当前的内容保存模块；"
        "表单有错时这次不保存，窗口留着，原因显示在表单里"
    )
    assert dialog.cancel_button.text() == "取消"

    controller.set_language("en")

    assert dialog.apply_button.text() == "Apply and save module"
    assert dialog.apply_button.toolTip() == (
        "Copy the command and execution mode back to the form and save the module "
        "as the form stands; if the form is invalid nothing is saved, this window "
        "stays and the form shows why"
    )
    assert dialog.cancel_button.text() == "Cancel"


def test_without_a_save_behind_it_the_button_stays_apply(qtbot, tmp_path):
    _controller, plain = _apply_save_dialog(tmp_path, None)
    assert plain.apply_button.text() == "应用"
    assert "仍需点「保存模块」" in plain.apply_button.toolTip()

    # 质控窗口的「保存到模块」是另一种模式，按钮文字不变
    saving = QtCommandDebugDialog(
        _language(tmp_path), groups=[("a", "viewer {path}", "direct")], source=None,
        save=lambda groups, software: None,
    )
    assert saving.apply_button.text() == "保存到模块"
    assert saving.apply_button.toolTip().startswith("把各命令组写进模块配置")


def test_apply_save_must_be_callable_and_cannot_join_save_to_module(tmp_path):
    with pytest.raises(TypeError):
        _apply_save_dialog(tmp_path, "nope")
    with pytest.raises(ValueError):
        QtCommandDebugDialog(
            _language(tmp_path), groups=[("a", "viewer {path}", "direct")], source=None,
            save=lambda groups, software: None, apply_save=lambda: True,
        )


def test_associated_column_is_listed_as_a_variable_and_stops_an_empty_entry(
    qtbot, tmp_path,
):
    scores = {"SUB0001_01": "Good", "SUB0002_01": "Fair", "SUB0003_01": None}
    linked = SUBJECTS.assign(
        restscore=SUBJECTS["easyqcid"].map(scores).astype("string")
    )
    code = 'viewer "{path}" --score {restscore}'
    source = CommandDebugSource(
        subjects=linked,
        module_identities=("SUB0002_01", "SUB0003_01"),
        module_name="T1",
        module_label="T1 structural",
    )
    dialog = _dialog(qtbot, tmp_path, code=code, source=source)
    module = QCModule(
        name="T1", label="T1",
        commands={"1": CommandGroup("1", code, "direct")},
    )
    rows = linked.set_index("easyqcid")

    # What QC runs for the entry: the associated value is a variable.
    assert dialog.current_entry_id() == "SUB0002_01"
    expected = render_viewer_commands(
        module, rows.loc["SUB0002_01"].to_dict(), {}, code_executor=CodeExecutor()
    )
    assert dialog._rendered[1].commands == expected.commands
    assert "--score Fair" in dialog.result_edit.toPlainText()
    names = [
        dialog.variables_table.item(row, 0).text()
        for row in range(dialog.variables_table.rowCount())
    ]
    assert "restscore" in names[:2]

    # An entry the column is empty on: the same error QC shows, nothing rendered.
    dialog.select_entry("SUB0003_01")
    assert dialog._rendered is None
    assert "restscore" in dialog.status_label.text()


SCRIPT_TEXT = 'SCRIPT "{viewer_dir}/gl" -s\nimport gl\ngl.loadimage("{path}")'


def test_a_script_shows_only_its_own_code(qtbot, tmp_path):
    dialog = _dialog(qtbot, tmp_path, code=SCRIPT_TEXT)
    dialog.show()
    assert dialog.mode() == "script"
    assert dialog.code_edit.toPlainText() == 'import gl\ngl.loadimage("{path}")'
    assert dialog.program_edit.text() == '"{viewer_dir}/gl" -s'
    assert dialog.language_combo.currentText() == "Python"
    assert dialog.script_row.isVisible()
    # Showing it changes nothing: it is stored as before.
    assert not dialog.is_dirty()
    assert dialog.values() == (SCRIPT_TEXT, "direct")

    result = dialog.result_edit.toPlainText()
    assert "/opt/gl -s <临时脚本文件>" in result
    assert 'gl.loadimage("/data/b/T1.nii.gz")' in result
    dialog.focus_group(ALL_GROUPS)
    assert not dialog.script_row.isVisible()
    overview = dialog.all_view.toPlainText()
    assert "Python 脚本，用 \"{viewer_dir}/gl\" -s 运行" in overview
    assert "SCRIPT" not in overview + result


def test_switching_how_a_group_runs_never_mixes_command_and_script(qtbot, tmp_path):
    dialog = _dialog(qtbot, tmp_path, code="viewer {path}")
    dialog.show()
    assert not dialog.script_row.isVisible()
    choose_mode(dialog, "script")
    # The command is not taken for a script ...
    assert dialog.code_edit.toPlainText() == ""
    assert dialog.values() == ("", "direct")
    dialog.language_combo.setCurrentIndex(dialog.language_combo.findData("r"))
    assert dialog.program_edit.text() == "Rscript"
    dialog.code_edit.setPlainText("plot(1:3)")
    assert dialog.values() == ("SCRIPT:r Rscript\nplot(1:3)", "direct")
    # ... and the script is not run by the Shell.
    choose_mode(dialog, "shell")
    assert dialog.values() == ("viewer {path}", "shell")
    assert not dialog.script_row.isVisible()
    choose_mode(dialog, "script")
    assert dialog.values() == ("SCRIPT:r Rscript\nplot(1:3)", "direct")

    # The usual program follows the language, one's own does not.
    dialog.language_combo.setCurrentIndex(dialog.language_combo.findData("matlab"))
    assert dialog.program_edit.text() == "matlab"
    dialog.program_edit.setText("/opt/matlab")
    dialog.language_combo.setCurrentIndex(dialog.language_combo.findData("python"))
    assert dialog.values() == ("SCRIPT /opt/matlab\nplot(1:3)", "direct")
    # Without a program it cannot run, and the window says so.
    dialog.program_edit.clear()
    dialog.refresh_result()
    assert "没有填写用来运行脚本的程序" in dialog.status_label.text()
    assert not dialog.run_button.isEnabled()


@pytest.mark.parametrize("start", ("direct", "script"))
def test_a_pasted_script_text_is_taken_apart(qtbot, tmp_path, start):
    """The form of older manuals and of module files."""

    dialog = _dialog(qtbot, tmp_path, code="" if start == "direct" else "SCRIPT old\nx")
    dialog.show()
    clipboard = QApplication.clipboard()
    clipboard.setText(SCRIPT_TEXT)
    dialog.code_edit.selectAll()
    dialog.code_edit.paste()
    assert dialog.mode() == "script"
    assert dialog.program_edit.text() == '"{viewer_dir}/gl" -s'
    assert dialog.code_edit.toPlainText() == 'import gl\ngl.loadimage("{path}")'
    # Ordinary text stays where it is pasted.
    clipboard.setText("# more")
    dialog.code_edit.selectAll()
    dialog.code_edit.paste()
    assert dialog.code_edit.toPlainText() == "# more"
    assert dialog.mode() == "script"


def test_script_groups_are_applied_and_named_on_the_module_page(qtbot, tmp_path):
    editor = ModuleCommandGroupsEditor(_language(tmp_path))
    qtbot.addWidget(editor)
    editor.resize(700, 300)
    editor.show()
    editor.set_groups([("viewer a", "shell"), (SCRIPT_TEXT, "direct")])
    card = editor.cards[1]
    assert card.mode_label.text() == "Python 脚本"
    assert card._summary_text() == '"{viewer_dir}/gl" -s  （共 2 行）'
    assert card.summary_label.toolTip().startswith('"{viewer_dir}/gl" -s\n\nimport gl')

    dialog = editor.open_debug(card)
    dialog.language_combo.setCurrentIndex(dialog.language_combo.findData("matlab"))
    dialog.program_edit.setText("matlab")
    dialog.apply_button.click()
    assert editor.groups() == (
        ("viewer a", "shell"),
        ('SCRIPT:matlab matlab\nimport gl\ngl.loadimage("{path}")', "direct"),
    )
    assert card.mode_label.text() == "MATLAB 脚本"


def test_entries_and_variables_line_up_and_the_command_gets_the_most_room(qtbot, tmp_path):
    dialog = _dialog(qtbot, tmp_path, code=SCRIPT_TEXT)
    dialog.show()
    for size in ((1040, 820), (900, 700), (1500, 1100)):
        dialog.resize(*size)
        QApplication.processEvents()
        entries, variables = dialog.entry_stack.geometry(), dialog.variables_table.geometry()
        assert (entries.top(), entries.height()) == (variables.top(), variables.height())
        assert dialog.code_stack.height() > dialog.result_tabs.height()
        assert dialog.command_frame.height() > dialog.entry_frame.height()
    choose_mode(dialog, "direct")
    QApplication.processEvents()
    assert entries.height() == dialog.variables_table.height()


@pytest.mark.parametrize("language", ["zh_CN", "en"])
@pytest.mark.parametrize("mode", ["shell", "script"])
def test_the_window_shrinks_with_all_its_boxes_and_nothing_overlaps(qtbot, tmp_path, language, mode):
    dialog = _dialog(qtbot, tmp_path, code="viewer {path}\n" * 20, interper="shell")
    dialog.language.set_language(language)
    choose_mode(dialog, mode)
    dialog.show()
    boxes = (dialog.entry_stack, dialog.code_stack, dialog.result_tabs)
    dialog.resize(1040, 820)
    QApplication.processEvents()
    before = [box.height() for box in boxes]
    dialog.resize(1040, 560)
    QApplication.processEvents()
    assert dialog.height() == 560
    assert all(box.height() < height for box, height in zip(boxes, before))

    dialog.resize(1, 1)  # as small as it gets
    for _ in range(3):
        QApplication.processEvents()
    for frame in (dialog.command_frame, dialog.result_frame):
        shown = sorted(
            (
                child.geometry() for child in frame.children()
                if isinstance(child, QWidget) and child.isVisible()
            ),
            key=lambda area: area.top(),
        )
        assert all(upper.bottom() < lower.top() for upper, lower in zip(shown, shown[1:]))


def test_a_pane_in_which_nothing_wraps_yet_gets_no_negative_height(qtbot):
    frame = _WrappingFrame()
    qtbot.addWidget(frame)
    QVBoxLayout(frame).addWidget(QLabel("one line"))

    heights = []
    frame.setMinimumHeight = heights.append
    frame.resize(1, 1)
    QApplication.sendEvent(frame, QEvent(QEvent.Type.LayoutRequest))

    assert heights and min(heights) >= 0


def test_the_columns_of_the_variables_can_be_dragged_and_stay_so(qtbot, tmp_path):
    dialog = _dialog(qtbot, tmp_path, code="viewer {path}")
    dialog.show()
    QApplication.processEvents()
    table, header = dialog.variables_table, dialog.variables_table.horizontalHeader()

    def widths():
        QApplication.processEvents()
        return [table.columnWidth(column) for column in range(3)]

    def drag(column, by):
        """Take the edge right of ``column`` with the mouse."""

        x = header.sectionViewportPosition(column) + header.sectionSize(column) - 1
        start, end = QPoint(x, header.height() // 2), QPoint(x + by, header.height() // 2)
        qtbot.mousePress(header.viewport(), Qt.LeftButton, pos=start)
        for step in range(1, 5):
            qtbot.mouseMove(header.viewport(), start + (end - start) * step / 4)
        qtbot.mouseRelease(header.viewport(), Qt.LeftButton, pos=end)

    name, value, origin = widths()
    assert name + value + origin == table.viewport().width()
    drag(0, 60)
    assert widths() == [name + 60, value - 60, origin]
    drag(1, -40)
    assert widths() == [name + 60, value - 100, origin + 40]
    drag(1, 2000)  # never out of sight
    assert sum(widths()) == table.viewport().width() and min(widths()) == header.minimumSectionSize()

    drag(1, -80)
    chosen = widths()
    dialog.entry_list.setCurrentRow(1)
    assert widths() == chosen
    dialog.resize(dialog.width() + 300, dialog.height())
    after = widths()
    assert (after[0], after[2]) == (chosen[0], chosen[2]) and sum(after) == table.viewport().width()


@pytest.mark.parametrize("language", ["zh_CN", "en"])
def test_the_tabs_have_a_line_of_their_own_and_the_mode_is_a_drop_down(qtbot, tmp_path, language):
    dialog = _dialog(qtbot, tmp_path, code="viewer {path}")
    dialog.language.set_language(language)
    dialog.show()
    QApplication.processEvents()
    combo = dialog.mode_combo
    assert [combo.itemData(index) for index in range(combo.count())] == ["shell", "direct", "script"]
    assert not [index for index in range(combo.count()) if "shell=" in combo.itemText(index)]
    assert dialog.group_tabs.width() == dialog.command_frame.width()
    assert dialog.mode_row.y() >= dialog.group_tabs.geometry().bottom()
    # What the chosen mode does is written below it.
    hints = set()
    for mode in ("shell", "direct", "script"):
        choose_mode(dialog, mode)
        assert dialog.mode_hint.isVisible()
        hints.add(dialog.mode_hint.text())
    assert len(hints) == 3
    dialog.focus_group(ALL_GROUPS)
    assert not dialog.mode_row.isVisible() and not dialog.mode_hint.isVisible()


@pytest.mark.parametrize(("system", "mode"), [("Linux", "shell"), ("Darwin", "shell"), ("Windows", "direct")])
def test_a_new_group_gets_the_mode_of_the_system_and_stored_groups_keep_theirs(
    qtbot, tmp_path, monkeypatch, system, mode,
):
    editor_language = _language(tmp_path)
    monkeypatch.setattr("core.code_executor.platform.system", lambda: system)
    editor = ModuleCommandGroupsEditor(editor_language)
    qtbot.addWidget(editor)
    assert editor.groups() == (("", mode),)
    other = "direct" if mode == "shell" else "shell"
    editor.set_groups([("viewer {path}", other)])
    dialog = editor.open_new_group_debug()
    assert dialog.mode_combo.currentData() == mode
    dialog.focus_group(id(editor.cards[0]))
    assert dialog.mode_combo.currentData() == other
    assert not dialog.is_dirty()
    dialog.discard()
    assert editor.groups() == (("viewer {path}", other),)


def test_the_window_says_how_a_path_is_written_on_windows(qtbot, tmp_path, monkeypatch):
    body = 'import gl\ngl.loadimage("{viewer_dir}\\anat\\T1.nii")'
    for system in ("Linux", "Windows"):
        monkeypatch.setattr("core.code_executor.platform.system", lambda system=system: system)
        dialog = _dialog(qtbot, tmp_path, code=f"SCRIPT python3\n{body}")
        dialog.show()
        for language, path in (
            ("python", 'r"D:\\data\\T1.nii.gz"'), ("r", '"D:/data/T1.nii.gz"'), ("matlab", "'D:\\data\\T1.nii.gz'"),
        ):
            dialog.language_combo.setCurrentIndex(dialog.language_combo.findData(language))
            assert (path in dialog.mode_hint.text()) == (system == "Windows")
        assert ("\\" in dialog.code_edit.placeholderText()) == (system == "Windows")
        # What is written stays as it is.
        assert dialog.code_edit.toPlainText() == body
        choose_mode(dialog, "shell")
        assert (".bat" in dialog.mode_hint.text()) == (system == "Windows")
        dialog.discard()


@pytest.mark.parametrize(("system", "chinese", "english"), [
    ("Linux", "Shell 执行", "Shell"),
    ("Darwin", "Shell 执行", "Shell"),
    ("Windows", "批处理（cmd）", "Batch (cmd)"),
])
def test_the_shell_mode_is_called_a_batch_file_on_windows(
    qtbot, tmp_path, monkeypatch, system, chinese, english,
):
    """What runs it there is cmd.exe; "Shell" would make one think of bash."""

    monkeypatch.setattr("core.code_executor.platform.system", lambda: system)
    dialog = _dialog(qtbot, tmp_path, code="viewer {path}", interper="shell")
    assert dialog.mode_combo.currentText() == chinese
    assert f"命令 1（{chinese.removesuffix('（cmd）')}）" in dialog.result_edit.toPlainText()
    dialog.language.set_language("en")
    assert dialog.mode_combo.currentText() == english

    editor = ModuleCommandGroupsEditor(dialog.language)
    qtbot.addWidget(editor)
    editor.set_groups([("viewer {path}", "shell")])
    assert editor.cards[0].mode_label.text() == english
    if system == "Windows":
        shown = (dialog.mode_hint.text(), dialog.result_edit.toPlainText(), editor.cards[0].mode_label.toolTip())
        assert not [text for text in shown if "Shell" in text]
