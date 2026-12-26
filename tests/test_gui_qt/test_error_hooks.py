"""Behavior tests for the GUI launch error hooks (audit M-21, ticket T07)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from contextlib import contextmanager
from types import SimpleNamespace

from PySide6.QtCore import (
    QEvent,
    QObject,
    QTimer,
    Slot,
    qCritical,
    qDebug,
    qInfo,
    qInstallMessageHandler,
    qWarning,
)
from PySide6.QtWidgets import QMessageBox

from gui_qt import application as application_module
from gui_qt import error_hooks

LOG_FILE_PATH = "/tmp/easyqc-test.log"
DIALOG_TITLE = "未处理的错误"
DIALOG_WITH_LOG_FILE = (
    "发生未处理的错误，EasyQC 仍会继续运行。详细信息已写入日志文件："
    f"\n{LOG_FILE_PATH}"
)
DIALOG_WITHOUT_LOG_FILE = "发生未处理的错误，EasyQC 仍会继续运行。日志文件不可用。"


@contextmanager
def installed_hooks():
    """Run a block with the product hooks installed, inside the call phase only.

    pytest-qt processes pending events again while tearing a test down, so the
    hooks must be gone by then and its exception capture back in charge.
    """

    error_hooks.install_error_hooks()
    try:
        yield
    finally:
        error_hooks.uninstall_error_hooks()


class _LoggerRecorder:
    """Stand-in for the project logger that keeps every call it receives."""

    def __init__(self, log_file_path=LOG_FILE_PATH):
        self.log_file_path = log_file_path
        self.calls = {"debug": [], "info": [], "warning": [], "error": []}

    def debug(self, message, module=None):
        self.calls["debug"].append(message)

    def info(self, message, module=None):
        self.calls["info"].append(message)

    def warning(self, message, module=None):
        self.calls["warning"].append(message)

    def error(self, message, module=None, show_popup=True):
        self.calls["error"].append(message)

    def get_log_file_path(self):
        return self.log_file_path


class _ExplodingSlot(QObject):
    """A real Qt slot that raises, like a handler that hits a bug."""

    exploded = False

    @Slot()
    def explode(self) -> None:
        self.exploded = True
        raise RuntimeError("slot explosion")


def _armed_slot() -> _ExplodingSlot:
    """Queue one slot exception; the next processEvents() delivers it."""

    slot = _ExplodingSlot()
    timer = QTimer(slot)
    timer.setSingleShot(True)
    timer.timeout.connect(slot.explode)
    timer.start(0)
    return slot


def _explode_in_event_loop(qapp) -> _ExplodingSlot:
    """Deliver one slot exception through a signal, the way a click or timer does."""

    slot = _armed_slot()
    qapp.processEvents()
    return slot


class _ErrorDialogCloser(QObject):
    """Record each error dialog Qt really shows, then reject it on the next spin.

    Waiting for a dialog that never comes would hang a test, so nothing here
    polls: the dialog's own Show event drives the closing.
    """

    def __init__(self, seen: list) -> None:
        super().__init__()
        self.seen = seen

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(watched, QMessageBox):
            self.seen.append((watched.windowTitle(), watched.text()))
            QTimer.singleShot(0, lambda: self._reject_then_mark(watched))
        return False

    def _reject_then_mark(self, box) -> None:
        box.reject()
        QTimer.singleShot(0, lambda: self.seen.append("loop continued"))


def _record_dialogs(monkeypatch, dialogs: list) -> None:
    """Replace the dialog with a recorder that keeps title and text."""

    monkeypatch.setattr(
        error_hooks,
        "QMessageBox",
        SimpleNamespace(
            critical=lambda parent, title, message: dialogs.append(
                (title, message)
            )
        ),
    )


def _run_offscreen(
    easyqc_root, program: str, **environment_values: str
) -> subprocess.CompletedProcess:
    environment = os.environ.copy()
    environment["QT_QPA_PLATFORM"] = "offscreen"
    environment.update(environment_values)
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(program)],
        cwd=easyqc_root,
        env=environment,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )


def _only_log_file(log_dir) -> str:
    (log_file,) = log_dir.glob("easyqc_*.log")
    return log_file.read_text(encoding="utf-8")


def test_importing_and_creating_the_application_installs_no_hooks(easyqc_root):
    """Acceptance 1: importing the modules and constructing a QApplication in a
    fresh process leaves both handlers untouched (pytest-qt is not involved)."""

    completed = _run_offscreen(
        easyqc_root,
        """
        import sys
        from PySide6.QtCore import qInstallMessageHandler
        from gui_qt.application import get_or_create_qapplication
        from gui_qt import error_hooks

        get_or_create_qapplication(["easyqc-test"])

        # Reported, not asserted: a failed assert here would go through a
        # wrongly installed excepthook and block on its dialog.
        excepthook_replaced = sys.excepthook is not sys.__excepthook__
        message_handler_installed = qInstallMessageHandler(None) is not None
        print("HOOKS_INSTALLED" if excepthook_replaced or message_handler_installed else "NO_HOOKS")
        """,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip().endswith("NO_HOOKS")


def test_loop_runners_called_directly_install_no_hooks(monkeypatch):
    """Tests drive run_qt_application and run_qt_qc on their own, without the
    launchers: neither may install the launch hooks, or pytest-qt's exception
    capture would be replaced under the rest of the Qt test lane."""

    def nothing(*args, **kwargs):
        return None

    fake_widget = SimpleNamespace(
        initialization_complete=True,
        initialization_succeeded=True,
        set_status=nothing,
        show=nothing,
        close=nothing,
        deleteLater=nothing,
        raise_=nothing,
        activateWindow=nothing,
    )
    services = SimpleNamespace(
        project_context_service=SimpleNamespace(
            load_project=lambda project: object(),
            create_qc_workflow=lambda snapshot, **options: SimpleNamespace(
                has_viewer_command=False
            ),
        ),
        code_executor=SimpleNamespace(close=nothing),
    )
    recorder = _LoggerRecorder()
    monkeypatch.setattr(error_hooks, "logger", recorder)
    monkeypatch.setattr(
        application_module,
        "get_or_create_qapplication",
        lambda argv=None: SimpleNamespace(exec=lambda: 0, processEvents=nothing),
    )
    monkeypatch.setattr(
        application_module, "get_or_create_language_controller", lambda app=None: object()
    )
    monkeypatch.setattr(application_module, "QtStartupScreen", lambda language: fake_widget)
    monkeypatch.setattr(
        application_module,
        "QtMainWindow",
        lambda services, source=None, language=None: fake_widget,
    )
    monkeypatch.setattr(
        application_module, "QtQcControllerWindow", lambda workflow, language=None: fake_widget
    )
    monkeypatch.setattr(application_module, "isValid", lambda widget: False)
    monkeypatch.setattr(
        application_module,
        "get_logging_status",
        lambda: SimpleNamespace(warning_message=None),
    )
    original_hook = sys.excepthook

    assert (
        application_module.run_qt_application(
            ["easyqc-test"], services, startup_minimum_ms=0
        )
        == 0
    )
    assert (
        application_module.run_qt_qc(
            ["easyqc-test"],
            services,
            project="SAMPLE",
            module="example",
            rater="rater1",
            easyqcid="SUB001",
        )
        == 0
    )

    qWarning("qt warning no product hook may see")
    assert recorder.calls["warning"] == []
    assert sys.excepthook is original_hook


def test_gui_launch_installs_the_hooks_for_the_event_loop(qapp, monkeypatch, tmp_path):
    """Acceptance 1 and 4: the real launch path installs working hooks; nothing
    is installed before it, and uninstalling hands the old hook back."""

    recorder = _LoggerRecorder()
    dialogs = []
    monkeypatch.setattr(error_hooks, "logger", recorder)
    _record_dialogs(monkeypatch, dialogs)
    original_hook = sys.excepthook
    during_the_event_loop = {}

    def run_event_loop(argv, services, *, script=None):
        during_the_event_loop["excepthook replaced"] = (
            sys.excepthook is not original_hook
        )
        _explode_in_event_loop(qapp)
        qWarning("qt warning during the event loop")
        return 0

    monkeypatch.setattr(
        application_module, "build_app_services", lambda registry_path: object()
    )
    monkeypatch.setattr(application_module, "run_qt_application", run_event_loop)

    qWarning("qt warning before the launch")
    assert sys.excepthook is original_hook
    assert recorder.calls["warning"] == []

    try:
        assert application_module.launch_qt(["easyqc-test"], registry_path=tmp_path / "projects.json") == 0
    finally:
        error_hooks.uninstall_error_hooks()

    assert during_the_event_loop == {"excepthook replaced": True}
    assert any("RuntimeError: slot explosion" in text for text in recorder.calls["error"])
    assert recorder.calls["warning"] == ["Qt: qt warning during the event loop"]
    assert dialogs == [(DIALOG_TITLE, DIALOG_WITH_LOG_FILE)]
    assert sys.excepthook is original_hook


def test_uncaught_slot_exception_shows_a_real_dialog_and_the_loop_continues(
    qapp,
    monkeypatch,
):
    """Acceptance 2 with the real QMessageBox: a dialog parent Qt rejects would
    raise inside the hook, and the user would never learn what went wrong."""

    monkeypatch.setattr(error_hooks, "logger", _LoggerRecorder())
    seen = []
    closer = _ErrorDialogCloser(seen)
    qapp.installEventFilter(closer)

    try:
        with installed_hooks():
            slot = _armed_slot()
            qapp.processEvents()
            # A timer armed while events were being dispatched runs on the next spin.
            qapp.processEvents()
    finally:
        qapp.removeEventFilter(closer)

    assert slot.exploded
    # macOS shows a message box as a native alert, which has no window title.
    shown_title = "" if sys.platform == "darwin" else DIALOG_TITLE
    assert seen == [(shown_title, DIALOG_WITH_LOG_FILE), "loop continued"]


def test_dialog_names_no_log_file_when_there_is_none(qapp, monkeypatch):
    """Acceptance 2: the dialog states the translated summary, and only points
    at a log file that exists."""

    monkeypatch.setattr(error_hooks, "logger", _LoggerRecorder(log_file_path=None))
    dialogs = []
    _record_dialogs(monkeypatch, dialogs)

    with installed_hooks():
        assert _explode_in_event_loop(qapp).exploded

    assert dialogs == [(DIALOG_TITLE, DIALOG_WITHOUT_LOG_FILE)]


def test_logging_failure_prints_the_traceback_to_stderr(qapp, monkeypatch, capsys):
    """Acceptance 2: when the log cannot be written the traceback falls back to
    stderr, loudly, and the dialog stops promising a log file."""

    def broken_error(message, module=None, show_popup=True):
        raise OSError("log write failed")

    recorder = _LoggerRecorder()
    recorder.error = broken_error
    monkeypatch.setattr(error_hooks, "logger", recorder)
    dialogs = []
    _record_dialogs(monkeypatch, dialogs)

    with installed_hooks():
        assert _explode_in_event_loop(qapp).exploded

    captured = capsys.readouterr()
    assert "RuntimeError: slot explosion" in captured.err
    assert "OSError('log write failed')" in captured.err
    assert dialogs == [(DIALOG_TITLE, DIALOG_WITHOUT_LOG_FILE)]


def test_dialog_failure_prints_the_traceback_to_stderr(qapp, monkeypatch, capsys):
    """The hook's own failure reaches stderr together with the original error."""

    recorder = _LoggerRecorder()
    monkeypatch.setattr(error_hooks, "logger", recorder)
    monkeypatch.setattr(
        error_hooks,
        "QMessageBox",
        SimpleNamespace(
            critical=lambda parent, title, message: (_ for _ in ()).throw(
                RuntimeError("dialog failure")
            )
        ),
    )

    with installed_hooks():
        assert _explode_in_event_loop(qapp).exploded

    captured = capsys.readouterr()
    assert "RuntimeError: slot explosion" in captured.err
    assert "RuntimeError('dialog failure')" in captured.err
    assert any("RuntimeError: slot explosion" in text for text in recorder.calls["error"])


