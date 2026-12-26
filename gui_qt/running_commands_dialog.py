"""List the viewer commands EasyQC still tracks and stop selected ones.

Opened by clicking the "Running N" count of a command output panel.  Ended
viewers are detected automatically and disappear from the count; what stays
listed is a program that is really still running (for example a macOS app
whose window was closed but which did not quit, or a Windows Shell launch
that cannot be inspected).  Stopping closes that program.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_qt.independent_windows import make_independent
from gui_qt.i18n import LanguageController
from gui_qt.theme import configure_data_grid, set_button_role


class QtRunningCommandsDialog(QDialog):
    """``provider`` exposes ``running_commands()`` and ``stop_commands(ids)``."""

    COLUMN_COUNT = 6

    def __init__(
        self,
        provider,
        *,
        language: LanguageController,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        for name in ("running_commands", "stop_commands"):
            if not callable(getattr(provider, name, None)):
                raise TypeError(f"running-commands provider must expose {name}()")
        self.provider = provider
        self.language = language
        tr = language.tr
        self.setObjectName("runningCommandsDialog")
        self.setWindowTitle(tr("running.title"))
        make_independent(self)
        self.resize(720, 360)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(10)

        self.intro_label = QLabel(tr("running.intro"), self)
        self.intro_label.setWordWrap(True)
        self.intro_label.setProperty("role", "secondary")
        layout.addWidget(self.intro_label)

        self.table = QTableWidget(0, self.COLUMN_COUNT, self)
        configure_data_grid(self.table, row_height=32)
        self.table.setObjectName("runningCommandsTable")
        self.table.setHorizontalHeaderLabels(
            [
                "",
                tr("running.column.item"),
                tr("running.column.program"),
                tr("running.column.started"),
                tr("running.column.state"),
                "PID",
            ]
        )
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        # Keep the program and the file name visible in long commands.
        self.table.setTextElideMode(Qt.ElideMiddle)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        for column in range(self.COLUMN_COUNT):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)

        self.empty_label = QLabel(tr("running.empty"), self)
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setProperty("state", "empty")
        layout.addWidget(self.empty_label, 1)

        self.status_label = QLabel("", self)
        self.status_label.setProperty("role", "secondary")
        layout.addWidget(self.status_label)
        self.error_label = QLabel("", self)
        self.error_label.setProperty("role", "error")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        layout.addWidget(self.error_label)

        buttons = QHBoxLayout()
        self.select_all_button = QPushButton(tr("running.select_all"), self)
        self.refresh_button = QPushButton(tr("running.refresh"), self)
        self.stop_button = QPushButton(tr("running.stop_selected"), self)
        self.close_button = QPushButton(tr("running.close"), self)
        for button in (self.select_all_button, self.refresh_button, self.close_button):
            set_button_role(button, "secondary")
            button.setAutoDefault(False)
        set_button_role(self.stop_button, "danger")
        self.stop_button.setAutoDefault(False)
        buttons.addWidget(self.select_all_button)
        buttons.addStretch(1)
        buttons.addWidget(self.refresh_button)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

        self.select_all_button.clicked.connect(self._select_all)
        self.refresh_button.clicked.connect(self.refresh)
        self.stop_button.clicked.connect(self._stop_selected)
        self.close_button.clicked.connect(self.accept)
        self.table.itemChanged.connect(self._update_actions)
        self.refresh()

    def refresh(self) -> None:
        try:
            commands = tuple(self.provider.running_commands())
        except Exception as exc:
            self._show_error(exc)
            return
        tr = self.language.tr
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(commands))
            for row, command in enumerate(commands):
                check = QTableWidgetItem()
                check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                check.setCheckState(Qt.Unchecked)
                check.setData(Qt.UserRole, command.execution_id)
                item_id = command.context.easyqcid if command.context else "—"
                program = QTableWidgetItem(" ".join(command.label.split()))
                program.setToolTip(command.label)
                state = tr(
                    "running.state.background"
                    if command.launcher_exited
                    else "running.state.running"
                )
                cells = (
                    check,
                    QTableWidgetItem(str(item_id)),
                    program,
                    QTableWidgetItem(command.started_at.strftime("%H:%M:%S")),
                    QTableWidgetItem(state),
                    QTableWidgetItem(str(command.pid)),
                )
                for column, cell in enumerate(cells):
                    self.table.setItem(row, column, cell)
        finally:
            self.table.blockSignals(False)
        has_rows = bool(commands)
        self.table.setVisible(has_rows)
        self.empty_label.setVisible(not has_rows)
        self.select_all_button.setEnabled(has_rows)
        self._update_actions()

    def _checked_ids(self) -> list[str]:
        return [
            str(self.table.item(row, 0).data(Qt.UserRole))
            for row in range(self.table.rowCount())
            if self.table.item(row, 0).checkState() == Qt.Checked
        ]

    def _update_actions(self, *_args) -> None:
        self.stop_button.setEnabled(bool(self._checked_ids()))

    def _select_all(self) -> None:
        for row in range(self.table.rowCount()):
            self.table.item(row, 0).setCheckState(Qt.Checked)

    def _stop_selected(self) -> None:
        ids = self._checked_ids()
        if not ids:
            return
        try:
            stopped = self.provider.stop_commands(ids)
        except Exception as exc:
            self._show_error(exc)
            return
        self.error_label.hide()
        self.status_label.setText(self.language.tr("running.stopped", count=stopped))
        self.refresh()

    def _show_error(self, exc: Exception) -> None:
        self.error_label.setText(str(exc).strip() or type(exc).__name__)
        self.error_label.show()


__all__ = ["QtRunningCommandsDialog"]
