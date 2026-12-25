"""The "Python" page of the new-column dialog.

The page is the code box that the QC list import uses too (``CodeEditor``: saved
templates, constants, large window). It runs a script over a fresh copy of the
table each time (see :mod:`core.python_table_session`), shows its output and
the resulting column changes, and hands an applicable result to the dialog's
apply button. Which
table, which rules and what "apply" means are supplied by the owner through
:class:`PythonTabConfig`.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Mapping

import pandas as pd
from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from core.python_table_session import (
    PythonScriptResult,
    PythonTableChanges,
    PythonTableRules,
    run_python_script,
)
from gui_qt.code_templates import COLUMN_CODE_KIND, CodeEditor, CodeTemplates
from gui_qt.field_help import install_field_help
from gui_qt.i18n import get_or_create_language_controller, protect_user_text
from gui_qt.task_runner import RevisionedTaskController
from gui_qt.theme import set_button_role, set_label_tone, set_tool_button, tool_icon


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
    # The columns of the table, when the dialog previews another one.
    columns: Iterable[str] | None = None
    # Where this code can be saved as a template; None: nowhere.
    templates: CodeTemplates | None = None

    def __post_init__(self) -> None:
        if self.target not in PYTHON_TARGETS:
            raise ValueError(f"unknown Python target: {self.target}")
        if not callable(self.source) or not callable(self.apply):
            raise TypeError("PythonTabConfig source and apply must be callable")


class _ColumnMenu(QMenu):
    """The table's columns with a search box: rating results make them many."""

    chosen = Signal(str)

    def __init__(self, columns: tuple[str, ...], parent: QWidget) -> None:
        super().__init__(parent)
        content = QWidget(self)
        content.setObjectName("pythonColumnPicker")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(6, 6, 6, 6)
        self.search_edit = QLineEdit(content)
        self.search_edit.setClearButtonEnabled(True)
        layout.addWidget(self.search_edit)
        self.column_list = QListWidget(content)
        self.column_list.setObjectName("pythonColumnList")
        self.column_list.setUniformItemSizes(True)
        protect_user_text(self.column_list, "items")
        for name in columns:
            item = QListWidgetItem(name, self.column_list)
            item.setToolTip(name)
        layout.addWidget(self.column_list)
        content.setFixedSize(340, 360)
        action = QWidgetAction(self)
        action.setDefaultWidget(content)
        self.addAction(action)
        self.search_edit.textChanged.connect(self._search)
        self.search_edit.returnPressed.connect(self._choose_current)
        self.column_list.itemClicked.connect(self._choose)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        language = get_or_create_language_controller()
        self.search_edit.setPlaceholderText(language.tr("python.insert_column.search"))
        self.search_edit.clear()
        self._search("")
        super().showEvent(event)
        self.search_edit.setFocus()

    def _search(self, text: str) -> None:
        needle = text.strip().casefold()
        first = None
        for row in range(self.column_list.count()):
            item = self.column_list.item(row)
            item.setHidden(needle not in item.text().casefold())
            if first is None and not item.isHidden():
                first = item
        # Enter takes the highlighted one.
        self.column_list.setCurrentItem(first)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        """What the search box leaves: arrows walk the list, Enter is done there."""

        step = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(event.key())
        if step is not None:
            row = self.column_list.currentRow() + step
            while 0 <= row < self.column_list.count():
                if not self.column_list.item(row).isHidden():
                    self.column_list.setCurrentRow(row)
                    break
                row += step
        elif event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            super().keyPressEvent(event)

    def _choose_current(self) -> None:
        self._choose(self.column_list.currentItem())

    def _choose(self, item: QListWidgetItem | None) -> None:
        if item is not None:
            self.close()
            self.chosen.emit(item.text())