def test_qt_messages_go_to_the_matching_log_level_without_a_dialog(monkeypatch):
    """Acceptance 3 and 4: debug/info/warning/critical become DEBUG/INFO/WARNING/
    ERROR records, and none of them opens a dialog."""

    recorder = _LoggerRecorder()
    monkeypatch.setattr(error_hooks, "logger", recorder)
    dialogs = []
    _record_dialogs(monkeypatch, dialogs)

    with installed_hooks():
        qDebug("qt debug message")
        qInfo("qt info message")
        qWarning("qt warning message")
        qCritical("qt critical message")

    assert "Qt: qt debug message" in recorder.calls["debug"]
    assert "Qt: qt info message" in recorder.calls["info"]
    assert "Qt: qt warning message" in recorder.calls["warning"]
    assert "Qt: qt critical message" in recorder.calls["error"]
    assert dialogs == []


def test_message_hook_failure_and_the_lost_qt_message_land_on_stderr(
    monkeypatch,
    capsys,
):
    """PySide6 drops an exception raised inside a message handler silently, so
    the hook has to report its own failure and the message it could not log."""

    def broken_warning(message, module=None):
        raise OSError("log write failed")

    monkeypatch.setattr(
        error_hooks, "logger", SimpleNamespace(warning=broken_warning)
    )

    with installed_hooks():
        qWarning("qt warning that could not be logged")

    captured = capsys.readouterr()
    assert "OSError('log write failed')" in captured.err
    assert "qt warning that could not be logged" in captured.err


