"""Actual Qt integration of association controls and explicit viewer actions."""
from PySide6.QtCore import Qt

from core.command_output import CommandOutputBatch, CommandOutputStatus
from core.qc_workflow_service import QcWorkflowService
from tests.test_gui_qt.test_qt_product_shell import _window


class _Output:
    def __init__(self):
        self.closed = False

    def command_output_since(self, after_sequence):
        return CommandOutputBatch((), 0, False, CommandOutputStatus("test", False, None))

    def close(self):
        self.closed = True


def test_command_only_keeps_qc_closed_and_output_close_keeps_executor(qtbot, tmp_path, monkeypatch):
    window, services = _window(qtbot, tmp_path)
    executor = _Output()
    services.project_context_service._command_executor = executor
    launched = []
    monkeypatch.setattr(services.project_context_service, "launch_row_command", lambda *args, **kwargs: launched.append((args, kwargs)))
    context = services.project_context_service.qc_row_context(window.current_context, "SUB002")
    window._execute_qc_row_module("SUB002", context.modules[0], window.current_context.context_revision)
    qtbot.waitUntil(lambda: bool(launched) and not window.row_command_controller.busy)
    assert window.qc_controller is None
    assert launched[0][0][1] == "SUB002"
    # Quiet on success: only a failure watcher, no window.
    assert window.row_command_watcher is not None
    assert window.row_command_watcher.timer.isActive()
    assert window.shared_debug_dialogs == {}
    assert not executor.closed
    window.close()
    assert executor.closed


def test_command_only_keeps_earlier_viewers_open_unless_switched(qtbot, tmp_path, monkeypatch):
    """Right-click "仅执行命令" twice leaves both images open (for comparing);
    the settings switch makes it close the earlier ones first. The module's
    own "close before relaunch" plays no part here."""

    from gui_qt.qc_preferences import set_row_commands_close_previous

    window, services = _window(qtbot, tmp_path)
    launched = []
    monkeypatch.setattr(
        services.project_context_service,
        "launch_row_command",
        lambda *args, **kwargs: launched.append(kwargs),
    )
    context = services.project_context_service.qc_row_context(window.current_context, "SUB002")
    module = context.modules[0]
    revision = window.current_context.context_revision
    window._execute_qc_row_module("SUB002", module, revision)
    qtbot.waitUntil(lambda: len(launched) == 1 and not window.row_command_controller.busy)
    window._execute_qc_row_module("SUB003", module, revision)
    qtbot.waitUntil(lambda: len(launched) == 2 and not window.row_command_controller.busy)
    assert [kwargs["close_previous"] for kwargs in launched] == [False, False]

    set_row_commands_close_previous(window.settings, True)
    window._execute_qc_row_module("SUB002", module, revision)
    qtbot.waitUntil(lambda: len(launched) == 3 and not window.row_command_controller.busy)
    assert launched[-1]["close_previous"] is True


def test_open_and_execute_twice_keeps_the_first_window_and_its_viewer(qtbot, tmp_path, monkeypatch):
    """Right-click "打开质控页并执行命令" on two items: each opens its own QC
    window on its own executor, so the first item's image stays open."""

    from core.code_executor import CodeExecutor

    started = []
    closed = []
    monkeypatch.setattr(
        CodeExecutor,
        "start_commands",
        lambda self, commands, control=False, **_kwargs: started.append(self) or [],
    )
    monkeypatch.setattr(CodeExecutor, "close_current_processes", lambda self: closed.append(self))
    window, services = _window(qtbot, tmp_path)
    context = services.project_context_service.qc_row_context(window.current_context, "SUB002")
    module = context.modules[0]
    revision = window.current_context.context_revision
    window._open_execute_qc_row_module("SUB002", module, revision)
    qtbot.waitUntil(lambda: len(started) == 1 and not window.qc_filter_task_controller.busy)
    first = window.qc_controller
    window._open_execute_qc_row_module("SUB003", module, revision)
    qtbot.waitUntil(lambda: len(started) == 2 and not window.qc_filter_task_controller.busy)
    assert window.qc_controller is not first
    assert first in window.qc_controllers and first.isVisible()
    assert first.workflow.current_easyqcid == "SUB002"
    assert started[0] is not started[1]
    assert started[0] not in closed
    for controller in list(window.qc_controllers):
        controller.close()


def test_list_debug_window_runs_follow_the_right_click_switch(qtbot, tmp_path):
    from gui_qt.qc_preferences import set_row_commands_close_previous

    window, services = _window(qtbot, tmp_path)
    module_name = window.current_context.modules[0].name
    dialog = window._open_shared_command_debug(module_name, "SUB002")
    assert dialog is not None
    assert dialog.runner.control is False
    # Read at each run, so a change made while the window is open applies.
    set_row_commands_close_previous(window.settings, True)
    assert dialog.runner.control is True
    dialog.reject()


