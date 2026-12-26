"""The columns people added to the results table: what they are, and what to do with them."""

from __future__ import annotations

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.journal_text import filter_text
from core.result_column import FORMULA, PYTHON
from core.result_columns import ResultColumnState
from gui_qt.i18n import LanguageController, protect_user_text, translate_ui_text
from gui_qt.independent_windows import make_independent
from gui_qt.theme import code_font, configure_data_grid, set_button_role, set_label_tone


class ResultColumnsDialog(QDialog):
    """List the added columns; the page does what the buttons ask for."""

    changeRequested = Signal(object)
    runRequested = Signal(object)
    listRequested = Signal(object)
    deleteRequested = Signal(object)

    def __init__(self, language: LanguageController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.language = language
        self.states: tuple[ResultColumnState, ...] = ()
        self._busy = False
        self.setObjectName("resultColumnsDialog")
        make_independent(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self.table = QTableWidget(0, 3, self)
        self.table.setObjectName("resultColumnsTable")
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        configure_data_grid(self.table)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.table.setColumnWidth(0, 200)
        protect_user_text(self.table, "items")
        self.table.itemSelectionChanged.connect(self._show_selected)
        layout.addWidget(self.table, 1)

        self.source_view = QPlainTextEdit(self)
        self.source_view.setObjectName("resultColumnSource")
        self.source_view.setReadOnly(True)
        self.source_view.setFont(code_font())
        layout.addWidget(self.source_view, 1)

        self.error_label = QLabel("", self)
        self.error_label.setObjectName("resultColumnsError")
        self.error_label.setWordWrap(True)
        set_label_tone(self.error_label, "secondary", "danger")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        row = QHBoxLayout()
        self.change_button = QPushButton(self)
        self.run_button = QPushButton(self)
        self.list_button = QPushButton(self)
        self.delete_button = QPushButton(self)
        self.close_button = QPushButton(self)
        for button in (self.change_button, self.run_button, self.list_button, self.delete_button):
            set_button_role(button, "secondary")
            row.addWidget(button)
        row.addStretch(1)
        set_button_role(self.close_button, "secondary")
        row.addWidget(self.close_button)
        layout.addLayout(row)
        self.change_button.clicked.connect(lambda: self._emit(self.changeRequested))
        self.run_button.clicked.connect(lambda: self._emit(self.runRequested))
        self.list_button.clicked.connect(lambda: self._ask("list", self.listRequested))
        self.delete_button.clicked.connect(lambda: self._ask("delete", self.deleteRequested))
        self.close_button.clicked.connect(self.close)
        self.table.doubleClicked.connect(lambda _index: self._emit(self.changeRequested))
        self.resize(680, 440)
        self.retranslate_ui()
        language.languageChanged.connect(self.retranslate_ui)

    def selected(self) -> ResultColumnState | None:
        row = self.table.currentRow()
        return self.states[row] if 0 <= row < len(self.states) else None

    def set_states(self, states: tuple[ResultColumnState, ...]) -> None:
        """Show ``states``; the same row stays selected."""

        row = max(0, self.table.currentRow())
        self.states = states
        self.table.blockSignals(True)
        self.table.setRowCount(len(states))
        tr = self.language.tr
        for index, state in enumerate(states):
            column = state.column
            texts = (
                self.language.list_separator().join(column.names),
                tr("resultcols.formula") if column.kind == FORMULA else "Python",
                state_text(self.language, state),
            )
            for place, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                self.table.setItem(index, place, item)
        if states:
            self.table.setCurrentCell(min(row, len(states) - 1), 0)
        self.table.blockSignals(False)
        self._show_selected()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._show_selected()

    def set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))

    @Slot()
    def _show_selected(self) -> None:
        state = self.selected()
        text = ""
        if state is not None:
            text = state.column.source
            if filter_text(state.column.filter):
                text += "\n\n" + self.language.tr(
                    "resultcols.rows", filter=filter_text(state.column.filter)
                )
        if self.source_view.toPlainText() != text:
            self.source_view.setPlainText(text)
        ready = state is not None and not self._busy
        for button in (self.change_button, self.delete_button):
            button.setEnabled(ready)
        self.run_button.setEnabled(ready and state.column.kind == PYTHON)
        self.list_button.setEnabled(ready and not state.problem and not state.stale)

    def _emit(self, signal) -> None:
        state = self.selected()
        if state is not None and not self._busy:
            self.set_error("")
            signal.emit(state.column)

    def _ask(self, action: str, signal) -> None:
        state = self.selected()
        if state is None:
            return
        names = self.language.list_separator().join(state.column.names)
        answer = QMessageBox.question(
            self,
            self.language.tr(f"resultcols.{action}"),
            self.language.tr(f"resultcols.{action}_question", names=names),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._emit(signal)

    @Slot()
    def retranslate_ui(self, *_args) -> None:
        tr = self.language.tr
        self.setWindowTitle(tr("resultcols.title"))
        self.table.setHorizontalHeaderLabels(
            [tr("resultcols.name"), tr("resultcols.how"), tr("resultcols.state")]
        )
        self.change_button.setText(tr("resultcols.change"))
        self.run_button.setText(tr("resultcols.run"))
        self.list_button.setText(tr("resultcols.list"))
        self.delete_button.setText(tr("resultcols.delete"))
        self.close_button.setText(tr("resultcols.close"))
        self.set_states(self.states)


def state_text(language: LanguageController, state: ResultColumnState) -> str:
    if state.problem:
        return translate_ui_text(state.problem)
    if state.column.kind == FORMULA:
        return language.tr("resultcols.live")
    return language.tr("resultcols.stale" if state.stale else "resultcols.fresh")


__all__ = ["ResultColumnsDialog", "state_text"]