def test_fatal_qt_message_is_logged_as_error_then_qt_aborts(tmp_path, easyqc_root):
    """Acceptance 3: a fatal message becomes an ERROR record; Qt's default
    handling, the abort, follows once the handler has returned."""

    log_dir = tmp_path / "logs"
    completed = _run_offscreen(
        easyqc_root,
        """
        from PySide6.QtCore import qFatal

        from gui_qt.error_hooks import install_error_hooks

        install_error_hooks()
        qFatal("probe fatal message")
        print("execution continued after qFatal")
        """,
        EASYQC_LOG_DIR=str(log_dir),
    )

    assert completed.returncode != 0
    assert "execution continued" not in completed.stdout
    log_lines = _only_log_file(log_dir).splitlines()
    assert any(" - ERROR - " in line and "Qt: " in line for line in log_lines)
    assert any("probe fatal message" in line for line in log_lines)


def test_uninstall_puts_back_the_handlers_that_ran_before(monkeypatch):
    """The hooks are process state: whoever owned the handlers gets them back."""

    # A recorder, so the routed warning never reaches the developer's own log.
    monkeypatch.setattr(error_hooks, "logger", _LoggerRecorder())
    sentinel_messages = []
    previous_handler = qInstallMessageHandler(
        lambda mode, context, message: sentinel_messages.append(message)
    )
    original_hook = sys.excepthook
    try:
        with installed_hooks():
            qWarning("routed warning")
        qWarning("sentinel warning")
    finally:
        qInstallMessageHandler(previous_handler)

    assert sentinel_messages == ["sentinel warning"]
    assert sys.excepthook is original_hook


