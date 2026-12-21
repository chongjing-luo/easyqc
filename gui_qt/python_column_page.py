"""The "Python" page of the new-column dialog.

The page runs a script over a fresh copy of the table each time (see
:mod:`core.python_table_session`), shows its output and the resulting column
changes, and hands an applicable result to the dialog's apply button. Which
table, which rules and what "apply" means are supplied by the owner through
:class:`PythonTabConfig`.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable, Mapping

import pandas as pd
from PySide6.QtCore import QSettings, Qt, Signal, Slot
from PySide6.QtGui import QFontDatabase, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.python_table_session import (
    PythonScriptResult,
    PythonTableChanges,
    PythonTableRules,
    run_python_script,
)
from gui_qt.i18n import get_or_create_language_controller, protect_user_text
from gui_qt.task_runner import RevisionedTaskController
from gui_qt.theme import CONTROL_SPACING, set_button_role, set_label_tone


PYTHON_HISTORY_KEY = "python_column/history"
MAX_HISTORY = 30
PYTHON_TARGETS = ("master", "draft", "results")

SourceProvider = Callable[[], tuple[pd.DataFrame, PythonTableRules, object]]
ApplyHandler = Callable[[PythonScriptResult, str, object], object]


@dataclass(frozen=True)
class PythonTabConfig:
    """How one table offers Python in its new-column dialog.

    ``source`` and ``apply`` run on a worker thread; ``on_applied`` runs on
    the Qt thread with whatever ``apply`` returned.
    """

    target: str
    source: SourceProvider
    apply: ApplyHandler
    on_applied: Callable[[object], None] | None = None
    constants: Callable[[], Mapping[str, Any]] | None = None

    def __post_init__(self) -> None:
        if self.target not in PYTHON_TARGETS:
            raise ValueError(f"unknown Python target: {self.target}")
        if not callable(self.source) or not callable(self.apply):
            raise TypeError("PythonTabConfig source and apply must be callable")


class PythonColumnPage(QWidget):
    """Code editor, run/stop, output and change summary for one table."""

    resultChanged = Signal()
    busyChanged = Signal(bool)

    def __init__(self, config: PythonTabConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.config = config
        self.language = get_or_create_language_controller()
        self.settings = QSettings()
        self.result: PythonScriptResult | None = None
        self.result_code = ""
        self.token: object = None
        # Set by the new-column dialog: the easyqcids to run on, or None for
        # the whole table. Read on the Qt thread when a run starts.
        self.row_scope: Callable[[], tuple[str, ...] | None] | None = None
        self._cancel_event: threading.Event | None = None
        self._revision = 0
        self._history = self._load_history()
        self.setObjectName("derivedColumnPythonPage")
        self.controller = RevisionedTaskController(self)
        self.controller.resultReady.connect(self._finished)
        self.controller.errorRaised.connect(self._failed)
        self.controller.busyChanged.connect(self._busy_changed)
        self._build_ui()
        self.language.languageChanged.connect(self.retranslate_ui)
        self.retranslate_ui()
        self._sync_controls()

    # ---- construction -------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 0)
        layout.setSpacing(CONTROL_SPACING)
        self.help_label = QLabel(self)
        self.help_label.setObjectName("pythonHelp")
        self.help_label.setProperty("role", "secondary")
        self.help_label.setWordWrap(True)
        layout.addWidget(self.help_label)

        mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        splitter = QSplitter(Qt.Vertical, self)
        splitter.setChildrenCollapsible(False)
        self.code_edit = QPlainTextEdit(splitter)
        self.code_edit.setObjectName("pythonCode")
        self.code_edit.setFont(mono)
        self.code_edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.code_edit.setTabStopDistance(
            self.code_edit.fontMetrics().horizontalAdvance(" ") * 4
        )
        self.output_edit = QPlainTextEdit(splitter)
        self.output_edit.setObjectName("pythonOutput")
        self.output_edit.setFont(mono)
        self.output_edit.setReadOnly(True)
        self.output_edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.output_edit.setMaximumBlockCount(5_000)
        splitter.addWidget(self.code_edit)
        splitter.addWidget(self.output_edit)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)

        controls = QHBoxLayout()
        controls.setSpacing(CONTROL_SPACING)
        self.run_button = QPushButton(self)
        self.run_button.setObjectName("pythonRunButton")
        set_button_role(self.run_button, "secondary")
        self.stop_button = QPushButton(self)
        self.stop_button.setObjectName("pythonStopButton")
        set_button_role(self.stop_button, "quiet")
        self.history_combo = QComboBox(self)
        self.history_combo.setObjectName("pythonHistory")
        self.history_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.history_combo.setMinimumContentsLength(14)
        protect_user_text(self.history_combo, "items")
        self.status_label = QLabel(self)
        self.status_label.setObjectName("pythonStatus")
        self.status_label.setProperty("role", "secondary")
        controls.addWidget(self.run_button)
        controls.addWidget(self.stop_button)
        controls.addWidget(self.history_combo, 1)
        controls.addWidget(self.status_label)
        layout.addLayout(controls)

        self.changes_label = QLabel(self)
        self.changes_label.setObjectName("pythonChanges")
        self.changes_label.setProperty("role", "secondary")
        self.changes_label.setWordWrap(True)
        protect_user_text(self.changes_label, "text")
        layout.addWidget(self.changes_label)

        self.run_button.clicked.connect(self.run)
        self.stop_button.clicked.connect(self.stop)
        self.history_combo.activated.connect(self._history_selected)
        self.code_edit.textChanged.connect(self._code_changed)
        for sequence in ("Ctrl+Return", "Ctrl+Enter"):
            shortcut = QShortcut(QKeySequence(sequence), self.code_edit)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(self.run)

    # ---- running ------------------------------------------------------

    @property
    def busy(self) -> bool:
        return self.controller.busy

    @property
    def applicable(self) -> bool:
        return (
            not self.busy
            and self.result is not None
            and self.result.applicable
            and self.result_code == self.code_edit.toPlainText()
        )

    @Slot()
    def run(self) -> bool:
        code = self.code_edit.toPlainText()
        if self.busy or not code.strip():
            return False
        self._remember(code)
        self.result = None
        self.result_code = ""
        self._cancel_event = threading.Event()
        cancel = self._cancel_event
        self._revision += 1
        if self.output_edit.toPlainText():
            self.output_edit.appendPlainText("")
        self.output_edit.appendPlainText(">>> " + _first_line(code))
        self._set_status(self.language.tr("python.running"))
        self._update_changes()
        config = self.config
        rows = self.row_scope() if self.row_scope is not None else None

        def work() -> tuple[PythonScriptResult, object]:
            frame, rules, token = config.source()
            constants = dict(config.constants() or {}) if config.constants else {}
            result = run_python_script(
                frame,
                code,
                rules=rules,
                constants=constants,
                cancel_event=cancel,
                rows=rows,
            )
            return result, token

        self.controller.submit(self._revision, work)
        return True

    def clear_result(self) -> None:
        """Forget the last run, e.g. after the rows to compute changed."""

        if self.busy:
            return
        self._revision += 1
        self.result = None
        self.result_code = ""
        self.token = None
        self._update_changes()
        self.resultChanged.emit()

    @Slot()
    def stop(self) -> None:
        if self._cancel_event is not None and self.busy:
            self._cancel_event.set()
            self._set_status(self.language.tr("python.stopping"))

    def shutdown(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        self.controller.cancel()

    @Slot(int, object)
    def _finished(self, revision: int, payload: object) -> None:
        if revision != self._revision:
            return
        result, token = payload  # type: ignore[misc]
        tr = self.language.tr
        outcome = result.outcome
        if outcome.output:
            self._append(outcome.output.rstrip("\n"))
        if outcome.value:
            self._append(outcome.value)
        if outcome.output_truncated:
            self._append(tr("python.output_truncated"))
        if outcome.error:
            self._append(outcome.error)
            self._set_status(tr("python.failed", seconds=f"{outcome.elapsed:.2f}"), error=True)
        elif outcome.cancelled:
            self._append(tr("python.stopped_note"))
            self._set_status(tr("python.stopped"))
        else:
            self._set_status(tr("python.done", seconds=f"{outcome.elapsed:.2f}"))
        self.result = result
        self.result_code = outcome.code
        self.token = token
        self._update_changes()
        self.resultChanged.emit()

    @Slot(int, object)
    def _failed(self, revision: int, error: object) -> None:
        if revision != self._revision:
            return
        self._append(str(error).strip() or type(error).__name__)
        self._set_status(self.language.tr("python.load_failed"), error=True)
        self.result = None
        self._update_changes()
        self.resultChanged.emit()

    @Slot(bool)
    def _busy_changed(self, busy: bool) -> None:
        self._sync_controls()
        self.busyChanged.emit(bool(busy))

    @Slot()
    def _code_changed(self) -> None:
        if self.result is not None:
            self._update_changes()
            self.resultChanged.emit()

    # ---- presentation -------------------------------------------------

    def summary(self, changes: PythonTableChanges) -> str:
        return python_change_summary(self.language, changes)

    def _update_changes(self) -> None:
        tr = self.language.tr
        result = self.result
        if result is None:
            self.changes_label.setText(tr("python.no_run"))
            set_label_tone(self.changes_label, "secondary")
        elif not result.outcome.ok:
            self.changes_label.setText(tr("python.fix_error"))
            set_label_tone(self.changes_label, "secondary")
        elif result.rule_error:
            self.changes_label.setText(result.rule_error)
            set_label_tone(self.changes_label, "error")
        elif result.changes is None or result.changes.empty:
            self.changes_label.setText(tr("python.no_changes"))
            set_label_tone(self.changes_label, "secondary")
        else:
            text = self.summary(result.changes)
            if self.result_code != self.code_edit.toPlainText():
                text += " " + tr("python.code_edited")
            self.changes_label.setText(text)
            set_label_tone(self.changes_label, "secondary")
        self._sync_controls()

    def _sync_controls(self) -> None:
        running = self.busy
        self.run_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.code_edit.setReadOnly(running)
        self.history_combo.setEnabled(not running)

    def _append(self, text: str) -> None:
        self.output_edit.appendPlainText(text)
        self.output_edit.moveCursor(QTextCursor.MoveOperation.End)

    def _set_status(self, text: str, *, error: bool = False) -> None:
        self.status_label.setText(text)
        set_label_tone(self.status_label, "error" if error else "secondary")

    # ---- history ------------------------------------------------------

    def _load_history(self) -> list[str]:
        value = self.settings.value(PYTHON_HISTORY_KEY, [])
        if isinstance(value, str):
            value = [value]
        return [str(item) for item in (value or []) if str(item).strip()][:MAX_HISTORY]

    def _remember(self, code: str) -> None:
        text = code.strip("\n")
        self._history = [text, *(item for item in self._history if item != text)][:MAX_HISTORY]
        self.settings.setValue(PYTHON_HISTORY_KEY, self._history)
        self._populate_history()

    def _populate_history(self) -> None:
        self.history_combo.blockSignals(True)
        self.history_combo.clear()
        self.history_combo.addItem(self.language.tr("python.history"), None)
        for code in self._history:
            self.history_combo.addItem(_first_line(code), code)
            self.history_combo.setItemData(
                self.history_combo.count() - 1, code, Qt.ItemDataRole.ToolTipRole
            )
        self.history_combo.setCurrentIndex(0)
        self.history_combo.blockSignals(False)

    @Slot(int)
    def _history_selected(self, index: int) -> None:
        code = self.history_combo.itemData(index)
        if isinstance(code, str):
            self.code_edit.setPlainText(code)
            self.code_edit.moveCursor(QTextCursor.MoveOperation.End)
            self.code_edit.setFocus()
        self.history_combo.setCurrentIndex(0)

    @Slot()
    def retranslate_ui(self) -> None:
        tr = self.language.tr
        self.help_label.setText(tr(f"python.help.{self.config.target}"))
        self.run_button.setText(tr("python.run"))
        self.run_button.setToolTip(tr("python.run_tip"))
        self.stop_button.setText(tr("python.stop"))
        self.code_edit.setPlaceholderText(tr(f"python.placeholder.{self.config.target}"))
        self.output_edit.setPlaceholderText(tr("python.output_placeholder"))
        self._populate_history()
        self._update_changes()

    def apply_label(self) -> str:
        return self.language.tr(f"python.apply.{self.config.target}")


def python_change_summary(language, changes: PythonTableChanges) -> str:
    """One line describing what applying a Python result changes."""

    tr = language.tr
    english = language.language == "en"
    sep = language.list_separator()
    parts: list[str] = []
    if changes.added:
        parts.append(tr("python.will_add", columns=sep.join(changes.added)))
    if changes.modified:
        if english:
            modified = ", ".join(f"{name} ({count})" for name, count in changes.modified)
        else:
            modified = "、".join(f"{name}（{count} 处）" for name, count in changes.modified)
        parts.append(tr("python.will_modify", columns=modified))
    if changes.dropped:
        parts.append(tr("python.will_drop", columns=sep.join(changes.dropped)))
    if changes.rows_before != changes.rows_after:
        parts.append(
            tr(
                "python.rows",
                before=f"{changes.rows_before:,}",
                after=f"{changes.rows_after:,}",
            )
        )
    if changes.reordered_columns and not parts:
        parts.append(tr("python.reordered"))
    return ("; " if english else "；").join(parts)


def _first_line(code: str) -> str:
    lines = [line for line in code.strip("\n").splitlines() if line.strip()]
    if not lines:
        return ""
    first = lines[0].strip()
    if len(first) > 70:
        first = first[:69] + "…"
    return first + (" …" if len(lines) > 1 else "")


__all__ = [
    "PYTHON_HISTORY_KEY",
    "PythonColumnPage",
    "PythonTabConfig",
    "python_change_summary",
]
