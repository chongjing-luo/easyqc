"""Show the history in rating files: visits, and what each save changed.

The contents are written like code and are the same in every language: the
names are those in the file, and what did not happen is left blank::

    enter                leave     duration  save      changes
    2026-12-23 10:03:52  10:05:10  1:18      10:04:15  fs_recon: 2 → 3
                                                       + checkdone
                                                       notes = "…"
    2026-12-21 15:30:11  15:31:05  0:54
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui_qt.i18n import LanguageController, protect_user_text
from gui_qt.independent_windows import make_independent
from gui_qt.theme import DIALOG_MARGINS, code_font, configure_data_grid, set_button_role


HISTORY_COLUMNS = ("enter", "leave", "duration", "save", "changes")


def _moment(value: Any) -> datetime | None:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _after(value: Any, enter: datetime | None) -> str:
    """A later time, without its date when that is the day of ``enter``."""

    if value is None:
        return ""
    moment = _moment(value)
    if moment is None or enter is None or moment.date() != enter.date():
        return str(value)
    return moment.strftime("%H:%M:%S")


def _duration(enter: datetime | None, leave: datetime | None) -> str:
    """Minutes and seconds, with hours when there are any."""

    if enter is None or leave is None or leave < enter:
        return ""
    minutes, seconds = divmod(int((leave - enter).total_seconds()), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def _mappings(entries: Any) -> list[Mapping[str, Any]]:
    return (
        [entry for entry in entries if isinstance(entry, Mapping)]
        if isinstance(entries, list)
        else []
    )


def change_text(change: Mapping[str, Any]) -> str:
    """One change: ``name = new``, ``name: old → new``, ``+ tag`` or ``- tag``."""

    field = str(change.get("field") or "")
    name = " ".join(str(change.get("label") or field).split())
    was, now = change.get("from"), change.get("to")
    if field.startswith("tags."):
        return f"{'+' if now else '-'} {name}"
    if field == "notes":
        # Quoted, so that a note of several lines stays one entry.
        was, now = (
            json.dumps(str(value), ensure_ascii=False) if value else None
            for value in (was, now)
        )
        now = now or '""'
    now = "null" if now is None else now
    return f"{name} = {now}" if was is None else f"{name}: {was} → {now}"


def history_rows(history: list[Any]) -> list[tuple[str, str, str, str, str]]:
    """The table: newest visit first, one row per save, entries that are no visits left out."""

    visits = [visit for visit in _mappings(history) if visit.get("enter")]
    # A visit written late goes to its place in time, and of two in the same
    # second the later written one is newer.
    visits.sort(key=lambda visit: str(visit["enter"]))
    rows = []
    for visit in reversed(visits):
        enter = _moment(visit["enter"])
        times = (
            str(visit["enter"]),
            _after(visit.get("leave"), enter),
            _duration(enter, _moment(visit.get("leave"))),
        )
        for save in _mappings(visit.get("saves")) or [{}]:
            changes = "\n".join(map(change_text, _mappings(save.get("changes"))))
            rows.append((*times, _after(save.get("time"), enter), changes))
            times = ("", "", "")
    return rows


class _WrappedTextDelegate(QStyledItemDelegate):
    """Rows tall enough for their wrapped text inside the cell padding.

    Qt's own size leaves the padding out, which cuts off the last line.
    """

    _ACROSS, _DOWN = 28, 16

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        size = super().sizeHint(option, index)
        width = self.parent().columnWidth(index.column()) - self._ACROSS
        text = self.parent().fontMetrics().boundingRect(
            QRect(0, 0, max(width, 1), 1 << 20),
            int(Qt.TextFlag.TextWordWrap),
            str(index.data() or ""),
        )
        return QSize(size.width(), text.height() + self._DOWN)


class QtRatingHistoryDialog(QDialog):
    """One window whose item can be replaced with :meth:`show_history`."""

    def __init__(
        self,
        *,
        language: LanguageController,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.language = language
        self.setObjectName("ratingHistoryDialog")
        protect_user_text(self, "windowTitle")
        make_independent(self)
        self.resize(860, 420)
        self.setMinimumWidth(640)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(*DIALOG_MARGINS)
        layout.setSpacing(10)
        self.table = QTableWidget(0, len(HISTORY_COLUMNS), self)
        self.table.setObjectName("ratingHistoryTable")
        self.table.setFont(code_font())
        configure_data_grid(self.table, row_height=30)
        self.table.setHorizontalHeaderLabels(HISTORY_COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setWordWrap(True)
        last = len(HISTORY_COLUMNS) - 1
        self.table.setItemDelegateForColumn(last, _WrappedTextDelegate(self.table))
        header = self.table.horizontalHeader()
        for column in range(last):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(last, QHeaderView.ResizeMode.Stretch)
        # Long notes wrap to the width of the window.
        self.table.verticalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        layout.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_button = QPushButton(language.tr("running.close"), self)
        set_button_role(self.close_button, "secondary")
        self.close_button.setAutoDefault(False)
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

    def show_history(
        self, easyqcid: str, module_name: str, rater: str, history: list[Any]
    ) -> None:
        subject = " · ".join(filter(None, (easyqcid, module_name, rater)))
        self.setWindowTitle(self.language.tr("qc.history.title", subject=subject))
        rows = history_rows(history)
        self.table.setRowCount(len(rows))
        for row, cells in enumerate(rows):
            for column, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
                self.table.setItem(row, column, cell)


__all__ = ["HISTORY_COLUMNS", "QtRatingHistoryDialog", "change_text", "history_rows"]