def test_gui_launch_logs_an_uncaught_slot_exception_and_shows_the_dialog(
    tmp_path,
    easyqc_root,
):
    """The ticket's goal on the real launch path: the traceback lands in the
    project log file instead of stderr, and the dialog is a real QMessageBox."""

    log_dir = tmp_path / "logs"
    completed = _run_offscreen(
        easyqc_root,
        """
        import os
        from pathlib import Path

        from PySide6.QtCore import QEvent, QObject, QTimer
        from PySide6.QtWidgets import QApplication, QMessageBox

        from gui_qt import application


        class ErrorDialogCloser(QObject):
            # Report the dialog Qt really shows, reject it, then quit.

            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Show and isinstance(watched, QMessageBox):
                    print("DIALOG", type(watched).__name__, flush=True)
                    QTimer.singleShot(0, lambda: self.reject_then_quit(watched))
                return False

            def reject_then_quit(self, box):
                box.reject()
                QTimer.singleShot(0, QApplication.instance().quit)


        def explode():
            raise RuntimeError("slot explosion on the real launch path")


        present_main = application.schedule_qt_startup_warning
        closer = ErrorDialogCloser()


        def present_then_explode(window, message):
            present_main(window, message)
            QApplication.instance().installEventFilter(closer)
            # Safety net only: the dialog's rejection above is what ends the run.
            QTimer.singleShot(3000, QApplication.instance().quit)
            QTimer.singleShot(0, explode)


        application.schedule_qt_startup_warning = present_then_explode
        raise SystemExit(
            application.launch_qt(
                ["easyqc-test"],
                registry_path=Path(os.environ["EASYQC_TEST_REGISTRY"]),
            )
        )
        """,
        EASYQC_TEST_REGISTRY=str(tmp_path / "projects.json"),
        EASYQC_LOG_DIR=str(log_dir),
    )

    assert completed.returncode == 0, completed.stderr
    assert "DIALOG QMessageBox" in completed.stdout
    assert "slot explosion" not in completed.stderr
    log_text = _only_log_file(log_dir)
    assert "Uncaught RuntimeError: slot explosion on the real launch path\n" in log_text
    assert "Traceback" in log_text


