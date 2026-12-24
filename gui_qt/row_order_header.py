"""Row numbers of a table that can be dragged to change the order of its rows.

Dragging the numbers leaves the cells free for selecting. The header never keeps
an order of its own: after a drop it puts the row back and emits ``rowDropped``;
the owner stores the new order and fills the table again.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QFrame, QHeaderView, QTableView

from gui_qt.theme import PALETTE

SCROLL_EDGE = 14  # pixels from the top or bottom where a drag scrolls the table
SCROLL_INTERVAL = 90  # milliseconds per row


class RowOrderHeader(QHeaderView):
    """Vertical header whose sections are dragged to another place."""

    rowDropped = Signal(int, int)  # old row, new row

    def __init__(self, table: QTableView) -> None:
        super().__init__(Qt.Vertical, table)
        self._table = table
        self._restoring = False
        self._drag: QMouseEvent | None = None
        self._pressed_row = -1
        # Shows between which rows the dragged one lands.
        self.drop_line = QFrame(table.viewport())
        self.drop_line.setStyleSheet(f"background: {PALETTE['primary']}; border: none;")
        self.drop_line.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.drop_line.hide()
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(SCROLL_INTERVAL)
        self._scroll_timer.timeout.connect(self._scroll_step)
        self.setSectionsClickable(True)
        # Otherwise a press between two numbers resizes a row instead.
        self.setSectionResizeMode(QHeaderView.Fixed)
        self.sectionMoved.connect(self._section_moved)
        self.set_reorderable(True)

    def set_reorderable(self, enabled: bool) -> None:
        self.setSectionsMovable(enabled)
        self.viewport().setCursor(Qt.OpenHandCursor if enabled else Qt.ArrowCursor)

    def _section_moved(self, _logical: int, old: int, new: int) -> None:
        if not self._restoring:
            # Qt is still handling the release: change the table afterwards.
            QTimer.singleShot(0, self, lambda: self._finish_drop(old, new))

    def _finish_drop(self, old: int, new: int) -> None:
        self._restoring = True
        try:
            self.moveSection(new, old)
        finally:
            self._restoring = False
        self.rowDropped.emit(old, new)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt virtual API
        super().mousePressEvent(event)
        self._pressed_row = self.logicalIndexAt(event.position().toPoint())
        if event.button() == Qt.LeftButton and self.sectionsMovable():
            self.viewport().setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt virtual API
        super().mouseMoveEvent(event)
        if event.buttons() & Qt.LeftButton and self.sectionsMovable():
            self._drag = event.clone()
            self._show_drop_line()
            if self._scroll_direction() and not self._scroll_timer.isActive():
                self._scroll_timer.start()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt virtual API
        self._scroll_timer.stop()
        self._drag = None
        self.drop_line.hide()
        self.set_reorderable(self.sectionsMovable())
        super().mouseReleaseEvent(event)

    def drop_row(self, y: int) -> int:
        """The row the dragged one gets when dropped at ``y``: Qt's own rule."""

        row = self.logicalIndexAt(y)
        if row < 0 or row == self._pressed_row:
            return self._pressed_row
        middle = self.sectionViewportPosition(row) + self.sectionSize(row) // 2
        if row < self._pressed_row:
            return row if y < middle else row + 1
        return row if y > middle else row - 1

    def _show_drop_line(self) -> None:
        row = self.drop_row(int(self._drag.position().y()))
        if row < 0 or row == self._pressed_row:
            self.drop_line.hide()
            return
        y = self.sectionViewportPosition(row)
        if row > self._pressed_row:
            y += self.sectionSize(row)
        port = self._table.viewport()
        self.drop_line.setGeometry(0, min(max(0, y - 1), port.height() - 2), port.width(), 2)
        self.drop_line.show()
        self.drop_line.raise_()

    def _scroll_direction(self) -> int:
        if self._drag is None:
            return 0
        y = self._drag.position().y()
        if y < SCROLL_EDGE:
            return -1
        return 1 if y > self.viewport().height() - SCROLL_EDGE else 0

    def _scroll_step(self) -> None:
        direction = self._scroll_direction()
        bar = self._table.verticalScrollBar()
        before = bar.value()
        step = bar.singleStep() if direction else 0
        bar.setValue(before + direction * step)
        if bar.value() == before:
            self._scroll_timer.stop()
            return
        # The mouse stands still, but it is over another row now.
        drag = self._drag
        super().mouseMoveEvent(
            QMouseEvent(
                QEvent.MouseMove, QPointF(drag.position()), QPointF(drag.globalPosition()),
                Qt.NoButton, Qt.LeftButton, drag.modifiers(),
            )
        )
        self._show_drop_line()
