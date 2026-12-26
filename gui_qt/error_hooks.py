"""Process-wide error hooks for the real GUI launch path (audit M-21).

PySide6 reports an exception that escapes a Qt slot through
``sys.excepthook`` and sends its own messages to the handler installed with
``qInstallMessageHandler``.  Without hooks both only reach stderr, which a
packaged build without a console never shows.  ``install_error_hooks``
writes both into the project log and, for an uncaught exception, shows one
translated modal dialog that names the log file.

Only the two GUI launchers, ``launch_qt`` and ``launch_qt_qc``, install
them: importing this module or creating a QApplication in a test keeps the
handlers as they were (pytest-qt owns ``sys.excepthook`` while a test runs).
"""

from __future__ import annotations

import logging
import sys
import traceback

from PySide6.QtCore import QtMsgType, qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from gui_qt.i18n import translate_ui_text
from utils.logger import logger
from utils.record_text import english_text

_LOG_MODULE = "ErrorHooks"

_QT_LOG_LEVELS = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.ERROR,
}

_installed = False
_previous_excepthook = None
_previous_message_handler = None


def install_error_hooks() -> None:
    """Install both hooks; each GUI launcher calls this before anything else.

    A second call does nothing.
    """

    global _installed, _previous_excepthook, _previous_message_handler
    if _installed:
        return
    _previous_excepthook = sys.excepthook
    _previous_message_handler = qInstallMessageHandler(_qt_message_handler)
    sys.excepthook = _qt_excepthook
    _installed = True


def uninstall_error_hooks() -> None:
    """Put back the handlers that were active before installation."""

    global _installed, _previous_excepthook, _previous_message_handler
    if not _installed:
        return
    sys.excepthook = _previous_excepthook
    qInstallMessageHandler(_previous_message_handler)
    _previous_excepthook = None
    _previous_message_handler = None
    _installed = False


def _stderr():
    """stderr, or stdout in a windowed build that has no stderr (as the logger does)."""

    return sys.stderr if sys.stderr is not None else sys.stdout


def _report_hook_failure(step: str, error: BaseException) -> None:
    print(f"EasyQC error hook failed to {step}: {error!r}", file=_stderr(), flush=True)


def _print_traceback(exc_type, exc_value, exc_tb) -> None:
    """The traceback on stderr.

    ``traceback.print_exc()`` reads ``sys.exc_info()``, which is empty inside
    a hook; a hook receives the exception as its three arguments instead.
    """

    traceback.print_exception(exc_type, exc_value, exc_tb, file=_stderr())


def _qt_excepthook(exc_type, exc_value, exc_tb) -> None:
    """Log the traceback, show one translated dialog, let the app keep running."""

    traceback_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    try:
        logger.error(
            f"Uncaught {exc_type.__name__}: {english_text(exc_value)}\n{traceback_text}",
            _LOG_MODULE, show_popup=False,
        )
        log_file_path = logger.get_log_file_path()
    except Exception as logging_error:
        # Nothing may be lost quietly: the traceback goes to stderr, and the
        # dialog must not claim that the log file holds it.
        _report_hook_failure("log an uncaught exception", logging_error)
        _print_traceback(exc_type, exc_value, exc_tb)
        log_file_path = None
    try:
        _show_error_dialog(log_file_path)
    except Exception as dialog_error:
        _report_hook_failure("show the uncaught-exception dialog", dialog_error)
        _print_traceback(exc_type, exc_value, exc_tb)


def _show_error_dialog(log_file_path: str | None) -> None:
    if log_file_path:
        message = (
            translate_ui_text(
                "发生未处理的错误，EasyQC 仍会继续运行。详细信息已写入日志文件："
            )
            + f"\n{log_file_path}"
        )
    else:
        message = translate_ui_text(
            "发生未处理的错误，EasyQC 仍会继续运行。日志文件不可用。"
        )
    QMessageBox.critical(_dialog_parent(), translate_ui_text("未处理的错误"), message)


def _dialog_parent() -> QWidget | None:
    """The window the dialog belongs to: an open modal dialog, else the active one."""

    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return None
    return app.activeModalWidget() or app.activeWindow()


def _qt_message_handler(mode, context, message) -> None:
    """Route Qt's own messages into the project log; nothing here opens a dialog."""

    try:
        _log_qt_message(mode, message)
    except Exception as hook_error:
        # PySide6 drops an exception raised inside a message handler without
        # a word, so the failure and the message it lost are written out here.
        _report_hook_failure("route a Qt message", hook_error)
        print(f"Qt: {message}", file=_stderr(), flush=True)


def _log_qt_message(mode, message: str) -> None:
    level = _QT_LOG_LEVELS.get(mode, logging.ERROR)
    text = f"Qt: {message}"
    if level == logging.DEBUG:
        logger.debug(text, _LOG_MODULE)
    elif level == logging.INFO:
        logger.info(text, _LOG_MODULE)
    elif level == logging.WARNING:
        logger.warning(text, _LOG_MODULE)
    else:
        logger.error(text, _LOG_MODULE, show_popup=False)
    if mode == QtMsgType.QtFatalMsg:
        # Qt aborts by itself once this handler returns.  Its default handler
        # would have printed the message first; the handler replaces it.
        print(f"Fatal: {message}", file=_stderr(), flush=True)


__all__ = ["install_error_hooks", "uninstall_error_hooks"]