def test_direct_qc_launch_logs_an_uncaught_slot_exception_and_shows_the_dialog(
    sample_project_dir,
    tmp_path,
    easyqc_root,
):
    """The four-argument mode opens the QC window raters work in, without a
    console once packaged: it is a GUI launch like the product shell, so an
    uncaught slot exception reaches the log and the dialog there as well."""

    registry = tmp_path / "projects.json"
    registry.write_text(
        json.dumps(
            {
                "projects": {"SAMPLE": str(sample_project_dir)},
                "last_project": "SAMPLE",
            }
        ),
        encoding="utf-8",
    )
    log_dir = tmp_path / "logs"
    completed = _run_offscreen(
        easyqc_root,
        """
        import os
        from pathlib import Path

        from PySide6.QtCore import QEvent, QObject, QTimer
        from PySide6.QtWidgets import QApplication, QMessageBox

        from gui_qt import application


        class ErrorDialogCloser(QObject):
            # Report the dialog Qt really shows, reject it, then quit.

            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Show and isinstance(watched, QMessageBox):
                    print("DIALOG", type(watched).__name__, flush=True)
                    QTimer.singleShot(0, lambda: self.reject_then_quit(watched))
                return False

            def reject_then_quit(self, box):
                box.reject()
                QTimer.singleShot(0, self.loop_continued_then_quit)

            def loop_continued_then_quit(self):
                # Reached only if the event loop kept dispatching after the error.
                print("LOOP CONTINUED", flush=True)
                QApplication.instance().quit


        def explode():
            raise RuntimeError("slot explosion in the direct QC mode")


        show_warning = application.schedule_qt_startup_warning
        closer = ErrorDialogCloser()


        def show_then_explode(window, message):
            show_warning(window, message)
            QApplication.instance().installEventFilter(closer)
            # Safety net only: the dialog's rejection above is what ends the run.
            QTimer.singleShot(3000, QApplication.instance().quit)
            QTimer.singleShot(0, explode)


        application.schedule_qt_startup_warning = show_then_explode
        raise SystemExit(
            application.launch_qt_qc(
                ["easyqc-test", "SAMPLE", "example", "cli_rater", "SUB001"],
                project="SAMPLE",
                module="example",
                rater="cli_rater",
                easyqcid="SUB001",
                registry_path=Path(os.environ["EASYQC_TEST_REGISTRY"]),
            )
        )
        """,
        EASYQC_TEST_REGISTRY=str(registry),
        EASYQC_LOG_DIR=str(log_dir),
    )

    assert completed.returncode == 0, completed.stderr
    assert "DIALOG QMessageBox" in completed.stdout
    assert "LOOP CONTINUED" in completed.stdout
    assert "slot explosion" not in completed.stderr
    log_text = _only_log_file(log_dir)
    assert "Uncaught RuntimeError: slot explosion in the direct QC mode\n" in log_text
    assert "Traceback" in log_text
