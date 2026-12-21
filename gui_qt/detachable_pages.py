"""Pages that can leave the main window and come back.

The main window shows one page at a time in a ``QStackedWidget`` whose
indexes match the navigation rows (plus the settings page after them).
``PageDetacher`` moves a page into its own ``DetachedPageWindow`` and puts a
``DetachedPagePlaceholder`` at the page's index, so the navigation keeps
working: choosing that entry shows the placeholder and brings the page's
window to the front. Closing the page's window (its title-bar ×) or the
placeholder's "放回主窗口" puts the page back where it was.

The page widget itself moves, so it keeps its state and keeps receiving the
main window's updates while it is detached. Each page's window remembers its
size and position (in the Qt settings, per page); which pages were detached
is not remembered: every page starts in the main window.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QModelIndex,
    QObject,
    QRect,
    QSettings,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtGui import QCloseEvent, QColor, QCursor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from gui_qt.i18n import get_or_create_language_controller
from gui_qt.icons import glyph_pixmap
from gui_qt.independent_windows import make_independent, show_window
from gui_qt.theme import CONTROL_SPACING, PALETTE, set_button_role

GEOMETRY_GROUP = "detachedPages"


def _tr(key: str, **values: object) -> str:
    return get_or_create_language_controller().tr(key, **values)


class DetachedPageWindow(QMainWindow):
    """A page in its own window; closing the window hands the page back."""

    dockRequested = Signal(str)

    def __init__(self, key: str, page: QWidget, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        make_independent(self)
        self.key = key
        self.setObjectName("detachedPageWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setCentralWidget(page)
        page.show()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        # The manager takes the page back before this window is deleted.
        self.dockRequested.emit(self.key)
        super().closeEvent(event)


class DetachedPagePlaceholder(QWidget):
    """What the main window shows in place of a page that has its own window."""

    raiseRequested = Signal(int)  # stack index
    dockRequested = Signal(int)

    def __init__(self, index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = int(index)
        self.setObjectName("detachedPagePlaceholder")
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        box = QVBoxLayout()
        box.setSpacing(CONTROL_SPACING * 2)
        self.icon_label = QLabel(self)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setPixmap(
            glyph_pixmap("open-external", PALETTE["text_secondary"], 40)
        )
        box.addWidget(self.icon_label)
        self.message_label = QLabel("", self)
        self.message_label.setObjectName("detachedPageMessage")
        self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message_label.setWordWrap(True)
        box.addWidget(self.message_label)
        self.hint_label = QLabel("", self)
        self.hint_label.setObjectName("detachedPageHint")
        self.hint_label.setProperty("role", "secondary")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_label.setWordWrap(True)
        box.addWidget(self.hint_label)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.raise_button = QPushButton("", self)
        self.raise_button.setObjectName("detachedPageRaise")
        set_button_role(self.raise_button, "primary")
        self.raise_button.clicked.connect(
            lambda _checked=False: self.raiseRequested.emit(self.index)
        )
        buttons.addWidget(self.raise_button)
        self.dock_button = QPushButton("", self)
        self.dock_button.setObjectName("detachedPageDock")
        self.dock_button.clicked.connect(
            lambda _checked=False: self.dockRequested.emit(self.index)
        )
        buttons.addWidget(self.dock_button)
        buttons.addStretch(1)
        box.addLayout(buttons)
        outer.addLayout(box)
        outer.addStretch(2)

    def set_page_name(self, name: str) -> None:
        self.message_label.setText(_tr("detach.placeholder", name=name))
        self.hint_label.setText(_tr("detach.placeholder_hint"))
        self.raise_button.setText(_tr("detach.raise"))
        self.dock_button.setText(_tr("detach.dock"))


class PageDetacher(QObject):
    """Move stacked pages into their own windows and back.

    ``keys`` name the stack's pages in index order (stable names used for
    the saved window geometry); ``page_name(index)`` and
    ``window_title(index)`` give the texts shown for a page.
    """

    changed = Signal(int, bool)  # stack index, detached

    def __init__(
        self,
        stack: QStackedWidget,
        keys: tuple[str, ...],
        *,
        page_name: Callable[[int], str],
        window_title: Callable[[int], str],
        settings: QSettings | None = None,
        window_parent: QWidget | None = None,
    ) -> None:
        super().__init__(stack)
        if len(keys) != stack.count() or len(set(keys)) != len(keys):
            raise ValueError("PageDetacher needs one unique key per stacked page")
        self.stack = stack
        self.keys = tuple(keys)
        self._page_name = page_name
        self._window_title = window_title
        self.settings = settings
        self.window_parent = window_parent
        self._pages: dict[int, QWidget] = {}
        self._windows: dict[int, DetachedPageWindow] = {}
        self._placeholders: dict[int, DetachedPagePlaceholder] = {}
        get_or_create_language_controller().languageChanged.connect(self.retranslate)

    # ---- state -----------------------------------------------------------

    def is_detached(self, index: int) -> bool:
        return int(index) in self._windows

    def detached_indexes(self) -> tuple[int, ...]:
        return tuple(sorted(self._windows))

    def window(self, index: int) -> DetachedPageWindow | None:
        return self._windows.get(int(index))

    def page(self, index: int) -> QWidget:
        """The real page at ``index``, wherever it is shown now."""

        index = int(index)
        if index in self._pages:
            return self._pages[index]
        return self.stack.widget(index)

    def placeholder(self, index: int) -> DetachedPagePlaceholder | None:
        return self._placeholders.get(int(index))

    # ---- moving pages ----------------------------------------------------

    def toggle(self, index: int) -> None:
        if self.is_detached(index):
            self.dock(index)
        else:
            self.detach(index)

    def detach(self, index: int) -> DetachedPageWindow:
        """Show the page at ``index`` in its own window (or bring that forward)."""

        index = int(index)
        if not 0 <= index < self.stack.count():
            raise IndexError(f"no page at index {index}")
        if index in self._windows:
            return self.bring_to_front(index)
        page = self.stack.widget(index)
        size = page.size()
        was_current = self.stack.currentIndex() == index
        placeholder = DetachedPagePlaceholder(index, self.stack)
        placeholder.set_page_name(self._page_name(index))
        placeholder.raiseRequested.connect(self._placeholder_raise)
        placeholder.dockRequested.connect(self.dock)
        self.stack.removeWidget(page)
        self.stack.insertWidget(index, placeholder)
        if was_current:
            self.stack.setCurrentIndex(index)
        window = DetachedPageWindow(self.keys[index], page, self.window_parent)
        window.setWindowTitle(self._window_title(index))
        window.dockRequested.connect(self._window_closed)
        self._pages[index] = page
        self._windows[index] = window
        self._placeholders[index] = placeholder
        if not self._restore_geometry(index, window):
            window.resize(
                max(size.width(), 720),
                max(size.height(), 520),
            )
            if self.window_parent is not None:
                origin = self.window_parent.geometry().topLeft()
                window.move(origin.x() + 48, origin.y() + 48)
        show_window(window)
        self.changed.emit(index, True)
        return window

    @Slot(int)
    def _placeholder_raise(self, index: int) -> None:
        # Looked up at call time, so a replaced bring_to_front is honoured.
        self.bring_to_front(index)

    def bring_to_front(self, index: int) -> DetachedPageWindow:
        window = self._windows[int(index)]
        show_window(window)
        return window

    @Slot(int)
    def dock(self, index: int) -> None:
        """Put the page at ``index`` back into the main window."""

        index = int(index)
        window = self._windows.get(index)
        if window is None:
            return
        # Closing the window calls back into _window_closed, which docks.
        window.close()

    def dock_all(self) -> None:
        for index in self.detached_indexes():
            self.dock(index)

    @Slot(str)
    def _window_closed(self, key: str) -> None:
        index = self.keys.index(key)
        window = self._windows.pop(index, None)
        if window is None:
            return
        self._save_geometry(index, window)
        page = window.takeCentralWidget()
        placeholder = self._placeholders.pop(index)
        self._pages.pop(index, None)
        was_current = self.stack.currentIndex() == index
        self.stack.removeWidget(placeholder)
        placeholder.deleteLater()
        self.stack.insertWidget(index, page)
        if was_current:
            self.stack.setCurrentIndex(index)
            page.show()
        else:
            # Another page is on show: keep this one hidden until chosen,
            # or it would be drawn over the current page.
            page.hide()
        self.changed.emit(index, False)

    # ---- texts -----------------------------------------------------------

    @Slot()
    def retranslate(self, *_args) -> None:
        for index, placeholder in self._placeholders.items():
            placeholder.set_page_name(self._page_name(index))
        self.update_titles()

    def update_titles(self) -> None:
        for index, window in self._windows.items():
            window.setWindowTitle(self._window_title(index))

    # ---- geometry ----------------------------------------------------------

    def _geometry_key(self, index: int) -> str:
        return f"{GEOMETRY_GROUP}/{self.keys[index]}/geometry"

    def _restore_geometry(self, index: int, window: QWidget) -> bool:
        if self.settings is None:
            return False
        value = self.settings.value(self._geometry_key(index))
        if isinstance(value, QByteArray) and not value.isEmpty():
            return bool(window.restoreGeometry(value))
        return False

    def _save_geometry(self, index: int, window: QWidget) -> None:
        if self.settings is not None:
            self.settings.setValue(self._geometry_key(index), window.saveGeometry())


class NavigationDetachDelegate(QStyledItemDelegate):
    """Paint a small "open in its own window" button at the right of a row.

    The button shows while the mouse is over the row, and always on a row
    whose page is detached (then as "put back"). A click on it toggles the
    page instead of selecting the row: the press is taken here before the
    view changes the selection.
    """

    BUTTON_SIZE = 22
    RIGHT_MARGIN = 6
    ICON_SIZE = 16

    def __init__(
        self,
        view: QListWidget,
        *,
        is_detached: Callable[[int], bool],
        toggle: Callable[[int], None],
        enabled: Callable[[int], bool] = lambda _row: True,
    ) -> None:
        super().__init__(view)
        self.view = view
        self._is_detached = is_detached
        self._toggle = toggle
        self._enabled = enabled
        self._pressed_row: int | None = None
        view.setMouseTracking(True)
        view.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def button_rect(self, item_rect: QRect) -> QRect:
        size = self.BUTTON_SIZE
        return QRect(
            item_rect.right() - self.RIGHT_MARGIN - size + 1,
            item_rect.center().y() - size // 2,
            size,
            size,
        )

    def _shows_button(self, option: QStyleOptionViewItem, row: int) -> bool:
        if not self._enabled(row):
            return False
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        return hovered or self._is_detached(row)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:  # noqa: N802
        super().paint(painter, option, index)
        row = index.row()
        if not self._shows_button(option, row):
            return
        rect = self.button_rect(option.rect)
        cursor = self.view.viewport().mapFromGlobal(QCursor.pos())
        over_button = rect.contains(cursor)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if over_button:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 40))
            painter.drawRoundedRect(rect, 6, 6)
        detached = self._is_detached(row)
        color = "#FFFFFF" if over_button or detached else PALETTE["nav_text_muted"]
        glyph = "window-return" if detached else "open-external"
        pixmap = glyph_pixmap(glyph, color, self.ICON_SIZE)
        offset = (self.BUTTON_SIZE - self.ICON_SIZE) // 2
        painter.drawPixmap(rect.left() + offset, rect.top() + offset, pixmap)
        painter.restore()

    def editorEvent(self, event: QEvent, model, option: QStyleOptionViewItem, index: QModelIndex) -> bool:  # noqa: N802
        kind = event.type()
        if kind not in (
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonDblClick,
        ):
            return super().editorEvent(event, model, option, index)
        row = index.row()
        inside = (
            self._enabled(row)
            and event.button() == Qt.MouseButton.LeftButton
            and self.button_rect(option.rect).contains(event.position().toPoint())
        )
        if kind == QEvent.Type.MouseButtonPress:
            self._pressed_row = row if inside else None
            return inside
        if kind == QEvent.Type.MouseButtonDblClick:
            return inside
        pressed, self._pressed_row = self._pressed_row, None
        if inside and pressed == row:
            self._toggle(row)
            self.view.viewport().update()
            return True
        return inside

    def helpEvent(self, event, view: QAbstractItemView, option: QStyleOptionViewItem, index: QModelIndex) -> bool:  # noqa: N802
        row = index.row()
        if (
            event.type() == QEvent.Type.ToolTip
            and self._enabled(row)
            and self.button_rect(option.rect).contains(event.pos())
        ):
            key = "detach.dock_tooltip" if self._is_detached(row) else "detach.tooltip"
            QToolTip.showText(event.globalPos(), _tr(key), view)
            return True
        return super().helpEvent(event, view, option, index)


__all__ = [
    "NavigationDetachDelegate",
    "DetachedPagePlaceholder",
    "DetachedPageWindow",
    "PageDetacher",
]