def test_open_module_alone_does_not_execute_but_combined_action_executes_once(qtbot, tmp_path, monkeypatch):
    window, services = _window(qtbot, tmp_path)
    launched = []
    monkeypatch.setattr(QcWorkflowService, "launch_viewer", lambda workflow: launched.append(workflow.current_easyqcid))
    context = services.project_context_service.qc_row_context(window.current_context, "SUB002")
    window._open_qc_row_module("SUB002", context.modules[0], window.current_context.context_revision)
    qtbot.waitUntil(lambda: window.qc_controller is not None and not window.qc_filter_task_controller.busy)
    assert launched == []
    window._open_execute_qc_row_module("SUB003", context.modules[0], window.current_context.context_revision)
    qtbot.waitUntil(lambda: bool(launched))
    assert launched == ["SUB003"]
    assert window.active_workflow.current_easyqcid == "SUB003"


def test_association_entrypoints_exist_and_dialog_applies_rules(qtbot, tmp_path):
    from models.result_association import ResultAssociationRule

    window, services = _window(qtbot, tmp_path)
    assert window.association_action in window.table_workspace.action_toolbar.actions()
    assert window.results_association_action in window.results_workspace.action_toolbar.actions()
    window.association_action.trigger()
    dialog = window.association_dialog
    assert dialog.isVisible()
    rule = ResultAssociationRule(
        "example", "Related", (("site", "site"),), (("AnatQC.rater1.score1", "linked.score"),),
    )
    # The editor gets the results table without the links' own outputs.
    assert "linked.score" not in dialog._columns
    dialog.applyRequested.emit((rule,))
    qtbot.waitUntil(lambda: not window.context_task_controller.busy)
    assert services.configuration_service.result_associations()[0].name == "Related"
    assert "linked.score" in {p.name for p in window.current_context.table_view_service.profiles}


def test_a_link_is_turned_off_and_on_again_from_its_window(qtbot, tmp_path):
    from models.result_association import ResultAssociationRule

    window, services = _window(qtbot, tmp_path)
    # Its column is a name plus a suffix, made from the data.
    rule = ResultAssociationRule(
        "example", "Related", (("study", "study"),), (("image", "from"),),
        discriminator="site",
    )
    config = services.configuration_service
    config.replace_subjects(config.subjects().assign(study="one"), notify=False)
    config.save_result_associations([rule], notify=False)
    window.refresh_context()
    qtbot.waitUntil(lambda: not window.context_task_controller.busy)
    made = window.current_context.association_columns
    assert sorted(made) == ["from_A", "from_B", "from_C"]

    for state, expected in ((Qt.Unchecked, ()), (Qt.Checked, made)):
        window.association_action.trigger()
        dialog = window.association_dialog
        assert not set(made) & set(dialog._columns)
        dialog.rule_list.item(0).setCheckState(state)
        qtbot.mouseClick(dialog.apply_button, Qt.LeftButton)
        qtbot.waitUntil(lambda: not window.context_task_controller.busy)
        assert window.association_dialog is None, dialog.error_text
        assert window.current_context.association_columns == expected
        shown = {p.name for p in window.current_context.table_view_service.profiles}
        assert set(made) & shown == set(expected)
        stored = config.result_associations()[0]
        assert (stored.name, stored.enabled) == ("Related", bool(expected))


def test_stale_command_action_never_dispatches(qtbot, tmp_path, monkeypatch):
    window, services = _window(qtbot, tmp_path)
    launched = []
    monkeypatch.setattr(services.project_context_service, "launch_row_command", lambda *a, **kw: launched.append(a))
    context = services.project_context_service.qc_row_context(window.current_context, "SUB002")
    window._execute_qc_row_module("SUB002", context.modules[0], window.current_context.context_revision - 1)
    assert not launched
    assert window.shell_error_label.text()


def test_row_command_failure_opens_the_debugger_on_that_entry(qtbot, tmp_path, monkeypatch):
    window, services = _window(qtbot, tmp_path)
    executor = _Output()
    services.project_context_service._command_executor = executor

    def fail_launch(*args, **kwargs):
        raise RuntimeError("viewer launch failed")

    monkeypatch.setattr(
        services.project_context_service,
        "launch_row_command",
        fail_launch,
    )
    context = services.project_context_service.qc_row_context(window.current_context, "SUB001")
    window._execute_qc_row_module(
        "SUB001",
        context.modules[0],
        window.current_context.context_revision,
    )
    qtbot.waitUntil(lambda: not window.row_command_controller.busy)
    dialog = window.shared_debug_dialogs[context.modules[0].module_name]
    assert dialog.isVisible()
    assert dialog.current_entry_id() == "SUB001"
    assert dialog.result_tabs.currentWidget() is dialog.output_stack
    assert "viewer launch failed" in window.shell_error_label.text()
    window.close()
    assert window.shared_debug_dialogs == {}
