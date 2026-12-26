"""A list whose rows are dragged to another place.

Like :class:`gui_qt.row_order_header.RowOrderHeader` it keeps no order of its own:
it emits ``rowDropped`` and the owner stores the order and fills the list again.
Qt's own item dragging is not used, because it loses the widgets shown in the rows.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QFrame, QListWidget, QWidget

from gui_qt.row_order_header import SCROLL_EDGE, SCROLL_INTERVAL
from gui_qt.theme import PALETTE


class RowOrderList(QListWidget):
    """A list whose rows can be dragged one at a time, unless ``rows_draggable`` is off."""

    rowDropped = Signal(int, int)  # old row, new row

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.rows_draggable = True
        self._pressed_row = -1
        self._pressed_at = QPoint()
        self._mouse = QPoint()
        self._dragging = False
        self.drop_line = QFrame(self.viewport())
        self.drop_line.setStyleSheet(f"background: {PALETTE['primary']}; border: none;")
        self.drop_line.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.drop_line.hide()
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(SCROLL_INTERVAL)
        self._scroll_timer.timeout.connect(self._scroll_step)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt virtual API
        self._stop_drag()
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton:
            self._pressed_at = event.position().toPoint()
            row = self.indexAt(self._pressed_at).row()
            # A question asked while the row was selected may have kept another one.
            if self.rows_draggable and QApplication.activeModalWidget() is None:
                self._pressed_row = row

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt virtual API
        if not event.buttons() & Qt.LeftButton or self._pressed_row < 0:
            self._stop_drag()
            super().mouseMoveEvent(event)
            return
        # Not passed on: Qt would select every row the mouse goes over.
        self._mouse = event.position().toPoint()
        moved = (self._mouse - self._pressed_at).manhattanLength()
        if self._dragging or moved >= QApplication.startDragDistance():
            self._dragging = True
            self.viewport().setCursor(Qt.ClosedHandCursor)
            self._show_drop_line()
            if self._scroll_direction() and not self._scroll_timer.isActive():
                self._scroll_timer.start()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt virtual API
        old, new = self._pressed_row, self.drop_row(event.position().toPoint().y())
        dropped = self._dragging and new >= 0 and new != old
        self._stop_drag()
        super().mouseReleaseEvent(event)
        if dropped:
            # The owner rebuilds the rows: not while Qt handles their events.
            QTimer.singleShot(0, self, lambda: self.rowDropped.emit(old, new))

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt virtual API
        if not QApplication.mouseButtons() & Qt.LeftButton:
            self._stop_drag()
        super().leaveEvent(event)

    def _stop_drag(self) -> None:
        self._pressed_row = -1
        self._dragging = False
        self._scroll_timer.stop()
        self.drop_line.hide()
        self.viewport().unsetCursor()

    def drop_row(self, y: int) -> int:
        """The row the dragged one gets when dropped at ``y``."""

        if self._pressed_row < 0:
            return -1
        above = sum(
            self.visualItemRect(self.item(row)).center().y() < y
            for row in range(self.count())
            if row != self._pressed_row
        )
        return above

    def _show_drop_line(self) -> None:
        row = self.drop_row(self._mouse.y())
        if row == self._pressed_row:
            self.drop_line.hide()
            return
        rect = self.visualItemRect(self.item(row))
        y = rect.bottom() + 1 if row > self._pressed_row else rect.top()
        port = self.viewport()
        self.drop_line.setGeometry(0, min(max(0, y - 1), port.height() - 2), port.width(), 2)
        self.drop_line.show()
        self.drop_line.raise_()

    def _scroll_direction(self) -> int:
        if self._mouse.y() < SCROLL_EDGE:
            return -1
        return 1 if self._mouse.y() > self.viewport().height() - SCROLL_EDGE else 0

    def _scroll_step(self) -> None:
        bar = self.verticalScrollBar()
        before = bar.value()
        bar.setValue(before + self._scroll_direction() * bar.singleStep())
        if bar.value() == before:
            self._scroll_timer.stop()
            return
        self._show_drop_line()