class PythonColumnPage(CodeEditor):
    """The shared code box, run over one table; says what applying would change."""

    resultChanged = Signal()
    busyChanged = Signal(bool)

    def __init__(
        self,
        config: PythonTabConfig,
        parent: QWidget | None = None,
        *,
        columns: Iterable[str] = (),
    ) -> None:
        """``columns`` are the table's, unless ``config`` names others."""

        self._columns = tuple(
            str(name) for name in (columns if config.columns is None else config.columns)
        )
        # Read by hint_text() and placeholder_text() while the box is built.
        self.config = config
        self.language = get_or_create_language_controller()
        super().__init__(
            config.templates or CodeTemplates(None, None, COLUMN_CODE_KIND),
            lambda: dict(config.constants() or {}) if config.constants else {},
            parent,
        )
        self.result: PythonScriptResult | None = None
        self.result_code = ""
        self.token: object = None
        # Set by the new-column dialog: the easyqcids to run on, or None for
        # the whole table. Read on the Qt thread when a run starts.
        self.row_scope: Callable[[], tuple[str, ...] | None] | None = None
        self._cancel_event: threading.Event | None = None
        self._revision = 0
        self.setObjectName("derivedColumnPythonPage")
        self.controller = RevisionedTaskController(self)
        self.controller.resultReady.connect(self._finished)
        self.controller.errorRaised.connect(self._failed)
        self.controller.busyChanged.connect(self._busy_changed)
        self._build_ui()
        self.retranslate_ui()

    # ---- construction -------------------------------------------------

    def _build_ui(self) -> None:
        self.layout().setContentsMargins(0, 6, 0, 0)
        self.templates_button.setVisible(bool(self.store.available_scopes()))
        self.columns_button = QToolButton(self)
        self.columns_button.setObjectName("pythonColumnsButton")
        self.columns_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.columns_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        set_tool_button(self.columns_button, "columns")
        self.columns_menu = _ColumnMenu(self._columns, self.columns_button)
        self.columns_menu.chosen.connect(self.insert_column)
        self.columns_button.setMenu(self.columns_menu)
        install_field_help(self.columns_button, "help.columncode.columns")
        self.add_tool(self.columns_button)
        self.run_button = QPushButton(self)
        self.run_button.setObjectName("pythonRunButton")
        set_button_role(self.run_button, "secondary")
        self.run_button.setIcon(tool_icon("play"))
        self.run_button.clicked.connect(self.run)
        self.add_tool(self.run_button, right=True)

        self.changes_label = QLabel(self)
        self.changes_label.setObjectName("pythonChanges")
        self.changes_label.setProperty("role", "secondary")
        self.changes_label.setWordWrap(True)
        protect_user_text(self.changes_label, "text")
        self.layout().addWidget(self.changes_label)

        self.runRequested.connect(self.run)
        self.stopRequested.connect(self.stop)
        self.code_edit.textChanged.connect(self._code_changed)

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
            and self.result_code == self.code()
        )

    @Slot()
    def run(self) -> bool:
        code = self.code()
        if self.busy or not code.strip():
            return False
        self.result = None
        self.result_code = ""
        self._cancel_event = threading.Event()
        cancel = self._cancel_event
        self._revision += 1
        self.show_output("", at_end=False)
        self.set_status(self.language.tr("python.running"))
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

    def set_config(self, config: PythonTabConfig) -> None:
        """Go on with the same code for another table; its result is dropped."""

        self.config = config
        self.clear_result()
        self.retranslate_ui()

    def clear_result(self) -> None:
        """Forget the last run, e.g. after the rows to compute changed."""

        if self.busy:
            return
        super().clear_result()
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
            self.set_stopping()
            self.set_status(self.language.tr("python.stopping"))

    def shutdown(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
        self.controller.cancel()
        self.close_windows()

    @Slot(int, object)
    def _finished(self, revision: int, payload: object) -> None:
        if revision != self._revision:
            return
        result, token = payload  # type: ignore[misc]
        tr = self.language.tr
        outcome = result.outcome
        parts = [outcome.output.rstrip("\n"), outcome.value or ""]
        if outcome.output_truncated:
            parts.append(tr("python.output_truncated"))
        if outcome.error:
            parts.append(outcome.error)
            self.set_status(tr("python.failed", seconds=f"{outcome.elapsed:.2f}"), error=True)
        elif outcome.cancelled:
            parts.append(tr("python.stopped_note"))
            self.set_status(tr("python.stopped"))
        else:
            self.set_status(tr("python.done", seconds=f"{outcome.elapsed:.2f}"))
        self.show_output("\n".join(filter(None, parts)), at_end=bool(outcome.error))
        self.result = result
        self.result_code = outcome.code
        self.token = token
        self._update_changes()
        self.resultChanged.emit()

    @Slot(int, object)
    def _failed(self, revision: int, error: object) -> None:
        if revision != self._revision:
            return
        self.show_output(str(error).strip() or type(error).__name__, at_end=True)
        self.set_status(self.language.tr("python.load_failed"), error=True)
        self.result = None
        self._update_changes()
        self.resultChanged.emit()

    @Slot(bool)
    def _busy_changed(self, busy: bool) -> None:
        self.set_running(bool(busy))
        self.busyChanged.emit(bool(busy))

    def set_running(self, running: bool) -> None:
        super().set_running(running)
        self.run_button.setEnabled(not running)
        self.columns_button.setEnabled(not running)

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
        tone = "secondary"
        if result is None:
            text = tr("python.no_run")
        elif not result.outcome.ok:
            text = tr("python.fix_error")
        elif result.rule_error:
            text, tone = result.rule_error, "error"
        elif result.changes is None or result.changes.empty:
            text = tr("python.no_changes")
        else:
            text = self.summary(result.changes)
            if self.result_code != self.code():
                text += " " + tr("python.code_edited")
        self.changes_label.setText(text)
        self._changes_tone = tone
        set_label_tone(self.changes_label, tone)
        self._sync_window()

    def window_status(self) -> tuple[str, str]:
        """With what applying would change, or why the result cannot be used."""

        text, tone = super().window_status()
        if self.result is None:
            return text, tone
        tone = "error" if "error" in (tone, self._changes_tone) else tone
        return f"{text}\n{self.changes_label.text()}", tone

    # ---- columns ------------------------------------------------------

    def insert_column(self, name: str) -> None:
        if self.running:
            return
        self.code_edit.insertPlainText(f"df[{name!r}]")
        self.code_edit.setFocus()

    # ---- language -----------------------------------------------------

    def hint_text(self) -> str:
        return self.language.tr(f"python.help.{self.config.target}")

    def placeholder_text(self) -> str:
        return self.language.tr(f"python.placeholder.{self.config.target}")

    @Slot()
    def retranslate_ui(self, *_args) -> None:
        super().retranslate_ui()
        if not hasattr(self, "changes_label"):  # still being built
            return
        self.columns_button.setText(self.language.tr("python.insert_column"))
        self.run_button.setText(self.language.tr("python.run"))
        self.run_button.setToolTip(self.language.tr("python.run_tip"))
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


__all__ = [
    "PythonColumnPage",
    "PythonTabConfig",
    "python_change_summary",
]
